"""FakePanel behaviour (testing-strategy §3)."""

from __future__ import annotations

import asyncio
import json
import socket
from typing import TYPE_CHECKING

import aiohttp
import pytest
from helpers import basic, call, endpoint_name, get_token, lower_headers

from lupus.testing import FakePanel, LoggedRequest
from lupus.testing.fake_panel import DEFAULT_FIXTURE, FIXTURES_DIR

if TYPE_CHECKING:
    from conftest import PanelStarter

FIXTURE = FIXTURES_DIR / DEFAULT_FIXTURE
ENDPOINT_FILES = sorted(
    set(FIXTURE.glob("*.txt"))
    - set(FIXTURE.glob("*__*.txt"))
    - set(FIXTURE.glob("probe_*.txt"))
)


async def test_host_is_loopback_with_a_port(panel: FakePanel) -> None:
    address, _, port = panel.host.partition(":")
    assert (address, port.isdigit(), int(port) > 0) == ("127.0.0.1", True, True)


async def test_explicit_port() -> None:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    again = FakePanel()
    await again.start("127.0.0.1", port)
    try:
        assert again.host == f"127.0.0.1:{port}"
    finally:
        await again.stop()


async def test_stop_releases_the_socket_and_is_idempotent(
    session: aiohttp.ClientSession, start_panel: PanelStarter
) -> None:
    panel = await start_panel()
    host = panel.host
    await panel.stop()
    await panel.stop()
    with pytest.raises(aiohttp.ClientConnectorError):
        await session.get(f"http://{host}/action/tokenGet")


async def test_defaults() -> None:
    panel = FakePanel()
    assert (panel.fixture, panel.username, panel.password, panel.request_log) == (
        "synthetic_xt2",
        "user",
        "pass",
        [],
    )


@pytest.mark.parametrize("method", ["GET", "POST"])
@pytest.mark.parametrize(
    ("stem", "expected"),
    [pytest.param(p.stem, p.read_bytes(), id=p.stem) for p in ENDPOINT_FILES],
)
async def test_serves_every_fixture_endpoint_byte_for_byte(
    panel: FakePanel,
    session: aiohttp.ClientSession,
    method: str,
    stem: str,
    expected: bytes,
) -> None:
    token = await get_token(session, panel)
    status, body = await call(
        session, panel, method, stem, token=token, authorization=basic()
    )
    assert (status, body) == (200, expected)


@pytest.mark.parametrize("dev", ["dev-1", "dev-2", "dev-3"])
async def test_serves_per_device_forms_by_id(
    panel: FakePanel, session: aiohttp.ClientSession, dev: str
) -> None:
    token = await get_token(session, panel)
    status, body = await call(
        session,
        panel,
        "POST",
        "deviceEditGet",
        token=token,
        authorization=basic(),
        form={"id": dev},
    )
    assert (status, body) == (200, (FIXTURE / f"deviceEditGet__{dev}.txt").read_bytes())


@pytest.mark.parametrize(
    ("endpoint", "form"),
    [
        pytest.param("doesNotExist", None, id="unknown-endpoint"),
        pytest.param("deviceEditGet", {"id": "nope"}, id="unknown-device"),
        pytest.param("deviceEditThermoGet", {"id": "dev-1"}, id="no-such-form"),
    ],
)
async def test_missing_file_answers_404(
    panel: FakePanel,
    session: aiohttp.ClientSession,
    endpoint: str,
    form: dict[str, str] | None,
) -> None:
    token = await get_token(session, panel)
    status, _ = await call(
        session, panel, "POST", endpoint, token=token, authorization=basic(), form=form
    )
    assert status == 404


async def test_token_endpoint_issues_fresh_tokens(
    panel: FakePanel, session: aiohttp.ClientSession
) -> None:
    async with session.get(
        f"http://{panel.host}/action/tokenGet", headers={"Authorization": basic()}
    ) as response:
        payload = json.loads(await response.read())
    assert (payload["result"], isinstance(payload["message"], str)) == (1, True)
    assert payload["message"] != ""
    assert await get_token(session, panel) != payload["message"]


@pytest.mark.parametrize(
    "authorization",
    [
        pytest.param(None, id="missing"),
        pytest.param(basic("user", "wrong"), id="wrong-password"),
        pytest.param(basic("wrong", "pass"), id="wrong-user"),
        pytest.param("Bearer abc", id="not-basic"),
    ],
)
@pytest.mark.parametrize("endpoint", ["tokenGet", "panelCondGet"])
async def test_requests_without_valid_basic_auth_are_401(
    panel: FakePanel,
    session: aiohttp.ClientSession,
    endpoint: str,
    authorization: str | None,
) -> None:
    token = await get_token(session, panel)
    status, _ = await call(
        session, panel, "GET", endpoint, token=token, authorization=authorization
    )
    assert status == 401


