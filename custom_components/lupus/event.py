"""The panel's log as an event entity."""

from homeassistant.components.event import EventEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from lupus.models import LogCategory, LogEntry

from . import LupusConfigEntry
from .coordinator import LupusFastCoordinator, LupusSlowCoordinator
from .entity import LupusEntity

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
