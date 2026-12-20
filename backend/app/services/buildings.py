"""Bina kurulumu, taslak/doğrulanmış süreci (1.9), daire kodları, boşaltma, yıllık kontrol.

- Doğrulanmış bina adresi kilitler; doğrulanmamış bina kilitlemez. Aynı adreste birden
  fazla taslak açılabilir. Önce 3 farklı dairesi katılan doğrulanır, diğer taslaklar silinir.
- 7 günde 3 daire katılmayan taslak kendiliğinden silinir.
- Bir hesabın aynı anda en fazla 1 taslağı; saatte en fazla 3 bina açma denemesi.
- Yönetici oda ve kişi bilgisini hiç görmez.
"""

from __future__ import annotations

import secrets
from datetime import datetime, timedelta

from fastapi import HTTPException
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from algorithm.engine.geo import haversine_m
from app.models import tables as t
from app.core.codes import address_key, new_invite_code
from app.schemas.requests import AddressIn, BuildingIn
from app.core.templates import template_rooms

from .common import FACADE_LETTER, audit, disaster_mode, unit_member_ids

DRAFT_LIFETIME_DAYS = 7
VERIFY_MIN_UNITS = 3
MAX_ACTIVE_DRAFTS = 1
MAX_CREATE_PER_HOUR = 3
DUPLICATE_RADIUS_M = 20
VACATE_WAIT_H = 48


def _key(a: AddressIn) -> str:
    return address_key(a.province, a.district, a.neighborhood, a.street, a.door_no)


def expire_drafts(s: Session, now: datetime) -> int:
    ids = list(s.scalars(select(t.Building.id).where(t.Building.status == "draft",
                                                    t.Building.expires_at < now)))
    for bid in ids:
        s.delete(s.get(t.Building, bid))
    if ids:
        s.flush()
    return len(ids)


def _verified_near(s: Session, lat: float, lng: float, radius: float) -> list[t.Building]:
    out = []
    for b in s.scalars(select(t.Building).where(t.Building.status == "verified")):
        if haversine_m(lat, lng, b.lat, b.lng) <= radius:
            out.append(b)
    return out


def lookup(s: Session, addr: AddressIn, lat: float | None, lng: float | None, now: datetime) -> dict:
    expire_drafts(s, now)
    key = _key(addr)
    same = list(s.scalars(select(t.Building).where(t.Building.address_key == key)))
    verified = next((b for b in same if b.status == "verified"), None)
    near = _verified_near(s, lat, lng, DUPLICATE_RADIUS_M) if lat is not None and lng is not None else []
    if verified or near:
        b = verified or near[0]
        return {"state": "verified", "address_key": key, "building": {"id": b.id, "name": b.name},
                "message": "Bu bina kayıtlı; yöneticisinden daire kodunu isteyin."}
    drafts = [b for b in same if b.status == "draft"]
    if drafts:
        return {"state": "draft", "address_key": key, "drafts": len(drafts),
                "message": "Bu adreste doğrulanmamış bir taslak var. Siz de açabilirsiniz; "
                           "önce 3 dairesi katılan bina doğrulanır."}
    return {"state": "empty", "address_key": key}


def _unit_labels(units) -> list[str]:
    labels, seen = [], {}
    for u in units:
        base = f"{u.floor}{FACADE_LETTER[u.facade]}"
        seen[base] = seen.get(base, 0) + 1
        labels.append(base if seen[base] == 1 else f"{base}{seen[base]}")
    return labels


def _unique_code(s: Session) -> str:
    while True:
        code = new_invite_code()
        if s.scalar(select(t.Unit.id).where(t.Unit.invite_code == code)) is None:
            return code


