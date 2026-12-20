"""Yakın bina arama, olay bildirimi ve ekip öncelik özeti (/v1).

İlkeler:
- Olay bildirimi (hasar, çökme, ses, kişi çıkarıldı, ekip binada) kişi hakkında değil, bina /
  kat / daire hakkındadır. Kaynağı, zamanı ve doğrulama durumu ayrı alanlardadır.
- Sakin, yönetici ya da yakındaki kullanıcının bildirimi "unverified" başlar. Yalnızca yetkili
  ekip teyit eder ya da reddeder. Resmî kaynak bağlı değildir: `official` her zaman false.
- Ekip özeti isim, telefon, sağlık bilgisi ve serbest not içermez. Yanıt vermeyen kişi
  "enkazda" ya da "mahsur" diye etiketlenmez: yalnızca no_response / danger (otomatik,
  doğrulanmamış) sayılır.
- Kullanıcının gönderdiği konum yalnızca mesafe hesabında kullanılır, saklanmaz.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from math import cos, radians

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from algorithm.engine.config import EXTERNAL_MAX_DISTANCE_M
from algorithm.engine.geo import haversine_m
from app.api.rollcall_v1 import AptState, _counts, compute
from app.auth.deps import AuthContext, auth_now, current_auth
from app.auth.policy import (
    Action,
    Grant,
    Relation,
    active_event,
    authorize,
    building_permission,
)
from app.core.clock import as_utc
from app.core.deps import get_db, get_settings
from app.core.settings import Settings
from app.models import (
    Apartment,
    Building,
    BuildingStatus,
    Event,
    EventStatus,
    Floor,
    IncidentKind,
    IncidentReport,
    IncidentSource,
    ReporterRole,
    UserRole,
    Verification,
)
from app.schemas import incidents_v1 as sc
from app.schemas.rollcall_v1 import EventOut

router = APIRouter(prefix="/v1", tags=["olay bildirimi ve ekip (v1)"])

NEARBY_REPORT_M = EXTERNAL_MAX_DISTANCE_M      # yakındaki kullanıcı en çok bu mesafeden bildirir
NEARBY_LIMIT = 50
REPORTS_PER_HOUR = 20                          # ekip dışı, kullanıcı başına, bina başına
CLOCK_SKEW = timedelta(minutes=2)
MAX_BACKDATE = timedelta(hours=24)
PRE_EVENT_WINDOW = timedelta(hours=24)         # olaydan önceki bildirimler de özete girer

SOURCE_BY_RELATION = {Relation.RESIDENT: IncidentSource.RESIDENT,
                      Relation.MANAGER: IncidentSource.BUILDING_MANAGER,
                      Relation.RESCUE_TEAM: IncidentSource.RESCUE_TEAM}


def _round10(d: float) -> int:
    return int(round(d / 10.0)) * 10


# --- yakın bina arama ----------------------------------------------------------------

@router.post("/buildings/nearby", response_model=list[sc.NearbyBuilding],
             response_model_exclude_none=True,
             summary="Konuma yakın kayıtlı binalar (konum saklanmaz)")
def nearby_buildings(data: sc.NearbyIn, ctx: AuthContext = Depends(current_auth),
                     s: Session = Depends(get_db)):
    lat, lng = data.latitude, data.longitude
    dlat = data.radius_m / 111_000
    dlng = data.radius_m / (111_000 * max(cos(radians(lat)), 0.01))
    rows = s.scalars(select(Building).where(
        Building.status != BuildingStatus.ARCHIVED,
        Building.latitude.is_not(None), Building.longitude.is_not(None),
        Building.latitude.between(lat - dlat, lat + dlat),
        Building.longitude.between(lng - dlng, lng + dlng)))
    found = []
    for b in rows:
        d = haversine_m(lat, lng, b.latitude, b.longitude)
        if d <= data.radius_m:
            found.append((d, b))
    found.sort(key=lambda x: x[0])
    found = found[:NEARBY_LIMIT]
    team = ctx.role == UserRole.RESCUE_TEAM
    counts: dict[str, dict[Verification, int]] = {}
    if team and found:
        for bid, ver, n in s.execute(
                select(IncidentReport.building_id, IncidentReport.verification, func.count())
                .where(IncidentReport.building_id.in_([b.id for _, b in found]))
                .group_by(IncidentReport.building_id, IncidentReport.verification)):
            counts.setdefault(bid, {})[ver] = n
    out = []
    for d, b in found:
        item = sc.NearbyBuilding(
            id=b.id, name=b.name, neighborhood=b.neighborhood, street=b.street,
            door_no=b.door_no, status=b.status, distance_m=_round10(d),
            has_active_event=active_event(s, b.id) is not None,
            can_report_nearby=d <= NEARBY_REPORT_M)
        if team:
            c = counts.get(b.id, {})
            item.incidents_unverified = c.get(Verification.UNVERIFIED, 0)
            item.incidents_confirmed = c.get(Verification.CONFIRMED, 0)
        out.append(item)
    return out


# --- yakındaki yardım haritası --------------------------------------------------------

HELP_MAP_BUILDINGS = 20


@router.post("/help-map/nearby", response_model=sc.HelpMapOut,
             summary="Yakındaki binalarda yardım isteyenler (olay sırasında, isimsiz)")
def help_map_nearby(data: sc.NearbyIn, ctx: AuthContext = Depends(current_auth),
                    s: Session = Depends(get_db), settings: Settings = Depends(get_settings)):
    """Yakındaki komşunun yardıma koşabilmesi için. Giriş yapmış her kullanıcı görür.

    - Yalnızca aktif olayı olan binalar döner; olay yoksa harita boştur.
    - Nokta yalnızca "yardım lazım" diyen kişiler içindir. Güvende, yanıtsız ve "tehlikede
      (sistem)" kişiler yalnızca sayı olarak görünür; yerleri gösterilmez.
    - İsim, not, daire numarası, telefon ve sağlık bilgisi dönmez. Kat numarası döner.
    - Kullanıcının gönderdiği konum yalnızca mesafe hesabında kullanılır, saklanmaz.
    """
    lat, lng = data.latitude, data.longitude
    dlat = data.radius_m / 111_000
    dlng = data.radius_m / (111_000 * max(cos(radians(lat)), 0.01))
    rows = s.execute(
        select(Building, Event).join(Event, Event.building_id == Building.id)
        .where(Event.status == EventStatus.ACTIVE,
               Building.status != BuildingStatus.ARCHIVED,
               Building.latitude.is_not(None), Building.longitude.is_not(None),
               Building.latitude.between(lat - dlat, lat + dlat),
               Building.longitude.between(lng - dlng, lng + dlng)))
    found = []
    for b, ev in rows:
        d = haversine_m(lat, lng, b.latitude, b.longitude)
        if d <= data.radius_m:
            found.append((d, b, ev))
    found.sort(key=lambda x: x[0])
    now = auth_now()
    out = []
    for d, b, ev in found[:HELP_MAP_BUILDINGS]:
        apts = compute(s, b.id, ev, now, settings.rollcall_danger_minutes)
        everyone, points = [], []
        for a in apts.values():
            for p in a.people:
                everyone.append(p)
                if p.status != "needs_help":
                    continue
                if p.location is not None:
                    plat, plng, acc, src = *p.location, "shared"
                else:
                    plat, plng, acc, src = b.latitude, b.longitude, None, "building"
                points.append(sc.HelpPoint(
                    latitude=plat, longitude=plng, accuracy_m=acc, location_source=src,
                    floor_number=a.floor.floor_number, source=p.source, verified=p.verified,
                    since=p.last_update_at))
        out.append(sc.HelpBuilding(
            id=b.id, name=b.name, neighborhood=b.neighborhood, street=b.street,
            door_no=b.door_no, latitude=b.latitude, longitude=b.longitude,
            distance_m=_round10(d), event=EventOut.model_validate(ev),
            summary=_counts(everyone), help_points=points))
    return sc.HelpMapOut(radius_m=data.radius_m, buildings=out)


# --- olay bildirimi ------------------------------------------------------------------

def _place(s: Session, building_id: str, floor_id: str | None,
           apartment_id: str | None) -> tuple[Floor | None, Apartment | None]:
    apt = None
    if apartment_id is not None:
        apt = s.get(Apartment, apartment_id)
        if apt is None or apt.building_id != building_id:
            raise HTTPException(422, "Daire bu binada değil.")
        if floor_id is not None and floor_id != apt.floor_id:
            raise HTTPException(422, "Daire bu katta değil.")
        floor_id = apt.floor_id
    floor = None
    if floor_id is not None:
        floor = s.get(Floor, floor_id)
        if floor is None or floor.building_id != building_id:
            raise HTTPException(422, "Kat bu binada değil.")
    return floor, apt


def _out(r: IncidentReport, s: Session, me_id: str, show_note: bool) -> sc.IncidentOut:
    floor = s.get(Floor, r.floor_id) if r.floor_id else None
    apt = s.get(Apartment, r.apartment_id) if r.apartment_id else None
    mine = r.reporter_user_id == me_id
    return sc.IncidentOut(
        id=r.id, event_id=r.event_id, kind=r.kind,
        floor_number=floor.floor_number if floor else None,
        floor_label=floor.label if floor else None,
        apartment_number=apt.apartment_number if apt else None,
        people_count=r.people_count, note=r.note if (show_note or mine) else None,
        source=r.source, verification=r.verification, verified_at=r.verified_at,
        reported_by_me=mine, reported_at=r.reported_at, received_at=r.received_at)


def _reporter(s: Session, ctx: AuthContext, building_id: str, data: sc.IncidentIn,
              now: datetime) -> tuple[Building, IncidentSource, Event | None]:
    """Binayla ilişkisi olan (yönetici, sakin, olaydaki ekip) kendi kaynağıyla; ilişkisi
    olmayan kullanıcı yalnızca binaya yakınsa 'nearby_user' olarak bildirir."""
    try:
        g = authorize(s, ctx, building_id, Action.INCIDENT_REPORT, now)
        return g.building, SOURCE_BY_RELATION[g.relation], g.event
    except HTTPException as e:
        # Ekip, olay yokken binaya giremez; yakındaki kullanıcı yoluna da düşmez
        if e.status_code != 403 or ctx.role == UserRole.RESCUE_TEAM:
            raise
    b = s.get(Building, building_id)
    if data.latitude is None:
        raise HTTPException(403, "Bu binayla ilişkiniz yok. Yakındaysanız konumunuzla "
                                 "bildirebilirsiniz.")
    if b.latitude is None or b.longitude is None:
        raise HTTPException(403, "Bu binanın konumu kayıtlı değil; yakından bildirim alınamıyor.")
    if haversine_m(data.latitude, data.longitude, b.latitude, b.longitude) > NEARBY_REPORT_M:
        raise HTTPException(403, f"Binaya {NEARBY_REPORT_M} m'den uzaktasınız.")
    return b, IncidentSource.NEARBY_USER, active_event(s, b.id)


@router.post("/buildings/{building_id}/incidents", status_code=201,
             response_model=sc.IncidentOut,
             summary="Olay bildirimi: ağır hasar, çökme, ses duyuldu, kişi çıkarıldı, ekip binada")
def report_incident(building_id: str, data: sc.IncidentIn, response: Response,
                    ctx: AuthContext = Depends(current_auth), s: Session = Depends(get_db)):
    now = auth_now()
    b, source, ev = _reporter(s, ctx, building_id, data, now)
    s.commit()   # ekip erişim kaydı kalsın
    floor, apt = _place(s, b.id, data.floor_id, data.apartment_id)

    old = s.get(IncidentReport, str(data.id))
    if old is not None:
        same = (old.building_id == b.id and old.kind == data.kind
                and old.reporter_user_id == ctx.user.id
                and old.floor_id == (floor.id if floor else None)
                and old.apartment_id == (apt.id if apt else None))
        if not same:
            raise HTTPException(409, "Bu bildirim kimliği başka bir bildirim için kullanılmış.")
        response.status_code = 200
        return _out(old, s, ctx.user.id, show_note=True)

    if source != IncidentSource.RESCUE_TEAM:
        recent = s.scalar(select(func.count()).select_from(IncidentReport).where(
            IncidentReport.reporter_user_id == ctx.user.id,
            IncidentReport.building_id == b.id,
            IncidentReport.received_at >= now - timedelta(hours=1)))
        if recent >= REPORTS_PER_HOUR:
            raise HTTPException(429, "Bu bina için çok fazla bildirim gönderdiniz; biraz bekleyin.")

    at = now
    if data.reported_at is not None:
        at = as_utc(data.reported_at)
        if at > now + CLOCK_SKEW:
            raise HTTPException(422, "Bildirim zamanı gelecekte olamaz.")
        if at < now - MAX_BACKDATE:
            raise HTTPException(422, "Bildirim zamanı 24 saatten eski olamaz.")
    team = source == IncidentSource.RESCUE_TEAM
    r = IncidentReport(
        id=str(data.id), building_id=b.id, event_id=ev.id if ev else None, kind=data.kind,
        floor_id=floor.id if floor else None, apartment_id=apt.id if apt else None,
        people_count=data.people_count, note=data.note, source=source,
        reporter_user_id=ctx.user.id, reported_at=at, received_at=now,
        verification=Verification.CONFIRMED if team else Verification.UNVERIFIED,
        verified_by_user_id=ctx.user.id if team else None, verified_at=now if team else None,
        created_at=now, updated_at=now)
    s.add(r)
    s.commit()
    return _out(r, s, ctx.user.id, show_note=True)


@router.get("/buildings/{building_id}/incidents", response_model=list[sc.IncidentOut],
            summary="Binanın olay bildirimleri (yeniden eskiye); not yalnızca bildirene ve ekibe")
def list_incidents(building_id: str, event_id: str | None = None,
                   grant: Grant = Depends(building_permission(Action.INCIDENT_VIEW)),
                   ctx: AuthContext = Depends(current_auth), s: Session = Depends(get_db)):
    q = select(IncidentReport).where(IncidentReport.building_id == grant.building.id)
    if event_id is not None:
        q = q.where(IncidentReport.event_id == event_id)
    team = grant.relation == Relation.RESCUE_TEAM
    return [_out(r, s, ctx.user.id, show_note=team)
            for r in s.scalars(q.order_by(IncidentReport.received_at.desc()).limit(500))]


@router.post("/buildings/{building_id}/incidents/{incident_id}/verification",
             response_model=sc.IncidentOut,
             summary="Ekip: olay bildirimini yerinde teyit et ya da reddet")
def verify_incident(building_id: str, incident_id: str, data: sc.VerificationIn,
                    grant: Grant = Depends(building_permission(Action.INCIDENT_VERIFY)),
                    ctx: AuthContext = Depends(current_auth), s: Session = Depends(get_db)):
    r = s.get(IncidentReport, incident_id)
    if r is None or r.building_id != grant.building.id:
        raise HTTPException(404, "Bildirim bulunamadı")
    if r.source == IncidentSource.RESCUE_TEAM:
        raise HTTPException(409, "Ekip bildirimi zaten teyitli; düzeltme için yeni bildirim "
                                 "gönderin.")
    now = auth_now()
    r.verification = Verification(data.status)
    r.verified_by_user_id, r.verified_at, r.updated_at = ctx.user.id, now, now
    s.commit()
    return _out(r, s, ctx.user.id, show_note=True)


# --- ekip öncelik özeti --------------------------------------------------------------

RAISES = {IncidentKind.COLLAPSE: "collapse", IncidentKind.HEAVY_DAMAGE: "heavy_damage",
          IncidentKind.SOUND_HEARD: "sound_heard"}
ORDER = {"high": 0, "medium": 1, "normal": 2, "low": 3}


def _brief(r: IncidentReport) -> sc.IncidentBrief:
    return sc.IncidentBrief(id=r.id, kind=r.kind, source=r.source, verification=r.verification,
                            people_count=r.people_count, reported_at=r.reported_at)


def _incident_reasons(incidents: list[IncidentReport]) -> tuple[list[str], list[str]]:
    """(yüksek, orta) öncelik nedenleri. Reddedilen bildirim önceliği etkilemez."""
    high, medium = [], []
    for r in incidents:
        name = RAISES.get(r.kind)
        if name is None or r.verification == Verification.REJECTED:
            continue
        if r.verification == Verification.CONFIRMED:
            high.append(f"{name}_confirmed")
        else:
            medium.append(f"{name}_unverified")
    return high, medium


def _priority(high: list[str], medium: list[str], normal: list[str]) -> sc.AreaPriority:
    reasons = list(dict.fromkeys(high + medium + normal))
    level = "high" if high else "medium" if medium else "normal" if normal else "low"
    return sc.AreaPriority(priority=level, reasons=reasons)


def _apartment(a: AptState, incidents: list[IncidentReport]) -> sc.ApartmentPriority:
    st = [p.status for p in a.people]
    n = {k: st.count(k) for k in ("safe", "probably_safe", "needs_help", "not_in_building",
                                  "no_response", "danger")}
    pending = (sum(1 for p in a.people if p.source == ReporterRole.NEIGHBOR.value)
               + a.neighbor_count)
    high, medium = _incident_reasons(incidents)
    if n["needs_help"]:
        high.insert(0, "needs_help")
    if n["danger"]:
        medium.append("auto_danger")
    normal = (["pending_statements"] if pending else []) + (["no_response"] if n["no_response"]
                                                            else [])
    pr = _priority(high, medium, normal)
    return sc.ApartmentPriority(
        priority=pr.priority, reasons=pr.reasons, floor_number=a.floor.floor_number,
        floor_label=a.floor.label, apartment_number=a.apartment.apartment_number,
        facade=a.apartment.facade, registered=bool(a.people), people=len(a.people),
        needs_help=n["needs_help"], danger=n["danger"], no_response=n["no_response"],
        safe=n["safe"], probably_safe=n["probably_safe"], not_in_building=n["not_in_building"],
        pending_statements=pending, incidents=[_brief(r) for r in incidents])


@router.get("/buildings/{building_id}/team-summary", response_model=sc.TeamSummaryOut,
            summary="Ekip: bina öncelik özeti (kat/daire; isim, telefon, sağlık yok)")
def team_summary(building_id: str,
                 grant: Grant = Depends(building_permission(Action.TEAM_SUMMARY_VIEW)),
                 s: Session = Depends(get_db), settings: Settings = Depends(get_settings)):
    now, ev = auth_now(), grant.event
    apts = compute(s, grant.building.id, ev, now, settings.rollcall_danger_minutes)
    incidents = list(s.scalars(
        select(IncidentReport).where(
            IncidentReport.building_id == grant.building.id,
            or_(IncidentReport.event_id == ev.id,
                (IncidentReport.event_id.is_(None))
                & (IncidentReport.received_at >= ev.started_at - PRE_EVENT_WINDOW)))
        .order_by(IncidentReport.reported_at)))

    by_apt: dict[str, list[IncidentReport]] = {}
    by_floor: dict[str, list[IncidentReport]] = {}
    general: list[IncidentReport] = []
    for r in incidents:
        if r.apartment_id:
            by_apt.setdefault(r.apartment_id, []).append(r)
        elif r.floor_id:
            by_floor.setdefault(r.floor_id, []).append(r)
        else:
            general.append(r)

    rows = [_apartment(a, by_apt.get(aid, [])) for aid, a in apts.items()]
    rows.sort(key=lambda r: (ORDER[r.priority], -r.needs_help, r.floor_number,
                             r.apartment_number))
    floors = []
    for floor in s.scalars(select(Floor).where(Floor.id.in_(by_floor)).order_by(
            Floor.floor_number)):
        fi = by_floor[floor.id]
        pr = _priority(*_incident_reasons(fi), [])
        floors.append(sc.FloorPriority(priority=pr.priority, reasons=pr.reasons,
                                       floor_number=floor.floor_number, floor_label=floor.label,
                                       incidents=[_brief(r) for r in fi]))
    floors.sort(key=lambda f: (ORDER[f.priority], f.floor_number))
    bp = _priority(*_incident_reasons(general), [])

    totals = sc.Totals(
        people=sum(r.people for r in rows), needs_help=sum(r.needs_help for r in rows),
        danger=sum(r.danger for r in rows), no_response=sum(r.no_response for r in rows),
        pending_statements=sum(r.pending_statements for r in rows),
        incidents_unverified=sum(r.verification == Verification.UNVERIFIED for r in incidents),
        incidents_confirmed=sum(r.verification == Verification.CONFIRMED for r in incidents),
        incidents_rejected=sum(r.verification == Verification.REJECTED for r in incidents))
    return sc.TeamSummaryOut(
        event=EventOut.model_validate(ev), generated_at=now,
        danger_after_minutes=settings.rollcall_danger_minutes, totals=totals,
        building=sc.BuildingPriority(priority=bp.priority, reasons=bp.reasons,
                                     incidents=[_brief(r) for r in general]),
        floors=floors, apartments=rows)
