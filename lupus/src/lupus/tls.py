"""Pinning of a panel's self-signed certificate (trust on first use)."""

import asyncio
import contextlib
import hashlib
import ssl

from .client import _UNVERIFIED_CONTEXT, DEFAULT_TIMEOUT
from .exceptions import LupusConnectionError


def _split(host: str) -> tuple[str, int]:
    name, sep, port = host.rpartition(":")
    if sep and "]" not in port and port.isdigit():
        return name.strip("[]"), int(port)
    return host.strip("[]"), 443


async def async_fetch_certificate(
    host: str, *, seconds: float = DEFAULT_TIMEOUT
) -> str:
    """Read the certificate the panel presents, as PEM, without trusting it yet.

    The caller shows or stores it; later connections accept only this certificate.
    """
    name, port = _split(host)
    try:
        async with asyncio.timeout(seconds):
            _, writer = await asyncio.open_connection(
                name, port, ssl=_UNVERIFIED_CONTEXT
            )
    except (OSError, TimeoutError, ssl.SSLError) as err:
        raise LupusConnectionError(
            f"Cannot reach the panel: {type(err).__name__}"
        ) from None
    try:
        ssl_object = writer.get_extra_info("ssl_object")
        der = None if ssl_object is None else ssl_object.getpeercert(binary_form=True)
    finally:
        writer.close()
        with contextlib.suppress(OSError, ssl.SSLError):
            await writer.wait_closed()
    if not der:
        raise LupusConnectionError("The panel presented no certificate")
    return ssl.DER_cert_to_PEM_cert(der)


def certificate_sha256(pem: str) -> str:
    """Colon-separated SHA-256 of a PEM certificate, for showing to the owner."""
    digest = hashlib.sha256(ssl.PEM_cert_to_DER_cert(pem)).hexdigest().upper()
    return ":".join(digest[i : i + 2] for i in range(0, len(digest), 2))
