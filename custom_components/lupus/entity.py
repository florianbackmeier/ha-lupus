"""Base entity and identifier helpers (D-19: identifiers come from the entry id)."""

from typing import TYPE_CHECKING
from collections.abc import Awaitable, Callable, Iterable

from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError, Unauthorized
from homeassistant.helpers.entity import Entity
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from lupus import LupusError
from lupus.models import Device

from .const import CONF_MODEL, DOMAIN, MANUFACTURER
from .identifiers import (
    camera_identifier as camera_identifier,
    device_identifier as device_identifier,
    panel_identifier as panel_identifier,
    unique_id as unique_id,
)
from .coordinator import LupusFastCoordinator

if TYPE_CHECKING:
    from . import LupusConfigEntry


def _text(value: object) -> str | None:
    return str(value) if value not in (None, "") else None


def panel_device_id(hass: HomeAssistant, entry_id: str) -> str | None:
    # Stable across HA versions: the registry's by-identifier lookups changed in 2026.
    wanted = panel_identifier(entry_id)
    for device in dr.async_entries_for_config_entry(dr.async_get(hass), entry_id):
        if wanted in device.identifiers:
            return device.id
    return None


def panel_device_info(entry_id: str, model: str | None) -> DeviceInfo:
    """Device registry entry of the panel itself.

    The API reports no model (D-19), so ``model`` is what the user chose in the config
    flow; entries from before that choice show the plain brand name.
    """
    return DeviceInfo(
        identifiers={panel_identifier(entry_id)},
        name=f"Lupus {model}" if model else MANUFACTURER,
        manufacturer=MANUFACTURER,
        model=model,
    )


class LupusEntity(CoordinatorEntity[LupusFastCoordinator]):
    """An entity of the panel or of one of its devices."""

    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: LupusFastCoordinator,
        device_id: str | None = None,
        key: str | None = None,
    ) -> None:
        """Bind to the fast coordinator; ``device_id`` None means the panel itself."""
        super().__init__(coordinator)
        self._device_id = device_id
        entry_id = coordinator.config_entry.entry_id
        if key is not None:
            self._attr_unique_id = unique_id(entry_id, device_id or "panel", key)
        if device_id is None:
            self._attr_device_info = panel_device_info(
                entry_id, coordinator.config_entry.data.get(CONF_MODEL)
            )
        else:
            device = coordinator.data.devices[device_id]
            self._attr_device_info = DeviceInfo(
                identifiers={device_identifier(entry_id, device_id)},
                name=device.name,
                manufacturer=MANUFACTURER,
                model=device.type.display_name,
                sw_version=_text(device.raw.get("ver")),
                via_device_id=panel_device_id(coordinator.hass, entry_id),
            )

    @property
    def device(self) -> Device:
        """The library device this entity belongs to (device entities only)."""
        assert self._device_id is not None
        return self.coordinator.data.devices[self._device_id]

    @property
    def available(self) -> bool:
        """Unavailable while the panel fails or the device is unreachable."""
        if not super().available:
            return False
        if self._device_id is None:
            return True
        device = self.coordinator.data.devices.get(self._device_id)
        return device is not None and device.reachable


    async def async_require_admin(self) -> None:
        """Settings that weaken the alarm (bypass, responses) are for admins (D-25).

        A call without a user (automation, internal) is allowed, as for admin services.
        """
        user_id = self._context.user_id if self._context else None
        if user_id is None:
            return
        user = await self.hass.auth.async_get_user(user_id)
        if user is None or not user.is_admin:
            raise Unauthorized(context=self._context)

    async def async_command(self, call: Awaitable[None]) -> None:
        """Run a panel command; a library error becomes a translated HA error."""
        try:
            await call
        except LupusError as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN, translation_key="command_failed"
            ) from err
        # A written setting changes the library's devices now, not at the next poll.
        self.coordinator.push()


def forget_on_remove[E: Entity, K](entity: E, known: set[K], key: K) -> E:
    """Let a platform build the entity again once it is removed (device came back)."""
    entity.async_on_remove(lambda: known.discard(key))
    return entity


@callback
def async_add_device_entities(
    entry: "LupusConfigEntry",
    async_add_entities: AddConfigEntryEntitiesCallback,
    build: Callable[[str, Device], Iterable[tuple[str, Callable[[], LupusEntity]]]],
) -> None:
    """Add entities for current devices and for devices (or values) that show up later.

    ``build`` returns ``(key, factory)`` pairs for one device; a key is added once, so a
    value that appears later (a learned IR mode, a form) adds only its own entity.
    """
    coordinator = entry.runtime_data.fast
    known: set[tuple[str, str]] = set()

    @callback
    def add() -> None:
        new: list[LupusEntity] = []
        for device_id, device in coordinator.data.devices.items():
            for key, factory in build(device_id, device):
                # Entities are made only for new keys: their constructors scan the registry.
                if (device_id, key) not in known:
                    known.add((device_id, key))
                    new.append(forget_on_remove(factory(), known, (device_id, key)))
        async_add_entities(new)

    add()
    entry.async_on_unload(coordinator.async_add_listener(add))
