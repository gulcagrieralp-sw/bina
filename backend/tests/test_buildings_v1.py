"""/v1 bina, daire, katılım kodu, hane üyesi ve ek adres uç noktaları."""

from __future__ import annotations

import json
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text

from app.db.base import utcnow
from app.models import Apartment
from test_auth import _app  # noqa: F401  (fixture db_url de oradan gelir)
from test_auth import db_url  # noqa: F401

FORBIDDEN_KEYS = ("join_code_hash", "user_id", "email", "auth_subject", "password", "token_hash")


@pytest.fixture
def client(db_url):  # noqa: F811
    with TestClient(_app(db_url)) as c:
        yield c


def _h(tok: dict) -> dict:
    return {"Authorization": f"Bearer {tok['access_token']}"}


_n = iter(range(10_000))


def manager(c) -> dict:
    r = c.post("/v1/auth/register", json={"email": f"yonetici{next(_n)}@ornek.test",
                                          "password": "guvenli-sifre-1"})
    assert r.status_code == 201, r.text
    return _h(r.json())


def resident(c) -> dict:
    r = c.post("/v1/auth/device")
    assert r.status_code == 201
    return _h(r.json())


BUILDING = {
    "name": "Moda Apt.", "province": "İstanbul", "district": "Kadıköy",
    "neighborhood": "Moda Mah.", "street": "Ferit Tek Sk.", "door_no": "12",
    "floors": [
        {"floor_number": -1, "label": "Bodrum", "apartment_count": 0},
        {"floor_number": 0, "label": "Zemin", "apartment_count": 2},
        {"floor_number": 1, "apartment_count": 3},
        {"floor_number": 2, "label": "Çatı", "apartment_count": 1, "apartment_numbers": ["7A"]},
    ],
}


def create(c, mh, body=None) -> dict:
    r = c.post("/v1/buildings", json=body or BUILDING, headers=mh)
    assert r.status_code == 201, r.text
    return r.json()


def apts(b: dict) -> dict[str, dict]:
    return {a["apartment_number"]: a for f in b["floors"] for a in f["apartments"]}


def assert_clean(resp) -> None:
    body = json.dumps(resp.json(), ensure_ascii=False)
    for k in FORBIDDEN_KEYS:
        assert f'"{k}"' not in body, f"{k} yanıtta olmamalı"


def code_for(c, mh, b, number) -> str:
    r = c.post(f"/v1/buildings/{b['id']}/apartments/{apts(b)[number]['id']}/join-code", headers=mh)
    assert r.status_code == 201, r.text
    return r.json()["code"]


# --- bina oluşturma ------------------------------------------------------------------

def test_create_building_with_different_apartment_count_per_floor(client):
    mh = manager(client)
    r = client.post("/v1/buildings", json=BUILDING, headers=mh)
    assert r.status_code == 201
    assert_clean(r)
    b = r.json()
    assert b["floor_count"] == 4 and b["apartment_count"] == 6
    assert b["your_relation"] == "manager" and b["status"] == "draft"
    per_floor = {f["floor_number"]: [a["apartment_number"] for a in f["apartments"]]
                 for f in b["floors"]}
    assert per_floor == {-1: [], 0: ["1", "2"], 1: ["3", "4", "5"], 2: ["7A"]}
    assert all(a["join_code"] == {"active": False, "created_at": None, "expires_at": None}
               for a in apts(b).values())
    mine = client.get("/v1/buildings/mine", headers=mh).json()
    assert [(x["id"], x["apartment_count"], x["registered_apartment_count"]) for x in mine] == \
        [(b["id"], 6, 0)]


@pytest.mark.parametrize("floors, status", [
    ([{"floor_number": 1, "apartment_count": 2}, {"floor_number": 1, "apartment_count": 1}], 422),
    ([{"floor_number": 1, "apartment_count": 2, "apartment_numbers": ["1"]}], 422),
    ([{"floor_number": 1, "apartment_count": 41}], 422),
    ([], 422),
])
def test_create_building_validation(client, floors, status):
    r = client.post("/v1/buildings", json=BUILDING | {"floors": floors}, headers=manager(client))
    assert r.status_code == status


