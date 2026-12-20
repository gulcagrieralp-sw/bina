"""API: olay (yoklama), POST /reports, rol bazlı /state, dış bildirim, kaynak uyarısı, ekip,
WebSocket. Belge testleri 9, 11-13 ve Bölüm 1 kuralları uçtan uca."""

from datetime import timedelta

from app.core import clock

from conftest import B1, advance

B2 = (40.76110, 30.36580)


def start_b1(api):
    admin = api.login("yonetici@ornek.test")
    r = api.c.post("/buildings/B1/events", json={"drill": False}, headers=admin)
    assert r.status_code == 201, r.text
    return admin


def view(phone, bid="B1", **params):
    r = phone.get(f"/buildings/{bid}/state", params=params)
    assert r.status_code == 200, r.text
    return r.json()


def unit(v, uid):
    return next(u for f in v["floors"] for u in f["units"] if u["id"] == uid)


def person(v, pid):
    return next(p for f in v["floors"] for u in f["units"] for p in u.get("persons", []) if p["id"] == pid)


# --- POST /reports -------------------------------------------------------------------------

def test_09_same_sync_packet_twice_no_new_records(api):
    ahmet = api.claim("dev-B1-3K-1")
    packet = [ahmet.report("B1-3K-1", "safe")]
    first = ahmet.sync(*packet).json()
    second = ahmet.sync(*packet).json()
    assert first["results"] == [{"id": packet[0]["id"], "result": "accepted"}]
    assert second["results"] == [{"id": packet[0]["id"], "result": "duplicate"}]


def test_bad_signature_future_ts_and_unknown_person_rejected(api):
    ahmet = api.claim("dev-B1-3K-1")
    bad = ahmet.report("B1-3K-1", "safe")
    bad["signature"] = ahmet.report("B1-3K-1", "needs_help")["signature"]
    future = ahmet.report("B1-3K-1", "safe", ts=clock.now() + timedelta(hours=1))
    ghost = ahmet.report("YOK", "safe")
    out = ahmet.sync(bad, future, ghost).json()
    reasons = {r["id"]: r["reason"] for r in out["rejected"]}
    assert reasons[bad["id"]] == "İmza doğrulanamadı"
    assert "ileri" in reasons[future["id"]]
    assert reasons[ghost["id"]] == "Kişi bulunamadı"


def test_client_cannot_send_server_computed_status(api):
    ahmet = api.claim("dev-B1-3K-1")
    r = ahmet.report("B1-3K-1", "safe")
    r["status"] = "probably_safe"
    assert ahmet.sync(r).status_code == 422


# --- Rol ve birleştirme kuralları (Bölüm 1.2-1.5) ----------------------------------

def test_neighbor_safe_is_probably_safe_with_source_label(api):
    start_b1(api)
    burak = api.claim("dev-B1-5K-1")
    burak.sync(burak.report("B1-3K-1", "safe"))
    p = person(view(burak), "B1-3K-1")
    assert p["status"] == "probably_safe" and p["awaiting_confirmation"]
    # İsim yalnızca aynı hanedekilere gösterilir: komşu 5K'dan bildirildi görür
    assert p["source"] == "Muhtemelen güvende · 5K'dan bildirildi · 04:17"
    assert person(view(api.claim("dev-B1-3K-2")), "B1-3K-1")["source"] == p["source"]


def test_household_sees_household_reporter_name(api):
    ahmet, selin = api.claim("dev-B1-3K-1"), api.claim("dev-B1-3K-2")
    ahmet.sync(ahmet.report("B1-3K-1", "safe"), ahmet.report("B1-3K-3", "safe", "safe"))
    v = view(selin)
    assert person(v, "B1-3K-1")["source"] == "Güvende · kendisi bildirdi · 04:17"
    assert person(v, "B1-3K-3")["source"] == "Güvende · 3K'dan Ahmet bildirdi · 04:17"


def test_phoneless_safe_only_if_reporter_said_safe_first(api):
    start_b1(api)
    ahmet = api.claim("dev-B1-3K-1")
    # Kendisi henüz 'güvendeyim' demeden telefonsuz bebek için 'Yanımda' + güvende
    ahmet.sync(ahmet.report("B1-3K-3", "safe", self_status="safe"))
    assert person(view(ahmet), "B1-3K-3")["status"] == "probably_safe"
    advance(seconds=30)
    ahmet.sync(ahmet.report("B1-3K-1", "safe"), ahmet.report("B1-3K-3", "safe", self_status="safe"))
    assert person(view(ahmet), "B1-3K-3")["status"] == "safe"


