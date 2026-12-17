"""Buttons: the learned modes of IR controllers (type 52)."""

from functools import partial
from collections.abc import Callable, Iterable

from homeassistant.components.button import ButtonEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from lupus.models import Device, DeviceType

from . import LupusConfigEntry
from .coordinator import LupusFastCoordinator
from .entity import LupusEntity, async_add_device_entities

PARALLEL_UPDATES = 1


async def async_setup_entry(
    hass: HomeAssistant,
    entry: LupusConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add one button per learned mode as the controller reports them."""
    coordinator = entry.runtime_data.fast

    def build(device_id: str, device: Device) -> Iterable[tuple[str, Callable[[], LupusEntity]]]:
        if device.type is not DeviceType.IR_CONTROLLER:
            return
        yield "query_leds", partial(QueryLeds, coordinator, device_id)
        for mode in device.ir_modes:
            yield f"mode_{mode}", partial(IrMode, coordinator, device_id, mode)

    async_add_device_entities(entry, async_add_entities, build)


class IrMode(LupusEntity, ButtonEntity):
    """Sends one learned IR mode; the label is the user's own text from the panel."""

    def __init__(
        self, coordinator: LupusFastCoordinator, device_id: str, mode: int
    ) -> None:
        """Create the button."""
        super().__init__(coordinator, device_id, f"mode_{mode}")
        self._mode = mode

    @property
    def name(self) -> str:
        """The label the panel stores for the mode."""
        device = self.coordinator.data.devices.get(self._device_id or "")
        labels = {} if device is None else device.ir_modes
        return labels.get(self._mode, f"Mode {self._mode}")

    async def async_press(self) -> None:
        """Send the mode."""
        await self.async_command(
            self.coordinator.panel.async_ir_command(self._device_id or "", self._mode)
        )


class QueryLeds(LupusEntity, ButtonEntity):
    """Asks the controller for its LED state."""

    _attr_translation_key = "query_leds"
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_entity_registry_enabled_default = False

    def __init__(self, coordinator: LupusFastCoordinator, device_id: str) -> None:
        """Create the button."""
        super().__init__(coordinator, device_id, "query_leds")

    async def async_press(self) -> None:
        """Query the LEDs."""
        await self.async_command(
            self.coordinator.panel.async_ir_led_query(self._device_id or "")
        )
