"""Switches: outlets (types 24, 48, 53) and the settings a panel device has."""

from functools import partial
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from homeassistant.components.switch import (
    SwitchDeviceClass,
    SwitchEntity,
    SwitchEntityDescription,
)
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from lupus.models import Device, DeviceType

from . import LupusConfigEntry
from .const import AUTO_OFF_MAX_MINUTES
from .coordinator import LupusFastCoordinator
from .entity import LupusEntity, async_add_device_entities

PARALLEL_UPDATES = 1

OUTLET_TYPES = frozenset(
    {DeviceType.POWER_SWITCH, DeviceType.POWER_SWITCH_METER, DeviceType.POWER_SWITCH_V2}
)


@dataclass(frozen=True, kw_only=True)
class DeviceSetting(SwitchEntityDescription):
    """A boolean setting of one panel device, written through the edit form."""

    types: frozenset[DeviceType] | None = None
    setting: str
    value: Callable[[Device], bool | None]


SETTINGS = (
    DeviceSetting(
        key="bypass",
        translation_key="bypass",
        setting="bypass",
        value=lambda device: device.bypass,
    ),
    DeviceSetting(
        key="bypass_tamper",
        translation_key="bypass_tamper",
        setting="bypass_tamper",
        value=lambda device: device.bypass_tamper,
    ),
    DeviceSetting(
        key="latch_report",
        translation_key="latch_report",
        types=frozenset({DeviceType.DOOR_CONTACT}),
        setting="schar_latch_rpt",
        value=lambda device: device.latch_report,
    ),
    DeviceSetting(
        key="slat_turning",
        translation_key="slat_turning",
        types=frozenset({DeviceType.SHUTTER}),
        setting="shutter_turn",
        value=lambda device: device.shutter_turn,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: LupusConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add outlets and device settings as devices show up."""
    coordinator = entry.runtime_data.fast

    def build(device_id: str, device: Device) -> Iterable[tuple[str, Callable[[], LupusEntity]]]:
        if device.type in OUTLET_TYPES:
            yield "outlet", partial(Outlet, coordinator, device_id)
        for description in SETTINGS:
            if (
                description.types is None or device.type in description.types
            ) and description.value(device) is not None:
                yield (
                    description.key,
                    partial(SettingSwitch, coordinator, device_id, description),
                )

    async_add_device_entities(entry, async_add_entities, build)


class Outlet(LupusEntity, SwitchEntity):
    """A power outlet; switching on uses the device's auto-off number."""

    _attr_name = None
    _attr_device_class = SwitchDeviceClass.OUTLET

    def __init__(self, coordinator: LupusFastCoordinator, device_id: str) -> None:
        """Create the switch."""
        super().__init__(coordinator, device_id, "outlet")

    @property
    def is_on(self) -> bool | None:
        """Pending request first, then the panel."""
        return self.coordinator.panel.effective_is_on(self._device_id or "")

    def _auto_off_seconds(self) -> int | None:
        minutes = self.coordinator.config_entry.runtime_data.auto_off.get(
            self._device_id or "", 0
        )
        return int(minutes * 60) if minutes else None

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Switch on, with the auto-off delay if one is set."""
        await self.async_command(
            self.coordinator.panel.async_switch(
                self._device_id or "", True, self._auto_off_seconds()
            )
        )

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Switch off."""
        await self.async_command(
            self.coordinator.panel.async_switch(self._device_id or "", False)
        )

    async def async_turn_on_for(self, duration: timedelta) -> None:
        """Switch on and let the panel switch off after ``duration``."""
        seconds = min(int(duration.total_seconds()), AUTO_OFF_MAX_MINUTES * 60)
        await self.async_command(
            self.coordinator.panel.async_switch(self._device_id or "", True, seconds)
        )


class SettingSwitch(LupusEntity, SwitchEntity):
    """One boolean setting from the device's edit form."""

    entity_description: DeviceSetting
    _attr_entity_category = EntityCategory.CONFIG
    _attr_entity_registry_enabled_default = False

    def __init__(
        self,
        coordinator: LupusFastCoordinator,
        device_id: str,
        description: DeviceSetting,
    ) -> None:
        """Create the switch."""
        super().__init__(coordinator, device_id, description.key)
        self.entity_description = description

    @property
    def is_on(self) -> bool | None:
        """The setting as the panel reports it."""
        return self.entity_description.value(self.device)

    async def _write(self, value: bool) -> None:
        await self.async_require_admin()
        await self.async_command(
            self.coordinator.panel.async_set_device_config(
                self._device_id or "", {self.entity_description.setting: value}
            )
        )

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Enable the setting."""
        await self._write(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Disable the setting."""
        await self._write(False)
