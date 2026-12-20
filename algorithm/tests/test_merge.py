"""B. Yoklama birleştirme testleri (belge testleri 1-3, 16 ve Bölüm 1.8)."""

import itertools
import random
from datetime import datetime, timedelta

from algorithm.models.domain import Mark, Person, Report, Role, Status
from algorithm.engine.merge import merge, rollcall_reports, source_label

T0 = datetime(2026, 12, 20, 4, 17)

PEOPLE = {
    "ali": Person("ali", "3K"),
    "ayse": Person("ayse", "3K"),
    "bebek": Person("bebek", "3K", has_phone=False, age_group="baby"),
    "mehmet": Person("mehmet", "5G"),
}

_ids = itertools.count()


def rep(subject, device, role, status, minute=0, self_status=None, rid=None):
    return Report(
        id=rid or f"r{next(_ids)}",
        subject_person_id=subject,
        reporter_device_id=device,
        reporter_role=role,
        status=status,
        ts=T0 + timedelta(minutes=minute),
        reporter_self_status=self_status,
    )


def new_id(_pid):
    return f"id{next(_ids)}"


# --- Belge testleri ----------------------------------------------------------------

def test_01_order_independent_100_shuffles():
    reports = [
        rep("ali", "d-mehmet", Role.NEIGHBOR, Status.SAFE, 1),
        rep("ali", "d-ayse", Role.HOUSEHOLD, Status.NEEDS_HELP, 2, Status.NEEDS_HELP),
        rep("ali", "d-ali", Role.SELF, Status.SAFE, 0),
        rep("ayse", "d-x", Role.OUTSIDE, Status.SAFE, 3),
        rep("ayse", "d-y", Role.NEIGHBOR, Status.NO_NEWS, 3),
        rep("bebek", "d-ayse", Role.HOUSEHOLD, Status.SAFE, 4, Status.SAFE),
        rep("bebek", "d-mehmet", Role.NEIGHBOR, Status.OUTSIDE, 5),
        rep("mehmet", "d-team", Role.TEAM, Status.SAFE, 9),
        rep("mehmet", "d-mehmet", Role.SELF, Status.NEEDS_HELP, 8),
    ]
    expected = merge(reports, PEOPLE)
    rng = random.Random(42)
    for _ in range(100):
        shuffled = reports[:]
        rng.shuffle(shuffled)
        assert merge(shuffled, PEOPLE) == expected


def test_02_duplicate_report_changes_nothing():
    r = rep("ali", "d-mehmet", Role.NEIGHBOR, Status.SAFE)
    once = merge([r], PEOPLE)
    assert merge([r, r, r], PEOPLE) == once


def test_03_16_own_report_beats_neighbor_or_outside():
    a = rep("ali", "d-mehmet", Role.NEIGHBOR, Status.SAFE, 0)
    b = rep("ali", "d-x", Role.OUTSIDE, Status.SAFE, 0)
    c = rep("ali", "d-ali", Role.SELF, Status.NEEDS_HELP, 1)
    assert merge([a, b, c], PEOPLE)["ali"].status == Status.NEEDS_HELP


# --- Bölüm 1.8 testleri ------------------------------------------------------------

def test_unmarked_person_is_no_news():
    reps = rollcall_reports(
        PEOPLE["ali"], "d-ali", Status.SAFE, {}, PEOPLE, T0, new_id
    )
    state = merge(reps, PEOPLE)
    assert state["ali"].status == Status.SAFE
    assert state["ayse"].status == Status.NO_NEWS
    assert state["bebek"].status == Status.NO_NEWS
    assert set(state) == set(PEOPLE)  # kimse listeden düşmez


def test_not_seen_mark_is_no_news():
    reps = rollcall_reports(
        PEOPLE["ali"], "d-ali", Status.SAFE, {"ayse": Mark.NOT_SEEN}, PEOPLE, T0, new_id
    )
    assert merge(reps, PEOPLE)["ayse"].status == Status.NO_NEWS


def test_neighbor_safe_becomes_probably_safe():
    state = merge([rep("ali", "d-mehmet", Role.NEIGHBOR, Status.SAFE)], PEOPLE)["ali"]
    assert state.status == Status.PROBABLY_SAFE
    assert state.awaiting_confirmation


def test_household_with_me_for_phone_owner_is_probably_safe_until_self_confirms():
    reps = rollcall_reports(
        PEOPLE["ali"], "d-ali", Status.SAFE, {"ayse": Mark.WITH_ME}, PEOPLE, T0, new_id
    )
    assert merge(reps, PEOPLE)["ayse"].status == Status.PROBABLY_SAFE
    reps.append(rep("ayse", "d-ayse", Role.SELF, Status.SAFE, 5))
    assert merge(reps, PEOPLE)["ayse"].status == Status.SAFE


