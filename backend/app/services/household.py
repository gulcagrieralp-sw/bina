"""Hane: profil, kroki, telefonsuz kişi, özel durumlar, sağlık onayı, ayrılma, hesabı silme,
'şu an neredesin', misafir, 6 aylık kontrol.

Herkes yalnızca kendi kapsamını siler: kişi kendini, hane sorumlusu telefonsuz kişiyi,
yönetici daireyi (boşaltma). Yönetici tek bir kişiyi silemez.
"""

from __future__ import annotations

import secrets
from datetime import datetime, timedelta

from fastapi import HTTPException
from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from algorithm.engine.config import GUEST_DEFAULT_HOURS
from app.models import tables as t
from app.schemas.requests import GuestIn, HealthConsentIn, NeedsIn, PlacementIn, PlanIn, ProfileIn

from .common import audit, auto_labels, person_needs, person_unit_ids, unit_member_ids, unit_title

CONSENT_REQUIRED = "Sağlık bilgisi (yatalak, tekerlekli sandalye, oksijen cihazı) için önce açık onay verin"


def require_person(device: t.Device) -> str:
    if not device.person_id:
        raise HTTPException(403, "Önce daire kodunuzla katılın")
    return device.person_id


def require_member(s: Session, person_id: str, unit_id: str) -> t.Unit:
    unit = s.get(t.Unit, unit_id)
    if unit is None or person_id not in unit_member_ids(s, unit_id):
        raise HTTPException(403, "Bu dairenin sakini değilsiniz")
    return unit


def require_responsible(s: Session, person_id: str, unit_id: str) -> t.Unit:
    unit = require_member(s, person_id, unit_id)
    if unit.responsible_person_id != person_id:
        raise HTTPException(403, "Bu işlem yalnızca hane sorumlusu içindir")
    return unit


def require_caretaker(s: Session, actor_id: str, target_id: str) -> t.Person:
    """Kişi kendi bilgisini; hane üyesi aynı hanedeki telefonsuz kişinin bilgisini düzenler."""
    target = s.get(t.Person, target_id)
    if target is None:
        raise HTTPException(404, "Kişi bulunamadı")
    if actor_id == target_id:
        return target
    shared = set(person_unit_ids(s, actor_id)) & set(person_unit_ids(s, target_id))
    if not shared or target.has_phone:
        raise HTTPException(403, "Yalnızca kendi bilginizi ya da hanenizdeki telefonsuz kişinin "
                                 "bilgisini düzenleyebilirsiniz")
    return target


def _room_owner(s: Session, room_id: str | None, unit_ids: list[str]) -> None:
    if room_id is None:
        return
    room = s.get(t.Room, room_id)
    if room is None or room.unit_id not in unit_ids:
        raise HTTPException(422, "Seçilen oda bu daireye ait değil")


def person_public(s: Session, p: t.Person, label: str | None = None) -> dict:
    """Kişinin kendisine ve aynı hanedekilere gösterilen bilgisi (isim dahil)."""
    return {
        "id": p.id, "age_group": p.age_group, "display_name": p.display_name,
        "label": label or p.display_name, "has_phone": p.has_phone,
        "needs": person_needs(s, p.id), "health_consent_at": p.health_consent_at,
        "night_room_id": p.night_room_id,
        "resources": sorted(s.scalars(select(t.Resource.kind).where(t.Resource.person_id == p.id))),
    }


def check_status(u: t.Unit, now: datetime) -> dict:
    """6 aylık bilgi kontrolü (değişiklik notu 2, madde 8)."""
    due = u.next_check_at is None or now >= u.next_check_at
    return {"last_confirmed_at": u.last_confirmed_at, "next_check_at": u.next_check_at,
            "due": due}


def me(s: Session, device: t.Device, now: datetime) -> dict:
    # key_registered=false: sunucu bu cihazın açık anahtarını bilmiyor (ör. demo sıfırlandı);
    # telefon imzalı bildirim gönderemez, yeniden bağlanmalı
    out: dict = {"device_id": device.id, "key_registered": device.public_key is not None,
                 "person": None, "units": []}
    if not device.person_id:
        return out
    p = s.get(t.Person, device.person_id)
    out["person"] = person_public(s, p) | {
        "placement": {"mode": p.active_mode, "unit_id": p.active_unit_id,
                      "selected_at": p.active_selected_at, "until": p.active_until},
    }
    for uid in person_unit_ids(s, p.id):
        u = s.get(t.Unit, uid)
        b = u.building
        pu = s.get(t.PersonUnit, (p.id, uid))
        members = [m for m in (s.get(t.Person, x) for x in unit_member_ids(s, uid)) if m]
        labels = auto_labels(members)
        pending = s.scalar(select(t.VacateRequest).where(
            t.VacateRequest.unit_id == uid, t.VacateRequest.status == "pending"))
        out["units"].append({
            "unit_id": u.id, "label": u.label, "title": unit_title(u), "type": u.unit_type,
            "building": {"id": b.id, "name": b.name, "status": b.status, "lat": b.lat, "lng": b.lng,
                         "synthetic": b.synthetic},
            "place_label": pu.label, "is_responsible": u.responsible_person_id == p.id,
            "members": [person_public(s, m, labels[m.id]) for m in members],
            "rooms": [{"id": r.id, "name": r.name, "kind": r.kind, "side": r.side} for r in u.rooms],
            "check": check_status(u, now),
            "vacate_request": {"id": pending.id, "effective_at": pending.effective_at} if pending else None,
        })
    return out


