"""C. Binada olma olasılığı testleri (belge testleri 4, 19-22)."""

import random
from datetime import datetime, timedelta

import pytest

from algorithm.models.domain import Household, Person, Report, Role, Status
from algorithm.engine.merge import merge
from algorithm.engine.presence import Guest, Placement, Registration, baseline, guest_count, presence
from algorithm.engine.priority import priority_list

NIGHT = datetime(2026, 12, 22, 3, 0)          # Salı 03:00
SATURDAY_NIGHT = datetime(2026, 12, 26, 3, 0)  # Cumartesi 03:00

HOME = [Registration("B1", "H1")]


def test_baselines_by_hour():
    assert baseline(3) == 0.90
    assert baseline(12) == 0.50
    assert baseline(21) == 0.80


@pytest.mark.parametrize("signals, expected", [
    ((), 0.90),
    (("far_300m_60min",), 0.10),
    (("wifi_10min",), 0.99),
])
def test_04_night_signals(signals, expected):
    p = presence(HOME, Placement(), {"B1": signals}, NIGHT)["B1"]
    assert p == pytest.approx(expected, abs=0.005)


def test_away_mode():
    p = presence(HOME, Placement(mode="away"), {}, NIGHT)["B1"]
    assert p == pytest.approx(0.06, abs=0.005)


def test_expired_away_mode_ignored():
    pl = Placement(mode="away", until=NIGHT - timedelta(hours=1))
    assert presence(HOME, pl, {}, NIGHT)["B1"] == pytest.approx(0.90)


@pytest.mark.parametrize("status, expected", [
    (Status.SAFE, 0.0), (Status.OUTSIDE, 0.0), (Status.NEEDS_HELP, 1.0),
])
def test_declared_status_skips_calculation(status, expected):
    assert presence(HOME, Placement(), {"B1": ("far_300m_60min",)}, NIGHT, status)["B1"] == expected


# --- Birden fazla binada yaşayanlar --------------------------------------------------

DORM_HOME = [
    Registration("YURT", "HY", "Yurt", frozenset({0, 1, 2, 3, 4})),
    Registration("EV", "HE", "Ev", frozenset({5, 6})),
]


def test_20_example_table_row1_tuesday_in_dorm():
    pl = Placement(building_id="YURT", selected_at=NIGHT - timedelta(days=2))
    p = presence(DORM_HOME, pl, {"YURT": ("near_50m_30min",), "EV": ("far_300m_60min",)}, NIGHT)
    assert p["YURT"] == pytest.approx(1.00, abs=0.005)
    assert p["EV"] == pytest.approx(0.00, abs=0.005)


def test_20_example_table_row2_forgot_selection_phone_at_home():
    pl = Placement(building_id="YURT", selected_at=SATURDAY_NIGHT - timedelta(days=4))
    p = presence(DORM_HOME, pl, {"YURT": ("far_300m_60min",), "EV": ("near_50m_30min",)},
                 SATURDAY_NIGHT)
    assert p["YURT"] == pytest.approx(0.10, abs=0.005)
    assert p["EV"] == pytest.approx(0.82, abs=0.005)


def test_20_example_table_row3_no_location():
    pl = Placement(building_id="YURT", selected_at=SATURDAY_NIGHT - timedelta(days=4))
    p = presence(DORM_HOME, pl, {}, SATURDAY_NIGHT)
    assert p["YURT"] == pytest.approx(0.90, abs=0.005)
    assert p["EV"] == pytest.approx(0.03, abs=0.005)


def test_stale_selection_conflicting_with_calendar_uses_calendar():
    pl = Placement(building_id="YURT", selected_at=SATURDAY_NIGHT - timedelta(days=10))
    p = presence(DORM_HOME, pl, {}, SATURDAY_NIGHT)
    assert p["EV"] == pytest.approx(0.90)
    assert p["YURT"] == pytest.approx(0.03)


def test_19_sum_never_exceeds_one():
    rng = random.Random(7)
    names = ["far_300m_60min", "wifi_10min", "near_50m_30min"]
    regs = [Registration(f"B{i}", f"H{i}", calendar_weekdays=frozenset({i % 7}))
            for i in range(3)]
    for _ in range(2000):
        now = datetime(2026, 12, 20) + timedelta(minutes=rng.randrange(60 * 24 * 14))
        pl = Placement(
            mode=rng.choice(["building", "guest", "away"]),
            building_id=rng.choice([None, "B0", "B1", "B2"]),
            selected_at=now - timedelta(days=rng.randrange(20)),
            until=rng.choice([None, now + timedelta(hours=5), now - timedelta(hours=5)]),
        )
        signals = {f"B{i}": rng.sample(names, rng.randrange(4)) for i in range(3)}
        p = presence(regs, pl, signals, now)
        assert sum(p.values()) <= 1 + 1e-9
        assert all(0 <= v <= 1 for v in p.values())


def test_21_expired_guest_not_counted():
    now = NIGHT
    guests = [Guest("H1", 2, now + timedelta(hours=3)), Guest("H1", 5, now - timedelta(minutes=1))]
    assert guest_count(guests, "H1", now) == 2


def test_22_single_safe_turns_both_buildings_green():
    student = Person("ogr", ("HY", "HE"))
    roommate = Person("oda", ("HY",))
    mom = Person("anne", ("HE",))
    people = {p.id: p for p in (student, roommate, mom)}
    reports = [
        Report("r1", "ogr", "d-ogr", Role.SELF, Status.SAFE, NIGHT),
        Report("r2", "oda", "d-oda", Role.SELF, Status.SAFE, NIGHT),
        Report("r3", "anne", "d-anne", Role.SELF, Status.SAFE, NIGHT),
    ]
    states = merge(reports, people)
    dorm = priority_list([Household("HY", "YURT", 2, "north", person_ids=["ogr", "oda"])],
                         people, states, {}, NIGHT)
    home = priority_list([Household("HE", "EV", 1, "south", person_ids=["ogr", "anne"])],
                         people, states, {}, NIGHT)
    assert dorm == [] and home == []
