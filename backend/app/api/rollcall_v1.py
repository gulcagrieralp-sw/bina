"""Olay ve yoklama (/v1).

İlkeler:
- Bildirimler yalnızca EKLENİR. Yeni bildirim eskisini değiştirmez; kişinin gösterilen durumu
  kayıtların birleştirilmesiyle hesaplanır, geçmiş /v1/households/{id}/check-ins ile görülür.
- Güvenilir kaynak (kişinin kendisi, hanesi, ekip) her zaman komşu beyanından önce gelir.
  Komşu beyanı en fazla "muhtemelen güvende"dir ve doğrulanmamış (verified=false) gösterilir.
- Hiç bildirim yoksa durum "no_response" olarak GÖSTERİLİR, kaydedilmez. Olay başladıktan
  BK_ROLLCALL_DANGER_MINUTES dakika sonra hâlâ hiçbir bilgi yoksa durum "danger" (tehlikede)
  GÖSTERİLİR: kaynağı "system", doğrulanmamış (verified=false). Bu da kaydedilmez; kişi ya da
  hanesi bildirim yapınca hemen kalkar. "needs_help"ten (kişinin kendi yardım isteği) ayrıdır
  ve enkaz altında olma iddiası taşımaz. Komşu kişiyi gördüyse (probably_safe) otomatik
  "tehlikede" gösterilmez.
- Gerçek deprem kaynağı bağlı değildir: olay elle (yönetici) başlatılır; trigger_source='manual'.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.alerts.service import trigger_rollcall
from app.auth.deps import AuthContext, auth_now, current_auth
from app.auth.policy import (
    Action,
    Grant,
    Relation,
    View,
    active_event,
    building_permission,
    household_membership,
    require_household_member,
)
from app.auth.schemas import team_view
from app.core.clock import as_utc
from app.core.deps import get_db, get_settings
from app.core.settings import Settings
from app.models import (
    Apartment,
    CheckIn,
    Event,
    EventStatus,
    Floor,
    Household,
    HouseholdMember,
    HouseholdRole,
    ReportedStatus,
    ReporterRole,
    TriggerSource,
)
from app.schemas import rollcall_v1 as sc

router = APIRouter(prefix="/v1", tags=["yoklama (v1)"])

TRUSTED = (ReporterRole.SELF, ReporterRole.HOUSEHOLD, ReporterRole.RESCUE_TEAM)
CLOCK_SKEW = timedelta(minutes=2)


# --- olay ----------------------------------------------------------------------------

@router.post("/buildings/{building_id}/events", status_code=201,
             response_model=sc.EventStartOut,
             summary="Yönetici: olay / tatbikat başlat (yoklama açılır, bildirim denenir)")
def start_event(building_id: str, data: sc.EventStart, request: Request,
                grant: Grant = Depends(building_permission(Action.EVENT_MANAGE)),
                ctx: AuthContext = Depends(current_auth), s: Session = Depends(get_db)):
    if active_event(s, grant.building.id) is not None:
        raise HTTPException(409, "Bu binada zaten aktif bir olay var.")
    res = trigger_rollcall(s, grant.building, kind=data.kind, source=TriggerSource.MANUAL,
                           push=request.app.state.push, now=auth_now(),
                           started_by_user_id=ctx.user.id)
    if not res.created:   # eşzamanlı ikinci istek
        raise HTTPException(409, "Bu binada zaten aktif bir olay var.")
    out = sc.EventStartOut.model_validate(res.event)
    out.notification = sc.DispatchOut.model_validate(res.dispatch)
    return out


@router.post("/buildings/{building_id}/events/{event_id}/close", response_model=sc.EventOut,
             summary="Yönetici: olayı kapat (ekip erişimi de kapanır)")
def close_event(building_id: str, event_id: str,
                grant: Grant = Depends(building_permission(Action.EVENT_MANAGE)),
                s: Session = Depends(get_db)):
    ev = s.get(Event, event_id)
    if ev is None or ev.building_id != grant.building.id:
        raise HTTPException(404, "Olay bulunamadı")
    if ev.status == EventStatus.CLOSED:
        raise HTTPException(409, "Olay zaten kapalı.")
    now = auth_now()
    ev.status, ev.closed_at, ev.updated_at = EventStatus.CLOSED, now, now
    s.commit()
    return ev


@router.get("/buildings/{building_id}/events/active", response_model=sc.ActiveEventOut,
            summary="Binada aktif olay var mı?")
def get_active_event(building_id: str,
                     grant: Grant = Depends(building_permission(Action.STATUS_VIEW))):
    return sc.ActiveEventOut(event=grant.event)


# --- bildirim yardımcıları -----------------------------------------------------------

def _member_place(s: Session, member_id: str) -> tuple[HouseholdMember, Household, Apartment]:
    m = s.get(HouseholdMember, member_id)
    if m is None or m.left_at is not None:
        raise HTTPException(404, "Kişi bulunamadı")
    hh = s.get(Household, m.household_id)
    return m, hh, s.get(Apartment, hh.apartment_id)


def _reported_at(given: datetime | None, ev: Event, now: datetime) -> datetime:
    if given is None:
        return now
    at = as_utc(given)
    if at > now + CLOCK_SKEW:
        raise HTTPException(422, "Bildirim zamanı gelecekte olamaz.")
    if at < ev.started_at - CLOCK_SKEW:
        raise HTTPException(422, "Bildirim zamanı olaydan önce olamaz.")
    return at


def _out(c: CheckIn, me_id: str) -> sc.CheckInOut:
    return sc.CheckInOut(
        id=c.id, event_id=c.event_id, subject_member_id=c.subject_member_id,
        apartment_id=c.apartment_id, status=c.reported_status.value,
        source=c.reporter_role.value, verified=c.reporter_role in TRUSTED,
        reported_by_me=c.reporter_user_id == me_id, note=c.note,
        reporter_self_status=c.reporter_self_status.value if c.reporter_self_status else None,
        location_shared=c.latitude is not None,
        reported_at=c.reported_at, received_at=c.received_at)


def _idempotent(s: Session, cid: str, event_id: str, subject: str | None, status: str,
                reporter: str) -> CheckIn | None:
    """Aynı kimlikle gelen tekrar gönderimi tek sayar; farklı içerikse reddeder."""
    old = s.get(CheckIn, cid)
    if old is None:
        return None
    same = (old.event_id == event_id and old.subject_member_id == subject
            and old.reported_status.value == status and old.reporter_user_id == reporter)
    if not same:
        raise HTTPException(409, "Bu bildirim kimliği başka bir bildirim için kullanılmış.")
    return old


# --- bildirim ------------------------------------------------------------------------

@router.post("/buildings/{building_id}/check-ins", status_code=201, response_model=sc.CheckInOut,
             summary="Yoklama bildirimi: güvende / yardım lazım / binada değil")
def submit_check_in(building_id: str, data: sc.CheckInIn, response: Response,
                    grant: Grant = Depends(building_permission(Action.CHECKIN_SUBMIT)),
                    ctx: AuthContext = Depends(current_auth), s: Session = Depends(get_db)):
    ev, now = grant.event, auth_now()
    subject, hh, apt = _member_place(s, data.subject_member_id)
    if apt.building_id != grant.building.id:
        raise HTTPException(404, "Kişi bu binada değil")

    if grant.relation == Relation.RESCUE_TEAM:
        role = ReporterRole.RESCUE_TEAM
    elif subject.user_id == ctx.user.id:
        role = ReporterRole.SELF
    else:
        me = household_membership(s, ctx.user.id, hh.id)
        # Hane yöneticisi hanedeki herkes adına; diğer üyeler yalnızca hesapsız üyeler adına
        if me is None or not (me.role == HouseholdRole.MANAGER
                              or subject.role == HouseholdRole.DEPENDENT):
            raise HTTPException(403, "Bu kişi adına bildirim yapma yetkiniz yok.")
        role = ReporterRole.HOUSEHOLD

    old = _idempotent(s, str(data.id), ev.id, subject.id, data.status, ctx.user.id)
    if old is not None:
        response.status_code = 200
        return _out(old, ctx.user.id)
    c = CheckIn(id=str(data.id), event_id=ev.id, subject_member_id=subject.id,
                apartment_id=apt.id, reporter_user_id=ctx.user.id, reporter_role=role,
                reported_status=ReportedStatus(data.status), note=data.note,
                reporter_self_status=(ReportedStatus(data.reporter_self_status)
                                      if data.reporter_self_status else None),
                reported_at=_reported_at(data.reported_at, ev, now), received_at=now,
                created_at=now, updated_at=now,
                latitude=data.location.latitude if data.location else None,
                longitude=data.location.longitude if data.location else None,
                location_accuracy_m=data.location.accuracy_m if data.location else None)
    s.add(c)
    s.commit()
    return _out(c, ctx.user.id)


@router.post("/buildings/{building_id}/neighbor-statements", status_code=201,
             response_model=sc.CheckInOut,
             summary="Komşu beyanı: gördüğüm daire / kişi 'muhtemelen güvende' (doğrulanmamış)")
def neighbor_statement(building_id: str, data: sc.NeighborStatementIn, response: Response,
                       grant: Grant = Depends(building_permission(Action.NEIGHBOR_STATEMENT)),
                       ctx: AuthContext = Depends(current_auth), s: Session = Depends(get_db)):
    ev, now = grant.event, auth_now()
    apt = s.get(Apartment, data.apartment_id)
    if apt is None or apt.building_id != grant.building.id:
        raise HTTPException(404, "Daire bu binada değil")
    own = s.scalar(select(HouseholdMember.id)
                   .join(Household, Household.id == HouseholdMember.household_id)
                   .where(Household.apartment_id == apt.id, HouseholdMember.user_id == ctx.user.id,
                          HouseholdMember.left_at.is_(None)))
    if own is not None:
        raise HTTPException(422, "Kendi daireniz için komşu beyanı verilmez; yoklama bildirimi "
                                 "kullanın.")
    if data.subject_member_id is not None:
        subject, _, sapt = _member_place(s, data.subject_member_id)
        if sapt.id != apt.id:
            raise HTTPException(422, "Kişi bu dairede değil.")
    old = _idempotent(s, str(data.id), ev.id, data.subject_member_id, "probably_safe", ctx.user.id)
    if old is not None:
        response.status_code = 200
        return _out(old, ctx.user.id)
    c = CheckIn(id=str(data.id), event_id=ev.id, subject_member_id=data.subject_member_id,
                apartment_id=apt.id, reporter_user_id=ctx.user.id,
                reporter_role=ReporterRole.NEIGHBOR, reported_status=ReportedStatus.PROBABLY_SAFE,
                note=data.note, reported_at=_reported_at(data.reported_at, ev, now),
                received_at=now, created_at=now, updated_at=now)
    s.add(c)
    s.commit()
    return _out(c, ctx.user.id)


# --- durum hesabı --------------------------------------------------------------------

@dataclass
class PersonState:
    member: HouseholdMember
    status: str = "no_response"
    source: str | None = None
    verified: bool = False
    last_update_at: datetime | None = None
    note: str | None = None
    # Son güvenilir bildirimle paylaşılan konum (lat, lng, doğruluk m); yoksa None
    location: tuple[float, float, float | None] | None = None


@dataclass
class AptState:
    apartment: Apartment
    floor: Floor
    people: list[PersonState] = field(default_factory=list)
    last_update_at: datetime | None = None
    neighbor_count: int = 0
    neighbor_last: datetime | None = None


def _key(c: CheckIn) -> tuple[datetime, datetime]:
    return (c.reported_at, c.received_at)


def compute(s: Session, building_id: str, ev: Event | None, now: datetime,
            danger_minutes: int) -> dict[str, AptState]:
    rows = s.execute(
        select(Apartment, Floor).join(Floor, Floor.id == Apartment.floor_id)
        .where(Apartment.building_id == building_id)
        .order_by(Floor.floor_number, Apartment.position, Apartment.apartment_number)).all()
    apts = {a.id: AptState(a, f) for a, f in rows}
    members = s.execute(
        select(HouseholdMember, Household.apartment_id)
        .join(Household, Household.id == HouseholdMember.household_id)
        .join(Apartment, Apartment.id == Household.apartment_id)
        .where(Apartment.building_id == building_id, HouseholdMember.left_at.is_(None))
        .order_by(HouseholdMember.created_at)).all()
    people: dict[str, PersonState] = {}
    for m, apt_id in members:
        p = PersonState(m)
        people[m.id] = p
        apts[apt_id].people.append(p)
    if ev is None:
        return apts

    trusted: dict[str, CheckIn] = {}
    neighbor: dict[str, CheckIn] = {}
    for c in s.scalars(select(CheckIn).where(CheckIn.event_id == ev.id)):
        if c.apartment_id in apts:
            a = apts[c.apartment_id]
            a.last_update_at = max(filter(None, [a.last_update_at, c.reported_at]))
        if c.reporter_role in TRUSTED and c.subject_member_id:
            if c.subject_member_id not in trusted or _key(c) > _key(trusted[c.subject_member_id]):
                trusted[c.subject_member_id] = c
        elif c.reporter_role == ReporterRole.NEIGHBOR:
            if c.subject_member_id:
                if (c.subject_member_id not in neighbor
                        or _key(c) > _key(neighbor[c.subject_member_id])):
                    neighbor[c.subject_member_id] = c
            elif c.apartment_id in apts:   # kişi belirtilmeden daire için beyan
                a = apts[c.apartment_id]
                a.neighbor_count += 1
                a.neighbor_last = max(filter(None, [a.neighbor_last, c.reported_at]))

    overdue = now - ev.started_at >= timedelta(minutes=danger_minutes)
    for mid, p in people.items():
        c = trusted.get(mid) or neighbor.get(mid)
        if c is not None:
            p.status, p.source = c.reported_status.value, c.reporter_role.value
            p.verified = c.reporter_role in TRUSTED
            p.last_update_at, p.note = c.reported_at, c.note
            if c.latitude is not None and c.longitude is not None:
                p.location = (c.latitude, c.longitude, c.location_accuracy_m)
        elif overdue:   # süre doldu, hiçbir bilgi yok → otomatik "tehlikede" (kaydedilmez)
            p.status, p.source = "danger", "system"
    return apts


def _counts(people: list[PersonState]) -> sc.Counts:
    out = sc.Counts()
    for p in people:
        setattr(out, p.status, getattr(out, p.status) + 1)
    return out


def _apartment_row(a: AptState, team: bool) -> sc.ApartmentRollCall:
    row = sc.ApartmentRollCall(
        apartment_id=a.apartment.id, apartment_number=a.apartment.apartment_number,
        floor_number=a.floor.floor_number, registered=bool(a.people), people=len(a.people),
        counts=_counts(a.people), last_update_at=a.last_update_at,
        neighbor_statement=(sc.NeighborStatementSummary(count=a.neighbor_count,
                                                        last_at=a.neighbor_last)
                            if a.neighbor_count else None))
    if team:
        row.team_people = team_view({
            "floor_number": a.floor.floor_number, "floor_label": a.floor.label,
            "apartment_number": a.apartment.apartment_number,
            "facade": p.member.usual_facade or a.apartment.facade,
            "age_group": p.member.age_group, "status": p.status, "status_source": p.source,
            "last_update_at": p.last_update_at,
            "verified": p.verified,
        } for p in a.people)
    return row


@router.get("/buildings/{building_id}/roll-call", response_model=sc.RollCallOut,
            response_model_exclude_none=True,
            summary="Bina yoklama görünümü (sakin / yönetici / ekip için ayrı süzülür)")
def roll_call(building_id: str, grant: Grant = Depends(building_permission(Action.STATUS_VIEW)),
              ctx: AuthContext = Depends(current_auth), s: Session = Depends(get_db),
              settings: Settings = Depends(get_settings)):
    now = auth_now()
    ev = grant.event
    apts = compute(s, grant.building.id, ev, now, settings.rollcall_danger_minutes)
    view = {View.RESIDENT: "resident", View.REGISTRATION_ONLY: "manager",
            View.TEAM: "team"}[grant.view]
    all_people = [p for a in apts.values() for p in a.people]
    out = sc.RollCallOut(
        event=sc.EventOut.model_validate(ev) if ev else None, view=view,
        danger_after_minutes=settings.rollcall_danger_minutes, summary=_counts(all_people),
        apartments=[_apartment_row(a, team=grant.view == View.TEAM) for a in apts.values()])
    if grant.view == View.RESIDENT:
        mine = {m.household_id for m in s.scalars(select(HouseholdMember).where(
            HouseholdMember.user_id == ctx.user.id, HouseholdMember.left_at.is_(None)))}
        out.my_household = [
            sc.MemberStatus(member_id=p.member.id, display_name=p.member.display_name,
                            age_group=p.member.age_group, has_phone=p.member.has_phone,
                            status=p.status, source=p.source, verified=p.verified,
                            last_update_at=p.last_update_at, note=p.note)
            for p in all_people if p.member.household_id in mine]
    return out


# --- harita --------------------------------------------------------------------------

@router.get("/buildings/{building_id}/roll-call/map", response_model=sc.RollCallMapOut,
            summary="Yoklama haritası (yönetici / ekip): kişi noktaları, isimsiz")
def roll_call_map(building_id: str,
                  grant: Grant = Depends(building_permission(Action.STATUS_VIEW)),
                  s: Session = Depends(get_db), settings: Settings = Depends(get_settings)):
    """Her kişi için bir nokta: paylaştıysa bildirimdeki konum, yoksa binanın konumu.

    Sakinler göremez (başkalarının konumu). İsim, telefon, sağlık bilgisi dönmez."""
    if grant.view == View.RESIDENT:
        raise HTTPException(403, "Harita yalnızca bina yöneticisi ve yetkili ekip içindir.")
    now, ev, b = auth_now(), grant.event, grant.building
    apts = compute(s, b.id, ev, now, settings.rollcall_danger_minutes)
    points, unplaced, everyone = [], 0, []
    for a in apts.values():
        for p in a.people:
            everyone.append(p)
            if p.location is not None:
                lat, lng, acc, src = *p.location, "shared"
            elif b.latitude is not None and b.longitude is not None:
                lat, lng, acc, src = b.latitude, b.longitude, None, "building"
            else:
                unplaced += 1
                continue
            points.append(sc.MapPoint(
                status=p.status, source=p.source, verified=p.verified, latitude=lat,
                longitude=lng, accuracy_m=acc, location_source=src,
                apartment_number=a.apartment.apartment_number,
                floor_number=a.floor.floor_number, last_update_at=p.last_update_at))
    return sc.RollCallMapOut(
        event=sc.EventOut.model_validate(ev) if ev else None,
        building=sc.BuildingPoint(id=b.id, name=b.name, latitude=b.latitude,
                                  longitude=b.longitude),
        danger_after_minutes=settings.rollcall_danger_minutes, summary=_counts(everyone),
        points=points, unplaced=unplaced)


# --- geçmiş --------------------------------------------------------------------------

@router.get("/households/{household_id}/check-ins", response_model=list[sc.CheckInOut],
            summary="Hanenin yoklama geçmişi (tüm bildirimler, eskiden yeniye)")
def household_history(household_id: str, event_id: str | None = None,
                      ctx: AuthContext = Depends(current_auth), s: Session = Depends(get_db)):
    require_household_member(s, ctx, household_id)
    hh = s.get(Household, household_id)
    member_ids = select(HouseholdMember.id).where(HouseholdMember.household_id == household_id)
    q = select(CheckIn).where(
        (CheckIn.subject_member_id.in_(member_ids))
        | ((CheckIn.apartment_id == hh.apartment_id) & CheckIn.subject_member_id.is_(None)))
    if event_id is not None:
        q = q.where(CheckIn.event_id == event_id)
    rows = s.scalars(q.order_by(CheckIn.reported_at, CheckIn.received_at))
    return [_out(c, ctx.user.id) for c in rows]

