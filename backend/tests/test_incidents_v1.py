"""/v1 yakın bina arama, olay bildirimi, teyit ve ekip öncelik özeti."""

from __future__ import annotations

import json
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.models import AccessLog, IncidentReport
from test_auth import _app, db_url  # noqa: F401
from test_buildings_v1 import BUILDING, apts, assert_clean, create, manager, resident
from test_rollcall_v1 import NAMES, build_scene, checkin, neighbor, start, team

LAT, LNG = 40.9830, 29.0260
NEAR = {"latitude": 40.9839, "longitude": 29.0260}     # ~100 m kuzeyde
FAR = {"latitude": 40.9860, "longitude": 29.0260}      # ~330 m kuzeyde
WORDS_NOT_ALLOWED = ("enkaz", "mahsur", "trapped", "debris", "phone", "health", "display_name")


def _id() -> str:
    return str(uuid.uuid4())


def located(c, mh, lat=LAT, lng=LNG, **kw) -> dict:
    return create(c, mh, BUILDING | {"latitude": lat, "longitude": lng} | kw)


@pytest.fixture
def client(db_url):  # noqa: F811
    with TestClient(_app(db_url)) as c:
        yield c


@pytest.fixture
def scene(client):
    sc_ = build_scene(client)
    client.patch(f"{sc_['base']}", json={"latitude": LAT, "longitude": LNG}, headers=sc_["mh"])
    sc_["floors"] = {f["floor_number"]: f["id"] for f in sc_["b"]["floors"]}
    return sc_


def report(c, sc_, who, kind, **kw):
    body = {"id": kw.pop("id", _id()), "kind": kind, **kw}
    return c.post(f"{sc_['base']}/incidents", json=body,
                  headers=sc_[who] if isinstance(who, str) else who)


# --- yakın bina ----------------------------------------------------------------------

def test_nearby_search(client):
    mh = manager(client)
    b1 = located(client, mh)
    b2 = located(client, mh, 40.9850, 29.0260, door_no="14")   # ~220 m
    located(client, mh, 41.0500, 29.0260, door_no="99")        # ~7 km
    create(client, mh, BUILDING | {"door_no": "7"})             # konumsuz
    me = resident(client)

    assert client.post("/v1/buildings/nearby", json={"latitude": LAT, "longitude": LNG}
                       ).status_code == 401
    r = client.post("/v1/buildings/nearby", json={"latitude": LAT, "longitude": LNG},
                    headers=me)
    assert r.status_code == 200
    assert_clean(r)
    got = r.json()
    assert [x["id"] for x in got] == [b1["id"], b2["id"]]          # yakından uzağa
    assert got[0]["distance_m"] == 0 and got[0]["can_report_nearby"] is True
    assert got[1]["distance_m"] % 10 == 0 and got[1]["can_report_nearby"] is False
    assert "incidents_unverified" not in got[0]                    # yalnızca ekibe
    small = client.post("/v1/buildings/nearby",
                        json={"latitude": LAT, "longitude": LNG, "radius_m": 100}, headers=me)
    assert [x["id"] for x in small.json()] == [b1["id"]]
    for bad in ({"latitude": 95, "longitude": 0}, {"latitude": 0, "longitude": 0,
                                                   "radius_m": 5000}):
        assert client.post("/v1/buildings/nearby", json=bad, headers=me).status_code == 422
    # Konum adres satırında değil, gövdede gider
    assert client.get(f"/v1/buildings/nearby?latitude={LAT}&longitude={LNG}",
                      headers=me).status_code in (404, 405, 422)

    th = team(client)
    t = client.post("/v1/buildings/nearby", json={"latitude": LAT, "longitude": LNG},
                    headers=th).json()
    assert t[0]["incidents_unverified"] == 0 and t[0]["incidents_confirmed"] == 0


# --- olay bildirimi ------------------------------------------------------------------

