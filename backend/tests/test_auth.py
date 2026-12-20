"""Kimlik doğrulama ve yetkilendirme katmanı (app/auth, /v1/auth).

Her test boş bir SQLite dosyasına Alembic migration'larını uygular ve uygulamayı üzerine kurar.
"""

from __future__ import annotations

import re
from datetime import timedelta
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import passwords, tokens
from app.auth.deps import AuthContext
from app.auth.policy import ACCESS_RULES, Action, Relation, View, authorize
from app.auth.schemas import TEAM_FIELDS, team_view
from app.core.settings import InsecureSettings, Settings
from app.db.base import utcnow
from app.main import create_app
from app.models import (
    AccessLog,
    AgeGroup,
    Apartment,
    AuthSession,
    Building,
    Event,
    EventKind,
    EventStatus,
    Floor,
    Household,
    HouseholdMember,
    HouseholdRole,
    TriggerSource,
    User,
)

BACKEND = Path(__file__).resolve().parents[1]
SECRET = "test-anahtari-" + "x" * 40


def _migrate(url: str) -> None:
    cfg = Config(str(BACKEND / "alembic.ini"))
    cfg.cmd_opts = type("o", (), {"x": [f"db_url={url}"]})()
    command.upgrade(cfg, "head")


@pytest.fixture
def db_url(tmp_path) -> str:
    url = f"sqlite:///{(tmp_path / 'auth.db').as_posix()}"
    _migrate(url)
    return url


def _app(db_url: str, **kw):
    base = dict(db_url=db_url, secret_key=SECRET, demo_mode=False, env="test")
    return create_app(Settings(**(base | kw)))


@pytest.fixture
def client(db_url):
    with TestClient(_app(db_url)) as c:
        yield c


def _session(client) -> Session:
    return client.app.state.factory()


def _bearer(tok: dict) -> dict:
    return {"Authorization": f"Bearer {tok['access_token']}"}


def _register(client, email="yonetici@ornek.test", password="guvenli-sifre-1"):
    r = client.post("/v1/auth/register", json={"email": email, "password": password,
                                               "display_name": "Ayşe Yönetici"})
    assert r.status_code == 201, r.text
    return r.json()


# --- Sakin: şifresiz cihaz ---------------------------------------------------------

def test_device_registration_needs_no_personal_data(client):
    r = client.post("/v1/auth/device")
    assert r.status_code == 201
    tok = r.json()
    assert tok["user"]["role"] == "resident" and tok["user"]["email"] is None
    me = client.get("/v1/auth/me", headers=_bearer(tok))
    assert me.status_code == 200 and me.json()["id"] == tok["user"]["id"]


# --- Yönetici: e-posta + şifre -----------------------------------------------------

def test_manager_register_login_and_password_is_hashed(client):
    tok = _register(client, "Yonetici@Ornek.Test")
    assert tok["user"]["role"] == "building_manager"
    assert tok["user"]["email"] == "yonetici@ornek.test"          # küçük harfe çevrilir
    with _session(client) as s:
        stored = s.scalar(select(User.password_hash).where(User.email == "yonetici@ornek.test"))
    assert stored.startswith("scrypt$") and "guvenli-sifre-1" not in stored
    ok = client.post("/v1/auth/login", json={"email": "YONETICI@ornek.test",
                                             "password": "guvenli-sifre-1"})
    assert ok.status_code == 200
    bad = client.post("/v1/auth/login", json={"email": "yonetici@ornek.test", "password": "yanlis"})
    nobody = client.post("/v1/auth/login", json={"email": "yok@ornek.test", "password": "yanlis"})
    assert bad.status_code == nobody.status_code == 401
    assert bad.json() == nobody.json()                            # hesap varlığı sızmaz


