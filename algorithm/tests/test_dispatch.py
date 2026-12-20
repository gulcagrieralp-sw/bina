"""E. Kaynak eşleştirme ve F. şehir haritası testleri (belge testi 7)."""

import itertools
from datetime import datetime, timedelta

from algorithm.engine.city_map import BuildingInput, city_ranking
from algorithm.engine.dispatch import Alert, Helper, Target, needed_resources, plan_alerts
from algorithm.models.domain import Status
from algorithm.engine.external import HEAVY_DAMAGE, TOTAL_COLLAPSE, UnregisteredEvent
from algorithm.engine.priority import PriorityItem

LAT, LON = 40.7600, 30.3640
NOW = datetime(2026, 12, 20, 4, 20)
T3K = Target("3K", "B1", LAT, LON)
T4G = Target("4G", "B1", LAT, LON)


def ids():
    c = itertools.count()
    return lambda: f"a{next(c)}"


def helper(pid, building="B1", dlat=0.0, res=("first_aid",), status=Status.SAFE):
    return Helper(pid, building, LAT + dlat, LON, frozenset(res), status)


def test_needed_resources():
    assert needed_resources(None) == ("first_aid",)
    assert set(needed_resources(TOTAL_COLLAPSE)) == {"first_aid", "jack", "crowbar"}


def test_same_building_first_then_nearest():
    hs = [helper("komsu-bina", "B2", 0.0005), helper("ayni-bina-uzak", "B1", 0.0009)]
    alerts = plan_alerts([T3K], {}, hs, [], NOW, ids())
    assert [a.person_id for a in alerts] == ["ayni-bina-uzak"]


def test_beyond_200m_excluded_and_not_safe_excluded():
    hs = [helper("uzak", "B9", 0.0030), helper("yarali", status=Status.NEEDS_HELP)]
    assert plan_alerts([T3K], {}, hs, [], NOW, ids()) == []


def test_07_declined_goes_to_next_nearest():
    hs = [helper("a", "B2", 0.0003), helper("b", "B2", 0.0006)]
    first = plan_alerts([T3K], {}, hs, [], NOW, ids())
    assert first[0].person_id == "a"
    declined = [Alert(first[0].id, "3K", "first_aid", "a", NOW, "declined")]
    second = plan_alerts([T3K], {}, hs, declined, NOW + timedelta(seconds=5), ids())
    assert second[0].person_id == "b"


def test_timeout_60s_goes_to_next():
    hs = [helper("a", "B2", 0.0003), helper("b", "B2", 0.0006)]
    pending = [Alert("x", "3K", "first_aid", "a", NOW)]
    assert plan_alerts([T3K], {}, hs, pending, NOW + timedelta(seconds=59), ids()) == []
    nxt = plan_alerts([T3K], {}, hs, pending, NOW + timedelta(seconds=60), ids())
    assert nxt[0].person_id == "b"


def test_accepted_person_not_assigned_elsewhere():
    hs = [helper("a"), helper("b", "B2", 0.0005)]
    accepted = [Alert("x", "3K", "first_aid", "a", NOW, "accepted")]
    nxt = plan_alerts([T3K, T4G], {}, hs, accepted, NOW, ids())
    assert [(x.household_id, x.person_id) for x in nxt] == [("4G", "b")]


def test_collapsed_building_needs_jack():
    hs = [helper("ilkyardim"), helper("kriko", res=("jack",))]
    alerts = plan_alerts([T3K], {"B1": HEAVY_DAMAGE}, hs, [], NOW, ids())
    assert {(a.resource, a.person_id) for a in alerts} == {("first_aid", "ilkyardim"), ("jack", "kriko")}


def _item(hid, score, bucket=1, missing=3):
    return PriorityItem(hid, hid, bucket, score, 0, 1, 1, missing, "", None)


def test_city_ranking_damage_multiplier_and_notes():
    a = BuildingInput("A", "A", LAT, LON, (_item("1", 4.0), _item("2", 2.0, bucket=2, missing=1)), None, 0)
    b = BuildingInput("B", "B", LAT, LON, (_item("1", 3.0),), TOTAL_COLLAPSE, 3)
    u = UnregisteredEvent("u", LAT, LON, TOTAL_COLLAPSE, True, True, 2, 6.75)
    items = city_ranking([a, b], [u])
    assert [i.id for i in items] == ["u", "B", "A"]
    assert items[1].score == 4.5
    assert items[1].note == "3 kişiden haber yok, hasar: tamamen çöktü, 3 bildirim"
    assert items[2].score == 4.0     # 'teyit bekliyor' hanesi puana girmez
    assert "sakin sayısı bilinmiyor" in items[0].note
