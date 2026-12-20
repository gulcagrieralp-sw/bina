"""Kimlik doğrulama işlemleri: cihaz kaydı (sakin), yönetici kaydı ve girişi, yenileme, çıkış,
geliştirici girişi ve personel hesabı açma (komut satırından).

Hata iletileri bilerek geneldir: "e-posta ya da şifre hatalı" — hangisinin yanlış olduğu, ya da
hesabın var olup olmadığı söylenmez.
"""

from __future__ import annotations

import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.settings import Settings
from app.models import AuthMethod, AuthSession, SessionKind, User, UserRole

from . import passwords, tokens

MAX_FAILED_LOGINS = 5
LOCK_MINUTES = 15
BAD_CREDENTIALS = "E-posta ya da şifre hatalı."
LOCKED = "Çok fazla hatalı deneme. Biraz sonra yeniden deneyin."
BAD_REFRESH = "Oturum geçersiz; yeniden giriş yapın."


@dataclass(frozen=True)
class IssuedTokens:
    user: User
    session: AuthSession
    access_token: str
    access_expires_at: int
    refresh_token: str


def normalize_email(email: str) -> str:
    return email.strip().lower()


def _session_days(settings: Settings, kind: SessionKind) -> int:
    return settings.device_session_days if kind == SessionKind.DEVICE else settings.refresh_token_days


def _issue(s: Session, settings: Settings, user: User, kind: SessionKind, now: datetime,
           user_agent: str | None) -> IssuedTokens:
    refresh = tokens.new_refresh_token()
    sess = AuthSession(user_id=user.id, kind=kind, token_hash=tokens.hash_refresh_token(refresh),
                       expires_at=now + timedelta(days=_session_days(settings, kind)),
                       last_used_at=now, user_agent=(user_agent or "")[:200] or None,
                       created_at=now, updated_at=now)
    s.add(sess)
    s.flush()
    access, exp = tokens.make_access_token(settings.secret_key, user.id, user.role.value, sess.id,
                                           settings.access_token_minutes * 60, now.timestamp())
    user.last_seen_at = now
    return IssuedTokens(user, sess, access, exp, refresh)


# --- Sakin: şifresiz cihaz kaydı ---------------------------------------------------

def register_device(s: Session, settings: Settings, now: datetime,
                    user_agent: str | None = None) -> IssuedTokens:
    """Uygulamanın ilk açılışı. Hiçbir kişisel veri istenmez. Dönen yenileme belirteci telefonda
    güvenli depoda saklanır; kaybolursa hesap da kaybolur (yeni cihaz = yeni hesap).
    Bu hesabın hiçbir binaya erişimi yoktur; erişim daire koduyla haneye katılınca oluşur."""
    user = User(role=UserRole.RESIDENT, auth_method=AuthMethod.DEVICE_KEY,
                auth_subject=f"dev_{secrets.token_urlsafe(18)}", created_at=now, updated_at=now)
    s.add(user)
    s.flush()
    return _issue(s, settings, user, SessionKind.DEVICE, now, user_agent)


# --- Yönetici / ekip: e-posta + şifre ----------------------------------------------

def create_password_user(s: Session, role: UserRole, email: str, password: str,
                         display_name: str | None, now: datetime) -> User:
    if role == UserRole.RESIDENT:
        raise ValueError("Sakin hesabı şifreyle açılmaz; cihaz kaydı kullanılır")
    try:
        pw_hash = passwords.hash_password(password)
    except passwords.WeakPassword as e:
        raise HTTPException(422, str(e)) from e
    user = User(role=role, auth_method=AuthMethod.PASSWORD, email=normalize_email(email),
                password_hash=pw_hash, display_name=display_name, created_at=now, updated_at=now)
    s.add(user)
    try:
        with s.begin_nested():
            s.flush()
    except IntegrityError as e:
        raise HTTPException(409, "Bu e-posta ile bir hesap zaten var.") from e
    return user


def register_manager(s: Session, settings: Settings, email: str, password: str,
                     display_name: str | None, now: datetime,
                     user_agent: str | None = None) -> IssuedTokens:
    """Yönetici kendi hesabını açar. Ekip hesabı bu yoldan açılamaz (komut satırı: cli.py)."""
    if not settings.manager_signup:
        raise HTTPException(403, "Yönetici kaydı şu an kapalı.")
    user = create_password_user(s, UserRole.BUILDING_MANAGER, email, password, display_name, now)
    return _issue(s, settings, user, SessionKind.PASSWORD, now, user_agent)


