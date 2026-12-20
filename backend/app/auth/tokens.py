"""Belirteçler.

- Erişim belirteci (access): kısa ömürlü, imzalı (HMAC-SHA256), sunucuda saklanmaz.
  İçinde: kullanıcı, rol, oturum kimliği, bitiş zamanı. Her istekte oturumun iptal edilmediği
  ve kullanıcının aktif olduğu ayrıca veritabanından denetlenir (deps.py).
  Biçim: "bk1.<gövde-b64url>.<imza-b64url>". Eski prototipin belirteçleriyle karışmaz.
- Yenileme belirteci (refresh): rastgele 256 bit, yalnızca SHA-256 özeti saklanır
  (yüksek entropili olduğu için yavaş özet gerekmez). Her yenilemede değişir (rotation).
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import time
from dataclasses import dataclass

from app.core.keys import derive_key

PREFIX = "bk1"


@dataclass(frozen=True)
class AccessClaims:
    user_id: str
    role: str
    session_id: str
    expires_at: int


def _b64u(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def _b64u_dec(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def _mac(secret: str, body: str) -> bytes:
    return hmac.new(derive_key(secret, "access-token"), f"{PREFIX}.{body}".encode(),
                    hashlib.sha256).digest()


def make_access_token(secret: str, user_id: str, role: str, session_id: str, ttl_sec: int,
                      now: float | None = None) -> tuple[str, int]:
    exp = int((now if now is not None else time.time()) + ttl_sec)
    body = _b64u(json.dumps({"sub": user_id, "role": role, "sid": session_id, "exp": exp},
                            separators=(",", ":")).encode())
    return f"{PREFIX}.{body}.{_b64u(_mac(secret, body))}", exp


def read_access_token(secret: str, token: str, now: float | None = None) -> AccessClaims | None:
    try:
        prefix, body, mac = token.split(".")
        if prefix != PREFIX or not hmac.compare_digest(_mac(secret, body), _b64u_dec(mac)):
            return None
        data = json.loads(_b64u_dec(body))
        if int(data["exp"]) < (now if now is not None else time.time()):
            return None
        return AccessClaims(str(data["sub"]), str(data["role"]), str(data["sid"]), int(data["exp"]))
    except (ValueError, KeyError, TypeError, json.JSONDecodeError):
        return None


def new_refresh_token() -> str:
    return secrets.token_urlsafe(32)


def hash_refresh_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()
