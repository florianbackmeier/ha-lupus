"""Sensors: signal strength of the panel and its devices."""

from homeassistant.components.sensor import SensorEntity, SensorStateClass
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import LupusConfigEntry
from .coordinator import LupusFastCoordinator
from .entity import LupusEntity

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: LupusConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the panel signal sensor now and device ones as devices show up."""
    coordinator = entry.runtime_data.fast
    async_add_entities([SignalStrength(coordinator, None)])
    known: set[str] = set()

    @callback
    def add_devices() -> None:
        new = [
            SignalStrength(coordinator, device_id)
            for device_id, device in coordinator.data.devices.items()
            if device_id not in known and bool(device.rssi)
        ]
        known.update(sensor._device_id for sensor in new if sensor._device_id)
        async_add_entities(new)

    add_devices()
    entry.async_on_unload(coordinator.async_add_listener(add_devices))


class SignalStrength(LupusEntity, SensorEntity):
    """Radio signal strength, 0 to 9."""

    _attr_translation_key = "signal_strength"
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_entity_registry_enabled_default = False
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(
        self, coordinator: LupusFastCoordinator, device_id: str | None
    ) -> None:
        """Create the sensor."""
        super().__init__(coordinator, device_id, "signal_strength")

    @property
    def native_value(self) -> int | None:
        """The signal strength."""
        if self._device_id is None:
            status = self.coordinator.data.status
            return None if status is None else status.rssi
        return self.device.rssi
