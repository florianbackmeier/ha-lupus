"""Climate: radiator thermostats (type 79)."""

from functools import partial
from collections.abc import Callable, Iterable
from typing import Any

from homeassistant.components.climate import (
    ATTR_TEMPERATURE,
    ClimateEntity,
    ClimateEntityFeature,
    HVACAction,
    HVACMode,
)
from homeassistant.const import UnitOfTemperature
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from lupus.models import Device, DeviceType

from . import LupusConfigEntry
from .coordinator import LupusFastCoordinator
from .entity import LupusEntity, async_add_device_entities

PARALLEL_UPDATES = 0

PRESET_SCHEDULE = "schedule"
PRESET_MANUAL = "manual"


async def async_setup_entry(
    hass: HomeAssistant,
    entry: LupusConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add a climate entity for every thermostat."""
    coordinator = entry.runtime_data.fast

    def build(device_id: str, device: Device) -> Iterable[tuple[str, Callable[[], LupusEntity]]]:
        if device.type is DeviceType.THERMOSTAT:
            yield "thermostat", partial(Thermostat, coordinator, device_id)

    async_add_device_entities(entry, async_add_entities, build)


class Thermostat(LupusEntity, ClimateEntity):
    """A radiator thermostat. ⚠ VERIFY the 5 to 30 °C range on hardware."""

    _attr_name = None
    _attr_translation_key = "thermostat"
    _attr_native_temperature_unit = UnitOfTemperature.CELSIUS
    _attr_hvac_modes = [HVACMode.HEAT, HVACMode.OFF]
    _attr_preset_modes = [PRESET_SCHEDULE, PRESET_MANUAL]
    _attr_min_temp = 5.0
    _attr_max_temp = 30.0
    _attr_target_temperature_step = 0.5
    _attr_supported_features = (
        ClimateEntityFeature.TARGET_TEMPERATURE
        | ClimateEntityFeature.PRESET_MODE
        | ClimateEntityFeature.TURN_ON
        | ClimateEntityFeature.TURN_OFF
    )

    def __init__(self, coordinator: LupusFastCoordinator, device_id: str) -> None:
        """Create the thermostat."""
        super().__init__(coordinator, device_id, "thermostat")

    def _pending(self, key: str, value: Any) -> Any:
        return self.coordinator.panel.effective((self._device_id or "", key), value)

    @property
    def native_current_temperature(self) -> float | None:
        """The measured temperature."""
        return self.device.readings.get("temperature")

    @property
    def native_target_temperature(self) -> float | None:
        """The setpoint, including a pending request."""
        target: float | None = self._pending("setpoint", self.device.target_temperature)
        return target

    @property
    def hvac_mode(self) -> HVACMode:
        """Off when the thermostat is switched off (the library always decides this)."""
        on = self._pending("thermostat_on", not self.device.thermostat_off)
        return HVACMode.HEAT if on else HVACMode.OFF

    @property
    def hvac_action(self) -> HVACAction | None:
        """Heating while the valve is open."""
        if self.hvac_mode is HVACMode.OFF:
            return HVACAction.OFF
        valve = self.device.valve_pct
        if valve is None:
            return None
        return HVACAction.HEATING if valve > 0 else HVACAction.IDLE

    @property
    def preset_mode(self) -> str | None:
        """Schedule or manual."""
        auto = self._pending("thermostat_auto", self.device.thermostat_auto)
        if auto is None:
            return None
        return PRESET_SCHEDULE if auto else PRESET_MANUAL

    async def async_set_temperature(self, **kwargs: Any) -> None:
        """Set the setpoint."""
        if (target := kwargs.get(ATTR_TEMPERATURE)) is None:
            return
        await self.async_command(
            self.coordinator.panel.async_thermostat_setpoint(
                self._device_id or "", float(target)
            )
        )

    async def async_set_hvac_mode(self, hvac_mode: HVACMode) -> None:
        """Switch on or off."""
        await self.async_command(
            self.coordinator.panel.async_thermostat_mode(
                self._device_id or "", hvac_mode is HVACMode.HEAT
            )
        )

    async def async_set_preset_mode(self, preset_mode: str) -> None:
        """Select schedule or manual operation."""
        await self.async_command(
            self.coordinator.panel.async_thermostat_schedule(
                self._device_id or "", preset_mode == PRESET_SCHEDULE
            )
        )
