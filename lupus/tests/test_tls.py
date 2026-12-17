"""TLS pinning, trust on first use (API reference 2): fetch, fingerprint, pinned client."""

from __future__ import annotations

import hashlib
import re
import socket
import ssl
from typing import TYPE_CHECKING, Any

import pytest
from tls_helpers import make_certificate, server_context

from lupus import (
    LupusConnectionError,
    async_fetch_certificate,
    certificate_sha256,
)
from lupus.testing import FakePanel

if TYPE_CHECKING:
    from collections.abc import AsyncIterator, Awaitable, Callable
    from pathlib import Path

    from conftest import ClientFactory


FINGERPRINT = re.compile(r"([0-9A-F]{2}:){31}[0-9A-F]{2}")


@pytest.fixture(scope="module")
def certificate() -> tuple[str, str]:
    return make_certificate("panel")


@pytest.fixture(scope="module")
def other_certificate() -> tuple[str, str]:
    return make_certificate("someone-else")


type TlsStarter = Callable[[tuple[str, str]], Awaitable[FakePanel]]


@pytest.fixture
async def start_tls(tmp_path: Path) -> AsyncIterator[TlsStarter]:
    """Start a FakePanel that serves HTTPS with the given (certificate, key) PEMs."""
    started: list[FakePanel] = []

    async def _start(pair: tuple[str, str]) -> FakePanel:
        panel = FakePanel()
        await panel.start(ssl_context=server_context(tmp_path, *pair))
        started.append(panel)
        return panel

    yield _start
    for panel in started:
        await panel.stop()


@pytest.fixture
async def tls_panel(start_tls: TlsStarter, certificate: tuple[str, str]) -> FakePanel:
    return await start_tls(certificate)


def normalised(pem: str) -> str:
    return "".join(pem.split())


async def test_fetch_returns_the_pem_the_server_presented(
    tls_panel: FakePanel, certificate: tuple[str, str]
) -> None:
    fetched = await async_fetch_certificate(tls_panel.host)

    assert fetched.startswith("-----BEGIN CERTIFICATE-----")
    assert normalised(fetched) == normalised(certificate[0])


async def test_fetch_does_not_send_credentials_or_requests(
    tls_panel: FakePanel,
) -> None:
    await async_fetch_certificate(tls_panel.host)

    assert tls_panel.request_log == []


async def test_fetch_against_a_closed_port_raises_a_connection_error() -> None:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        host = f"127.0.0.1:{sock.getsockname()[1]}"

    with pytest.raises(LupusConnectionError):
        await async_fetch_certificate(host, seconds=2)


async def test_fetch_against_a_plain_http_server_raises_a_connection_error(
    panel: FakePanel,
) -> None:
    with pytest.raises(LupusConnectionError):
        await async_fetch_certificate(panel.host, seconds=2)


def test_sha256_is_colon_separated_uppercase_hex(certificate: tuple[str, str]) -> None:
    fingerprint = certificate_sha256(certificate[0])

    assert FINGERPRINT.fullmatch(fingerprint)


def test_sha256_is_the_digest_of_the_der_encoding(certificate: tuple[str, str]) -> None:
    der = ssl.PEM_cert_to_DER_cert(certificate[0])
    expected = hashlib.sha256(der).hexdigest().upper()

    assert certificate_sha256(certificate[0]).replace(":", "") == expected


def test_different_certificates_have_different_fingerprints(
    certificate: tuple[str, str], other_certificate: tuple[str, str]
) -> None:
    assert certificate_sha256(certificate[0]) != certificate_sha256(
        other_certificate[0]
    )


async def test_a_client_pinned_to_the_presented_certificate_works(
    tls_panel: FakePanel, make_client: ClientFactory, certificate: tuple[str, str]
) -> None:
    client = make_client(
        tls_panel.host, https=True, verify_ssl=False, pinned_certificate=certificate[0]
    )

    body = await client.get_json("/action/panelCondGet")

    assert body
    assert tls_panel.request_log


