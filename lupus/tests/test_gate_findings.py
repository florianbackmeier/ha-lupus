"""Phase 2 gate review findings: config serialisation, shutdown, SMS provider, Unicode."""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING, Any

import aiohttp
import pytest
from helpers import basic, call, get_token
from write_helpers import FULL, FakeSleep, non_token

import lupus
from lupus import LupusCommandError, LupusPanel, commands
from lupus.commands import LockAction
from lupus.models import ArmMode

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from conftest import ClientFactory, PanelStarter

    from lupus.testing import FakePanel

type Built = tuple[FakePanel, LupusPanel]
type Builder = Callable[..., Awaitable[Built]]

NUMBER = "+10000000001"


@pytest.fixture
def build(start_panel: PanelStarter, make_client: ClientFactory) -> Builder:
    async def _build(**panel_kwargs: Any) -> Built:
        fake = await start_panel(fixture=FULL)
        options: dict[str, Any] = {
            "form_budget": 0,
            "debounce": 0.0,
            "sleep": FakeSleep(),
        } | panel_kwargs
        panel = LupusPanel(make_client(fake.host), **options)
        await panel.async_update_fast()
        await panel.async_update_slow()
        return fake, panel

    return _build


async def test_concurrent_config_changes_on_one_device_are_serialised(
    build: Builder, make_client: ClientFactory
) -> None:
    fake, panel = await build()
    fake.latency = 0.05
    start = len(fake.request_log)
    await asyncio.gather(
        panel.async_set_device_config("syn-01", {"bypass": 1}),
        panel.async_set_device_config("syn-01", {"name": "Front"}),
    )
    fake.latency = 0.0
    stored = await make_client(fake.host).post_json(
        "/action/deviceEditGet", {"id": "syn-01"}
    )
    ssform = stored["forms"]["ssform"]
    assert non_token(fake, start)[:4] == [
        "deviceEditGet",
        "deviceEditPost",
        "deviceEditGet",
        "deviceEditPost",
    ]
    assert (ssform["scond_bypass"], ssform["sname"]) == (1, "Front")


async def test_config_changes_on_different_devices_both_complete(
    build: Builder,
) -> None:
    fake, panel = await build()
    await asyncio.gather(
        panel.async_set_device_config("syn-01", {"bypass": 1}),
        panel.async_set_device_config("syn-04", {"name": "Other"}),
    )
    posts = [r.form["id"] for r in fake.writes if r.endpoint.endswith("deviceEditPost")]
    assert sorted(posts) == ["syn-01", "syn-04"]


async def test_shutdown_stops_writes_queued_behind_the_client_lock(
    build: Builder,
) -> None:
    fake, panel = await build(debounce=0.05)
    fake.latency = 0.3
    first = asyncio.create_task(panel.async_set_level("syn-08", 40))
    await asyncio.sleep(0.12)
    queued = [
        asyncio.create_task(panel.async_set_mode(1, ArmMode.ARMED)),
        asyncio.create_task(panel.async_lock("syn-07", LockAction.UNLOCK)),
        asyncio.create_task(panel.async_switch("syn-15", True)),
        asyncio.create_task(
            panel.async_send_sms(lupus.SmsProvider.SIM, NUMBER, "queued text")
        ),
        asyncio.create_task(panel.async_set_device_config("syn-01", {"bypass": 1})),
    ]
    await asyncio.sleep(0.05)
    await panel.async_shutdown()
    results = await asyncio.gather(first, *queued, return_exceptions=True)
    await asyncio.sleep(0.8)
    seen = set(non_token(fake))
    assert (
        seen
        & {
            "panelCondPost",
            "nukiCmd",
            "haExecutePost",
            "sendSMSPost",
            "deviceEditGet",
            "deviceEditPost",
        }
        == set()
    )
    assert [
        isinstance(r, asyncio.CancelledError | LupusCommandError) for r in results[1:]
    ] == [True] * 5