def test_phoneless_person_safe_with_household_confirmation():
    reps = rollcall_reports(
        PEOPLE["ayse"], "d-ayse", Status.SAFE, {"bebek": Mark.WITH_ME}, PEOPLE, T0, new_id
    )
    assert merge(reps, PEOPLE)["bebek"].status == Status.SAFE


def test_household_member_still_inside_cannot_make_phoneless_safe():
    # Kendisi güvende demeyen hane üyesi (ör. kendi durumu henüz yok) telefonsuz kişiyi güvende yapamaz
    r = rep("bebek", "d-ayse", Role.HOUSEHOLD, Status.SAFE, 0, self_status=None)
    assert merge([r], PEOPLE)["bebek"].status == Status.PROBABLY_SAFE
    r2 = rep("bebek", "d-ayse", Role.HOUSEHOLD, Status.SAFE, 0, self_status=Status.NEEDS_HELP)
    assert merge([r2], PEOPLE)["bebek"].status == Status.PROBABLY_SAFE


def test_neighbor_cannot_make_phoneless_safe():
    r = rep("bebek", "d-mehmet", Role.NEIGHBOR, Status.SAFE, 0, self_status=Status.SAFE)
    assert merge([r], PEOPLE)["bebek"].status == Status.PROBABLY_SAFE


def test_conflict_same_level_worse_wins_not_latest():
    a = rep("ali", "d-a", Role.NEIGHBOR, Status.NO_NEWS, 0)
    b = rep("ali", "d-b", Role.NEIGHBOR, Status.SAFE, 10)  # daha yeni ama daha iyi
    assert merge([a, b], PEOPLE)["ali"].status == Status.NO_NEWS


def test_severity_order_full():
    order = [Status.NEEDS_HELP, Status.NO_NEWS, Status.PROBABLY_SAFE, Status.OUTSIDE]
    for worse, better in zip(order, order[1:]):
        a = rep("ali", "d-a", Role.NEIGHBOR, worse)
        b = rep("ali", "d-b", Role.NEIGHBOR, better)
        assert merge([b, a], PEOPLE)["ali"].status == worse


def test_own_report_overrides_neighbor():
    a = rep("ali", "d-mehmet", Role.NEIGHBOR, Status.NEEDS_HELP, 5)
    b = rep("ali", "d-ali", Role.SELF, Status.SAFE, 0)
    assert merge([a, b], PEOPLE)["ali"].status == Status.SAFE


def test_phoneless_inherits_needs_help():
    reps = rollcall_reports(
        PEOPLE["ayse"], "d-ayse", Status.NEEDS_HELP, {"bebek": Mark.WITH_ME}, PEOPLE, T0, new_id
    )
    state = merge(reps, PEOPLE)
    assert state["ayse"].status == Status.NEEDS_HELP
    assert state["bebek"].status == Status.NEEDS_HELP


# --- Ek kurallar -------------------------------------------------------------------

def test_same_device_newer_report_supersedes_own_older():
    a = rep("ali", "d-ali", Role.SELF, Status.NEEDS_HELP, 0)
    b = rep("ali", "d-ali", Role.SELF, Status.SAFE, 20)  # kurtarıldı
    assert merge([b, a], PEOPLE)["ali"].status == Status.SAFE


def test_team_beats_everyone():
    a = rep("ali", "d-ali", Role.SELF, Status.NEEDS_HELP, 30)
    b = rep("ali", "d-team", Role.TEAM, Status.SAFE, 0)
    assert merge([a, b], PEOPLE)["ali"].status == Status.SAFE


def test_tie_broken_by_device_id():
    a = rep("ali", "d-a", Role.NEIGHBOR, Status.NO_NEWS, 0)
    b = rep("ali", "d-b", Role.NEIGHBOR, Status.NO_NEWS, 0)
    assert merge([a, b], PEOPLE)["ali"].source.reporter_device_id == "d-b"
    assert merge([b, a], PEOPLE)["ali"].source.reporter_device_id == "d-b"


def test_outside_mark_gives_outside():
    reps = rollcall_reports(
        PEOPLE["ali"], "d-ali", Status.SAFE, {"ayse": Mark.OUTSIDE}, PEOPLE, T0, new_id
    )
    assert merge(reps, PEOPLE)["ayse"].status == Status.OUTSIDE


def test_cannot_mark_other_household():
    import pytest

    with pytest.raises(ValueError):
        rollcall_reports(
            PEOPLE["ali"], "d-ali", Status.SAFE, {"mehmet": Mark.WITH_ME}, PEOPLE, T0, new_id
        )


def test_source_label():
    r = Report("x", "ali", "d-a", Role.NEIGHBOR, Status.SAFE, datetime(2026, 12, 20, 4, 21),
               reporter_name="Ahmet", reporter_unit="3K")
    state = merge([r], PEOPLE)["ali"]
    assert source_label(state) == "Muhtemelen güvende · 3K'dan Ahmet bildirdi · 04:21"
