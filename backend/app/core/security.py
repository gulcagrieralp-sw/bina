"""Cihaz kimliği, bildirim imzası ve oturum belirteçleri.

- Telefon ilk açılışta WebCrypto ile ECDSA P-256 anahtar çifti üretir. Cihaz kimliği açık
  anahtarın özetidir; gizli anahtar telefondan çıkmaz.
- Her bildirim bu anahtarla imzalanır (Bölüm 1.5). WebCrypto imzası ham r||s (64 bayt) gelir.
- Oturum belirteçleri sunucunun gizli anahtarıyla HMAC'lenir; tablo gerektirmez.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from datetime import datetime

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature


def b64u(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def b64u_decode(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


# --- Cihaz anahtarı ----------------------------------------------------------------

def canonical_jwk(jwk: dict) -> dict:
    if jwk.get("kty") != "EC" or jwk.get("crv") != "P-256" or not jwk.get("x") or not jwk.get("y"):
        raise ValueError("Cihaz anahtarı ECDSA P-256 (JWK) olmalı")
    return {"crv": "P-256", "kty": "EC", "x": jwk["x"], "y": jwk["y"]}


def device_id_from_jwk(jwk: dict) -> str:
    """RFC 7638 JWK parmak izi; cihaz kimliği olarak kullanılır."""
    c = canonical_jwk(jwk)
    digest = hashlib.sha256(json.dumps(c, separators=(",", ":"), sort_keys=True).encode()).digest()
    return "dev-" + b64u(digest)[:22]


def _public_key(jwk: dict) -> ec.EllipticCurvePublicKey:
    c = canonical_jwk(jwk)
    x = int.from_bytes(b64u_decode(c["x"]), "big")
    y = int.from_bytes(b64u_decode(c["y"]), "big")
    return ec.EllipticCurvePublicNumbers(x, y, ec.SECP256R1()).public_key()


def verify_signature(jwk: dict, message: str, signature_b64u: str) -> bool:
    try:
        raw = b64u_decode(signature_b64u)
        if len(raw) == 64:  # WebCrypto: r||s
            sig = encode_dss_signature(int.from_bytes(raw[:32], "big"), int.from_bytes(raw[32:], "big"))
        else:               # DER
            sig = raw
        _public_key(jwk).verify(sig, message.encode(), ec.ECDSA(hashes.SHA256()))
        return True
    except (InvalidSignature, ValueError, TypeError):
        return False


def report_message(report_id: str, subject_id: str, status: str, reporter_self_status: str | None,
                   ts: datetime) -> str:
    """İmzalanan metin. İstemci aynı biçimi üretir. ts UTC, saniye hassasiyetinde, 'Z' ile:
    2026-12-20T01:17:00Z (saat dilimsiz gönderilen zaman Türkiye saati sayılır)."""
    from .clock import as_utc

    return "|".join([report_id, subject_id, status, reporter_self_status or "",
                     as_utc(ts).strftime("%Y-%m-%dT%H:%M:%SZ")])


# Testler ve simülatör için: Python tarafında anahtar üretip imzalama
def generate_keypair() -> tuple[ec.EllipticCurvePrivateKey, dict]:
    key = ec.generate_private_key(ec.SECP256R1())
    nums = key.public_key().public_numbers()
    jwk = {"kty": "EC", "crv": "P-256",
           "x": b64u(nums.x.to_bytes(32, "big")), "y": b64u(nums.y.to_bytes(32, "big"))}
    return key, jwk


def sign(key: ec.EllipticCurvePrivateKey, message: str) -> str:
    from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature

    r, s = decode_dss_signature(key.sign(message.encode(), ec.ECDSA(hashes.SHA256())))
    return b64u(r.to_bytes(32, "big") + s.to_bytes(32, "big"))


# --- Oturum belirteci --------------------------------------------------------------

def make_token(secret: str, kind: str, subject: str, ttl_sec: int) -> str:
    body = b64u(json.dumps({"k": kind, "s": subject, "e": int(time.time()) + ttl_sec}).encode())
    mac = hmac.new(secret.encode(), body.encode(), hashlib.sha256).digest()
    return f"{body}.{b64u(mac)}"


def read_token(secret: str, token: str, kind: str) -> str | None:
    try:
        body, mac = token.split(".")
        expected = hmac.new(secret.encode(), body.encode(), hashlib.sha256).digest()
        if not hmac.compare_digest(expected, b64u_decode(mac)):
            return None
        data = json.loads(b64u_decode(body))
        if data["k"] != kind or data["e"] < time.time():
            return None
        return data["s"]
    except (ValueError, KeyError, json.JSONDecodeError):
        return None


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()
