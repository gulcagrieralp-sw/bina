"""G. Dış bildirim doğrulama testleri (belge testleri 13-18)."""

from datetime import datetime, timedelta

from algorithm.models.domain import Household, Person, Report, Role, Status
from algorithm.engine.external import (
    SELF_STATUS,
    SOUND_HEARD,
    TOTAL_COLLAPSE,
    ExternalReport,
    flagged_ids,
    life_signs,
    unregistered_events,
    validate,
)
from algorithm.engine.merge import merge
from algorithm.engine.priority import life_sign_factor

LAT, LON = 40.7600, 30.3640
NOW = datetime(2026, 12, 20, 4, 30)
QUAKE = NOW - timedelta(minutes=20)
H5K = Household("5K", "B1", 5, "north")


def sound(rid, device, minutes=0, lat=LAT, lon=LON, source="outside"):
    return ExternalReport(rid, device, SOUND_HEARD, NOW + timedelta(minutes=minutes), lat, lon,
                          "B1", source, floor=5, facade="north")


def test_13_far_device_rejected():
    r = sound("x", "d1", lat=LAT + 0.0036)   # ~400 m
    v = validate(r, LAT, LON, NOW, rollcall_active=True, last_official_quake=None)
    assert not v.ok and v.reason == "Binaya yakın olmalısınız"


def test_remote_self_status_allowed():
    r = ExternalReport("x", "d1", SELF_STATUS, NOW, LAT + 0.05, LON, "B1")
    assert validate(r, LAT, LON, NOW, True, None).ok


def test_time_window():
    r = sound("x", "d1")
    assert validate(r, LAT, LON, NOW, False, QUAKE).ok
    assert not validate(r, LAT, LON, NOW, False, None).ok
    assert not validate(r, LAT, LON, NOW, False, NOW - timedelta(hours=73)).ok


def test_14_single_external_sound_unverified():
    signs = life_signs([sound("a", "d1")], [H5K])
    assert len(signs) == 1 and not signs[0].verified
    assert life_sign_factor(False, signs) == 1.25


def test_15_second_device_within_10_min_verifies():
    signs = life_signs([sound("a", "d1"), sound("b", "d2", minutes=7)], [H5K])
    assert signs[0].verified and life_sign_factor(False, signs) == 1.5


def test_second_device_after_10_min_does_not_verify():
    signs = life_signs([sound("a", "d1"), sound("b", "d2", minutes=11)], [H5K])
    assert not signs[0].verified


def test_resident_source_counts_as_verified():
    signs = life_signs([sound("a", "d1", source="resident")], [H5K])
    assert signs[0].verified


def test_16_outside_safe_then_self_needs_help():
    people = {"p": Person("p", "5K")}
    reps = [Report("a", "p", "d-out", Role.OUTSIDE, Status.SAFE, NOW),
            Report("b", "p", "d-p", Role.SELF, Status.NEEDS_HELP, NOW + timedelta(minutes=1))]
    assert merge(reps, people)["p"].status == Status.NEEDS_HELP


def test_17_sixth_report_in_10_min_flagged():
    reps = [sound(f"r{i}", "spam", minutes=i) for i in range(6)]
    assert flagged_ids(reps) == {"r5"}
    later = sound("r6", "spam", minutes=16)   # pencere kaydı
    assert "r6" not in flagged_ids(reps + [later])


def test_flagged_report_cannot_verify_another():
    reps = [sound(f"r{i}", "spam", minutes=0) for i in range(5)]
    reps.append(sound("r5", "spam", minutes=9))      # 6. bildirim → işaretli
    reps.append(sound("d2", "d2", minutes=19))       # yalnızca r5 ile 10 dk içinde
    d2_alone = life_signs([reps[-1]], [H5K])
    assert not d2_alone[0].verified
    # r5 işaretli olmasaydı d2'yi doğrulardı; işaretli olduğu için doğrulamaz.
    # (r0-r4 ise kendi aralarında tek cihaz, d2 ile 10 dk'dan uzak.)
    from algorithm.engine.external import _clean, is_verified
    clean = _clean(reps)
    d2 = next(r for r in clean if r.id == "d2")
    assert not is_verified(d2, [r for r in clean if r.kind == SOUND_HEARD])


def test_18_unregistered_total_collapse_two_devices_verified():
    lat, lon = 40.7650, 30.3700
    reps = [
        ExternalReport("u1", "d1", TOTAL_COLLAPSE, NOW, lat, lon),
        ExternalReport("u2", "d2", TOTAL_COLLAPSE, NOW + timedelta(minutes=3), lat + 0.0001, lon),
    ]
    events = unregistered_events(reps)
    assert len(events) == 1
    e = events[0]
    assert e.verified and e.damage == TOTAL_COLLAPSE and e.score == 3.0 * 1.5
