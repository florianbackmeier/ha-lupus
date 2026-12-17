"""The panel's log as an event entity."""

from homeassistant.components.event import EventEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from lupus.models import LogCategory, LogEntry

from . import LupusConfigEntry
from .coordinator import LupusFastCoordinator, LupusSlowCoordinator
from .entity import LupusEntity, forget_on_remove

PARALLEL_UPDATES = 0

EVENT_TYPES = tuple(category.value for category in LogCategory)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: LupusConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the panel log entity."""
    data = entry.runtime_data
    async_add_entities([PanelLog(data.fast, data.slow)])
    known: set[str] = set()

    @callback
    def add_devices() -> None:
        new = [
            forget_on_remove(
                DeviceActivity(data.fast, data.slow, device_id), known, device_id
            )
            for device_id in data.fast.data.devices
            if device_id not in known
        ]
        known.update(event._device_id for event in new if event._device_id)
        async_add_entities(new)

    add_devices()
    entry.async_on_unload(data.fast.async_add_listener(add_devices))


class PanelLog(LupusEntity, EventEntity):
    """Fires once for each new log row."""

    _attr_translation_key = "panel_log"
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_entity_registry_enabled_default = False
    _attr_event_types = list(EVENT_TYPES)

    def __init__(
        self, coordinator: LupusFastCoordinator, slow: LupusSlowCoordinator
    ) -> None:
        """Create the entity."""
        super().__init__(coordinator, None, "panel_log")
        self._slow = slow

    async def async_added_to_hass(self) -> None:
        """Listen to the slow cycle, where log rows arrive."""
        await super().async_added_to_hass()
        self.async_on_remove(self._slow.async_add_listener(self._handle_logs))

    @callback
    def _handle_logs(self) -> None:
        data = self._slow.data
        if data is None or not data.new_logs:
            return
        # The library hands the rows over oldest first.
        for entry in data.new_logs:
            self._fire(entry)
            self.async_write_ha_state()

    def _fire(self, entry: LogEntry) -> None:
        # The raw message embeds device names, so only the action token is exposed.
        self._trigger_event(
            entry.category.value,
            {"area": entry.area, "zone": entry.zone, "message_key": entry.action},
        )


class DeviceActivity(LupusEntity, EventEntity):
    """Fires when the newest log row of one device changes."""

    _attr_translation_key = "activity"
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_entity_registry_enabled_default = False
    _attr_event_types = list(EVENT_TYPES)

    def __init__(
        self,
        coordinator: LupusFastCoordinator,
        slow: LupusSlowCoordinator,
        device_id: str,
    ) -> None:
        """Create the entity."""
        super().__init__(coordinator, device_id, "activity")
        self._slow = slow
        self._baselined = False
        self._last: tuple[object, str] | None = None

    async def async_added_to_hass(self) -> None:
        """Listen to the slow cycle, where log rows arrive."""
        await super().async_added_to_hass()
        self.async_on_remove(self._slow.async_add_listener(self._handle_slow))
        self._handle_slow()

    @callback
    def _handle_slow(self) -> None:
        data = self._slow.data
        if data is None:
            return
        device = data.devices.get(self._device_id or "")
        row = None if device is None else device.last_log
        key = None if row is None else (row.time, row.message)
        if not self._baselined:
            # Rows that existed before setup are history, not activity.
            self._baselined = True
            self._last = key
            return
        if row is None or key == self._last:
            return
        self._last = key
        self._trigger_event(
            row.category.value,
            {"area": row.area, "zone": row.zone, "message_key": row.action},
        )
        self.async_write_ha_state()
