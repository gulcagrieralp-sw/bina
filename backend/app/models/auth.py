"""Oturumlar ve erişim kaydı.

- AuthSession: her giriş (cihaz, şifre, geliştirici) bir oturumdur. Yenileme belirtecinin
  yalnızca SHA-256 özeti tutulur. Yenilemede belirteç değişir; eski belirteç yeniden
  kullanılırsa (çalınmış olabilir) oturum iptal edilir.
- AccessLog: ekip ve yöneticinin bina verisine erişimleri (kim, hangi bina, ne zaman, ne).
  Kişisel veri içermez; bina silinse de kayıt kalır.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import CheckConstraint, ForeignKey, Index, String
from sqlalchemy.orm import Mapped, mapped_column

from app.core.types import UTCDateTime
from app.db.base import Base, Timestamps, UUIDPk, str_enum

from .enums import SessionKind


class AuthSession(UUIDPk, Timestamps, Base):
    __tablename__ = "auth_sessions"

    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    kind: Mapped[SessionKind] = mapped_column(str_enum(SessionKind, "session_kind"))
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    previous_token_hash: Mapped[str | None] = mapped_column(String(64), index=True)
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime)
    last_used_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    revoked_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    revoke_reason: Mapped[str | None] = mapped_column(String(40))
    user_agent: Mapped[str | None] = mapped_column(String(200))

    __table_args__ = (
        CheckConstraint("expires_at > created_at", name="expires_after_created"),
        CheckConstraint("length(token_hash) = 64", name="token_hash_len"),
    )


class AccessLog(UUIDPk, Timestamps, Base):
    __tablename__ = "access_logs"

    user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    building_id: Mapped[str | None] = mapped_column(
        ForeignKey("buildings.id", ondelete="SET NULL"))
    role: Mapped[str] = mapped_column(String(20))
    action: Mapped[str] = mapped_column(String(40))

    __table_args__ = (
        Index("ix_access_logs_building_id_created_at", "building_id", "created_at"),
        Index("ix_access_logs_user_id_created_at", "user_id", "created_at"),
    )
