"""API: kimlik, bina kurulumu, daire kodu, kroki, ayrılma, boşaltma, yıllık kontrol.
Belge testleri 8, 23-30 ve Bölüm 1.9 testleri."""

from conftest import B1, advance

NEW_ADDR = {"province": "Sakarya", "district": "Serdivan", "neighborhood": "Arabacıalanı Mah.",
            "street": "Deneme Sk.", "door_no": "3"}


def building_body(addr=NEW_ADDR, lat=40.7700, lng=30.3800, floors=2):
    return {"name": "Deneme Apt", "address": addr, "lat": lat, "lng": lng, "floors": floors,
            "units": [{"floor": f, "facade": fc, "type": "2+1"}
                      for f in range(1, floors + 1) for fc in ("north", "south")]}


# --- 8: hatalı girdi ---------------------------------------------------------------

def test_08_bad_input_returns_422_in_turkish(api):
    admin = api.login("yonetici@ornek.test")
    body = building_body()
    body["floors"] = -1
    r = api.c.post("/buildings", json=body, headers=admin)
    assert r.status_code == 422
    assert any("kat sayısı" in e and "büyük olmalı" in e for e in r.json()["errors"])

    phone = api.claim("dev-B1-3K-1")
    r = phone.post("/units/B1-3K/guests", {"count": -2})
    assert r.status_code == 422 and "kişi sayısı" in r.json()["errors"][0]

    r = phone.get("/buildings/YOK/state")
    assert r.status_code == 404 and r.json()["detail"] == "Bina bulunamadı"

    r = api.c.post("/reports", headers=phone.h, content=b"{bozuk")
    assert r.status_code == 422


# --- Katılma -----------------------------------------------------------------------

def test_join_with_code_binds_to_unit(api):
    p = api.new_device()
    r = p.join("dw6j-qthf".replace("dw", "8X"))   # küçük harf ve tire toleransı
    assert r.status_code == 200, r.text
    assert r.json()["unit_id"] == "B1-3K" and not r.json()["is_responsible"]
    me = p.get("/me").json()
    assert [u["unit_id"] for u in me["units"]] == ["B1-3K"]
    assert len(me["units"][0]["members"]) == 4


def test_26_five_wrong_codes_lock_10_minutes(api):
    p = api.new_device()
    for _ in range(5):
        assert p.join("AAAA-BBBB").status_code == 404
    r = p.join("8X6J-QTHF")
    assert r.status_code == 429 and "dakika" in r.json()["detail"]
    advance(minutes=10, seconds=1)
    assert p.join("8X6J-QTHF").status_code == 200


def test_24_regenerated_code_old_rejected_new_works(api):
    admin = api.login("yonetici@ornek.test")
    new = api.c.post("/units/B1-6G/regenerate-code", headers=admin).json()["code"]
    assert api.new_device().join("WU23-TQCS").status_code == 404
    assert api.new_device().join(new).status_code == 200
    # Katılmış kişiler etkilenmez
    assert api.claim("dev-B1-6G-1").get("/me").json()["units"][0]["unit_id"] == "B1-6G"


def test_25_admin_cannot_see_rooms_or_people(api):
    admin = api.login("yonetici@ornek.test")
    r = api.c.get("/buildings/B1/units", headers=admin)
    assert r.status_code == 200
    unit = r.json()["units"][0]
    assert set(unit) == {"id", "label", "floor", "facade", "type", "code", "registered",
                         "plan_completed", "check_due", "last_confirmed_at", "vacate_pending_until"}
    st = api.c.get("/buildings/B1/state", headers=admin).json()
    assert st["role"] == "admin" and st["detail"] is False and "floors" not in st
    assert api.c.get("/buildings/B1/handover", headers=admin).status_code == 403


def test_other_admin_cannot_manage_building(api):
    other = api.login("yonetici2@ornek.test")
    assert api.c.get("/buildings/B1/units", headers=other).status_code == 403


# --- Bina kurulumu ve 1.9 ----------------------------------------------------------

def test_23_second_building_at_same_place_rejected(api):
    admin = api.login("yeni@ornek.test")
    near_b1 = building_body(lat=B1[0] + 0.0001, lng=B1[1])          # ~11 m
    r = api.c.post("/buildings", json=near_b1, headers=admin)
    assert r.status_code == 409 and "yöneticisinden daire kodunu" in r.json()["detail"]
    same_addr = building_body(addr={"province": "SAKARYA", "district": "serdivan",
                                    "neighborhood": "Kemalpaşa Mahallesi", "street": "ılgın sokak",
                                    "door_no": "12"})
    assert api.c.post("/buildings", json=same_addr, headers=admin).status_code == 409


