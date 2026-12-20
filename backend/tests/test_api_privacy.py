"""Değişiklik notu 2, bölüm 7: rol bazlı görünürlük, sağlık onayı, silme, anonimleştirme,
tekrar eden bildirim, devir özeti, 6 aylık kontrol. Test 12 (aynı testler hem SQLite hem
Postgres ile) conftest'teki 'api' fikstürüyle sağlanır: TEST_DATABASE_URL verilirse bu dosyadaki
bütün testler ikinci kez Postgres ile çalışır."""

from __future__ import annotations

from datetime import timedelta

from sqlalchemy import func, select

from app.core import clock
from app.models import tables as t
from app.core.jobs import anonymize

from conftest import advance

SEED_NAMES = {"Ahmet", "Selin", "Burak", "Aslı", "Murat", "Leyla", "Serkan", "Ayten", "Hasan"}


def start_event(api, drill: bool = False) -> dict:
    admin = api.login("yonetici@ornek.test")
    r = api.c.post("/buildings/B1/events", json={"drill": drill}, headers=admin)
    assert r.status_code == 201, r.text
    return admin


def walk(obj, key=None):
    """JSON içindeki bütün (anahtar, değer) çiftleri."""
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield k, v
            yield from walk(v, k)
    elif isinstance(obj, list):
        for v in obj:
            yield from walk(v, key)


def strings(obj) -> str:
    return " ".join(v for _, v in walk(obj) if isinstance(v, str))


def units(state: dict) -> dict:
    return {u["id"]: u for f in state["floors"] for u in f["units"]}


def db(api):
    return api.c.app.state.factory()


# 1 -----------------------------------------------------------------------------------

def test_01_neighbor_during_event_gets_no_display_name(api):
    start_event(api)
    burak = api.claim("dev-B1-5K-1")
    ahmet = api.claim("dev-B1-3K-1")
    ahmet.sync(ahmet.report("B1-3K-1", "safe"))          # isim kaynak satırına da sızmamalı
    st = burak.state().json()
    others = [u for uid, u in units(st).items() if uid != "B1-5K"]
    assert all(k != "display_name" for k, _ in walk(others))
    assert not (SEED_NAMES - {"Burak", "Aslı"}) & set(strings(others).replace(",", " ").split())
    # Komşu yaş grubunu görür: "3. kat kuzey · 2 yetişkin, 1 bebek"
    assert units(st)["B1-3K"]["people_summary"] == "2 yetişkin, 1 bebek"
    assert units(st)["B1-6K"]["needs"] == ["tekerlekli sandalye"]


# 2 -----------------------------------------------------------------------------------

def test_02_same_household_sees_names(api):
    selin = api.claim("dev-B1-3K-2")
    own = units(selin.state().json())["B1-3K"]
    labels = {p["id"]: p.get("label") for p in own["persons"]}
    assert labels["B1-3K-1"] == "Ahmet" and labels["B1-3K-2"] == "Selin"
    assert labels["B1-3K-3"] == "Bebek"                  # isimsiz: otomatik etiket
    assert own["persons"][0]["display_name"] == "Ahmet"


# 3 -----------------------------------------------------------------------------------

def test_03_no_event_neighbor_gets_only_registration_status(api):
    st = api.claim("dev-B1-5K-1").state().json()
    assert st["event"] is None and st["rooms_visible"] is False and st["priority"] == []
    for uid, u in units(st).items():
        if uid == "B1-5K":
            continue
        assert u["detail"] is False
        assert set(u) == {"id", "label", "floor", "facade", "title", "registered", "plan_completed", "detail"}
    assert "Yatak odası" not in strings({k: v for k, v in units(st).items() if k != "B1-5K"})


# 4 -----------------------------------------------------------------------------------

def test_04_admin_never_gets_rooms(api):
    admin = api.login("yonetici@ornek.test")
    for phase in ("before", "during"):
        if phase == "during":
            api.c.post("/buildings/B1/events", json={"drill": False}, headers=admin)
        st = api.c.get("/buildings/B1/state", headers=admin).json()
        assert st["role"] == "admin" and st["detail"] is False
        assert all(set(u) == {"id", "label", "floor", "facade", "title", "registered", "plan_completed"}
                   for u in st["units"])
        assert "Yatak" not in strings(st) and "persons" not in strings(list(st))
        assert api.c.get("/buildings/B1/handover", headers=admin).status_code == 403
        units_r = api.c.get("/buildings/B1/units", headers=admin).json()
        assert "Yatak" not in strings(units_r) and "room" not in str(list(units_r["units"][0]))


# 5 -----------------------------------------------------------------------------------

def test_05_health_need_requires_consent_pet_does_not(api):
    emre = api.claim("dev-B1-6G-1")                       # 6G: Emre, Seda; onay yok
    r = emre.post("/persons/B1-6G-1/needs", {"needs": ["bedridden"]})
    assert r.status_code == 422 and "açık onay" in r.json()["detail"]
    r = emre.post("/persons/B1-6G-1/needs", {"needs": ["pet"]})
    assert r.status_code == 200 and r.json()["needs"] == ["pet"]
    # Onaydan sonra sağlık bilgisi kaydedilir
    assert emre.post("/me/health-consent", {"consent": True}).status_code == 200
    r = emre.post("/persons/B1-6G-1/needs", {"needs": ["pet", "wheelchair"]})
    assert r.status_code == 200 and r.json()["needs"] == ["pet", "wheelchair"]


