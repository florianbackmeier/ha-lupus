"""LupusClient against FakePanel: auth, token lifecycle, serialisation, forms."""

from __future__ import annotations

import asyncio
import json
from typing import TYPE_CHECKING

import pytest
from helpers import basic, endpoint_name, lower_headers, names

from lupus import LupusAuthenticationError, LupusResponseError
from lupus.testing.fake_panel import FIXTURES_DIR

if TYPE_CHECKING:
    from conftest import ClientFactory, ManualClock, PanelStarter

    from lupus.testing import FakePanel

FIXTURE = FIXTURES_DIR / "synthetic_xt2"
PANEL_COND = "/action/panelCondGet"
DEVICE_LIST = "/action/deviceListGet"
LOGS = "/action/logsGet"
EDIT = "/action/deviceEditGet"


async def test_get_json_returns_the_parsed_fixture(
    panel: FakePanel, make_client: ClientFactory
) -> None:
    client = make_client(panel.host)
    expected = json.loads((FIXTURE / "panelCondGet.txt").read_text())
    assert await client.get_json(PANEL_COND) == expected


async def test_post_json_returns_the_per_device_form(
    panel: FakePanel, make_client: ClientFactory
) -> None:
    client = make_client(panel.host)
    expected = json.loads((FIXTURE / "deviceEditGet__dev-1.txt").read_text())
    assert await client.post_json(EDIT, {"id": "dev-1"}) == expected


async def test_every_request_sends_basic_auth_and_form_content_type(
    panel: FakePanel, make_client: ClientFactory
) -> None:
    client = make_client(panel.host)
    await client.get_json(PANEL_COND)
    await client.post_json(LOGS, {"max_count": 10})
    headers = [lower_headers(r) for r in panel.request_log]
    assert [h["authorization"] for h in headers] == [basic()] * 3
    assert [h["content-type"].lower() for h in headers] == [
        "application/x-www-form-urlencoded; charset=utf-8"
    ] * 3


async def test_token_header_on_every_request_except_the_token_request(
    panel: FakePanel, make_client: ClientFactory
) -> None:
    client = make_client(panel.host)
    await client.get_json(PANEL_COND)
    await client.post_json(LOGS, {"max_count": 10})
    by_name = {endpoint_name(r.endpoint): lower_headers(r) for r in panel.request_log}
    assert "x-token" not in by_name["tokenGet"]
    assert by_name["panelCondGet"]["x-token"] != ""
    assert by_name["logsGet"]["x-token"] == by_name["panelCondGet"]["x-token"]


async def test_nothing_is_sent_before_the_first_call(
    panel: FakePanel, make_client: ClientFactory
) -> None:
    make_client(panel.host)
    assert panel.request_log == []


async def test_token_is_fetched_lazily_once_and_reused(
    panel: FakePanel, make_client: ClientFactory, clock: ManualClock
) -> None:
    client = make_client(panel.host, clock=clock)
    await client.get_json(PANEL_COND)
    await client.get_json(PANEL_COND)
    assert names(panel) == ["tokenGet", "panelCondGet", "panelCondGet"]


@pytest.mark.parametrize(
    ("elapsed", "expected"),
    [
        pytest.param(
            59.0,
            ["tokenGet", "panelCondGet", "panelCondGet"],
            id="within-ttl-reused",
        ),
        pytest.param(
            61.0,
            ["tokenGet", "panelCondGet", "tokenGet", "panelCondGet"],
            id="after-ttl-renewed",
        ),
    ],
)
async def test_token_renewal_follows_token_ttl(
    panel: FakePanel,
    make_client: ClientFactory,
    clock: ManualClock,
    elapsed: float,
    expected: list[str],
) -> None:
    client = make_client(panel.host, clock=clock, token_ttl=60.0)
    await client.get_json(PANEL_COND)
    clock.now += elapsed
    await client.get_json(PANEL_COND)
    assert names(panel) == expected


async def test_renewed_token_is_the_one_sent_afterwards(
    panel: FakePanel, make_client: ClientFactory, clock: ManualClock
) -> None:
    client = make_client(panel.host, clock=clock, token_ttl=10.0)
    await client.get_json(PANEL_COND)
    clock.now += 11.0
    await client.get_json(PANEL_COND)
    tokens = [
        lower_headers(r)["x-token"]
        for r in panel.request_log
        if endpoint_name(r.endpoint) == "panelCondGet"
    ]
    assert tokens[0] != tokens[1]
    assert [r.status for r in panel.request_log] == [200, 200, 200, 200]


