"""Transport hardening: 401 re-auth retry and overload (429/503) errors."""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING

import pytest
from aiohttp import web
from helpers import names

import lupus
from lupus import LupusAuthenticationError, LupusResponseError

if TYPE_CHECKING:
    from conftest import (
        ClientFactory,
        Handler,
        PanelStarter,
        ServerStarter,
    )

    from lupus.testing import FakePanel

PANEL_COND = "/action/panelCondGet"


def _counting_server(
    statuses: list[int], tokens: list[str], seen: list[str | None]
) -> dict[str, Handler]:
    """panelCondGet answers ``statuses`` in order (then 200); tokenGet hands out ``tokens``."""

    async def token(_: web.Request) -> web.StreamResponse:
        value = f"tok-{len(tokens)}"
        tokens.append(value)
        return web.json_response({"result": 1, "message": value})

    async def cond(request: web.Request) -> web.StreamResponse:
        seen.append(request.headers.get("X-Token"))
        status = statuses.pop(0) if statuses else 200
        if status == 200:
            return web.json_response({"updates": {}})
        return web.Response(status=status)

    return {"tokenGet": token, "panelCondGet": cond}


async def test_401_with_cached_token_refetches_token_and_retries_once(
    panel: FakePanel, make_client: ClientFactory
) -> None:
    client = make_client(panel.host)
    await client.get_json(PANEL_COND)
    panel.fail_next(401)
    result = await client.get_json(PANEL_COND)
    assert result["updates"]["alarm_ex"] == 0
    assert names(panel) == [
        "tokenGet",
        "panelCondGet",
        "panelCondGet",
        "tokenGet",
        "panelCondGet",
    ]
    assert [r.status for r in panel.request_log] == [200, 200, 401, 200, 200]


async def test_retry_uses_the_fresh_token(
    start_server: ServerStarter, make_client: ClientFactory
) -> None:
    tokens: list[str] = []
    seen: list[str | None] = []
    host = await start_server(_counting_server([200, 401], tokens, seen))
    client = make_client(host)
    await client.get_json(PANEL_COND)
    await client.get_json(PANEL_COND)
    assert (tokens, seen) == (["tok-0", "tok-1"], ["tok-0", "tok-0", "tok-1"])


async def test_second_401_after_retry_is_an_authentication_error(
    start_server: ServerStarter, make_client: ClientFactory
) -> None:
    tokens: list[str] = []
    seen: list[str | None] = []
    host = await start_server(_counting_server([200, 401, 401, 401], tokens, seen))
    client = make_client(host)
    await client.get_json(PANEL_COND)
    with pytest.raises(LupusAuthenticationError):
        await client.get_json(PANEL_COND)
    assert len(seen) == 3
    assert len(tokens) == 2


async def test_401_with_a_token_fetched_in_the_same_call_is_not_retried(
    start_server: ServerStarter, make_client: ClientFactory
) -> None:
    tokens: list[str] = []
    seen: list[str | None] = []
    host = await start_server(_counting_server([401, 401], tokens, seen))
    with pytest.raises(LupusAuthenticationError):
        await make_client(host).get_json(PANEL_COND)
    assert (len(tokens), len(seen)) == (1, 1)


async def test_401_with_a_wrong_password_is_not_retried(
    start_panel: PanelStarter, make_client: ClientFactory
) -> None:
    panel = await start_panel(password="right")
    with pytest.raises(LupusAuthenticationError):
        await make_client(panel.host, password="wrong").get_json(PANEL_COND)
    assert names(panel).count("panelCondGet") <= 1


async def test_retry_keeps_one_request_in_flight(
    start_server: ServerStarter, make_client: ClientFactory
) -> None:
    active = 0
    peak = 0
    calls = 0

    async def token(_: web.Request) -> web.StreamResponse:
        return web.json_response({"result": 1, "message": "tok"})

    async def cond(_: web.Request) -> web.StreamResponse:
        nonlocal active, peak, calls
        calls += 1
        active += 1
        peak = max(peak, active)
        await asyncio.sleep(0.02)
        active -= 1
        if calls == 2:
            return web.Response(status=401)
        return web.json_response({"updates": {}})

    host = await start_server({"tokenGet": token, "panelCondGet": cond})
    client = make_client(host)
    await client.get_json(PANEL_COND)
    await asyncio.gather(client.get_json(PANEL_COND), client.get_json(PANEL_COND))
    assert (calls, peak) == (4, 1)


