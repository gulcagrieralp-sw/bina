"""Ek adres ve aktif seçilen konum — ikisi ayrı tablolardır.

- Address: kişinin kaydettiği adresler (iş, okul, aile evi...). Bir binaya bağlanabilir ama
  bu, kişiyi o binanın sakini YAPMAZ; sakinlik yalnızca HouseholdMember ile oluşur.
- ActiveLocation: kişinin "şu an neredeyim" seçimi; kişi başına tek satır.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import CheckConstraint, Float, ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.types import UTCDateTime
from app.db.base import Base, Timestamps, UUIDPk, str_enum

from .building import COORDS_CHECK
from .enums import AddressKind, LocationMode


class Address(UUIDPk, Timestamps, Base):
    __tablename__ = "addresses"

    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    label: Mapped[str] = mapped_column(String(40))
    kind: Mapped[AddressKind] = mapped_column(str_enum(AddressKind, "address_kind"))
    # Kayıtlı bir binaysa bağlantı (bina silinirse bağlantı boşalır, adres kalır)
    building_id: Mapped[str | None] = mapped_column(
        ForeignKey("buildings.id", ondelete="SET NULL"), index=True)
    address_text: Mapped[str] = mapped_column(String(300))
    latitude: Mapped[float | None] = mapped_column(Float)
    longitude: Mapped[float | None] = mapped_column(Float)

    __table_args__ = (
        UniqueConstraint("user_id", "label"),
        CheckConstraint(COORDS_CHECK, name="coords_valid"),
    )


class ActiveLocation(Timestamps, Base):
    __tablename__ = "active_locations"

    user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    mode: Mapped[LocationMode] = mapped_column(str_enum(LocationMode, "location_mode"))
    household_id: Mapped[str | None] = mapped_column(
        ForeignKey("households.id", ondelete="CASCADE"))
    address_id: Mapped[str | None] = mapped_column(ForeignKey("addresses.id", ondelete="CASCADE"))
    selected_at: Mapped[datetime] = mapped_column(UTCDateTime)
    valid_until: Mapped[datetime | None] = mapped_column(UTCDateTime)

    __table_args__ = (
        CheckConstraint(
            "(mode = 'home' AND household_id IS NOT NULL AND address_id IS NULL) OR "
            "(mode = 'saved_address' AND address_id IS NOT NULL AND household_id IS NULL) OR "
            "(mode IN ('away', 'unknown') AND household_id IS NULL AND address_id IS NULL)",
            name="mode_target"),
        CheckConstraint("valid_until IS NULL OR valid_until > selected_at", name="valid_range"),
    )
