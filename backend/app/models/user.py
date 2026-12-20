"""Kullanıcı hesabı. Hanedeki her kişinin hesabı olması gerekmez (bkz. HouseholdMember).

Kimlik yöntemleri:
- device_key (sakin): şifre, e-posta, telefon yok. auth_subject = sunucunun verdiği cihaz kimliği.
- password (yönetici, ekip): e-posta + şifre. Yalnızca scrypt özeti saklanır (password_hash).
- email_link: ileride e-posta bağlantısı için ayrılmıştır, şu an kullanılmaz.
Google / Apple ile giriş henüz bağlı değildir (bkz. docs/auth.md, "Entegrasyon sınırı").
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import CheckConstraint, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.core.types import UTCDateTime
from app.db.base import Base, Timestamps, UUIDPk, str_enum

from .enums import AuthMethod, UserRole


class User(UUIDPk, Timestamps, Base):
    __tablename__ = "users"

    role: Mapped[UserRole] = mapped_column(str_enum(UserRole, "user_role"))
    auth_method: Mapped[AuthMethod] = mapped_column(str_enum(AuthMethod, "auth_method"))
    # Sakin: sunucunun verdiği cihaz kimliği. Yönetici/ekip: boş (e-posta ile girer).
    auth_subject: Mapped[str | None] = mapped_column(String(128), unique=True)
    # Yalnızca yönetici ve ekip için; küçük harfe çevrilmiş saklanır.
    # Sakinden e-posta, telefon ya da kimlik no istenmez.
    email: Mapped[str | None] = mapped_column(String(254), unique=True)
    email_verified_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    password_hash: Mapped[str | None] = mapped_column(String(255))
    display_name: Mapped[str | None] = mapped_column(String(60))
    is_active: Mapped[bool] = mapped_column(default=True)
    last_seen_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    # Kaba kuvvet koruması: art arda hatalı şifre sayısı ve kilit bitişi
    failed_login_count: Mapped[int] = mapped_column(Integer, default=0)
    locked_until: Mapped[datetime | None] = mapped_column(UTCDateTime)

    __table_args__ = (
        CheckConstraint(
            "(auth_method = 'device_key' AND auth_subject IS NOT NULL) OR "
            "(auth_method = 'email_link' AND email IS NOT NULL) OR "
            "(auth_method = 'password' AND email IS NOT NULL AND password_hash IS NOT NULL)",
            name="auth_identity_present"),
        CheckConstraint("role = 'resident' OR email IS NOT NULL", name="staff_has_email"),
        CheckConstraint("password_hash IS NULL OR password_hash LIKE 'scrypt$%'",
                        name="password_hash_format"),
        CheckConstraint("failed_login_count >= 0", name="failed_login_count_nonneg"),
    )
