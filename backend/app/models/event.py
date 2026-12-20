"""Olay (afet ya da tatbikat) ve yoklama kaydı.

- Bir binada aynı anda en fazla bir aktif olay olabilir.
- trigger_source olayın nasıl başladığını açıkça yazar; gerçek deprem kaynağı bağlı değildir.
- CheckIn yalnızca eklenir (değiştirilmez). "Kim hakkında" (subject_member_id) ve "kim bildirdi"
  (reporter_user_id + reporter_role) ayrıdır. Kişinin durumu bu kayıtların birleştirilmesiyle
  hesaplanır (algorithm/engine/merge.py) ve burada saklanmaz.
- Kayıt gelmemesi "yanıt yok" demektir ve bu tabloya yazılmaz. Süre dolunca yoklama ekranı
  kişiyi otomatik "tehlikede" gösterir (app/api/rollcall_v1.py); bu da hesaplanır, saklanmaz.
- Komşu ya da dışarıdan gelen bildirim "safe" olamaz; en fazla "probably_safe" (komşu beyanı).
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import CheckConstraint, Float, ForeignKey, Index, String, Text, text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.types import UTCDateTime
from app.db.base import Base, Timestamps, UUIDPk, str_enum

from .enums import EventKind, EventStatus, ReportedStatus, ReporterRole, TriggerSource


class Event(UUIDPk, Timestamps, Base):
    __tablename__ = "events"

    building_id: Mapped[str] = mapped_column(
        ForeignKey("buildings.id", ondelete="CASCADE"), index=True)
    kind: Mapped[EventKind] = mapped_column(str_enum(EventKind, "event_kind"))
    trigger_source: Mapped[TriggerSource] = mapped_column(
        str_enum(TriggerSource, "trigger_source"))
    is_simulated: Mapped[bool] = mapped_column(default=False)
    status: Mapped[EventStatus] = mapped_column(
        str_enum(EventStatus, "event_status"), default=EventStatus.ACTIVE)
    started_by_user_id: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"))
    started_at: Mapped[datetime] = mapped_column(UTCDateTime)
    closed_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    # Dış tetikleyicinin kimliği (örn. resmî akıştaki deprem kimliği). Aynı tetikleme aynı
    # binada ikinci bir olay açamaz (0005). Elle başlatmada boş.
    external_ref: Mapped[str | None] = mapped_column(String(100))

    __table_args__ = (
        CheckConstraint(
            "(status = 'active' AND closed_at IS NULL) OR "
            "(status = 'closed' AND closed_at IS NOT NULL AND closed_at >= started_at)",
            name="status_closed_at"),
        CheckConstraint("trigger_source <> 'simulated_official' OR is_simulated",
                        name="simulated_flag"),
        Index("uq_events_one_active_per_building", "building_id", unique=True,
              sqlite_where=text("status = 'active'"),
              postgresql_where=text("status = 'active'")),
        Index("uq_events_building_trigger_ref", "building_id", "trigger_source", "external_ref",
              unique=True),
    )


class CheckIn(Timestamps, Base):
    __tablename__ = "check_ins"

    # İstemcide üretilen UUID: aynı kayıt iki kez gelirse tek sayılır
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    event_id: Mapped[str] = mapped_column(ForeignKey("events.id", ondelete="CASCADE"))
    # Anonimleştirilince (ya da üye silinince) boşalır; durum ve zaman kalır
    subject_member_id: Mapped[str | None] = mapped_column(
        ForeignKey("household_members.id", ondelete="SET NULL"))
    # Bildirimin ait olduğu daire. Komşu beyanı kişi belirtmeden yalnızca daire için olabilir;
    # kişi bildirimlerinde de doldurulur (kişi kaydı silinse de daire geçmişi kalsın).
    apartment_id: Mapped[str | None] = mapped_column(
        ForeignKey("apartments.id", ondelete="SET NULL"))
    reporter_user_id: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"))
    reporter_role: Mapped[ReporterRole] = mapped_column(str_enum(ReporterRole, "reporter_role"))
    reported_status: Mapped[ReportedStatus] = mapped_column(
        str_enum(ReportedStatus, "reported_status"))
    # Hane üyesi başkası adına bildirirken kendi durumu (telefonsuz üye kuralı)
    reporter_self_status: Mapped[ReportedStatus | None] = mapped_column(
        str_enum(ReportedStatus, "reporter_self_status"))
    note: Mapped[str | None] = mapped_column(String(280))      # "yardım lazım" açıklaması
    reported_at: Mapped[datetime] = mapped_column(UTCDateTime)  # telefondaki an
    received_at: Mapped[datetime] = mapped_column(UTCDateTime)  # sunucuya ulaştığı an
    signature: Mapped[str | None] = mapped_column(Text)
    # (0007) Kişi "konumumla gönder" derse bildirimin yapıldığı an telefonun konumu. Yalnızca
    # isteyerek paylaşılır; yönetici / ekip haritasında ada bağlanmadan gösterilir.
    latitude: Mapped[float | None] = mapped_column(Float)
    longitude: Mapped[float | None] = mapped_column(Float)
    location_accuracy_m: Mapped[float | None] = mapped_column(Float)
    anonymized_at: Mapped[datetime | None] = mapped_column(UTCDateTime)

    __table_args__ = (
        CheckConstraint(
            "reported_status <> 'safe' OR reporter_role IN ('self', 'household', 'rescue_team')",
            name="safe_only_from_trusted"),
        CheckConstraint(
            "reporter_role NOT IN ('neighbor', 'outside') OR reported_status <> 'not_in_building'",
            name="outsider_cannot_place"),
        CheckConstraint(
            "(latitude IS NULL AND longitude IS NULL) OR "
            "(latitude BETWEEN -90 AND 90 AND longitude BETWEEN -180 AND 180)",
            name="location_valid"),
        Index("ix_check_ins_event_id_subject_member_id", "event_id", "subject_member_id"),
        Index("ix_check_ins_received_at", "received_at"),
        Index("ix_check_ins_event_id_apartment_id", "event_id", "apartment_id"),
    )
