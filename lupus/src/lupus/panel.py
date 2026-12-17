"""``LupusPanel``: the read-side facade over the client, parsers and merge rules."""

import asyncio
import logging
import time
from collections.abc import AsyncGenerator, Awaitable, Callable, Coroutine, Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from types import MappingProxyType
from typing import Any

from . import commands
from .camera import STILL_TTL, CameraAccess
from .client import LupusClient
from .commands import Command, LockAction, ShutterAction
from .exceptions import (
    LupusAuthenticationError,
    LupusCommandError,
    LupusError,
    LupusOverloadError,
)
from .merge import LogTracker, assign_logs, merge_device_lists, merge_form
from .models import ArmMode, Camera, Device, DeviceType, LogEntry, PanelStatus
from .parsers import (
    parse_cameras,
    parse_device_rows,
    parse_edit_form,
    parse_log_rows,
    parse_panel_status,
    parse_system_info,
)
from .pending import PendingEvent, PendingKey, PendingStates

_LOGGER = logging.getLogger("lupus")

PANEL_COND = "/action/panelCondGet"
SENSOR_LIST = "/action/deviceListGet"
PSS_LIST = "/action/deviceListPSSGet"
UPIC_LIST = "/action/deviceListUPICGet"
CAMERAS = "/action/ipcamGet"
LOGS = "/action/logsGet"
SYSTEM = "/action/systemGet"
EDIT_FORM = "/action/deviceEditGet"
LOG_ROWS = 10

# Types whose settings form ioBroker reads on every cycle (API reference §4.2).
FORM_TYPES = frozenset(DeviceType(n) for n in (4, 7, 17, 37, 46, 50, 54, 76, 79, 81))
EXTRA_FORMS = {
    DeviceType.ELECTRIC_METER: "/action/deviceEditMeterGet",
    DeviceType.SHUTTER: "/action/deviceEditShutterGet",
    DeviceType.THERMOSTAT: "/action/deviceEditThermoGet",
}

type _Job = tuple[str, str]  # (endpoint, device id)

SWITCH_TYPES = frozenset(DeviceType(n) for n in (24, 48, 53, 66, 74))
LEVEL_TYPES = frozenset(DeviceType(n) for n in (66, 74, 76))
_FALSE_RESULTS = (0, "0", False)


class SmsProvider(StrEnum):
    """Where an SMS leaves from."""

    SIM = "sim"
    GATEWAY = "gateway"


@dataclass(eq=False)
class _Slot:
    """Debounced writes of one (device, attribute) waiting for a quiet period."""

    command: Command
    token: object
    handle: asyncio.TimerHandle
    future: asyncio.Future[None] = field(
        default_factory=lambda: asyncio.get_running_loop().create_future()
    )


def _result(body: Any) -> Any:
    return body.get("result") if isinstance(body, Mapping) else None