def test_lookup_states(api):
    admin = api.login("yeni@ornek.test")
    q = "province=Sakarya&district=Serdivan&neighborhood=Kemalpa%C5%9Fa&street=Ilg%C4%B1n%20Sk&door_no=12"
    assert api.c.get(f"/buildings/lookup?{q}", headers=admin).json()["state"] == "verified"
    q6 = "province=Sakarya&district=Serdivan&neighborhood=Kemalpa%C5%9Fa%20Mah&street=Akasya%20Sk&door_no=7"
    assert api.c.get(f"/buildings/lookup?{q6}", headers=admin).json()["state"] == "draft"
    qe = "province=Sakarya&district=Serdivan&neighborhood=Yeni&street=Bos%20Sk&door_no=1"
    assert api.c.get(f"/buildings/lookup?{qe}", headers=admin).json()["state"] == "empty"


def test_create_building_generates_codes_and_rooms(api):
    admin = api.login("yeni@ornek.test")
    r = api.c.post("/buildings", json=building_body(), headers=admin)
    assert r.status_code == 201, r.text
    b = r.json()
    assert b["status"] == "draft" and len(b["units"]) == 4
    assert [u["label"] for u in b["units"]] == ["1K", "1G", "2K", "2G"]
    assert len({u["code"] for u in b["units"]}) == 4


def test_two_drafts_same_address_then_first_to_3_units_wins(api):
    a1, a2 = api.login("a1@ornek.test"), api.login("a2@ornek.test")
    d1 = api.c.post("/buildings", json=building_body(), headers=a1).json()
    d2 = api.c.post("/buildings", json=building_body(), headers=a2).json()
    assert d1["id"] != d2["id"]
    for u in d2["units"][:2]:
        assert api.new_device().join(u["code"]).status_code == 200
    for u in d1["units"][:3]:
        assert api.new_device().join(u["code"]).status_code == 200
    mine1 = api.c.get("/buildings/mine", headers=a1).json()
    assert mine1[0]["status"] == "verified"
    assert api.c.get("/buildings/mine", headers=a2).json() == []       # rakip taslak silindi


def test_one_draft_per_account_and_3_attempts_per_hour(api):
    admin = api.login("yeni@ornek.test")
    assert api.c.post("/buildings", json=building_body(), headers=admin).status_code == 201
    second = building_body(addr=dict(NEW_ADDR, door_no="99"), lat=40.78)
    r = api.c.post("/buildings", json=second, headers=admin)
    assert r.status_code == 409 and "1 taslak" in r.json()["detail"]
    assert api.c.post("/buildings", json=second, headers=admin).status_code == 409
    r = api.c.post("/buildings", json=second, headers=admin)
    assert r.status_code == 429


def test_expired_draft_deleted(api):
    admin = api.login("yonetici2@ornek.test")
    assert any(b["id"] == "B6" for b in api.c.get("/buildings/mine", headers=admin).json())
    advance(days=5, minutes=1)
    assert not any(b["id"] == "B6" for b in api.c.get("/buildings/mine", headers=admin).json())


def test_resident_cannot_create_building(api):
    p = api.claim("dev-B1-3K-1")
    assert api.c.post("/buildings", json=building_body(), headers=p.h).status_code == 401


# --- Hane ---------------------------------------------------------------------------

def test_plan_adds_phoneless_person_and_sides(api):
    resp = api.claim("dev-B1-6G-1")   # 6G sorumlusu
    me = resp.get("/me").json()
    rooms = me["units"][0]["rooms"]
    r = api.c.put("/units/B1-6G/plan", headers=resp.h, json={
        "rooms": [{"id": rooms[0]["id"], "side": "street"}],
        "phoneless": [{"age_group": "baby", "night_room_id": rooms[0]["id"]}],
    })
    assert r.status_code == 200, r.text
    members = r.json()["units"][0]["members"]
    assert len(members) == 2 and any(not m["has_phone"] for m in members)
    assert r.json()["units"][0]["rooms"][0]["side"] == "street"


def test_only_responsible_edits_plan(api):
    second = api.claim("dev-B1-3K-2")
    r = api.c.put("/units/B1-3K/plan", headers=second.h, json={"rooms": [], "phoneless": []})
    assert r.status_code == 403


