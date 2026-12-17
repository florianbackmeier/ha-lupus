"""Devices that left the panel: removal by hand and, after a long absence, automatically."""

from collections.abc import Collection

from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from lupus import LupusPanel

from .identifiers import camera_identifier, device_identifier, panel_identifier

# Fast polls (2 s each) a device may be missing before its registry entry is removed:
# about half an hour, so a panel that lists devices incompletely for a while loses nothing.
STALE_POLLS = 900


def present_identifiers(entry_id: str, panel: LupusPanel) -> set[tuple[str, str]]:
    """Registry identifiers of everything the panel reports right now."""
    present = {panel_identifier(entry_id)}
    present.update(device_identifier(entry_id, sid) for sid in panel.devices)
    present.update(camera_identifier(entry_id, c.slot) for c in panel.cameras)
    return present


class StaleDevices:
    """Counts consecutive polls in which a registered device is missing."""

    def __init__(self, hass: HomeAssistant, entry_id: str) -> None:
        """Track the devices of one config entry."""
        self._hass = hass
        self._entry_id = entry_id
        self._missing: dict[str, int] = {}

    def update(self, panel: LupusPanel) -> None:
        """Count one successful poll; remove devices missing for ``STALE_POLLS`` polls."""
        # A list that came back empty, or one only the slow cycle fills that has not been
        # read yet, means a failed read more often than a device that left.
        if not (
            panel.has_fast_devices and panel.devices_complete and panel.cameras_complete
        ):
            return
        registry = dr.async_get(self._hass)
        present = present_identifiers(self._entry_id, panel)
        seen: set[str] = set()
        for device in dr.async_entries_for_config_entry(registry, self._entry_id):
            if device.identifiers & present:
                continue
            seen.add(device.id)
            count = self._missing.get(device.id, 0) + 1
            if count >= STALE_POLLS:
                registry.async_remove_device(device.id)
                seen.discard(device.id)
            else:
                self._missing[device.id] = count
        for gone in set(self._missing) - seen:
            del self._missing[gone]


def may_remove(
    entry_id: str, panel: LupusPanel, identifiers: Collection[tuple[str, str]]
) -> bool:
    """A device can be removed by hand only when the panel no longer reports it.

    Until the slow lists have been read, a missing device may only be unread.
    """
    if not (panel.devices_complete and panel.cameras_complete):
        return False
    return not set(identifiers) & present_identifiers(entry_id, panel)
