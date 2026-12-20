"""G. Bina dışından bildirim doğrulama.

  1. Konum: bildiren cihaz binaya 150 m'den yakın olmalı. Uzaktan yalnızca kişinin kendi
     durumu ve yakın beyanı gönderilebilir.
  2. Zaman: yalnızca tetiklenmiş bir yoklama sırasında ya da resmi deprem bildiriminden
     sonraki 72 saatte kabul edilir.
  3. Doğrulama: tek dış bildirim 'doğrulanmamış'; aynı bina için 10 dk içinde en az 2 farklı
     cihazdan aynı türde bildirim ya da bir sakin/ekip onayı gelirse 'doğrulanmış'.
  4. Yaşam belirtisi ağırlığı: doğrulanmamış tek ses Y=1,25; doğrulanmış ya da sakin/ekip 1,5.
  5. Kötüye kullanım: bir cihaz 10 dakikada en fazla 5 dış bildirim; aşanlar işaretlenir.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta

from .config import (
    DAMAGE_LEVEL_SCORE,
    EXTERNAL_MAX_DISTANCE_M,
    EXTERNAL_RATE_LIMIT,
    EXTERNAL_RATE_WINDOW_MIN,
    EXTERNAL_VERIFY_MIN_DEVICES,
    EXTERNAL_VERIFY_WINDOW_MIN,
    EXTERNAL_WINDOW_AFTER_QUAKE_H,
    SOUND_MULTIPLIER,
    UNREGISTERED_CLUSTER_M,
    VERIFIED_MULTIPLIER,
)
from ..models.domain import Household
from .geo import haversine_m
from .priority import LifeSign

HEAVY_DAMAGE = "heavy_damage"
PARTIAL_COLLAPSE = "partial_collapse"
TOTAL_COLLAPSE = "total_collapse"
SOUND_HEARD = "sound_heard"
PERSON_RESCUED = "person_rescued"
SEEN_OUTSIDE = "seen_outside"
SELF_STATUS = "self_status"
RELATIVE_STATUS = "relative_status"

DAMAGE_KINDS = (HEAVY_DAMAGE, PARTIAL_COLLAPSE, TOTAL_COLLAPSE)
REMOTE_ALLOWED = {SELF_STATUS, RELATIVE_STATUS}
TRUSTED_SOURCES = {"resident", "team"}

DAMAGE_LABEL_TR = {
    HEAVY_DAMAGE: "ağır hasar",
    PARTIAL_COLLAPSE: "kısmen çöktü",
    TOTAL_COLLAPSE: "tamamen çöktü",
}


@dataclass(frozen=True)
class ExternalReport:
    id: str
    device_id: str
    kind: str
    ts: datetime
    lat: float
    lon: float
    building_id: str | None = None     # None → kayıtsız bina olayı
    source: str = "outside"            # outside | resident | team
    floor: int | None = None
    facade: str | None = None
    count: int | None = None           # 'kişi çıkarıldı' sayısı


@dataclass(frozen=True)
class Validation:
    ok: bool
    reason: str = ""


def validate(
    report: ExternalReport,
    building_lat: float | None,
    building_lon: float | None,
    now: datetime,
    rollcall_active: bool,
    last_official_quake: datetime | None,
) -> Validation:
    """Kural 1 ve 2. Kayıtsız bina olayında bina konumu yoktur; konum kuralı atlanır."""
    in_window = rollcall_active or (
        last_official_quake is not None
        and timedelta(0) <= now - last_official_quake <= timedelta(hours=EXTERNAL_WINDOW_AFTER_QUAKE_H)
    )
    if not in_window:
        return Validation(False, "Bina dışından bildirim yalnızca deprem sonrası ya da yoklama sırasında alınır")
    if report.kind not in REMOTE_ALLOWED and building_lat is not None and building_lon is not None:
        d = haversine_m(report.lat, report.lon, building_lat, building_lon)
        if d > EXTERNAL_MAX_DISTANCE_M:
            return Validation(False, "Binaya yakın olmalısınız")
    return Validation(True)


def flagged_ids(reports: Iterable[ExternalReport]) -> set[str]:
    """Kural 5: aynı cihazın 10 dk içindeki 6. ve sonraki dış bildirimleri işaretlenir."""
    by_device: dict[str, list[ExternalReport]] = defaultdict(list)
    for r in {r.id: r for r in reports}.values():
        if r.source == "outside":
            by_device[r.device_id].append(r)
    window = timedelta(minutes=EXTERNAL_RATE_WINDOW_MIN)
    out: set[str] = set()
    for items in by_device.values():
        items.sort(key=lambda r: (r.ts, r.id))
        for i, r in enumerate(items):
            recent = [x for x in items[:i] if r.ts - x.ts < window]
            if len(recent) >= EXTERNAL_RATE_LIMIT:
                out.add(r.id)
    return out


def is_verified(report: ExternalReport, group: Iterable[ExternalReport]) -> bool:
    """Kural 3. group: aynı bina (ya da aynı kayıtsız bina kümesi) için gelen bildirimler."""
    if report.source in TRUSTED_SOURCES:
        return True
    window = timedelta(minutes=EXTERNAL_VERIFY_WINDOW_MIN)
    devices = {report.device_id}
    for other in group:
        if other.kind != report.kind:
            continue
        if other.source in TRUSTED_SOURCES and abs(other.ts - report.ts) <= window:
            return True
        if abs(other.ts - report.ts) <= window:
            devices.add(other.device_id)
    return len(devices) >= EXTERNAL_VERIFY_MIN_DEVICES


def _clean(reports: Iterable[ExternalReport]) -> list[ExternalReport]:
    unique = list({r.id: r for r in reports}.values())
    flagged = flagged_ids(unique)
    return [r for r in unique if r.id not in flagged]


def verified_damage(reports: Iterable[ExternalReport]) -> str | None:
    """Bir bina için doğrulanmış en ağır hasar türü (A ve F kullanır)."""
    group = [r for r in _clean(reports) if r.kind in DAMAGE_KINDS]
    verified = [r.kind for r in group if is_verified(r, group)]
    if not verified:
        return None
    return max(verified, key=lambda k: DAMAGE_LEVEL_SCORE[k])


def life_signs(reports: Iterable[ExternalReport], households: Iterable[Household]) -> list[LifeSign]:
    """'Ses duyuldu' bildirimlerini kat ve cepheye göre hanelere bağlar (D'deki Y)."""
    group = [r for r in _clean(reports) if r.kind == SOUND_HEARD]
    out: list[LifeSign] = []
    for h in households:
        matches = [
            r for r in group
            if r.floor == h.floor and (r.facade is None or r.facade == h.facade)
        ]
        if matches:
            out.append(LifeSign(h.id, verified=any(is_verified(r, group) for r in matches)))
    return out


@dataclass(frozen=True)
class UnregisteredEvent:
    id: str                  # kümenin ilk bildiriminin id'si
    lat: float
    lon: float
    damage: str | None
    verified: bool
    sound: bool
    report_count: int
    score: float


def unregistered_events(reports: Iterable[ExternalReport]) -> list[UnregisteredEvent]:
    """Kayıtsız bina olaylarını yakınlığa göre kümeler ve puanlar:
    puan = hasar seviyesi × doğrulama çarpanı (1,5 / 1) × (ses varsa 1,5)."""
    items = sorted((r for r in _clean(reports) if r.building_id is None), key=lambda r: (r.ts, r.id))
    clusters: list[list[ExternalReport]] = []
    for r in items:
        for c in clusters:
            if haversine_m(r.lat, r.lon, c[0].lat, c[0].lon) <= UNREGISTERED_CLUSTER_M:
                c.append(r)
                break
        else:
            clusters.append([r])

    events = []
    for c in clusters:
        damages = [r for r in c if r.kind in DAMAGE_KINDS]
        sounds = [r for r in c if r.kind == SOUND_HEARD]
        verified_d = [r.kind for r in damages if is_verified(r, damages)]
        damage = max((r.kind for r in damages), key=lambda k: DAMAGE_LEVEL_SCORE[k], default=None)
        if verified_d:
            damage = max(verified_d, key=lambda k: DAMAGE_LEVEL_SCORE[k])
        verified = bool(verified_d)
        base = DAMAGE_LEVEL_SCORE.get(damage, 0.0) if damage else 0.0
        score = base * (VERIFIED_MULTIPLIER if verified else 1.0) * (SOUND_MULTIPLIER if sounds else 1.0)
        events.append(UnregisteredEvent(
            id=c[0].id, lat=c[0].lat, lon=c[0].lon, damage=damage, verified=verified,
            sound=bool(sounds), report_count=len(c), score=score,
        ))
    return events
