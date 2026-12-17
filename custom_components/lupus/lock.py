"""Lock: Nuki (type 57)."""

from functools import partial
from collections.abc import Callable, Iterable
from typing import Any

from homeassistant.components.lock import LockEntity, LockEntityFeature
from homeassistant.const import ATTR_CODE
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from lupus.commands import LockAction
from lupus.models import Device, DeviceType

from . import LupusConfigEntry
from .code import async_check_code
from .const import CONF_CODE
from .coordinator import LupusFastCoordinator
from .entity import LupusEntity, async_add_device_entities

PARALLEL_UPDATES = 1

# What a pending request will look like once the panel confirms it.
_PENDING = {
    LockAction.LOCK: "locked",
    LockAction.UNLOCK: "unlocked",
    LockAction.OPEN: "open",
}


async def async_setup_entry(
    hass: HomeAssistant,
    entry: LupusConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add a lock for every Nuki."""
    coordinator = entry.runtime_data.fast

    def build(device_id: str, device: Device) -> Iterable[tuple[str, Callable[[], LupusEntity]]]:
        if device.type is DeviceType.NUKI:
            yield "lock", partial(NukiLock, coordinator, device_id)

    async_add_device_entities(entry, async_add_entities, build)


class NukiLock(LupusEntity, LockEntity):
    """A Nuki behind the panel. ⚠ VERIFY the state values on hardware."""

    _attr_name = None
    _attr_supported_features = LockEntityFeature.OPEN

    def __init__(self, coordinator: LupusFastCoordinator, device_id: str) -> None:
        """Create the lock."""
        super().__init__(coordinator, device_id, "lock")

    @property
    def _state(self) -> str | None:
        pending = self.coordinator.panel.effective(
            (self._device_id or "", "lock"), None
        )
        if pending is not None:
            return _PENDING.get(pending)
        return self.device.lock_state

    @property
    def is_locked(self) -> bool | None:
        """Locked only when the lock says so."""
        state = self._state
        return None if state is None else state == "locked"

    @property
    def is_open(self) -> bool | None:
        """The latch is held open."""
        state = self._state
        return None if state is None else state == "open"

    @property
    def code_format(self) -> str | None:
        """The alarm code also guards the door (D-7, D-29)."""
        entry = self.coordinator.config_entry
        return r"^\d+$" if entry.options.get(CONF_CODE) else None

    async def _act(self, action: LockAction, code: str | None) -> None:
        await async_check_code(self.hass, self.coordinator.config_entry, code)
        await self.async_command(
            self.coordinator.panel.async_lock(self._device_id or "", action)
        )

    async def async_lock(self, **kwargs: Any) -> None:
        """Lock."""
        await self._act(LockAction.LOCK, kwargs.get(ATTR_CODE))

    async def async_unlock(self, **kwargs: Any) -> None:
        """Unlock."""
        await self._act(LockAction.UNLOCK, kwargs.get(ATTR_CODE))

    async def async_open(self, **kwargs: Any) -> None:
        """Open the door. The library never retries this."""
        await self._act(LockAction.OPEN, kwargs.get(ATTR_CODE))