async def test_custom_token_ttl_is_honoured(
    panel: FakePanel, make_client: ClientFactory, clock: ManualClock
) -> None:
    client = make_client(panel.host, clock=clock, token_ttl=5.0)
    await client.get_json(PANEL_COND)
    clock.now += 6.0
    await client.get_json(PANEL_COND)
    assert names(panel).count("tokenGet") == 2


async def test_concurrent_calls_never_overlap(
    start_panel: PanelStarter, make_client: ClientFactory
) -> None:
    panel = await start_panel(latency=0.01, concurrent_request_error=True)
    client = make_client(panel.host)
    results = await asyncio.gather(
        *[client.get_json(PANEL_COND) for _ in range(6)],
        *[client.post_json(EDIT, {"id": "dev-1"}) for _ in range(6)],
        *[client.get_json(DEVICE_LIST) for _ in range(6)],
    )
    assert len(results) == 18
    assert panel.max_concurrent == 1
    assert {r.status for r in panel.request_log} == {200}


async def test_concurrent_first_calls_share_one_token_request(
    start_panel: PanelStarter, make_client: ClientFactory
) -> None:
    panel = await start_panel(latency=0.01, concurrent_request_error=True)
    client = make_client(panel.host)
    await asyncio.gather(*[client.get_json(PANEL_COND) for _ in range(5)])
    assert names(panel).count("tokenGet") == 1


async def test_get_requests_carry_no_form(
    panel: FakePanel, make_client: ClientFactory
) -> None:
    client = make_client(panel.host)
    await client.get_json(PANEL_COND)
    logged = panel.request_log[-1]
    assert (logged.method, endpoint_name(logged.endpoint), logged.form) == (
        "GET",
        "panelCondGet",
        {},
    )


@pytest.mark.parametrize(
    ("form", "expected"),
    [
        pytest.param({"max_count": 10}, {"max_count": "10"}, id="int-value"),
        pytest.param({"id": "dev-1"}, {"id": "dev-1"}, id="str-value"),
        pytest.param(
            {"exec": "a=1&z=2&sw=on&pd="},
            {"exec": "a=1&z=2&sw=on&pd="},
            id="ampersand-and-equals-are-encoded",
        ),
        pytest.param({"smstext": "ü +x y"}, {"smstext": "ü +x y"}, id="unicode-plus"),
        pytest.param({"a": "1", "b": "2"}, {"a": "1", "b": "2"}, id="two-fields"),
    ],
)
async def test_post_forms_are_urlencoded(
    panel: FakePanel,
    make_client: ClientFactory,
    form: dict[str, str | int],
    expected: dict[str, str],
) -> None:
    client = make_client(panel.host)
    await client.post_json(LOGS, form)
    logged = panel.request_log[-1]
    assert (logged.method, endpoint_name(logged.endpoint), logged.form) == (
        "POST",
        "logsGet",
        expected,
    )


async def test_control_characters_in_json_are_cleaned(
    panel: FakePanel, make_client: ClientFactory
) -> None:
    client = make_client(panel.host)
    data = await client.get_json(DEVICE_LIST)
    rows = data["senrows"]
    assert [row["rssi"] for row in rows] == ["{WEB_MSG_RSSI} 9", "{WEB_MSG_RSSI} 8"]
    assert rows[1]["status"] == "{WEB_MSG_PSM_POWER} 0"


async def test_request_raw_returns_the_bytes_untouched(
    panel: FakePanel, make_client: ClientFactory
) -> None:
    client = make_client(panel.host)
    raw = await client.request_raw("GET", DEVICE_LIST)
    stored = (FIXTURE / "deviceListGet.txt").read_bytes()
    assert (raw.status, raw.body) == (200, stored)
    assert all(control in raw.body for control in (b"\t", b"\r", b"\x0c"))
    assert raw.text == stored.decode()


async def test_request_raw_post_sends_the_form(
    panel: FakePanel, make_client: ClientFactory
) -> None:
    client = make_client(panel.host)
    raw = await client.request_raw("POST", EDIT, {"id": "dev-2"})
    assert raw.body == (FIXTURE / "deviceEditGet__dev-2.txt").read_bytes()
    assert panel.request_log[-1].form == {"id": "dev-2"}


