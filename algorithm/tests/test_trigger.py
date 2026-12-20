"""A. Tetikleme testleri (belge testi 6)."""

from datetime import datetime, timedelta

import pytest

from algorithm.engine.external import ExternalReport, TOTAL_COLLAPSE
from algorithm.engine.trigger import QuakeNotice, ShakeSignal, evaluate, quake_reaches

LAT, LON = 40.7600, 30.3640
NOW = datetime(2026, 12, 20, 4, 15)


def test_06_single_phone_shake_does_not_start():
    d = evaluate(LAT, LON, NOW, shakes=[ShakeSignal("d1", NOW)])
    assert not d.start


def test_06_two_phones_within_10s_start():
    d = evaluate(LAT, LON, NOW, shakes=[ShakeSignal("d1", NOW), ShakeSignal("d2", NOW + timedelta(seconds=8))])
    assert d.start and d.kind == "shake"


def test_two_phones_too_far_apart_in_time():
    d = evaluate(LAT, LON, NOW, shakes=[ShakeSignal("d1", NOW), ShakeSignal("d2", NOW + timedelta(seconds=11))])
    assert not d.start


def test_same_phone_twice_is_not_two_phones():
    d = evaluate(LAT, LON, NOW, shakes=[ShakeSignal("d1", NOW), ShakeSignal("d1", NOW + timedelta(seconds=2))])
    assert not d.start


@pytest.mark.parametrize("mag, km, expected", [
    (4.4, 1, False), (4.5, 30, True), (5.0, 31, False),
    (5.5, 80, True), (6.0, 81, False), (6.5, 200, True), (7.4, 201, False),
])
def test_quake_thresholds(mag, km, expected):
    assert quake_reaches(mag, km) is expected


def test_official_quake_starts():
    q = QuakeNotice(5.8, LAT + 0.3, LON, NOW)   # ~33 km
    d = evaluate(LAT, LON, NOW, quakes=[q])
    assert d.start and d.kind == "official"


def test_verified_damage_starts():
    reps = [ExternalReport(f"e{i}", f"d{i}", TOTAL_COLLAPSE, NOW, LAT, LON, "B1") for i in range(2)]
    assert evaluate(LAT, LON, NOW, damage_reports=reps).kind == "damage"
    assert not evaluate(LAT, LON, NOW, damage_reports=reps[:1]).start


def test_manual_start():
    assert evaluate(LAT, LON, NOW, manual=True).kind == "manual"


def test_cooldown_30_minutes():
    d = evaluate(LAT, LON, NOW, manual=True, last_rollcall_start=NOW - timedelta(minutes=29))
    assert not d.start
    d = evaluate(LAT, LON, NOW, manual=True, last_rollcall_start=NOW - timedelta(minutes=30))
    assert d.start
