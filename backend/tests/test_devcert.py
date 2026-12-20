"""Yerel ağ demosu sertifikası: istenen IP'ler sertifikada, anahtar sertifikayla eşleşiyor."""

import ipaddress

from cryptography import x509
from cryptography.hazmat.primitives import serialization

from app.core.devcert import make_cert


def test_cert_covers_lan_ip_and_localhost(tmp_path):
    cert_path, key_path = make_cert(["192.168.1.246"], out=tmp_path)
    cert = x509.load_pem_x509_certificate(cert_path.read_bytes())
    san = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    assert ipaddress.ip_address("192.168.1.246") in san.get_values_for_type(x509.IPAddress)
    assert "localhost" in san.get_values_for_type(x509.DNSName)
    key = serialization.load_pem_private_key(key_path.read_bytes(), password=None)
    assert key.public_key().public_numbers() == cert.public_key().public_numbers()