def test_register_rejects_short_password_duplicate_email_and_role_field(client):
    assert client.post("/v1/auth/register", json={"email": "a@ornek.test",
                                                  "password": "kisa"}).status_code == 422
    _register(client, "a@ornek.test")
    assert client.post("/v1/auth/register", json={"email": "a@ornek.test",
                                                  "password": "baska-sifre-1"}).status_code == 409
    # Rol seçilemez: ekip hesabı bu yoldan açılamaz
    r = client.post("/v1/auth/register", json={"email": "ekip@ornek.test", "password": "x" * 10,
                                               "role": "rescue_team"})
    assert r.status_code == 422


def test_manager_signup_can_be_disabled(db_url):
    with TestClient(_app(db_url, manager_signup=False)) as c:
        r = c.post("/v1/auth/register", json={"email": "a@ornek.test", "password": "x" * 10})
        assert r.status_code == 403


def test_lockout_after_repeated_failures(client):
    _register(client)
    for _ in range(5):
        assert client.post("/v1/auth/login", json={"email": "yonetici@ornek.test",
                                                   "password": "yanlis-sifre"}).status_code == 401
    r = client.post("/v1/auth/login", json={"email": "yonetici@ornek.test",
                                            "password": "guvenli-sifre-1"})
    assert r.status_code == 429                                   # doğru şifre de kilitte


# --- Belirteçler ve oturumlar ------------------------------------------------------

def test_refresh_rotates_and_reuse_revokes_session(client):
    tok = _register(client)
    r1 = client.post("/v1/auth/refresh", json={"refresh_token": tok["refresh_token"]})
    assert r1.status_code == 200
    new = r1.json()
    assert new["refresh_token"] != tok["refresh_token"]
    # Eski belirteç yeniden kullanıldı → oturum kapanır, yenisi de geçersiz olur
    assert client.post("/v1/auth/refresh",
                       json={"refresh_token": tok["refresh_token"]}).status_code == 401
    assert client.post("/v1/auth/refresh",
                       json={"refresh_token": new["refresh_token"]}).status_code == 401
    assert client.get("/v1/auth/me", headers=_bearer(new)).status_code == 401


def test_logout_revokes_access_immediately(client):
    tok = _register(client)
    assert client.post("/v1/auth/logout", headers=_bearer(tok)).status_code == 204
    assert client.get("/v1/auth/me", headers=_bearer(tok)).status_code == 401
    assert client.post("/v1/auth/refresh",
                       json={"refresh_token": tok["refresh_token"]}).status_code == 401


def test_bad_tokens_are_rejected(client):
    tok = _register(client)
    assert client.get("/v1/auth/me").status_code == 401
    body = tok["access_token"].split(".")
    forged = f"{body[0]}.{body[1]}.{'A' * len(body[2])}"
    assert client.get("/v1/auth/me", headers={"Authorization": f"Bearer {forged}"}).status_code == 401
    expired, _ = tokens.make_access_token(SECRET, tok["user"]["id"], "building_manager",
                                          "yok", ttl_sec=-1)
    assert client.get("/v1/auth/me",
                      headers={"Authorization": f"Bearer {expired}"}).status_code == 401
    other_secret, _ = tokens.make_access_token("baska" * 10, tok["user"]["id"], "building_manager",
                                               "yok", ttl_sec=600)
    assert client.get("/v1/auth/me",
                      headers={"Authorization": f"Bearer {other_secret}"}).status_code == 401


def test_deactivated_user_loses_access(client):
    tok = _register(client)
    with _session(client) as s:
        s.get(User, tok["user"]["id"]).is_active = False
        s.commit()
    assert client.get("/v1/auth/me", headers=_bearer(tok)).status_code == 401


def test_refresh_token_stored_only_as_hash(client):
    tok = _register(client)
    with _session(client) as s:
        hashes = s.scalars(select(AuthSession.token_hash)).all()
    assert tok["refresh_token"] not in hashes
    assert tokens.hash_refresh_token(tok["refresh_token"]) in hashes


# --- Geliştirici girişi ve üretim ayarları -----------------------------------------

