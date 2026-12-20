"""Daire katılım kodunun güvenli özeti.

Kod 8 karakterdir (31 harfli alfabe, ~2^40 olasılık). Düz SHA-256 bu kadar kısa bir kodda kaba
kuvvetle çözülebilir; bu yüzden sunucuda tutulan gizli anahtarla HMAC-SHA256 alınır
(BK_SECRET_KEY, repoya yazılmaz). Veritabanında yalnızca bu özet durur; kodun kendisi yalnızca
üretildiği anda yöneticiye gösterilir. Karşılaştırma sabit sürelidir.

Not: BK_SECRET_KEY değişirse eski kodların özetleri tutmaz; kodlar yeniden üretilmelidir.
"""

from __future__ import annotations

import hashlib
import hmac

from app.core.codes import normalize_code
from app.core.keys import derive_key

DIGEST_LEN = 64   # hex SHA-256


def hash_join_code(code: str, secret: str) -> str:
    norm = normalize_code(code)
    if norm is None:
        raise ValueError("Geçersiz daire kodu biçimi")
    return hmac.new(derive_key(secret, "join-code"), norm.encode(), hashlib.sha256).hexdigest()


def verify_join_code(code: str, stored_hash: str | None, secret: str) -> bool:
    if not stored_hash:
        return False
    try:
        candidate = hash_join_code(code, secret)
    except ValueError:
        return False
    return hmac.compare_digest(candidate, stored_hash)
