"""Yoklama bildirimi gönderim kaydı (notification_dispatches, 0005).

Her olay başlangıcında bir satır yazılır: hangi sağlayıcıyla denendi, sonuç ne oldu, kaç alıcı.
Bildirim gönderilemese de (sağlayıcı yok ya da hata) satır yazılır; olay açık kalır.
Kişisel veri, alıcı listesi ve cihaz belirteci SAKLANMAZ; yalnızca sayılar.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import CheckConstraint, ForeignKey, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.core.types import UTCDateTime
from app.db.base import Base, Timestamps, UUIDPk, str_enum

from .enums import DispatchStatus


class NotificationDispatch(UUIDPk, Timestamps, Base):
    __tablename__ = "notification_dispatches"

    event_id: Mapped[str] = mapped_column(ForeignKey("events.id", ondelete="CASCADE"))
    channel: Mapped[str] = mapped_column(String(20))      # şimdilik yalnızca "push"
    template: Mapped[str] = mapped_column(String(50))     # örn. rollcall_started_v1
    provider: Mapped[str] = mapped_column(String(30))     # none | log | (ileride fcm)
    status: Mapped[DispatchStatus] = mapped_column(str_enum(DispatchStatus, "dispatch_status"))
    # recipient_count: bildirim hedeflenen CİHAZ sayısı (etkin push belirteci). user_count:
    # binada hesabı olan sakin sayısı (cihaz kaydı olmayanlara bildirim gidemez). (0006)
    recipient_count: Mapped[int] = mapped_column(Integer)
    user_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    delivered_count: Mapped[int] = mapped_column(Integer, default=0)
    failed_count: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str | None] = mapped_column(String(200))
    attempted_at: Mapped[datetime] = mapped_column(UTCDateTime)

    __table_args__ = (
        CheckConstraint("recipient_count >= 0 AND delivered_count >= 0 AND failed_count >= 0 "
                        "AND delivered_count + failed_count <= recipient_count",
                        name="counts_valid"),
        Index("ix_notification_dispatches_event_id", "event_id"),
    )