def test_phoneless_inherits_needs_help_and_goes_top(api):
    start_b1(api)
    leyla = api.claim("dev-B1-4G-1")
    leyla.sync(leyla.report("B1-4G-1", "needs_help"), leyla.report("B1-4G-2", "needs_help", "needs_help"))
    v = view(leyla)
    assert person(v, "B1-4G-2")["status"] == "needs_help"
    assert v["priority"][0]["unit_id"] == "B1-4G" and v["priority"][0]["Y"] == 2.0


def test_12_im_safe_turns_unit_green_and_resorts(api):
    start_b1(api)
    ahmet, selin = api.claim("dev-B1-3K-1"), api.claim("dev-B1-3K-2")
    before = [p["unit_id"] for p in view(ahmet)["priority"]]
    assert "B1-3K" in before
    ahmet.sync(ahmet.report("B1-3K-1", "safe"), ahmet.report("B1-3K-3", "safe", "safe"))
    selin.sync(selin.report("B1-3K-2", "safe"))
    v = view(ahmet)
    assert unit(v, "B1-3K")["status"] == "safe"
    assert "B1-3K" not in [p["unit_id"] for p in v["priority"]]


# --- Tetikleme ---------------------------------------------------------------------

def test_quake_starts_rollcall_for_nearby_buildings(api):
    r = api.c.post("/demo/quake", json={"magnitude": 5.8, "lat": 40.65, "lng": 30.05})
    assert "B1" in r.json()["events_started"]
    again = api.c.post("/demo/quake", json={"magnitude": 5.8, "lat": 40.65, "lng": 30.05})
    assert again.json()["events_started"] == []     # 30 dk içinde ikinci yoklama yok


def test_06_two_phone_shake_starts_rollcall(api):
    ahmet, burak = api.claim("dev-B1-3K-1"), api.claim("dev-B1-5K-1")
    now = clock.now()
    assert ahmet.sync(shakes=[now]).json()["events_started"] == []
    assert burak.sync(shakes=[now + timedelta(seconds=5)]).json()["events_started"] == ["B1"]


def test_drill_rollcall_and_cooldown(api):
    admin = api.login("yonetici@ornek.test")
    assert api.c.post("/buildings/B1/events", json={"drill": True}, headers=admin).status_code == 201
    assert api.c.post("/buildings/B1/events", json={"drill": True}, headers=admin).status_code == 409
    v = view(api.claim("dev-B1-3K-1"))
    assert v["event"]["drill"] is True and v["rooms_visible"]
    r = api.c.post("/buildings/B1/events/close", headers=admin)
    assert r.status_code == 200 and r.json()["status"] == "closed"
    assert view(api.claim("dev-B1-3K-1"))["event"] is None


# --- Görünürlük --------------------------------------------------------------------

def test_resident_without_event_sees_only_own_unit_details(api):
    v = view(api.claim("dev-B1-3K-1"))
    assert v["event"] is None and not v["rooms_visible"] and v["priority"] == []
    assert unit(v, "B1-3K")["detail"] and unit(v, "B1-3K")["persons"]
    assert set(unit(v, "B1-5K")) == {"id", "label", "floor", "facade", "title", "registered",
                                     "plan_completed", "detail"}


def test_nearby_helper_limited_view_only_during_rollcall(api):
    passer = api.new_device()
    assert passer.get("/buildings/B1/state", params={"lat": B1[0], "lng": B1[1]}).status_code == 403
    start_b1(api)
    v = view(passer, lat=B1[0] + 0.0005, lng=B1[1])          # ~55 m
    assert v["role"] == "nearby"
    p = person(v, "B1-3K-1")
    assert "display_name" not in p
    far = passer.get("/buildings/B1/state", params={"lat": B1[0] + 0.01, "lng": B1[1]})
    assert far.status_code == 403
    assert passer.get("/buildings/B1/handover").status_code == 403


def test_priority_rows_show_rooms(api):
    start_b1(api)
    v = view(api.claim("dev-B1-6G-1"))
    k3 = next(p for p in v["priority"] if p["unit_id"] == "B1-3K")
    assert k3["rooms"] == ["Yatak odası 1, arka: 2 yetişkin, 1 bebek"]
    assert k3["reason"] == "3 kişi, gece, 1 bebek"


