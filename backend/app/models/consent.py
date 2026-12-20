"""İzin / onay kayıtları (KVKK). Silinmez; geri çekilince revoked_at dolar, geçmiş kalır.

Onayın konusu ya bir hesap (subject_user_id) ya da hesapsız bir hane üyesidir
(subject_member_id); ikisi birden olamaz. Hesapsız üye için onayı hane yöneticisi verir
(granted_by_user_id).
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import CheckConstraint, ForeignKey, Index, String
from sqlalchemy.orm import Mapped, mapped_column

from app.core.types import UTCDateTime
from app.db.base import Base, Timestamps, UUIDPk, str_enum

from .enums import ConsentKind


class Consent(UUIDPk, Timestamps, Base):
    __tablename__ = "consents"

    kind: Mapped[ConsentKind] = mapped_column(str_enum(ConsentKind, "consent_kind"))
    subject_user_id: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"))
    subject_member_id: Mapped[str | None] = mapped_column(
        ForeignKey("household_members.id", ondelete="CASCADE"))
    granted_by_user_id: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"))
    policy_version: Mapped[str] = mapped_column(String(20))   # aydınlatma metni sürümü
    granted_at: Mapped[datetime] = mapped_column(UTCDateTime)
    revoked_at: Mapped[datetime | None] = mapped_column(UTCDateTime)

    __table_args__ = (
        CheckConstraint(
            "(subject_user_id IS NOT NULL AND subject_member_id IS NULL) OR "
            "(subject_user_id IS NULL AND subject_member_id IS NOT NULL)",
            name="one_subject"),
        CheckConstraint("revoked_at IS NULL OR revoked_at >= granted_at", name="revoke_after_grant"),
        Index("ix_consents_subject_user_id_kind", "subject_user_id", "kind"),
        Index("ix_consents_subject_member_id_kind", "subject_member_id", "kind"),
    )