def test_only_managers_create_buildings(client):
    assert client.post("/v1/buildings", json=BUILDING).status_code == 401
    assert client.post("/v1/buildings", json=BUILDING, headers=resident(client)).status_code == 403
    # Bina sahibini istek belirleyemez
    r = client.post("/v1/buildings", json=BUILDING | {"manager_user_id": "x"},
                    headers=manager(client))
    assert r.status_code == 422


def test_manager_can_only_touch_own_building(client):
    a, b = manager(client), manager(client)
    bld = create(client, a)
    apt = apts(bld)["1"]
    url = f"/v1/buildings/{bld['id']}"
    assert client.get(url, headers=b).status_code == 403
    assert client.patch(url, json={"name": "Başkası"}, headers=b).status_code == 403
    assert client.get(f"{url}/apartments", headers=b).status_code == 403
    assert client.post(f"{url}/apartments/{apt['id']}/join-code", headers=b).status_code == 403
    assert client.delete(f"{url}/apartments/{apt['id']}", headers=b).status_code == 403
    assert client.get("/v1/buildings/yok", headers=a).status_code == 404
    assert client.patch(url, json={"name": "Yeni Ad"}, headers=a).json()["name"] == "Yeni Ad"


# --- kat ve daire düzenleme ----------------------------------------------------------

def test_floor_and_apartment_editing(client):
    mh = manager(client)
    b = create(client, mh)
    base = f"/v1/buildings/{b['id']}"
    r = client.post(f"{base}/floors", json={"floor_number": 3, "apartment_count": 2}, headers=mh)
    assert r.status_code == 201
    assert [a["apartment_number"] for a in r.json()["apartments"]] == ["6", "7"]  # "7A" ayrı numara
    assert client.post(f"{base}/floors", json={"floor_number": 3, "apartment_count": 1},
                       headers=mh).status_code == 409
    floor1 = next(f for f in b["floors"] if f["floor_number"] == 1)
    r = client.post(f"{base}/floors/{floor1['id']}/apartments",
                    json={"apartment_number": "5B", "facade": "north"}, headers=mh)
    assert r.status_code == 201 and r.json()["position"] == 4
    assert client.post(f"{base}/floors/{floor1['id']}/apartments", json={"apartment_number": "5B"},
                       headers=mh).status_code == 409
    apt = apts(b)["3"]
    r = client.patch(f"{base}/apartments/{apt['id']}",
                     json={"apartment_number": "3A", "window_view": "street"}, headers=mh)
    assert r.status_code == 200 and r.json()["apartment_number"] == "3A"
    assert client.patch(f"{base}/apartments/{apt['id']}", json={"apartment_number": "5B"},
                        headers=mh).status_code == 409
    assert client.patch(f"{base}/floors/{floor1['id']}", json={"label": "Birinci"},
                        headers=mh).json()["label"] == "Birinci"
    listed = client.get(f"{base}/apartments", headers=mh).json()
    assert len(listed) == 9
    assert client.delete(f"{base}/apartments/{apt['id']}", headers=mh).status_code == 204


# --- katılım kodu --------------------------------------------------------------------

def test_join_code_is_hashed_shown_once_and_rotates(client):
    mh = manager(client)
    b = create(client, mh)
    code = code_for(client, mh, b, "1")
    assert len(code.replace("-", "")) == 8
    with client.app.state.factory() as s:
        row = s.scalar(select(Apartment).where(Apartment.id == apts(b)["1"]["id"]))
        assert row.join_code_hash and len(row.join_code_hash) == 64
        dump = " ".join(str(v) for v in s.execute(text("SELECT * FROM apartments")).all())
        assert code not in dump and code.replace("-", "") not in dump
    detail = client.get(f"/v1/buildings/{b['id']}", headers=mh)
    assert_clean(detail)
    assert apts(detail.json())["1"]["join_code"]["active"] is True
    assert code not in detail.text

    new = code_for(client, mh, b, "1")
    assert new != code
    rh = resident(client)
    assert client.post("/v1/join", json={"code": code}, headers=rh).status_code == 404
    r = client.post("/v1/join", json={"code": new.replace("-", "").lower()}, headers=rh)
    assert r.status_code == 201, r.text

    apt_id = apts(b)["1"]["id"]
    assert client.delete(f"/v1/buildings/{b['id']}/apartments/{apt_id}/join-code",
                         headers=mh).status_code == 204
    assert client.post("/v1/join", json={"code": new}, headers=resident(client)).status_code == 404


