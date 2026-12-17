"""Binary sensors: panel flags, common device flags and detectors."""

from collections.abc import Callable
from dataclasses import dataclass

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
    BinarySensorEntityDescription,
)
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from lupus.models import Device, DeviceType, PanelStatus

from . import LupusConfigEntry
from .coordinator import LupusFastCoordinator
from .entity import LupusEntity, forget_on_remove

PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class PanelFlag(BinarySensorEntityDescription):
    """A flag of ``panelCondGet``."""

    value: Callable[[PanelStatus], bool | None]


def _low(flag: bool | None) -> bool | None:
    return None if flag is None else not flag


PANEL_FLAGS = (
    PanelFlag(
        key="door_contacts",
        translation_key="door_contacts",
        device_class=BinarySensorDeviceClass.OPENING,
        value=lambda s: s.doors_open,
    ),
    PanelFlag(
        key="backup_battery",
        translation_key="backup_battery",
        device_class=BinarySensorDeviceClass.BATTERY,
        entity_category=EntityCategory.DIAGNOSTIC,
        value=lambda s: _low(s.battery_ok),
    ),
    PanelFlag(
        key="mains_power",
        translation_key="mains_power",
        device_class=BinarySensorDeviceClass.POWER,
        entity_category=EntityCategory.DIAGNOSTIC,
        value=lambda s: s.ac_ok,
    ),
    PanelFlag(
        key="tamper",
        translation_key="tamper",
        device_class=BinarySensorDeviceClass.TAMPER,
        entity_category=EntityCategory.DIAGNOSTIC,
        value=lambda s: _low(s.tamper_ok),
    ),
    PanelFlag(
        key="radio_interference",
        translation_key="radio_interference",
        device_class=BinarySensorDeviceClass.PROBLEM,
        entity_category=EntityCategory.DIAGNOSTIC,
        value=lambda s: _low(s.interference_ok),
    ),
    PanelFlag(
        key="gsm_signal",
        translation_key="gsm_signal",
        device_class=BinarySensorDeviceClass.PROBLEM,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        value=lambda s: _low(s.gsm_ok),
    ),
)


@dataclass(frozen=True, kw_only=True)
class DeviceFlag(BinarySensorEntityDescription):
    """A flag every device row may carry."""

    value: Callable[[Device], bool | None]


DEVICE_FLAGS = (
    DeviceFlag(
        key="battery",
        translation_key="battery",
        device_class=BinarySensorDeviceClass.BATTERY,
        entity_category=EntityCategory.DIAGNOSTIC,
        value=lambda d: _low(d.battery_ok),
    ),
    DeviceFlag(
        key="tamper",
        translation_key="tamper",
        device_class=BinarySensorDeviceClass.TAMPER,
        entity_category=EntityCategory.DIAGNOSTIC,
        value=lambda d: _low(d.tamper_ok),
    ),
    DeviceFlag(
        key="condition",
        translation_key="condition",
        device_class=BinarySensorDeviceClass.PROBLEM,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        value=lambda d: _low(d.cond_ok),
    ),
)
FIELD_BY_FLAG = {"battery": "battery_ok", "tamper": "tamper_ok", "condition": "cond_ok"}

DETECTOR_CLASSES: dict[DeviceType, BinarySensorDeviceClass] = {
    DeviceType.DOOR_CONTACT: BinarySensorDeviceClass.DOOR,
    DeviceType.WATER: BinarySensorDeviceClass.MOISTURE,
    DeviceType.PANIC_BUTTON: BinarySensorDeviceClass.SAFETY,
    DeviceType.MOTION: BinarySensorDeviceClass.MOTION,
    DeviceType.SMOKE: BinarySensorDeviceClass.SMOKE,
    DeviceType.SMOKE_HEAT_V2: BinarySensorDeviceClass.SMOKE,
    DeviceType.GLASS_BREAK: BinarySensorDeviceClass.SAFETY,
    DeviceType.GLASS_BREAK_V2: BinarySensorDeviceClass.SAFETY,
    DeviceType.MEDICAL_ALARM: BinarySensorDeviceClass.SAFETY,
    DeviceType.STATUS_INDICATOR: BinarySensorDeviceClass.SAFETY,
    DeviceType.SIREN_INDOOR: BinarySensorDeviceClass.SAFETY,
    DeviceType.SIREN: BinarySensorDeviceClass.SAFETY,
    DeviceType.SIREN_OUTDOOR: BinarySensorDeviceClass.SAFETY,
    DeviceType.GAS: BinarySensorDeviceClass.GAS,
    DeviceType.CARBON_MONOXIDE: BinarySensorDeviceClass.CO,
    DeviceType.HEAT: BinarySensorDeviceClass.HEAT,
    DeviceType.SHOCK: BinarySensorDeviceClass.VIBRATION,
}