class LupusPanel:
    """Polls a panel in a fast and a slow cycle and exposes the merged state."""

    def __init__(
        self,
        client: LupusClient,
        *,
        form_budget: int = 5,
        hold_window: float = 10.0,
        debounce: float = 0.5,
        clock: Callable[[], float] = lambda: time.monotonic(),
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        lock_retries: int = 10,
        lock_retry_delay: float = 1.0,
        still_ttl: float = STILL_TTL,
    ) -> None:
        """Wrap ``client``.

        ``form_budget`` is the device forms read per slow cycle. ``hold_window`` is how
        long a requested state stays effective without confirmation, ``debounce`` the
        quiet time that collapses bursts of level, colour and setpoint writes.
        ``clock`` and ``sleep`` can be replaced in tests.
        """
        self._client = client
        self._form_budget = form_budget
        self._debounce = debounce
        self._camera_access = CameraAccess(
            client, lambda: self._cameras, still_ttl=still_ttl, clock=clock
        )
        self._sleep = sleep
        self._lock_retries = lock_retries
        self._lock_retry_delay = lock_retry_delay
        self._pending_states = PendingStates(hold_window=hold_window, clock=clock)
        self._slots: dict[PendingKey, _Slot] = {}
        self._flushes: set[asyncio.Task[None]] = set()
        self._device_locks: dict[str, asyncio.Lock] = {}
        self._closed = False
        self._status: PanelStatus | None = None
        self._sensors: list[Device] = []
        self._pss: list[Device] = []
        self._upic: list[Device] = []
        self._cameras: tuple[Camera, ...] = ()
        self._logs: list[LogEntry] = []
        self._forms: dict[_Job, Mapping[str, Any]] = {}
        self._tracker = LogTracker()
        self._new_logs: tuple[LogEntry, ...] = ()
        self._devices: Mapping[str, Device] = MappingProxyType({})
        self._upic_ok = False
        self._cameras_ok = False
        self._had_sensors = self._had_pss = False
        self._slow_errors = 0
        self._cursor = 0
        self._fast_lock = asyncio.Lock()
        self._slow_lock = asyncio.Lock()
        self._fast_running = 0
        self._no_fast = asyncio.Event()
        self._no_fast.set()

    def __repr__(self) -> str:
        """Never include the client, which knows host and credentials."""
        return f"<LupusPanel devices={len(self._devices)}>"

    @property
    def status(self) -> PanelStatus | None:
        """Panel status, or None before the first fast update."""
        return self._status

    @property
    def devices(self) -> Mapping[str, Device]:
        """All devices, merged from lists, forms and log rows."""
        return self._devices

    @property
    def cameras(self) -> tuple[Camera, ...]:
        """Configured cameras."""
        return self._cameras

    @property
    def new_log_entries(self) -> tuple[LogEntry, ...]:
        """Log rows that were new in the last slow update."""
        return self._new_logs

    @property
    def devices_complete(self) -> bool:
        """True while all three device lists have been read successfully.

        The UPIC list is read in the slow cycle, so consumers must not treat a missing
        UPIC device as removed while this is False.
        """
        return self._upic_ok

    @property
    def has_fast_devices(self) -> bool:
        """False when a fast device list that once had rows is empty now.

        An empty answer there is more often a failed read than an empty panel. A panel
        that never had rows in a list does not count as failing it.
        """
        return (bool(self._sensors) or not self._had_sensors) and (
            bool(self._pss) or not self._had_pss
        )

    @property
    def cameras_complete(self) -> bool:
        """True once the camera list has been read successfully at least once."""
        return self._cameras_ok

    @property
    def slow_errors(self) -> int:
        """Jobs that failed in the last slow cycle."""
        return self._slow_errors

    async def async_update_fast(self) -> None:
        """Read status and the two fast device lists; state changes only on success."""
        async with self._fast_lock:
            self._fast_running += 1
            self._no_fast.clear()
            try:
                status = parse_panel_status(await self._client.get_json(PANEL_COND))
                sensors = parse_device_rows(
                    await self._client.get_json(SENSOR_LIST), "senrows"
                )
                pss = parse_device_rows(
                    await self._client.get_json(PSS_LIST), "pssrows"
                )
            finally:
                self._fast_running -= 1
                if not self._fast_running:
                    self._no_fast.set()
            self._status = status
            self._sensors, self._pss = sensors, pss
            self._had_sensors = self._had_sensors or bool(sensors)
            self._had_pss = self._had_pss or bool(pss)
            self._rebuild()
            self._pending_states.confirm()
            self._pending_states.expire()

    async def async_update_slow(self) -> None:
        """One slow cycle: UPIC list, cameras, logs and a budgeted slice of forms."""
        async with self._slow_lock:
            self._slow_errors = 0
            errors: list[LupusError] = []
            total = 0

            async def run(coro: Any) -> Any:
                nonlocal total
                total += 1
                await self._no_fast.wait()
                try:
                    return await coro
                except LupusAuthenticationError, LupusOverloadError:
                    # Overload aborts the cycle so the caller can back off.
                    raise
                except LupusError as err:
                    errors.append(err)
                    self._slow_errors += 1
                    _LOGGER.debug("Slow update job failed: %s", type(err).__name__)
                    return None

            try:
                upic = await run(self._client.get_json(UPIC_LIST))
                self._upic_ok = upic is not None
                if upic is not None:
                    self._upic = parse_device_rows(upic, "upicrows")
                cameras = await run(self._client.get_json(CAMERAS))
                if cameras is not None:
                    self._cameras = parse_cameras(cameras)
                    self._cameras_ok = True
                logs = await run(self._client.post_json(LOGS, {"max_count": LOG_ROWS}))
                self._new_logs = ()
                if logs is not None:
                    self._logs = parse_log_rows(logs)
                    self._new_logs = tuple(self._tracker.update(self._logs))
                jobs = self._form_jobs()
                take = min(self._form_budget, len(jobs))
                for offset in range(take):
                    endpoint, device_id = jobs[(self._cursor + offset) % len(jobs)]
                    body = await run(
                        self._client.post_json(endpoint, {"id": device_id})
                    )
                    if body is not None:
                        self._forms[endpoint, device_id] = parse_edit_form(body)
                if jobs:
                    self._cursor = (self._cursor + take) % len(jobs)
            finally:
                # An overload aborts the cycle, but what was already read still counts.
                self._rebuild()
            if errors and len(errors) == total:
                raise errors[-1]

    async def async_get_system_info(self) -> Mapping[str, Any]:
        """The panel's ``sysform`` settings (it has no serial or model, D-19)."""
        return parse_system_info(await self._client.get_json(SYSTEM))

    def _form_jobs(self) -> list[_Job]:
        jobs: list[_Job] = []
        for device in self._merged_lists().values():
            if device.type in FORM_TYPES:
                jobs.append((EDIT_FORM, device.device_id))
            if (extra := EXTRA_FORMS.get(device.type)) is not None:
                jobs.append((extra, device.device_id))
        return jobs

    def _merged_lists(self) -> dict[str, Device]:
        return merge_device_lists(self._sensors, self._pss, self._upic)

    def _rebuild(self) -> None:
        merged = self._merged_lists()
        for key in [k for k in self._forms if k[1] not in merged]:
            del self._forms[key]
        for (_, device_id), form in self._forms.items():
            merged[device_id] = merge_form(merged[device_id], form)
        self._devices = MappingProxyType(assign_logs(merged, self._logs))

    @property
    def pending(self) -> Mapping[PendingKey, Any]:
        """Requested values that the panel has not confirmed yet."""
        return self._pending_states.snapshot()

    def effective(self, key: PendingKey, panel_value: Any) -> Any:
        """The requested value while it is pending, else the panel's."""
        return self._pending_states.get(key, panel_value)

    def effective_mode(self, area: int) -> ArmMode | None:
        """The arm mode of ``area`` including a pending request."""
        status = self._status
        panel_mode = None if status is None else status.areas[area - 1].mode
        mode: ArmMode | None = self._pending_states.get(
            (f"area:{area}", "mode"), panel_mode
        )
        return mode

    def effective_is_on(self, device_id: str) -> bool | None:
        """Whether a device is on, including a pending request."""
        device = self._devices.get(device_id)
        is_on: bool | None = self._pending_states.get(
            (device_id, "is_on"), None if device is None else device.is_on
        )
        return is_on

    def add_listener(
        self, callback: Callable[[PendingEvent], None]
    ) -> Callable[[], None]:
        """Call ``callback`` on pending, confirmed and reverted states."""
        return self._pending_states.add_listener(callback)

    def expire_pending(self) -> None:
        """End the hold window of every entry that is due."""
        self._pending_states.expire()

    def _device(self, device_id: str, types: frozenset[DeviceType] | None) -> Device:
        device = self._devices.get(device_id)
        if device is None:
            raise LupusCommandError("Unknown device")
        if types is not None and device.type not in types:
            raise LupusCommandError("This device does not support the command")
        return device

    def _ensure_open(self) -> None:
        if self._closed:
            raise LupusCommandError("The panel object was shut down")

    async def async_camera_still(self, slot: int) -> bytes:
        """A JPEG from the camera in ``slot``, cached for ``still_ttl`` seconds."""
        self._ensure_open()
        return await self._camera_access.still(slot)

    def camera_stream(self, slot: int) -> AsyncGenerator[bytes]:
        """The camera's raw multipart stream; one per panel, outside the poll lock."""
        self._ensure_open()
        return self._camera_access.stream(slot)

    async def async_shutdown(self) -> None:
        """Stop all timers and in-flight writes; later writes are refused.

        Callers waiting on a debounced or retried write get ``CancelledError``.
        """
        self._closed = True
        self._camera_access.close()
        for slot in self._slots.values():
            slot.handle.cancel()
            slot.future.cancel()
        self._slots.clear()
        tasks = list(self._flushes)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        self._pending_states.cancel_all()

    async def _post(self, command: Command) -> Any:
        self._ensure_open()
        body = await self._client.post_json(command.endpoint, command.form)
        if _result(body) in _FALSE_RESULTS:
            raise LupusCommandError("The panel rejected the command")
        return body

    async def _immediate(
        self,
        command: Command,
        key: PendingKey | None = None,
        requested: Any = None,
        observe: Callable[[], Any] | None = None,
    ) -> None:
        await self._tracked(self._send_immediate(command, key, requested, observe))

    async def _send_immediate(
        self,
        command: Command,
        key: PendingKey | None,
        requested: Any,
        observe: Callable[[], Any] | None,
    ) -> None:
        await self._post(command)
        if key is not None and not self._closed:
            self._pending_states.set(key, requested, observe)

    async def _tracked(self, work: Coroutine[Any, Any, None]) -> None:
        """Run a write as a task that ``async_shutdown`` can cancel."""
        if self._closed:
            work.close()
            self._ensure_open()
        task = asyncio.get_running_loop().create_task(work)
        self._flushes.add(task)
        task.add_done_callback(self._flushes.discard)
        await task

    def _device_observer(
        self, device_id: str, read: Callable[[Device], Any]
    ) -> Callable[[], Any]:
        def observe() -> Any:
            device = self._devices.get(device_id)
            return None if device is None else read(device)

        return observe

    def _mode_observer(self, area: int) -> Callable[[], Any]:
        def observe() -> Any:
            return None if self._status is None else self._status.areas[area - 1].mode

        return observe

    def _is_on_observer(self, device_id: str) -> Callable[[], Any]:
        def observe() -> Any:
            device = self._devices.get(device_id)
            return None if device is None else device.is_on

        return observe

    async def async_set_mode(self, area: int, mode: ArmMode) -> None:
        """Arm or disarm an area."""
        command = commands.set_mode(area, mode)
        await self._immediate(
            command, (f"area:{area}", "mode"), mode, self._mode_observer(area)
        )

    async def async_switch(
        self, device_id: str, on: bool, auto_off_seconds: int | None = None
    ) -> None:
        """Switch a power switch, dimmer or Hue light on or off."""
        device = self._device(device_id, SWITCH_TYPES)
        command = commands.switch(device.area, device.zone, on, auto_off_seconds)
        await self._immediate(
            command, (device_id, "is_on"), on, self._is_on_observer(device_id)
        )

    async def async_cover(self, device_id: str, action: ShutterAction) -> None:
        """Move a shutter."""
        device = self._device(device_id, frozenset({DeviceType.SHUTTER}))
        await self._immediate(commands.shutter(device.area, device.zone, action))

    async def async_set_shutter_times(
        self, device_id: str, on_seconds: float, off_seconds: float, turn_time: int
    ) -> None:
        """Set the shutter run times."""
        self._device(device_id, frozenset({DeviceType.SHUTTER}))
        await self._immediate(
            commands.set_shutter_times(device_id, on_seconds, off_seconds, turn_time)
        )

    async def async_set_level(self, device_id: str, level: int) -> None:
        """Set a dimmer or shutter level in percent (debounced)."""
        self._device(device_id, LEVEL_TYPES)
        await self._debounced(
            (device_id, "level"),
            commands.set_level(device_id, level),
            level,
            self._device_observer(device_id, lambda device: device.level),
        )

    async def async_set_hue_color(
        self,
        device_id: str,
        hue_degrees: int,
        saturation_percent: int,
        auto_off_seconds: int | None = None,
    ) -> None:
        """Set a Hue colour (debounced)."""
        device = self._device(device_id, frozenset({DeviceType.HUE}))
        command = commands.hue_color(
            device.area, device.zone, hue_degrees, saturation_percent, auto_off_seconds
        )
        await self._debounced(
            (device_id, "color"),
            command,
            (hue_degrees, saturation_percent),
            self._device_observer(
                device_id, lambda device: (device.hue_degrees, device.saturation)
            ),
        )

    async def async_set_color_temp(
        self, device_id: str, kelvin: int, auto_off_seconds: int | None = None
    ) -> None:
        """Set a Hue colour temperature (debounced)."""
        device = self._device(device_id, frozenset({DeviceType.HUE}))
        command = commands.color_temp(
            device.area, device.zone, kelvin, auto_off_seconds
        )
        await self._debounced(
            (device_id, "color_temp"),
            command,
            kelvin,
            self._device_observer(device_id, lambda device: device.color_temp_k),
        )

    async def async_thermostat_setpoint(self, device_id: str, celsius: float) -> None:
        """Set the thermostat target temperature (debounced)."""
        self._device(device_id, frozenset({DeviceType.THERMOSTAT}))
        command = commands.thermostat_setpoint(device_id, celsius)
        await self._debounced(
            (device_id, "setpoint"),
            command,
            celsius,
            self._device_observer(device_id, lambda device: device.target_temperature),
        )

    async def async_thermostat_mode(self, device_id: str, on: bool) -> None:
        """Switch the thermostat on or off."""
        self._device(device_id, frozenset({DeviceType.THERMOSTAT}))
        await self._immediate(
            commands.thermostat_mode(device_id, on), (device_id, "thermostat_on"), on
        )

    async def async_thermostat_schedule(self, device_id: str, auto: bool) -> None:
        """Select schedule or manual operation."""
        self._device(device_id, frozenset({DeviceType.THERMOSTAT}))
        await self._immediate(
            commands.thermostat_schedule(device_id, auto),
            (device_id, "thermostat_auto"),
            auto,
        )

    async def async_thermostat_offset(self, device_id: str, celsius: float) -> None:
        """Set the thermostat temperature offset."""
        self._device(device_id, frozenset({DeviceType.THERMOSTAT}))
        await self._immediate(commands.thermostat_offset(device_id, celsius))

    async def async_set_meter_factor(self, device_id: str, factor: int) -> None:
        """Set the impulses per kWh of an electric meter."""
        self._device(device_id, frozenset({DeviceType.ELECTRIC_METER}))
        await self._immediate(commands.set_meter_factor(device_id, factor))

    async def async_ir_command(self, device_id: str, mode: int) -> None:
        """Send a learned IR mode."""
        self._device(device_id, frozenset({DeviceType.IR_CONTROLLER}))
        await self._immediate(commands.ir_command(device_id, mode))

    async def async_ir_led_query(self, device_id: str) -> None:
        """Ask an IR controller for its LED state."""
        self._device(device_id, frozenset({DeviceType.IR_CONTROLLER}))
        await self._immediate(commands.ir_led_query(device_id))

    async def async_lock(self, device_id: str, action: LockAction) -> None:
        """Unlock, lock or open a Nuki; the panel needs retries (API reference §6).

        ``OPEN`` is sent once: replaying it could open the door repeatedly (D-25).
        """
        self._ensure_open()
        self._device(device_id, frozenset({DeviceType.NUKI}))
        command = commands.lock(device_id, action)
        await self._tracked(self._lock_attempts(device_id, action, command))

    async def _lock_attempts(
        self, device_id: str, action: LockAction, command: Command
    ) -> None:
        attempts = 1 if action is LockAction.OPEN else self._lock_retries
        lock = self._device_locks.setdefault(device_id, asyncio.Lock())
        async with lock:
            for attempt in range(attempts):
                self._ensure_open()
                body = await self._client.post_json(command.endpoint, command.form)
                if _result(body) in (1, "1"):
                    self._pending_states.set((device_id, "lock"), action)
                    return
                if attempt + 1 < attempts:
                    await self._sleep(self._lock_retry_delay)
        raise LupusCommandError("The lock did not accept the command")

    async def async_set_device_config(
        self, device_id: str, changes: Mapping[str, Any]
    ) -> None:
        """Change device settings: read the current form, merge, post it back."""
        self._ensure_open()
        self._device(device_id, None)
        await self._tracked(self._edit_config(device_id, changes))

    async def _edit_config(self, device_id: str, changes: Mapping[str, Any]) -> None:
        # One read-merge-post at a time per device, or a stale form overwrites a change.
        async with self._device_locks.setdefault(device_id, asyncio.Lock()):
            await self._edit_config_locked(device_id, changes)

    async def _edit_config_locked(
        self, device_id: str, changes: Mapping[str, Any]
    ) -> None:
        body = await self._client.post_json(EDIT_FORM, {"id": device_id})
        ssform = parse_edit_form(body)
        if not ssform:
            raise LupusCommandError("The panel returned no settings for the device")
        if str(ssform.get("id")) != device_id:
            raise LupusCommandError("The panel returned settings of another device")
        command = commands.build_device_edit_form(ssform, changes)
        await self._post(command)
        self._forms[EDIT_FORM, device_id] = dict(command.form)
        self._rebuild()

    async def async_send_sms(
        self, provider: SmsProvider, number: str, text: str
    ) -> None:
        """Send an SMS through the panel's SIM or its gateway."""
        self._ensure_open()
        provider = SmsProvider(provider)
        if provider is SmsProvider.SIM:
            command = commands.send_sms(number, text)
        else:
            command = commands.send_sms_gateway(number, text)
        await self._tracked(self._send_immediate(command, None, None, None))

    async def _debounced(
        self,
        key: PendingKey,
        command: Command,
        requested: Any,
        observe: Callable[[], Any] | None = None,
    ) -> None:
        """Set the pending state now; send the last command after a quiet period."""
        self._ensure_open()
        token = self._pending_states.set(key, requested, observe)
        if self._debounce <= 0:
            await self._send_debounced(key, command, token)
            return
        loop = asyncio.get_running_loop()
        slot = self._slots.get(key)
        if slot is None:
            slot = _Slot(command, token, loop.call_later(self._debounce, lambda: None))
            self._slots[key] = slot
        slot.handle.cancel()
        slot.command, slot.token = command, token
        slot.handle = loop.call_later(self._debounce, self._start_flush, key)
        # asyncio.wait leaves the shared future alone when this caller is cancelled and
        # never logs an unretrieved failure, unlike asyncio.shield.
        await asyncio.wait([slot.future])
        slot.future.result()

    def _start_flush(self, key: PendingKey) -> None:
        task = asyncio.get_running_loop().create_task(self._flush(key))
        self._flushes.add(task)
        task.add_done_callback(self._flushes.discard)

    async def _flush(self, key: PendingKey) -> None:
        slot = self._slots.pop(key)
        try:
            await self._send_debounced(key, slot.command, slot.token)
        except asyncio.CancelledError:
            slot.future.cancel()
            raise
        except BaseException as err:
            slot.future.set_exception(err)
            # Mark it retrieved: every caller may have been cancelled already.
            slot.future.exception()
            if not isinstance(err, Exception):
                raise
        else:
            slot.future.set_result(None)

    async def _send_debounced(
        self, key: PendingKey, command: Command, token: object
    ) -> None:
        try:
            await self._post(command)
        except BaseException:
            self._pending_states.revert(key, token)
            raise
