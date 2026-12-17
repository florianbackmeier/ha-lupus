"""Lights: dimmers (type 66) and Hue lights (type 74)."""

from functools import partial
from collections.abc import Callable, Iterable
from typing import Any

from homeassistant.components.light import (
    ATTR_BRIGHTNESS,
    ATTR_COLOR_TEMP_KELVIN,
    ATTR_HS_COLOR,
    ColorMode,
    LightEntity,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from lupus.models import Device, DeviceType

from . import LupusConfigEntry
from .coordinator import LupusFastCoordinator
from .entity import LupusEntity, async_add_device_entities

# Debounced commands wait for their flush; a semaphore would serialise the calls and
# defeat the debounce. The library already keeps one request in flight (rule 7).
PARALLEL_UPDATES = 0

MIN_KELVIN = 2200
MAX_KELVIN = 6500


async def async_setup_entry(
    hass: HomeAssistant,
    entry: LupusConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add a light for every dimmer and Hue device."""
    coordinator = entry.runtime_data.fast

    def build(device_id: str, device: Device) -> Iterable[tuple[str, Callable[[], LupusEntity]]]:
        if device.type in (DeviceType.DIMMER, DeviceType.HUE):
            yield "light", partial(Light, coordinator, device_id)

    async_add_device_entities(entry, async_add_entities, build)


def _to_level(brightness: int) -> int:
    # Round half up: 128/255 must give 50 %, not 50.2 truncated to a different step.
    return min(100, max(0, int(brightness * 100 / 255 + 0.5)))


def _to_brightness(level: int) -> int:
    return min(255, max(0, int(level * 255 / 100 + 0.5)))


class Light(LupusEntity, LightEntity):
    """A dimmer or Hue light; pending values show at once."""

    _attr_name = None
    _attr_min_color_temp_kelvin = MIN_KELVIN
    _attr_max_color_temp_kelvin = MAX_KELVIN

    def __init__(self, coordinator: LupusFastCoordinator, device_id: str) -> None:
        """Create the light."""
        super().__init__(coordinator, device_id, "light")
        self._is_hue = coordinator.data.devices[device_id].type is DeviceType.HUE

    @property
    def _has_level(self) -> bool:
        # HA reads capabilities before availability, so a vanished device must not raise.
        device = self.coordinator.data.devices.get(self._device_id or "")
        return device is not None and device.level is not None

    @property
    def supported_color_modes(self) -> set[ColorMode]:
        """Hue: colour and temperature; dimmer: brightness when the panel reports a level."""
        if self._is_hue:
            return {ColorMode.HS, ColorMode.COLOR_TEMP}
        return {ColorMode.BRIGHTNESS if self._has_level else ColorMode.ONOFF}

    @property
    def color_mode(self) -> ColorMode:
        """The mode the light is in."""
        if self._is_hue:
            key = self._device_id or ""
            panel = self.coordinator.panel
            if panel.effective((key, "color_temp"), None) is not None:
                return ColorMode.COLOR_TEMP
            if panel.effective((key, "color"), None) is not None:
                return ColorMode.HS
            device = self.coordinator.data.devices.get(key)
            if device is not None and device.color_mode == "color_temp":
                return ColorMode.COLOR_TEMP
            return ColorMode.HS
        return ColorMode.BRIGHTNESS if self._has_level else ColorMode.ONOFF

    @property
    def is_on(self) -> bool | None:
        """On, including a pending request."""
        return self.coordinator.panel.effective_is_on(self._device_id or "")

    @property
    def brightness(self) -> int | None:
        """Brightness from the level."""
        level = self.coordinator.panel.effective(
            (self._device_id or "", "level"), self.device.level
        )
        return None if level is None else _to_brightness(level)

    @property
    def hs_color(self) -> tuple[float, float] | None:
        """Hue and saturation, including a pending request."""
        device = self.device
        pending = self.coordinator.panel.effective(
            (self._device_id or "", "color"), None
        )
        if pending is not None:
            return (float(pending[0]), float(pending[1]))
        if device.hue_degrees is None or device.saturation is None:
            return None
        return (float(device.hue_degrees), float(device.saturation))

    @property
    def color_temp_kelvin(self) -> int | None:
        """Colour temperature, including a pending request."""
        kelvin: int | None = self.coordinator.panel.effective(
            (self._device_id or "", "color_temp"), self.device.color_temp_k
        )
        return kelvin

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Switch on and apply what was asked for."""
        panel = self.coordinator.panel
        device_id = self._device_id or ""
        auto_off = self.coordinator.config_entry.runtime_data.auto_off.get(device_id)
        seconds = auto_off * 60 if auto_off else None
        if ATTR_HS_COLOR in kwargs:
            hue, saturation = kwargs[ATTR_HS_COLOR]
            await self.async_command(
                panel.async_set_hue_color(
                    device_id, round(hue), round(saturation), seconds
                )
            )
        elif ATTR_COLOR_TEMP_KELVIN in kwargs:
            await self.async_command(
                panel.async_set_color_temp(
                    device_id, kwargs[ATTR_COLOR_TEMP_KELVIN], seconds
                )
            )
        if ATTR_BRIGHTNESS in kwargs:
            await self.async_command(
                panel.async_set_level(device_id, _to_level(kwargs[ATTR_BRIGHTNESS]))
            )
        elif ATTR_HS_COLOR not in kwargs and ATTR_COLOR_TEMP_KELVIN not in kwargs:
            await self.async_command(panel.async_switch(device_id, True, seconds))

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Switch off."""
        await self.async_command(
            self.coordinator.panel.async_switch(self._device_id or "", False)
        )