def create_building(s: Session, account: t.Account, data: BuildingIn, now: datetime) -> t.Building:
    expire_drafts(s, now)
    attempts = s.scalar(select(func.count()).select_from(t.AuditLog).where(
        t.AuditLog.actor == f"account:{account.id}", t.AuditLog.action == "building_create_attempt",
        t.AuditLog.ts > now - timedelta(hours=1)))
    if attempts >= MAX_CREATE_PER_HOUR:
        raise HTTPException(429, "Saatte en fazla 3 bina açma denemesi yapılabilir.")
    audit(s, f"account:{account.id}", "building_create_attempt", now)
    s.commit()   # deneme, aşağıdaki ret durumlarında da sayılır

    drafts = s.scalar(select(func.count()).select_from(t.Building).where(
        t.Building.admin_account_id == account.id, t.Building.status == "draft"))
    if drafts >= MAX_ACTIVE_DRAFTS:
        raise HTTPException(409, "Aynı anda en fazla 1 taslak binanız olabilir.")

    key = _key(data.address)
    if s.scalar(select(t.Building.id).where(t.Building.address_key == key,
                                            t.Building.status == "verified")) \
            or _verified_near(s, data.lat, data.lng, DUPLICATE_RADIUS_M):
        raise HTTPException(409, "Bu bina kayıtlı; yöneticisinden daire kodunu isteyin.")

    a = data.address
    b = t.Building(
        id=f"b-{secrets.token_hex(5)}", name=data.name, province=a.province, district=a.district,
        neighborhood=a.neighborhood, street=a.street, door_no=a.door_no, address_key=key,
        lat=data.lat, lng=data.lng, floors=data.floors, status="draft", admin_account_id=account.id,
        created_at=now, expires_at=now + timedelta(days=DRAFT_LIFETIME_DAYS),
    )
    s.add(b)
    s.flush()
    ordered = sorted(data.units, key=lambda u: (u.floor, ["north", "east", "south", "west"].index(u.facade)))
    positions: dict[int, int] = {}
    for u, label in zip(ordered, _unit_labels(ordered)):
        positions[u.floor] = positions.get(u.floor, 0) + 1
        unit = t.Unit(id=f"{b.id}-{label}", building_id=b.id, label=label, floor=u.floor,
                      position=positions[u.floor], facade=u.facade,
                      street_side="street" if u.facade == "north" else "back",
                      unit_type=u.type, invite_code=_unique_code(s))
        s.add(unit)
        s.flush()
        for i, (name, kind) in enumerate(template_rooms(u.type)):
            s.add(t.Room(id=f"{unit.id}-r{i + 1}", unit_id=unit.id, name=name, kind=kind,
                         side=None, position=i))
    audit(s, f"account:{account.id}", "building_created", now, b.id)
    s.flush()
    return b


def maybe_verify(s: Session, b: t.Building, now: datetime) -> bool:
    """3 farklı dairesi katılan taslak doğrulanır, aynı adresteki rakip taslaklar silinir."""
    if b.status != "draft":
        return False
    joined = s.scalar(
        select(func.count(func.distinct(t.PersonUnit.unit_id)))
        .join(t.Unit, t.Unit.id == t.PersonUnit.unit_id).where(t.Unit.building_id == b.id))
    if joined < VERIFY_MIN_UNITS:
        return False
    if s.scalar(select(t.Building.id).where(t.Building.address_key == b.address_key,
                                            t.Building.status == "verified")):
        return False  # adres başka bir doğrulanmış binada; bu taslak süresi dolunca silinir
    rivals = list(s.scalars(select(t.Building).where(
        t.Building.address_key == b.address_key, t.Building.status == "draft", t.Building.id != b.id)))
    for r in rivals:
        audit(s, "system", "draft_deleted_rival", now, r.id, {"winner": b.id})
        s.delete(r)
    s.flush()
    b.status = "verified"
    b.verified_at = now
    b.expires_at = None
    try:
        s.flush()
    except IntegrityError:  # pragma: no cover - eşzamanlı doğrulama
        s.rollback()
        return False
    audit(s, "system", "building_verified", now, b.id)
    return True


# --- Yönetici görünümü (oda ve kişi bilgisi yok) -----------------------------------