async def test_request_raw_without_token_omits_the_header(
    panel: FakePanel, make_client: ClientFactory
) -> None:
    client = make_client(panel.host)
    with pytest.raises(LupusAuthenticationError):
        await client.request_raw("GET", PANEL_COND, send_token=False)
    probes = [
        r for r in panel.request_log if endpoint_name(r.endpoint) == "panelCondGet"
    ]
    assert [("x-token" in lower_headers(r), r.status) for r in probes] == [(False, 401)]
    assert lower_headers(probes[0])["authorization"] == basic()


async def test_request_raw_with_token_override_sends_that_token(
    panel: FakePanel, make_client: ClientFactory
) -> None:
    client = make_client(panel.host)
    with pytest.raises(LupusAuthenticationError):
        await client.request_raw("GET", PANEL_COND, token_override="bogus-token")
    probes = [
        r for r in panel.request_log if endpoint_name(r.endpoint) == "panelCondGet"
    ]
    assert [lower_headers(r)["x-token"] for r in probes] == ["bogus-token"]


async def test_logout_calls_the_endpoint_exactly_once(
    panel: FakePanel, make_client: ClientFactory
) -> None:
    client = make_client(panel.host)
    await client.get_json(PANEL_COND)
    await client.logout()
    assert names(panel).count("logout") == 1
    logged = [r for r in panel.request_log if endpoint_name(r.endpoint) == "logout"]
    assert [(r.method, r.status) for r in logged] == [("GET", 200)]


async def test_requests_work_again_after_logout(
    panel: FakePanel, make_client: ClientFactory
) -> None:
    client = make_client(panel.host)
    await client.get_json(PANEL_COND)
    await client.logout()
    assert await client.get_json(PANEL_COND) == json.loads(
        (FIXTURE / "panelCondGet.txt").read_text()
    )


async def test_custom_credentials_are_used_for_basic_auth(
    start_panel: PanelStarter, make_client: ClientFactory
) -> None:
    panel = await start_panel(username="other", password="secret-2")
    client = make_client(panel.host, username="other", password="secret-2")
    assert (await client.get_json(PANEL_COND))["updates"]["alarm_ex"] == 0
    assert {lower_headers(r)["authorization"] for r in panel.request_log} == {
        basic("other", "secret-2")
    }


async def test_wrong_password_raises_authentication_error(
    start_panel: PanelStarter, make_client: ClientFactory
) -> None:
    panel = await start_panel(password="right")
    client = make_client(panel.host, password="wrong")
    with pytest.raises(LupusAuthenticationError):
        await client.get_json(PANEL_COND)


async def test_authentication_error_does_not_leak_the_password(
    start_panel: PanelStarter, make_client: ClientFactory
) -> None:
    panel = await start_panel(password="right-Zq81")
    client = make_client(panel.host, password="wrong-Xk42")
    with pytest.raises(LupusAuthenticationError) as excinfo:
        await client.get_json(PANEL_COND)
    assert "wrong-Xk42" not in repr(excinfo.value) + str(excinfo.value.__cause__)


@pytest.mark.parametrize(
    ("status", "error", "warmups"),
    [
        # A 401 on a cached token is retried (see test_client_hardening), so the
        # plain mapping is checked with a token fetched in the same call.
        pytest.param(401, LupusAuthenticationError, 0, id="401-auth"),
        pytest.param(404, LupusResponseError, 1, id="404-response"),
        pytest.param(500, LupusResponseError, 1, id="500-response"),
        pytest.param(503, LupusResponseError, 1, id="503-response"),
    ],
)
async def test_error_status_maps_to_library_exception(
    panel: FakePanel,
    make_client: ClientFactory,
    status: int,
    error: type[Exception],
    warmups: int,
) -> None:
    client = make_client(panel.host)
    for _ in range(warmups):
        await client.get_json(PANEL_COND)
    panel.fail_next(status)
    with pytest.raises(error):
        await client.get_json(PANEL_COND)


async def test_client_recovers_after_a_failed_request(
    panel: FakePanel, make_client: ClientFactory
) -> None:
    client = make_client(panel.host)
    panel.fail_next(500)
    with pytest.raises(LupusResponseError):
        await client.get_json(PANEL_COND)
    assert (await client.get_json(PANEL_COND))["updates"]["alarm_ex"] == 0