def test_05b_household_member_consents_for_phoneless_person(api):
    leyla = api.claim("dev-B1-4G-1")                      # 4G: telefonsuz yatalak yaşlı (B1-4G-2)
    other = api.claim("dev-B1-5K-1")
    assert other.post("/me/health-consent", {"consent": True, "person_id": "B1-4G-2"}).status_code == 403
    assert leyla.post("/me/health-consent", {"consent": True, "person_id": "B1-4G-2"}).status_code == 200
    assert other.post("/persons/B1-4G-2/needs", {"needs": ["pet"]}).status_code == 403


# 6 -----------------------------------------------------------------------------------

def test_06_withdrawing_consent_deletes_health_records(api):
    leyla = api.claim("dev-B1-4G-1")
    assert leyla.post("/persons/B1-4G-2/needs", {"needs": ["bedridden", "pet"]}).status_code == 200
    r = leyla.post("/me/health-consent", {"consent": False, "person_id": "B1-4G-2"})
    assert r.status_code == 200 and r.json()["health_consent_at"] is None
    assert r.json()["needs"] == ["pet"]                   # evcil hayvan sağlık bilgisi değil
    with db(api) as s:
        assert s.scalars(select(t.PersonNeed.need).where(t.PersonNeed.person_id == "B1-4G-2")).all() == ["pet"]


# 7 -----------------------------------------------------------------------------------

def test_07_delete_me_anonymizes_reports_and_keeps_statuses(api):
    start_event(api)
    burak, asli = api.claim("dev-B1-5K-1"), api.claim("dev-B1-5K-2")
    burak.sync(burak.report("B1-5K-1", "needs_help"))
    advance(seconds=10)
    asli.sync(asli.report("B1-5K-1", "safe"))             # Burak hakkında başkasının bildirimi
    burak.sync(burak.report("B1-3K-1", "safe"))           # Burak'ın başkası hakkındaki bildirimi
    with db(api) as s:
        mine = s.scalars(select(t.Report.id).where(
            (t.Report.subject_person_id == "B1-5K-1") | (t.Report.reporter_device_id == "dev-B1-5K-1"))).all()
    assert len(mine) == 3

    r = burak.delete("/me")
    assert r.status_code == 200 and r.json()["reports_anonymized"] == 3
    with db(api) as s:
        rows = s.scalars(select(t.Report).where(t.Report.id.in_(mine))).all()
        assert all(x.subject_person_id is None and x.reporter_device_id is None for x in rows)
        assert all(x.anonymized_at is not None for x in rows)
        assert sorted(x.status for x in rows) == ["needs_help", "safe", "safe"]   # durumlar korunur
        assert s.get(t.Person, "B1-5K-1") is None and s.get(t.Device, "dev-B1-5K-1") is None
        assert s.get(t.Unit, "B1-5K").responsible_person_id == "B1-5K-2"
    assert burak.get("/me").status_code == 401            # cihaz silindi


def test_07b_anonymize_job_after_90_days(api):
    admin = start_event(api)
    ahmet = api.claim("dev-B1-3K-1")
    ahmet.sync(ahmet.report("B1-3K-1", "safe"))
    api.c.post("/buildings/B1/events/close", headers=admin)
    with db(api) as s:
        assert anonymize(s, clock.now() + timedelta(days=89)) == 0
        assert anonymize(s, clock.now() + timedelta(days=90)) == 1
        s.commit()
        row = s.scalar(select(t.Report))
        assert row.subject_person_id is None and row.status == "safe"


# 8 -----------------------------------------------------------------------------------

def test_08_same_report_id_twice_is_duplicate_and_state_unchanged(api):
    start_event(api)
    ahmet = api.claim("dev-B1-3K-1")
    rep = ahmet.report("B1-3K-1", "safe")
    assert ahmet.sync(rep).json()["results"] == [{"id": rep["id"], "result": "accepted"}]
    before = ahmet.state().json()
    advance(seconds=30)
    # Aynı id, farklı içerikle (yeniden imzalı) gelse bile yok sayılır
    again = ahmet.report("B1-3K-1", "needs_help", rid=rep["id"])
    assert ahmet.sync(again).json()["results"] == [{"id": rep["id"], "result": "duplicate"}]
    after = ahmet.state().json()
    assert units(after)["B1-3K"] == units(before)["B1-3K"]
    with db(api) as s:
        assert s.scalar(select(func.count()).select_from(t.Report)) == 1
    # Aynı paket içinde iki kez gelen id de bir kez yazılır
    twin = ahmet.report("B1-3K-2", "safe")
    assert [x["result"] for x in ahmet.sync(twin, twin).json()["results"]] == ["accepted", "duplicate"]


# 9 -----------------------------------------------------------------------------------

