"""C. Binada olma olasılığı (birden fazla binada yaşayanlar dahil).

Her kişi ve her kayıtlı bina için başlangıç olasılığı alınır, izinli sinyallerle log-odds
üzerinden güncellenir:   logit(p) = logit(p0) + Σ w_k
Sonra kişinin aynı anda iki binada olamayacağı kuralı uygulanır: toplam 1'i geçerse orantılı
küçültülür, kalan kısım 'dışarıda' olasılığıdır.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from math import exp, log

from .config import (
    BASELINE_BY_HOUR,
    OTHER_BUILDING_BASELINE,
    SELECTION_FRESH_DAYS,
    SIGNAL_WEIGHTS,
)
from ..models.domain import Status


@dataclass(frozen=True)
class Registration:
    """Kişinin kayıtlı olduğu bir bina (kisi_binalari)."""

    building_id: str
    household_id: str
    label: str = ""                                  # "Yurt", "Ev"
    calendar_weekdays: frozenset[int] | None = None  # 0=Pzt..6=Paz, "genelde burada"


@dataclass(frozen=True)
class Placement:
    """'Şu an neredesin?' seçimi."""

    mode: str = "building"          # building | guest | away
    building_id: str | None = None
    selected_at: datetime | None = None
    until: datetime | None = None   # misafir / uzaktayım bitişi


@dataclass(frozen=True)
class Guest:
    household_id: str
    count: int
    until: datetime
    person_id: str | None = None


def logit(p: float) -> float:
    return log(p / (1 - p))


def sigmoid(x: float) -> float:
    return 1 / (1 + exp(-x))


def baseline(hour: int) -> float:
    for start, end, p0 in BASELINE_BY_HOUR:
        if start <= hour < end:
            return p0
    raise ValueError(f"geçersiz saat: {hour}")


def _active(placement: Placement, now: datetime) -> bool:
    return placement.until is None or placement.until > now


def home_building(regs: list[Registration], placement: Placement, now: datetime) -> str | None:
    """Başlangıç değerini (0,90/0,50/0,80) alacak bina; diğerleri 0,03 alır."""
    ids = {r.building_id for r in regs}
    if len(ids) == 1:
        return next(iter(ids))
    selected = placement.building_id if placement.building_id in ids else None
    fresh = selected is not None and (
        (placement.selected_at is not None
         and now - placement.selected_at <= timedelta(days=SELECTION_FRESH_DAYS))
        or (placement.until is not None and placement.until > now)
    )
    if selected and fresh:
        return selected
    by_calendar = sorted(
        r.building_id for r in regs
        if r.calendar_weekdays is not None and now.weekday() in r.calendar_weekdays
    )
    if selected and by_calendar and selected not in by_calendar:
        return by_calendar[0]          # eski seçim takvimle çelişiyor: takvim esas
    if selected:
        return selected
    return by_calendar[0] if by_calendar else None


def presence(
    regs: Iterable[Registration],
    placement: Placement,
    signals: Mapping[str, Iterable[str]],
    now: datetime,
    status: Status | None = None,
) -> dict[str, float]:
    """Kişinin her kayıtlı binada bulunma olasılığı (toplam ≤ 1).

    signals: bina_id → o bina için gelen sinyal adları (config.SIGNAL_WEIGHTS anahtarları).
    status: birleştirilmiş durum. Güvende / dışarıda → 0; yardım lazım → en olası binada 1.
    """
    regs = list(regs)
    buildings = sorted({r.building_id for r in regs})
    if not buildings:
        return {}
    if status in (Status.SAFE, Status.OUTSIDE):
        return {b: 0.0 for b in buildings}

    guest_active = placement.mode == "guest" and _active(placement, now)
    away_active = placement.mode == "away" and _active(placement, now)
    home = None if guest_active else home_building(regs, placement, now)

    raw: dict[str, float] = {}
    for b in buildings:
        if guest_active:
            p0 = OTHER_BUILDING_BASELINE
        elif home is None or b == home:
            p0 = baseline(now.hour)
        else:
            p0 = OTHER_BUILDING_BASELINE
        lo = logit(p0)
        lo += sum(SIGNAL_WEIGHTS[s] for s in signals.get(b, ()) if s in SIGNAL_WEIGHTS)
        if away_active:
            lo += SIGNAL_WEIGHTS["away_mode"]
        raw[b] = sigmoid(lo)

    total = sum(raw.values())
    if total > 1:
        raw = {b: p / total for b, p in raw.items()}

    if status == Status.NEEDS_HELP:
        top = max(buildings, key=lambda b: (raw[b], b))
        return {b: (1.0 if b == top else 0.0) for b in buildings}
    return raw


def guest_count(guests: Iterable[Guest], household_id: str, now: datetime) -> int:
    """Süresi dolmamış, uygulamayı kullanmayan misafir sayısı."""
    return sum(
        g.count for g in guests
        if g.household_id == household_id and g.until > now and g.person_id is None
    )
