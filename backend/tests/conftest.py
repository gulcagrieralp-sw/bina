"""API testleri için ortak düzen: demo seed'i, dondurulmuş saat.

Varsayılan veritabanı bellek içi SQLite'tır (sqlite://). TEST_DATABASE_URL bir Postgres adresi
verilirse (ör. postgresql+psycopg://...) bütün API testleri ikinci kez Postgres ile çalışır
(değişiklik notu 2, test 12). Postgres testi tabloları siler ve yeniden kurar: boş bir
test veritabanı kullanın."""

from __future__ import annotations

import os
import uuid
import warnings
from datetime import datetime, timedelta, timezone

import pytest

warnings.filterwarnings("ignore", category=DeprecationWarning)

from fastapi.testclient import TestClient  # noqa: E402

from app.core import clock  # noqa: E402
from app.core.security import generate_keypair, report_message, sign  # noqa: E402
from app.core.settings import Settings  # noqa: E402

TR = timezone(timedelta(hours=3))
DEMO = datetime(2026, 12, 20, 4, 17, tzinfo=TR)       # Türkiye saati
B1 = (40.76050, 30.36550)


class Api:
    """Testlerde kısa yazım için küçük yardımcı."""

    def __init__(self, client: TestClient):
        self.c = client

    # --- kimlik --------------------------------------------------------------------
    def new_device(self):
        key, jwk = generate_keypair()
        r = self.c.post("/devices/register", json={"public_key": jwk})
        assert r.status_code == 200, r.text
        return Phone(self, key, r.json()["device_id"], r.json()["device_token"])

    def claim(self, device_id: str):
        key, jwk = generate_keypair()
        r = self.c.post("/demo/claim-device", json={"device_id": device_id, "public_key": jwk})
        assert r.status_code == 200, r.text
        return Phone(self, key, device_id, r.json()["device_token"], r.json()["person_id"])

    def login(self, email: str) -> dict:
        link = self.c.post("/auth/magic-link", json={"email": email}).json()["dev_link"]
        token = link.split("token=")[1]
        r = self.c.post("/auth/verify", json={"token": token})
        assert r.status_code == 200, r.text
        return {"Authorization": f"Bearer {r.json()['account_token']}"}


class Phone:
    def __init__(self, api: Api, key, device_id: str, token: str, person_id: str | None = None):
        self.api, self.key, self.id, self.token, self.person_id = api, key, device_id, token, person_id

    @property
    def h(self) -> dict:
        return {"X-Device-Token": self.token}

    def get(self, path, **kw):
        return self.api.c.get(path, headers=self.h, **kw)

    def post(self, path, json=None, **kw):
        return self.api.c.post(path, headers=self.h, json=json, **kw)

    def join(self, code: str):
        r = self.post("/join", {"code": code})
        if r.status_code == 200:
            self.person_id = r.json()["person_id"]
        return r

    def report(self, subject: str, status: str, self_status: str | None = None,
               ts: datetime | None = None, rid: str | None = None) -> dict:
        ts = (ts or clock.now()).replace(microsecond=0)
        rid = rid or str(uuid.uuid4())
        sig = sign(self.key, report_message(rid, subject, status, self_status, ts))
        return {"id": rid, "subject_person_id": subject, "status": status,
                "reporter_self_status": self_status, "ts": ts.isoformat(), "signature": sig}

    def sync(self, *reports, shakes=()):
        return self.post("/reports", {"reports": list(reports),
                                      "shakes": [{"ts": s.isoformat()} for s in shakes]})

    def delete(self, path, **kw):
        return self.api.c.delete(path, headers=self.h, **kw)

    def state(self, building_id: str = "B1", **params):
        return self.get(f"/buildings/{building_id}/state", params=params)


DB_URLS = ["sqlite://"] + ([os.environ["TEST_DATABASE_URL"]] if os.environ.get("TEST_DATABASE_URL") else [])


@pytest.fixture(params=DB_URLS, ids=lambda u: u.split(":")[0])
def api(request):
    app = __import__("app.main", fromlist=["create_app"]).create_app(Settings(db_url=request.param, demo_mode=True))
    with TestClient(app) as c:
        assert c.post("/demo/reset").status_code == 200
        clock.freeze(DEMO)
        yield Api(c)
    clock.freeze(None)


def advance(**kw):
    clock.advance(timedelta(**kw))
