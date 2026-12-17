"""Alarm control panel: one entity per area in use (device-mapping §1.1)."""

from typing import Any

from homeassistant.components.alarm_control_panel import (
    AlarmControlPanelEntity,
    AlarmControlPanelEntityFeature,
    AlarmControlPanelState,
    CodeFormat,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from lupus import LupusError
from lupus.models import ArmMode

from . import LupusConfigEntry
from .code import verify_code
from .const import (
    CONF_CODE,
    CONF_HOME1,
    CONF_HOME2,
    CONF_HOME3,
    DEFAULT_HOME_STATES,
    DOMAIN,
    HIDDEN,
)
from .coordinator import LupusFastCoordinator
from .entity import LupusEntity

PARALLEL_UPDATES = 1

HOME_MODES = {
    ArmMode.HOME1: CONF_HOME1,
    ArmMode.HOME2: CONF_HOME2,
    ArmMode.HOME3: CONF_HOME3,
}
FEATURE_BY_STATE = {
    "armed_home": AlarmControlPanelEntityFeature.ARM_HOME,
    "armed_night": AlarmControlPanelEntityFeature.ARM_NIGHT,
    "armed_vacation": AlarmControlPanelEntityFeature.ARM_VACATION,
    "armed_custom_bypass": AlarmControlPanelEntityFeature.ARM_CUSTOM_BYPASS,
}


async def async_setup_entry(
    hass: HomeAssistant,
    entry: LupusConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add area 1 now and area 2 once it is in use."""
    coordinator = entry.runtime_data.fast
    async_add_entities([AreaAlarmPanel(coordinator, entry, 1)])
    area_2_added = False

    @callback
    def add_area_2() -> None:
        nonlocal area_2_added
        if area_2_added or not _area_2_in_use(coordinator):
            return
        area_2_added = True
        async_add_entities([AreaAlarmPanel(coordinator, entry, 2)])

    add_area_2()
    entry.async_on_unload(coordinator.async_add_listener(add_area_2))


def _area_2_in_use(coordinator: LupusFastCoordinator) -> bool:
    """⚠ VERIFY: the panel has no explicit signal; a device or a non-idle area counts."""
    data = coordinator.data
    if data.status is not None and (
        data.status.mode_a2 != ArmMode.DISARMED or data.status.alarm_ex == 2
    ):
        return True
    return any(device.area == 2 for device in data.devices.values())


class AreaAlarmPanel(LupusEntity, AlarmControlPanelEntity):
    """One area of the panel."""

    def __init__(
        self, coordinator: LupusFastCoordinator, entry: LupusConfigEntry, area: int
    ) -> None:
        """Create the entity for ``area`` (1 or 2)."""
        super().__init__(coordinator, None, f"area_{area}_alarm")
        # Keep the documented key: unique id `<entry>_area_N_alarm`.
        self._attr_unique_id = f"{entry.entry_id}_area_{area}_alarm"
        self._attr_translation_key = f"area_{area}"
        self._area = area
        self._entry = entry

    def _state_of(self, mode: ArmMode) -> AlarmControlPanelState:
        if mode is ArmMode.DISARMED:
            return AlarmControlPanelState.DISARMED
        if mode is ArmMode.ARMED:
            return AlarmControlPanelState.ARMED_AWAY
        key = HOME_MODES[mode]
        chosen = self._entry.options.get(key, DEFAULT_HOME_STATES[key])
        if chosen == HIDDEN:
            chosen = DEFAULT_HOME_STATES[key]
        return AlarmControlPanelState(chosen)

    @property
    def alarm_state(self) -> AlarmControlPanelState | None:
        """The effective state: pending requests count until confirmed."""
        status = self.coordinator.data.status
        if status is None:
            return None
        if status.areas[self._area - 1].triggered:
            return AlarmControlPanelState.TRIGGERED
        mode = self.coordinator.panel.effective_mode(self._area)
        return None if mode is None else self._state_of(mode)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """The requested state while a write is unconfirmed."""
        pending = self.coordinator.panel.pending.get((f"area:{self._area}", "mode"))
        if pending is None:
            return {}
        return {"pending_mode": self._state_of(ArmMode(pending)).value}

    @property
    def supported_features(self) -> AlarmControlPanelEntityFeature:
        """Away always; the home modes follow the options."""
        features = AlarmControlPanelEntityFeature.ARM_AWAY
        for key in HOME_MODES.values():
            chosen = self._entry.options.get(key, DEFAULT_HOME_STATES[key])
            features |= FEATURE_BY_STATE.get(chosen, AlarmControlPanelEntityFeature(0))
        return features

    @property
    def code_arm_required(self) -> bool:
        """Arming needs the code only when one is stored."""
        return bool(self._entry.options.get(CONF_CODE))

    @property
    def code_format(self) -> CodeFormat | None:
        """A number pad when a code is stored in the options."""
        return CodeFormat.NUMBER if self._entry.options.get(CONF_CODE) else None

    async def _check_code(self, code: str | None) -> None:
        stored = self._entry.options.get(CONF_CODE)
        if not stored:
            return
        lock = self._entry.runtime_data.code_lock
        if lock.locked:
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="code_locked"
            )
        # PBKDF2 is deliberately slow; keep it off the event loop.
        if not await self.hass.async_add_executor_job(verify_code, code, stored):
            lock.failed()
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="invalid_code"
            )
        lock.succeeded()

    async def _set_mode(self, mode: ArmMode) -> None:
        try:
            await self.coordinator.panel.async_set_mode(self._area, mode)
        except LupusError as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN, translation_key="command_failed"
            ) from err

    async def _arm_state(self, state: AlarmControlPanelState, code: str | None) -> None:
        await self._check_code(code)
        for mode, key in HOME_MODES.items():
            if self._entry.options.get(key, DEFAULT_HOME_STATES[key]) == state.value:
                await self._set_mode(mode)
                return
        raise ServiceValidationError(
            translation_domain=DOMAIN, translation_key="mode_hidden"
        )

    async def async_alarm_disarm(self, code: str | None = None) -> None:
        """Disarm the area."""
        await self._check_code(code)
        await self._set_mode(ArmMode.DISARMED)

    async def async_alarm_arm_away(self, code: str | None = None) -> None:
        """Arm away."""
        await self._check_code(code)
        await self._set_mode(ArmMode.ARMED)

    async def async_alarm_arm_home(self, code: str | None = None) -> None:
        """Arm home."""
        await self._arm_state(AlarmControlPanelState.ARMED_HOME, code)

    async def async_alarm_arm_night(self, code: str | None = None) -> None:
        """Arm night."""
        await self._arm_state(AlarmControlPanelState.ARMED_NIGHT, code)

    async def async_alarm_arm_vacation(self, code: str | None = None) -> None:
        """Arm vacation."""
        await self._arm_state(AlarmControlPanelState.ARMED_VACATION, code)

    async def async_alarm_arm_custom_bypass(self, code: str | None = None) -> None:
        """Arm custom bypass."""
        await self._arm_state(AlarmControlPanelState.ARMED_CUSTOM_BYPASS, code)
