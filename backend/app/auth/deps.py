"""FastAPI bağımlılıkları: kim olduğunu doğrula (authentication) ve rolünü denetle.

Kullanım:
    @router.get(...)
    def uc(ctx: AuthContext = Depends(current_auth)): ...
    def uc(ctx: AuthContext = Depends(require_roles(UserRole.BUILDING_MANAGER))): ...

Bina düzeyindeki izinler (hangi binaya erişebilir) policy.py'dedir.
Kimlik: "Authorization: Bearer <erişim belirteci>". Belirteç imzası, süresi, oturumun iptal
edilmemiş olması ve kullanıcının aktif olması her istekte denetlenir.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone

from fastapi import Depends, Header, HTTPException
from sqlalchemy.orm import Session

from app.core.deps import get_db, get_settings
from app.core.settings import Settings
from app.models import AuthSession, User, UserRole

from . import tokens

UNAUTHORIZED = "Giriş yapmanız gerekiyor."
FORBIDDEN_ROLE = "Bu işlem için yetkiniz yok."


@dataclass(frozen=True)
class AuthContext:
    user: User
    session: AuthSession

    @property
    def role(self) -> UserRole:
        return self.user.role


def _unauthorized(detail: str = UNAUTHORIZED) -> HTTPException:
    return HTTPException(401, detail, headers={"WWW-Authenticate": "Bearer"})


def auth_now() -> datetime:
    """Gerçek UTC saati. Demo saati (app.core.clock) bilerek kullanılmaz: demoda geri alınıp
    ileri sarılabilir ve belirteç süreleri buna bağlı olmamalıdır."""
    return datetime.now(timezone.utc)


def current_auth(
    authorization: str | None = Header(default=None),
    s: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> AuthContext:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise _unauthorized()
    now = auth_now()
    claims = tokens.read_access_token(settings.secret_key, authorization[7:].strip(), now.timestamp())
    if claims is None:
        raise _unauthorized("Oturum süresi doldu ya da belirteç geçersiz.")
    sess = s.get(AuthSession, claims.session_id)
    user = s.get(User, claims.user_id)
    if (sess is None or user is None or sess.user_id != user.id or sess.revoked_at is not None
            or sess.expires_at <= now or not user.is_active or user.role.value != claims.role):
        raise _unauthorized("Oturum kapatılmış; yeniden giriş yapın.")
    return AuthContext(user, sess)


def require_roles(*roles: UserRole) -> Callable[..., AuthContext]:
    allowed = frozenset(roles)

    def dep(ctx: AuthContext = Depends(current_auth)) -> AuthContext:
        if ctx.role not in allowed:
            raise HTTPException(403, FORBIDDEN_ROLE)
        return ctx

    return dep
