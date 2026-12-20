"""/v1 yakın bina arama, olay bildirimi ve ekip öncelik özeti şemaları.

Hiçbir yanıtta isim, telefon, sağlık bilgisi ya da bildirenin kimliği yoktur. Olay bildirimleri
kaynak ve doğrulama durumuyla döner; resmî kaynak bağlı olmadığı için `official` her zaman false.
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.models import BuildingStatus, Facade, IncidentKind, IncidentSource, Verification
from app.schemas.rollcall_v1 import Counts, EventOut, ShownSource

NEARBY_DEFAULT_M = 300
NEARBY_MAX_M = 1000


class In(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


# --- yakın bina ----------------------------------------------------------------------

class NearbyIn(In):
    """Konum gövdede gelir (adres satırına ve sunucu kayıtlarına düşmesin); saklanmaz."""

    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    radius_m: int = Field(default=NEARBY_DEFAULT_M, ge=50, le=NEARBY_MAX_M)


class NearbyBuilding(BaseModel):
    id: str
    name: str
    neighborhood: str
    street: str
    door_no: str
    status: BuildingStatus          # draft: yönetici açtı, adres doğrulanmadı
    distance_m: int                 # 10 m'ye yuvarlanmış
    has_active_event: bool
    can_report_nearby: bool         # yakındaki kullanıcı olarak olay bildirebilir mi (mesafe)
    # Yalnızca ekip için: binadaki olay bildirimi sayıları (kişi bilgisi yok)
    incidents_unverified: int | None = None
    incidents_confirmed: int | None = None


# --- yakındaki yardım haritası --------------------------------------------------------

class HelpPoint(BaseModel):
    """Yardım isteyen bir kişinin yeri. İsim, not, daire numarası, telefon yok.

    - location_source "shared": kişi "konumumla gönder" dedi; nokta o an telefonun yeri.
    - location_source "building": konum paylaşılmadı; nokta binanın kayıtlı konumu.
    """

    latitude: float
    longitude: float
    accuracy_m: float | None = None
    location_source: Literal["shared", "building"]
    floor_number: int               # kurtarana yol gösterir; daireyi tek başına belli etmez
    source: ShownSource | None = None
    verified: bool
    since: datetime | None = None


class HelpBuilding(BaseModel):
    id: str
    name: str
    neighborhood: str
    street: str
    door_no: str
    latitude: float
    longitude: float
    distance_m: int                 # 10 m'ye yuvarlanmış
    event: EventOut
    summary: Counts                 # yalnızca sayılar
    help_points: list[HelpPoint]


class HelpMapOut(BaseModel):
    radius_m: int
    buildings: list[HelpBuilding]   # yalnızca aktif olayı olan binalar, yakından uzağa


# --- olay bildirimi ------------------------------------------------------------------

PEOPLE_COUNT_KINDS = {IncidentKind.SOUND_HEARD, IncidentKind.PERSON_EXTRACTED}


class IncidentIn(In):
    id: UUID = Field(description="Telefonda üretilen kimlik; tekrar gönderim tek sayılır")
    kind: IncidentKind
    floor_id: str | None = Field(default=None, max_length=36)
    apartment_id: str | None = Field(default=None, max_length=36)
    people_count: int | None = Field(default=None, ge=1, le=500,
                                     description="Yalnızca sound_heard ve person_extracted")
    note: str | None = Field(default=None, max_length=280)
    reported_at: datetime | None = None
    # Yalnızca binayla ilişkisi olmayan (yakındaki) kullanıcı için gerekli; saklanmaz
    latitude: float | None = Field(default=None, ge=-90, le=90)
    longitude: float | None = Field(default=None, ge=-180, le=180)

    @model_validator(mode="after")
    def _check(self):
        if self.people_count is not None and self.kind not in PEOPLE_COUNT_KINDS:
            raise ValueError("people_count yalnızca sound_heard ve person_extracted için")
        if (self.latitude is None) != (self.longitude is None):
            raise ValueError("latitude ve longitude birlikte verilmeli")
        return self


class VerificationIn(In):
    status: Literal["confirmed", "rejected"]


class IncidentOut(BaseModel):
    id: str
    event_id: str | None = None
    kind: IncidentKind
    floor_number: int | None = None
    floor_label: str | None = None
    apartment_number: str | None = None
    people_count: int | None = None
    note: str | None = None          # yalnızca bildirene ve ekibe
    source: IncidentSource
    verification: Verification
    verified_at: datetime | None = None
    official: bool = False           # resmî kaynak bağlı değil; her zaman false
    reported_by_me: bool
    reported_at: datetime
    received_at: datetime


# --- ekip öncelik özeti --------------------------------------------------------------

Priority = Literal["high", "medium", "normal", "low"]


class IncidentBrief(BaseModel):
    id: str
    kind: IncidentKind
    source: IncidentSource
    verification: Verification
    people_count: int | None = None
    reported_at: datetime


class Totals(BaseModel):
    people: int = 0
    needs_help: int = 0           # kişi ya da hanesi / ekip "yardım lazım" dedi
    danger: int = 0               # otomatik (süre doldu, hiç bilgi yok); doğrulanmamış
    no_response: int = 0
    pending_statements: int = 0   # teyit bekleyen komşu beyanı
    incidents_unverified: int = 0
    incidents_confirmed: int = 0
    incidents_rejected: int = 0


class AreaPriority(BaseModel):
    priority: Priority
    reasons: list[str]            # örn. needs_help, sound_heard_unverified, auto_danger


class ApartmentPriority(AreaPriority):
    floor_number: int
    floor_label: str | None = None
    apartment_number: str
    facade: Facade | None = None
    registered: bool
    people: int
    needs_help: int
    danger: int
    no_response: int
    safe: int
    probably_safe: int
    not_in_building: int
    pending_statements: int
    incidents: list[IncidentBrief]


class FloorPriority(AreaPriority):
    floor_number: int
    floor_label: str | None = None
    incidents: list[IncidentBrief]


class BuildingPriority(AreaPriority):
    incidents: list[IncidentBrief]


class TeamSummaryOut(BaseModel):
    event: EventOut
    generated_at: datetime
    danger_after_minutes: int
    totals: Totals
    building: BuildingPriority                 # bina geneli bildirimler (kat/daire belirtilmemiş)
    floors: list[FloorPriority]                # yalnızca kat düzeyinde bildirimi olan katlar
    apartments: list[ApartmentPriority]        # öncelik sırasına göre (yüksek → düşük)
