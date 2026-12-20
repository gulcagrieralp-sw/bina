"""Hane ve hane üyesi.

- Bir dairede birden fazla hane olabilir (karar netleşince kısıtlanabilir).
- Kişinin sakinliği yalnızca HouseholdMember kaydıyla oluşur; ek adres eklemek sakin yapmaz.
- Üyenin hesabı (user_id) zorunlu değildir: rolü "dependent" olan üye (bebek, çocuk, telefonsuz
  kişi) hesapsız tutulur ve hane yöneticisi (manager) adına bildirir. manager ve member rolleri
  bir hesaba bağlı olmak zorundadır.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import CheckConstraint, ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.types import UTCDateTime
from app.db.base import Base, Timestamps, UUIDPk, str_enum

from .enums import AgeGroup, Facade, HouseholdRole


class Household(UUIDPk, Timestamps, Base):
    __tablename__ = "households"

    apartment_id: Mapped[str] = mapped_column(
        ForeignKey("apartments.id", ondelete="CASCADE"), index=True)
    label: Mapped[str | None] = mapped_column(String(40))
    # 6 aylık bilgi kontrolü
    last_confirmed_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    next_check_at: Mapped[datetime | None] = mapped_column(UTCDateTime)

    members: Mapped[list[HouseholdMember]] = relationship(
        back_populates="household", cascade="all, delete-orphan", passive_deletes=True,
        foreign_keys="HouseholdMember.household_id")


class HouseholdMember(UUIDPk, Timestamps, Base):
    __tablename__ = "household_members"

    household_id: Mapped[str] = mapped_column(
        ForeignKey("households.id", ondelete="CASCADE"), index=True)
    # Hesap silinirse üyelik de silinir. Hesapsız üyede boştur.
    user_id: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True)
    role: Mapped[HouseholdRole] = mapped_column(str_enum(HouseholdRole, "household_role"))
    display_name: Mapped[str | None] = mapped_column(String(30))   # isteğe bağlı
    age_group: Mapped[AgeGroup] = mapped_column(str_enum(AgeGroup, "age_group"))
    has_phone: Mapped[bool] = mapped_column(default=True)
    # Hesapsız üyeyi kim yönetiyor (bildirim ve onay onun üzerinden). Yönetici ayrılırsa boşalır;
    # hane yöneticisi rolündeki diğer üyeler yönetmeye devam eder.
    managed_by_member_id: Mapped[str | None] = mapped_column(
        ForeignKey("household_members.id", ondelete="SET NULL"))
    # Gece genellikle bulunduğu taraf (oda krokisi yok; yalnızca yön)
    usual_facade: Mapped[Facade | None] = mapped_column(str_enum(Facade, "member_facade"))
    left_at: Mapped[datetime | None] = mapped_column(UTCDateTime)

    household: Mapped[Household] = relationship(
        back_populates="members", foreign_keys=[household_id])

    __table_args__ = (
        UniqueConstraint("household_id", "user_id"),
        CheckConstraint("user_id IS NOT NULL OR role = 'dependent'",
                        name="account_required_unless_dependent"),
        CheckConstraint("managed_by_member_id IS NULL OR managed_by_member_id <> id",
                        name="not_self_managed"),
    )
