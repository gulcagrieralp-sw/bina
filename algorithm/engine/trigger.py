"""A. Tetikleme: yoklama ne zaman başlar.

Aşağıdakilerden herhangi biri olursa bina için yoklama başlar:
  1. Resmi bildirim: büyüklük ve binaya uzaklık eşiği aşıldıysa.
  2. Telefon sarsıntısı: aynı binadaki en az 2 telefon 10 saniye içinde.
  3. Doğrulanmış hasar bildirimi: en az 2 farklı cihazdan 'ağır hasar' / 'çöktü' (bkz. G).
  4. Elle: yönetici tatbikat ya da gerçek durum için başlattı.
Aynı bina için 30 dakika içinde ikinci yoklama açılmaz.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta

from .config import QUAKE_DISTANCE_RULES, ROLLCALL_COOLDOWN_MIN, SHAKE_MIN_DEVICES, SHAKE_WINDOW_SEC
from .external import ExternalReport, verified_damage
from .geo import haversine_m


@dataclass(frozen=True)
class QuakeNotice:
    magnitude: float
    lat: float
    lon: float
    ts: datetime


@dataclass(frozen=True)
class ShakeSignal:
    device_id: str
    ts: datetime


@dataclass(frozen=True)
class TriggerDecision:
    start: bool
    kind: str | None = None        # official | shake | damage | manual
    reason: str = ""


def quake_reaches(magnitude: float, distance_km: float) -> bool:
    for lo, hi, max_km in QUAKE_DISTANCE_RULES:
        if lo <= magnitude < hi:
            return distance_km <= max_km
    return False


def shake_detected(shakes: Iterable[ShakeSignal]) -> bool:
    items = sorted(shakes, key=lambda s: s.ts)
    window = timedelta(seconds=SHAKE_WINDOW_SEC)
    for i, s in enumerate(items):
        devices = {x.device_id for x in items[i:] if x.ts - s.ts <= window}
        if len(devices) >= SHAKE_MIN_DEVICES:
            return True
    return False


def evaluate(
    building_lat: float,
    building_lon: float,
    now: datetime,
    quakes: Iterable[QuakeNotice] = (),
    shakes: Iterable[ShakeSignal] = (),
    damage_reports: Iterable[ExternalReport] = (),
    manual: bool = False,
    last_rollcall_start: datetime | None = None,
) -> TriggerDecision:
    if last_rollcall_start is not None and now - last_rollcall_start < timedelta(minutes=ROLLCALL_COOLDOWN_MIN):
        return TriggerDecision(False, None, "Bu bina için yoklama zaten açık")
    if manual:
        return TriggerDecision(True, "manual", "Yönetici başlattı")
    for q in quakes:
        km = haversine_m(q.lat, q.lon, building_lat, building_lon) / 1000
        if quake_reaches(q.magnitude, km):
            return TriggerDecision(True, "official", f"{q.magnitude:.1f} büyüklüğünde deprem, {km:.0f} km")
    if shake_detected(shakes):
        return TriggerDecision(True, "shake", "Binadaki telefonlar sarsıntı algıladı")
    damage = verified_damage(damage_reports)
    if damage:
        return TriggerDecision(True, "damage", "Doğrulanmış hasar bildirimi")
    return TriggerDecision(False)
