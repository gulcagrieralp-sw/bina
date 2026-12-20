"""E. Kaynak eşleştirme — 'en yakındaki müsait kişi, gelemezse sıradaki'.

  1. Öncelik listesinin en üstündeki hane için gereken kaynaklar belirlenir. İlk yardım her
     zaman; kriko ve levye yalnızca bina 'çöktü' ya da 'ağır hasar' ise.
  2. Adaylar: durumu GÜVENDE olan ve o kaynağı kaydetmiş kişiler. Önce aynı bina, sonra
     200 m içindeki binalar.
  3. Adaylar mesafeye göre sıralanır, en yakına uyarı gider.
  4. 60 saniye içinde kabul etmezse ya da reddederse uyarı sıradakine geçer.
  5. Kabul eden kişi o hane için 'atanmış' olur, aynı anda başka haneye atanmaz.

Fonksiyon durumsuzdur: o ana kadarki uyarı geçmişini alır, yeni gönderilecekleri döner.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta

from .config import ALERT_TIMEOUT_SEC, ALWAYS_RESOURCES, DISPATCH_RADIUS_M, HEAVY_RESOURCES
from ..models.domain import Status
from .external import DAMAGE_KINDS
from .geo import haversine_m


@dataclass(frozen=True)
class Helper:
    person_id: str
    building_id: str
    lat: float
    lon: float
    resources: frozenset[str]
    status: Status


@dataclass(frozen=True)
class Target:
    """Öncelik listesindeki bir hane, sırasıyla."""

    household_id: str
    building_id: str
    lat: float
    lon: float


@dataclass(frozen=True)
class Alert:
    id: str
    household_id: str
    resource: str
    person_id: str
    sent_at: datetime
    response: str | None = None     # None (bekliyor) | accepted | declined


def needed_resources(damage: str | None) -> tuple[str, ...]:
    return ALWAYS_RESOURCES + (HEAVY_RESOURCES if damage in DAMAGE_KINDS else ())


def _expired(a: Alert, now: datetime) -> bool:
    return a.response is None and now - a.sent_at >= timedelta(seconds=ALERT_TIMEOUT_SEC)


def candidates(target: Target, resource: str, helpers: Iterable[Helper]) -> list[tuple[Helper, float]]:
    out = []
    for h in helpers:
        if h.status != Status.SAFE or resource not in h.resources:
            continue
        d = haversine_m(h.lat, h.lon, target.lat, target.lon)
        same = h.building_id == target.building_id
        if same or d <= DISPATCH_RADIUS_M:
            out.append((h, 0.0 if same else d))
    out.sort(key=lambda x: (x[0].building_id != target.building_id, x[1], x[0].person_id))
    return out


def plan_alerts(
    targets: Iterable[Target],
    damage_by_building: Mapping[str, str | None],
    helpers: Iterable[Helper],
    alerts: Iterable[Alert],
    now: datetime,
    make_id: Callable[[], str],
) -> list[Alert]:
    """Şu an gönderilmesi gereken yeni uyarılar."""
    helpers = list(helpers)
    alerts = list(alerts)
    busy = {
        a.person_id for a in alerts
        if a.response == "accepted" or (a.response is None and not _expired(a, now))
    }
    new: list[Alert] = []
    for t in targets:
        for res in needed_resources(damage_by_building.get(t.building_id)):
            history = [a for a in alerts if a.household_id == t.household_id and a.resource == res]
            if any(a.response == "accepted" for a in history):
                continue
            if any(a.response is None and not _expired(a, now) for a in history):
                continue
            tried = {a.person_id for a in history}
            for h, _ in candidates(t, res, helpers):
                if h.person_id in busy or h.person_id in tried:
                    continue
                alert = Alert(make_id(), t.household_id, res, h.person_id, now)
                new.append(alert)
                busy.add(h.person_id)
                break
    return new


def assignments(alerts: Iterable[Alert]) -> dict[str, list[Alert]]:
    """hane_id → kabul edilmiş uyarılar (komşu ekranındaki kaynak kartı)."""
    out: dict[str, list[Alert]] = {}
    for a in alerts:
        if a.response == "accepted":
            out.setdefault(a.household_id, []).append(a)
    return out
