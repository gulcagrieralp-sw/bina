"""Adres anahtarı (1.9) ve daire kodu (8 karakter, tahmin edilemez)."""

from __future__ import annotations

import re
import secrets

# Karışan karakterler yok: 0/O, 1/I/L
CODE_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
CODE_LEN = 8

_TR_FOLD = str.maketrans({
    "ç": "c", "ğ": "g", "ı": "i", "ö": "o", "ş": "s", "ü": "u", "â": "a", "î": "i", "û": "u",
})
_ABBREV = [
    (r"\bmah(alle(si)?)?\b\.?|\bmh\b\.?", "mahallesi"),
    (r"\bcad(de(si)?)?\b\.?|\bcd\b\.?", "caddesi"),
    (r"\bsok(ak|agi)?\b\.?|\bsk\b\.?", "sokak"),
    (r"\bbulv(ar(i)?)?\b\.?|\bblv\b\.?", "bulvari"),
]


def tr_lower(s: str) -> str:
    return s.replace("I", "ı").replace("İ", "i").lower()


def normalize_part(s: str) -> str:
    s = tr_lower(s).translate(_TR_FOLD)
    s = re.sub(r"[^\w\s/-]", " ", s)
    for pattern, repl in _ABBREV:
        s = re.sub(pattern, repl, s)
    return re.sub(r"\s+", " ", s).strip()


def normalize_door(s: str) -> str:
    s = normalize_part(s)
    s = re.sub(r"^(no|numara)\s*", "", s)
    return s.replace(" ", "")


def address_key(province: str, district: str, neighborhood: str, street: str, door_no: str) -> str:
    """İl, ilçe, mahalle, sokak ve kapı no normalleştirilip birleştirilir."""
    # "Kemalpaşa", "Kemalpaşa Mah." ve "KEMALPAŞA MAHALLESİ" aynı mahalledir
    hood = re.sub(r"\s*mahallesi$", "", normalize_part(neighborhood))
    return "|".join([
        normalize_part(province),
        normalize_part(district),
        hood,
        normalize_part(street),
        normalize_door(door_no),
    ])


def new_invite_code() -> str:
    raw = "".join(secrets.choice(CODE_ALPHABET) for _ in range(CODE_LEN))
    return f"{raw[:4]}-{raw[4:]}"


def normalize_code(s: str) -> str | None:
    """Kullanıcının yazdığı kodu karşılaştırılabilir hâle getirir; biçim yanlışsa None."""
    raw = re.sub(r"[\s-]", "", s.upper())
    if len(raw) != CODE_LEN or any(c not in CODE_ALPHABET for c in raw):
        return None
    return f"{raw[:4]}-{raw[4:]}"