async def test_token_request_401_still_repeats_once(
    start_server: ServerStarter, make_client: ClientFactory
) -> None:
    hits: list[str] = []

    async def token(_: web.Request) -> web.StreamResponse:
        hits.append("tokenGet")
        return web.Response(status=401)

    host = await start_server({"tokenGet": token})
    with pytest.raises(LupusAuthenticationError):
        await make_client(host).get_json(PANEL_COND)
    assert len(hits) == 2


def test_overload_error_is_exported_and_is_a_response_error() -> None:
    assert issubclass(lupus.LupusOverloadError, LupusResponseError)
    assert "LupusOverloadError" in lupus.__all__
    assert lupus.exceptions.LupusOverloadError is lupus.LupusOverloadError


def _status_server(status: int, headers: dict[str, str]) -> dict[str, Handler]:
    async def cond(_: web.Request) -> web.StreamResponse:
        return web.Response(status=status, headers=headers)

    return {"panelCondGet": cond}


@pytest.mark.parametrize("status", [429, 503])
@pytest.mark.parametrize(
    ("headers", "expected"),
    [
        pytest.param({"Retry-After": "30"}, 30.0, id="integer-seconds"),
        pytest.param({"Retry-After": "2.5"}, 2.5, id="fractional-seconds"),
        pytest.param({"Retry-After": "0"}, 0.0, id="zero"),
        pytest.param({}, None, id="absent"),
        pytest.param(
            {"Retry-After": "Wed, 21 Oct 2026 07:28:00 GMT"}, None, id="http-date"
        ),
        pytest.param({"Retry-After": "soon"}, None, id="garbage"),
        pytest.param({"Retry-After": ""}, None, id="empty"),
    ],
)
async def test_overload_status_raises_overload_error_with_retry_after(
    start_server: ServerStarter,
    make_client: ClientFactory,
    status: int,
    headers: dict[str, str],
    expected: float | None,
) -> None:
    host = await start_server(_status_server(status, headers))
    with pytest.raises(lupus.LupusOverloadError) as excinfo:
        await make_client(host).get_json(PANEL_COND)
    assert (excinfo.value.status, excinfo.value.retry_after) == (status, expected)


@pytest.mark.parametrize("status", [429, 503])
async def test_overload_via_fake_panel_has_no_retry_after(
    panel: FakePanel, make_client: ClientFactory, status: int
) -> None:
    client = make_client(panel.host)
    await client.get_json(PANEL_COND)
    panel.fail_next(status)
    with pytest.raises(lupus.LupusOverloadError) as excinfo:
        await client.get_json(PANEL_COND)
    assert (excinfo.value.status, excinfo.value.retry_after) == (status, None)


@pytest.mark.parametrize("status", [500, 502, 504])
async def test_other_5xx_are_plain_response_errors(
    start_server: ServerStarter, make_client: ClientFactory, status: int
) -> None:
    host = await start_server(_status_server(status, {"Retry-After": "5"}))
    with pytest.raises(LupusResponseError) as excinfo:
        await make_client(host).get_json(PANEL_COND)
    assert type(excinfo.value) is LupusResponseError
    assert excinfo.value.status == status


@pytest.mark.parametrize("status", [429, 503])
async def test_overload_is_not_retried(
    start_server: ServerStarter, make_client: ClientFactory, status: int
) -> None:
    hits: list[str] = []

    async def cond(_: web.Request) -> web.StreamResponse:
        hits.append("panelCondGet")
        return web.Response(status=status)

    host = await start_server({"panelCondGet": cond})
    with pytest.raises(lupus.LupusOverloadError):
        await make_client(host).get_json(PANEL_COND)
    assert hits == ["panelCondGet"]
