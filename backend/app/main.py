"""Bina Kartı API giriş noktası.

Çalıştırma (repo kökünden):  python -m uvicorn app.main:app --app-dir backend --host 0.0.0.0 --port 8000
Belge:       https://localhost:8000/docs (HTTPS için önce: python -m app.core.devcert)
"""

from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import func, select

from app.core import clock, errors
from app.models import tables as t
from app.core.db import init_db, make_engine, session_factory
from app.core.notify import Hub
from app.core.seed import load_seed
from app.core.settings import Settings
from app.api import DEMO_ROUTERS, ROUTERS
from app.api.state_builder import make_builder

DESCRIPTION = """
Afet anında bina bazlı yoklama, öncelik ve kaynak eşleştirme. **Tüm veri sentetiktir.**

Kimlik başlıkları:
* `X-Device-Token`: telefonun cihaz belirteci (`POST /devices/register`)
* `Authorization: Bearer <hesap belirteci>`: yönetici / ekip (`POST /auth/verify`)

Veritabanı `DATABASE_URL` ile seçilir (SQLite ya da Postgres). Zamanlar UTC döner; saat
dilimsiz gönderilen zaman Türkiye saati (UTC+3) sayılır. İmzalanan metin:
`id|subject_person_id|status|reporter_self_status|ts` (ts UTC, saniye hassasiyetinde,
`2026-12-20T01:17:00Z`).

Canlı güncelleme: `WS /ws/buildings/{id}?device_token=..&account_token=..`; bağlantı yoksa
5 saniyede bir `GET /buildings/{id}/state?since=<updated_at>`.

Ürünün içinde yapay zekâ yoktur; bütün algoritmalar formülle çalışır.
"""


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings.from_env()
    engine = make_engine(settings.db_url)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        init_db(engine)
        if settings.demo_mode:
            with app.state.factory() as s:
                if s.scalar(select(t.Building.id).limit(1)) is None:
                    clock.start_from(load_seed(s))
                    s.commit()
                else:
                    # Demo saati geri gitmesin: sunucu yeniden başlarsa veritabanındaki son
                    # andan devam eder (yoksa telefonlardaki bildirimler 'ileri tarihli' sayılır)
                    latest = max(filter(None, [
                        s.scalar(select(func.max(t.Building.updated_at))),
                        s.scalar(select(func.max(t.Report.received_at))),
                    ]), default=None)
                    if latest is not None and latest > clock.now():
                        clock.start_from(latest)
        yield

    app = FastAPI(title="Bina Kartı API", version="0.4.0", description=DESCRIPTION, lifespan=lifespan)
    app.state.settings = settings
    app.state.engine = engine
    app.state.factory = session_factory(engine)
    app.state.hub = Hub(make_builder(app.state.factory, settings))
    errors.install(app)
    app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])

    for r in ROUTERS:
        app.include_router(r)
    if settings.demo_mode:
        for r in DEMO_ROUTERS:
            app.include_router(r)

    @app.get("/health", tags=["sistem"])
    def health() -> dict:
        return {"status": "ok", "now": clock.now(), "demo": settings.demo_mode}

    return app


app = create_app()
