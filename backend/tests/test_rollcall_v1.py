"""/v1 olay ve yoklama: bildirim, komşu beyanı, geçmiş, yanıt yok ve role göre görünüm."""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.auth.schemas import TEAM_FIELDS
from app.auth.service import create_password_user
from app.models import CheckIn, UserRole
from test_auth import _app, db_url  # noqa: F401
from test_buildings_v1 import _h, apts, assert_clean, code_for, create, manager, resident

NAMES = ("Anne", "Baba", "Bebek", "Komşu Ali")


def _id() -> str:
    return str(uuid.uuid4())


def team(c) -> dict:
    """Ekip hesabı uygulamadan açılamaz; komut satırının kullandığı fonksiyonla açılır."""
    email = f"ekip{_id()[:8]}@ornek.test"
    with c.app.state.factory() as s:
        create_password_user(s, UserRole.RESCUE_TEAM, email, "guvenli-sifre-1", None,
                             datetime.now(timezone.utc))
        s.commit()
    r = c.post("/v1/auth/login", json={"email": email, "password": "guvenli-sifre-1"})
    assert r.status_code == 200, r.text
    return _h(r.json())


def build_scene(c) -> dict:
    mh = manager(c)
    b = create(c, mh)
    code1, code3 = code_for(c, mh, b, "1"), code_for(c, mh, b, "3")
    anne, baba, ali = resident(c), resident(c), resident(c)
    hh = c.post("/v1/join", json={"code": code1, "display_name": "Anne"}, headers=anne).json()
    c.post("/v1/join", json={"code": code1, "display_name": "Baba"}, headers=baba)
    c.post("/v1/join", json={"code": code3, "display_name": "Komşu Ali"}, headers=ali)
    murl = f"/v1/households/{hh['household_id']}/members"
    bebek = c.post(murl, json={"display_name": "Bebek", "age_group": "baby"}, headers=anne).json()
    ids = {m["display_name"]: m["id"] for m in c.get(murl, headers=anne).json()}
    base = f"/v1/buildings/{b['id']}"
    return {"mh": mh, "b": b, "base": base, "anne": anne, "baba": baba, "ali": ali,
            "hh": hh["household_id"], "ids": ids, "bebek": bebek["id"],
            "apt1": apts(b)["1"]["id"], "apt2": apts(b)["2"]["id"], "apt3": apts(b)["3"]["id"]}


@pytest.fixture
def client(db_url):  # noqa: F811
    with TestClient(_app(db_url)) as c:
        yield c


@pytest.fixture
def scene(client):
    return build_scene(client)


def start(c, sc_, kind="earthquake"):
    r = c.post(f"{sc_['base']}/events", json={"kind": kind}, headers=sc_["mh"])
    assert r.status_code == 201, r.text
    return r.json()


def checkin(c, sc_, who, subject, status, **kw):
    return c.post(f"{sc_['base']}/check-ins",
                  json={"id": kw.pop("id", _id()), "subject_member_id": subject, "status": status,
                        **kw}, headers=sc_[who] if isinstance(who, str) else who)


def people(rc: dict) -> dict:
    return {p["display_name"]: p for p in rc.get("my_household", [])}


def row(rc: dict, apt_id: str) -> dict:
    return next(a for a in rc["apartments"] if a["apartment_id"] == apt_id)


# --- olay ----------------------------------------------------------------------------

def test_event_lifecycle_and_who_may_start(client, scene):
    sc_ = scene
    assert checkin(client, sc_, "anne", sc_["ids"]["Anne"], "safe").status_code == 403  # olay yok
    assert client.post(f"{sc_['base']}/events", json={"kind": "drill"},
                       headers=sc_["anne"]).status_code == 403
    ev = start(client, sc_, "drill")
    assert ev["trigger_source"] == "manual" and ev["status"] == "active"
    assert ev["kind"] == "drill" and ev["is_simulated"] is False
    assert client.post(f"{sc_['base']}/events", json={"kind": "earthquake"},
                       headers=sc_["mh"]).status_code == 409
    assert client.get(f"{sc_['base']}/events/active", headers=sc_["anne"]).json()["event"]["id"] == \
        ev["id"]
    r = client.post(f"{sc_['base']}/events/{ev['id']}/close", headers=sc_["mh"])
    assert r.status_code == 200 and r.json()["status"] == "closed"
    assert checkin(client, sc_, "anne", sc_["ids"]["Anne"], "safe").status_code == 403


