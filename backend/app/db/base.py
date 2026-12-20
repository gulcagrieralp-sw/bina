"""Declarative taban ve ortak kurallar.

Kurallar (SQLite ve PostgreSQL'de aynı çalışır):
- Kimlikler UUID v4 metnidir (String(36)); istemcinin ürettiği kayıtlarda (yoklama) istemci verir.
- Zamanlar UTC'dir. Saat dilimsiz zaman yazılamaz (UTCDateTime hata verir).
- created_at ve updated_at her tabloda zorunludur (NOT NULL) ve uygulama tarafından UTC olarak
  yazılır. Veritabanı varsayılanı (now()) bilerek yok: Postgres'te saat dilimsiz kolona sunucunun
  yerel saatini yazabilir.
- Enum'lar veritabanına metin olarak yazılır ve CHECK kısıtıyla sınırlanır (native enum yok:
  yeni değer eklemek Postgres'te ALTER TYPE gerektirmesin).
- Kısıt adları sabit bir kurala göre verilir; Alembic ve SQLite toplu değişiklikleri bunlara dayanır.
"""

from __future__ import annotations

import enum
import uuid
from datetime import datetime, timezone

from sqlalchemy import Enum, MetaData, String
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from app.core.types import UTCDateTime

NAMING_CONVENTION = {
    "ix": "ix_%(table_name)s_%(column_0_N_name)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_N_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def new_uuid() -> str:
    return str(uuid.uuid4())


def str_enum(cls: type[enum.Enum], name: str) -> Enum:
    """Metin olarak saklanan, CHECK kısıtlı enum kolonu tipi."""
    return Enum(
        cls,
        name=name,
        native_enum=False,
        create_constraint=True,
        validate_strings=True,
        values_callable=lambda e: [m.value for m in e],
    )


class UUIDPk:
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)


class Timestamps:
    created_at: Mapped[datetime] = mapped_column(
        UTCDateTime, default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime, default=utcnow, onupdate=utcnow, nullable=False)
