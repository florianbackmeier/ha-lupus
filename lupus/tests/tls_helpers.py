"""Self-signed certificates for the TLS pinning tests."""

from __future__ import annotations

import datetime
import ipaddress
import ssl
from typing import TYPE_CHECKING

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, rsa
from cryptography.x509.oid import NameOID

if TYPE_CHECKING:
    from pathlib import Path


def make_certificate(
    common_name: str = "lupus-test",
    *,
    expired: bool = False,
    rsa_bits: int | None = None,
) -> tuple[str, str]:
    """A self-signed certificate for 127.0.0.1 as (certificate PEM, private key PEM).

    ``expired`` backdates the validity, ``rsa_bits`` uses a (weak) RSA key instead of EC.
    """
    key: ec.EllipticCurvePrivateKey | rsa.RSAPrivateKey = (
        ec.generate_private_key(ec.SECP256R1())
        if rsa_bits is None
        else rsa.generate_private_key(65537, rsa_bits)
    )
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, common_name)])
    now = datetime.datetime.now(datetime.UTC)
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(days=400 if expired else 1))
        .not_valid_after(now - datetime.timedelta(days=30 if expired else -30))
        .add_extension(
            x509.SubjectAlternativeName(
                [
                    x509.IPAddress(ipaddress.ip_address("127.0.0.1")),
                    x509.DNSName("localhost"),
                ]
            ),
            critical=False,
        )
        .sign(key, hashes.SHA256())
    )
    cert_pem = cert.public_bytes(serialization.Encoding.PEM).decode()
    key_pem = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode()
    return cert_pem, key_pem


def server_context(folder: Path, cert_pem: str, key_pem: str) -> ssl.SSLContext:
    """A server-side context presenting the given certificate."""
    cert_file = folder / "server.pem"
    key_file = folder / "server.key"
    cert_file.write_text(cert_pem)
    key_file.write_text(key_pem)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    # A weak test certificate (RSA-1024) must load: panels ship such certificates.
    context.set_ciphers("DEFAULT:@SECLEVEL=0")
    context.load_cert_chain(cert_file, key_file)
    return context
