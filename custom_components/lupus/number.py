"""Numbers: the auto-off delay and the settings of shutters, thermostats and meters."""

from functools import partial
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.number import (
    NumberDeviceClass,
    NumberEntityDescription,
    NumberMode,
    RestoreNumber,
)
from homeassistant.components.number import NumberEntity
from homeassistant.const import EntityCategory, UnitOfTemperature, UnitOfTime
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from lupus.models import Device, DeviceType

from . import LupusConfigEntry
from .const import AUTO_OFF_MAX_MINUTES, DOMAIN
from .coordinator import LupusFastCoordinator
from .entity import LupusEntity, async_add_device_entities

PARALLEL_UPDATES = 1

AUTO_OFF_TYPES = frozenset(
    {
        DeviceType.POWER_SWITCH,
        DeviceType.POWER_SWITCH_METER,
        DeviceType.POWER_SWITCH_V2,
        DeviceType.DIMMER,
    }
)


@dataclass(frozen=True, kw_only=True)
class DeviceNumber(NumberEntityDescription):
    """A number the panel stores for one device."""

    types: frozenset[DeviceType]
    value: Callable[[Device], float | None]
    write: str


NUMBERS = (
    DeviceNumber(
        key="open_time",
        translation_key="open_time",
        types=frozenset({DeviceType.SHUTTER}),
        native_min_value=0,
        native_max_value=240,
        native_step=0.1,
        native_unit_of_measurement=UnitOfTime.SECONDS,
        value=lambda device: device.on_time,
        write="open",
    ),
    DeviceNumber(
        key="close_time",
        translation_key="close_time",
        types=frozenset({DeviceType.SHUTTER}),
        native_min_value=0,
        native_max_value=240,
        native_step=0.1,
        native_unit_of_measurement=UnitOfTime.SECONDS,
        value=lambda device: device.off_time,
        write="close",
    ),
    # ⚠ VERIFY the unit and range of turn_time on hardware (API reference §10).
    DeviceNumber(
        key="slat_turn_time",
        translation_key="slat_turn_time",
        types=frozenset({DeviceType.SHUTTER}),
        native_min_value=0,
        native_max_value=65535,
        native_step=1,
        native_unit_of_measurement=UnitOfTime.MILLISECONDS,
        value=lambda device: device.turn_time,
        write="turn",
    ),
    DeviceNumber(
        key="temperature_offset",
        translation_key="temperature_offset",
        types=frozenset({DeviceType.THERMOSTAT}),
        device_class=NumberDeviceClass.TEMPERATURE,
        native_min_value=-2.5,
        native_max_value=2.5,
        native_step=0.5,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        value=lambda device: device.temperature_offset,
        write="offset",
    ),
    DeviceNumber(
        key="impulses_per_kwh",
        translation_key="impulses_per_kwh",
        types=frozenset({DeviceType.ELECTRIC_METER}),
        native_min_value=1,
        native_max_value=65535,
        native_step=1,
        value=lambda device: device.meter_factor,
        write="factor",
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: LupusConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add numbers as devices and their values show up."""
    coordinator = entry.runtime_data.fast

    def build(device_id: str, device: Device) -> Iterable[tuple[str, Callable[[], LupusEntity]]]:
        if device.type in AUTO_OFF_TYPES:
            yield "auto_off", partial(AutoOff, coordinator, device_id)
        for description in NUMBERS:
            if device.type in description.types and description.value(device) is not None:
                yield (
                    description.key,
                    partial(DeviceNumberEntity, coordinator, device_id, description),
                )

    async_add_device_entities(entry, async_add_entities, build)


class AutoOff(LupusEntity, RestoreNumber):
    """Minutes until the panel switches the device off again; used by the next switch-on."""

    _attr_translation_key = "auto_off"
    _attr_entity_category = EntityCategory.CONFIG
    _attr_native_min_value = 0
    _attr_native_max_value = AUTO_OFF_MAX_MINUTES
    _attr_native_step = 1
    _attr_native_unit_of_measurement = UnitOfTime.MINUTES
    _attr_mode = NumberMode.BOX

    def __init__(self, coordinator: LupusFastCoordinator, device_id: str) -> None:
        """Create the number."""
        super().__init__(coordinator, device_id, "auto_off")
        self._minutes = 0

    async def async_added_to_hass(self) -> None:
        """Restore the last value."""
        await super().async_added_to_hass()
        if (last := await self.async_get_last_number_data()) is not None:
            if last.native_value is not None:
                self._minutes = min(max(int(last.native_value), 0), AUTO_OFF_MAX_MINUTES)
        self._publish()

    async def async_will_remove_from_hass(self) -> None:
        """Forget the delay: a removed number must not keep switching devices off."""
        self.coordinator.config_entry.runtime_data.auto_off.pop(self._device_id or "", None)

    def _publish(self) -> None:
        self.coordinator.config_entry.runtime_data.auto_off[self._device_id or ""] = (
            self._minutes
        )

    @property
    def native_value(self) -> float:
        """The stored delay."""
        return self._minutes

    async def async_set_native_value(self, value: float) -> None:
        """Remember the delay; nothing is sent to the panel."""
        self._minutes = int(value)
        self._publish()
        self.async_write_ha_state()


class DeviceNumberEntity(LupusEntity, NumberEntity):
    """One numeric setting of a device."""

    entity_description: DeviceNumber
    _attr_entity_category = EntityCategory.CONFIG
    _attr_entity_registry_enabled_default = False

    def __init__(
        self,
        coordinator: LupusFastCoordinator,
        device_id: str,
        description: DeviceNumber,
    ) -> None:
        """Create the number."""
        super().__init__(coordinator, device_id, description.key)
        self.entity_description = description

    @property
    def native_value(self) -> float | None:
        """The value the panel reports."""
        return self.entity_description.value(self.device)

    async def async_set_native_value(self, value: float) -> None:
        """Write the value; shutter times are written together."""
        await self.async_require_admin()
        device = self.device
        panel = self.coordinator.panel
        device_id = self._device_id or ""
        match self.entity_description.write:
            case "open" | "close" | "turn":
                # The panel takes all three together; a missing one would be written as 0.
                on, off, turn = device.on_time, device.off_time, device.turn_time
                if on is None or off is None or turn is None:
                    raise HomeAssistantError(
                        translation_domain=DOMAIN, translation_key="command_failed"
                    )
                if self.entity_description.write == "open":
                    on = value
                elif self.entity_description.write == "close":
                    off = value
                else:
                    turn = int(value)
                call: Any = panel.async_set_shutter_times(device_id, on, off, turn)
            case "offset":
                call = panel.async_thermostat_offset(device_id, value)
            case _:
                call = panel.async_set_meter_factor(device_id, int(value))
        await self.async_command(call)
