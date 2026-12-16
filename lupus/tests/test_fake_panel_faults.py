"""FakePanel fault injection and read-only behaviour (testing-strategy §3)."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

import aiohttp
import pytest
from helpers import basic, call, get_token, names

from lupus import (
    LupusAuthenticationError,
    LupusOverloadError,
    LupusResponseError,
)
from lupus.testing.fake_panel import DEFAULT_FIXTURE, FIXTURES_DIR

if TYPE_CHECKING:
    from conftest import ClientFactory, PanelStarter

    from lupus.testing import FakePanel

FIXTURE = FIXTURES_DIR / DEFAULT_FIXTURE


async def status_of(
    session: aiohttp.ClientSession,
    panel: FakePanel,
    endpoint: str,
    token: str,
    method: str = "GET",
    form: dict[str, str] | None = None,
) -> tuple[int, bytes]:
    return await call(
        session, panel, method, endpoint, token=token, authorization=basic(), form=form
    )


@pytest.mark.parametrize(
    "endpoint",
    ["panelCondPost", "haExecutePost", "deviceSwitchDimmerPost", "nukiCmd"],
)
@pytest.mark.parametrize("method", ["GET", "POST"])
async def test_write_endpoints_do_not_exist_and_answer_404(
    panel: FakePanel, session: aiohttp.ClientSession, endpoint: str, method: str
) -> None:
    token = await get_token(session, panel)
    status, _ = await status_of(session, panel, endpoint, token, method, {"mode": "1"})
    assert status == 404


async def test_set_response_with_text_replaces_the_served_file(
    panel: FakePanel, session: aiohttp.ClientSession
) -> None:
    panel.set_response("panelCondGet", "hello")
    token = await get_token(session, panel)
    assert await status_of(session, panel, "panelCondGet", token) == (200, b"hello")


async def test_set_response_with_bytes_keeps_raw_bytes(
    panel: FakePanel, session: aiohttp.ClientSession
) -> None:
    payload = b'{"a":"x\ty\r\x0c"}'
    panel.set_response("panelCondGet", payload)
    token = await get_token(session, panel)
    assert await status_of(session, panel, "panelCondGet", token) == (200, payload)


async def test_set_response_with_mapping_is_json_dumped(
    panel: FakePanel, session: aiohttp.ClientSession
) -> None:
    panel.set_response("panelCondGet", {"updates": {"alarm_ex": 2}})
    token = await get_token(session, panel)
    status, body = await status_of(session, panel, "panelCondGet", token)
    assert (status, json.loads(body)) == (200, {"updates": {"alarm_ex": 2}})


async def test_set_response_for_one_device_form_only(
    start_panel: PanelStarter, session: aiohttp.ClientSession
) -> None:
    panel = await start_panel(fixture="XT2_0.0.3.5L")
    panel.set_response("deviceEditGet", "custom", device_id="dev-3")
    token = await get_token(session, panel)
    custom = await status_of(
        session, panel, "deviceEditGet", token, "POST", {"id": "dev-3"}
    )
    other = await status_of(
        session, panel, "deviceEditGet", token, "POST", {"id": "dev-4"}
    )
    real = FIXTURES_DIR / "XT2_0.0.3.5L"
    assert custom == (200, b"custom")
    assert other == (200, (real / "deviceEditGet__dev-4.txt").read_bytes())


async def test_set_response_can_add_an_endpoint_the_fixture_lacks(
    panel: FakePanel, session: aiohttp.ClientSession
) -> None:
    panel.set_response("deviceEditThermoGet", "x", device_id="dev-3")
    token = await get_token(session, panel)
    assert await status_of(
        session, panel, "deviceEditThermoGet", token, "POST", {"id": "dev-3"}
    ) == (200, b"x")


async def test_set_response_does_not_touch_the_fixture_files(panel: FakePanel) -> None:
    before = (FIXTURE / "panelCondGet.txt").read_bytes()
    panel.set_response("panelCondGet", "changed")
    assert (FIXTURE / "panelCondGet.txt").read_bytes() == before


async def test_fail_endpoint_answers_status_with_empty_body_then_recovers(
    panel: FakePanel, session: aiohttp.ClientSession
) -> None:
    panel.fail_endpoint("panelCondGet", 500)
    token = await get_token(session, panel)
    first = await status_of(session, panel, "panelCondGet", token)
    second = await status_of(session, panel, "panelCondGet", token)
    assert (first, second[0]) == ((500, b""), 200)


async def test_fail_endpoint_times(
    panel: FakePanel, session: aiohttp.ClientSession
) -> None:
    panel.fail_endpoint("panelCondGet", 502, times=3)
    token = await get_token(session, panel)
    statuses = [
        (await status_of(session, panel, "panelCondGet", token))[0] for _ in range(4)
    ]
    assert statuses == [502, 502, 502, 200]


async def test_fail_endpoint_only_hits_that_endpoint(
    panel: FakePanel, session: aiohttp.ClientSession
) -> None:
    panel.fail_endpoint("deviceListGet", 500)
    token = await get_token(session, panel)
    other = await status_of(session, panel, "panelCondGet", token)
    target = await status_of(session, panel, "deviceListGet", token)
    assert (other[0], target[0]) == (200, 500)


async def test_fail_endpoint_sends_the_given_headers(
    panel: FakePanel, session: aiohttp.ClientSession
) -> None:
    panel.fail_endpoint("panelCondGet", 429, headers={"Retry-After": "3"})
    token = await get_token(session, panel)
    async with session.get(
        f"http://{panel.host}/action/panelCondGet",
        headers={"Authorization": basic(), "X-Token": token},
    ) as response:
        assert (response.status, response.headers["Retry-After"]) == (429, "3")


async def test_fail_endpoint_does_not_consume_the_global_queue(
    panel: FakePanel, session: aiohttp.ClientSession
) -> None:
    panel.fail_next(503)
    panel.fail_endpoint("deviceListGet", 500)
    token = await get_token(session, panel)
    on_target = await status_of(session, panel, "deviceListGet", token)
    on_global = await status_of(session, panel, "panelCondGet", token)
    assert (on_target[0], on_global[0]) == (500, 503)


async def test_fail_endpoint_is_logged_with_its_status(
    panel: FakePanel, session: aiohttp.ClientSession
) -> None:
    panel.fail_endpoint("panelCondGet", 500)
    token = await get_token(session, panel)
    await status_of(session, panel, "panelCondGet", token)
    assert [
        (n, r.status) for n, r in zip(names(panel), panel.request_log, strict=True)
    ] == [
        ("tokenGet", 200),
        ("panelCondGet", 500),
    ]


async def test_clear_faults_removes_pending_failures(
    panel: FakePanel, session: aiohttp.ClientSession
) -> None:
    panel.fail_next(503)
    panel.fail_endpoint("panelCondGet", 500, times=5)
    panel.clear_faults()
    token = await get_token(session, panel)
    assert (await status_of(session, panel, "panelCondGet", token))[0] == 200


async def test_clear_faults_keeps_replaced_responses(
    panel: FakePanel, session: aiohttp.ClientSession
) -> None:
    panel.set_response("panelCondGet", "kept")
    panel.clear_faults()
    token = await get_token(session, panel)
    assert await status_of(session, panel, "panelCondGet", token) == (200, b"kept")


async def test_429_with_retry_after_becomes_an_overload_error(
    panel: FakePanel, make_client: ClientFactory
) -> None:
    panel.fail_endpoint("panelCondGet", 429, headers={"Retry-After": "12"})
    client = make_client(panel.host)
    with pytest.raises(LupusOverloadError) as error:
        await client.get_json("/action/panelCondGet")
    assert (error.value.status, error.value.retry_after) == (429, 12)


async def test_503_without_retry_after_has_no_hint(
    panel: FakePanel, make_client: ClientFactory
) -> None:
    panel.fail_endpoint("panelCondGet", 503)
    client = make_client(panel.host)
    with pytest.raises(LupusOverloadError) as error:
        await client.get_json("/action/panelCondGet")
    assert error.value.retry_after is None


async def test_500_is_a_response_error_with_status(
    panel: FakePanel, make_client: ClientFactory
) -> None:
    panel.fail_endpoint("panelCondGet", 500)
    client = make_client(panel.host)
    with pytest.raises(LupusResponseError) as error:
        await client.get_json("/action/panelCondGet")
    assert error.value.status == 500


async def test_repeated_401_is_an_authentication_error(
    panel: FakePanel, make_client: ClientFactory
) -> None:
    panel.fail_endpoint("panelCondGet", 401, times=2)
    client = make_client(panel.host)
    with pytest.raises(LupusAuthenticationError):
        await client.get_json("/action/panelCondGet")


async def test_single_401_on_a_cached_token_is_renewed_transparently(
    panel: FakePanel, make_client: ClientFactory
) -> None:
    client = make_client(panel.host)
    await client.get_json("/action/panelCondGet")
    panel.fail_endpoint("panelCondGet", 401)
    result = await client.get_json("/action/panelCondGet")
    assert result["updates"]["alarm_ex"] == 0