# Sirens and indicators are not what a user watches, so they stay diagnostic.
DIAGNOSTIC_DETECTORS = frozenset(
    {
        DeviceType.STATUS_INDICATOR,
        DeviceType.SIREN_INDOOR,
        DeviceType.SIREN,
        DeviceType.SIREN_OUTDOOR,
    }
)
GLASS_BREAK_TYPES = frozenset({DeviceType.GLASS_BREAK, DeviceType.GLASS_BREAK_V2})
# Devices whose only binary sensor is their alarm.
ALARM_ONLY_TYPES = frozenset({DeviceType.REPEATER, DeviceType.SMART_SWITCH})


def detector_on(device: Device) -> bool | None:
    """Door contacts report their position; other detectors their alarm."""
    if device.type is DeviceType.DOOR_CONTACT:
        return device.active
    return device.alarm if device.alarm is not None else device.active


async def async_setup_entry(
    hass: HomeAssistant,
    entry: LupusConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add panel flags now and device entities as devices show up."""
    coordinator = entry.runtime_data.fast
    async_add_entities(PanelFlagSensor(coordinator, d) for d in PANEL_FLAGS)
    known: set[tuple[str, str]] = set()

    @callback
    def add_devices() -> None:
        new: list[BinarySensorEntity] = []
        for device_id, device in coordinator.data.devices.items():
            if (device_id, "detector") not in known and (
                device.type in DETECTOR_CLASSES or device.type in ALARM_ONLY_TYPES
            ):
                known.add((device_id, "detector"))
                if device.type in DETECTOR_CLASSES:
                    new.append(
                        forget_on_remove(
                            DetectorSensor(coordinator, device_id),
                            known,
                            (device_id, "detector"),
                        )
                    )
                if (
                    device.type is DeviceType.DOOR_CONTACT
                    or device.type in ALARM_ONLY_TYPES
                ):
                    new.append(
                        forget_on_remove(
                            AlarmSensor(coordinator, device_id),
                            known,
                            (device_id, "detector"),
                        )
                    )
            for description in DEVICE_FLAGS:
                field = FIELD_BY_FLAG[description.key]
                if (
                    (device_id, description.key) not in known
                    and getattr(device, field) is not None
                ):
                    known.add((device_id, description.key))
                    new.append(
                        forget_on_remove(
                            DeviceFlagSensor(coordinator, device_id, description),
                            known,
                            (device_id, description.key),
                        )
                    )
        async_add_entities(new)

    add_devices()
    entry.async_on_unload(coordinator.async_add_listener(add_devices))


class PanelFlagSensor(LupusEntity, BinarySensorEntity):
    """One flag of the panel status."""

    entity_description: PanelFlag

    def __init__(self, coordinator: LupusFastCoordinator, description: PanelFlag) -> None:
        """Create the sensor."""
        super().__init__(coordinator, None, description.key)
        self.entity_description = description

    @property
    def is_on(self) -> bool | None:
        """The flag value."""
        status = self.coordinator.data.status
        return None if status is None else self.entity_description.value(status)


class DeviceFlagSensor(LupusEntity, BinarySensorEntity):
    """Battery, tamper or condition flag of a device."""

    entity_description: DeviceFlag

    def __init__(
        self,
        coordinator: LupusFastCoordinator,
        device_id: str,
        description: DeviceFlag,
    ) -> None:
        """Create the sensor."""
        super().__init__(coordinator, device_id, description.key)
        self.entity_description = description

    @property
    def is_on(self) -> bool | None:
        """The flag value."""
        return self.entity_description.value(self.device)


class DetectorSensor(LupusEntity, BinarySensorEntity):
    """The main entity of a detector."""

    def __init__(self, coordinator: LupusFastCoordinator, device_id: str) -> None:
        """Create the sensor; it takes the device name."""
        device = coordinator.data.devices[device_id]
        if device.type in GLASS_BREAK_TYPES:
            super().__init__(coordinator, device_id, "glass_break")
            self._attr_translation_key = "glass_break"
        else:
            super().__init__(coordinator, device_id, "detector")
            # The main entity of the device takes the device name.
            self._attr_name = None
        if device.type in DIAGNOSTIC_DETECTORS:
            self._attr_entity_category = EntityCategory.DIAGNOSTIC
        self._attr_device_class = DETECTOR_CLASSES[device.type]

    @property
    def is_on(self) -> bool | None:
        """Open, wet, motion or alarm, depending on the type."""
        return detector_on(self.device)


class AlarmSensor(LupusEntity, BinarySensorEntity):
    """The alarm state of a door contact, repeater or smart switch."""

    _attr_translation_key = "alarm"
    _attr_device_class = BinarySensorDeviceClass.SAFETY

    def __init__(self, coordinator: LupusFastCoordinator, device_id: str) -> None:
        """Create the sensor."""
        super().__init__(coordinator, device_id, "alarm")
        if coordinator.data.devices[device_id].type is DeviceType.REPEATER:
            self._attr_entity_category = EntityCategory.DIAGNOSTIC

    @property
    def is_on(self) -> bool | None:
        """True while the contact is in alarm."""
        return self.device.alarm
