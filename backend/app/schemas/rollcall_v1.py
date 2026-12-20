"""/v1 yoklama şemaları.

Durum değerleri:
- Bildirilebilen (kişi, hane, ekip): safe, needs_help, not_in_building
- Komşu beyanı: yalnızca probably_safe (doğrulanmamış)
- Hesaplanan (asla kaydedilmez, kişinin cevabı sayılmaz):
  - no_response: hiç bildirim yok, süre henüz dolmadı.
  - danger: olay başladıktan BK_ROLLCALL_DANGER_MINUTES dakika sonra hâlâ hiçbir bilgi yok.
    Kaynağı "system", doğrulanmamış. Kişi ya da hanesi bildirim yapınca kalkar.
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.models import AgeGroup, EventKind, EventStatus, TriggerSource

ReportableStatus = Literal["safe", "needs_help", "not_in_building"]
ShownStatus = Literal["safe", "probably_safe", "needs_help", "not_in_building", "no_response",
                      "danger"]
Source = Literal["self", "household", "neighbor", "rescue_team", "outside"]
ShownSource = Literal["self", "household", "neighbor", "rescue_team", "outside", "system"]


class In(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class EventStart(In):
    kind: EventKind = Field(description="earthquake (gerçek) ya da drill (tatbikat)")


class EventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    kind: EventKind
    trigger_source: TriggerSource
    is_simulated: bool
    status: EventStatus
    started_at: datetime
    closed_at: datetime | None = None


class DispatchOut(BaseModel):
    """Yoklama bildirimi gönderim denemesi. Alıcı listesi ve kişisel veri yok."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    channel: str
    template: str
    provider: str
    status: Literal["not_configured", "no_recipients", "dev_logged", "sent", "partial",
                    "failed"]
    recipient_count: int      # hedeflenen cihaz (kayıtlı bildirim belirteci) sayısı
    user_count: int           # binada hesabı olan sakin sayısı
    delivered_count: int
    failed_count: int
    error: str | None = None
    attempted_at: datetime


class EventStartOut(EventOut):
    notification: DispatchOut | None = None


class ActiveEventOut(BaseModel):
    event: EventOut | None


class LocationIn(In):
    """Telefonun konumu. Yalnızca kişi "konumumla gönder" seçerse gelir."""

    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    accuracy_m: float | None = Field(default=None, ge=0, le=100_000)


class CheckInIn(In):
    """Kişinin kendi adına ya da yetkili olduğu hane üyesi adına bildirim."""

    id: UUID = Field(description="Telefonda üretilen kimlik; aynı bildirim iki kez sayılmaz")
    subject_member_id: str = Field(max_length=36)
    status: ReportableStatus
    note: str | None = Field(default=None, max_length=280)
    # Başkası adına bildirirken bildirenin kendi durumu (isteğe bağlı)
    reporter_self_status: ReportableStatus | None = None
    reported_at: datetime | None = Field(
        default=None, description="Telefondaki an (çevrimdışı bildirim için); yoksa sunucu saati")
    location: LocationIn | None = Field(
        default=None, description="İsteğe bağlı: kişi 'konumumla gönder' seçtiyse")


class NeighborStatementIn(In):
    """Komşunun gördüğü daire / kişi için 'muhtemelen güvende' beyanı. Doğrulanmamıştır."""

    id: UUID
    apartment_id: str = Field(max_length=36)
    subject_member_id: str | None = Field(default=None, max_length=36)
    note: str | None = Field(default=None, max_length=280)
    reported_at: datetime | None = None


class CheckInOut(BaseModel):
    """Tek bir bildirim kaydı. Bildirenin kimliği yoktur; yalnızca türü (source)."""

    id: str
    event_id: str
    subject_member_id: str | None = None
    apartment_id: str | None = None
    status: Literal["safe", "probably_safe", "needs_help", "not_in_building"]
    source: Source
    verified: bool                    # komşu / dışarıdan beyan: false
    reported_by_me: bool
    note: str | None = None
    reporter_self_status: str | None = None
    location_shared: bool = False
    reported_at: datetime
    received_at: datetime


class Counts(BaseModel):
    safe: int = 0
    probably_safe: int = 0
    needs_help: int = 0
    not_in_building: int = 0
    no_response: int = 0
    danger: int = 0                   # süre doldu, hiç bilgi yok (otomatik, kaynak: system)


class NeighborStatementSummary(BaseModel):
    count: int
    last_at: datetime


class MemberStatus(BaseModel):
    """Yalnızca kişinin KENDİ hanesi için (isim dahil)."""

    member_id: str
    display_name: str | None = None
    age_group: AgeGroup
    has_phone: bool
    status: ShownStatus
    source: ShownSource | None = None
    verified: bool
    last_update_at: datetime | None = None
    note: str | None = None


class ApartmentRollCall(BaseModel):
    """Daire satırı: yönetici / ekip / komşu görünümünde gereken en az bilgi. İsim yok."""

    apartment_id: str
    apartment_number: str
    floor_number: int
    registered: bool
    people: int
    counts: Counts
    last_update_at: datetime | None = None
    neighbor_statement: NeighborStatementSummary | None = None
    # Yalnızca ekip görünümünde: kişi başına TeamPersonView satırları
    team_people: list[dict] | None = None


class MapPoint(BaseModel):
    """Haritada bir kişi. İsim, telefon, sağlık bilgisi yok.

    - location_source "shared": kişi bildirimi "konumumla" gönderdi; nokta o an telefonun yeri.
    - location_source "building": konum paylaşılmadı; nokta binanın kayıtlı konumu.
    """

    status: ShownStatus
    source: ShownSource | None = None
    verified: bool
    latitude: float
    longitude: float
    accuracy_m: float | None = None
    location_source: Literal["shared", "building"]
    apartment_number: str
    floor_number: int
    last_update_at: datetime | None = None


class BuildingPoint(BaseModel):
    id: str
    name: str
    latitude: float | None = None
    longitude: float | None = None


class RollCallMapOut(BaseModel):
    event: EventOut | None
    building: BuildingPoint
    danger_after_minutes: int
    summary: Counts
    points: list[MapPoint]
    # Konumu bilinmeyen (paylaşılmamış ve binanın konumu kayıtlı değil) kişi sayısı
    unplaced: int


class RollCallOut(BaseModel):
    event: EventOut | None
    view: Literal["resident", "manager", "team"]
    danger_after_minutes: int   # yanıtsız kişi bu kadar dakika sonra "tehlikede" gösterilir
    summary: Counts
    apartments: list[ApartmentRollCall]
    # Yalnızca sakin görünümünde: kendi hanesi (isimlerle)
    my_household: list[MemberStatus] | None = None