def test_reports_carry_source_time_and_verification(client, scene):
    sc_ = scene
    r = report(client, sc_, "anne", "heavy_damage", floor_id=sc_["floors"][1],
               note="Merdiven duvarı yarıldı")
    assert r.status_code == 201
    j = r.json()
    assert (j["source"], j["verification"], j["official"]) == ("resident", "unverified", False)
    assert j["floor_number"] == 1 and j["apartment_number"] is None
    assert j["event_id"] is None                       # olay başlamadan da bildirilebilir
    assert j["reported_at"] and j["received_at"] and j["reported_by_me"] is True
    assert j["note"] == "Merdiven duvarı yarıldı"

    m = report(client, sc_, "mh", "collapse").json()
    assert (m["source"], m["verification"]) == ("building_manager", "unverified")

    # Daire verilince kat ondan çıkar; başka katla çelişirse ret
    r = report(client, sc_, "ali", "sound_heard", apartment_id=sc_["apt1"], people_count=2)
    assert r.status_code == 201 and r.json()["floor_number"] == 0
    assert report(client, sc_, "ali", "sound_heard", apartment_id=sc_["apt1"],
                  floor_id=sc_["floors"][1]).status_code == 422
    assert report(client, sc_, "ali", "collapse", people_count=3).status_code == 422
    assert report(client, sc_, "ali", "fire").status_code == 422
    assert report(client, sc_, "ali", "collapse", source="rescue_team").status_code == 422
    assert report(client, sc_, "ali", "collapse",
                  verification="confirmed").status_code == 422

    # Liste: not yalnızca bildirene (ve ekibe)
    lst = client.get(f"{sc_['base']}/incidents", headers=sc_["baba"]).json()
    assert len(lst) == 3 and all(x["note"] is None for x in lst)
    assert all(x["official"] is False and x["reported_by_me"] is False for x in lst)
    mine = client.get(f"{sc_['base']}/incidents", headers=sc_["anne"]).json()
    assert [x["note"] for x in mine if x["reported_by_me"]] == ["Merdiven duvarı yarıldı"]


def test_idempotent_resend(client, scene):
    sc_ = scene
    rid = _id()
    assert report(client, sc_, "anne", "collapse", id=rid).status_code == 201
    assert report(client, sc_, "anne", "collapse", id=rid).status_code == 200
    assert report(client, sc_, "anne", "sound_heard", id=rid).status_code == 409
    assert report(client, sc_, "baba", "collapse", id=rid).status_code == 409
    with client.app.state.factory() as s:
        assert s.scalar(select(func.count()).select_from(IncidentReport)) == 1


def test_nearby_user_and_scope(client, scene):
    sc_ = scene
    stranger = resident(client)
    # İlişkisi yok, konum vermedi / uzak → ret
    assert report(client, sc_, stranger, "collapse").status_code == 403
    assert report(client, sc_, stranger, "collapse", **FAR).status_code == 403
    r = report(client, sc_, stranger, "collapse", **NEAR)
    assert r.status_code == 201
    assert (r.json()["source"], r.json()["verification"]) == ("nearby_user", "unverified")
    # Yakındaki kullanıcı listeyi göremez, teyit edemez
    assert client.get(f"{sc_['base']}/incidents", headers=stranger).status_code == 403
    rid = r.json()["id"]
    assert client.post(f"{sc_['base']}/incidents/{rid}/verification",
                       json={"status": "confirmed"}, headers=stranger).status_code == 403
    # Başka binanın yöneticisi bu binanın listesini göremez
    other = manager(client)
    assert client.get(f"{sc_['base']}/incidents", headers=other).status_code == 403
    # Sıklık sınırı (ekip dışı)
    for _ in range(19):
        report(client, sc_, stranger, "sound_heard", **NEAR)
    assert report(client, sc_, stranger, "sound_heard", **NEAR).status_code == 429


def test_only_team_verifies_and_team_reports_are_confirmed(client, scene):
    sc_ = scene
    th = team(client)
    rid = report(client, sc_, "anne", "sound_heard", apartment_id=sc_["apt1"]).json()["id"]
    # Ekip, olay yokken binaya giremez (bildirim, liste, teyit)
    assert report(client, sc_, th, "team_on_site").status_code == 403
    assert report(client, sc_, th, "team_on_site", **NEAR).status_code == 403
    vurl = f"{sc_['base']}/incidents/{rid}/verification"
    assert client.post(vurl, json={"status": "confirmed"}, headers=th).status_code == 403
    start(client, sc_)
    # Yönetici ve sakin teyit edemez
    for who in ("mh", "anne"):
        assert client.post(vurl, json={"status": "confirmed"},
                           headers=sc_[who]).status_code == 403
    v = client.post(vurl, json={"status": "confirmed"}, headers=th)
    assert v.status_code == 200
    assert v.json()["verification"] == "confirmed" and v.json()["verified_at"]
    assert v.json()["official"] is False
    v = client.post(vurl, json={"status": "rejected"}, headers=th)
    assert v.json()["verification"] == "rejected"           # kayıt silinmez
    t = report(client, sc_, th, "team_on_site")
    assert t.status_code == 201
    assert (t.json()["source"], t.json()["verification"]) == ("rescue_team", "confirmed")
    assert client.post(f"{sc_['base']}/incidents/{t.json()['id']}/verification",
                       json={"status": "rejected"}, headers=th).status_code == 409
    with client.app.state.factory() as s:
        actions = set(s.scalars(select(AccessLog.action)))
    assert {"incident.report", "incident.verify"} <= actions


