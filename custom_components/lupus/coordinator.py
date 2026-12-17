"""Fast and slow coordinators around one :class:`lupus.LupusPanel`."""

import logging
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from datetime import timedelta
from typing import TYPE_CHECKING

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from lupus import (
    LupusAuthenticationError,
    LupusError,
    LupusOverloadError,
    LupusPanel,
)
from lupus.models import Device, LogEntry, PanelStatus

from .const import DOMAIN, FAST_INTERVAL, SLOW_INTERVAL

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
        return self._snapshot()

    def _snapshot(self) -> PanelSnapshot:
        return PanelSnapshot(self.panel.status, dict(self.panel.devices))

    def _log_unavailable(self) -> None:
        if not self._unavailable_logged:
            _LOGGER.warning("The panel is unavailable")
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
        )
