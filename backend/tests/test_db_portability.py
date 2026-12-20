"""Şema SQLite'a özel değil: bütün tablolar Postgres diliyle derlenebilir ve JSON kolonu yok
(değişiklik notu 2, 2.1). Gerçek Postgres ile uçtan uca deneme için TEST_DATABASE_URL verin."""

from sqlalchemy import JSON
from sqlalchemy.dialects import postgresql
from sqlalchemy.schema import CreateIndex, CreateTable

import pytest

import app.models as new_models
from app.models import tables as t
from app.core.db import database_url
from app.core.types import UTCDateTime

# Eski prototip tabloları ve Alembic'le kurulan yeni model aynı kurallara uyar
METADATAS = pytest.mark.parametrize(
    "metadata", [t.Base.metadata, new_models.Base.metadata], ids=["prototip", "yeni"])


@METADATAS
def test_all_tables_compile_for_postgres(metadata):
    dialect = postgresql.dialect()
    for table in metadata.sorted_tables:
        ddl = str(CreateTable(table).compile(dialect=dialect))
        assert "CREATE TABLE" in ddl
        for idx in table.indexes:
            str(CreateIndex(idx).compile(dialect=dialect))


@pytest.mark.parametrize("table, index", [
    (t.Building.__table__, "proto_uq_verified_address"),
    (new_models.Building.__table__, "uq_buildings_verified_address"),
])
def test_verified_address_is_partial_unique_index(table, index):
    idx = next(i for i in table.indexes if i.name == index)
    assert "WHERE status = 'verified'" in str(CreateIndex(idx).compile(dialect=postgresql.dialect()))


@METADATAS
def test_no_json_columns_and_all_times_utc(metadata):
    for table in metadata.sorted_tables:
        for col in table.columns:
            assert not isinstance(col.type, JSON), f"{table.name}.{col.name}"
            if col.name.endswith("_at") or col.name in ("ts", "until"):
                assert isinstance(col.type, UTCDateTime), f"{table.name}.{col.name}"


def test_database_url_from_env(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://k:s@sunucu:5432/bk")
    assert database_url() == "postgresql+psycopg://k:s@sunucu:5432/bk"
    monkeypatch.delenv("DATABASE_URL")
    assert database_url().endswith("/data/binakarti.db")