def test_expired_code_is_rejected(client):
    mh = manager(client)
    b = create(client, mh)
    code = code_for(client, mh, b, "2")
    with client.app.state.factory() as s:
        a = s.get(Apartment, apts(b)["2"]["id"])
        a.join_code_expires_at = utcnow() - timedelta(minutes=1)
        s.commit()
    assert client.post("/v1/join", json={"code": code}, headers=resident(client)).status_code == 404


def test_bulk_codes(client):
    mh = manager(client)
    b = create(client, mh)
    code_for(client, mh, b, "1")
    r = client.post(f"/v1/buildings/{b['id']}/join-codes", json={}, headers=mh)
    assert r.status_code == 201
    assert sorted(x["apartment_number"] for x in r.json()) == ["2", "3", "4", "5", "7A"]
    r = client.post(f"/v1/buildings/{b['id']}/join-codes", json={"only_missing": False}, headers=mh)
    assert len(r.json()) == 6 and len({x["code"] for x in r.json()}) == 6


def test_wrong_codes_are_rate_limited(db_url):  # noqa: F811
    with TestClient(_app(db_url, join_attempts_per_user=3)) as c:
        mh = manager(c)
        b = create(c, mh)
        good = code_for(c, mh, b, "1")
        rh = resident(c)
        assert c.post("/v1/join", json={"code": "kisa"}, headers=rh).status_code == 422  # sayılmaz
        for bad in ("AAAA-AAAA", "ABCD-EFGH", "11111111"):   # sonuncusu alfabe dışı
            assert c.post("/v1/join", json={"code": bad}, headers=rh).status_code == 404
        assert c.post("/v1/join", json={"code": good}, headers=rh).status_code == 429
        assert c.post("/v1/join", json={"code": good}, headers=resident(c)).status_code == 201


# --- katılma ve görünürlük -----------------------------------------------------------

def test_join_creates_household_and_limits_views(client):
    mh = manager(client)
    b = create(client, mh)
    code = code_for(client, mh, b, "3")
    r1, r2 = resident(client), resident(client)
    first = client.post("/v1/join", json={"code": code, "display_name": "Ayşe"}, headers=r1)
    assert first.status_code == 201
    assert_clean(first)
    hh = first.json()
    assert hh["my_role"] == "manager" and hh["apartment"]["apartment_number"] == "3"
    assert hh["apartment"]["floor_number"] == 1 and hh["building"]["id"] == b["id"]
    second = client.post("/v1/join", json={"code": code}, headers=r2).json()
    assert second["my_role"] == "member" and second["household_id"] == hh["household_id"]
    assert client.post("/v1/join", json={"code": code}, headers=r2).status_code == 409

    # Yönetici: hangi daire kayıtlı görür; kişi, isim, hane yok
    detail = client.get(f"/v1/buildings/{b['id']}", headers=mh)
    assert apts(detail.json())["3"]["registered"] is True
    assert "Ayşe" not in detail.text and hh["household_id"] not in detail.text
    assert client.get(f"/v1/households/{hh['household_id']}/members", headers=mh).status_code == 403
    # Sakin: kendi binasını kayıt durumuyla görür; kod durumu görmez, düzenleyemez
    rv = client.get(f"/v1/buildings/{b['id']}", headers=r1)
    assert rv.status_code == 200 and rv.json()["your_relation"] == "resident"
    assert all("join_code" not in a for a in apts(rv.json()).values())
    assert client.patch(f"/v1/buildings/{b['id']}", json={"name": "x" * 5},
                        headers=r1).status_code == 403
    # Başka binanın sakini hiçbir şey göremez
    other = create(client, mh, BUILDING | {"door_no": "14"})
    assert client.get(f"/v1/buildings/{other['id']}", headers=r1).status_code == 403
    # Kayıtlı daire / kat silinemez
    assert client.delete(f"/v1/buildings/{b['id']}/apartments/{apts(b)['3']['id']}",
                         headers=mh).status_code == 409
    mine = client.get("/v1/me/households", headers=r1).json()
    assert [x["household_id"] for x in mine] == [hh["household_id"]]


