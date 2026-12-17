"""Merging of device lists, edit forms and log rows (API reference §4.2)."""

import logging
from collections.abc import Mapping, Sequence
from dataclasses import fields, replace
from datetime import datetime
from typing import Any

from .models import Device, LogEntry
from .parsers import actuator_state

_LOGGER = logging.getLogger("lupus")
GAP_THRESHOLD = 10
_KEEP_ON_NONE_RSSI = frozenset({"rssi", "reachable"})


_KEEP_WHEN_EMPTY = frozenset({"readings", "raw_status"})


def _overlay(base: Device, later: Device) -> Device:
    changes: dict[str, Any] = {}
    for item in fields(Device):
        name = item.name
        if name in _KEEP_ON_NONE_RSSI or name == "raw":
            continue
        value = getattr(later, name)
        # An empty default must not erase what an earlier list row carried.
        if value is not None and (value or name not in _KEEP_WHEN_EMPTY):
            changes[name] = value
    # A PSS row only has a status token; status_ex from the sensor list is authoritative.
    if "status_ex" in base.raw and "status_ex" not in later.raw:
        changes.pop("is_on", None)
    if later.rssi is not None:
        changes["rssi"] = later.rssi
        changes["reachable"] = later.reachable
    changes["raw"] = {**base.raw, **later.raw}
    merged = replace(base, **changes)
    return replace(merged, **actuator_state(merged.type, merged.raw, merged.raw_status))


def merge_device_lists(*lists: Sequence[Device]) -> dict[str, Device]:
    """Merge lists by ``device_id``; later lists override earlier ones field by field."""
    merged: dict[str, Device] = {}
    for devices in lists:
        for device in devices:
            current = merged.get(device.device_id)
            merged[device.device_id] = (
                device if current is None else _overlay(current, device)
            )
    return merged


def merge_form(device: Device, form: Mapping[str, Any]) -> Device:
    """Add form keys the list row does not have; list values win."""
    extra = {key: value for key, value in form.items() if key not in device.raw}
    raw = {**device.raw, **extra}
    return replace(
        device,
        raw=raw,
        **actuator_state(device.type, raw, device.raw_status),
    )


def _is_newer(entry: LogEntry, current: LogEntry) -> bool:
    """Newest time wins; the first row wins ties; undated rows lose to dated ones.

    ioBroker's "last row wins" comes from a typo (``logtime`` vs ``log_time``, L:1245),
    and the panel lists newest rows first, so it showed the oldest row.
    """
    if entry.time is None:
        return current.time is None
    return current.time is None or entry.time > current.time


def assign_logs(
    devices: Mapping[str, Device], entries: Sequence[LogEntry]
) -> dict[str, Device]:
    """Set ``logmsg`` from the newest log row of each device's area and zone."""
    latest: dict[tuple[int, int], LogEntry] = {}
    for entry in entries:
        if entry.area is None or entry.zone is None:
            continue
        key = (entry.area, entry.zone)
        current = latest.get(key)
        if current is None or _is_newer(entry, current):
            latest[key] = entry
    result = {}
    for device_id, device in devices.items():
        newest = latest.get((device.area, device.zone))
        result[device_id] = (
            device
            if newest is None
            else replace(device, logmsg=newest.message, last_log=newest)
        )
    return result


type _Key = tuple[datetime, str, int | None, int | None]


def _key(entry: LogEntry, time: datetime) -> _Key:
    return (time, entry.message, entry.area, entry.zone)


class LogTracker:
    """Reports log rows that are new since the last update.

    The first update with dated rows only sets the baseline, so a restart replays nothing.
    """

    def __init__(self) -> None:
        """Start without a baseline."""
        self._baseline: datetime | None = None
        self._seen: set[_Key] = set()

    @property
    def baseline(self) -> datetime | None:
        """Time of the newest row seen so far."""
        return self._baseline

    def update(self, entries: Sequence[LogEntry]) -> list[LogEntry]:
        """Return new entries, oldest first."""
        dated = sorted(
            ((e.time, e) for e in entries if e.time is not None), key=lambda p: p[0]
        )
        if not dated:
            return []
        newest = dated[-1][0]
        if self._baseline is None:
            self._set_baseline(newest, dated)
            return []
        new: list[LogEntry] = []
        fresh: set[_Key] = set()
        for time, entry in dated:
            key = _key(entry, time)
            if key in fresh or time < self._baseline:
                continue
            if time == self._baseline and key in self._seen:
                continue
            fresh.add(key)
            new.append(entry)
        if newest > self._baseline:
            self._set_baseline(newest, dated)
        else:
            self._seen |= fresh
        if len(new) > GAP_THRESHOLD:
            _LOGGER.debug(
                "%d new log rows in one cycle; some may have been missed", len(new)
            )
        return new

    def _set_baseline(
        self, newest: datetime, dated: Sequence[tuple[datetime, LogEntry]]
    ) -> None:
        self._baseline = newest
        self._seen = {_key(e, t) for t, e in dated if t == newest}
