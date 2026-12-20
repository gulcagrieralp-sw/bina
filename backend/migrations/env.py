"""Alembic ortamı.

- Bağlantı: DATABASE_URL (ortam değişkeni ya da .env). Komut satırından denemek için:
  alembic -c backend/alembic.ini -x db_url=sqlite:///data/deneme.db upgrade head
- Yalnızca yeni modeller (app.models) yönetilir. Eski prototip tabloları ("proto_" önekli) ve
  başka tablolar autogenerate tarafından görülmez, silinmeye çalışılmaz.
- SQLite'ta ALTER TABLE kısıtlı olduğu için değişiklikler "batch" kipinde yazılır.
"""

from __future__ import annotations

from logging.config import fileConfig

from alembic import context

import app.models  # noqa: F401  (tabloları Base.metadata'ya kaydeder)
from app.db.base import Base
from app.db.session import get_engine, get_url

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def _url() -> str:
    return get_url(context.get_x_argument(as_dictionary=True).get("db_url"))


def include_object(obj, name, type_, reflected, compare_to):
    if type_ == "table":
        return name in target_metadata.tables
    return True


def _options(url: str) -> dict:
    return {
        "target_metadata": target_metadata,
        "include_object": include_object,
        "render_as_batch": url.startswith("sqlite"),
        "compare_type": True,
    }


def run_migrations_offline() -> None:
    """--sql: veritabanına bağlanmadan SQL metni üretir (ör. Postgres DDL'ini incelemek için)."""
    url = _url()
    context.configure(url=url, literal_binds=True, dialect_opts={"paramstyle": "named"},
                      **_options(url))
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    url = _url()
    engine = get_engine(url)
    with engine.connect() as connection:
        context.configure(connection=connection, **_options(url))
        with context.begin_transaction():
            context.run_migrations()
    engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
