"""Veritabanı tipleri. Zaman damgaları UTC olarak, saat dilimsiz kolonda saklanır ve okunurken
UTC saat dilimiyle geri döner; SQLite ve Postgres aynı davranır."""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import DateTime
from sqlalchemy.types import TypeDecorator


class UTCDateTime(TypeDecorator):
    impl = DateTime
    cache_ok = True

    def process_bind_param(self, value: datetime | None, dialect):
        if value is None:
            return None
        if value.tzinfo is None:
            raise ValueError("Veritabanına saat dilimsiz zaman yazılamaz; UTC kullanın")
        return value.astimezone(timezone.utc).replace(tzinfo=None)

    def process_result_value(self, value: datetime | None, dialect):
        if value is None:
            return None
        return value.replace(tzinfo=timezone.utc)
