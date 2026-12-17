"""Base entity and identifier helpers (D-19: identifiers come from the entry id)."""

from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from lupus.models import Device

from .const import DOMAIN, MANUFACTURER
from .coordinator import LupusFastCoordinator


def panel_identifier(entry_id: str) -> tuple[str, str]:
    """Device registry identifier of the panel."""
    return (DOMAIN, entry_id)


def device_identifier(entry_id: str, device_id: str) -> tuple[str, str]:
    """Device registry identifier of one panel device."""
    return (DOMAIN, f"{entry_id}_{device_id}")


def unique_id(entry_id: str, device_id: str, key: str) -> str:
    """Entity unique id."""
    return f"{entry_id}_{device_id}_{key}"


def _text(value: object) -> str | None:
    return str(value) if value not in (None, "") else None


def _panel_device_id(hass: HomeAssistant, entry_id: str) -> str | None:
    # Stable across HA versions: the registry's by-identifier lookups changed in 2026.
    wanted = panel_identifier(entry_id)
    for device in dr.async_entries_for_config_entry(dr.async_get(hass), entry_id):
        if wanted in device.identifiers:
            return device.id
    return None


PANEL_NAME = "Lupus XT panel"


def panel_device_info(entry_id: str) -> DeviceInfo:
    """Device registry entry of the panel itself (D-19: no model or firmware)."""
    return DeviceInfo(
        identifiers={panel_identifier(entry_id)},
        name=PANEL_NAME,
        manufacturer=MANUFACTURER,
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
            self._attr_device_info = panel_device_info(entry_id)
        else:
            device = coordinator.data.devices[device_id]
            self._attr_device_info = DeviceInfo(
                identifiers={device_identifier(entry_id, device_id)},
                name=device.name,
                manufacturer=MANUFACTURER,
                model=device.type_name,
                sw_version=_text(device.raw.get("ver")),
                via_device_id=_panel_device_id(coordinator.hass, entry_id),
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
