"""yoklama: check_ins.apartment_id (daire için komşu beyanı ve daire geçmişi)

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-20
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("check_ins") as b:
        b.add_column(sa.Column("apartment_id", sa.String(length=36), nullable=True))
        b.create_foreign_key(op.f("fk_check_ins_apartment_id_apartments"), "apartments",
                             ["apartment_id"], ["id"], ondelete="SET NULL")
        b.create_index("ix_check_ins_event_id_apartment_id", ["event_id", "apartment_id"])


def downgrade() -> None:
    with op.batch_alter_table("check_ins") as b:
        b.drop_index("ix_check_ins_event_id_apartment_id")
        b.drop_constraint(op.f("fk_check_ins_apartment_id_apartments"), type_="foreignkey")
        b.drop_column("apartment_id")
