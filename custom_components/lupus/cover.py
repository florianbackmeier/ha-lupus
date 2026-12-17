"""Cover: shutter relays (type 76)."""

from functools import partial
from collections.abc import Callable, Iterable
from typing import Any

from homeassistant.components.cover import (
    ATTR_POSITION,
    CoverDeviceClass,
    CoverEntity,
    CoverEntityFeature,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from lupus.commands import ShutterAction
from lupus.models import Device, DeviceType

from . import LupusConfigEntry
from .coordinator import LupusFastCoordinator
from .entity import LupusEntity, async_add_device_entities

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: LupusConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add a cover for every shutter relay."""
    coordinator = entry.runtime_data.fast

    def build(device_id: str, device: Device) -> Iterable[tuple[str, Callable[[], LupusEntity]]]:
        if device.type is DeviceType.SHUTTER:
            yield "shutter", partial(Shutter, coordinator, device_id)

    async_add_device_entities(entry, async_add_entities, build)


class Shutter(LupusEntity, CoverEntity):
    """A shutter. ⚠ VERIFY that panel level 100 means fully open."""

    _attr_name = None
    _attr_device_class = CoverDeviceClass.SHUTTER
    _attr_supported_features = (
        CoverEntityFeature.OPEN
        | CoverEntityFeature.CLOSE
        | CoverEntityFeature.STOP
        | CoverEntityFeature.SET_POSITION
    )

    def __init__(self, coordinator: LupusFastCoordinator, device_id: str) -> None:
        """Create the cover."""
        super().__init__(coordinator, device_id, "shutter")

    @property
    def current_cover_position(self) -> int | None:
        """The pending position, else the panel's."""
        position: int | None = self.coordinator.panel.effective(
            (self._device_id or "", "level"), self.device.level
        )
        return position

    @property
    def is_closed(self) -> bool | None:
        """Closed at position 0."""
        position = self.current_cover_position
        return None if position is None else position == 0

    async def _move(self, action: ShutterAction) -> None:
        await self.async_command(
            self.coordinator.panel.async_cover(self._device_id or "", action)
        )

    async def async_open_cover(self, **kwargs: Any) -> None:
        """Move up."""
        await self._move(ShutterAction.UP)

    async def async_close_cover(self, **kwargs: Any) -> None:
        """Move down."""
        await self._move(ShutterAction.DOWN)

    async def async_stop_cover(self, **kwargs: Any) -> None:
        """Stop."""
        await self._move(ShutterAction.STOP)

    async def async_set_cover_position(self, **kwargs: Any) -> None:
        """Go to a position."""
        await self.async_command(
            self.coordinator.panel.async_set_level(
                self._device_id or "", kwargs[ATTR_POSITION]
            )
        )
