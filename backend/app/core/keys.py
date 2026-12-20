"""Amaca göre ayrılmış anahtarlar.

Tek bir BK_SECRET_KEY'den her kullanım için ayrı bir HMAC anahtarı türetilir; böylece örneğin
bir erişim belirteci imzası daire kodu özeti yerine geçemez (alan ayrımı).
"""

from __future__ import annotations

import hashlib
import hmac


def derive_key(secret: str, purpose: str) -> bytes:
    return hmac.new(secret.encode(), f"bina-karti/{purpose}".encode(), hashlib.sha256).digest()
