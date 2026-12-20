"""Yerel ağ demosu için kendinden imzalı HTTPS sertifikası.

Tarayıcılar WebCrypto'yu (cihaz anahtarı, şifreli kuyruk) yalnızca güvenli bağlamda açar:
https:// ya da localhost. Telefon laptopa http://192.168.x.x ile bağlanırsa anahtar üretilemez.
Bu komut laptopun yerel IP adresleri için bir sertifika üretir; telefon ilk açılışta bir kez
"Gelişmiş → devam et" der.

    python -m app.core.devcert            # data/certs/dev-cert.pem, dev-key.pem
    python -m app.core.devcert --ip 10.0.0.5

Sertifika ve anahtar git'e girmez (data/certs/ .gitignore'da). Yalnızca demo içindir."""

from __future__ import annotations

import argparse
import ipaddress
import socket
from datetime import datetime, timedelta, timezone
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

from app.core.db import ROOT

CERT_DIR = ROOT / "data" / "certs"


def lan_ips() -> list[str]:
    """Laptopun yerel ağ IPv4 adresleri (internet gerekmez)."""
    ips: set[str] = set()
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ips.add(info[4][0])
    except OSError:
        pass
    try:  # varsayılan çıkış arayüzü; paket gönderilmez
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("10.255.255.255", 1))
            ips.add(s.getsockname()[0])
    except OSError:
        pass
    return sorted(ip for ip in ips if not ip.startswith("127.") and not ip.startswith("169.254."))


def make_cert(ips: list[str], out: Path = CERT_DIR, days: int = 365) -> tuple[Path, Path]:
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Bina Karti demo")])
    now = datetime.now(timezone.utc)
    san = [x509.DNSName("localhost"), x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]
    san += [x509.IPAddress(ipaddress.ip_address(ip)) for ip in ips]
    cert = (
        x509.CertificateBuilder()
        .subject_name(name).issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=5))
        .not_valid_after(now + timedelta(days=days))
        .add_extension(x509.SubjectAlternativeName(san), critical=False)
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(x509.ExtendedKeyUsage([x509.oid.ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
        .sign(key, hashes.SHA256())
    )
    out.mkdir(parents=True, exist_ok=True)
    cert_path, key_path = out / "dev-cert.pem", out / "dev-key.pem"
    cert_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    key_path.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                           serialization.NoEncryption()))
    return cert_path, key_path


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--ip", action="append", default=[], help="ek IP adresi (birden çok verilebilir)")
    p.add_argument("--port", type=int, default=8000)
    a = p.parse_args()
    ips = sorted(set(lan_ips()) | set(a.ip))
    cert, key = make_cert(ips)
    print(f"Sertifika: {cert}\nAnahtar:   {key}")
    print("Başlat:    ..\\.venv\\Scripts\\uvicorn main:app --host 0.0.0.0 --port "
          f"{a.port} --ssl-certfile ..\\data\\certs\\dev-cert.pem --ssl-keyfile ..\\data\\certs\\dev-key.pem")
    for ip in ["localhost", *ips]:
        print(f"Adres:     https://{ip}:{a.port}")


if __name__ == "__main__":
    main()
