"""ESKİ PROTOTİP tabloları (Aşama 1 + değişiklik notu 2) — geçici.

Şu an çalışan uç noktalar bu tabloları kullanır. Yeni veri modeli app/models/ altındaki diğer
dosyalardadır ve Alembic ile kurulur; adlar çakışmasın diye buradaki tablolar "proto_" öneklidir
ve hâlâ create_all ile kurulur. Uç noktalar yeni modele taşınınca bu dosya silinecektir.

- Bir daire = bir hane. Algoritmadaki household_id, units.id'dir; notta geçen "households"
  alanları (last_confirmed_at, next_check_at) bu tablodadır.
- Yalnızca SQLite ve Postgres'te aynı çalışan tipler: JSON yok, zamanlar UTC.
- İsim isteğe bağlıdır (display_name) ve yalnızca aynı hanedekilere gösterilir.
- Sağlık bilgisi (yatalak, tekerlekli sandalye, oksijen) person_needs'te ve açık onaya bağlıdır.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    Boolean,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.db import Base
from app.core.types import UTCDateTime as DT

AGE_GROUPS = ("adult", "child", "baby", "elderly")
NEEDS = ("bedridden", "wheelchair", "oxygen", "pet")
HEALTH_NEEDS = ("bedridden", "wheelchair", "oxygen")
CHECK_INTERVAL_DAYS = 182

# --- Hesaplar ve cihazlar ----------------------------------------------------------


class Account(Base):
    """Yönetici ve ekip hesabı (e-posta bağlantısıyla giriş). Sakinlerin hesabı yoktur."""

    __tablename__ = "proto_accounts"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    email: Mapped[str] = mapped_column(String(254), unique=True)
    role: Mapped[str] = mapped_column(String(16))                 # admin | team
    org: Mapped[str | None] = mapped_column(String(80))
    created_at: Mapped[datetime] = mapped_column(DT)


class MagicLink(Base):
    __tablename__ = "proto_magic_links"
    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    email: Mapped[str] = mapped_column(String(254))
    expires_at: Mapped[datetime] = mapped_column(DT)
    used_at: Mapped[datetime | None] = mapped_column(DT)


class Device(Base):
    """Telefon ilk açılışta ECDSA P-256 anahtar çifti üretir; id açık anahtarın özetidir."""

    __tablename__ = "proto_devices"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    public_key: Mapped[str | None] = mapped_column(Text)
    person_id: Mapped[str | None] = mapped_column(ForeignKey("proto_persons.id", ondelete="SET NULL"))
    account_id: Mapped[str | None] = mapped_column(ForeignKey("proto_accounts.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(DT)
    last_seen_at: Mapped[datetime | None] = mapped_column(DT)


class JoinAttempt(Base):
    __tablename__ = "proto_join_attempts"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    device_id: Mapped[str] = mapped_column(String(64), index=True)
    ts: Mapped[datetime] = mapped_column(DT)
    success: Mapped[bool] = mapped_column(Boolean)


# --- Bina, daire (hane), oda -------------------------------------------------------


class Building(Base):
    __tablename__ = "proto_buildings"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(80))
    province: Mapped[str] = mapped_column(String(60))
    district: Mapped[str] = mapped_column(String(60))
    neighborhood: Mapped[str] = mapped_column(String(100))
    street: Mapped[str] = mapped_column(String(100))
    door_no: Mapped[str] = mapped_column(String(20))
    address_key: Mapped[str] = mapped_column(String(400), index=True)
    lat: Mapped[float] = mapped_column(Float)
    lng: Mapped[float] = mapped_column(Float)
    floors: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(16))              # draft | verified
    admin_account_id: Mapped[str] = mapped_column(ForeignKey("proto_accounts.id"))
    damage_status: Mapped[str | None] = mapped_column(String(32))
    nearby_helpers_visible: Mapped[bool] = mapped_column(Boolean, default=True)
    synthetic: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DT)
    expires_at: Mapped[datetime | None] = mapped_column(DT)       # taslak: 7 gün
    verified_at: Mapped[datetime | None] = mapped_column(DT)
    updated_at: Mapped[datetime | None] = mapped_column(DT)       # /state?since= ve uyarı satırı

    units: Mapped[list[Unit]] = relationship(back_populates="building", cascade="all, delete-orphan",
                                             order_by="(Unit.floor, Unit.position)")

    __table_args__ = (
        # Doğrulanmış bina adresi kilitler; taslaklar aynı adreste birden fazla olabilir (1.9)
        Index("proto_uq_verified_address", "address_key", unique=True,
              sqlite_where=text("status = 'verified'"),
              postgresql_where=text("status = 'verified'")),
    )


class Unit(Base):
    """Daire = hane."""

    __tablename__ = "proto_units"
    id: Mapped[str] = mapped_column(String(80), primary_key=True)
    building_id: Mapped[str] = mapped_column(ForeignKey("proto_buildings.id", ondelete="CASCADE"), index=True)
    label: Mapped[str] = mapped_column(String(16))
    floor: Mapped[int] = mapped_column(Integer)
    position: Mapped[int] = mapped_column(Integer)
    facade: Mapped[str] = mapped_column(String(8))
    street_side: Mapped[str] = mapped_column(String(8))
    unit_type: Mapped[str] = mapped_column(String(4))
    invite_code: Mapped[str] = mapped_column(String(9), unique=True)
    responsible_person_id: Mapped[str | None] = mapped_column(
        ForeignKey("proto_persons.id", ondelete="SET NULL", use_alter=True))
    plan_completed_at: Mapped[datetime | None] = mapped_column(DT)
    # 6 aylık bilgi kontrolü (değişiklik notu 2, madde 8)
    last_confirmed_at: Mapped[datetime | None] = mapped_column(DT)
    next_check_at: Mapped[datetime | None] = mapped_column(DT)

    building: Mapped[Building] = relationship(back_populates="units")
    rooms: Mapped[list[Room]] = relationship(back_populates="unit", cascade="all, delete-orphan",
                                             order_by="Room.position")

    __table_args__ = (UniqueConstraint("building_id", "label"),)


class Room(Base):
    __tablename__ = "proto_rooms"
    id: Mapped[str] = mapped_column(String(96), primary_key=True)
    unit_id: Mapped[str] = mapped_column(ForeignKey("proto_units.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(40))
    kind: Mapped[str] = mapped_column(String(16))
    side: Mapped[str | None] = mapped_column(String(8))
    position: Mapped[int] = mapped_column(Integer)

    unit: Mapped[Unit] = relationship(back_populates="rooms")


# --- Kişiler -----------------------------------------------------------------------


class Person(Base):
    """Kişi. İsim isteğe bağlıdır; kimlik no, telefon no ve rehber hiç istenmez."""

    __tablename__ = "proto_persons"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    display_name: Mapped[str | None] = mapped_column(String(30))
    age_group: Mapped[str] = mapped_column(String(8))            # adult | child | baby | elderly
    has_phone: Mapped[bool] = mapped_column(Boolean, default=True)
    health_consent_at: Mapped[datetime | None] = mapped_column(DT)
    night_room_id: Mapped[str | None] = mapped_column(ForeignKey("proto_rooms.id", ondelete="SET NULL"))
    active_mode: Mapped[str] = mapped_column(String(10), default="building")
    active_unit_id: Mapped[str | None] = mapped_column(ForeignKey("proto_units.id", ondelete="SET NULL"))
    active_selected_at: Mapped[datetime | None] = mapped_column(DT)
    active_until: Mapped[datetime | None] = mapped_column(DT)
    created_at: Mapped[datetime] = mapped_column(DT)


class PersonNeed(Base):
    """Özel durum. İlk üçü sağlık bilgisidir; health_consent_at boşsa kaydedilmez."""

    __tablename__ = "proto_person_needs"
    person_id: Mapped[str] = mapped_column(ForeignKey("proto_persons.id", ondelete="CASCADE"), primary_key=True)
    need: Mapped[str] = mapped_column(String(12), primary_key=True)   # bedridden | wheelchair | oxygen | pet


class PersonUnit(Base):
    __tablename__ = "proto_person_units"
    person_id: Mapped[str] = mapped_column(ForeignKey("proto_persons.id", ondelete="CASCADE"), primary_key=True)
    unit_id: Mapped[str] = mapped_column(ForeignKey("proto_units.id", ondelete="CASCADE"), primary_key=True)
    label: Mapped[str | None] = mapped_column(String(30))
    calendar_weekdays: Mapped[str | None] = mapped_column(String(20))  # "0,1,2,3,4" (0=Pzt)
    joined_at: Mapped[datetime] = mapped_column(DT)


class Guest(Base):
    __tablename__ = "proto_guests"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    unit_id: Mapped[str] = mapped_column(ForeignKey("proto_units.id", ondelete="CASCADE"), index=True)
    count: Mapped[int] = mapped_column(Integer)
    until: Mapped[datetime] = mapped_column(DT)
    guest_person_id: Mapped[str | None] = mapped_column(ForeignKey("proto_persons.id", ondelete="SET NULL"))


class Resource(Base):
    __tablename__ = "proto_resources"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    person_id: Mapped[str] = mapped_column(ForeignKey("proto_persons.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(16))

    __table_args__ = (UniqueConstraint("person_id", "kind"),)


# --- Olay ve bildirimler -----------------------------------------------------------


class Event(Base):
    """Afet olayı ya da tatbikat (yoklama). Oda ve kişi ayrıntısı komşulara yalnızca
    status='active' iken açılır."""

    __tablename__ = "proto_events"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    building_id: Mapped[str] = mapped_column(ForeignKey("proto_buildings.id", ondelete="CASCADE"), index=True)
    trigger_kind: Mapped[str] = mapped_column(String(16))         # official | shake | damage | manual
    is_drill: Mapped[bool] = mapped_column(Boolean, default=False)
    status: Mapped[str] = mapped_column(String(8), default="active")   # active | closed
    started_at: Mapped[datetime] = mapped_column(DT)
    closed_at: Mapped[datetime | None] = mapped_column(DT)
    handed_over_at: Mapped[datetime | None] = mapped_column(DT)


class Report(Base):
    """Algoritma B'nin girdisi. id istemcide üretilen UUID v4; aynı id ikinci kez gelirse
    duplicate döner. Olay kapandıktan 90 gün sonra (ya da kişi hesabını silince)
    anonimleştirilir: kişi ve cihaz boşaltılır, durum ve zaman kalır."""

    __tablename__ = "proto_reports"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    event_id: Mapped[str | None] = mapped_column(ForeignKey("proto_events.id", ondelete="SET NULL"), index=True)
    subject_person_id: Mapped[str | None] = mapped_column(
        ForeignKey("proto_persons.id", ondelete="SET NULL"), index=True)
    reporter_device_id: Mapped[str | None] = mapped_column(String(64))
    reporter_role: Mapped[str] = mapped_column(String(10))
    status: Mapped[str] = mapped_column(String(16))
    reporter_self_status: Mapped[str | None] = mapped_column(String(16))
    ts: Mapped[datetime] = mapped_column(DT)
    signature: Mapped[str | None] = mapped_column(Text)
    received_at: Mapped[datetime] = mapped_column(DT)
    anonymized_at: Mapped[datetime | None] = mapped_column(DT)


class ExternalReport(Base):
    """Komşu notları, bina dışından bildirimler ve kayıtsız bina olayları (G)."""

    __tablename__ = "proto_external_reports"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    device_id: Mapped[str | None] = mapped_column(String(64), index=True)
    building_id: Mapped[str | None] = mapped_column(ForeignKey("proto_buildings.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(20))
    source: Mapped[str] = mapped_column(String(10))
    floor: Mapped[int | None] = mapped_column(Integer)
    facade: Mapped[str | None] = mapped_column(String(8))
    count: Mapped[int | None] = mapped_column(Integer)
    text: Mapped[str | None] = mapped_column(Text)
    lat: Mapped[float] = mapped_column(Float)
    lng: Mapped[float] = mapped_column(Float)
    photo_path: Mapped[str | None] = mapped_column(String(200))
    ts: Mapped[datetime] = mapped_column(DT)
    received_at: Mapped[datetime] = mapped_column(DT)


class Alert(Base):
    __tablename__ = "proto_alerts"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    event_id: Mapped[str | None] = mapped_column(ForeignKey("proto_events.id", ondelete="CASCADE"))
    unit_id: Mapped[str] = mapped_column(ForeignKey("proto_units.id", ondelete="CASCADE"))
    resource: Mapped[str] = mapped_column(String(16))
    person_id: Mapped[str] = mapped_column(ForeignKey("proto_persons.id", ondelete="CASCADE"), index=True)
    sent_at: Mapped[datetime] = mapped_column(DT)
    response: Mapped[str | None] = mapped_column(String(10))
    responded_at: Mapped[datetime | None] = mapped_column(DT)


# --- Sinyaller ---------------------------------------------------------------------


class Signal(Base):
    __tablename__ = "proto_signals"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    person_id: Mapped[str] = mapped_column(ForeignKey("proto_persons.id", ondelete="CASCADE"), index=True)
    building_id: Mapped[str] = mapped_column(ForeignKey("proto_buildings.id", ondelete="CASCADE"))
    kind: Mapped[str] = mapped_column(String(20))
    ts: Mapped[datetime] = mapped_column(DT)


class QuakeNotice(Base):
    __tablename__ = "proto_quake_notices"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    magnitude: Mapped[float] = mapped_column(Float)
    lat: Mapped[float] = mapped_column(Float)
    lng: Mapped[float] = mapped_column(Float)
    ts: Mapped[datetime] = mapped_column(DT)


class ShakeSignal(Base):
    __tablename__ = "proto_shake_signals"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    device_id: Mapped[str] = mapped_column(String(64))
    building_id: Mapped[str] = mapped_column(ForeignKey("proto_buildings.id", ondelete="CASCADE"), index=True)
    ts: Mapped[datetime] = mapped_column(DT)


# --- Yönetim ve kayıt --------------------------------------------------------------


class VacateRequest(Base):
    __tablename__ = "proto_vacate_requests"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    unit_id: Mapped[str] = mapped_column(ForeignKey("proto_units.id", ondelete="CASCADE"), index=True)
    requested_by: Mapped[str] = mapped_column(ForeignKey("proto_accounts.id"))
    requested_at: Mapped[datetime] = mapped_column(DT)
    effective_at: Mapped[datetime] = mapped_column(DT)
    status: Mapped[str] = mapped_column(String(10))            # pending | objected | done


class AccessLog(Base):
    """Devir özeti ve ekip paneli erişimleri (değişiklik notu 2, madde 10)."""

    __tablename__ = "proto_access_log"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    device_id: Mapped[str | None] = mapped_column(String(64))
    team_user_id: Mapped[str | None] = mapped_column(String(64))
    building_id: Mapped[str | None] = mapped_column(String(64), index=True)
    action: Mapped[str] = mapped_column(String(24))            # view_handover | view_team_panel
    ts: Mapped[datetime] = mapped_column(DT, index=True)


class AuditLog(Base):
    """Yönetim işlemleri: boşaltma, kod yenileme, bina açma denemeleri, olay açma/kapama."""

    __tablename__ = "proto_audit_log"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    ts: Mapped[datetime] = mapped_column(DT, index=True)
    actor: Mapped[str] = mapped_column(String(80))
    action: Mapped[str] = mapped_column(String(40), index=True)
    target: Mapped[str | None] = mapped_column(String(80))
    detail: Mapped[str | None] = mapped_column(Text)           # JSON metni
