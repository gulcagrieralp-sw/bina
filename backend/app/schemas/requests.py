"""Pydantic şemaları: tüm girdiler burada doğrulanır."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

Facade = Literal["north", "south", "east", "west"]
Side = Literal["street", "back"]
UnitType = Literal["1+1", "2+1", "3+1", "4+1"]
AgeGroup = Literal["adult", "child", "baby", "elderly"]
Need = Literal["bedridden", "wheelchair", "oxygen", "pet"]   # ilk üçü sağlık bilgisi
ResourceKind = Literal["first_aid", "jack", "crowbar", "generator"]
SelfStatus = Literal["safe", "needs_help", "outside"]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


# --- Kimlik ------------------------------------------------------------------------

class DeviceRegisterIn(Strict):
    public_key: dict


class JoinIn(Strict):
    code: str = Field(min_length=8, max_length=12)


class MagicLinkIn(Strict):
    email: str = Field(max_length=254, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class VerifyIn(Strict):
    token: str = Field(min_length=10)


# --- Bina kurulumu -----------------------------------------------------------------

class AddressIn(Strict):
    province: str = Field(min_length=2, max_length=60)
    district: str = Field(min_length=2, max_length=60)
    neighborhood: str = Field(min_length=2, max_length=100)
    street: str = Field(min_length=2, max_length=100)
    door_no: str = Field(min_length=1, max_length=20)


class UnitIn(Strict):
    floor: int = Field(ge=-3, le=60)
    facade: Facade
    type: UnitType


class BuildingIn(Strict):
    name: str = Field(min_length=2, max_length=80)
    address: AddressIn
    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)
    floors: int = Field(gt=0, le=60)
    units: list[UnitIn] = Field(min_length=1, max_length=400)

    @field_validator("units")
    @classmethod
    def _floors(cls, units, info):
        floors = info.data.get("floors")
        if floors is not None and any(u.floor > floors for u in units):
            raise ValueError("daire katı bina kat sayısından büyük olamaz")
        return units


# --- Hane --------------------------------------------------------------------------

class RoomSideIn(Strict):
    id: str
    side: Side | None


class HouseholdPersonIn(Strict):
    """Hane sorumlusunun eklediği ya da düzenlediği telefonsuz kişi. Önce yaş grubu seçilir;
    isim isteğe bağlıdır. Özel durumlar ayrı uçtan (/persons/{id}/needs) eklenir."""

    id: str | None = None
    age_group: AgeGroup
    display_name: str | None = Field(default=None, max_length=30)
    night_room_id: str | None = None


class PlanIn(Strict):
    rooms: list[RoomSideIn] = Field(default_factory=list, max_length=12)
    phoneless: list[HouseholdPersonIn] = Field(default_factory=list, max_length=20)


class ProfileIn(Strict):
    age_group: AgeGroup | None = None
    display_name: str | None = Field(default=None, max_length=30)   # "" → isim silinir
    night_room_id: str | None = None
    resources: list[ResourceKind] | None = None


class NeedsIn(Strict):
    """Kişinin özel durumlarının tamamı (çip seçimi). Boş liste hepsini kaldırır."""

    needs: list[Need] = Field(default_factory=list, max_length=4)


class HealthConsentIn(Strict):
    """Sağlık bilgisi için açık onay. person_id verilmezse kişinin kendisi; telefonsuz bir
    hane üyesi için hane sorumlusu onay verir."""

    consent: bool
    person_id: str | None = None


class PlacementIn(Strict):
    mode: Literal["building", "guest", "away"]
    unit_id: str | None = None
    until: datetime | None = None


class GuestIn(Strict):
    count: int = Field(gt=0, le=30)
    hours: int = Field(default=24, gt=0, le=24 * 14)


# --- Yoklama ve senkron ------------------------------------------------------------

class ReportIn(Strict):
    id: str = Field(min_length=8, max_length=64)       # istemcide üretilen UUID
    subject_person_id: str
    status: SelfStatus
    reporter_self_status: SelfStatus | None = None
    ts: datetime
    signature: str = Field(min_length=40)


class ShakeIn(Strict):
    ts: datetime


class SyncIn(Strict):
    reports: list[ReportIn] = Field(default_factory=list, max_length=200)
    shakes: list[ShakeIn] = Field(default_factory=list, max_length=20)


class EventIn(Strict):
    drill: bool = False


ExternalKind = Literal[
    "heavy_damage", "partial_collapse", "total_collapse", "sound_heard",
    "person_rescued", "seen_outside", "self_status", "relative_status",
]


class ExternalIn(Strict):
    id: str = Field(min_length=8, max_length=64)
    kind: ExternalKind
    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)
    floor: int | None = Field(default=None, ge=-3, le=60)
    facade: Facade | None = None
    count: int | None = Field(default=None, gt=0, le=200)
    text: str | None = Field(default=None, max_length=280)
    ts: datetime | None = None


class AlertResponseIn(Strict):
    accept: bool


class QuakeIn(Strict):
    magnitude: float = Field(ge=0, le=10)
    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)


class ClockIn(Strict):
    advance_minutes: int = Field(ge=0, le=60 * 24 * 10)