def update_profile(s: Session, person_id: str, data: ProfileIn) -> t.Person:
    p = s.get(t.Person, person_id)
    if data.age_group is not None:
        p.age_group = data.age_group
    if data.display_name is not None:
        p.display_name = data.display_name or None
    if data.night_room_id is not None:
        _room_owner(s, data.night_room_id, person_unit_ids(s, person_id))
        p.night_room_id = data.night_room_id
    if data.resources is not None:
        s.execute(delete(t.Resource).where(t.Resource.person_id == person_id))
        for kind in sorted(set(data.resources)):
            s.add(t.Resource(person_id=person_id, kind=kind))
    return p


def _confirm(unit: t.Unit, now: datetime) -> None:
    unit.last_confirmed_at = now
    unit.next_check_at = now + timedelta(days=t.CHECK_INTERVAL_DAYS)


def update_plan(s: Session, person_id: str, unit_id: str, data: PlanIn, now: datetime) -> None:
    """Hane krokisi: oda tarafları ve telefonsuz kişiler (has_phone=false)."""
    unit = require_responsible(s, person_id, unit_id)
    rooms = {r.id: r for r in unit.rooms}
    for r in data.rooms:
        if r.id not in rooms:
            raise HTTPException(422, "Oda bu daireye ait değil")
        rooms[r.id].side = r.side
    for item in data.phoneless:
        _room_owner(s, item.night_room_id, [unit.id])
        if item.id:
            p = s.get(t.Person, item.id)
            if p is None or p.has_phone or unit.id not in person_unit_ids(s, p.id):
                raise HTTPException(422, "Yalnızca bu hanedeki telefonsuz kişiler düzenlenebilir")
        else:
            p = t.Person(id=f"p-{secrets.token_hex(6)}", has_phone=False, active_mode="building",
                         active_unit_id=unit.id, active_selected_at=now, created_at=now,
                         age_group=item.age_group)
            s.add(p)
            s.flush()
            s.add(t.PersonUnit(person_id=p.id, unit_id=unit.id, joined_at=now))
        p.age_group = item.age_group
        p.display_name = item.display_name or None
        p.night_room_id = item.night_room_id
    unit.plan_completed_at = now
    _confirm(unit, now)            # kroki kaydı 6 aylık kontrolü de onaylar


def set_needs(s: Session, actor_id: str, target_id: str, data: NeedsIn) -> list[str]:
    """Özel durumlar. Sağlık bilgisi health_consent_at boşsa reddedilir (422); evcil hayvan
    onay gerektirmez."""
    target = require_caretaker(s, actor_id, target_id)
    needs = sorted(set(data.needs))
    if any(n in t.HEALTH_NEEDS for n in needs) and target.health_consent_at is None:
        raise HTTPException(422, CONSENT_REQUIRED)
    s.execute(delete(t.PersonNeed).where(t.PersonNeed.person_id == target_id))
    for n in needs:
        s.add(t.PersonNeed(person_id=target_id, need=n))
    s.flush()
    return needs


def health_consent(s: Session, actor_id: str, data: HealthConsentIn, now: datetime) -> t.Person:
    """Onay verilince zaman damgası yazılır; geri çekilince sağlık kayıtları silinir."""
    target = require_caretaker(s, actor_id, data.person_id or actor_id)
    if data.consent:
        target.health_consent_at = target.health_consent_at or now
        audit(s, f"person:{actor_id}", "health_consent_given", now, target.id)
    else:
        target.health_consent_at = None
        s.execute(delete(t.PersonNeed).where(t.PersonNeed.person_id == target.id,
                                             t.PersonNeed.need.in_(t.HEALTH_NEEDS)))
        audit(s, f"person:{actor_id}", "health_consent_withdrawn", now, target.id)
    s.flush()
    return target


def anonymize_reports(s: Session, where, now: datetime) -> int:
    """Bildirimde kişi ve cihaz boşaltılır; durum ve zaman kalır."""
    res = s.execute(update(t.Report).where(where).values(
        subject_person_id=None, reporter_device_id=None, signature=None, anonymized_at=now))
    return res.rowcount or 0


