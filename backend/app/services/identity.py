"""Kimlik: cihaz kaydı, daire koduyla katılma, yönetici e-posta bağlantısı.

SMS ve şifre yoktur. Sakin, yöneticinin verdiği 8 karakterli daire koduyla katılır ve
otomatik olarak o daireye bağlanır (kat ya da daire seçmez). 5 yanlış denemede 10 dk kilit.
"""

from __future__ import annotations

import logging
import secrets
from datetime import datetime, timedelta

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import tables as t
from app.core.codes import normalize_code
from app.core.security import device_id_from_jwk, hash_token
from app.core.settings import Settings

from .buildings import maybe_verify
from .common import audit

log = logging.getLogger("bina_karti")

JOIN_MAX_FAILS = 5
JOIN_LOCK_MIN = 10
MAGIC_LINK_TTL_MIN = 15


def register_device(s: Session, jwk: dict, now: datetime) -> t.Device:
    try:
        device_id = device_id_from_jwk(jwk)
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
    device = s.get(t.Device, device_id)
    if device is None:
        device = t.Device(id=device_id, public_key=_jwk_text(jwk), created_at=now, last_seen_at=now)
        s.add(device)
    return device


def _jwk_text(jwk: dict) -> str:
    import json

    from app.core.security import canonical_jwk

    return json.dumps(canonical_jwk(jwk), sort_keys=True)


def join_locked_until(s: Session, device_id: str, now: datetime) -> datetime | None:
    since = now - timedelta(minutes=JOIN_LOCK_MIN)
    fails = list(s.scalars(
        select(t.JoinAttempt.ts)
        .where(t.JoinAttempt.device_id == device_id, t.JoinAttempt.ts > since,
               t.JoinAttempt.success.is_(False))
        .order_by(t.JoinAttempt.ts)
    ))
    if len(fails) >= JOIN_MAX_FAILS:
        return fails[-JOIN_MAX_FAILS] + timedelta(minutes=JOIN_LOCK_MIN)
    return None


def join(s: Session, device: t.Device, raw_code: str, now: datetime) -> tuple[t.Unit, t.Person]:
    locked = join_locked_until(s, device.id, now)
    if locked:
        minutes = max(1, int((locked - now).total_seconds() // 60) + 1)
        raise HTTPException(429, f"Çok fazla yanlış deneme. {minutes} dakika sonra tekrar deneyin.")

    code = normalize_code(raw_code)
    unit = s.scalar(select(t.Unit).where(t.Unit.invite_code == code)) if code else None
    if unit is None:
        s.add(t.JoinAttempt(device_id=device.id, ts=now, success=False))
        s.commit()
        raise HTTPException(404, "Daire kodu geçersiz. Kodu yöneticinizden kontrol edin.")

    person = s.get(t.Person, device.person_id) if device.person_id else None
    if person is None:
        person = t.Person(id=f"p-{secrets.token_hex(6)}", age_group="adult", has_phone=True,
                          active_mode="building", active_unit_id=unit.id,
                          active_selected_at=now, created_at=now)
        s.add(person)
        s.flush()
        device.person_id = person.id

    if s.get(t.PersonUnit, (person.id, unit.id)) is None:
        s.add(t.PersonUnit(person_id=person.id, unit_id=unit.id, joined_at=now))
        audit(s, f"device:{device.id}", "join", now, unit.id)
    if person.active_unit_id is None:
        person.active_unit_id = unit.id
        person.active_selected_at = now
    if unit.responsible_person_id is None:
        unit.responsible_person_id = person.id   # ilk katılan hane sorumlusu olur
    s.add(t.JoinAttempt(device_id=device.id, ts=now, success=True))
    s.flush()
    maybe_verify(s, unit.building, now)
    return unit, person


# --- Yönetici girişi ---------------------------------------------------------------

def request_magic_link(s: Session, settings: Settings, email: str, now: datetime) -> str | None:
    token = secrets.token_urlsafe(24)
    s.add(t.MagicLink(token_hash=hash_token(token), email=email.lower(),
                      expires_at=now + timedelta(minutes=MAGIC_LINK_TTL_MIN)))
    link = f"{settings.base_url}/#/giris?token={token}"
    if settings.magic_link_mode == "console":
        log.warning("GİRİŞ BAĞLANTISI (%s): %s", email, link)
        print(f"\n=== Giriş bağlantısı ({email}) ===\n{link}\n", flush=True)
        return link
    return None  # gerçek e-posta gönderimi yol haritasında


def verify_magic_link(s: Session, token: str, now: datetime) -> t.Account:
    ml = s.get(t.MagicLink, hash_token(token))
    if ml is None or ml.used_at is not None or ml.expires_at < now:
        raise HTTPException(400, "Giriş bağlantısı geçersiz ya da süresi dolmuş")
    ml.used_at = now
    account = s.scalar(select(t.Account).where(func.lower(t.Account.email) == ml.email))
    if account is None:
        account = t.Account(id=f"acc-{secrets.token_hex(6)}", email=ml.email, role="admin", created_at=now)
        s.add(account)
    return account