# --- Dış bildirim (G) --------------------------------------------------------------

def ext(phone, bid, kind, lat, lng, **extra):
    import uuid

    body = {"id": str(uuid.uuid4()), "kind": kind, "lat": lat, "lng": lng, **extra}
    return phone.post(f"/buildings/{bid}/external-reports", body)


def test_13_far_device_rejected(api):
    p = api.new_device()
    r = ext(p, "B2", "sound_heard", B2[0] + 0.0036, B2[1], floor=1)
    assert r.status_code == 422 and r.json()["detail"] == "Binaya yakın olmalısınız"


def test_11_two_devices_collapse_starts_rollcall_and_team_sees_red(api):
    a, b = api.new_device(), api.new_device()
    first = ext(a, "B2", "total_collapse", *B2).json()
    assert not first["verified"] and not first["event_started"]
    second = ext(b, "B2", "total_collapse", *B2).json()
    assert second["verified"] and second["event_started"]
    team = api.login("ekip@ornek.test")
    items = api.c.get("/city-map", headers=team).json()["items"]
    b2 = next(i for i in items if i["id"] == "B2")
    assert b2["damage"] == "total_collapse" and items[0]["id"] == "B2"
    assert "hasar: tamamen çöktü" in b2["note"]


def test_14_15_sound_note_unverified_then_verified(api):
    start_b1(api)
    a, b = api.new_device(), api.new_device()
    ext(a, "B1", "sound_heard", *B1, floor=5, facade="north")
    resident = api.claim("dev-B1-1K-1")
    k5 = next(p for p in view(resident)["priority"] if p["unit_id"] == "B1-5K")
    assert k5["Y"] == 1.25
    advance(minutes=3)
    ext(b, "B1", "sound_heard", *B1, floor=5, facade="north")
    k5 = next(p for p in view(resident)["priority"] if p["unit_id"] == "B1-5K")
    assert k5["Y"] == 1.5 and unit(view(resident), "B1-5K")["sound"]["verified"]


def test_17_sixth_report_flagged_and_shown_to_team(api):
    api.c.post("/demo/quake", json={"magnitude": 5.8, "lat": 40.65, "lng": 30.05})   # ekip paneli olayda açılır
    spam = api.new_device()
    outs = []
    for _ in range(6):
        outs.append(ext(spam, "B2", "sound_heard", *B2, floor=1).json())
        advance(seconds=20)
    assert [o["flagged"] for o in outs] == [False] * 5 + [True]
    team = api.login("ekip@ornek.test")
    flagged = api.c.get("/city-map", headers=team).json()["flagged_reports"]
    assert len(flagged) == 1 and flagged[0]["device_id"] == spam.id


def test_18_unregistered_building_two_devices(api):
    import uuid

    api.c.post("/demo/quake", json={"magnitude": 5.8, "lat": 40.65, "lng": 30.05})
    a, b = api.new_device(), api.new_device()
    for p in (a, b):
        r = p.post("/unregistered-reports", {"id": str(uuid.uuid4()), "kind": "total_collapse", "lat": 40.7700, "lng": 30.3700})
        assert r.status_code == 201, r.text
    team = api.login("ekip@ornek.test")
    items = api.c.get("/city-map", headers=team).json()["items"]
    unreg = [i for i in items if i["kind"] == "unregistered"]
    assert len(unreg) == 1 and "sakin sayısı bilinmiyor" in unreg[0]["note"]
    assert "doğrulanmış" in unreg[0]["note"]


def test_nearby_buildings_list(api):
    p = api.new_device()
    out = p.get("/nearby-buildings", params={"lat": B1[0], "lng": B1[1]}).json()
    assert out[0]["id"] == "B1" and out[0]["distance_m"] == 0
    assert {"B2", "B4"} <= {b["id"] for b in out}


# --- Kaynak uyarısı (E) ------------------------------------------------------------