def delete_me(s: Session, device: t.Device, now: datetime) -> dict:
    """'Hesabımı sil': kişi, cihaz ve sağlık kayıtları silinir; kişinin bildirimleri (kendisi
    hakkında olanlar ve onun gönderdikleri) anonimleştirilir. Telefonsuz hane üyeleri hanede
    kalır; hane sorumluluğu telefonu olan başka bir üyeye geçer."""
    pid = device.person_id
    device_ids = [device.id]
    if pid:
        device_ids = list(s.scalars(select(t.Device.id).where(t.Device.person_id == pid))) or [device.id]
        if device.id not in device_ids:
            device_ids.append(device.id)
    n_reports = anonymize_reports(
        s, (t.Report.subject_person_id == pid) | t.Report.reporter_device_id.in_(device_ids)
        if pid else t.Report.reporter_device_id.in_(device_ids), now)
    s.execute(update(t.ExternalReport).where(t.ExternalReport.device_id.in_(device_ids))
              .values(device_id=None))
    if pid:
        for uid in person_unit_ids(s, pid):
            unit = s.get(t.Unit, uid)
            if unit.responsible_person_id == pid:
                unit.responsible_person_id = next(
                    (m for m in unit_member_ids(s, uid)
                     if m != pid and (pp := s.get(t.Person, m)) is not None and pp.has_phone), None)
        s.execute(delete(t.PersonNeed).where(t.PersonNeed.person_id == pid))
        s.execute(delete(t.PersonUnit).where(t.PersonUnit.person_id == pid))
        s.execute(delete(t.Resource).where(t.Resource.person_id == pid))
        s.execute(delete(t.Alert).where(t.Alert.person_id == pid))
        s.execute(delete(t.Signal).where(t.Signal.person_id == pid))
    s.execute(delete(t.Device).where(t.Device.id.in_(device_ids)))
    s.execute(delete(t.JoinAttempt).where(t.JoinAttempt.device_id.in_(device_ids)))
    if pid:
        s.execute(delete(t.Person).where(t.Person.id == pid))
    audit(s, "system", "account_deleted", now, None, {"reports_anonymized": n_reports})
    s.flush()
    return {"deleted": True, "reports_anonymized": n_reports}


def leave(s: Session, person_id: str, unit_id: str, now: datetime) -> None:
    """'Bu daireden ayrıldım': yalnızca kişinin kendi kaydı silinir."""
    unit = require_member(s, person_id, unit_id)
    s.execute(delete(t.PersonUnit).where(t.PersonUnit.person_id == person_id,
                                         t.PersonUnit.unit_id == unit_id))
    s.flush()
    if unit.responsible_person_id == person_id:
        unit.responsible_person_id = next(
            (m for m in sorted(unit_member_ids(s, unit_id))
             if (pp := s.get(t.Person, m)) is not None and pp.has_phone), None)
    p = s.get(t.Person, person_id)
    if p.night_room_id and p.night_room_id.startswith(unit_id):
        p.night_room_id = None
    if p.active_unit_id == unit_id:
        p.active_unit_id = next(iter(person_unit_ids(s, person_id)), None)
    audit(s, f"person:{person_id}", "left_unit", now, unit_id)


def remove_phoneless(s: Session, person_id: str, unit_id: str, target_id: str, now: datetime) -> None:
    require_responsible(s, person_id, unit_id)
    target = s.get(t.Person, target_id)
    if target is None or target_id not in unit_member_ids(s, unit_id):
        raise HTTPException(404, "Kişi bu hanede değil")
    if target.has_phone:
        raise HTTPException(403, "Telefonu olan kişi yalnızca kendisi ayrılabilir")
    s.execute(delete(t.PersonUnit).where(t.PersonUnit.person_id == target_id,
                                         t.PersonUnit.unit_id == unit_id))
    s.flush()
    if not person_unit_ids(s, target_id):
        anonymize_reports(s, t.Report.subject_person_id == target_id, now)
        s.delete(target)
    audit(s, f"person:{person_id}", "removed_phoneless", now, unit_id)


def set_placement(s: Session, person_id: str, data: PlacementIn, now: datetime) -> t.Person:
    p = s.get(t.Person, person_id)
    units = person_unit_ids(s, person_id)
    if data.mode == "building":
        if data.unit_id not in units:
            raise HTTPException(422, "Seçilen yer kayıtlı binalarınızdan biri olmalı")
        p.active_unit_id, p.active_until = data.unit_id, data.until
    else:
        if data.until is not None and data.until <= now:
            raise HTTPException(422, "Bitiş zamanı gelecekte olmalı")
        p.active_until = data.until or (now + timedelta(hours=GUEST_DEFAULT_HOURS)
                                        if data.mode == "guest" else None)
    p.active_mode = data.mode
    p.active_selected_at = now
    return p


def add_guests(s: Session, person_id: str, unit_id: str, data: GuestIn, now: datetime) -> t.Guest:
    require_member(s, person_id, unit_id)
    g = t.Guest(id=f"g-{secrets.token_hex(5)}", unit_id=unit_id, count=data.count,
                until=now + timedelta(hours=data.hours))
    s.add(g)
    return g


def confirm(s: Session, person_id: str, unit_id: str, now: datetime) -> t.Unit:
    """6 aylık kontrol: 'Hane bilgileri güncel'."""
    unit = require_member(s, person_id, unit_id)
    _confirm(unit, now)
    return unit
