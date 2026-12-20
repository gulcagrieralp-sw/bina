"""FastAPI bağımlılıkları: veritabanı oturumu, cihaz ve hesap kimliği.

İki ayrı başlık kullanılır; aynı telefon hem sakin cihazı hem yönetici hesabı olabilir:
  X-Device-Token: cihaz belirteci (/devices/register döner)
  Authorization: Bearer <hesap belirteci> (/auth/verify döner)
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import datetime

from fastapi import Depends, Header, HTTPException, Request
from sqlalchemy.orm import Session

from . import clock
from app.models import tables as t
from .security import read_token
from .settings import Settings

DEVICE_TOKEN_TTL = 365 * 24 * 3600
ACCOUNT_TOKEN_TTL = 30 * 24 * 3600


def get_settings(request: Request) -> Settings:
    return request.app.state.settings


def get_db(request: Request) -> Iterator[Session]:
    s = request.app.state.factory()
    try:
        yield s
    except Exception:
        s.rollback()
        raise
    finally:
        s.close()


def now() -> datetime:
    return clock.now()


def _device(s: Session, settings: Settings, token: str | None) -> t.Device | None:
    if not token:
        return None
    device_id = read_token(settings.secret_key, token, "device")
    return s.get(t.Device, device_id) if device_id else None


def current_device(
    s: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    x_device_token: str | None = Header(default=None),
) -> t.Device:
    device = _device(s, settings, x_device_token)
    if device is None:
        raise HTTPException(401, "Cihaz tanınmadı; uygulamayı yeniden açın")
    device.last_seen_at = clock.now()
    return device


def optional_device(
    s: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    x_device_token: str | None = Header(default=None),
) -> t.Device | None:
    return _device(s, settings, x_device_token)


def _account(s: Session, settings: Settings, authorization: str | None) -> t.Account | None:
    if not authorization or not authorization.lower().startswith("bearer "):
        return None
    account_id = read_token(settings.secret_key, authorization[7:].strip(), "account")
    return s.get(t.Account, account_id) if account_id else None


def optional_account(
    s: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    authorization: str | None = Header(default=None),
) -> t.Account | None:
    return _account(s, settings, authorization)


def current_account(account: t.Account | None = Depends(optional_account)) -> t.Account:
    if account is None:
        raise HTTPException(401, "Giriş yapmanız gerekiyor")
    return account


def admin_account(account: t.Account = Depends(current_account)) -> t.Account:
    if account.role != "admin":
        raise HTTPException(403, "Bu işlem yalnızca bina yöneticisi içindir")
    return account


def team_account(account: t.Account = Depends(current_account)) -> t.Account:
    if account.role != "team":
        raise HTTPException(403, "Bu işlem yalnızca yetkili ekip hesabı içindir")
    return account
