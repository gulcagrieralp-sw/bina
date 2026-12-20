"""Aşama 2: veri modeli, seed.json, adres anahtarı, daire kodu ve DB → algoritma köprüsü."""

from datetime import timedelta

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from algorithm.models.domain import Mark, Status
from algorithm.engine.merge import rollcall_reports
from algorithm.engine.priority import BUCKET_AWAITING
from app.models import tables as t
from app.core.codes import address_key, new_invite_code, normalize_code
from app.core.db import init_db, make_engine, session_factory
from app.core.domain_map import compute, snapshot
from app.core.seed import load_seed, read_seed
from app.core.templates import template_rooms


@pytest.fixture()
def db():
    engine = make_engine("sqlite://")
    init_db(engine)
    factory = session_factory(engine)
    with factory() as s:
        now = load_seed(s)
        s.commit()
        yield s, now


# --- Seed --------------------------------------------------------------------------

def test_seed_main_building_shape(db):
    s, _ = db
    b1 = s.get(t.Building, "B1")
    assert (b1.floors, len(b1.units), b1.status) == (6, 12, "verified")
    n = s.scalar(select(func.count()).select_from(t.PersonUnit)
                 .join(t.Unit).where(t.Unit.building_id == "B1"))
    assert n == 31


def test_seed_has_five_neighbors_one_draft(db):
    s, _ = db
    buildings = s.scalars(select(t.Building)).all()
    assert len(buildings) == 6
    assert all(b.synthetic for b in buildings)
    drafts = [b for b in buildings if b.status == "draft"]
    assert [b.id for b in drafts] == ["B6"] and drafts[0].expires_at is not None


def test_seed_marked_synthetic():
    assert read_seed()["meta"]["synthetic"] is True


def test_invite_codes_unique_and_valid(db):
    s, _ = db
    codes = s.scalars(select(t.Unit.invite_code)).all()
    assert len(codes) == len(set(codes))
    assert all(normalize_code(c) == c for c in codes)


def test_phoneless_persons_have_no_device(db):
    s, _ = db
    phoneless = s.scalars(select(t.Person).where(t.Person.has_phone.is_(False))).all()
    assert phoneless
    for p in phoneless:
        assert s.scalar(select(t.Device).where(t.Device.person_id == p.id)) is None


def test_rooms_from_template_with_sides(db):
    s, _ = db
    unit = s.get(t.Unit, "B1-3K")
    assert [r.name for r in unit.rooms] == [
        "Yatak odası 1", "Yatak odası 2", "Yatak odası 3", "Salon", "Mutfak", "Banyo"]
    assert [r.side for r in unit.rooms if r.kind == "bedroom"] == ["back", "street", "street"]


# --- Adres anahtarı ve kod ---------------------------------------------------------

def test_address_key_normalization():
    a = address_key("Sakarya", "Serdivan", "Kemalpaşa Mah.", "Ilgın Sk.", "No: 12")
    b = address_key("SAKARYA", "serdivan", "KEMALPAŞA MAHALLESİ", "ılgın sokak", "12")
    assert a == b == "sakarya|serdivan|kemalpasa|ilgin sokak|12"


def test_invite_code_format():
    for _ in range(200):
        c = new_invite_code()
        assert len(c) == 9 and c[4] == "-"
        assert normalize_code(c) == c
    assert normalize_code(" skr4 3k7q ") == "SKR4-3K7Q"   # boşluk ve küçük harf tolere edilir
    assert normalize_code("SKR4-3K7Q") == "SKR4-3K7Q"
    assert normalize_code("skr43k7q") == "SKR4-3K7Q"
    assert normalize_code("SKR4-3K7") is None
    assert normalize_code("SKR4-3K70") is None          # 0 alfabede yok


def test_templates():
    assert len(template_rooms("1+1")) == 4
    assert len(template_rooms("4+1")) == 7
    with pytest.raises(ValueError):
        template_rooms("5+1")


# --- 1.9: doğrulanmış adres kilitler, taslak kilitlemez ----------------------------

def _building(bid, status, key, now):
    return t.Building(
        id=bid, name=bid, province="p", district="d", neighborhood="n", street="s", door_no="1",
        address_key=key, lat=0, lng=0, floors=1, status=status, admin_account_id="acc-admin-1",
        created_at=now,
    )


