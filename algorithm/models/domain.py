"""Algoritma paketinin ortak veri tipleri. Veritabanı ve arayüzden bağımsızdır."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum


class Status(str, Enum):
    SAFE = "safe"
    PROBABLY_SAFE = "probably_safe"
    NO_NEWS = "no_news"
    OUTSIDE = "outside"
    NEEDS_HELP = "needs_help"


class Role(str, Enum):
    SELF = "self"
    HOUSEHOLD = "household"
    NEIGHBOR = "neighbor"
    OUTSIDE = "outside"
    TEAM = "team"


class Mark(str, Enum):
    """Yoklamada hane üyesinin diğer kişiler için seçtiği işaret (Bölüm 1.1)."""

    WITH_ME = "with_me"        # Yanımda
    NOT_SEEN = "not_seen"      # Görmedim
    OUTSIDE = "outside"        # Dışarıda


@dataclass(frozen=True)
class Person:
    """Kişi isimsizdir. Birden fazla binada yaşayan kişi birden fazla haneye kayıtlıdır
    (yurt + aile evi); bildirim kişiye bağlıdır ve tüm hanelerine geçer."""

    id: str
    household_ids: tuple[str, ...] | str
    has_phone: bool = True
    age_group: str = "adult"          # adult | child | baby | elderly
    special: tuple[str, ...] = ()     # bedridden | wheelchair | disabled | oxygen

    def __post_init__(self) -> None:
        if isinstance(self.household_ids, str):
            object.__setattr__(self, "household_ids", (self.household_ids,))

    def shares_household(self, other: "Person") -> bool:
        return bool(set(self.household_ids) & set(other.household_ids))


@dataclass(frozen=True)
class Report:
    """Tek bir durum bildirimi. Sunucu rolü cihaz kaydından kendisi belirler;
    istemcinin beyanına güvenmez. İmza çekirdek katmanda doğrulanır."""

    id: str                       # UUID — tekrar gelen aynı kayıt tek sayılır
    subject_person_id: str
    reporter_device_id: str
    reporter_role: Role
    status: Status
    ts: datetime
    # Hane üyesi başkası adına bildirirken kendi durumu (telefonsuz kişi kuralı için)
    reporter_self_status: Status | None = None
    reporter_name: str | None = None   # isim yalnızca bildirenin hanesindekilere gösterilir
    reporter_unit: str | None = None   # "3K"
    reporter_person_id: str | None = None


@dataclass(frozen=True)
class PersonState:
    person_id: str
    status: Status
    source: Report | None = None      # kazanan bildirim; yoksa hiç kayıt gelmedi
    awaiting_confirmation: bool = False

    @property
    def level(self) -> int:
        from ..engine.config import SOURCE_LEVEL

        return SOURCE_LEVEL[self.source.reporter_role.value] if self.source else 0


@dataclass
class Household:
    id: str
    building_id: str
    floor: int
    facade: str                      # north | south | east | west
    label: str = ""                  # "3. kat kuzey"
    person_ids: list[str] = field(default_factory=list)