def test_27_person_leaves_others_and_rooms_kept(api):
    selin = api.claim("dev-B1-3K-2")
    assert selin.post("/units/B1-3K/leave").status_code == 200
    ahmet = api.claim("dev-B1-3K-1").get("/me").json()["units"][0]
    assert len(ahmet["members"]) == 2
    assert len(ahmet["rooms"]) == 6 and ahmet["rooms"][0]["side"] == "back"


def test_responsible_leaving_passes_role_to_phone_member(api):
    ahmet = api.claim("dev-B1-3K-1")
    ahmet.post("/units/B1-3K/leave")
    selin = api.claim("dev-B1-3K-2").get("/me").json()["units"][0]
    assert selin["is_responsible"]


def test_29_admin_cannot_delete_single_person(api):
    admin = api.login("yonetici@ornek.test")
    assert api.c.delete("/units/B1-3K/persons/B1-3K-2", headers=admin).status_code == 401
    ahmet = api.claim("dev-B1-3K-1")
    r = api.c.delete("/units/B1-3K/persons/B1-3K-2", headers=ahmet.h)
    assert r.status_code == 403 and "kendisi" in r.json()["detail"]
    assert api.c.delete("/units/B1-3K/persons/B1-3K-3", headers=ahmet.h).status_code == 200


def test_28_vacate_after_48h_old_code_rejected_new_works(api):
    admin = api.login("yonetici@ornek.test")
    r = api.c.post("/units/B1-5K/vacate", headers=admin)
    assert r.status_code == 202
    advance(hours=47)
    assert api.new_device().join("8X6J-QTHF").status_code == 200   # başka daire etkilenmez
    units = {u["id"]: u for u in api.c.get("/buildings/B1/units", headers=admin).json()["units"]}
    assert units["B1-5K"]["registered"] and units["B1-5K"]["vacate_pending_until"]
    advance(hours=1, minutes=1)
    units = {u["id"]: u for u in api.c.get("/buildings/B1/units", headers=admin).json()["units"]}
    assert not units["B1-5K"]["registered"]
    assert api.new_device().join("7G63-BMSJ").status_code == 404
    assert api.new_device().join(units["B1-5K"]["code"]).status_code == 200


def test_vacate_objection_cancels(api):
    admin = api.login("yonetici@ornek.test")
    vid = api.c.post("/units/B1-5K/vacate", headers=admin).json()["id"]
    burak = api.claim("dev-B1-5K-1")
    assert burak.post(f"/vacate-requests/{vid}/object").json()["status"] == "objected"
    advance(hours=49)
    units = {u["id"]: u for u in api.c.get("/buildings/B1/units", headers=admin).json()["units"]}
    assert units["B1-5K"]["registered"]


def test_vacate_refused_in_draft_and_in_disaster_mode(api):
    admin2 = api.login("yonetici2@ornek.test")
    r = api.c.post("/units/B6-1K/vacate", headers=admin2)
    assert r.status_code == 409 and "Doğrulanmamış" in r.json()["detail"]
    admin = api.login("yonetici@ornek.test")
    assert api.c.post("/buildings/B1/events", json={"drill": False}, headers=admin).status_code == 201
    r = api.c.post("/units/B1-5K/vacate", headers=admin)
    assert r.status_code == 409 and "Afet modunda" in r.json()["detail"]


def test_30_six_month_check_due_unless_confirmed(api):
    admin = api.login("yonetici@ornek.test")
    advance(days=160)          # seed onayı 30 gün önce: 182. gün dolmak üzere
    assert api.claim("dev-B1-3K-1").post("/households/B1-3K/confirm").status_code == 200
    advance(days=5)
    units = {u["id"]: u for u in api.c.get("/buildings/B1/units", headers=admin).json()["units"]}
    assert units["B1-3K"]["check_due"] is False
    assert units["B1-5K"]["check_due"] is True


def test_placement_and_guests(api):
    ece = api.claim("dev-B1-3G-2")
    r = ece.post("/me/placement", {"mode": "building", "unit_id": "B3-3K"})
    assert r.status_code == 200 and r.json()["unit_id"] == "B3-3K"
    assert ece.post("/me/placement", {"mode": "building", "unit_id": "B1-5K"}).status_code == 422
    g = ece.post("/me/placement", {"mode": "guest"}).json()
    assert g["mode"] == "guest" and g["until"] is not None
    assert ece.post("/units/B1-3G/guests", {"count": 2, "hours": 24}).status_code == 201


def test_me_reports_whether_device_key_is_registered(api):
    assert api.claim("dev-B1-3K-1").get("/me").json()["key_registered"] is True
    assert api.new_device().get("/me").json()["key_registered"] is True
