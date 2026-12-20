"""Saat. Sunucu ve veritabanı UTC kullanır (değişiklik notu 2, 2.1). Saat dilimine bağlı
tek hesap (gece/gündüz başlangıç olasılığı, takvim günü) Türkiye saatiyle yapılır.

Demo için saat dondurulabilir ya da belirli bir andan akıtılabilir: /demo/reset saati
seed.json'daki demo anına (04:17 Türkiye saati) getirir, böylece demo her seferinde aynı oynar.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

UTC = timezone.utc
TR = timezone(timedelta(hours=3))   # 2016'dan beri yaz saati yok

_frozen: datetime | None = None
_offset = timedelta(0)


def now() -> datetime:
    """Şimdiki an, UTC ve saat dilimli."""
    if _frozen is not None:
        return _frozen
    return datetime.now(UTC) + _offset


def local(dt: datetime) -> datetime:
    """Türkiye saatine çevirir (gösterim ve saat dilimli hesaplar için)."""
    return as_utc(dt).astimezone(TR)


def as_utc(dt: datetime) -> datetime:
    """Saat dilimi verilmemiş zaman Türkiye saati sayılır; sonuç UTC, saniye hassasiyetinde."""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=TR)
    return dt.astimezone(UTC).replace(microsecond=0)


def freeze(at: datetime | None) -> None:
    global _frozen, _offset
    _frozen = as_utc(at) if at is not None else None
    if at is None:
        _offset = timedelta(0)


def start_from(at: datetime) -> None:
    """Saati 'at' anından itibaren akacak şekilde kaydırır (canlı demo)."""
    global _frozen, _offset
    _frozen = None
    _offset = as_utc(at) - datetime.now(UTC)


def advance(delta: timedelta) -> None:
    global _frozen, _offset
    if _frozen is not None:
        _frozen += delta
    else:
        _offset += delta