def test_09_handover_403_without_event_200_with_and_logged(api):
    ahmet = api.claim("dev-B1-3K-1")
    assert ahmet.get("/buildings/B1/handover").status_code == 403
    start_event(api)
    with db(api) as s:
        before = s.scalar(select(func.count()).select_from(t.AccessLog))
    r = ahmet.get("/buildings/B1/handover")
    assert r.status_code == 200
    with db(api) as s:
        logs = s.scalars(select(t.AccessLog)).all()
        assert len(logs) == before + 1
        assert (logs[-1].action, logs[-1].device_id, logs[-1].building_id) == ("view_handover", "dev-B1-3K-1", "B1")
    assert r.json()["disclaimer"]["text"].startswith("Bu bilgi sakinlerin beyanıdır · son güncelleme: ")


# 10 ----------------------------------------------------------------------------------

def test_10_handover_lists_only_no_news_and_needs_help(api):
    start_event(api)
    ahmet, selin, leyla = api.claim("dev-B1-3K-1"), api.claim("dev-B1-3K-2"), api.claim("dev-B1-4G-1")
    ahmet.sync(ahmet.report("B1-3K-1", "safe"), ahmet.report("B1-3K-3", "safe", "safe"))
    selin.sync(selin.report("B1-3K-2", "safe"))
    leyla.sync(leyla.report("B1-4G-1", "needs_help"))
    api.claim("dev-B1-5K-1").sync(api.claim("dev-B1-5K-1").report("B1-6G-1", "safe"))   # muhtemelen güvende
    out = ahmet.get("/buildings/B1/handover").json()
    assert {r["status"] for r in out["rows"]} <= {"no_news", "needs_help"}
    assert all(r["unit"] != "3K" for r in out["rows"])    # hepsi güvende
    assert out["rows"][0]["unit"] == "4G" and out["rows"][0]["status"] == "needs_help"
    assert set(out["rows"][0]) == {"floor", "unit", "facade", "room", "people", "status", "risk"}
    assert "Leyla" not in strings(out)


# 11 ----------------------------------------------------------------------------------

def test_11_confirm_sets_next_check_182_days_later(api):
    ahmet = api.claim("dev-B1-3K-1")
    r = ahmet.post("/households/B1-3K/confirm")
    assert r.status_code == 200
    with db(api) as s:
        u = s.get(t.Unit, "B1-3K")
        assert u.next_check_at - u.last_confirmed_at == timedelta(days=182)
        assert u.last_confirmed_at == clock.now()
    assert api.claim("dev-B1-5K-1").post("/households/B1-3K/confirm").status_code == 403


# Diğer kurallar ----------------------------------------------------------------------

def test_team_panel_only_during_event_and_logged(api):
    team = api.login("ekip@ornek.test")
    assert api.c.get("/team/buildings/B1", headers=team).status_code == 403
    assert api.c.get("/city-map", headers=team).status_code == 403
    start_event(api)
    r = api.c.get("/team/buildings/B1", headers=team)
    assert r.status_code == 200 and r.json()["role"] == "team"
    assert all(k != "display_name" for k, _ in walk(r.json()))
    with db(api) as s:
        assert s.scalar(select(t.AccessLog.action).where(t.AccessLog.team_user_id == "acc-team-1")) == "view_team_panel"


def test_state_since_returns_unchanged_until_something_changes(api):
    ahmet = api.claim("dev-B1-3K-1")
    st = ahmet.state().json()
    since = st["updated_at"]
    assert ahmet.state(since=since).json()["changed"] is False
    advance(seconds=5)
    ahmet.sync(ahmet.report("B1-3K-1", "safe"))
    nxt = ahmet.state(since=since).json()
    assert nxt["changed"] is True and nxt["updated_at"] > since


def test_neighbor_state_has_disclaimer(api):
    st = api.claim("dev-B1-5K-1").state().json()
    assert st["disclaimer"]["text"] == "Bu bilgi sakinlerin beyanıdır · son güncelleme: 20.11.2026"


def test_event_close_hides_rooms_again(api):
    admin = start_event(api)
    burak = api.claim("dev-B1-5K-1")
    assert units(burak.state().json())["B1-3K"]["detail"] is True
    api.c.post("/buildings/B1/events/close", headers=admin)
    assert units(burak.state().json())["B1-3K"]["detail"] is False


def test_websocket_neighbor_push_follows_role_rules(api):
    burak = api.claim("dev-B1-5K-1")
    with api.c.websocket_connect(f"/ws/buildings/B1?device_token={burak.token}") as ws:
        first = ws.receive_json()["state"]
        assert units(first)["B1-3K"]["detail"] is False
        start_event(api)
        pushed = ws.receive_json()
        assert pushed["reason"] == "event_started"
        k3 = units(pushed["state"])["B1-3K"]
        assert k3["detail"] is True and all(k != "display_name" for k, _ in walk(k3))


def test_no_ai_and_no_identity_numbers_in_schema(api):
    """Az veri: isim, kimlik numarası, telefon numarası ve rehber istenmez."""
    cols = {c.name for tbl in t.Base.metadata.tables.values() for c in tbl.columns}
    assert not cols & {"tc_no", "national_id", "phone_number", "phone", "contacts"}
