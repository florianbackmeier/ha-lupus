"""LupusClient error paths: timeouts, connection loss, redirects, bad bodies, SSL."""

from __future__ import annotations

import asyncio
import ssl
from typing import TYPE_CHECKING

import aiohttp
import pytest
from aiohttp import web
from helpers import PASSWORD, USER, FaultySession

from lupus import (
    LupusAuthenticationError,
    LupusClient,
    LupusConnectionError,
    LupusResponseError,
    LupusTimeoutError,
)

if TYPE_CHECKING:
    from conftest import (
        ClientFactory,
        Handler,
        ManualClock,
        PanelStarter,
        ServerStarter,
    )

    from lupus.testing import FakePanel

HOST = "panel.test"
PANEL_COND = "/action/panelCondGet"

TIMEOUTS = [
    pytest.param(TimeoutError(), id="asyncio-timeout"),
    pytest.param(aiohttp.ServerTimeoutError("slow"), id="server-timeout"),
]
CONNECTION_ERRORS = [
    pytest.param(aiohttp.ClientConnectionError("down"), id="connection-error"),
    pytest.param(aiohttp.ServerDisconnectedError(), id="disconnected"),
    pytest.param(aiohttp.ClientOSError(104, "reset"), id="os-error"),
    pytest.param(ConnectionResetError("reset"), id="reset"),
    pytest.param(OSError("unreachable"), id="os"),
]
FAIL_AT = [
    pytest.param("tokenGet", id="token-request"),
    pytest.param("panelCondGet", id="main-request"),
]


def _body_handler(body: bytes, status: int = 200) -> Handler:
    async def handler(_: web.Request) -> web.StreamResponse:
        return web.Response(body=body, status=status)

    return handler


async def _faulty_client(
    session: aiohttp.ClientSession,
    panel: FakePanel,
    exception: BaseException,
    fail_suffix: str,
) -> LupusClient:
    return LupusClient(
        FaultySession(exception, fail_suffix=fail_suffix, real=session),  # type: ignore[arg-type]
        panel.host,
        USER,
        PASSWORD,
    )


@pytest.mark.parametrize("fail_suffix", FAIL_AT)
@pytest.mark.parametrize("exception", TIMEOUTS)
async def test_timeouts_raise_timeout_error(
    panel: FakePanel,
    session: aiohttp.ClientSession,
    fail_suffix: str,
    exception: BaseException,
) -> None:
    client = await _faulty_client(session, panel, exception, fail_suffix)
    with pytest.raises(LupusTimeoutError):
        await client.get_json(PANEL_COND)


@pytest.mark.parametrize("fail_suffix", FAIL_AT)
@pytest.mark.parametrize("exception", CONNECTION_ERRORS)
async def test_transport_failures_raise_connection_error(
    panel: FakePanel,
    session: aiohttp.ClientSession,
    fail_suffix: str,
    exception: BaseException,
) -> None:
    client = await _faulty_client(session, panel, exception, fail_suffix)
    with pytest.raises(LupusConnectionError) as excinfo:
        await client.get_json(PANEL_COND)
    assert not isinstance(excinfo.value, LupusTimeoutError)


async def test_timeout_is_a_connection_error() -> None:
    assert issubclass(LupusTimeoutError, LupusConnectionError)


async def test_real_timeout_when_the_panel_answers_too_slowly(
    start_server: ServerStarter, make_client: ClientFactory
) -> None:
    async def sleepy(_: web.Request) -> web.StreamResponse:
        await asyncio.sleep(1.0)
        return web.json_response({})

    host = await start_server({"panelCondGet": sleepy})
    client = make_client(host, timeout=0.1)
    with pytest.raises(LupusTimeoutError):
        await client.get_json(PANEL_COND)


async def test_real_timeout_with_fake_panel_latency(
    start_panel: PanelStarter, make_client: ClientFactory
) -> None:
    panel = await start_panel(latency=0.5)
    client = make_client(panel.host, timeout=0.05)
    with pytest.raises(LupusTimeoutError):
        await client.get_json(PANEL_COND)


