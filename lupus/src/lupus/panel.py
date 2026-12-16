"""``LupusPanel``: the read-side facade over the client, parsers and merge rules."""

import asyncio
import logging
from collections.abc import Mapping
from types import MappingProxyType
from typing import Any

from .client import LupusClient
from .exceptions import LupusAuthenticationError, LupusError, LupusOverloadError
from .merge import LogTracker, assign_logs, merge_device_lists, merge_form
from .models import Camera, Device, DeviceType, LogEntry, PanelStatus
from .parsers import (
    parse_cameras,
    parse_device_rows,
    parse_edit_form,
    parse_log_rows,
    parse_panel_status,
    parse_system_info,
)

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


class LupusPanel:
    """Polls a panel in a fast and a slow cycle and exposes the merged state."""

    def __init__(self, client: LupusClient, *, form_budget: int = 5) -> None:
        """Wrap ``client``; ``form_budget`` is the device forms read per slow cycle."""
        self._client = client
        self._form_budget = form_budget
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
            self._rebuild()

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
