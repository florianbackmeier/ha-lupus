"""``LupusPanel.has_fast_devices``: whether the fast device lists hold any row."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pytest
from write_helpers import FULL, load

from lupus import LupusPanel

if TYPE_CHECKING:
    from conftest import ClientFactory, PanelStarter

    from lupus.testing import FakePanel


async def build(
    start_panel: PanelStarter, make_client: ClientFactory
) -> tuple[FakePanel, LupusPanel]:
    fake = await start_panel(fixture=FULL)
    return fake, LupusPanel(make_client(fake.host), form_budget=0, debounce=0.0)


def serve(
    fake: FakePanel, *, sensors: list[Any] | None = None, pss: list[Any] | None = None
) -> None:
    """Replace the fast lists; ``None`` leaves the fixture's rows."""
    if sensors is not None:
        fake.set_response("deviceListGet", {"senrows": sensors})
    if pss is not None:
        fake.set_response("deviceListPSSGet", {"pssrows": pss})


async def test_false_before_the_first_poll(
    start_panel: PanelStarter, make_client: ClientFactory
) -> None:
    _, panel = await build(start_panel, make_client)

    assert panel.has_fast_devices is False


async def test_true_with_the_fixture_devices(
    start_panel: PanelStarter, make_client: ClientFactory
) -> None:
    _, panel = await build(start_panel, make_client)

    await panel.async_update_fast()

    assert panel.has_fast_devices is True


@pytest.mark.parametrize(
    ("sensors", "pss", "expected"),
    [
        pytest.param([], [], False, id="both-empty"),
        pytest.param(None, [], True, id="sensors-only"),
        pytest.param([], None, True, id="pss-only"),
    ],
)
async def test_follows_the_sensor_and_pss_lists(
    start_panel: PanelStarter,
    make_client: ClientFactory,
    sensors: list[Any] | None,
    pss: list[Any] | None,
    expected: bool,
) -> None:
    fake, panel = await build(start_panel, make_client)
    serve(fake, sensors=sensors, pss=pss)

    await panel.async_update_fast()

    assert panel.has_fast_devices is expected


async def test_ir_controllers_from_the_slow_list_do_not_count(
    start_panel: PanelStarter, make_client: ClientFactory
) -> None:
    """The IR list is read in the slow cycle, so it says nothing about the fast ones."""
    fake, panel = await build(start_panel, make_client)
    await panel.async_update_fast()
    await panel.async_update_slow()
    serve(fake, sensors=[], pss=[])

    await panel.async_update_fast()

    assert any(d.type_raw == 52 for d in panel.devices.values())
    assert panel.has_fast_devices is False


async def test_turns_true_again_when_devices_return(
    start_panel: PanelStarter, make_client: ClientFactory
) -> None:
    fake, panel = await build(start_panel, make_client)
    serve(fake, sensors=[], pss=[])
    await panel.async_update_fast()
    fake.set_response("deviceListGet", load(FULL, "deviceListGet"))
    fake.set_response("deviceListPSSGet", load(FULL, "deviceListPSSGet"))

    await panel.async_update_fast()

    assert panel.has_fast_devices is True
