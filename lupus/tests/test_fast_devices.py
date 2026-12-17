"""``LupusPanel.has_fast_devices`` and ``cameras_complete`` (the stale-removal guards)."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pytest
from write_helpers import FULL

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
    """Replace the fast lists; ``None`` leaves what is served."""
    if sensors is not None:
        fake.set_response("deviceListGet", {"senrows": sensors})
    if pss is not None:
        fake.set_response("deviceListPSSGet", {"pssrows": pss})


async def test_true_on_a_fresh_panel(
    start_panel: PanelStarter, make_client: ClientFactory
) -> None:
    """Nothing had rows yet, so nothing can have gone empty."""
    _, panel = await build(start_panel, make_client)

    assert panel.has_fast_devices is True


async def test_true_with_both_lists_populated(
    start_panel: PanelStarter, make_client: ClientFactory
) -> None:
    _, panel = await build(start_panel, make_client)

    await panel.async_update_fast()

    assert panel.has_fast_devices is True


@pytest.mark.parametrize(
    ("emptied", "expected"),
    [
        pytest.param({"sensors": []}, False, id="sensors-emptied-pss-still-has-rows"),
        pytest.param({"pss": []}, False, id="pss-emptied-sensors-still-have-rows"),
        pytest.param({"sensors": [], "pss": []}, False, id="both-emptied"),
    ],
)
async def test_false_when_a_list_that_had_rows_is_empty_now(
    start_panel: PanelStarter,
    make_client: ClientFactory,
    emptied: dict[str, list[Any]],
    expected: bool,
) -> None:
    """An empty answer is more often a failed read than an empty panel."""
    fake, panel = await build(start_panel, make_client)
    await panel.async_update_fast()
    serve(fake, **emptied)

    await panel.async_update_fast()

    assert panel.has_fast_devices is expected


@pytest.mark.parametrize(
    "never",
    [
        pytest.param({"pss": []}, id="never-had-pss-rows"),
        pytest.param({"sensors": []}, id="never-had-sensor-rows"),
        pytest.param({"sensors": [], "pss": []}, id="never-had-any-rows"),
    ],
)
async def test_true_when_a_list_never_had_rows(
    start_panel: PanelStarter, make_client: ClientFactory, never: dict[str, list[Any]]
) -> None:
    fake, panel = await build(start_panel, make_client)
    serve(fake, **never)

    await panel.async_update_fast()

    assert panel.has_fast_devices is True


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


async def test_turns_true_again_when_the_rows_return(
    start_panel: PanelStarter, make_client: ClientFactory
) -> None:
    fake, panel = await build(start_panel, make_client)
    await panel.async_update_fast()
    original = {
        "senrows": [{"sid": "x"}],
    }
    serve(fake, sensors=[])
    await panel.async_update_fast()
    assert panel.has_fast_devices is False

    fake.set_response("deviceListGet", original)
    await panel.async_update_fast()

    assert panel.has_fast_devices is True


async def test_cameras_are_incomplete_before_the_first_slow_update(
    start_panel: PanelStarter, make_client: ClientFactory
) -> None:
    _, panel = await build(start_panel, make_client)

    await panel.async_update_fast()

    assert panel.cameras_complete is False


async def test_cameras_are_complete_after_the_camera_list_was_read_and_stay_so(
    start_panel: PanelStarter, make_client: ClientFactory
) -> None:
    fake, panel = await build(start_panel, make_client)
    await panel.async_update_slow()
    assert panel.cameras_complete is True

    fake.fail_endpoint("ipcamGet", 500, times=3)
    await panel.async_update_slow()

    assert panel.cameras_complete is True


async def test_cameras_stay_incomplete_when_the_endpoint_fails_on_the_first_cycle(
    start_panel: PanelStarter, make_client: ClientFactory
) -> None:
    fake, panel = await build(start_panel, make_client)
    fake.fail_endpoint("ipcamGet", 500, times=1)

    await panel.async_update_slow()

    assert panel.cameras_complete is False
    await panel.async_update_slow()
    assert panel.cameras_complete is True