# --- hane üyeleri --------------------------------------------------------------------

@pytest.fixture
def household(client):
    mh = manager(client)
    b = create(client, mh)
    code = code_for(client, mh, b, "1")
    boss, member = resident(client), resident(client)
    hh = client.post("/v1/join", json={"code": code, "display_name": "Anne"}, headers=boss).json()
    client.post("/v1/join", json={"code": code, "display_name": "Baba"}, headers=member)
    return {"boss": boss, "member": member, "manager": mh, "id": hh["household_id"],
            "url": f"/v1/households/{hh['household_id']}/members"}


def test_household_manager_adds_phoneless_members(client, household):
    url, boss = household["url"], household["boss"]
    r = client.post(url, json={"display_name": "Bebek", "age_group": "baby"}, headers=boss)
    assert r.status_code == 201
    baby = r.json()
    assert baby["has_phone"] is False and baby["has_account"] is False
    assert baby["role"] == "dependent" and baby["managed_by_member_id"]
    r = client.post(url, json={"age_group": "elderly", "has_phone": False}, headers=boss)
    assert r.status_code == 201 and r.json()["display_name"] is None   # isim zorunlu değil
    listed = client.get(url, headers=household["member"])
    assert listed.status_code == 200 and len(listed.json()) == 4
    assert_clean(listed)
    assert sum(m["is_me"] for m in listed.json()) == 1
    # Yönetici olmayan üye ekleyemez; dışarıdan kimse göremez
    assert client.post(url, json={"age_group": "child"},
                       headers=household["member"]).status_code == 403
    assert client.get(url, headers=resident(client)).status_code == 403
    # Hesapsız üye bir hesaba bağlanamaz / rolü değişmez
    assert client.post(url, json={"age_group": "child", "user_id": "x"},
                       headers=boss).status_code == 422
    assert client.patch(f"{url}/{baby['id']}", json={"role": "manager"},
                        headers=boss).status_code == 422


def test_member_edits_only_self(client, household):
    url = household["url"]
    members = {m["display_name"]: m for m in client.get(url, headers=household["boss"]).json()}
    me = household["member"]
    r = client.patch(f"{url}/{members['Baba']['id']}", json={"age_group": "elderly"}, headers=me)
    assert r.status_code == 200 and r.json()["age_group"] == "elderly"
    assert client.patch(f"{url}/{members['Anne']['id']}", json={"display_name": "x"},
                        headers=me).status_code == 403
    assert client.patch(f"{url}/{members['Baba']['id']}", json={"role": "manager"},
                        headers=me).status_code == 403
    assert client.patch(f"{url}/{members['Baba']['id']}", json={"age_group": None},
                        headers=me).status_code == 422


def test_remove_and_leave_rules(client, household):
    url, boss, member = household["url"], household["boss"], household["member"]
    members = {m["display_name"]: m for m in client.get(url, headers=boss).json()}
    anne, baba = members["Anne"]["id"], members["Baba"]["id"]
    assert client.delete(f"{url}/{anne}", headers=member).status_code == 403
    assert client.delete(f"{url}/{anne}", headers=boss).status_code == 409   # son yönetici
    assert client.patch(f"{url}/{baba}", json={"role": "manager"}, headers=boss).status_code == 200
    assert client.delete(f"{url}/{anne}", headers=boss).status_code == 204  # ayrıldı
    assert client.get(url, headers=boss).status_code == 403                  # artık üye değil
    assert [m["display_name"] for m in client.get(url, headers=member).json()] == ["Baba"]
    assert client.delete(f"{url}/{baba}", headers=member).status_code == 204
    assert client.get("/v1/me/households", headers=member).json() == []


