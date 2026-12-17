"""Registry identifiers and unique ids (D-19: they come from the entry id)."""

from .const import DOMAIN


def panel_identifier(entry_id: str) -> tuple[str, str]:
    """Device registry identifier of the panel."""
    return (DOMAIN, entry_id)


def device_identifier(entry_id: str, device_id: str) -> tuple[str, str]:
    """Device registry identifier of one panel device."""
    return (DOMAIN, f"{entry_id}_{device_id}")


def camera_identifier(entry_id: str, slot: int) -> tuple[str, str]:
    """Device registry identifier of one camera."""
    return (DOMAIN, f"{entry_id}_cam{slot}")


def unique_id(entry_id: str, device_id: str, key: str) -> str:
    """Entity unique id."""
    return f"{entry_id}_{device_id}_{key}"
