"""Bina olay bildirimi (ağır hasar, çökme, ses duyuldu, kişi çıkarıldı, ekip binada).

- Yoklamadan (check_ins) ayrıdır: kişi hakkında değil, bina / kat / daire hakkındadır ve kişisel
  veri taşımaz (isim, telefon, sağlık alanı yok; serbest not yalnızca bildirene ve ekibe döner).
- Her kayıtta kaynak (source), bildiren, telefondaki an (reported_at), sunucuya ulaşma anı
  (received_at) ve doğrulama durumu ayrı alanlardadır.
- Sakin, yönetici ya da yakındaki kullanıcının bildirimi "unverified" başlar; yalnızca yetkili
  ekip "confirmed" / "rejected" yapabilir. Ekibin kendi bildirimi "confirmed" başlar.
  Resmî kaynak bağlı değildir; hiçbir kayıt resmî bilgi olarak sunulmaz.
- Kayıt yalnızca eklenir; reddedilen bildirim silinmez, durumu değişir (kim, ne zaman).
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import CheckConstraint, ForeignKey, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.core.types import UTCDateTime
from app.db.base import Base, Timestamps, str_enum

from .enums import IncidentKind, IncidentSource, Verification


class IncidentReport(Timestamps, Base):
    __tablename__ = "incident_reports"

    # İstemcide üretilen UUID: tekrar gönderim tek sayılır
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    building_id: Mapped[str] = mapped_column(ForeignKey("buildings.id", ondelete="CASCADE"))
    # Bildirim anında aktif olay (yoksa boş: hasar olay başlamadan da bildirilebilir)
    event_id: Mapped[str | None] = mapped_column(ForeignKey("events.id", ondelete="SET NULL"))
    kind: Mapped[IncidentKind] = mapped_column(str_enum(IncidentKind, "incident_kind"))
    # Yer: bina geneli (ikisi de boş), kat ya da daire
    floor_id: Mapped[str | None] = mapped_column(ForeignKey("floors.id", ondelete="SET NULL"))
    apartment_id: Mapped[str | None] = mapped_column(
        ForeignKey("apartments.id", ondelete="SET NULL"))
    people_count: Mapped[int | None] = mapped_column(Integer)   # örn. çıkarılan kişi sayısı
    note: Mapped[str | None] = mapped_column(String(280))
    source: Mapped[IncidentSource] = mapped_column(str_enum(IncidentSource, "incident_source"))
    reporter_user_id: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"))
    reported_at: Mapped[datetime] = mapped_column(UTCDateTime)
    received_at: Mapped[datetime] = mapped_column(UTCDateTime)
    verification: Mapped[Verification] = mapped_column(
        str_enum(Verification, "verification"), default=Verification.UNVERIFIED)
    verified_by_user_id: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"))
    verified_at: Mapped[datetime | None] = mapped_column(UTCDateTime)

    __table_args__ = (
        CheckConstraint("people_count IS NULL OR people_count BETWEEN 1 AND 500",
                        name="people_count_range"),
        # Teyit/ret yalnızca kim ve ne zaman bilgisiyle; teyitsiz kayıtta bu alanlar boş
        CheckConstraint("(verification = 'unverified' AND verified_at IS NULL) OR "
                        "(verification <> 'unverified' AND verified_at IS NOT NULL)",
                        name="verified_at_set"),
        # Ekip dışındaki kaynak kendi bildirimini teyitli başlatamaz (uygulama da ekip dışına
        # teyit yetkisi vermez); ekip kaynağı her zaman teyitlidir.
        CheckConstraint("source <> 'rescue_team' OR verification = 'confirmed'",
                        name="team_reports_confirmed"),
        Index("ix_incident_reports_building_id_received_at", "building_id", "received_at"),
        Index("ix_incident_reports_event_id", "event_id"),
        Index("ix_incident_reports_reporter_user_id_received_at",
              "reporter_user_id", "received_at"),
    )
