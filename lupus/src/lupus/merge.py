"""Merging of device lists, edit forms and log rows (API reference §4.2)."""

import logging
from collections.abc import Mapping, Sequence
from dataclasses import fields, replace
from datetime import datetime
from typing import Any

from .models import Device, LogEntry

_LOGGER = logging.getLogger("lupus")
GAP_THRESHOLD = 10
_KEEP_ON_NONE_RSSI = frozenset({"rssi", "reachable"})


def _overlay(base: Device, later: Device) -> Device:
    changes: dict[str, Any] = {}
    for item in fields(Device):
        name = item.name
        if name in _KEEP_ON_NONE_RSSI or name == "raw":
            continue
        if (value := getattr(later, name)) is not None:
            changes[name] = value
    if later.rssi is not None:
        changes["rssi"] = later.rssi
        changes["reachable"] = later.reachable
    changes["raw"] = {**base.raw, **later.raw}
    return replace(base, **changes)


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
    return replace(device, raw={**device.raw, **extra})


def assign_logs(
    devices: Mapping[str, Device], entries: Sequence[LogEntry]
) -> dict[str, Device]:
    """Set ``logmsg`` from the last log row of each device's area and zone."""
    latest: dict[tuple[int, int], str] = {}
    for entry in entries:
        if entry.area is not None and entry.zone is not None:
            latest[entry.area, entry.zone] = entry.message
    result = {}
    for device_id, device in devices.items():
        message = latest.get((device.area, device.zone))
        result[device_id] = (
            device if message is None else replace(device, logmsg=message)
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