# --- ek adres ve konum ---------------------------------------------------------------

ADDR = {"label": "İş", "kind": "work", "address_text": "Levent, Büyükdere Cd. No:1",
        "latitude": 41.08, "longitude": 29.01}


def test_saved_addresses_are_private_and_do_not_make_resident(client):
    mh = manager(client)
    b = create(client, mh)
    rh, other = resident(client), resident(client)
    r = client.post("/v1/me/addresses", json=ADDR | {"building_id": b["id"]}, headers=rh)
    assert r.status_code == 201
    assert_clean(r)
    addr = r.json()
    assert client.post("/v1/me/addresses", json=ADDR, headers=rh).status_code == 409  # aynı etiket
    # Bağlı bina sakinlik vermez
    assert client.get(f"/v1/buildings/{b['id']}", headers=rh).status_code == 403
    assert client.get("/v1/me/households", headers=rh).json() == []
    assert apts(client.get(f"/v1/buildings/{b['id']}", headers=mh).json())["1"]["registered"] is False
    # Başkası göremez, değiştiremez, silemez
    assert client.get("/v1/me/addresses", headers=other).json() == []
    for method in ("patch", "delete"):
        kw = {"json": {"label": "Ele geçir"}} if method == "patch" else {}
        assert getattr(client, method)(f"/v1/me/addresses/{addr['id']}", headers=other,
                                       **kw).status_code == 404
    r = client.patch(f"/v1/me/addresses/{addr['id']}", json={"label": "Ofis"}, headers=rh)
    assert r.status_code == 200 and r.json()["label"] == "Ofis"
    one_coord = {k: v for k, v in ADDR.items() if k != "longitude"} | {"label": "Okul"}
    assert client.post("/v1/me/addresses", json=one_coord,
                       headers=rh).status_code == 422   # tek koordinat
    assert client.post("/v1/me/addresses", json=ADDR | {"building_id": "yok", "label": "x"},
                       headers=rh).status_code == 422


def test_active_location_selection(client, household):
    boss = household["boss"]
    assert client.get("/v1/me/location", headers=boss).json()["mode"] == "unknown"
    addr = client.post("/v1/me/addresses", json=ADDR, headers=boss).json()
    r = client.put("/v1/me/location", json={"mode": "saved_address", "address_id": addr["id"]},
                   headers=boss)
    assert r.status_code == 200 and r.json()["address_id"] == addr["id"]
    r = client.put("/v1/me/location", json={"mode": "home", "household_id": household["id"]},
                   headers=boss)
    assert r.json()["mode"] == "home"
    # Başkasının hanesi / adresi seçilemez; eksik hedef reddedilir
    stranger = resident(client)
    assert client.put("/v1/me/location", json={"mode": "home", "household_id": household["id"]},
                      headers=stranger).status_code == 403
    assert client.put("/v1/me/location", json={"mode": "saved_address", "address_id": addr["id"]},
                      headers=stranger).status_code == 404
    assert client.put("/v1/me/location", json={"mode": "home"}, headers=boss).status_code == 422
    # Seçili adres silinince konum "bilinmiyor" olur
    client.put("/v1/me/location", json={"mode": "saved_address", "address_id": addr["id"]},
               headers=boss)
    assert client.delete(f"/v1/me/addresses/{addr['id']}", headers=boss).status_code == 204
    assert client.get("/v1/me/location", headers=boss).json()["mode"] == "unknown"


def test_new_endpoints_require_login(client):
    for method, path in [("get", "/v1/buildings/mine"), ("get", "/v1/me/households"),
                         ("get", "/v1/me/addresses"), ("get", "/v1/me/location"),
                         ("get", "/v1/households/x/members"), ("get", "/v1/buildings/x"),
                         ("post", "/v1/join")]:
        kw = {"json": {"code": "AAAA-AAAA"}} if method == "post" else {}
        assert getattr(client, method)(path, **kw).status_code == 401, path
