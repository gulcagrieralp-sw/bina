"""Servis katmanının ortak yardımcıları."""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Iterable
from datetime import datetime

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import tables as t

FACADE_LETTER = {"north": "K", "south": "G", "east": "D", "west": "B"}
FACADE_TR = {"north": "kuzey", "south": "güney", "east": "doğu", "west": "batı"}
AGE_TR = {"adult": "yetişkin", "child": "çocuk", "baby": "bebek", "elderly": "yaşlı"}
AGE_LABEL = {"adult": "Yetişkin", "child": "Çocuk", "baby": "Bebek", "elderly": "Yaşlı"}
NEED_TR = {"bedridden": "yatalak", "wheelchair": "tekerlekli sandalye", "oxygen": "oksijen cihazı",
           "pet": "evcil hayvan"}
SIDE_TR = {"street": "sokak", "back": "arka"}


def audit(s: Session, actor: str, action: str, now: datetime, target: str | None = None,
          detail: dict | None = None) -> None:
    s.add(t.AuditLog(ts=now, actor=actor, action=action, target=target,
                     detail=json.dumps(detail, ensure_ascii=False) if detail else None))


def access_log(s: Session, action: str, now: datetime, building_id: str | None,
               device: t.Device | None = None, account: t.Account | None = None) -> None:
    """Devir özeti ve ekip paneli erişimleri (değişiklik notu 2, madde 10)."""
    s.add(t.AccessLog(action=action, ts=now, building_id=building_id,
                      device_id=device.id if device else None,
                      team_user_id=account.id if account else None))


def touch(s: Session, building_ids: Iterable[str], now: datetime) -> None:
    """Binanın durumu değişti: /state?since= ve 'son güncelleme' satırı bunu kullanır."""
    for bid in set(building_ids):
        b = s.get(t.Building, bid)
        if b is not None:
            b.updated_at = now


def get_or_404(s: Session, model, key, message: str):
    obj = s.get(model, key)
    if obj is None:
        raise HTTPException(404, message)
    return obj


def active_event(s: Session, building_id: str) -> t.Event | None:
    return s.scalar(
        select(t.Event)
        .where(t.Event.building_id == building_id, t.Event.status == "active")
        .order_by(t.Event.started_at.desc())
    )


def last_event(s: Session, building_id: str) -> t.Event | None:
    return s.scalar(select(t.Event).where(t.Event.building_id == building_id)
                    .order_by(t.Event.started_at.desc()))


def any_active_event(s: Session) -> bool:
    return s.scalar(select(t.Event.id).where(t.Event.status == "active").limit(1)) is not None


def disaster_mode(s: Session, building_id: str) -> bool:
    ev = active_event(s, building_id)
    return ev is not None and not ev.is_drill


def person_unit_ids(s: Session, person_id: str) -> list[str]:
    return list(s.scalars(select(t.PersonUnit.unit_id).where(t.PersonUnit.person_id == person_id)))


def person_building_ids(s: Session, person_id: str) -> set[str]:
    return set(s.scalars(
        select(t.Unit.building_id).join(t.PersonUnit, t.PersonUnit.unit_id == t.Unit.id)
        .where(t.PersonUnit.person_id == person_id)
    ))


def unit_member_ids(s: Session, unit_id: str) -> list[str]:
    return list(s.scalars(select(t.PersonUnit.person_id).where(t.PersonUnit.unit_id == unit_id)
                          .order_by(t.PersonUnit.person_id)))


def unit_title(u: t.Unit) -> str:
    return f"{u.floor}. kat {FACADE_TR.get(u.facade, u.facade)}"


def require_building_admin(b: t.Building, account: t.Account) -> None:
    if b.admin_account_id != account.id:
        raise HTTPException(403, "Bu binanın yöneticisi değilsiniz")


def person_needs(s: Session, person_id: str) -> list[str]:
    return sorted(s.scalars(select(t.PersonNeed.need).where(t.PersonNeed.person_id == person_id)))


def auto_labels(persons: list[t.Person]) -> dict[str, str]:
    """İsim yoksa otomatik etiket: 'Yetişkin 1', 'Yetişkin 2', 'Bebek' (değişiklik notu 2, 5)."""
    totals = Counter(p.age_group for p in persons)
    seen: Counter = Counter()
    out = {}
    for p in sorted(persons, key=lambda x: (x.created_at, x.id)):
        seen[p.age_group] += 1
        base = AGE_LABEL.get(p.age_group, p.age_group)
        auto = base if totals[p.age_group] == 1 else f"{base} {seen[p.age_group]}"
        out[p.id] = p.display_name or auto
    return out


def age_summary(persons: Iterable[t.Person]) -> str:
    """Komşunun gördüğü özet: '2 yetişkin, 1 bebek'."""
    c = Counter(p.age_group for p in persons)
    order = ["adult", "elderly", "child", "baby"]
    return ", ".join(f"{c[a]} {AGE_TR[a]}" for a in order if c[a])
