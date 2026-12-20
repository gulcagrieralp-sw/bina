"""D. Öncelik puanı:  S = E × V × Y

  E: hanede beklenen içerideki kişi sayısı (C'den, yalnızca henüz bulunamayan kişiler)
  V: kırılganlık = 1 + 0,5 (bebek/çocuk) + 0,5 (yatalak/engelli) + 0,3 (65+), en fazla 2
  Y: yaşam belirtisi = 2 (yardım lazım) | 1,5 (doğrulanmış ses) | 1,25 (doğrulanmamış tek dış ses) | 1

Sıralama grupları (Bölüm 1.2-1.3):
  0 — içinde 'yardım lazım' olan haneler (telefonsuz kişiyle birlikte en üstte)
  1 — 'haber yok' kişisi olan haneler
  2 — yalnızca 'muhtemelen güvende' kalan haneler: aranmaz, 'teyit bekliyor' etiketiyle sonda
Grup içinde puan büyükten küçüğe; eşit puanda en uzun süredir haber alınamayan öne geçer.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime

from .config import (
    NIGHT_HOURS,
    V_CHILD,
    V_DISABLED,
    V_ELDERLY,
    V_MAX,
    Y_NEEDS_HELP,
    Y_SOUND_UNVERIFIED,
    Y_SOUND_VERIFIED,
)
from ..models.domain import Household, Person, PersonState, Status
from .presence import Guest, baseline, guest_count

UNACCOUNTED = (Status.NEEDS_HELP, Status.NO_NEWS)
# Kırılganlığı artıran özel durumlar (evcil hayvan V'yi etkilemez, yalnızca etiket olarak görünür)
DISABLED_TAGS = {"bedridden", "wheelchair", "oxygen"}

BUCKET_HELP, BUCKET_NO_NEWS, BUCKET_AWAITING = 0, 1, 2


@dataclass(frozen=True)
class LifeSign:
    """'Ses duyuldu' notu. verified: doğrulanmış ya da sakin/ekip kaynaklı (bkz. G)."""

    household_id: str
    verified: bool


@dataclass(frozen=True)
class PriorityItem:
    household_id: str
    label: str
    bucket: int
    score: float
    E: float
    V: float
    Y: float
    missing: int
    reason: str
    last_news_at: datetime | None


def vulnerability(persons: Iterable[Person]) -> float:
    persons = list(persons)
    v = 1.0
    if any(p.age_group in ("baby", "child") for p in persons):
        v += V_CHILD
    if any(DISABLED_TAGS & set(p.special) for p in persons):
        v += V_DISABLED
    if any(p.age_group == "elderly" for p in persons):
        v += V_ELDERLY
    return min(V_MAX, v)


def life_sign_factor(needs_help: bool, signs: Iterable[LifeSign]) -> float:
    if needs_help:
        return Y_NEEDS_HELP
    signs = list(signs)
    if any(s.verified for s in signs):
        return Y_SOUND_VERIFIED
    if signs:
        return Y_SOUND_UNVERIFIED
    return 1.0


def _reason(persons: list[Person], n_guests: int, hour: int, y_needs_help: bool,
            sound: bool, awaiting: bool) -> str:
    if awaiting:
        return "teyit bekliyor"
    parts = [f"{len(persons) + n_guests} kişi"]
    if NIGHT_HOURS[0] <= hour < NIGHT_HOURS[1]:
        parts.append("gece")
    counts = [
        (sum(p.age_group == "baby" for p in persons), "bebek"),
        (sum(p.age_group == "child" for p in persons), "çocuk"),
        (sum(p.age_group == "elderly" for p in persons), "yaşlı"),
        (sum("bedridden" in p.special for p in persons), "yatalak"),
        (sum("wheelchair" in p.special for p in persons), "tekerlekli sandalye"),
        (sum("oxygen" in p.special for p in persons), "oksijen cihazı"),
    ]
    parts += [f"{n} {name}" for n, name in counts if n]
    if any("pet" in p.special for p in persons):
        parts.append("evcil hayvan")
    if n_guests:
        parts.append(f"{n_guests} misafir")
    if y_needs_help:
        parts.append("yardım istedi")
    elif sound:
        parts.append("ses duyuldu")
    return ", ".join(parts)


def priority_list(
    households: Iterable[Household],
    people: Mapping[str, Person],
    states: Mapping[str, PersonState],
    presence_here: Mapping[str, float],
    now: datetime,
    signs: Iterable[LifeSign] = (),
    guests: Iterable[Guest] = (),
) -> list[PriorityItem]:
    """Bir binanın sıralı 'haber alınamayanlar' listesi ve her satırın nedeni.

    presence_here: kişi_id → bu binada olma olasılığı (presence() sonucundan bu bina).
    """
    signs = list(signs)
    guests = list(guests)
    items: list[PriorityItem] = []
    for h in households:
        members = [people[pid] for pid in h.person_ids if pid in people]
        member_states = [states[p.id] for p in members]
        missing = [p for p, s in zip(members, member_states) if s.status in UNACCOUNTED]
        awaiting = [p for p, s in zip(members, member_states) if s.status == Status.PROBABLY_SAFE]
        n_guests = guest_count(guests, h.id, now)
        if not missing and not awaiting and not n_guests:
            continue

        needs_help = any(s.status == Status.NEEDS_HELP for s in member_states)
        hh_signs = [s for s in signs if s.household_id == h.id]
        reports = [s.source.ts for s in member_states if s.source is not None]
        last_news = max(reports) if reports else None

        if missing or n_guests:
            E = sum(presence_here.get(p.id, 0.0) for p in missing) + n_guests * baseline(now.hour)
            V = vulnerability(missing)
            Y = life_sign_factor(needs_help, hh_signs)
            bucket = BUCKET_HELP if needs_help else BUCKET_NO_NEWS
            reason = _reason(missing, n_guests, now.hour, needs_help, bool(hh_signs), False)
            count = len(missing) + n_guests
        else:
            E, V, Y, bucket, count = 0.0, 1.0, 1.0, BUCKET_AWAITING, len(awaiting)
            reason = _reason(awaiting, 0, now.hour, False, False, True)

        items.append(PriorityItem(
            household_id=h.id, label=h.label or h.id, bucket=bucket, score=E * V * Y,
            E=E, V=V, Y=Y, missing=count, reason=reason, last_news_at=last_news,
        ))

    items.sort(key=lambda i: (
        i.bucket, -round(i.score, 9),
        # hiç haber gelmeyen hane en uzun süredir haber alınamayandır; saat dilimine duyarsız
        i.last_news_at is not None, i.last_news_at.timestamp() if i.last_news_at else 0.0,
        i.household_id,
    ))
    return items
