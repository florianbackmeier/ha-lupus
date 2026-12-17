"""button: IR controller type 52 (device-mapping 5; API reference 6)."""

import importlib
from collections.abc import Iterator
from typing import Any
from unittest.mock import patch

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.const import EntityCategory, Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant.common import MockConfigEntry, snapshot_platform
from syrupy.assertion import SnapshotAssertion

from custom_components.lupus.entity import unique_id
from lupus.testing import FakePanel

from .conftest import DOMAIN
from .helpers import (
    FULL,
    assert_translated,
    fixture_json,
    load,
    read_all_forms,
    translation_keys,
    unload,
)
from .helpers_devices import (
    ENABLED,
    IR,
    UPIC_POST,
    call,
    device_of,
    entity_id,
    has_key,
    registered,
    writes,
)

BUTTON = "button"


@pytest.fixture
def panel_fixture() -> str:
    return FULL


@pytest.fixture
def only_button() -> Iterator[None]:
    with patch("custom_components.lupus.PLATFORMS", [Platform.BUTTON]):
        yield


def upic_with_modes(*extra: tuple[int, str]) -> dict[str, Any]:
    """``deviceListUPICGet`` of the fixture plus further learned modes."""
    document = fixture_json(FULL, "deviceListUPICGet")
    for number, label in extra:
        document["upicrows"][0][f"appliance_1.mode_name_{number}"] = ""
        document["upicrows"][0][f"mode_name_{number}"] = label
    return document


def test_platform_is_registered_and_serialises_updates() -> None:
    from custom_components.lupus import PLATFORMS

    module = importlib.import_module("custom_components.lupus.button")

    assert Platform.BUTTON in PLATFORMS
    assert module.PARALLEL_UPDATES == 1


@pytest.mark.usefixtures("entity_registry_enabled_by_default", "only_button")
async def test_snapshot_full_fixture(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    entity_registry: er.EntityRegistry,
    snapshot: SnapshotAssertion,
    freezer: FrozenDateTimeFactory,
) -> None:
    await load(hass, mock_config_entry)
    await read_all_forms(hass, mock_config_entry)

    await snapshot_platform(hass, entity_registry, snapshot, mock_config_entry.entry_id)
    await unload(hass, mock_config_entry)


async def test_a_mode_button_is_named_from_the_panel_label(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry
) -> None:
    await load(hass, mock_config_entry)
    await read_all_forms(hass, mock_config_entry)

    reg = registered(hass, mock_config_entry, BUTTON, IR, "mode_1")

    assert reg.unique_id == unique_id(mock_config_entry.entry_id, IR, "mode_1")
    assert reg.device_id == device_of(hass, mock_config_entry, IR)
    assert reg.translation_key is None
    assert reg.original_name == "Cool"
    assert reg.entity_category is None
    assert reg.disabled_by is None
    await unload(hass, mock_config_entry)


async def test_query_leds_is_a_disabled_diagnostic_button(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry
) -> None:
    await load(hass, mock_config_entry)
    await read_all_forms(hass, mock_config_entry)

    reg = registered(hass, mock_config_entry, BUTTON, IR, "query_leds")

    assert reg.translation_key == "query_leds"
    assert reg.unique_id == unique_id(mock_config_entry.entry_id, IR, "query_leds")
    assert reg.entity_category is EntityCategory.DIAGNOSTIC
    assert reg.disabled_by is er.RegistryEntryDisabler.INTEGRATION
    await unload(hass, mock_config_entry)


@ENABLED
@pytest.mark.parametrize(
    ("key", "form"),
    [
        pytest.param("mode_1", {"id": IR, "mode": "1"}, id="mode-1"),
        pytest.param("query_leds", {"id": IR, "led": "query"}, id="query-leds"),
    ],
)
async def test_press_sends_exactly_one_upic_command(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    key: str,
    form: dict[str, str],
) -> None:
    """API reference 6: ``deviceDoUPICPost`` ``id&mode=<n>``; LED query ``id&led=query``."""
    await load(hass, mock_config_entry)
    await read_all_forms(hass, mock_config_entry)

    await call(
        hass, BUTTON, "press", entity_id(hass, mock_config_entry, BUTTON, IR, key)
    )

    assert writes(fake_panel) == [("POST", UPIC_POST, form)]
    await unload(hass, mock_config_entry)


@ENABLED
@pytest.mark.parametrize(
    "key",
    [pytest.param("mode_1", id="mode"), pytest.param("query_leds", id="query-leds")],
)
@pytest.mark.parametrize(
    "fault",
    [
        pytest.param("rejected", id="panel-rejection"),
        pytest.param("http-500", id="connection-error"),
    ],
)
async def test_failed_press_raises_command_failed(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    key: str,
    fault: str,
) -> None:
    await load(hass, mock_config_entry)
    await read_all_forms(hass, mock_config_entry)
    {
        "rejected": lambda: fake_panel.write_result(0),
        "http-500": lambda: fake_panel.fail_endpoint("deviceDoUPICPost", 500),
    }[fault]()

    with pytest.raises(HomeAssistantError) as error:
        await call(
            hass, BUTTON, "press", entity_id(hass, mock_config_entry, BUTTON, IR, key)
        )

    assert error.value.translation_domain == DOMAIN
    assert error.value.translation_key == "command_failed"
    await unload(hass, mock_config_entry)


async def test_modes_learned_later_are_added_and_unknown_ones_are_not_invented(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
) -> None:
    await load(hass, mock_config_entry)
    await read_all_forms(hass, mock_config_entry)
    before = has_key(hass, mock_config_entry, BUTTON, IR, "mode_3")

    fake_panel.set_response("deviceListUPICGet", upic_with_modes((3, "Fan")))
    await read_all_forms(hass, mock_config_entry)

    assert before is False
    reg = registered(hass, mock_config_entry, BUTTON, IR, "mode_3")
    assert reg.original_name == "Fan"
    assert has_key(hass, mock_config_entry, BUTTON, IR, "mode_1")
    await unload(hass, mock_config_entry)


async def test_every_translation_key_exists_in_en_and_de(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry
) -> None:
    await load(hass, mock_config_entry)
    await read_all_forms(hass, mock_config_entry)

    assert_translated(BUTTON, translation_keys(hass, mock_config_entry, BUTTON))
    await unload(hass, mock_config_entry)