@pytest.mark.parametrize(
    ("provider", "endpoint"),
    [
        pytest.param(
            lambda: lupus.SmsProvider.SIM, "/action/sendSMSPost", id="enum-sim"
        ),
        pytest.param(
            lambda: lupus.SmsProvider.GATEWAY,
            "/action/smsgwTestPost",
            id="enum-gateway",
        ),
        pytest.param(lambda: "sim", "/action/sendSMSPost", id="str-sim"),
        pytest.param(lambda: "gateway", "/action/smsgwTestPost", id="str-gateway"),
    ],
)
async def test_sms_provider_accepts_the_enum_and_its_plain_strings(
    build: Builder, provider: Callable[[], Any], endpoint: str
) -> None:
    fake, panel = await build()
    await panel.async_send_sms(provider(), NUMBER, "hello")
    assert [r.endpoint for r in fake.writes] == [endpoint]


@pytest.mark.parametrize(
    "provider",
    [
        pytest.param(None, id="none"),
        pytest.param("SIM2", id="unknown"),
        pytest.param(3, id="int"),
        pytest.param("", id="empty"),
    ],
)
async def test_sms_provider_anything_else_is_a_value_error_without_a_request(
    build: Builder, provider: Any
) -> None:
    fake, panel = await build()
    start = len(fake.request_log)
    with pytest.raises(ValueError, match=r"\S"):
        await panel.async_send_sms(provider, NUMBER, "hello")
    assert len(fake.request_log) == start


def ssform() -> dict[str, Any]:
    return {
        "id": "dev-1",
        "sarea": 1,
        "szone": 7,
        "sname": "Door",
        "scond_bypass": 0,
        "send_notify": "",
    }


BAD_CHARS = [
    pytest.param("\ud800", id="lone-surrogate"),
    pytest.param("\ue000", id="private-use"),
    pytest.param("\u0378", id="unassigned"),
    pytest.param("\u2028", id="line-separator"),
    pytest.param("\u2029", id="paragraph-separator"),
]


@pytest.mark.parametrize("char", BAD_CHARS)
@pytest.mark.parametrize("builder", [commands.send_sms, commands.send_sms_gateway])
def test_sms_text_rejects_surrogates_private_unassigned_and_separators(
    builder: Any, char: str
) -> None:
    with pytest.raises(ValueError, match=r"\S"):
        builder(NUMBER, f"a{char}b")


@pytest.mark.parametrize("char", BAD_CHARS)
@pytest.mark.parametrize("key", ["name", "send_notify"])
def test_device_edit_text_rejects_surrogates_private_unassigned_and_separators(
    key: str, char: str
) -> None:
    with pytest.raises(ValueError, match=r"\S"):
        commands.build_device_edit_form(ssform(), {key: f"a{char}b"})


@pytest.mark.parametrize("builder", [commands.send_sms, commands.send_sms_gateway])
def test_sms_text_keeps_umlauts_emoji_and_newlines(builder: Any) -> None:
    command = builder(NUMBER, "Gr\u00fc\u00dfe \U0001f600\nok")
    assert "Gr\u00fc\u00dfe \U0001f600\nok" in command.form.values()


@pytest.mark.parametrize("key", ["name", "send_notify"])
def test_device_edit_text_keeps_umlauts_and_emoji(key: str) -> None:
    command = commands.build_device_edit_form(ssform(), {key: "K\u00fcche \U0001f600"})
    assert "K\u00fcche \U0001f600" in command.form.values()


async def test_logged_requests_do_not_show_credentials_in_their_repr(
    panel: FakePanel, session: aiohttp.ClientSession
) -> None:
    token = await get_token(session, panel)
    await call(
        session,
        panel,
        "GET",
        "panelCondGet",
        token=token,
        authorization=basic(),
    )
    shown = "".join(repr(r) + str(r) for r in panel.request_log)
    assert [s in shown for s in (basic(), basic()[6:], token, "pass")] == [False] * 4
    assert len(panel.request_log) == 2
