"""Motor ve oturum. Bağlantı adresi DATABASE_URL ortam değişkeninden (ya da .env'den) okunur:

  sqlite:///data/binakarti.db                          geliştirme (varsayılan)
  postgresql+psycopg://KULLANICI:SIFRE@SUNUCU:5432/DB  dağıtım (pip install "psycopg[binary]")

SQLite'ta dış anahtar denetimi her bağlantıda açılır (PRAGMA foreign_keys=ON).
Tablolar create_all ile değil, Alembic migration'larıyla kurulur (backend/alembic.ini).
"""

from __future__ import annotations

from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.db import database_url, make_engine
from app.core.settings import load_env


def get_engine(url: str | None = None) -> Engine:
    load_env()
    return make_engine(url)


def get_url(url: str | None = None) -> str:
    load_env()
    return database_url(url)


def make_session_factory(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(bind=engine, expire_on_commit=False)