# --- ekip öncelik özeti --------------------------------------------------------------

def test_team_summary_priorities_without_personal_data(db_url):  # noqa: F811
    with TestClient(_app(db_url, rollcall_danger_minutes=0)) as c:
        sc_ = build_scene(c)
        c.patch(sc_["base"], json={"latitude": LAT, "longitude": LNG}, headers=sc_["mh"])
        floors = {f["floor_number"]: f["id"] for f in sc_["b"]["floors"]}
        th = team(c)
        url = f"{sc_['base']}/team-summary"
        assert c.get(url, headers=th).status_code == 403              # olay yok
        pre = report(c, sc_, "mh", "heavy_damage").json()             # olaydan önce
        start(c, sc_)
        ids = sc_["ids"]
        checkin(c, sc_, "baba", sc_["bebek"], "needs_help", note="Bebek: astım, oksijen")
        checkin(c, sc_, "anne", ids["Anne"], "safe")
        neighbor(c, sc_, sc_["apt1"], ids["Baba"])
        neighbor(c, sc_, sc_["apt2"])
        report(c, sc_, "ali", "sound_heard", apartment_id=sc_["apt2"], people_count=1,
               note="Ahmet Bey'in sesi")
        floor_rep = report(c, sc_, "ali", "collapse", floor_id=floors[1]).json()
        c.post(f"{sc_['base']}/incidents/{floor_rep['id']}/verification",
               json={"status": "confirmed"}, headers=th)

        # Yalnızca ekip
        for who in ("mh", "anne", "ali"):
            assert c.get(url, headers=sc_[who]).status_code == 403
        r = c.get(url, headers=th)
        assert r.status_code == 200
        assert_clean(r)
        text = r.text.lower()
        for n in NAMES + ("astım", "oksijen", "ahmet"):
            assert n.lower() not in text
        for w in WORDS_NOT_ALLOWED:
            assert w not in text
        j = r.json()
        assert j["event"]["status"] == "active" and j["danger_after_minutes"] == 0
        tot = j["totals"]
        assert tot["needs_help"] == 1 and tot["pending_statements"] == 2
        assert tot["incidents_unverified"] == 2 and tot["incidents_confirmed"] == 1
        assert j["building"]["incidents"][0]["id"] == pre["id"]
        assert j["building"]["priority"] == "medium"
        assert j["building"]["reasons"] == ["heavy_damage_unverified"]
        assert j["floors"][0]["floor_number"] == 1
        assert (j["floors"][0]["priority"], j["floors"][0]["reasons"]) == \
            ("high", ["collapse_confirmed"])

        rows = {a["apartment_number"]: a for a in j["apartments"]}
        a1, a2, a3 = rows["1"], rows["2"], rows["3"]
        assert j["apartments"][0]["apartment_number"] == "1"           # en yüksek öncelik
        assert a1["priority"] == "high" and a1["reasons"][0] == "needs_help"
        assert (a1["needs_help"], a1["safe"], a1["probably_safe"]) == (1, 1, 1)
        assert a1["pending_statements"] == 1
        assert a2["priority"] == "medium" and a2["reasons"] == ["sound_heard_unverified",
                                                                "pending_statements"]
        assert a2["registered"] is False and a2["incidents"][0]["people_count"] == 1
        assert "note" not in a2["incidents"][0]
        assert a3["danger"] == 1 and a3["reasons"] == ["auto_danger"]   # otomatik, doğrulanmamış
        assert all(set(a) >= {"floor_number", "apartment_number", "priority"}
                   for a in j["apartments"])
        assert not any(k in json.dumps(j) for k in ('"member_id"', '"subject_member_id"'))
