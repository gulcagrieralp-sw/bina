"""Kullanıcı hesabı. Hanedeki her kişinin hesabı olması gerekmez (bkz. HouseholdMember)."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import CheckConstraint, String
from sqlalchemy.orm import Mapped, mapped_column

from app.core.types import UTCDateTime
from app.db.base import Base, Timestamps, UUIDPk, str_enum

from .enums import AuthMethod, UserRole


class User(UUIDPk, Timestamps, Base):
    __tablename__ = "users"

    role: Mapped[UserRole] = mapped_column(str_enum(UserRole, "user_role"))
    auth_method: Mapped[AuthMethod] = mapped_column(str_enum(AuthMethod, "auth_method"))
    # Sakin: cihaz açık anahtarının özeti. Yönetici/ekip: boş (e-posta ile girer).
    auth_subject: Mapped[str | None] = mapped_column(String(128), unique=True)
    # Yalnızca yönetici ve ekip için; sakinden e-posta, telefon ya da kimlik no istenmez.
    email: Mapped[str | None] = mapped_column(String(254), unique=True)
    email_verified_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    display_name: Mapped[str | None] = mapped_column(String(60))
    is_active: Mapped[bool] = mapped_column(default=True)
    last_seen_at: Mapped[datetime | None] = mapped_column(UTCDateTime)

    __table_args__ = (
        CheckConstraint(
            "(auth_method = 'device_key' AND auth_subject IS NOT NULL) OR "
            "(auth_method = 'email_link' AND email IS NOT NULL)",
            name="auth_identity_present"),
        CheckConstraint("role = 'resident' OR email IS NOT NULL", name="staff_has_email"),
    )
