"""auth: şifre özeti, giriş kilidi, oturumlar ve erişim kaydı

- users: password_hash, failed_login_count, locked_until; auth_method'a 'password' eklenir;
  kimlik kısıtı şifreli girişi kapsar.
- auth_sessions: yenileme belirteci özeti ile oturumlar.
- access_logs: ekip / yönetici bina erişim kaydı.

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-20
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

OLD_IDENTITY = (
    "(auth_method = 'device_key' AND auth_subject IS NOT NULL) OR "
    "(auth_method = 'email_link' AND email IS NOT NULL)"
)
NEW_IDENTITY = (
    "(auth_method = 'device_key' AND auth_subject IS NOT NULL) OR "
    "(auth_method = 'email_link' AND email IS NOT NULL) OR "
    "(auth_method = 'password' AND email IS NOT NULL AND password_hash IS NOT NULL)"
)
OLD_METHODS = "auth_method IN ('device_key', 'email_link')"
NEW_METHODS = "auth_method IN ('device_key', 'email_link', 'password')"


def upgrade() -> None:
    with op.batch_alter_table("users") as b:
        b.add_column(sa.Column("password_hash", sa.String(length=255), nullable=True))
        b.add_column(sa.Column("failed_login_count", sa.Integer(), nullable=False,
                               server_default="0"))
        b.add_column(sa.Column("locked_until", sa.DateTime(), nullable=True))
        b.drop_constraint(op.f("ck_users_auth_method"), type_="check")
        b.drop_constraint(op.f("ck_users_auth_identity_present"), type_="check")
        b.create_check_constraint(op.f("ck_users_auth_method"), NEW_METHODS)
        b.create_check_constraint(op.f("ck_users_auth_identity_present"), NEW_IDENTITY)
        b.create_check_constraint(op.f("ck_users_password_hash_format"),
                                  "password_hash IS NULL OR password_hash LIKE 'scrypt$%'")
        b.create_check_constraint(op.f("ck_users_failed_login_count_nonneg"),
                                  "failed_login_count >= 0")

    op.create_table(
        "auth_sessions",
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column("kind", sa.Enum("device", "password", "dev", name="session_kind",
                                  native_enum=False, create_constraint=True), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("previous_token_hash", sa.String(length=64), nullable=True),
        sa.Column("expires_at", sa.DateTime(), nullable=False),
        sa.Column("last_used_at", sa.DateTime(), nullable=True),
        sa.Column("revoked_at", sa.DateTime(), nullable=True),
        sa.Column("revoke_reason", sa.String(length=40), nullable=True),
        sa.Column("user_agent", sa.String(length=200), nullable=True),
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.CheckConstraint("expires_at > created_at", name=op.f("ck_auth_sessions_expires_after_created")),
        sa.CheckConstraint("length(token_hash) = 64", name=op.f("ck_auth_sessions_token_hash_len")),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], name=op.f("fk_auth_sessions_user_id_users"),
                                ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_auth_sessions")),
        sa.UniqueConstraint("token_hash", name=op.f("uq_auth_sessions_token_hash")),
    )
    op.create_index(op.f("ix_auth_sessions_user_id"), "auth_sessions", ["user_id"])
    op.create_index(op.f("ix_auth_sessions_previous_token_hash"), "auth_sessions",
                    ["previous_token_hash"])

    op.create_table(
        "access_logs",
        sa.Column("user_id", sa.String(length=36), nullable=True),
        sa.Column("building_id", sa.String(length=36), nullable=True),
        sa.Column("role", sa.String(length=20), nullable=False),
        sa.Column("action", sa.String(length=40), nullable=False),
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["building_id"], ["buildings.id"],
                                name=op.f("fk_access_logs_building_id_buildings"), ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], name=op.f("fk_access_logs_user_id_users"),
                                ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_access_logs")),
    )
    op.create_index("ix_access_logs_building_id_created_at", "access_logs",
                    ["building_id", "created_at"])
    op.create_index("ix_access_logs_user_id_created_at", "access_logs", ["user_id", "created_at"])


def downgrade() -> None:
    op.drop_index("ix_access_logs_user_id_created_at", table_name="access_logs")
    op.drop_index("ix_access_logs_building_id_created_at", table_name="access_logs")
    op.drop_table("access_logs")
    op.drop_index(op.f("ix_auth_sessions_previous_token_hash"), table_name="auth_sessions")
    op.drop_index(op.f("ix_auth_sessions_user_id"), table_name="auth_sessions")
    op.drop_table("auth_sessions")

    # Şifreli kullanıcılar eski şemaya sığmaz; geri almadan önce silinir
    op.execute("DELETE FROM users WHERE auth_method = 'password'")
    with op.batch_alter_table("users") as b:
        b.drop_constraint(op.f("ck_users_failed_login_count_nonneg"), type_="check")
        b.drop_constraint(op.f("ck_users_password_hash_format"), type_="check")
        b.drop_constraint(op.f("ck_users_auth_identity_present"), type_="check")
        b.drop_constraint(op.f("ck_users_auth_method"), type_="check")
        b.create_check_constraint(op.f("ck_users_auth_method"), OLD_METHODS)
        b.create_check_constraint(op.f("ck_users_auth_identity_present"), OLD_IDENTITY)
        b.drop_column("locked_until")
        b.drop_column("failed_login_count")
        b.drop_column("password_hash")
