"""TLS against a panel that only offers RSA key exchange (API reference §2)."""

from __future__ import annotations

import ssl
import subprocess
from typing import TYPE_CHECKING

import pytest
from aiohttp import web

from lupus import LupusConnectionError

if TYPE_CHECKING:
    from collections.abc import AsyncIterator
    from pathlib import Path

    from conftest import ClientFactory

PANEL_COND = "/action/panelCondGet"


@pytest.fixture
async def rsa_only_panel(tmp_path: Path) -> AsyncIterator[str]:
    """A TLS 1.2 server with a self-signed certificate and one static RSA cipher."""
    key, cert = tmp_path / "key.pem", tmp_path / "cert.pem"
    subprocess.run(  # noqa: S603, ASYNC221
        [
            *("openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes"),
            *("-days", "1", "-subj", "/CN=127.0.0.1"),
            *("-keyout", str(key), "-out", str(cert)),
        ],
        check=True,
        capture_output=True,
    )
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(cert, key)
    context.maximum_version = ssl.TLSVersion.TLSv1_2
    context.set_ciphers("AES128-GCM-SHA256")

    async def handler(_: web.Request) -> web.Response:
        return web.json_response({"result": 1, "message": "tok"})

    app = web.Application()
    app.router.add_get("/action/{name}", handler)
    runner = web.AppRunner(app)
    await runner.setup()
    await web.TCPSite(runner, "127.0.0.1", 0, ssl_context=context).start()
    yield f"127.0.0.1:{runner.addresses[0][1]}"
    await runner.cleanup()


async def test_connects_to_a_panel_with_only_rsa_key_exchange(
    rsa_only_panel: str, make_client: ClientFactory
) -> None:
    client = make_client(rsa_only_panel, https=True, verify_ssl=False)
    response = await client.request_raw("GET", PANEL_COND)
    assert response.status == 200


async def test_verification_still_rejects_a_self_signed_certificate(
    rsa_only_panel: str, make_client: ClientFactory
) -> None:
    client = make_client(rsa_only_panel, https=True, verify_ssl=True)
    with pytest.raises(LupusConnectionError, match="Certificate"):
        await client.request_raw("GET", PANEL_COND)
