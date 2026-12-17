"""Base entity and identifier helpers (D-19: identifiers come from the entry id)."""

from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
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


class LupusEntity(CoordinatorEntity[LupusFastCoordinator]):
    """An entity of the panel or of one of its devices."""

    _attr_has_entity_name = True

    def __init__(
        self, coordinator: LupusFastCoordinator, device_id: str | None = None
    ) -> None:
        """Bind to the fast coordinator; ``device_id`` None means the panel itself."""
        super().__init__(coordinator)
        self._device_id = device_id

    @property
    def available(self) -> bool:
        """Unavailable while the panel fails or the device is unreachable."""
        if not super().available:
            return False
        if self._device_id is None:
            return True
        device = self.coordinator.data.devices.get(self._device_id)
        return device is not None and device.reachable
