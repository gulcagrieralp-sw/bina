"""WebSocket için durum üretici: /state ile aynı rol kuralları."""

from __future__ import annotations

from fastapi import HTTPException
from sqlalchemy.orm import sessionmaker

from app.core import clock
from app.models import tables as t
from app.core.notify import Auth, Forbidden
from app.core.security import read_token
from app.core.settings import Settings

from app.services import views


def make_builder(factory: sessionmaker, settings: Settings):
    def build(building_id: str, auth: Auth) -> dict:
        with factory() as s:
            b = s.get(t.Building, building_id)
            if b is None:
                raise Forbidden("Bina bulunamadı")
            device = account = None
            if auth.device_token:
                did = read_token(settings.secret_key, auth.device_token, "device")
                device = s.get(t.Device, did) if did else None
            if auth.account_token:
                aid = read_token(settings.secret_key, auth.account_token, "account")
                account = s.get(t.Account, aid) if aid else None
            try:
                viewer = views.viewer_for(s, b, device, account, auth.lat, auth.lng)
                out = views.state(s, b, viewer, clock.now())
            except HTTPException as e:
                raise Forbidden(str(e.detail)) from e
            s.commit()
            return out

    return build
