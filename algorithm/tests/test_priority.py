"""D. Öncelik puanı testleri (belge testi 5 ve örnek hesap)."""

from datetime import datetime, timedelta

import pytest

from algorithm.models.domain import Household, Person, Report, Role, Status
from algorithm.engine.merge import merge
from algorithm.engine.presence import Guest, Placement, Registration, presence
from algorithm.engine.priority import (
    BUCKET_AWAITING,
    BUCKET_HELP,
    LifeSign,
    life_sign_factor,
    priority_list,
    vulnerability,
)

NOW = datetime(2026, 12, 20, 4, 17)

HOUSEHOLDS = [
    Household("3K", "B1", 3, "north", "3. kat kuzey", ["3K-a", "3K-b", "3K-bebek"]),
    Household("4G", "B1", 4, "south", "4. kat güney", ["4G-a", "4G-yasli"]),
    Household("5K", "B1", 5, "north", "5. kat kuzey", ["5K-a", "5K-b"]),
    Household("1G", "B1", 1, "south", "1. kat güney", ["1G-a", "1G-vardiya"]),
]
PEOPLE = {p.id: p for p in [
    Person("3K-a", "3K"), Person("3K-b", "3K"),
    Person("3K-bebek", "3K", has_phone=False, age_group="baby"),
    Person("4G-a", "4G"), Person("4G-yasli", "4G", age_group="elderly", special=("bedridden",)),
    Person("5K-a", "5K"), Person("5K-b", "5K"),
    Person("1G-a", "1G"), Person("1G-vardiya", "1G"),
]}
SIGNALS = {"1G-vardiya": {"B1": ("far_300m_60min",)}}


def presence_here(states):
    return {
        pid: presence([Registration("B1", p.household_ids[0])], Placement(),
                      SIGNALS.get(pid, {}), NOW, states[pid].status)["B1"]
        for pid, p in PEOPLE.items()
    }


def build(reports=(), signs=(), guests=()):
    states = merge(reports, PEOPLE)
    return priority_list(HOUSEHOLDS, PEOPLE, states, presence_here(states), NOW, signs, guests)


def test_05_example_calculation():
    items = build()
    assert [i.household_id for i in items] == ["3K", "4G", "5K", "1G"]
    assert [round(i.score, 2) for i in items] == [4.05, 3.24, 1.80, 1.00]
    k3 = items[0]
    assert (round(k3.E, 2), k3.V, k3.Y) == (2.7, 1.5, 1.0)
    assert k3.reason == "3 kişi, gece, 1 bebek"
    assert items[1].V == pytest.approx(1.8)


def test_sound_note_closes_gap_but_keeps_order():
    items = build(signs=[LifeSign("5K", verified=True)])
    assert [i.household_id for i in items] == ["3K", "4G", "5K", "1G"]
    assert round(items[2].score, 2) == 2.70
    assert "ses duyuldu" in items[2].reason


def test_unverified_single_external_sound_is_1_25():
    assert life_sign_factor(False, [LifeSign("x", verified=False)]) == 1.25
    assert life_sign_factor(False, [LifeSign("x", False), LifeSign("x", True)]) == 1.5
    assert life_sign_factor(True, []) == 2.0


def test_vulnerability_capped_at_two():
    ps = [Person("a", "h", age_group="baby", special=("bedridden",)), Person("b", "h", age_group="elderly")]
    assert vulnerability(ps) == 2.0


def test_needs_help_household_on_top_with_phoneless_person():
    r = [
        Report("r1", "1G-a", "d1", Role.SELF, Status.NEEDS_HELP, NOW),
        Report("r2", "1G-vardiya", "d1", Role.HOUSEHOLD, Status.NEEDS_HELP, NOW,
               reporter_self_status=Status.NEEDS_HELP),
    ]
    items = build(r)
    assert items[0].household_id == "1G" and items[0].bucket == BUCKET_HELP
    assert items[0].Y == 2.0 and items[0].E == pytest.approx(2.0)


def test_safe_household_leaves_list_probably_safe_goes_last():
    r = [Report(f"s{i}", pid, f"d{pid}", Role.SELF, Status.SAFE, NOW)
         for i, pid in enumerate(["3K-a", "3K-b"])]
    r.append(Report("s9", "3K-bebek", "d3K-a", Role.HOUSEHOLD, Status.SAFE, NOW,
                    reporter_self_status=Status.SAFE))
    r += [Report("n1", "5K-a", "dX", Role.NEIGHBOR, Status.SAFE, NOW),
          Report("n2", "5K-b", "dX", Role.NEIGHBOR, Status.SAFE, NOW)]
    items = build(r)
    ids = [i.household_id for i in items]
    assert "3K" not in ids
    assert ids[-1] == "5K"
    assert items[-1].bucket == BUCKET_AWAITING and items[-1].reason == "teyit bekliyor"


def test_tie_longest_without_news_first():
    hh = [Household("A", "B1", 1, "north", person_ids=["a1", "a2"]),
          Household("B", "B1", 2, "north", person_ids=["b1", "b2"])]
    people = {p: Person(p, p[0].upper()) for p in ["a1", "a2", "b1", "b2"]}
    # Her hanede bir kişi güvende; diğeri haber yok. A'dan en son haber daha eski.
    reps = [Report("x", "a1", "da", Role.SELF, Status.SAFE, NOW - timedelta(minutes=10)),
            Report("y", "b1", "db", Role.SELF, Status.SAFE, NOW - timedelta(minutes=2))]
    states = merge(reps, people)
    p = {pid: 0.9 for pid in people}
    items = priority_list(hh, people, states, p, NOW)
    assert [i.household_id for i in items] == ["A", "B"]


def test_guests_add_to_E():
    items = build(guests=[Guest("5K", 2, NOW + timedelta(hours=10))])
    k5 = next(i for i in items if i.household_id == "5K")
    assert k5.E == pytest.approx(3.6)
    assert "2 misafir" in k5.reason
