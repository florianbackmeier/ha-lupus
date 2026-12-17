"""Sensors: signal strength, measurements, meters and diagnostics of devices."""

from collections.abc import Callable
from dataclasses import dataclass

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import (
    DEGREE,
    PERCENTAGE,
    UnitOfEnergy,
    UnitOfPower,
    UnitOfPressure,
    UnitOfSoundPressure,
    UnitOfSpeed,
    UnitOfTemperature,
    CONCENTRATION_PARTS_PER_MILLION,
    EntityCategory,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from lupus.models import Device, DeviceType

from . import LupusConfigEntry
from .coordinator import LupusFastCoordinator
from .entity import LupusEntity, forget_on_remove

PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class DeviceValue(SensorEntityDescription):
    """A number the library reads from a device."""

    types: frozenset[DeviceType]
    value: Callable[[Device], float | None]


def _reading(name: str) -> Callable[[Device], float | None]:
    return lambda device: device.readings.get(name)


_CLIMATE = frozenset(
    {DeviceType.TEMPERATURE, DeviceType.ROOM_SENSOR, DeviceType.LIGHT_SENSOR}
)
_ROOM = frozenset({DeviceType.ROOM_SENSOR})
_METERS = frozenset({DeviceType.POWER_SWITCH_METER, DeviceType.ELECTRIC_METER})

DEVICE_VALUES = (
    DeviceValue(
        key="valve_position",
        translation_key="valve_position",
        types=frozenset({DeviceType.THERMOSTAT}),
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        value=lambda device: device.valve_pct,
    ),
    DeviceValue(
        key="temperature",
        translation_key="temperature",
        types=_CLIMATE,
        device_class=SensorDeviceClass.TEMPERATURE,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        state_class=SensorStateClass.MEASUREMENT,
        value=_reading("temperature"),
    ),
    DeviceValue(
        key="humidity",
        translation_key="humidity",
        types=frozenset({DeviceType.ROOM_SENSOR, DeviceType.LIGHT_SENSOR}),
        device_class=SensorDeviceClass.HUMIDITY,
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        value=_reading("humidity"),
    ),
    # ⚠ VERIFY: the panel's 0..20 value may be a level rather than lux, so no unit.
    DeviceValue(
        key="light_level",
        translation_key="light_level",
        types=frozenset({DeviceType.LIGHT_SENSOR}),
        state_class=SensorStateClass.MEASUREMENT,
        value=_reading("light_level"),
    ),
    DeviceValue(
        key="wind_direction",
        translation_key="wind_direction",
        types=_ROOM,
        device_class=SensorDeviceClass.WIND_DIRECTION,
        native_unit_of_measurement=DEGREE,
        # An angle must not be averaged arithmetically in statistics (350 and 10 degrees).
        state_class=SensorStateClass.MEASUREMENT_ANGLE,
        value=_reading("wind_angle"),
    ),
    DeviceValue(
        key="wind_speed",
        translation_key="wind_speed",
        types=_ROOM,
        device_class=SensorDeviceClass.WIND_SPEED,
        native_unit_of_measurement=UnitOfSpeed.KILOMETERS_PER_HOUR,
        state_class=SensorStateClass.MEASUREMENT,
        value=_reading("wind_speed"),
    ),
    DeviceValue(
        key="wind_gust",
        translation_key="wind_gust",
        types=_ROOM,
        device_class=SensorDeviceClass.WIND_SPEED,
        native_unit_of_measurement=UnitOfSpeed.KILOMETERS_PER_HOUR,
        state_class=SensorStateClass.MEASUREMENT,
        value=_reading("wind_gust"),
    ),
    DeviceValue(
        key="atmospheric_pressure",
        translation_key="atmospheric_pressure",
        types=_ROOM,
        device_class=SensorDeviceClass.ATMOSPHERIC_PRESSURE,
        native_unit_of_measurement=UnitOfPressure.MBAR,
        state_class=SensorStateClass.MEASUREMENT,
        value=_reading("pressure"),
    ),
    DeviceValue(
        key="sound_pressure",
        translation_key="sound_pressure",
        types=_ROOM,
        device_class=SensorDeviceClass.SOUND_PRESSURE,
        native_unit_of_measurement=UnitOfSoundPressure.DECIBEL,
        state_class=SensorStateClass.MEASUREMENT,
        value=_reading("noise"),
    ),
    DeviceValue(
        key="carbon_dioxide",
        translation_key="carbon_dioxide",
        types=_ROOM,
        device_class=SensorDeviceClass.CO2,
        native_unit_of_measurement=CONCENTRATION_PARTS_PER_MILLION,
        state_class=SensorStateClass.MEASUREMENT,
        value=_reading("co2"),
    ),
    DeviceValue(
        key="power",
        translation_key="power",
        types=_METERS,
        device_class=SensorDeviceClass.POWER,
        native_unit_of_measurement=UnitOfPower.WATT,
        state_class=SensorStateClass.MEASUREMENT,
        value=lambda device: device.power_w,
    ),
    DeviceValue(
        key="energy",
        translation_key="energy",
        types=_METERS,
        device_class=SensorDeviceClass.ENERGY,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        state_class=SensorStateClass.TOTAL_INCREASING,
        value=lambda device: device.energy_kwh,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: LupusConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the panel signal sensor now and device ones as devices show up."""
    coordinator = entry.runtime_data.fast
    async_add_entities([SignalStrength(coordinator, None)])
    known: set[tuple[str, str]] = set()

    @callback
    def add_devices() -> None:
        new: list[SensorEntity] = []
        for device_id, device in coordinator.data.devices.items():
            if (device_id, "signal_strength") not in known and device.rssi:
                known.add((device_id, "signal_strength"))
                new.append(
                    forget_on_remove(
                        SignalStrength(coordinator, device_id),
                        known,
                        (device_id, "signal_strength"),
                    )
                )
            for description in DEVICE_VALUES:
                if (
                    (device_id, description.key) not in known
                    and device.type in description.types
                    and description.value(device) is not None
                ):
                    known.add((device_id, description.key))
                    new.append(
                        forget_on_remove(
                            DeviceValueSensor(coordinator, device_id, description),
                            known,
                            (device_id, description.key),
                        )
                    )
            if (
                (device_id, "raw_status") not in known
                and device.type is DeviceType.UNKNOWN
            ):
                known.add((device_id, "raw_status"))
                new.append(
                    forget_on_remove(
                        RawStatus(coordinator, device_id),
                        known,
                        (device_id, "raw_status"),
                    )
                )
            if (device_id, "alarm_reason") not in known and "alarm_status" in device.raw:
                known.add((device_id, "alarm_reason"))
                new.append(
                    forget_on_remove(
                        AlarmReason(coordinator, device_id),
                        known,
                        (device_id, "alarm_reason"),
                    )
                )
        async_add_entities(new)

    add_devices()
    entry.async_on_unload(coordinator.async_add_listener(add_devices))


class DeviceValueSensor(LupusEntity, SensorEntity):
    """A measurement or meter value of one device."""

    entity_description: DeviceValue

    def __init__(
        self,
        coordinator: LupusFastCoordinator,
        device_id: str,
        description: DeviceValue,
    ) -> None:
        """Create the sensor; a temperature sensor's temperature is its main value."""
        super().__init__(coordinator, device_id, description.key)
        self.entity_description = description
        if (
            description.key == "temperature"
            and coordinator.data.devices[device_id].type is DeviceType.TEMPERATURE
        ):
            self._attr_name = None

    @property
    def native_value(self) -> float | None:
        """The value, or ``None`` while the panel does not report it."""
        return self.entity_description.value(self.device)


class RawStatus(LupusEntity, SensorEntity):
    """The unparsed status text of a device type this integration does not know."""

    _attr_translation_key = "raw_status"
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_entity_registry_enabled_default = False

    def __init__(self, coordinator: LupusFastCoordinator, device_id: str) -> None:
        """Create the sensor."""
        super().__init__(coordinator, device_id, "raw_status")

    @property
    def native_value(self) -> str | None:
        """The raw status text."""
        return self.device.raw_status or None


class AlarmReason(LupusEntity, SensorEntity):
    """Why a detector alarmed, as the panel words it."""

    _attr_translation_key = "alarm_reason"
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_entity_registry_enabled_default = False

    def __init__(self, coordinator: LupusFastCoordinator, device_id: str) -> None:
        """Create the sensor."""
        super().__init__(coordinator, device_id, "alarm_reason")

    @property
    def native_value(self) -> str | None:
        """The panel's alarm reason, if any."""
        return self.device.alarm_reason


class SignalStrength(LupusEntity, SensorEntity):
    """Radio signal strength, 0 to 9."""

    _attr_translation_key = "signal_strength"
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_entity_registry_enabled_default = False
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(
        self, coordinator: LupusFastCoordinator, device_id: str | None
    ) -> None:
        """Create the sensor."""
        super().__init__(coordinator, device_id, "signal_strength")

    @property
    def native_value(self) -> int | None:
        """The signal strength."""
        if self._device_id is None:
            status = self.coordinator.data.status
            return None if status is None else status.rssi
        return self.device.rssi