async def test_connection_refused_raises_connection_error(
    start_panel: PanelStarter, make_client: ClientFactory
) -> None:
    panel = await start_panel()
    host = panel.host
    await panel.stop()
    client = make_client(host)
    with pytest.raises(LupusConnectionError) as excinfo:
        await client.get_json(PANEL_COND)
    assert not isinstance(excinfo.value, LupusTimeoutError)


async def test_post_to_a_stopped_panel_raises_connection_error(
    start_panel: PanelStarter, make_client: ClientFactory
) -> None:
    panel = await start_panel()
    host = panel.host
    await panel.stop()
    client = make_client(host)
    with pytest.raises(LupusConnectionError):
        await client.post_json("/action/logsGet", {"max_count": 10})


BAD_BODIES = [
    pytest.param(b"<html><body>login</body></html>", id="html"),
    pytest.param(b"", id="empty"),
    pytest.param(b'{"updates":', id="truncated"),
    pytest.param(b"not json at all", id="text"),
]


@pytest.mark.parametrize("body", BAD_BODIES)
async def test_non_json_body_raises_response_error_on_get(
    start_server: ServerStarter, make_client: ClientFactory, body: bytes
) -> None:
    host = await start_server({"panelCondGet": _body_handler(body)})
    with pytest.raises(LupusResponseError):
        await make_client(host).get_json(PANEL_COND)


@pytest.mark.parametrize("body", BAD_BODIES)
async def test_non_json_body_raises_response_error_on_post(
    start_server: ServerStarter, make_client: ClientFactory, body: bytes
) -> None:
    host = await start_server({"panelCondGet": _body_handler(body)})
    with pytest.raises(LupusResponseError):
        await make_client(host).post_json(PANEL_COND, {"a": "1"})


async def test_request_raw_does_not_parse_the_body(
    start_server: ServerStarter, make_client: ClientFactory
) -> None:
    host = await start_server({"panelCondGet": _body_handler(b"<html>\xff</html>")})
    raw = await make_client(host).request_raw("GET", PANEL_COND)
    assert (raw.status, raw.body) == (200, b"<html>\xff</html>")


async def test_json_with_raw_control_characters_parses(
    start_server: ServerStarter, make_client: ClientFactory
) -> None:
    host = await start_server({"panelCondGet": _body_handler(b'{"a":"x\ty\r\n\x0cz"}')})
    assert await make_client(host).get_json(PANEL_COND) == {"a": "x yz"}


@pytest.mark.parametrize("status", [404, 500, 503])
async def test_http_error_status_is_a_response_error_with_status(
    start_server: ServerStarter, make_client: ClientFactory, status: int
) -> None:
    host = await start_server({"panelCondGet": _body_handler(b"{}", status)})
    with pytest.raises(LupusResponseError) as excinfo:
        await make_client(host).get_json(PANEL_COND)
    assert excinfo.value.status == status


async def test_401_from_the_panel_is_an_authentication_error(
    start_server: ServerStarter, make_client: ClientFactory
) -> None:
    host = await start_server({"panelCondGet": _body_handler(b"", 401)})
    with pytest.raises(LupusAuthenticationError):
        await make_client(host).get_json(PANEL_COND)


@pytest.mark.parametrize(
    ("accepted", "attempt"),
    [
        pytest.param(0, "first request", id="first"),
        pytest.param(1, "renewal", id="renewal"),
    ],
)
async def test_rejected_token_request_says_which_one(
    start_server: ServerStarter,
    make_client: ClientFactory,
    clock: ManualClock,
    accepted: int,
    attempt: str,
) -> None:
    answers = [200] * accepted + [401, 401]

    async def token(_: web.Request) -> web.StreamResponse:
        return web.json_response({"message": "tok"}, status=answers.pop(0))

    host = await start_server({"tokenGet": token, "panelCondGet": _body_handler(b"{}")})
    client = make_client(host, clock=clock, token_ttl=60.0)
    for _ in range(accepted):
        await client.get_json(PANEL_COND)
        clock.now += 61.0
    with pytest.raises(LupusAuthenticationError) as excinfo:
        await client.get_json(PANEL_COND)
    assert str(excinfo.value) == (
        f"The panel rejected the credentials at /action/tokenGet ({attempt})"
    )


