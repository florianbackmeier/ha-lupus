"""Fast and slow coordinators around one :class:`lupus.LupusPanel`."""

import logging
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from datetime import timedelta
from typing import TYPE_CHECKING

from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from lupus import (
    LupusAuthenticationError,
    LupusError,
    LupusOverloadError,
    LupusPanel,
)
from lupus.models import Camera, Device, LogEntry, PanelStatus

from .stale import StaleDevices
from .const import CONF_DEVICE_IDS, DOMAIN, FAST_INTERVAL, SLOW_INTERVAL

if TYPE_CHECKING:
    from . import LupusConfigEntry

_LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class PanelSnapshot:
    """What the panel reported, value-equal so unchanged polls write no states."""

    status: PanelStatus | None
    devices: Mapping[str, Device]
    # Log rows that arrived with this poll (slow coordinator only).
    new_logs: tuple[LogEntry, ...] = ()
    # Configured camera slots (slow coordinator only); part of the snapshot so that a
    # camera added or removed notifies its listeners.
    cameras: tuple[Camera, ...] = ()


class _LupusCoordinator(DataUpdateCoordinator[PanelSnapshot]):
    """Shared error mapping and availability logging."""

    config_entry: "LupusConfigEntry"

    def __init__(
        self,
        hass: HomeAssistant,
        entry: "LupusConfigEntry",
        panel: LupusPanel,
        name: str,
        interval: timedelta,
        update: Callable[[], Awaitable[None]],
    ) -> None:
        """Poll ``update`` every ``interval``."""
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"{DOMAIN} {name}",
            update_interval=interval,
            always_update=False,
        )
        self.panel = panel
        self._update = update
        self._unavailable_logged = False

    async def _async_update_data(self) -> PanelSnapshot:
        try:
            await self._update()
        except LupusAuthenticationError as err:
            raise ConfigEntryAuthFailed(
                translation_domain=DOMAIN, translation_key="invalid_auth"
            ) from err
        except LupusOverloadError as err:
            self._log_unavailable()
            raise UpdateFailed(
                translation_domain=DOMAIN,
                translation_key="cannot_connect",
                retry_after=err.retry_after,
            ) from err
        except LupusError as err:
            self._log_unavailable()
            raise UpdateFailed(
                translation_domain=DOMAIN, translation_key="cannot_connect"
            ) from err
        if self._unavailable_logged:
            _LOGGER.info("The panel is available again")
            self._unavailable_logged = False
        snapshot = self._snapshot()
        self._after_update(snapshot)
        return snapshot

    @callback
    def push(self) -> None:
        """Publish what the library knows now, e.g. after a form was read or written."""
        # Not async_set_updated_data: that would mark a failing poll as successful.
        self.data = self._snapshot()
        self.async_update_listeners()

    def _after_update(self, snapshot: PanelSnapshot) -> None:
        """Hook for work that follows a successful poll."""

    def _snapshot(self) -> PanelSnapshot:
        return PanelSnapshot(self.panel.status, dict(self.panel.devices))

    def _log_unavailable(self) -> None:
        """Log once per outage; only the fast cycle speaks for the panel."""

    def _log_once(self) -> None:
        if not self._unavailable_logged:
            _LOGGER.info("The panel is unavailable")
            self._unavailable_logged = True


class LupusFastCoordinator(_LupusCoordinator):
    """Status and device lists, every 2 seconds."""

    def __init__(
        self, hass: HomeAssistant, entry: "LupusConfigEntry", panel: LupusPanel
    ) -> None:
        """Poll the fast cycle."""
        super().__init__(
            hass, entry, panel, "fast", FAST_INTERVAL, lambda: panel.async_update_fast()
        )
        self._reachable: dict[str, bool] = {}
        self._stale = StaleDevices(hass, entry.entry_id)

    def _log_unavailable(self) -> None:
        self._log_once()

    def _after_update(self, snapshot: PanelSnapshot) -> None:
        self._log_reachability(snapshot)
        self._remember_device_ids(snapshot)
        self._stale.update(self.panel)

    def _log_reachability(self, snapshot: PanelSnapshot) -> None:
        # Ids only: a device name would put personal text into the log.
        for device_id, device in snapshot.devices.items():
            before = self._reachable.get(device_id, True)
            if device.reachable != before:
                _LOGGER.info(
                    "Device %s is %s",
                    device_id,
                    "available again" if device.reachable else "unreachable",
                )
            self._reachable[device_id] = device.reachable

    def _remember_device_ids(self, snapshot: PanelSnapshot) -> None:
        """Keep the "same panel" fingerprint (D-19) current as devices come and go."""
        live = sorted(snapshot.devices)
        if live and live != self.config_entry.data.get(CONF_DEVICE_IDS):
            self.hass.config_entries.async_update_entry(
                self.config_entry,
                data={**self.config_entry.data, CONF_DEVICE_IDS: live},
            )


class LupusSlowCoordinator(_LupusCoordinator):
    """Device forms, cameras and logs, every 60 seconds."""

    def __init__(
        self, hass: HomeAssistant, entry: "LupusConfigEntry", panel: LupusPanel
    ) -> None:
        """Poll the slow cycle."""
        super().__init__(
            hass, entry, panel, "slow", SLOW_INTERVAL, lambda: panel.async_update_slow()
        )

    def _snapshot(self) -> PanelSnapshot:
        return PanelSnapshot(
            self.panel.status,
            dict(self.panel.devices),
            tuple(self.panel.new_log_entries),
            self.panel.cameras,
        )