def test_dev_login_only_in_development_with_flag(db_url):
    for kw in ({"env": "test", "dev_auth": True}, {"env": "development", "dev_auth": False}):
        with TestClient(_app(db_url, **kw)) as c:
            assert c.post("/v1/auth/dev/login", json={"role": "rescue_team"}).status_code == 404
    with TestClient(_app(db_url, env="development", dev_auth=True)) as c:
        r = c.post("/v1/auth/dev/login", json={"role": "rescue_team"})
        assert r.status_code == 200 and r.json()["user"]["role"] == "rescue_team"


@pytest.mark.parametrize("kw, problem", [
    ({"secret_key": "kisa"}, "BK_SECRET_KEY"),
    ({"demo_mode": True}, "BK_DEMO"),
    ({"dev_auth": True}, "BK_DEV_AUTH"),
    ({"magic_link_mode": "console"}, "BK_MAGIC_LINK_MODE"),
    ({"cors_origins": ["*"]}, "BK_CORS_ORIGINS"),
])
def test_production_refuses_insecure_settings(db_url, kw, problem):
    safe = dict(db_url=db_url, secret_key=SECRET, demo_mode=False, env="production",
                magic_link_mode="smtp", cors_origins=["https://binakarti.example"])
    Settings(**safe).validate()
    with pytest.raises(InsecureSettings, match=problem):
        create_app(Settings(**(safe | kw)))


def test_production_from_env_defaults_demo_off(monkeypatch):
    import app.core.settings as settings_mod

    monkeypatch.setattr(settings_mod, "load_env", lambda: None)   # yerel .env karışmasın
    monkeypatch.setenv("BK_ENV", "production")
    monkeypatch.delenv("BK_DEMO", raising=False)
    assert Settings.from_env().demo_mode is False


# --- Kimliksiz erişim: kişisel veri dönen uç kalmasın ------------------------------

PUBLIC_GET = {"/health", "/docs", "/docs/oauth2-redirect", "/redoc", "/openapi.json"}


def test_no_get_endpoint_returns_data_without_auth(db_url):
    with TestClient(_app(db_url)) as c:
        checked = 0
        for route_path, ops in c.app.openapi()["paths"].items():
            if "get" not in ops or route_path in PUBLIC_GET:
                continue
            path = re.sub(r"\{[^}]+\}", "x", route_path)
            r = c.get(path, params={"lat": 41.0, "lng": 29.0})
            assert r.status_code in (401, 403, 404, 422), f"{route_path} → {r.status_code}"
            checked += 1
        assert checked >= 8


def test_demo_endpoints_absent_when_demo_off(client):
    assert client.post("/demo/reset").status_code == 404
    assert client.post("/demo/claim-device", json={}).status_code == 404


# --- Bina düzeyinde yetki ----------------------------------------------------------

def _user(s, role, email=None, subject=None) -> User:
    from app.models import AuthMethod, UserRole

    u = User(role=UserRole(role),
             auth_method=AuthMethod.PASSWORD if email else AuthMethod.DEVICE_KEY,
             email=email, auth_subject=subject,
             password_hash=passwords.hash_password("guvenli-sifre-1") if email else None)
    s.add(u)
    s.flush()
    return u


def _ctx(s, user) -> AuthContext:
    sess = AuthSession(user_id=user.id, kind="dev", token_hash="0" * 64,
                       expires_at=utcnow() + timedelta(days=1))
    sess.token_hash = tokens.hash_refresh_token(user.id)
    s.add(sess)
    s.flush()
    return AuthContext(user, sess)


