"""Yeni veri modeli ve ilk migration: tablolar Alembic ile kurulur, kurallar veritabanında tutar.

Her test boş bir SQLite dosyasına `alembic upgrade head` uygular (create_all değil), böylece
migration'ın kendisi de sınanır.
"""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import func, inspect, select
from sqlalchemy.exc import IntegrityError, StatementError
from sqlalchemy.orm import Session

from app.db.base import utcnow
from app.db.join_codes import hash_join_code, verify_join_code
from app.db.session import get_engine
from app.models import (
    ActiveLocation,
    Address,
    AddressKind,
    AgeGroup,
    Apartment,
    AuthMethod,
    Building,
    CheckIn,
    Consent,
    ConsentKind,
    Event,
    EventKind,
    EventStatus,
    Floor,
    Household,
    HouseholdMember,
    HouseholdRole,
    LocationMode,
    ReportedStatus,
    ReporterRole,
    TriggerSource,
    User,
    UserRole,
)

BACKEND = Path(__file__).resolve().parents[1]
SECRET = "test-gizli-anahtar"


def _cfg(url: str) -> Config:
    cfg = Config(str(BACKEND / "alembic.ini"))
    cfg.cmd_opts = type("o", (), {"x": [f"db_url={url}"]})()
    return cfg


@pytest.fixture
def db(tmp_path):
    url = f"sqlite:///{(tmp_path / 'schema.db').as_posix()}"
    command.upgrade(_cfg(url), "head")
    engine = get_engine(url)
    with Session(engine) as s:
        yield s
    engine.dispose()


def _manager(s: Session, email="yonetici@ornek.test") -> User:
    u = User(role=UserRole.BUILDING_MANAGER, auth_method=AuthMethod.EMAIL_LINK, email=email)
    s.add(u)
    s.flush()
    return u


def _resident(s: Session, subject: str) -> User:
    u = User(role=UserRole.RESIDENT, auth_method=AuthMethod.DEVICE_KEY, auth_subject=subject)
    s.add(u)
    s.flush()
    return u


def _building(s: Session, manager: User, name="Örnek Apt.") -> Building:
    b = Building(name=name, province="İstanbul", district="Kadıköy", neighborhood="Moda",
                 street="Örnek Sk.", door_no="1", address_key=f"ornek|{name}",
                 latitude=40.98, longitude=29.03, manager_user_id=manager.id, is_synthetic=True)
    s.add(b)
    s.flush()
    return b


def _floor(s: Session, b: Building, n: int, label: str | None = None) -> Floor:
    f = Floor(building_id=b.id, floor_number=n, label=label)
    s.add(f)
    s.flush()
    return f


def _apartment(s: Session, f: Floor, number: str, position: int | None = None) -> Apartment:
    a = Apartment(building_id=f.building_id, floor_id=f.id, apartment_number=number,
                  position=position)
    s.add(a)
    s.flush()
    return a


def _fails(s: Session, fn) -> None:
    with pytest.raises((IntegrityError, StatementError)):
        with s.begin_nested():
            fn()
            s.flush()


# --- Migration ---------------------------------------------------------------------

def test_migration_creates_all_tables_and_downgrades(tmp_path):
    url = f"sqlite:///{(tmp_path / 'm.db').as_posix()}"
    cfg = _cfg(url)
    command.upgrade(cfg, "head")
    engine = get_engine(url)
    tables = set(inspect(engine).get_table_names())
    assert {"users", "buildings", "floors", "apartments", "households", "household_members",
            "addresses", "active_locations", "consents", "events", "check_ins"} <= tables
    assert not any(t.startswith("proto_") for t in tables)   # eski tablolar Alembic'te değil
    engine.dispose()
    command.downgrade(cfg, "base")
    engine = get_engine(url)
    assert set(inspect(engine).get_table_names()) == {"alembic_version"}
    engine.dispose()


# --- Bina, kat, daire --------------------------------------------------------------

def test_floors_can_have_different_apartment_counts(db):
    b = _building(db, _manager(db))
    ground, first, second = _floor(db, b, 0, "Zemin"), _floor(db, b, 1), _floor(db, b, 2)
    _apartment(db, ground, "1")
    for i, n in enumerate(["2", "3", "4"], start=1):
        _apartment(db, first, n, i)
    for i, n in enumerate(["5", "6"], start=1):
        _apartment(db, second, n, i)
    counts = dict(db.execute(select(Floor.floor_number, func.count(Apartment.id))
                             .join(Apartment, Apartment.floor_id == Floor.id)
                             .group_by(Floor.floor_number)).all())
    assert counts == {0: 1, 1: 3, 2: 2}


