"""Bina Kartı API giriş noktası.

Çalıştırma (repo kökünden):  python -m uvicorn app.main:app --app-dir backend --host 0.0.0.0 --port 8000
Belge:       https://localhost:8000/docs (HTTPS için önce: python -m app.core.devcert)
"""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import func, inspect, select

from app.core import clock, errors
from app.models import tables as t
from app.core.db import init_db, make_engine, session_factory
from app.core.notify import Hub
from app.core.seed import load_seed
from app.core.settings import Settings
from app.api import DEMO_ROUTERS, ROUTERS
from app.alerts.providers import build_push, build_quake_feed
from app.api.alerts_v1 import dev_router as alerts_dev_router
from app.api.alerts_v1 import router as alerts_v1_router
from app.api.auth_v1 import dev_router as auth_dev_router
from app.api.auth_v1 import router as auth_router
from app.api.buildings_v1 import router as buildings_v1_router
from app.api.residents_v1 import router as residents_v1_router
from app.api.incidents_v1 import router as incidents_v1_router
from app.api.rollcall_v1 import router as rollcall_v1_router
from app.auth.ratelimit import JoinLimiter
from app.api.state_builder import make_builder

DESCRIPTION = """
Afet anında bina bazlı yoklama, öncelik ve kaynak eşleştirme. **Tüm veri sentetiktir.**

Yeni kimlik katmanı (`/v1/auth`, bkz. docs/auth.md): `Authorization: Bearer <erişim belirteci>`.
Sakin şifresiz cihaz kaydıyla (`POST /v1/auth/device`), yönetici e-posta + şifreyle girer;
ekip hesabı yalnızca komut satırından açılır.

Eski prototip kimlik başlıkları:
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


log = logging.getLogger("bina_karti")


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = (settings or Settings.from_env()).validate()   # üretimde güvensiz ayarla başlamaz
    engine = make_engine(settings.db_url)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        init_db(engine)   # yalnızca eski "proto_" tabloları; yeni tablolar Alembic ile kurulur
        if "users" not in inspect(engine).get_table_names():
            log.warning("Yeni tablolar yok: önce `alembic -c backend/alembic.ini upgrade head` "
                        "çalıştırın; /v1/auth uçları çalışmaz.")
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
    app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origins,
                       allow_methods=["*"], allow_headers=["*"])

    # Dış sağlayıcılar: varsayılan "none" = bağlı değil (app/alerts/providers.py)
    app.state.push = build_push(settings)
    app.state.quake_feed = build_quake_feed(settings)
    app.state.join_limiter = JoinLimiter(settings.join_attempts_per_user,
                                         settings.join_attempts_per_ip)
    app.include_router(auth_router)
    app.include_router(incidents_v1_router)   # /buildings/nearby, /buildings/{id} öncesinde
    app.include_router(buildings_v1_router)
    app.include_router(residents_v1_router)
    app.include_router(rollcall_v1_router)
    app.include_router(alerts_v1_router)
    if settings.dev_auth_enabled:   # yalnızca BK_ENV=development ve BK_DEV_AUTH=1
        app.include_router(auth_dev_router)
        app.include_router(alerts_dev_router)
        log.warning("GELİŞTİRİCİ GİRİŞİ AÇIK (/v1/auth/dev/login) — üretimde kullanmayın.")
    for r in ROUTERS:
        app.include_router(r)
    if settings.demo_mode:   # kimlik istemeyen demo uçları; üretimde validate() izin vermez
        for r in DEMO_ROUTERS:
            app.include_router(r)

    @app.get("/health", tags=["sistem"])
    def health() -> dict:
        return {"status": "ok", "now": clock.now(), "demo": settings.demo_mode, "env": settings.env}

    return app


app = create_app()
