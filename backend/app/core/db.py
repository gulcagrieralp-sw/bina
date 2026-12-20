"""Veritabanı bağlantısı (değişiklik notu 2, 2.1).

Bağlantı adresi DATABASE_URL ortam değişkeninden okunur. Aynı kod SQLite ile de Postgres
(ör. Supabase, yalnızca veritabanı olarak) ile de çalışır:
  sqlite:///data/binakarti.db                         (demo: laptop + hotspot)
  postgresql+psycopg://kullanici:sifre@sunucu:5432/db  (bulut)
Yalnızca iki veritabanında da çalışan tipler kullanılır; JSON kolonu ve SQLite'a özel
fonksiyon yoktur. Zaman damgaları UTC'dir (bkz. core/types.py).
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker
from sqlalchemy.pool import StaticPool

ROOT = Path(__file__).resolve().parents[3]   # binam/ (backend/app/core/db.py)
DEFAULT_URL = "sqlite:///data/binakarti.db"


class Base(DeclarativeBase):
    pass


def database_url(url: str | None = None) -> str:
    url = url or os.getenv("DATABASE_URL", DEFAULT_URL)
    # Göreli SQLite yolu proje köküne göre çözülür (backend/ içinden çalıştırılsa da)
    prefix = "sqlite:///"
    if url.startswith(prefix) and url != "sqlite:///:memory:":
        path = Path(url[len(prefix):])
        if not path.is_absolute():
            path = ROOT / path
            path.parent.mkdir(parents=True, exist_ok=True)
            url = prefix + path.as_posix()
    return url


def make_engine(url: str | None = None) -> Engine:
    url = database_url(url)
    if url.startswith("sqlite"):
        kwargs: dict = {"connect_args": {"check_same_thread": False}}
        if url in ("sqlite://", "sqlite:///:memory:"):
            kwargs["poolclass"] = StaticPool    # testlerde tek bellek içi veritabanı
        engine = create_engine(url, **kwargs)

        @event.listens_for(engine, "connect")
        def _pragmas(dbapi_conn, _):
            cur = dbapi_conn.cursor()
            cur.execute("PRAGMA foreign_keys=ON")
            cur.close()

        return engine
    return create_engine(url, pool_pre_ping=True)


def init_db(engine: Engine) -> None:
    from app.models import tables  # noqa: F401  (tabloları Base'e kaydeder)

    Base.metadata.create_all(engine)


def reset_db(engine: Engine) -> None:
    from app.models import tables  # noqa: F401

    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)


def session_factory(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(bind=engine, expire_on_commit=False)


@contextmanager
def session_scope(factory: sessionmaker[Session]) -> Iterator[Session]:
    s = factory()
    try:
        yield s
        s.commit()
    except Exception:
        s.rollback()
        raise
    finally:
        s.close()