async def test_a_token_request_rejected_once_is_retried(
    start_server: ServerStarter, make_client: ClientFactory
) -> None:
    answers = [401, 200]

    async def token(_: web.Request) -> web.StreamResponse:
        return web.json_response({"message": "tok"}, status=answers.pop(0))

    host = await start_server({"tokenGet": token, "panelCondGet": _body_handler(b"{}")})
    assert await make_client(host).get_json(PANEL_COND) == {}
    assert answers == []


async def test_logout_without_a_token_sends_nothing(
    start_server: ServerStarter, make_client: ClientFactory
) -> None:
    hits: list[str] = []

    async def record(request: web.Request) -> web.StreamResponse:
        hits.append(request.path)
        return web.json_response({"message": "tok"})

    host = await start_server({"tokenGet": record, "logout": record})
    await make_client(host).logout()
    assert hits == []


@pytest.mark.parametrize("status", [404, 500, 302])
async def test_check_status_false_returns_any_status(
    start_server: ServerStarter, make_client: ClientFactory, status: int
) -> None:
    host = await start_server({"panelCondGet": _body_handler(b"body", status)})
    raw = await make_client(host).request_raw("GET", PANEL_COND, check_status=False)
    assert (raw.status, raw.body) == (status, b"body")


@pytest.mark.parametrize("status", [301, 302, 307])
async def test_redirects_are_errors_and_never_followed(
    start_server: ServerStarter, make_client: ClientFactory, status: int
) -> None:
    hits: list[str] = []

    async def moved(_: web.Request) -> web.StreamResponse:
        return web.Response(status=status, headers={"Location": "/action/elsewhere"})

    async def elsewhere(_: web.Request) -> web.StreamResponse:
        hits.append("elsewhere")
        return web.json_response({})

    host = await start_server({"panelCondGet": moved, "elsewhere": elsewhere})
    with pytest.raises(LupusResponseError) as excinfo:
        await make_client(host).get_json(PANEL_COND)
    assert (hits, excinfo.value.status) == ([], status)


async def test_401_on_the_token_request_is_an_authentication_error(
    start_server: ServerStarter, make_client: ClientFactory
) -> None:
    host = await start_server({"tokenGet": _body_handler(b"", 401)})
    with pytest.raises(LupusAuthenticationError):
        await make_client(host).get_json(PANEL_COND)


@pytest.mark.parametrize(
    ("https", "verify_ssl", "base_url"),
    [
        pytest.param(False, True, "http://panel.test:8080", id="http"),
        pytest.param(False, False, "http://panel.test:8080", id="http-no-verify"),
        pytest.param(True, True, "https://panel.test:8080", id="https"),
        pytest.param(True, False, "https://panel.test:8080", id="https-no-verify"),
    ],
)
async def test_base_url_scheme_and_no_trailing_slash(
    make_client: ClientFactory, https: bool, verify_ssl: bool, base_url: str
) -> None:
    client = make_client("panel.test:8080", https=https, verify_ssl=verify_ssl)
    assert client.base_url == base_url


async def test_default_scheme_is_http(make_client: ClientFactory) -> None:
    assert make_client("panel.test").base_url == "http://panel.test"