@pytest.mark.parametrize(
    "weak",
    [
        pytest.param({"expired": True}, id="expired"),
        pytest.param({"rsa_bits": 1024}, id="rsa-1024"),
        pytest.param({"expired": True, "rsa_bits": 1024}, id="expired-rsa-1024"),
    ],
)
async def test_a_pinned_expired_or_weak_certificate_still_works(
    start_tls: TlsStarter, make_client: ClientFactory, weak: dict[str, Any]
) -> None:
    """The pin is an exact byte comparison; there is no chain or validity check."""
    pair = make_certificate("old-panel", **weak)
    panel = await start_tls(pair)
    pinned = await async_fetch_certificate(panel.host)
    client = make_client(
        panel.host, https=True, verify_ssl=False, pinned_certificate=pinned
    )

    assert await client.get_json("/action/panelCondGet")
    assert normalised(pinned) == normalised(pair[0])


@pytest.mark.parametrize(
    "weak",
    [
        pytest.param({"expired": True}, id="expired"),
        pytest.param({"rsa_bits": 1024}, id="rsa-1024"),
    ],
)
async def test_a_different_certificate_still_fails_against_a_weak_panel(
    start_tls: TlsStarter,
    make_client: ClientFactory,
    other_certificate: tuple[str, str],
    weak: dict[str, Any],
) -> None:
    panel = await start_tls(make_certificate("old-panel", **weak))
    client = make_client(
        panel.host,
        https=True,
        verify_ssl=False,
        pinned_certificate=other_certificate[0],
    )

    with pytest.raises(LupusConnectionError):
        await client.get_json("/action/panelCondGet")

    assert panel.request_log == []


async def test_a_connection_failure_does_not_chain_the_transport_error(
    tls_panel: FakePanel,
    make_client: ClientFactory,
    other_certificate: tuple[str, str],
) -> None:
    """aiohttp's error text can carry the host and certificate details."""
    client = make_client(
        tls_panel.host,
        https=True,
        verify_ssl=False,
        pinned_certificate=other_certificate[0],
    )

    with pytest.raises(LupusConnectionError) as error:
        await client.get_json("/action/panelCondGet")

    assert error.value.__cause__ is None
    assert error.value.__suppress_context__ is True


async def test_a_closed_port_does_not_chain_the_transport_error(
    make_client: ClientFactory,
) -> None:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        host = f"127.0.0.1:{sock.getsockname()[1]}"
    client = make_client(host)

    with pytest.raises(LupusConnectionError) as error:
        await client.get_json("/action/panelCondGet")

    assert error.value.__cause__ is None
    assert error.value.__suppress_context__ is True


async def test_a_client_pinned_to_another_certificate_fails_before_any_request(
    tls_panel: FakePanel,
    make_client: ClientFactory,
    other_certificate: tuple[str, str],
) -> None:
    client = make_client(
        tls_panel.host,
        https=True,
        verify_ssl=False,
        pinned_certificate=other_certificate[0],
    )

    with pytest.raises(LupusConnectionError):
        await client.get_json("/action/panelCondGet")

    assert tls_panel.request_log == []


async def test_the_pin_is_the_fetched_certificate_end_to_end(
    tls_panel: FakePanel, make_client: ClientFactory
) -> None:
    """Trust on first use: fetch once, then connect with exactly that pin."""
    pinned = await async_fetch_certificate(tls_panel.host)
    client = make_client(
        tls_panel.host, https=True, verify_ssl=False, pinned_certificate=pinned
    )

    assert await client.get_json("/action/panelCondGet")


async def test_a_pinned_client_stops_working_when_the_panel_certificate_changes(
    start_tls: TlsStarter,
    make_client: ClientFactory,
    certificate: tuple[str, str],
    other_certificate: tuple[str, str],
) -> None:
    pinned_before = certificate[0]
    panel = await start_tls(other_certificate)
    client = make_client(
        panel.host, https=True, verify_ssl=False, pinned_certificate=pinned_before
    )

    with pytest.raises(LupusConnectionError):
        await client.get_json("/action/panelCondGet")


async def test_the_pin_is_ignored_for_plain_http(
    panel: FakePanel, make_client: ClientFactory, certificate: tuple[str, str]
) -> None:
    client = make_client(panel.host, https=False, pinned_certificate=certificate[0])

    assert await client.get_json("/action/panelCondGet")


async def test_an_unpinned_verifying_client_rejects_a_self_signed_panel(
    tls_panel: FakePanel, make_client: ClientFactory
) -> None:
    client = make_client(tls_panel.host, https=True, verify_ssl=True)

    with pytest.raises(LupusConnectionError):
        await client.get_json("/action/panelCondGet")