def admin_units(s: Session, b: t.Building, now: datetime) -> list[dict]:
    """Yalnızca kayıt durumu. Oda, kişi sayısı, takma ad dönmez (test 25)."""
    out = []
    for u in b.units:
        pending = s.scalar(select(t.VacateRequest).where(
            t.VacateRequest.unit_id == u.id, t.VacateRequest.status == "pending"))
        out.append({
            "id": u.id, "label": u.label, "floor": u.floor, "facade": u.facade, "type": u.unit_type,
            "code": u.invite_code,
            "registered": bool(unit_member_ids(s, u.id)),
            "plan_completed": u.plan_completed_at is not None,
            "check_due": u.next_check_at is None or now >= u.next_check_at,
            "last_confirmed_at": u.last_confirmed_at,
            "vacate_pending_until": pending.effective_at if pending else None,
        })
    return out


def regenerate_code(s: Session, unit: t.Unit, account: t.Account, now: datetime) -> str:
    unit.invite_code = _unique_code(s)
    audit(s, f"account:{account.id}", "code_regenerated", now, unit.id)
    return unit.invite_code


def request_vacate(s: Session, unit: t.Unit, account: t.Account, now: datetime) -> t.VacateRequest:
    b = unit.building
    if b.status != "verified":
        raise HTTPException(409, "Doğrulanmamış binada daire boşaltılamaz.")
    if disaster_mode(s, b.id):
        raise HTTPException(409, "Afet modunda daire boşaltma kilitlidir.")
    existing = s.scalar(select(t.VacateRequest).where(
        t.VacateRequest.unit_id == unit.id, t.VacateRequest.status == "pending"))
    if existing:
        return existing
    vr = t.VacateRequest(id=f"v-{secrets.token_hex(5)}", unit_id=unit.id, requested_by=account.id,
                         requested_at=now, effective_at=now + timedelta(hours=VACATE_WAIT_H),
                         status="pending")
    s.add(vr)
    audit(s, f"account:{account.id}", "vacate_requested", now, unit.id)
    return vr


def object_vacate(s: Session, vr: t.VacateRequest, person_id: str, now: datetime) -> None:
    if person_id not in unit_member_ids(s, vr.unit_id):
        raise HTTPException(403, "Yalnızca o dairenin sakinleri itiraz edebilir")
    if vr.status != "pending":
        raise HTTPException(409, "Bu boşaltma isteği artık beklemede değil")
    vr.status = "objected"
    audit(s, f"person:{person_id}", "vacate_objected", now, vr.unit_id)


def process_vacates(s: Session, now: datetime) -> int:
    done = 0
    due = list(s.scalars(select(t.VacateRequest).where(
        t.VacateRequest.status == "pending", t.VacateRequest.effective_at <= now)))
    for vr in due:
        unit = s.get(t.Unit, vr.unit_id)
        if unit is None or disaster_mode(s, unit.building_id):
            continue
        vacate_now(s, unit, now)
        vr.status = "done"
        audit(s, f"account:{vr.requested_by}", "vacated", now, unit.id)
        done += 1
    if done:
        s.flush()
    return done


def vacate_now(s: Session, unit: t.Unit, now: datetime) -> None:
    """Dairedeki tüm kişi ve oda bilgileri silinir; eski kod geçersiz olur, yeni kod üretilir."""
    members = unit_member_ids(s, unit.id)
    s.execute(delete(t.PersonUnit).where(t.PersonUnit.unit_id == unit.id))
    s.execute(delete(t.Guest).where(t.Guest.unit_id == unit.id))
    s.flush()
    for pid in members:
        p = s.get(t.Person, pid)
        if p is None:
            continue
        if not s.scalar(select(t.PersonUnit.unit_id).where(t.PersonUnit.person_id == pid)):
            s.delete(p)
        else:
            if p.active_unit_id == unit.id:
                p.active_unit_id = None
            if p.night_room_id and p.night_room_id.startswith(unit.id):
                p.night_room_id = None
    for r in unit.rooms:
        r.side = None
    unit.responsible_person_id = None
    unit.plan_completed_at = None
    unit.last_confirmed_at = None
    unit.next_check_at = None
    unit.invite_code = _unique_code(s)