@pytest.mark.parametrize(
    ("https", "verify_ssl", "scheme", "verify_mode"),
    [
        pytest.param(True, False, "https", ssl.CERT_NONE, id="https-no-verify"),
        pytest.param(True, True, "https", ssl.CERT_REQUIRED, id="https-verify"),
        pytest.param(False, True, "http", ssl.CERT_REQUIRED, id="http"),
    ],
)
async def test_request_url_and_ssl_argument(
    https: bool, verify_ssl: bool, scheme: str, verify_mode: ssl.VerifyMode
) -> None:
    stand_in = FaultySession(aiohttp.ClientConnectionError("stop"))
    client = LupusClient(
        stand_in,  # type: ignore[arg-type]
        HOST,
        USER,
        PASSWORD,
        https=https,
        verify_ssl=verify_ssl,
    )
    with pytest.raises(LupusConnectionError):
        await client.get_json(PANEL_COND)
    assert [url for _, url, _ in stand_in.calls] == [
        f"{scheme}://{HOST}/action/tokenGet"
    ]
    assert [kw["ssl"].verify_mode for _, _, kw in stand_in.calls] == [verify_mode]


@pytest.mark.parametrize("exception", [*TIMEOUTS, *CONNECTION_ERRORS])
async def test_logout_swallows_transport_errors(
    panel: FakePanel, session: aiohttp.ClientSession, exception: BaseException
) -> None:
    client = await _faulty_client(session, panel, exception, "logout")
    await client.get_json(PANEL_COND)
    await client.logout()


async def test_logout_swallows_errors_when_the_panel_is_gone(
    panel: FakePanel, make_client: ClientFactory
) -> None:
    client = make_client(panel.host)
    await client.get_json(PANEL_COND)
    await panel.stop()
    await client.logout()


async def test_logout_when_nothing_is_reachable() -> None:
    stand_in = FaultySession(aiohttp.ClientConnectionError("down"))
    client = LupusClient(stand_in, HOST, USER, PASSWORD)  # type: ignore[arg-type]
    await client.logout()


async def test_a_second_call_waits_until_the_first_has_finished(
    start_server: ServerStarter, make_client: ClientFactory
) -> None:
    order: list[str] = []
    release = asyncio.Event()

    async def slow(_: web.Request) -> web.StreamResponse:
        order.append("first-start")
        await release.wait()
        order.append("first-end")
        return web.json_response({})

    async def fast(_: web.Request) -> web.StreamResponse:
        order.append("second")
        return web.json_response({})

    host = await start_server({"panelCondGet": slow, "deviceListGet": fast})
    client = make_client(host)
    first = asyncio.create_task(client.get_json(PANEL_COND))
    await asyncio.sleep(0.1)
    second = asyncio.create_task(client.get_json("/action/deviceListGet"))
    await asyncio.sleep(0.1)
    assert order == ["first-start"]
    release.set()
    await asyncio.gather(first, second)
    assert order == ["first-start", "first-end", "second"]


@pytest.mark.parametrize(
    "body",
    [
        pytest.param(b'{"result":1}', id="no-message"),
        pytest.param(b'{"result":1,"message":""}', id="empty-message"),
        pytest.param(b'{"result":1,"message":5}', id="int-message"),
        pytest.param(b'{"result":1,"message":null}', id="null-message"),
        pytest.param(b'["tok"]', id="not-an-object"),
        pytest.param(b"<html>login</html>", id="html"),
        pytest.param(b"", id="empty-body"),
    ],
)
async def test_unusable_token_answer_is_a_response_error(
    start_server: ServerStarter, make_client: ClientFactory, body: bytes
) -> None:
    host = await start_server({"tokenGet": _body_handler(body)})
    with pytest.raises(LupusResponseError):
        await make_client(host).get_json(PANEL_COND)


async def test_repr_shows_the_base_url_but_no_secret(
    start_panel: PanelStarter, session: aiohttp.ClientSession
) -> None:
    panel = await start_panel(username="repr-user-1", password="repr-Pw-2")
    client = LupusClient(session, panel.host, "repr-user-1", "repr-Pw-2")
    await client.get_json(PANEL_COND)
    token = {k.lower(): v for k, v in panel.request_log[-1].headers.items()}["x-token"]
    text = repr(client)
    assert client.base_url in text
    assert not any(secret in text for secret in ("repr-user-1", "repr-Pw-2", token))