@pytest.mark.parametrize(
    "token",
    [pytest.param(None, id="missing"), pytest.param("bogus", id="wrong")],
)
async def test_other_endpoints_need_a_valid_token(
    panel: FakePanel, session: aiohttp.ClientSession, token: str | None
) -> None:
    status, _ = await call(
        session, panel, "GET", "panelCondGet", token=token, authorization=basic()
    )
    assert status == 401


async def test_custom_credentials(
    start_panel: PanelStarter, session: aiohttp.ClientSession
) -> None:
    panel = await start_panel(username="bob", password="pw 1")
    async with session.get(
        f"http://{panel.host}/action/tokenGet",
        headers={"Authorization": basic("bob", "pw 1")},
    ) as response:
        assert response.status == 200


async def test_logout_answers_and_invalidates_the_token(
    panel: FakePanel, session: aiohttp.ClientSession
) -> None:
    token = await get_token(session, panel)
    status, body = await call(
        session, panel, "GET", "logout", token=token, authorization=basic()
    )
    after, _ = await call(
        session, panel, "GET", "panelCondGet", token=token, authorization=basic()
    )
    assert (status, json.loads(body), after) == (200, {"result": 1}, 401)


async def test_tokens_expire_after_token_ttl(
    start_panel: PanelStarter, session: aiohttp.ClientSession
) -> None:
    panel = await start_panel(token_ttl=0.2)
    token = await get_token(session, panel)
    before, _ = await call(
        session, panel, "GET", "panelCondGet", token=token, authorization=basic()
    )
    await asyncio.sleep(0.35)
    after, _ = await call(
        session, panel, "GET", "panelCondGet", token=token, authorization=basic()
    )
    assert (before, after) == (200, 401)


async def test_latency_delays_answers(
    start_panel: PanelStarter, session: aiohttp.ClientSession
) -> None:
    panel = await start_panel(latency=0.1)
    loop = asyncio.get_running_loop()
    started = loop.time()
    await get_token(session, panel)
    assert loop.time() - started >= 0.09


async def test_fail_next_affects_only_the_next_non_token_request(
    panel: FakePanel, session: aiohttp.ClientSession
) -> None:
    panel.fail_next(503)
    token = await get_token(session, panel)
    results = [
        await call(
            session, panel, "GET", "panelCondGet", token=token, authorization=basic()
        )
        for _ in range(2)
    ]
    assert [r[0] for r in results] == [503, 200]
    assert results[0][1] == b""


async def test_concurrent_requests_fail_when_requested(
    start_panel: PanelStarter, session: aiohttp.ClientSession
) -> None:
    panel = await start_panel(latency=0.1, concurrent_request_error=True)
    token = await get_token(session, panel)
    results = await asyncio.gather(
        *[
            call(
                session,
                panel,
                "GET",
                "panelCondGet",
                token=token,
                authorization=basic(),
            )
            for _ in range(2)
        ]
    )
    assert sorted(r[0] for r in results) == [200, 500]
    assert panel.max_concurrent == 2


async def test_concurrent_requests_succeed_by_default(
    start_panel: PanelStarter, session: aiohttp.ClientSession
) -> None:
    panel = await start_panel(latency=0.1)
    token = await get_token(session, panel)
    results = await asyncio.gather(
        *[
            call(
                session,
                panel,
                "GET",
                "panelCondGet",
                token=token,
                authorization=basic(),
            )
            for _ in range(2)
        ]
    )
    assert ([r[0] for r in results], panel.max_concurrent) == ([200, 200], 2)


async def test_request_log_records_method_endpoint_form_headers_and_status(
    panel: FakePanel, session: aiohttp.ClientSession
) -> None:
    token = await get_token(session, panel)
    await call(
        session,
        panel,
        "POST",
        "logsGet",
        token=token,
        authorization=basic(),
        form={"max_count": "10"},
    )
    first, second = panel.request_log
    assert isinstance(second, LoggedRequest)
    assert [
        (r.method, endpoint_name(r.endpoint), r.form, r.status) for r in (first, second)
    ] == [("GET", "tokenGet", {}, 200), ("POST", "logsGet", {"max_count": "10"}, 200)]
    assert lower_headers(second)["x-token"] == token
    assert lower_headers(second)["authorization"] == basic()


async def test_unauthorised_requests_are_logged_with_their_status(
    panel: FakePanel, session: aiohttp.ClientSession
) -> None:
    await call(session, panel, "GET", "panelCondGet", token=None)
    assert [r.status for r in panel.request_log] == [401]