@pytest.fixture
def world(db_url):
    """İki bina (A, B), A'nın yöneticisi, A'da oturan sakin, B'nin yöneticisi, bir ekip üyesi,
    binasız bir sakin."""
    from app.db.session import get_engine

    engine = get_engine(db_url)
    s = Session(engine)
    mgr_a = _user(s, "building_manager", "a@ornek.test")
    mgr_b = _user(s, "building_manager", "b@ornek.test")
    team = _user(s, "rescue_team", "ekip@ornek.test")
    res = _user(s, "resident", subject="cihaz-1")
    stranger = _user(s, "resident", subject="cihaz-2")
    bs = {}
    for key, mgr in (("A", mgr_a), ("B", mgr_b)):
        b = Building(name=key, province="İstanbul", district="Kadıköy", neighborhood="Moda",
                     street="Sk.", door_no=key, address_key=key, manager_user_id=mgr.id)
        s.add(b)
        s.flush()
        f = Floor(building_id=b.id, floor_number=1)
        s.add(f)
        s.flush()
        apt = Apartment(building_id=b.id, floor_id=f.id, apartment_number="1")
        s.add(apt)
        s.flush()
        bs[key] = (b, apt)
    hh = Household(apartment_id=bs["A"][1].id)
    s.add(hh)
    s.flush()
    s.add(HouseholdMember(household_id=hh.id, user_id=res.id, role=HouseholdRole.MANAGER,
                          age_group=AgeGroup.ADULT))
    s.flush()
    ns = type("W", (), {})()
    ns.s, ns.A, ns.B, ns.hh = s, bs["A"][0], bs["B"][0], hh
    ns.mgr_a, ns.mgr_b, ns.team, ns.res, ns.stranger = (
        _ctx(s, mgr_a), _ctx(s, mgr_b), _ctx(s, team), _ctx(s, res), _ctx(s, stranger))
    yield ns
    s.close()
    engine.dispose()


def _allowed(w, ctx, building, action) -> View | None:
    try:
        with w.s.begin_nested():
            return authorize(w.s, ctx, building.id, action, utcnow()).view
    except HTTPException as e:
        assert e.status_code == 403
        return None


def _start_event(w, building):
    ev = Event(building_id=building.id, kind=EventKind.EARTHQUAKE,
               trigger_source=TriggerSource.MANUAL, started_at=utcnow())
    w.s.add(ev)
    w.s.flush()
    return ev


def test_manager_scope(world):
    w = world
    assert _allowed(w, w.mgr_a, w.A, Action.BUILDING_EDIT) == View.FULL_ADMIN
    assert _allowed(w, w.mgr_a, w.B, Action.BUILDING_EDIT) is None
    assert _allowed(w, w.mgr_b, w.A, Action.JOIN_CODES_MANAGE) is None
    # Yönetici, kendi binasında bile durum ekranında kişi görmez: yalnızca kayıt durumu
    assert _allowed(w, w.mgr_a, w.A, Action.STATUS_VIEW) == View.REGISTRATION_ONLY
    assert _allowed(w, w.mgr_a, w.A, Action.TEAM_SUMMARY_VIEW) is None


def test_resident_scope(world):
    w = world
    assert _allowed(w, w.res, w.A, Action.BUILDING_VIEW) == View.REGISTRATION_ONLY
    assert _allowed(w, w.res, w.A, Action.STATUS_VIEW) == View.RESIDENT
    assert _allowed(w, w.res, w.A, Action.BUILDING_EDIT) is None
    assert _allowed(w, w.res, w.B, Action.STATUS_VIEW) is None
    assert _allowed(w, w.stranger, w.A, Action.BUILDING_VIEW) is None
    # Yoklama ve komşu beyanı yalnızca aktif olayda
    assert _allowed(w, w.res, w.A, Action.CHECKIN_SUBMIT) is None
    _start_event(w, w.A)
    assert _allowed(w, w.res, w.A, Action.CHECKIN_SUBMIT) == View.RESIDENT
    assert _allowed(w, w.res, w.A, Action.NEIGHBOR_STATEMENT) == View.RESIDENT
    assert _allowed(w, w.res, w.A, Action.TEAM_SUMMARY_VIEW) is None


