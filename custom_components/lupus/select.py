"""Selects: the response a device triggers and the mode of an outlet."""

from functools import partial
from collections.abc import Callable, Iterable
from dataclasses import dataclass

from homeassistant.components.select import SelectEntity, SelectEntityDescription
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from lupus.models import Device, DeviceType

from . import LupusConfigEntry
from .coordinator import LupusFastCoordinator
from .entity import LupusEntity, async_add_device_entities

PARALLEL_UPDATES = 1

# Panel values of the response options (API reference §8.11, ioBroker sresp tables).
_NAMED = {
    "doorbell": 3,
    "burglar": 5,
    "smoke": 6,
    "medical": 7,
    "water": 8,
    "silent": 9,
    "panic": 10,
    "emergency": 11,
    "fire": 12,
    "co": 13,
    "emergency_silent": 15,
    "gas": 18,
    "heat": 19,
}
_EVENTS = {f"sensor_event_{n}": 99 + n for n in range(1, 17)}
_SCENES = {f"scene_{n}": 149 + n for n in range(1, 17)}
_NO_ANSWER = {"no_answer": 0}

_WITH_DOORBELL = {**_NAMED, **_EVENTS, **_SCENES}
_WITHOUT_DOORBELL = {k: v for k, v in _WITH_DOORBELL.items() if k != "doorbell"}
_BUTTONS = {**_NO_ANSWER, **_WITHOUT_DOORBELL}

RESPONSES: dict[str, dict[str, int]] = {
    "sresp_button_123": _WITH_DOORBELL,
    "sresp_emergency": _WITH_DOORBELL,
    "sresp_button_456": _WITHOUT_DOORBELL,
    "sresp_button_789": _WITHOUT_DOORBELL,
    **{f"sresp_button_{n}": _BUTTONS for n in range(1, 5)},
}
MODES = {"switch": 0, "push_button": 1}
# Only these carry button responses; every ssform has the fields (real capture), so the
# type decides (ioBroker lupusec.ts:663).
RESPONSE_TYPES = frozenset(
    {
        DeviceType.PANIC_BUTTON,
        DeviceType.KEYPAD_OUTDOOR,
        DeviceType.KEYPAD,
        DeviceType.SMART_SWITCH,
    }
)
OUTLET_TYPES = frozenset(
    {DeviceType.POWER_SWITCH, DeviceType.POWER_SWITCH_METER, DeviceType.POWER_SWITCH_V2}
)


@dataclass(frozen=True, kw_only=True)
class DeviceSelect(SelectEntityDescription):
    """A select backed by one setting of the device's edit form."""

    setting: str
    values: dict[str, int]
    read: Callable[[Device], int | None]
    types: frozenset[DeviceType] | None = None


def _response(name: str) -> Callable[[Device], int | None]:
    return lambda device: device.responses.get(name)


def _mode(device: Device) -> int | None:
    return None if device.always_off is None else int(device.always_off)


SELECTS = (
    *(
        DeviceSelect(
            key=name,
            translation_key=name,
            entity_category=EntityCategory.CONFIG,
            entity_registry_enabled_default=False,
            options=list(values),
            setting=name,
            values=values,
            read=_response(name),
            types=RESPONSE_TYPES,
        )
        for name, values in RESPONSES.items()
    ),
    DeviceSelect(
        key="switch_mode",
        translation_key="switch_mode",
        entity_category=EntityCategory.CONFIG,
        entity_registry_enabled_default=False,
        options=list(MODES),
        setting="always_off",
        values=MODES,
        read=_mode,
        types=OUTLET_TYPES,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: LupusConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add selects for the settings a device's form carries."""
    coordinator = entry.runtime_data.fast

    def build(device_id: str, device: Device) -> Iterable[tuple[str, Callable[[], LupusEntity]]]:
        for description in SELECTS:
            if (description.types is None or device.type in description.types) and (
                description.read(device) is not None
            ):
                yield (
                    description.key,
                    partial(ResponseSelect, coordinator, device_id, description),
                )

    async_add_device_entities(entry, async_add_entities, build)


class ResponseSelect(LupusEntity, SelectEntity):
    """One choice out of the values the panel accepts for a setting."""

    entity_description: DeviceSelect

    def __init__(
        self,
        coordinator: LupusFastCoordinator,
        device_id: str,
        description: DeviceSelect,
    ) -> None:
        """Create the select."""
        super().__init__(coordinator, device_id, description.key)
        self.entity_description = description

    @property
    def current_option(self) -> str | None:
        """The option for the panel's value; unknown if the panel holds another one."""
        description = self.entity_description
        value = description.read(self.device)
        return next((o for o, v in description.values.items() if v == value), None)

    async def async_select_option(self, option: str) -> None:
        """Write the option's value."""
        await self.async_require_admin()
        description = self.entity_description
        await self.async_command(
            self.coordinator.panel.async_set_device_config(
                self._device_id or "", {description.setting: description.values[option]}
            )
        )