def test_apartment_and_floor_uniqueness(db):
    b = _building(db, _manager(db))
    f = _floor(db, b, 1)
    _apartment(db, f, "7", 1)
    _fails(db, lambda: _floor(db, b, 1))                 # aynı kat iki kez
    _fails(db, lambda: _apartment(db, f, "7"))           # aynı daire no
    _fails(db, lambda: _apartment(db, f, "8", 1))        # aynı sıra
    other = _building(db, _manager(db, "diger@ornek.test"), "Diğer Apt.")
    _apartment(db, _floor(db, other, 1), "7")            # başka binada aynı numara serbest


def test_apartment_cannot_use_floor_of_another_building(db):
    m = _manager(db)
    a, b = _building(db, m, "A"), _building(db, m, "B")
    fb = _floor(db, b, 1)
    _fails(db, lambda: db.add(Apartment(building_id=a.id, floor_id=fb.id, apartment_number="1")))


def test_floor_number_range_and_coords(db):
    b = _building(db, _manager(db))
    _fails(db, lambda: _floor(db, b, -11))
    b.latitude = 95
    _fails(db, lambda: None)


def test_join_code_is_stored_only_as_hash(db):
    b = _building(db, _manager(db))
    apt = _apartment(db, _floor(db, b, 1), "3")
    code = "ABCD-EF23"
    apt.join_code_hash = hash_join_code(code, SECRET)
    apt.join_code_created_at = utcnow()
    db.flush()
    stored = db.scalar(select(Apartment.join_code_hash).where(Apartment.id == apt.id))
    assert code not in stored and "ABCDEF23" not in stored and len(stored) == 64
    assert verify_join_code("abcd ef23", stored, SECRET)          # yazım farkı önemsiz
    assert not verify_join_code("ABCD-EF24", stored, SECRET)
    assert not verify_join_code(code, stored, "baska-anahtar")
    _fails(db, lambda: setattr(apt, "join_code_hash", "kisa"))    # özet uzunluğu denetlenir


# --- Hane ve hane üyesi ------------------------------------------------------------

def _household(db) -> tuple[Household, HouseholdMember]:
    b = _building(db, _manager(db))
    apt = _apartment(db, _floor(db, b, 1), "3")
    hh = Household(apartment_id=apt.id)
    db.add(hh)
    db.flush()
    mgr = HouseholdMember(household_id=hh.id, user_id=_resident(db, "cihaz-1").id,
                          role=HouseholdRole.MANAGER, age_group=AgeGroup.ADULT)
    db.add(mgr)
    db.flush()
    return hh, mgr


def test_dependent_member_needs_no_account(db):
    hh, mgr = _household(db)
    baby = HouseholdMember(household_id=hh.id, role=HouseholdRole.DEPENDENT,
                           age_group=AgeGroup.BABY, has_phone=False, managed_by_member_id=mgr.id)
    db.add(baby)
    db.flush()
    assert baby.user_id is None
    # Kendi hesabı olan üye (member/manager) hesapsız olamaz
    _fails(db, lambda: db.add(HouseholdMember(household_id=hh.id, role=HouseholdRole.MEMBER,
                                              age_group=AgeGroup.ADULT)))


def test_same_account_once_per_household(db):
    hh, mgr = _household(db)
    _fails(db, lambda: db.add(HouseholdMember(household_id=hh.id, user_id=mgr.user_id,
                                              role=HouseholdRole.MEMBER,
                                              age_group=AgeGroup.ADULT)))


def test_enum_values_are_enforced(db):
    hh, _ = _household(db)
    _fails(db, lambda: db.add(HouseholdMember(household_id=hh.id, role="cocuk",
                                              age_group=AgeGroup.CHILD)))


# --- Adres ve aktif konum ----------------------------------------------------------

def test_extra_address_does_not_make_resident(db):
    hh, mgr = _household(db)
    other = _building(db, _manager(db, "x@ornek.test"), "İş yeri")
    user_id = mgr.user_id
    db.add(Address(user_id=user_id, label="İş", kind=AddressKind.WORK, building_id=other.id,
                   address_text="Örnek Cd. 5"))
    db.flush()
    memberships = db.scalars(select(HouseholdMember.household_id)
                             .where(HouseholdMember.user_id == user_id)).all()
    assert memberships == [hh.id]


def test_active_location_is_separate_and_consistent(db):
    hh, mgr = _household(db)
    addr = Address(user_id=mgr.user_id, label="Aile evi", kind=AddressKind.FAMILY,
                   address_text="Örnek Sk. 9")
    db.add(addr)
    db.flush()
    now = utcnow()
    loc = ActiveLocation(user_id=mgr.user_id, mode=LocationMode.SAVED_ADDRESS,
                         address_id=addr.id, selected_at=now, valid_until=now + timedelta(hours=8))
    db.add(loc)
    db.flush()
    # "home" seçimi hane göstermeli; adres ile hane aynı anda seçilemez
    _fails(db, lambda: setattr(loc, "mode", LocationMode.HOME))
    _fails(db, lambda: setattr(loc, "household_id", hh.id))