def test_team_only_during_active_event_and_logged(world):
    w = world
    assert _allowed(w, w.team, w.A, Action.TEAM_SUMMARY_VIEW) is None
    assert _allowed(w, w.team, w.A, Action.BUILDING_VIEW) is None
    ev = _start_event(w, w.A)
    assert _allowed(w, w.team, w.A, Action.TEAM_SUMMARY_VIEW) == View.TEAM
    assert _allowed(w, w.team, w.A, Action.STATUS_VIEW) == View.TEAM
    assert _allowed(w, w.team, w.A, Action.BUILDING_EDIT) is None
    assert _allowed(w, w.team, w.B, Action.TEAM_SUMMARY_VIEW) is None   # B'de olay yok
    logs = w.s.scalars(select(AccessLog.action).where(AccessLog.user_id == w.team.user.id)).all()
    assert sorted(logs) == ["status.view", "team.summary"]
    ev.status, ev.closed_at = EventStatus.CLOSED, utcnow()
    w.s.flush()
    assert _allowed(w, w.team, w.A, Action.TEAM_SUMMARY_VIEW) is None   # olay kapanınca kapanır


def test_unknown_building_is_404(world):
    with pytest.raises(HTTPException) as e:
        authorize(world.s, world.mgr_a, "yok", Action.BUILDING_VIEW, utcnow())
    assert e.value.status_code == 404


def test_household_manager_rules(world):
    from app.auth.policy import require_household_manager, require_household_member

    w = world
    assert require_household_manager(w.s, w.res, w.hh.id).role == HouseholdRole.MANAGER
    for ctx in (w.mgr_a, w.team, w.stranger):   # bina yöneticisi ve ekip hane verisine giremez
        with pytest.raises(HTTPException):
            require_household_member(w.s, ctx, w.hh.id)


def test_every_action_has_a_rule_and_team_view_is_redacted():
    assert set(ACCESS_RULES) == set(Action)
    for rule in ACCESS_RULES.values():
        if Relation.RESCUE_TEAM in rule.allowed:
            assert rule.allowed[Relation.RESCUE_TEAM] == View.TEAM
            assert Relation.RESCUE_TEAM in rule.needs_active_event
            assert Relation.RESCUE_TEAM in rule.logged


# --- Ekip görünümü süzgeci ---------------------------------------------------------

def test_team_view_drops_name_phone_and_health_details():
    row = {
        "floor_number": 3, "apartment_number": "12", "facade": "north", "age_group": "elderly",
        "status": "no_response", "needs_assistance": True,
        # Bunlar ekibe gitmemeli:
        "display_name": "Ahmet Yılmaz", "name": "Ahmet", "phone": "+90 555 000 00 00",
        "contact_info": "ahmet@ornek.test", "health_needs": ["oxygen", "bedridden"],
        "user_id": "u-1", "email": "x@ornek.test",
    }
    out = team_view([row])[0]
    assert set(out) == TEAM_FIELDS
    flat = repr(out)
    for secret in ("Ahmet", "555", "@", "oxygen", "bedridden", "u-1"):
        assert secret not in flat
    assert out["needs_assistance"] is True and out["status"] == "no_response"


def test_team_fields_are_an_explicit_allowlist():
    forbidden = {"name", "display_name", "phone", "contact_info", "email", "health_needs",
                 "user_id", "member_id", "note"}
    assert not (TEAM_FIELDS & forbidden)


# --- Parola yardımcıları -----------------------------------------------------------

def test_password_hash_roundtrip_and_policy():
    h = passwords.hash_password("dogru-sifre-123")
    assert passwords.verify_password("dogru-sifre-123", h)
    assert not passwords.verify_password("yanlis", h)
    assert h != passwords.hash_password("dogru-sifre-123")       # her seferinde farklı tuz
    with pytest.raises(passwords.WeakPassword):
        passwords.hash_password("1234567")
    assert not passwords.verify_password("x", "bozuk$veri")
