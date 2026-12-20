"""Push bildirimi için cihaz kaydı (push_devices, 0006).

- Telefon, FCM'den aldığı kayıt belirtecini (registration token) PUT /v1/me/push-token ile
  bildirir. Belirteç yalnızca bildirim göndermek için kullanılır; hiçbir yanıtta ve günlükte
  geri dönmez.
- Aynı belirteç tek kayıttır: telefonda başka hesap açılırsa kayıt yeni hesaba geçer.
- FCM belirtecin geçersiz olduğunu söylerse kayıt silinmez, `disabled_at` dolar ve bir daha
  kullanılmaz; telefon yeni belirteç bildirince yeniden etkinleşir.
- Kullanıcı silinirse cihaz kayıtları da silinir (CASCADE).
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import ForeignKey, Index, String
from sqlalchemy.orm import Mapped, mapped_column

from app.core.types import UTCDateTime
from app.db.base import Base, Timestamps, UUIDPk


class PushDevice(UUIDPk, Timestamps, Base):
    __tablename__ = "push_devices"

    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    token: Mapped[str] = mapped_column(String(512), unique=True)
    platform: Mapped[str] = mapped_column(String(10))          # android | ios | web
    last_seen_at: Mapped[datetime] = mapped_column(UTCDateTime)
    disabled_at: Mapped[datetime | None] = mapped_column(UTCDateTime)

    __table_args__ = (Index("ix_push_devices_user_id", "user_id"),)
