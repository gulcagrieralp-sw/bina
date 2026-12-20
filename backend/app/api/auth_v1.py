"""Kimlik uç noktaları (/v1/auth). Yeni veri modelini (users, auth_sessions) kullanır.

Eski prototipin /devices/register, /auth/magic-link, /auth/verify uçları ayrıdır ve uç noktalar
yeni modele taşınınca kaldırılacaktır.
"""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, Header, Response
from sqlalchemy.orm import Session

from app.auth import service
from app.auth.deps import AuthContext, auth_now, current_auth
from app.auth.schemas import DevLoginIn, LoginIn, RefreshIn, RegisterIn, TokenOut, UserOut
from app.core.deps import get_db, get_settings
from app.core.settings import Settings
from app.models import UserRole

router = APIRouter(prefix="/v1/auth", tags=["kimlik (v1)"])
dev_router = APIRouter(prefix="/v1/auth/dev", tags=["kimlik (yalnızca geliştirme)"])


def _out(t: service.IssuedTokens) -> TokenOut:
    return TokenOut(access_token=t.access_token, expires_at=t.access_expires_at,
                    refresh_token=t.refresh_token, refresh_expires_at=t.session.expires_at,
                    user=UserOut.model_validate(t.user, from_attributes=True))


def _now() -> datetime:
    return auth_now()


@router.post("/device", status_code=201, response_model=TokenOut,
             summary="Sakin: şifresiz cihaz kaydı (ilk açılış)")
def device(user_agent: str | None = Header(default=None), s: Session = Depends(get_db),
           settings: Settings = Depends(get_settings)):
    """Hiçbir kişisel veri istenmez. Bu hesap hiçbir binaya erişemez; erişim daire koduyla
    haneye katılınca oluşur. `refresh_token` telefonun güvenli deposunda saklanmalıdır."""
    out = _out(service.register_device(s, settings, _now(), user_agent))
    s.commit()
    return out


@router.post("/register", status_code=201, response_model=TokenOut,
             summary="Bina yöneticisi: e-posta + şifre ile hesap aç")
def register(data: RegisterIn, user_agent: str | None = Header(default=None),
             s: Session = Depends(get_db), settings: Settings = Depends(get_settings)):
    out = _out(service.register_manager(s, settings, data.email, data.password, data.display_name,
                                        _now(), user_agent))
    s.commit()
    return out


@router.post("/login", response_model=TokenOut, summary="Yönetici / ekip: e-posta + şifre")
def login(data: LoginIn, user_agent: str | None = Header(default=None),
          s: Session = Depends(get_db), settings: Settings = Depends(get_settings)):
    out = _out(service.login(s, settings, data.email, data.password, _now(), user_agent))
    s.commit()
    return out


@router.post("/refresh", response_model=TokenOut, summary="Yeni erişim belirteci al")
def refresh(data: RefreshIn, s: Session = Depends(get_db),
            settings: Settings = Depends(get_settings)):
    """Yenileme belirteci her kullanımda değişir; dönen yeni belirteç saklanmalıdır. Eski
    belirteç yeniden gönderilirse oturum güvenlik için kapatılır."""
    out = _out(service.refresh(s, settings, data.refresh_token, _now()))
    s.commit()
    return out


@router.post("/logout", status_code=204, summary="Bu oturumu kapat")
def logout(ctx: AuthContext = Depends(current_auth), s: Session = Depends(get_db)):
    sess = s.merge(ctx.session)
    service.logout(s, sess, _now())
    s.commit()
    return Response(status_code=204)


@router.get("/me", response_model=UserOut, summary="Giriş yapan kullanıcının kendi bilgisi")
def me(ctx: AuthContext = Depends(current_auth)):
    return UserOut.model_validate(ctx.user, from_attributes=True)


@dev_router.post("/login", response_model=TokenOut,
                 summary="GELİŞTİRME: şifresiz demo girişi (üretimde yok)")
def dev_login(data: DevLoginIn, s: Session = Depends(get_db),
              settings: Settings = Depends(get_settings)):
    out = _out(service.dev_login(s, settings, UserRole(data.role), _now()))
    s.commit()
    return out