def login(s: Session, settings: Settings, email: str, password: str, now: datetime,
          user_agent: str | None = None) -> IssuedTokens:
    user = s.scalar(select(User).where(User.email == normalize_email(email)))
    if user is None or user.auth_method != AuthMethod.PASSWORD:
        passwords.verify_password(password, passwords.DUMMY_HASH)   # aynı süre
        raise HTTPException(401, BAD_CREDENTIALS)
    if user.locked_until is not None and user.locked_until > now:
        raise HTTPException(429, LOCKED)
    if not passwords.verify_password(password, user.password_hash):
        user.failed_login_count += 1
        if user.failed_login_count >= MAX_FAILED_LOGINS:
            user.locked_until = now + timedelta(minutes=LOCK_MINUTES)
            user.failed_login_count = 0
        s.commit()   # sayaç, hata dönse de kalıcı olmalı
        raise HTTPException(401, BAD_CREDENTIALS)
    if not user.is_active:
        raise HTTPException(401, BAD_CREDENTIALS)
    user.failed_login_count, user.locked_until = 0, None
    if passwords.needs_rehash(user.password_hash):
        user.password_hash = passwords.hash_password(password)
    return _issue(s, settings, user, SessionKind.PASSWORD, now, user_agent)


# --- Yenileme ve çıkış -------------------------------------------------------------

def revoke(sess: AuthSession, now: datetime, reason: str) -> None:
    if sess.revoked_at is None:
        sess.revoked_at, sess.revoke_reason = now, reason


def refresh(s: Session, settings: Settings, refresh_token: str, now: datetime) -> IssuedTokens:
    h = tokens.hash_refresh_token(refresh_token)
    sess = s.scalar(select(AuthSession).where(AuthSession.token_hash == h))
    if sess is None:
        # Daha önce kullanılmış (değiştirilmiş) bir belirteç: çalınmış olabilir → oturumu kapat
        reused = s.scalar(select(AuthSession).where(AuthSession.previous_token_hash == h))
        if reused is not None:
            revoke(reused, now, "refresh_reuse")
            s.commit()
        raise HTTPException(401, BAD_REFRESH)
    user = s.get(User, sess.user_id)
    if sess.revoked_at is not None or sess.expires_at <= now or user is None or not user.is_active:
        raise HTTPException(401, BAD_REFRESH)
    new = tokens.new_refresh_token()
    sess.previous_token_hash, sess.token_hash = sess.token_hash, tokens.hash_refresh_token(new)
    sess.last_used_at = now
    if sess.kind == SessionKind.DEVICE:   # cihaz oturumu kullanıldıkça uzar
        sess.expires_at = now + timedelta(days=settings.device_session_days)
    access, exp = tokens.make_access_token(settings.secret_key, user.id, user.role.value, sess.id,
                                           settings.access_token_minutes * 60, now.timestamp())
    user.last_seen_at = now
    return IssuedTokens(user, sess, access, exp, new)


def logout(s: Session, sess: AuthSession, now: datetime) -> None:
    revoke(sess, now, "logout")


# --- Geliştirici girişi (yalnızca BK_ENV=development + BK_DEV_AUTH=1) -------------------

DEV_EMAILS = {
    UserRole.BUILDING_MANAGER: "dev-yonetici@ornek.test",
    UserRole.RESCUE_TEAM: "dev-ekip@ornek.test",
}


def dev_login(s: Session, settings: Settings, role: UserRole, now: datetime) -> IssuedTokens:
    """Şifresiz demo girişi. Üretimde router hiç eklenmez; burada da ayrıca denetlenir."""
    if not settings.dev_auth_enabled:
        raise HTTPException(404, "Not Found")
    if role == UserRole.RESIDENT:
        user = User(role=role, auth_method=AuthMethod.DEVICE_KEY,
                    auth_subject=f"dev_{secrets.token_urlsafe(18)}", display_name="Demo sakin",
                    created_at=now, updated_at=now)
        s.add(user)
        s.flush()
    else:
        email = DEV_EMAILS[role]
        user = s.scalar(select(User).where(User.email == email))
        if user is None:
            # Rastgele, kimsenin bilmediği şifre: bu hesaba yalnızca dev girişiyle girilir
            user = create_password_user(s, role, email, secrets.token_urlsafe(24),
                                        "Demo " + ("yönetici" if role == UserRole.BUILDING_MANAGER
                                                   else "ekip"), now)
    return _issue(s, settings, user, SessionKind.DEV, now, "dev-login")
