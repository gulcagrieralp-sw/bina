"""Olay tetikleme servis sınırı: sağlayıcı durumu, bildirim metni, yineleme, hata kaydı."""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.alerts import messages
from app.alerts.providers import PushResult
from app.alerts.service import trigger_rollcall
from app.core.settings import InsecureSettings, Settings
from app.models import (
    Building,
    DispatchStatus,
    Event,
    EventKind,
    NotificationDispatch,
    TriggerSource,
)
from test_auth import SECRET, _app, db_url  # noqa: F401
from test_buildings_v1 import resident
from test_rollcall_v1 import NAMES, build_scene, start

PERSONAL = NAMES + ("Moda", "Ferit", "Kadıköy", "İstanbul", "astım")


class RecordingPush:
    name = "test"
    configured = True

    def __init__(self, fail: bool = False):
        self.fail, self.calls = fail, []

    def send(self, recipient_user_ids, message):
        self.calls.append((list(recipient_user_ids), message))
        if self.fail:
            raise ConnectionError("fcm.example: token=abc123 zaman aşımı")
        return PushResult(DispatchStatus.SENT, delivered=len(recipient_user_ids))


@pytest.fixture
def client(db_url):  # noqa: F811
    with TestClient(_app(db_url)) as c:
        yield c


def count(c, model) -> int:
    with c.app.state.factory() as s:
        return s.scalar(select(func.count()).select_from(model))


# --- sağlayıcı ayarları ve durum -----------------------------------------------------

def test_providers_default_to_not_connected(client):
    me = resident(client)
    assert client.get("/v1/system/integrations").status_code == 401
    r = client.get("/v1/system/integrations", headers=me).json()
    assert r["quake_feed"]["provider"] == "none" and r["quake_feed"]["status"] == "not_connected"
    assert r["push"]["provider"] == "none" and r["push"]["status"] == "not_configured"


@pytest.mark.parametrize("kw, msg", [
    ({"push_provider": "fcm"}, "henüz uygulanmadı"),
    ({"quake_feed": "afad"}, "henüz uygulanmadı"),
    ({"quake_feed": "kandilli"}, "henüz uygulanmadı"),
    ({"push_provider": "sms"}, "şunlardan biri"),
    ({"push_provider": "log", "env": "test"}, "yalnızca BK_ENV=development"),
])
def test_unimplemented_or_unknown_provider_refuses_to_start(kw, msg):
    with pytest.raises(InsecureSettings, match=msg):
        Settings(**({"secret_key": SECRET, "demo_mode": False, "env": "test"} | kw)).validate()


def test_log_push_is_refused_in_production():
    with pytest.raises(InsecureSettings, match="BK_PUSH_PROVIDER=log"):
        Settings(secret_key=SECRET, demo_mode=False, env="production", dev_auth=False,
                 magic_link_mode="email", cors_origins=["https://ornek.test"],
                 push_provider="log").validate()


# --- bildirim metni ------------------------------------------------------------------

def test_message_calls_to_report_and_has_no_personal_data():
    for kind in EventKind:
        m = messages.rollcall_started("ev-1", "b-1", kind)
        assert "Durumunuzu" in m.body and "bildirin" in m.body
        text = json.dumps([m.title, m.body, m.data], ensure_ascii=False)
        for w in PERSONAL:
            assert w not in text
        assert set(m.data) == {"type", "template", "event_id", "building_id", "kind"}
    assert messages.rollcall_started("e", "b", EventKind.DRILL).title.startswith("Tatbikat")


# --- olay başlatma + bildirim kaydı --------------------------------------------------

def test_manual_start_records_not_configured(client):
    sc_ = build_scene(client)
    ev = start(client, sc_)
    n = ev["notification"]
    assert n["status"] == "not_configured" and n["provider"] == "none"
    assert n["recipient_count"] == 3 and n["delivered_count"] == 0     # bebeğin hesabı yok
    assert n["template"] == "rollcall_started_v1"
    lst = client.get(f"{sc_['base']}/events/{ev['id']}/notifications", headers=sc_["mh"])
    assert lst.status_code == 200 and [x["status"] for x in lst.json()] == ["not_configured"]
    assert client.get(f"{sc_['base']}/events/{ev['id']}/notifications",
                      headers=sc_["anne"]).status_code == 403
    assert "recipient" not in json.dumps(lst.json()).replace("recipient_count", "")


