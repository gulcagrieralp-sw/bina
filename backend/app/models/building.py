"""Bina, kat ve daire.

- Her kat ayrı bir kayıttır; kat başına daire sayısı serbesttir (o kattaki daire satırları).
  Bina toplam kat ve daire sayısı saklanmaz, bu tablolardan sayılır (çelişki olmasın).
- Daire, kendi binasındaki bir kata bağlıdır: (floor_id, building_id) bileşik dış anahtarı
  başka binanın katına daire bağlanmasını veritabanında engeller.
- Daire numarası bina içinde benzersizdir; aynı kattaki sıra da (position) benzersizdir.
- Katılım kodu düz metin saklanmaz; yalnızca HMAC özeti (app/db/join_codes.py).
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    Float,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.types import UTCDateTime
from app.db.base import Base, Timestamps, UUIDPk, str_enum

from .enums import BuildingStatus, Facade, WindowView

COORDS_CHECK = (
    "(latitude IS NULL AND longitude IS NULL) OR "
    "(latitude BETWEEN -90 AND 90 AND longitude BETWEEN -180 AND 180)"
)


class Building(UUIDPk, Timestamps, Base):
    __tablename__ = "buildings"

    name: Mapped[str] = mapped_column(String(80))
    province: Mapped[str] = mapped_column(String(60))
    district: Mapped[str] = mapped_column(String(60))
    neighborhood: Mapped[str] = mapped_column(String(100))
    street: Mapped[str] = mapped_column(String(100))
    door_no: Mapped[str] = mapped_column(String(20))
    # Normalleştirilmiş adres (app/core/codes.address_key); mükerrer bina kontrolü için
    address_key: Mapped[str] = mapped_column(String(400), index=True)
    latitude: Mapped[float | None] = mapped_column(Float)
    longitude: Mapped[float | None] = mapped_column(Float)
    status: Mapped[BuildingStatus] = mapped_column(
        str_enum(BuildingStatus, "building_status"), default=BuildingStatus.DRAFT)
    # Yöneticisi olan bina silinmeden yönetici hesabı silinemez (RESTRICT)
    manager_user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), index=True)
    is_synthetic: Mapped[bool] = mapped_column(default=False)
    verified_at: Mapped[datetime | None] = mapped_column(UTCDateTime)

    floors: Mapped[list[Floor]] = relationship(
        back_populates="building", cascade="all, delete-orphan", passive_deletes=True,
        order_by="Floor.floor_number")

    __table_args__ = (
        CheckConstraint(COORDS_CHECK, name="coords_valid"),
        # Doğrulanmış bina adresi kilitler; aynı adreste birden fazla taslak olabilir
        Index("uq_buildings_verified_address", "address_key", unique=True,
              sqlite_where=text("status = 'verified'"),
              postgresql_where=text("status = 'verified'")),
    )


class Floor(UUIDPk, Timestamps, Base):
    __tablename__ = "floors"

    building_id: Mapped[str] = mapped_column(ForeignKey("buildings.id", ondelete="CASCADE"))
    # 0 = zemin, eksi = bodrum. Etiket görünen addır ("Zemin", "Bodrum 1", "Çatı katı").
    floor_number: Mapped[int] = mapped_column(Integer)
    label: Mapped[str | None] = mapped_column(String(30))

    building: Mapped[Building] = relationship(back_populates="floors")
    apartments: Mapped[list[Apartment]] = relationship(
        back_populates="floor", cascade="all, delete-orphan", passive_deletes=True,
        order_by="Apartment.position", overlaps="building")

    __table_args__ = (
        UniqueConstraint("building_id", "floor_number"),
        # Bileşik dış anahtarın hedefi (daire → aynı binanın katı)
        UniqueConstraint("id", "building_id"),
        CheckConstraint("floor_number BETWEEN -10 AND 200", name="floor_number_range"),
    )


class Apartment(UUIDPk, Timestamps, Base):
    __tablename__ = "apartments"

    building_id: Mapped[str] = mapped_column(
        ForeignKey("buildings.id", ondelete="CASCADE"), index=True)
    floor_id: Mapped[str] = mapped_column(String(36))
    apartment_number: Mapped[str] = mapped_column(String(10))   # kapıdaki numara: "12", "3A"
    position: Mapped[int | None] = mapped_column(Integer)       # kattaki sıra (soldan sağa)
    facade: Mapped[Facade | None] = mapped_column(str_enum(Facade, "facade"))
    window_view: Mapped[WindowView | None] = mapped_column(str_enum(WindowView, "window_view"))
    # HMAC-SHA256 hex özeti; kodun kendisi hiçbir tabloda yoktur. Kod iptal edilince boş.
    join_code_hash: Mapped[str | None] = mapped_column(String(64), unique=True)
    join_code_created_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    join_code_expires_at: Mapped[datetime | None] = mapped_column(UTCDateTime)

    floor: Mapped[Floor] = relationship(back_populates="apartments", overlaps="building")

    __table_args__ = (
        ForeignKeyConstraint(["floor_id", "building_id"], ["floors.id", "floors.building_id"],
                             ondelete="CASCADE"),
        UniqueConstraint("building_id", "apartment_number"),
        UniqueConstraint("floor_id", "position"),
        Index("ix_apartments_floor_id", "floor_id"),
        CheckConstraint("position IS NULL OR position >= 1", name="position_positive"),
        CheckConstraint("join_code_hash IS NULL OR length(join_code_hash) = 64",
                        name="join_code_hash_len"),
        CheckConstraint("join_code_expires_at IS NULL OR join_code_created_at IS NOT NULL",
                        name="join_code_dates"),
    )