def test_two_drafts_same_address_allowed(db):
    s, now = db
    key = s.get(t.Building, "B6").address_key
    s.add(_building("X1", "draft", key, now))
    s.flush()


def test_second_verified_same_address_rejected(db):
    s, now = db
    key = s.get(t.Building, "B1").address_key
    s.add(_building("X2", "verified", key, now))
    with pytest.raises(IntegrityError):
        s.flush()


def test_duplicate_report_id_rejected(db):
    s, now = db
    r = dict(subject_person_id="B1-3K-1", reporter_device_id="dev-B1-3K-1", reporter_role="self",
             status="safe", ts=now, received_at=now)
    s.add(t.Report(id="same-uuid", **r))
    s.flush()
    s.add(t.Report(id="same-uuid", **r))
    with pytest.raises(IntegrityError):
        s.flush()


# --- DB → algoritma ----------------------------------------------------------------

EXAMPLE = ["B1-3K", "B1-4G", "B1-5K", "B1-1G"]


def test_seed_reproduces_document_example(db):
    """Belgedeki örnek hesap (04:17): diğer hanelerin sorumluları herkesi 'Yanımda' işaretler."""
    s, now = db
    snap = snapshot(s, "B1", now)
    for h in snap.households:
        if h.id in EXAMPLE:
            continue
        reporter = snap.people[s.get(t.Unit, h.id).responsible_person_id]
        marks = {pid: Mark.WITH_ME for pid in h.person_ids}
        for r in rollcall_reports(reporter, f"dev-{reporter.id}", Status.SAFE, marks, snap.people,
                                  now - timedelta(minutes=1), lambda pid: f"r-{pid}"):
            s.add(t.Report(id=r.id, subject_person_id=r.subject_person_id,
                           reporter_device_id=r.reporter_device_id, reporter_role=r.reporter_role.value,
                           status=r.status.value, reporter_self_status=r.reporter_self_status.value,
                           ts=r.ts, received_at=now))
    s.flush()

    state = compute(snapshot(s, "B1", now), now)
    searching = [i for i in state.priority if i.bucket != BUCKET_AWAITING]
    assert [i.household_id for i in searching] == EXAMPLE
    assert [round(i.score, 2) for i in searching] == [4.05, 3.24, 1.80, 1.00]
    awaiting = [i for i in state.priority if i.bucket == BUCKET_AWAITING]
    assert awaiting and all(i.reason == "teyit bekliyor" for i in awaiting)
    # Telefonsuz kişiler hane onayıyla güvende; telefonlu yetişkinler teyit bekliyor
    assert state.states["B1-2G-3"].status == Status.SAFE
    assert state.states["B1-2G-2"].status == Status.PROBABLY_SAFE


def test_reporter_label_from_db(db):
    s, now = db
    s.add(t.Report(id="x", subject_person_id="B1-5K-1", reporter_device_id="dev-B1-3K-1",
                   reporter_role="neighbor", status="safe", ts=now, received_at=now))
    s.flush()
    from algorithm.engine.merge import source_label
    state = compute(snapshot(s, "B1", now), now)
    assert source_label(state.states["B1-5K-1"]) == "Muhtemelen güvende · 3K'dan Ahmet bildirdi · 04:17"


def test_multi_building_person_in_both_snapshots(db):
    s, now = db
    b1 = compute(snapshot(s, "B1", now), now)
    b3 = compute(snapshot(s, "B3", now), now)
    # Ece hafta sonu evde (B1), konumu da evde: B1'de yüksek, yurtta (B3) çok düşük
    assert b1.presence_here["B1-3G-2"] > 0.95
    assert b3.presence_here["B1-3G-2"] < 0.01
    assert sum((b1.presence_here["B1-3G-2"], b3.presence_here["B1-3G-2"])) <= 1


def test_draft_lifetime_and_cascade_delete(db):
    s, now = db
    b6 = s.get(t.Building, "B6")
    assert b6.expires_at - now == timedelta(days=5)
    s.delete(b6)
    s.flush()
    assert s.get(t.Unit, "B6-1K") is None
    assert s.get(t.Person, "B6-1K-1") is not None   # kişi kaydı servis katmanında temizlenir