def test_07_alert_decline_moves_to_next_helper(api):
    murat, hakan, can = api.claim("dev-B1-1K-1"), api.claim("dev-B2-1G-1"), api.claim("dev-B1-2G-1")
    for phone, pid in ((murat, "B1-1K-1"), (hakan, "B2-1G-1")):
        phone.sync(phone.report(pid, "safe"))
    start_b1(api)
    alerts = murat.get("/me/alerts").json()
    assert len(alerts) == 1 and alerts[0]["resource"] == "first_aid"
    target = alerts[0]["unit_id"]
    assert view(murat)["priority"][0]["unit_id"] == target     # aynı binadaki en yakın, en üst hane
    assert alerts[0]["seconds_left"] == 60
    assert hakan.get("/me/alerts").json()[0]["unit_id"] != target   # Hakan ikinci haneye
    r = murat.post(f"/alerts/{alerts[0]['id']}/respond", {"accept": False})
    assert r.json()["response"] == "declined"
    # Reddeden kişiye aynı hane tekrar sorulmaz; sıradaki kapsanmamış haneye yönlendirilir
    again = murat.get("/me/alerts").json()
    assert len(again) == 1 and again[0]["unit_id"] != target
    # Yeni güvende olan kaynak sahibi, kapsanmamış haneler arasında en öncelikliye gider
    can.sync(can.report("B1-2G-1", "safe"))
    v = view(murat)
    pending = {a["unit_id"] for a in v["assignments"] if a["state"] == "pending"}
    assert len(pending) == 3                                    # herkes tek haneye
    uncovered = [p["unit_id"] for p in v["priority"] if p["unit_id"] not in pending]
    can_unit = can.get("/me/alerts").json()[0]["unit_id"]
    order = [p["unit_id"] for p in v["priority"]]
    assert all(order.index(can_unit) < order.index(u) for u in uncovered if u != target)


def test_alert_timeout(api):
    murat = api.claim("dev-B1-1K-1")
    murat.sync(murat.report("B1-1K-1", "safe"))
    start_b1(api)
    a = murat.get("/me/alerts").json()[0]
    advance(seconds=61)
    assert murat.get("/me/alerts").json() == []
    r = murat.post(f"/alerts/{a['id']}/respond", {"accept": True})
    assert r.status_code == 409 and "Süre doldu" in r.json()["detail"]


def test_accepted_alert_shows_as_assignment(api):
    murat = api.claim("dev-B1-1K-1")
    murat.sync(murat.report("B1-1K-1", "safe"))
    start_b1(api)
    a = murat.get("/me/alerts").json()[0]
    murat.post(f"/alerts/{a['id']}/respond", {"accept": True})
    v = view(murat)
    assert {"unit_id": a["unit_id"], "resource": "first_aid", "state": "accepted",
            "helper": "bir komşu"} in v["assignments"]


# --- Ekip ve devir (1.6) -----------------------------------------------------------

def test_team_handover_summary_only_missing(api):
    start_b1(api)
    ahmet = api.claim("dev-B1-3K-1")
    ahmet.sync(ahmet.report("B1-3K-1", "needs_help"))
    team = api.login("ekip@ornek.test")
    r = api.c.post("/buildings/B1/handover/claim", headers=team)
    assert r.status_code == 200
    s = r.json()
    assert s["missing_people"] == 31
    top = s["rows"][0]
    assert top["unit"] == "3K" and top["risk"].startswith("YARDIM İSTEDİ")
    assert view(ahmet)["event"]["handed_over_at"] is not None


def test_resident_can_open_summary_admin_cannot_see_city_map(api):
    start_b1(api)
    assert api.claim("dev-B1-3K-1").get("/buildings/B1/handover").status_code == 200
    admin = api.login("yonetici@ornek.test")
    assert api.c.get("/city-map", headers=admin).status_code == 403


# --- WebSocket ---------------------------------------------------------------------

def test_websocket_pushes_state_after_reports(api):
    ahmet = api.claim("dev-B1-3K-1")
    with api.c.websocket_connect(f"/ws/buildings/B1?device_token={ahmet.token}") as ws:
        first = ws.receive_json()
        assert first["type"] == "state" and first["state"]["role"] == "resident"
        ahmet.sync(ahmet.report("B1-3K-1", "safe"))
        msg = ws.receive_json()
        assert msg["type"] == "state" and msg["reason"] == "reports"
        assert person(msg["state"], "B1-3K-1")["status"] == "safe"


def test_websocket_without_identity_is_refused(api):
    with api.c.websocket_connect("/ws/buildings/B1") as ws:
        assert ws.receive_json()["type"] == "forbidden"
