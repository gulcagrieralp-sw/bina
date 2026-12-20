"""F. Şehir öncelik haritası (ekip paneli).

Kayıtlı bina puanı = haber alınamayan hanelerin S toplamı × (doğrulanmış ağır hasar /
çöktü varsa 1,5). Kayıtsız bina olayları ayrı katmandır (bkz. G). Her satırın yanında ham
sayılar yazar; koordinatör tek bir puana körü körüne güvenmez.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from .config import CITY_DAMAGE_MULTIPLIER
from .external import DAMAGE_LABEL_TR, UnregisteredEvent
from .priority import BUCKET_AWAITING, PriorityItem


@dataclass(frozen=True)
class BuildingInput:
    building_id: str
    name: str
    lat: float
    lon: float
    priority: tuple[PriorityItem, ...]
    damage: str | None          # doğrulanmış en ağır hasar (verified_damage)
    report_count: int


@dataclass(frozen=True)
class CityItem:
    id: str
    kind: str                   # registered | unregistered
    name: str
    lat: float
    lon: float
    score: float
    missing: int | None
    damage: str | None
    note: str


def _damage_text(damage: str | None) -> str:
    return f"hasar: {DAMAGE_LABEL_TR[damage]}" if damage else "hasar bildirimi yok"


def city_ranking(
    buildings: Iterable[BuildingInput],
    unregistered: Iterable[UnregisteredEvent] = (),
) -> list[CityItem]:
    items: list[CityItem] = []
    for b in buildings:
        searching = [p for p in b.priority if p.bucket != BUCKET_AWAITING]
        s = sum(p.score for p in searching)
        if b.damage:
            s *= CITY_DAMAGE_MULTIPLIER
        missing = sum(p.missing for p in searching)
        note = f"{missing} kişiden haber yok, {_damage_text(b.damage)}, {b.report_count} bildirim"
        items.append(CityItem(b.building_id, "registered", b.name, b.lat, b.lon, s, missing, b.damage, note))
    for e in unregistered:
        state = "doğrulanmış" if e.verified else "doğrulanmamış"
        note = (f"bilgi dışarıdan, sakin sayısı bilinmiyor; {_damage_text(e.damage)}, "
                f"{state}, {e.report_count} bildirim" + (", ses var" if e.sound else ""))
        items.append(CityItem(e.id, "unregistered", "Kayıtsız bina", e.lat, e.lon, e.score, None, e.damage, note))
    items.sort(key=lambda i: (-round(i.score, 9), i.kind, i.id))
    return items