# --- Onay --------------------------------------------------------------------------

def test_consent_has_exactly_one_subject_and_dependent_consent_by_manager(db):
    hh, mgr = _household(db)
    baby = HouseholdMember(household_id=hh.id, role=HouseholdRole.DEPENDENT,
                           age_group=AgeGroup.BABY, has_phone=False, managed_by_member_id=mgr.id)
    db.add(baby)
    db.flush()
    now = utcnow()
    db.add(Consent(kind=ConsentKind.HEALTH_DATA, subject_member_id=baby.id,
                   granted_by_user_id=mgr.user_id, policy_version="2026-12", granted_at=now))
    db.flush()
    _fails(db, lambda: db.add(Consent(kind=ConsentKind.LOCATION, subject_user_id=mgr.user_id,
                                      subject_member_id=baby.id, policy_version="2026-12",
                                      granted_at=now)))
    _fails(db, lambda: db.add(Consent(kind=ConsentKind.LOCATION, policy_version="2026-12",
                                      granted_at=now)))


# --- Olay ve yoklama ---------------------------------------------------------------

def _event(db, b: Building, **kw) -> Event:
    ev = Event(building_id=b.id, kind=kw.get("kind", EventKind.DRILL),
               trigger_source=kw.get("source", TriggerSource.MANUAL),
               is_simulated=kw.get("simulated", False), started_at=utcnow())
    db.add(ev)
    db.flush()
    return ev


def test_one_active_event_per_building_and_closing_rules(db):
    b = _building(db, _manager(db))
    ev = _event(db, b)
    _fails(db, lambda: _event(db, b))
    _fails(db, lambda: setattr(ev, "status", EventStatus.CLOSED))   # closed_at olmadan kapanmaz
    ev.status, ev.closed_at = EventStatus.CLOSED, utcnow()
    db.flush()
    _event(db, b)                                                    # kapanınca yenisi açılır


def test_simulated_official_trigger_must_be_flagged(db):
    b = _building(db, _manager(db))
    _fails(db, lambda: _event(db, b, kind=EventKind.EARTHQUAKE,
                              source=TriggerSource.SIMULATED_OFFICIAL, simulated=False))
    ev = _event(db, b, kind=EventKind.EARTHQUAKE, source=TriggerSource.SIMULATED_OFFICIAL,
                simulated=True)
    assert ev.is_simulated


def test_neighbor_statement_is_probably_safe_not_safe(db):
    hh, mgr = _household(db)
    b = db.get(Building, db.get(Apartment, hh.apartment_id).building_id)
    ev = _event(db, b, kind=EventKind.EARTHQUAKE)
    neighbor = _resident(db, "cihaz-komsu")
    now = utcnow()

    def checkin(i, role, status, reporter):
        db.add(CheckIn(id=f"00000000-0000-4000-8000-00000000000{i}", event_id=ev.id,
                       subject_member_id=mgr.id, reporter_user_id=reporter, reporter_role=role,
                       reported_status=status, reported_at=now, received_at=now))

    checkin(1, ReporterRole.SELF, ReportedStatus.SAFE, mgr.user_id)
    checkin(2, ReporterRole.NEIGHBOR, ReportedStatus.PROBABLY_SAFE, neighbor.id)
    db.flush()
    _fails(db, lambda: checkin(3, ReporterRole.NEIGHBOR, ReportedStatus.SAFE, neighbor.id))
    _fails(db, lambda: checkin(4, ReporterRole.OUTSIDE, ReportedStatus.NOT_IN_BUILDING, None))
    rows = db.execute(select(CheckIn.reporter_role, CheckIn.reported_status)
                      .order_by(CheckIn.id)).all()
    assert rows == [(ReporterRole.SELF, ReportedStatus.SAFE),
                    (ReporterRole.NEIGHBOR, ReportedStatus.PROBABLY_SAFE)]


def test_no_response_is_not_a_stored_status():
    assert "no_response" not in {s.value for s in ReportedStatus}


def test_timestamps_are_utc_and_required(db):
    m = _manager(db)
    assert m.created_at.tzinfo is not None and m.created_at.utcoffset() == timedelta(0)
    db.expire_all()
    again = db.get(User, m.id)
    assert again.created_at.utcoffset() == timedelta(0)


def test_deleting_building_cascades_to_floors_apartments_households(db):
    hh, _ = _household(db)
    b_id = db.get(Apartment, hh.apartment_id).building_id
    db.delete(db.get(Building, b_id))
    db.flush()
    assert db.scalar(select(func.count()).select_from(Household)) == 0
    assert db.scalar(select(func.count()).select_from(Apartment)) == 0
