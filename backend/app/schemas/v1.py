"""/v1 bina, daire, hane ve adres uç noktalarının istek/yanıt şemaları.

Yanıt şemaları açık alan listesidir: veritabanında olup burada olmayan hiçbir alan (daire kodu
özeti, kullanıcı kimliği, e-posta, cihaz kimliği...) dışarı çıkmaz. Daire kodunun kendisi yalnızca
üretildiği yanıtta (JoinCodeOut) bir kez görünür.
"""

from __future__ import annotations

import re
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.models import AddressKind, AgeGroup, BuildingStatus, Facade, LocationMode, WindowView

MAX_FLOORS = 100
MAX_APARTMENTS_PER_FLOOR = 40
MAX_APARTMENTS = 500
MAX_ADDRESSES = 10


class In(BaseModel):
    """İstek gövdeleri: bilinmeyen alan reddedilir (ör. 'role', 'manager_user_id')."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Out(BaseModel):
    model_config = ConfigDict(from_attributes=True)


def _coords_pair(lat: float | None, lng: float | None) -> None:
    if (lat is None) != (lng is None):
        raise ValueError("enlem ve boylam birlikte verilmeli")


APARTMENT_NO_PATTERN = r"^[0-9A-Za-zÇĞİÖŞÜçğıöşü/\- ]{1,10}$"


def _apartment_no():
    return Field(default=None, min_length=1, max_length=10, pattern=APARTMENT_NO_PATTERN)


# --- Bina -----------------------------------------------------------------------------

class FloorIn(In):
    floor_number: int = Field(ge=-10, le=200, description="0 = zemin, eksi = bodrum")
    label: str | None = Field(default=None, max_length=30)
    apartment_count: int = Field(ge=0, le=MAX_APARTMENTS_PER_FLOOR)
    # Verilmezse daireler bina genelinde 1'den başlayarak sırayla numaralanır
    apartment_numbers: list[str] | None = None

    @model_validator(mode="after")
    def _numbers(self) -> FloorIn:
        if self.apartment_numbers is not None:
            if len(self.apartment_numbers) != self.apartment_count:
                raise ValueError("daire numarası sayısı daire sayısına eşit olmalı")
            for n in self.apartment_numbers:
                if not re.fullmatch(APARTMENT_NO_PATTERN, n.strip()):
                    raise ValueError("daire numarası 1-10 karakter; harf, rakam, / ya da - olmalı")
            self.apartment_numbers = [n.strip() for n in self.apartment_numbers]
        return self


class BuildingCreate(In):
    name: str = Field(min_length=2, max_length=80)
    province: str = Field(min_length=2, max_length=60)
    district: str = Field(min_length=2, max_length=60)
    neighborhood: str = Field(min_length=2, max_length=100)
    street: str = Field(min_length=2, max_length=100)
    door_no: str = Field(min_length=1, max_length=20)
    latitude: float | None = Field(default=None, ge=-90, le=90)
    longitude: float | None = Field(default=None, ge=-180, le=180)
    floors: list[FloorIn] = Field(min_length=1, max_length=MAX_FLOORS)

    @model_validator(mode="after")
    def _check(self) -> BuildingCreate:
        _coords_pair(self.latitude, self.longitude)
        nums = [f.floor_number for f in self.floors]
        if len(nums) != len(set(nums)):
            raise ValueError("aynı kat numarası iki kez verilemez")
        if sum(f.apartment_count for f in self.floors) > MAX_APARTMENTS:
            raise ValueError(f"bir binada en çok {MAX_APARTMENTS} daire olabilir")
        explicit = [n for f in self.floors for n in (f.apartment_numbers or [])]
        if len(explicit) != len(set(explicit)):
            raise ValueError("aynı daire numarası iki kez verilemez")
        return self


class BuildingUpdate(In):
    name: str | None = Field(default=None, min_length=2, max_length=80)
    province: str | None = Field(default=None, min_length=2, max_length=60)
    district: str | None = Field(default=None, min_length=2, max_length=60)
    neighborhood: str | None = Field(default=None, min_length=2, max_length=100)
    street: str | None = Field(default=None, min_length=2, max_length=100)
    door_no: str | None = Field(default=None, min_length=1, max_length=20)
    latitude: float | None = Field(default=None, ge=-90, le=90)
    longitude: float | None = Field(default=None, ge=-180, le=180)

    @model_validator(mode="after")
    def _check(self) -> BuildingUpdate:
        if "latitude" in self.model_fields_set or "longitude" in self.model_fields_set:
            _coords_pair(self.latitude, self.longitude)
        return self


class AddressOut(Out):
    province: str
    district: str
    neighborhood: str
    street: str
    door_no: str


class JoinCodeStatus(Out):
    """Kodun DURUMU; kodun kendisi ya da özeti değil."""

    active: bool
    created_at: datetime | None = None
    expires_at: datetime | None = None


class ApartmentOut(Out):
    id: str
    apartment_number: str
    floor_id: str
    floor_number: int
    position: int | None = None
    facade: Facade | None = None
    window_view: WindowView | None = None
    # Yönetici ve sakin görünümünde: dairede kayıtlı hane var mı (kim olduğu değil)
    registered: bool | None = None
    # Yalnızca yönetici görünümünde
    join_code: JoinCodeStatus | None = None


class FloorOut(Out):
    id: str
    floor_number: int
    label: str | None = None
    apartments: list[ApartmentOut]


class BuildingOut(Out):
    id: str
    name: str
    address: AddressOut
    latitude: float | None = None
    longitude: float | None = None
    status: BuildingStatus
    floor_count: int
    apartment_count: int
    # İstekte bulunanın bu binayla ilişkisi: manager | resident | rescue_team
    your_relation: str
    floors: list[FloorOut]


class BuildingSummary(Out):
    id: str
    name: str
    address: AddressOut
    status: BuildingStatus
    floor_count: int
    apartment_count: int
    registered_apartment_count: int


class FloorCreate(FloorIn):
    pass


class FloorUpdate(In):
    label: str | None = Field(default=None, max_length=30)


class ApartmentCreate(In):
    apartment_number: str | None = _apartment_no()
    position: int | None = Field(default=None, ge=1, le=MAX_APARTMENTS_PER_FLOOR)
    facade: Facade | None = None
    window_view: WindowView | None = None


class ApartmentUpdate(In):
    apartment_number: str | None = _apartment_no()
    position: int | None = Field(default=None, ge=1, le=MAX_APARTMENTS_PER_FLOOR)
    facade: Facade | None = None
    window_view: WindowView | None = None


class JoinCodeOut(Out):
    """Kod YALNIZCA bu yanıtta görünür; sunucuda saklanmaz, sonradan tekrar gösterilemez."""

    apartment_id: str
    apartment_number: str
    code: str
    expires_at: datetime


class BulkJoinCodesIn(In):
    # true: yalnızca etkin kodu olmayan dairelere kod üretir; false: hepsini yeniler
    only_missing: bool = True


# --- Sakin: katılma ve hane ----------------------------------------------------------

class JoinIn(In):
    code: str = Field(min_length=8, max_length=12, description="8 karakter; tire isteğe bağlı")
    display_name: str | None = Field(default=None, max_length=30)
    age_group: AgeGroup = AgeGroup.ADULT


class ApartmentRef(Out):
    id: str
    apartment_number: str
    floor_number: int
    floor_label: str | None = None


class BuildingRef(Out):
    id: str
    name: str
    address: AddressOut


class MyHouseholdOut(Out):
    household_id: str
    my_member_id: str
    my_role: Literal["manager", "member", "dependent"]
    building: BuildingRef
    apartment: ApartmentRef
    member_count: int


class MemberOut(Out):
    """Hane üyesi; yalnızca aynı hanenin üyelerine döner. Kullanıcı kimliği yoktur."""

    id: str
    display_name: str | None = None
    role: Literal["manager", "member", "dependent"]
    age_group: AgeGroup
    has_phone: bool
    has_account: bool
    is_me: bool
    managed_by_member_id: str | None = None
    usual_facade: Facade | None = None


class MemberCreate(In):
    """Hesapsız üye (bebek, çocuk, telefonu olmayan yetişkin). Hesabı olan kişi daire koduyla
    kendisi katılır."""

    display_name: str | None = Field(default=None, max_length=30)
    age_group: AgeGroup
    has_phone: bool = False
    usual_facade: Facade | None = None


class MemberUpdate(In):
    display_name: str | None = Field(default=None, max_length=30)
    age_group: AgeGroup | None = None
    has_phone: bool | None = None
    usual_facade: Facade | None = None
    # Yalnızca hane yöneticisi, yalnızca hesabı olan üyeler için: manager <-> member
    role: Literal["manager", "member"] | None = None

    @field_validator("age_group", "has_phone")
    @classmethod
    def _not_null(cls, v):
        if v is None:
            raise ValueError("boş olamaz")
        return v


# --- Ek adres ve aktif konum ---------------------------------------------------------

class SavedAddressIn(In):
    label: str = Field(min_length=1, max_length=40)
    kind: AddressKind
    address_text: str = Field(min_length=3, max_length=300)
    latitude: float | None = Field(default=None, ge=-90, le=90)
    longitude: float | None = Field(default=None, ge=-180, le=180)
    building_id: str | None = Field(default=None, max_length=36)

    @model_validator(mode="after")
    def _check(self) -> SavedAddressIn:
        _coords_pair(self.latitude, self.longitude)
        return self


class SavedAddressUpdate(In):
    label: str | None = Field(default=None, min_length=1, max_length=40)
    kind: AddressKind | None = None
    address_text: str | None = Field(default=None, min_length=3, max_length=300)
    latitude: float | None = Field(default=None, ge=-90, le=90)
    longitude: float | None = Field(default=None, ge=-180, le=180)
    building_id: str | None = Field(default=None, max_length=36)

    @model_validator(mode="after")
    def _check(self) -> SavedAddressUpdate:
        if "latitude" in self.model_fields_set or "longitude" in self.model_fields_set:
            _coords_pair(self.latitude, self.longitude)
        for f in ("label", "kind", "address_text"):
            if f in self.model_fields_set and getattr(self, f) is None:
                raise ValueError(f"{f} boş olamaz")
        return self


class SavedAddressOut(Out):
    """Ek adres. building_id bir binaya bağlı olduğunu gösterir; o binanın sakini yapmaz."""

    id: str
    label: str
    kind: AddressKind
    address_text: str
    latitude: float | None = None
    longitude: float | None = None
    building_id: str | None = None
    created_at: datetime


class LocationIn(In):
    mode: LocationMode
    household_id: str | None = None     # mode = home
    address_id: str | None = None       # mode = saved_address
    valid_until: datetime | None = None

    @model_validator(mode="after")
    def _target(self) -> LocationIn:
        need = {LocationMode.HOME: "household_id", LocationMode.SAVED_ADDRESS: "address_id"}
        want = need.get(self.mode)
        for f in ("household_id", "address_id"):
            if f == want and getattr(self, f) is None:
                raise ValueError(f"{self.mode.value} için {f} gerekli")
            if f != want and getattr(self, f) is not None:
                raise ValueError(f"{self.mode.value} için {f} verilmez")
        return self


class LocationOut(Out):
    mode: LocationMode
    household_id: str | None = None
    address_id: str | None = None
    selected_at: datetime | None = None
    valid_until: datetime | None = None
