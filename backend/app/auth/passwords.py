"""Şifre özeti: scrypt (Python standart kütüphanesi, ek bağımlılık yok).

Düz şifre hiçbir yerde saklanmaz ve kayda yazılmaz. Saklanan biçim:
    scrypt$<n>$<r>$<p>$<tuz-b64>$<özet-b64>
Parametreler değişirse eski özetler okunmaya devam eder; needs_rehash() girişte yenilemeyi söyler.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets

N, R, P = 2**14, 8, 1        # ~16 MiB bellek; OWASP'ın scrypt için asgari önerisi
DKLEN = 32
SALT_LEN = 16
MIN_LEN, MAX_LEN = 8, 128    # Flutter formu da en az 8 ister


class WeakPassword(ValueError):
    pass


def check_policy(password: str) -> None:
    if len(password) < MIN_LEN:
        raise WeakPassword(f"Şifre en az {MIN_LEN} karakter olmalıdır.")
    if len(password) > MAX_LEN:
        raise WeakPassword(f"Şifre en fazla {MAX_LEN} karakter olabilir.")
    if password.strip() == "":
        raise WeakPassword("Şifre yalnızca boşluktan oluşamaz.")


def _b64(b: bytes) -> str:
    return base64.b64encode(b).decode()


def _scrypt(password: str, salt: bytes, n: int, r: int, p: int) -> bytes:
    return hashlib.scrypt(password.encode(), salt=salt, n=n, r=r, p=p, dklen=DKLEN,
                          maxmem=128 * r * n * 2)


def hash_password(password: str) -> str:
    check_policy(password)
    salt = secrets.token_bytes(SALT_LEN)
    return f"scrypt${N}${R}${P}${_b64(salt)}${_b64(_scrypt(password, salt, N, R, P))}"


def verify_password(password: str, stored: str | None) -> bool:
    if not stored or len(password) > MAX_LEN:
        return False
    try:
        algo, n, r, p, salt, digest = stored.split("$")
        if algo != "scrypt":
            return False
        got = _scrypt(password, base64.b64decode(salt), int(n), int(r), int(p))
        return hmac.compare_digest(got, base64.b64decode(digest))
    except (ValueError, TypeError):
        return False


def needs_rehash(stored: str) -> bool:
    return not stored.startswith(f"scrypt${N}${R}${P}$")


# Kullanıcı yoksa da aynı süreyi harcamak için (e-posta varlığı zamanlamayla anlaşılmasın)
DUMMY_HASH = f"scrypt${N}${R}${P}${_b64(b'0' * SALT_LEN)}${_b64(b'0' * DKLEN)}"