def test_real_provider_gets_only_counts_and_safe_message(client):
    push = RecordingPush()
    client.app.state.push = push
    sc_ = build_scene(client)
    n = start(client, sc_)["notification"]
    assert (n["status"], n["delivered_count"], n["provider"]) == ("sent", 3, "test")
    (users, msg), = push.calls
    assert len(users) == len(set(users)) == 3
    assert not any(w in json.dumps([msg.title, msg.body, msg.data], ensure_ascii=False)
                   for w in PERSONAL)


def test_provider_failure_is_recorded_and_event_stays_open(client, caplog):
    client.app.state.push = RecordingPush(fail=True)
    sc_ = build_scene(client)
    with caplog.at_level(logging.ERROR, logger="bina_karti.alerts"):
        ev = start(client, sc_)
    n = ev["notification"]
    assert ev["status"] == "active"
    assert (n["status"], n["failed_count"], n["delivered_count"]) == ("failed", 3, 0)
    assert n["error"] == "ConnectionError: sağlayıcı hatası"        # belirteç / ayrıntı yok
    assert "abc123" not in json.dumps(n)
    assert client.get(f"{sc_['base']}/events/active",
                      headers=sc_["anne"]).json()["event"]["id"] == ev["id"]


def test_no_recipients(client):
    from test_buildings_v1 import create, manager

    mh = manager(client)
    b = create(client, mh)
    r = client.post(f"/v1/buildings/{b['id']}/events", json={"kind": "drill"}, headers=mh)
    assert r.json()["notification"]["status"] == "no_recipients"


# --- yinelenen tetikleme -------------------------------------------------------------

def test_duplicate_triggers_do_not_reopen_or_renotify(client):
    push = RecordingPush()
    client.app.state.push = push
    sc_ = build_scene(client)
    with client.app.state.factory() as s:
        b = s.get(Building, sc_["b"]["id"])
        now = datetime.now(timezone.utc)
        kw = dict(kind=EventKind.EARTHQUAKE, source=TriggerSource.OFFICIAL_FEED, push=push,
                  now=now, external_ref="quake-42")
        first = trigger_rollcall(s, b, **kw)
        again = trigger_rollcall(s, b, **kw)
        other = trigger_rollcall(s, b, **(kw | {"external_ref": "quake-43"}))
        assert first.created and not again.created and not other.created
        assert again.event.id == first.event.id == other.event.id   # aktif olay varken
        # Olay kapandıktan sonra aynı deprem kimliği yine yeni olay açmaz
        first.event.status, first.event.closed_at = "closed", now
        s.commit()
        assert trigger_rollcall(s, b, **kw).created is False
        assert trigger_rollcall(s, b, **(kw | {"external_ref": "quake-44"})).created is True
    assert len(push.calls) == 2
    assert count(client, NotificationDispatch) == 2
    # Elle başlatma aktif olay varken 409
    assert client.post(f"{sc_['base']}/events", json={"kind": "drill"},
                       headers=sc_["mh"]).status_code == 409


# --- geliştirme simülasyonu ----------------------------------------------------------

def test_simulated_trigger_only_in_development(db_url):  # noqa: F811
    with TestClient(_app(db_url)) as c:
        sc_ = build_scene(c)
        url = f"/v1/dev/buildings/{sc_['b']['id']}/simulated-trigger"
        assert c.post(url, json={"external_ref": "sim-1"}, headers=sc_["mh"]).status_code == 404
    with TestClient(_app(db_url, env="development", dev_auth=True, push_provider="log")) as c:
        sc_ = build_scene(c)
        url = f"/v1/dev/buildings/{sc_['b']['id']}/simulated-trigger"
        assert c.post(url, json={"external_ref": "sim-1"}, headers=sc_["anne"]).status_code == 403
        r = c.post(url, json={"external_ref": "sim-1"}, headers=sc_["mh"])
        assert r.status_code == 201
        j = r.json()
        assert (j["trigger_source"], j["is_simulated"]) == ("simulated_official", True)
        assert j["notification"]["status"] == "dev_logged"
        assert j["notification"]["delivered_count"] == 0                # telefona gitmedi
        again = c.post(url, json={"external_ref": "sim-1"}, headers=sc_["mh"])
        assert again.status_code == 200 and again.json()["id"] == j["id"]
        assert again.json()["notification"] is None
        integ = c.get("/v1/system/integrations", headers=sc_["mh"]).json()
        assert integ["push"]["status"] == "dev_log_only"
        with c.app.state.factory() as s:
            assert s.scalar(select(func.count()).select_from(Event)) == 1