# --- bildirim yetkisi ----------------------------------------------------------------

def test_who_can_report_for_whom(client, scene):
    sc_, ids = scene, scene["ids"]
    start(client, sc_)
    r = checkin(client, sc_, "anne", ids["Anne"], "safe")
    assert r.status_code == 201
    assert_clean(r)
    me = r.json()
    assert me["source"] == "self" and me["verified"] and me["reported_by_me"]
    # Hane yöneticisi hanedeki hesaplı üye adına
    r = checkin(client, sc_, "anne", ids["Baba"], "not_in_building", note="İşte")
    assert r.status_code == 201 and r.json()["source"] == "household"
    assert r.json()["note"] == "İşte"
    # Üye, hesapsız üye (bebek) adına; kendi durumunu da ekleyebilir
    r = checkin(client, sc_, "baba", sc_["bebek"], "needs_help", note="Beşikte, 2. oda",
                reporter_self_status="not_in_building")
    assert r.status_code == 201 and r.json()["reporter_self_status"] == "not_in_building"
    # Üye, hesaplı başka üye adına bildiremez; komşu ve dışarıdaki biri de
    assert checkin(client, sc_, "baba", ids["Anne"], "safe").status_code == 403
    assert checkin(client, sc_, "ali", ids["Anne"], "safe").status_code == 403
    assert checkin(client, sc_, resident(client), ids["Anne"], "safe").status_code == 403
    # Bildirilebilen durumlar sınırlı; "yanıt yok" ya da "muhtemelen güvende" yazılamaz
    for bad in ("no_response", "probably_safe", "danger"):
        assert checkin(client, sc_, "anne", ids["Anne"], bad).status_code == 422
    future = (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat()
    assert checkin(client, sc_, "anne", ids["Anne"], "safe",
                   reported_at=future).status_code == 422


def test_resend_is_idempotent(client, scene):
    sc_ = scene
    start(client, sc_)
    cid = _id()
    first = checkin(client, sc_, "anne", sc_["ids"]["Anne"], "safe", id=cid)
    again = checkin(client, sc_, "anne", sc_["ids"]["Anne"], "safe", id=cid)
    assert first.status_code == 201 and again.status_code == 200
    assert again.json()["id"] == cid
    assert checkin(client, sc_, "anne", sc_["ids"]["Anne"], "needs_help",
                   id=cid).status_code == 409


def test_new_report_keeps_history(client, scene):
    sc_ = scene
    ev = start(client, sc_)
    checkin(client, sc_, "anne", sc_["ids"]["Anne"], "safe")
    checkin(client, sc_, "anne", sc_["ids"]["Anne"], "needs_help", note="Merdiven kapalı")
    rc = client.get(f"{sc_['base']}/roll-call", headers=sc_["anne"]).json()
    assert people(rc)["Anne"]["status"] == "needs_help"
    hist = client.get(f"/v1/households/{sc_['hh']}/check-ins", params={"event_id": ev["id"]},
                      headers=sc_["baba"])
    assert hist.status_code == 200
    assert [h["status"] for h in hist.json()] == ["safe", "needs_help"]
    assert all(h["reported_by_me"] is False for h in hist.json())   # Baba bildirmedi
    assert client.get(f"/v1/households/{sc_['hh']}/check-ins",
                      headers=sc_["ali"]).status_code == 403


# --- komşu beyanı --------------------------------------------------------------------

def neighbor(c, sc_, apt, subject=None, who="ali"):
    body = {"id": _id(), "apartment_id": apt}
    if subject:
        body["subject_member_id"] = subject
    return c.post(f"{sc_['base']}/neighbor-statements", json=body, headers=sc_[who])


def test_neighbor_statement_is_separate_and_unverified(client, scene):
    sc_, ids = scene, scene["ids"]
    assert neighbor(client, sc_, sc_["apt1"], ids["Baba"]).status_code == 403   # olay yok
    start(client, sc_)
    r = neighbor(client, sc_, sc_["apt1"], ids["Baba"])
    assert r.status_code == 201
    st = r.json()
    assert st["status"] == "probably_safe" and st["source"] == "neighbor"
    assert st["verified"] is False
    rc = client.get(f"{sc_['base']}/roll-call", headers=sc_["anne"]).json()
    assert (people(rc)["Baba"]["status"], people(rc)["Baba"]["verified"]) == ("probably_safe", False)
    # Kişinin kendi bildirimi komşu beyanının önüne geçer; beyan silinmez
    checkin(client, sc_, "baba", ids["Baba"], "safe")
    rc = client.get(f"{sc_['base']}/roll-call", headers=sc_["anne"]).json()
    assert (people(rc)["Baba"]["status"], people(rc)["Baba"]["source"]) == ("safe", "self")
    hist = client.get(f"/v1/households/{sc_['hh']}/check-ins", headers=sc_["anne"]).json()
    assert [h["source"] for h in hist] == ["neighbor", "self"]
    # Daire için (kişi belirtmeden) beyan: kişilerin durumunu değiştirmez, ayrıca gösterilir
    assert neighbor(client, sc_, sc_["apt2"]).status_code == 201
    rc = client.get(f"{sc_['base']}/roll-call", headers=sc_["mh"]).json()
    assert row(rc, sc_["apt2"])["neighbor_statement"]["count"] == 1
    assert row(rc, sc_["apt2"])["counts"]["probably_safe"] == 0
    # Kendi dairesi için komşu beyanı yok; "güvende" diyemez; başka dairedeki kişi eşleşmez
    assert neighbor(client, sc_, sc_["apt3"]).status_code == 422
    r = client.post(f"{sc_['base']}/neighbor-statements",
                    json={"id": _id(), "apartment_id": sc_["apt1"], "status": "safe"},
                    headers=sc_["ali"])
    assert r.status_code == 422
    assert neighbor(client, sc_, sc_["apt2"], ids["Anne"]).status_code == 422
    with client.app.state.factory() as s:
        roles = {(c.reporter_role.value, c.reported_status.value) for c in s.scalars(
            select(CheckIn).where(CheckIn.reporter_role == "neighbor"))}
    assert roles == {("neighbor", "probably_safe")}


# --- yanıt yok ve otomatik "tehlikede" -------------------------------------------

def test_no_response_then_automatic_danger_is_shown_not_stored(db_url):  # noqa: F811
    for minutes, expected in ((60, "no_response"), (0, "danger")):
        with TestClient(_app(db_url, rollcall_danger_minutes=minutes)) as c:
            sc_ = build_scene(c)
            start(c, sc_)
            rc = c.get(f"{sc_['base']}/roll-call", headers=sc_["mh"]).json()
            assert rc["danger_after_minutes"] == minutes
            r1 = row(rc, sc_["apt1"])
            assert r1["counts"][expected] == 3
            assert r1["counts"]["needs_help"] == 0          # yardım isteğiyle karışmaz
            mine = people(c.get(f"{sc_['base']}/roll-call", headers=sc_["anne"]).json())
            assert {p["status"] for p in mine.values()} == {expected}
            assert {p.get("source") for p in mine.values()} == \
                ({"system"} if expected == "danger" else {None})
            assert not any(p["verified"] for p in mine.values())
            with c.app.state.factory() as s:
                assert s.scalar(select(func.count()).select_from(CheckIn)) == 0


def test_danger_is_lifted_by_report_or_neighbor_sighting(db_url):  # noqa: F811
    with TestClient(_app(db_url, rollcall_danger_minutes=0)) as c:
        sc_ = build_scene(c)
        start(c, sc_)
        ids = sc_["ids"]
        checkin(c, sc_, "anne", ids["Anne"], "safe")
        neighbor(c, sc_, sc_["apt1"], ids["Baba"])
        mine = people(c.get(f"{sc_['base']}/roll-call", headers=sc_["anne"]).json())
        assert (mine["Anne"]["status"], mine["Anne"]["source"]) == ("safe", "self")
        assert (mine["Baba"]["status"], mine["Baba"]["verified"]) == ("probably_safe", False)
        assert (mine["Bebek"]["status"], mine["Bebek"]["source"]) == ("danger", "system")
        # Ekip görünümünde de otomatik ve doğrulanmamış olarak işaretli
        tp = row(c.get(f"{sc_['base']}/roll-call", headers=team(c)).json(),
                 sc_["apt1"])["team_people"]
        auto = [p for p in tp if p["status"] == "danger"]
        assert len(auto) == 1 and auto[0]["status_source"] == "system"
        assert auto[0]["verified"] is False and auto[0]["age_group"] == "baby"
        # Kimse "tehlikede" diye bildirim gönderemez
        assert checkin(c, sc_, "anne", sc_["bebek"], "danger").status_code == 422


# --- görünümler ----------------------------------------------------------------------

def test_views_return_minimum_by_role(client, scene):
    sc_, ids = scene, scene["ids"]
    start(client, sc_)
    checkin(client, sc_, "anne", ids["Anne"], "needs_help", note="Anne: astım ilacı lazım")
    ali_hh = client.get("/v1/me/households", headers=sc_["ali"]).json()[0]
    checkin(client, sc_, "ali", ali_hh["my_member_id"], "safe")

    # Yönetici: daire başına sayılar; isim, not, kişi listesi yok
    m = client.get(f"{sc_['base']}/roll-call", headers=sc_["mh"])
    assert m.status_code == 200
    mj = m.json()
    assert mj["view"] == "manager" and "my_household" not in mj
    assert all("team_people" not in a for a in mj["apartments"])
    assert not any(n in m.text for n in NAMES) and "astım" not in m.text
    assert mj["summary"]["needs_help"] == 1 and mj["summary"]["safe"] == 1
    assert row(mj, sc_["apt1"])["counts"]["needs_help"] == 1
    assert row(mj, sc_["apt2"])["registered"] is False

    # Sakin: kendi hanesi isimlerle; komşu daireler yalnızca sayı
    a = client.get(f"{sc_['base']}/roll-call", headers=sc_["anne"])
    aj = a.json()
    assert aj["view"] == "resident"
    assert set(people(aj)) == {"Anne", "Baba", "Bebek"}
    assert people(aj)["Anne"]["note"] == "Anne: astım ilacı lazım"
    assert "Komşu Ali" not in a.text
    k = client.get(f"{sc_['base']}/roll-call", headers=sc_["ali"])
    assert set(people(k.json())) == {"Komşu Ali"}
    assert not any(n in k.text for n in ("Anne", "Baba", "Bebek")) and "astım" not in k.text

    # Ekip: aktif olayda; kişi satırları izinli alanlarla, isim ve not yok
    th = team(client)
    t = client.get(f"{sc_['base']}/roll-call", headers=th)
    assert t.status_code == 200
    tj = t.json()
    assert tj["view"] == "team"
    tp = row(tj, sc_["apt1"])["team_people"]
    assert len(tp) == 3 and all(set(p) == TEAM_FIELDS for p in tp)
    assert {p["status"] for p in tp} == {"needs_help", "no_response"}
    assert not any(n in t.text for n in NAMES) and "astım" not in t.text
    assert_clean(t)

    # Üyeliği doğrulanmamış kişi (kod girmemiş) görünümü açamaz
    assert client.get(f"{sc_['base']}/roll-call", headers=resident(client)).status_code == 403


def test_team_access_ends_with_event(client, scene):
    sc_ = scene
    th = team(client)
    assert client.get(f"{sc_['base']}/roll-call", headers=th).status_code == 403
    ev = start(client, sc_)
    assert client.get(f"{sc_['base']}/roll-call", headers=th).status_code == 200
    r = checkin(client, sc_, th, sc_["bebek"], "safe")
    assert r.status_code == 201 and r.json()["source"] == "rescue_team"
    client.post(f"{sc_['base']}/events/{ev['id']}/close", headers=sc_["mh"])
    assert client.get(f"{sc_['base']}/roll-call", headers=th).status_code == 403


# --- konumlu bildirim ve harita ------------------------------------------------------

def test_location_is_optional_and_map_shows_points_without_names(client):
    sc_ = build_scene(client)
    ids = sc_["ids"]
    url = f"{sc_['base']}/roll-call/map"
    # Bina konumu yokken: yanıt verilmeyenler yerleştirilemez
    start(client, sc_)
    m = client.get(url, headers=sc_["mh"]).json()
    assert m["points"] == [] and m["unplaced"] == 4
    client.patch(sc_["base"], json={"latitude": 40.7569, "longitude": 30.3781},
                 headers=sc_["mh"])
    r = checkin(client, sc_, "anne", ids["Anne"], "safe",
                location={"latitude": 40.7581, "longitude": 30.3792, "accuracy_m": 12})
    assert r.status_code == 201 and r.json()["location_shared"] is True
    r = checkin(client, sc_, "baba", ids["Baba"], "needs_help", note="Merdiven çöktü")
    assert r.json()["location_shared"] is False
    assert checkin(client, sc_, "anne", ids["Anne"], "safe",
                   location={"latitude": 95, "longitude": 30}).status_code == 422

    m = client.get(url, headers=sc_["mh"])
    assert m.status_code == 200
    body = m.json()
    assert body["building"]["latitude"] == 40.7569 and body["unplaced"] == 0
    by = {(p["status"], p["location_source"]) for p in body["points"]}
    assert ("safe", "shared") in by and ("needs_help", "building") in by
    shared = next(p for p in body["points"] if p["location_source"] == "shared")
    assert (shared["latitude"], shared["accuracy_m"]) == (40.7581, 12)
    assert body["summary"]["safe"] == 1 and body["summary"]["needs_help"] == 1
    text = json.dumps(body, ensure_ascii=False)
    for w in NAMES + ("Merdiven",):
        assert w not in text
    # Sakin başkalarının konumunu göremez; ekip aktif olayda görür
    assert client.get(url, headers=sc_["anne"]).status_code == 403
    assert client.get(url, headers=team(client)).status_code == 200


# --- yakındaki yardım haritası -------------------------------------------------------

def test_nearby_help_map_shows_only_help_requests_without_identity(client):
    sc_ = build_scene(client)
    ids = sc_["ids"]
    client.patch(sc_["base"], json={"latitude": 40.7569, "longitude": 30.3781},
                 headers=sc_["mh"])
    stranger = resident(client)       # hiçbir binaya bağlı olmayan, yakındaki bir telefon
    url = "/v1/help-map/nearby"
    near = {"latitude": 40.7575, "longitude": 30.3790}
    # Giriş yapmadan görülemez
    assert client.post(url, json=near).status_code == 401
    # Olay yokken harita boş
    assert client.post(url, json=near, headers=stranger).json()["buildings"] == []

    start(client, sc_)
    checkin(client, sc_, "anne", ids["Anne"], "safe",
            location={"latitude": 40.7581, "longitude": 30.3792})
    checkin(client, sc_, "baba", ids["Baba"], "needs_help", note="Merdiven çöktü",
            location={"latitude": 40.75685, "longitude": 30.37825, "accuracy_m": 9})
    r = client.post(url, json=near, headers=stranger)
    assert r.status_code == 200
    (b,) = r.json()["buildings"]
    assert b["id"] == sc_["b"]["id"] and b["distance_m"] > 0
    assert b["summary"]["safe"] == 1 and b["summary"]["needs_help"] == 1
    (p,) = b["help_points"]           # güvende olanın yeri gösterilmez
    assert (p["latitude"], p["location_source"], p["accuracy_m"]) == (40.75685, "shared", 9)
    assert "floor_number" in p and "apartment_number" not in p
    text = json.dumps(r.json(), ensure_ascii=False)
    for w in NAMES + ("Merdiven", "40.7581"):
        assert w not in text
    # Uzaktaki kullanıcı bu binayı görmez
    far = {"latitude": 41.0082, "longitude": 28.9784}
    assert client.post(url, json=far, headers=stranger).json()["buildings"] == []
    # Yarıçap sınırı
    assert client.post(url, json={**near, "radius_m": 5000},
                       headers=stranger).status_code == 422
