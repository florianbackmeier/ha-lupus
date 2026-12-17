"""Phase 4: typed read state for actuators, thermostats, locks, IR and config (API reference §5)."""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING, Any

import pytest

from lupus import LupusPanel
from lupus.merge import merge_device_lists, merge_form
from lupus.models import Device
from lupus.parsers import (
    ctemp_to_kelvin,
    parse_device_rows,
)

if TYPE_CHECKING:
    from conftest import ClientFactory, PanelStarter

FULL = "synthetic_xt2_full"
TRV_STATUS = (
    "{WEB_MSG_TRV_AUTO} {WEB_MSG_TRV_VALVE} 35 {WEB_MSG_TRV_SETPOINT} 21.0 "
    "{WEB_MSG_TS_DEGREE} 20.5"
)


def row(**overrides: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "sid": "dev-x",
        "name": "Device X",
        "type": 20,
        "area": 1,
        "zone": 5,
        "status": "",
        "status_ex": "0",
    }
    return base | overrides


def one(**overrides: Any) -> Device:
    (device,) = parse_device_rows({"senrows": [row(**overrides)]}, "senrows")
    return device


def absent(key: str, **overrides: Any) -> Device:
    """A device whose row lacks ``key`` entirely."""
    data = row(**overrides)
    data.pop(key, None)
    (device,) = parse_device_rows({"senrows": [data]}, "senrows")
    return device


@pytest.fixture
async def full_devices(
    start_panel: PanelStarter, make_client: ClientFactory
) -> dict[str, Device]:
    fake = await start_panel(fixture=FULL)
    panel = LupusPanel(make_client(fake.host, timeout=5.0), form_budget=50)
    await panel.async_update_fast()
    await panel.async_update_slow()
    return dict(panel.devices)


class TestDefaults:
    def test_plain_device_has_empty_typed_state(self) -> None:
        device = one()
        assert (
            device.level,
            device.hue_degrees,
            device.saturation,
            device.color_temp_k,
            device.color_mode,
            device.on_time,
            device.off_time,
            device.turn_time,
            device.shutter_turn,
            device.target_temperature,
            device.valve_pct,
            device.thermostat_off,
            device.thermostat_auto,
            device.temperature_offset,
            device.lock_state,
            device.meter_factor,
            device.always_off,
            device.latch_report,
        ) == (None,) * 18
        assert (dict(device.ir_modes), dict(device.responses)) == ({}, {})

    @pytest.mark.parametrize(
        "changes",
        [
            pytest.param({"ir_modes": {1: "x"}}, id="ir-modes"),
            pytest.param({"responses": {"a": 1}}, id="responses"),
        ],
    )
    def test_mappings_are_read_only(self, changes: dict[str, Any]) -> None:
        device = replace(one(), **changes)
        (name,) = changes
        with pytest.raises(TypeError):
            getattr(device, name)[2] = "y"

    def test_hash_works_with_mappings_populated(self) -> None:
        device = replace(one(), ir_modes={1: "Cool"}, responses={"sresp_emergency": 1})
        assert isinstance(hash(device), int)

    @pytest.mark.parametrize(
        "changes",
        [
            pytest.param({"level": 5}, id="level"),
            pytest.param({"hue_degrees": 5}, id="hue"),
            pytest.param({"color_mode": "hs"}, id="color-mode"),
            pytest.param({"on_time": 1.5}, id="on-time"),
            pytest.param({"thermostat_off": True}, id="thermostat-off"),
            pytest.param({"lock_state": "locked"}, id="lock"),
            pytest.param({"ir_modes": {1: "Cool"}}, id="ir-modes"),
            pytest.param({"responses": {"sresp_emergency": 1}}, id="responses"),
            pytest.param({"always_off": True}, id="always-off"),
        ],
    )
    def test_equality_changes_with_typed_field(self, changes: dict[str, Any]) -> None:
        device = one()
        changed = replace(device, **changes)
        assert changed != device


class TestLevel:
    @pytest.mark.parametrize(
        ("device_type", "level", "expected"),
        [
            pytest.param(66, 80, 80, id="dimmer"),
            pytest.param(74, "60", 60, id="hue-string"),
            pytest.param(76, 100, 100, id="shutter"),
            pytest.param(66, 0, 0, id="zero"),
            pytest.param(66, 101, 100, id="clamp-high"),
            pytest.param(66, 100000, 100, id="clamp-way-high"),
            pytest.param(66, -1, None, id="minus-one"),
            pytest.param(66, "-1", None, id="minus-one-string"),
            pytest.param(66, "", None, id="empty"),
            pytest.param(66, "abc", None, id="non-numeric"),
            pytest.param(50, 40, None, id="meter-ignored"),
            pytest.param(53, 40, None, id="switch-ignored"),
            pytest.param(79, 40, None, id="trv-ignored"),
        ],
    )
    def test_level(self, device_type: int, level: Any, expected: int | None) -> None:
        assert one(type=device_type, level=level).level == expected

    def test_missing_level(self) -> None:
        assert absent("level", type=66).level is None


class TestHueLight:
    @pytest.mark.parametrize(
        ("hue", "sat", "hue_deg", "sat_pct"),
        [
            pytest.param("0", "0", 0, 0, id="zero"),
            pytest.param("127", "127", 180, 50, id="half"),
            pytest.param("254", "254", 360, 100, id="max"),
            pytest.param("100", "200", 141, 78, id="floor"),
        ],
    )
    def test_hue_and_saturation_scales(
        self, hue: str, sat: str, hue_deg: int, sat_pct: int
    ) -> None:
        device = one(type=74, hue=hue, sat=sat)
        assert (device.hue_degrees, device.saturation) == (hue_deg, sat_pct)

    @pytest.mark.parametrize("value", ["-1", "", "x"])
    def test_unusable_hue_sat_are_none(self, value: str) -> None:
        device = one(type=74, hue=value, sat=value)
        assert (device.hue_degrees, device.saturation) == (None, None)

    def test_missing_hue_sat_ctemp_mode(self) -> None:
        data = row(type=74)
        device = parse_device_rows({"senrows": [data]}, "senrows")[0]
        assert (
            device.hue_degrees,
            device.saturation,
            device.color_temp_k,
            device.color_mode,
        ) == (None, None, None, None)

    @pytest.mark.parametrize("ctemp", [169, 300, 500])
    def test_color_temp_through_the_scale(self, ctemp: int) -> None:
        assert one(type=74, ctemp=str(ctemp)).color_temp_k == ctemp_to_kelvin(ctemp)

    @pytest.mark.parametrize("ctemp", ["-1", "", "x"])
    def test_unusable_ctemp_is_none(self, ctemp: str) -> None:
        assert one(type=74, ctemp=ctemp).color_temp_k is None

    @pytest.mark.parametrize(
        ("cmode", "expected"),
        [
            pytest.param("0", "hs", id="hs"),
            pytest.param("2", "color_temp", id="color-temp"),
            pytest.param("-1", None, id="unknown"),
            pytest.param("1", None, id="other"),
            pytest.param("", None, id="empty"),
        ],
    )
    def test_color_mode(self, cmode: str, expected: str | None) -> None:
        assert one(type=74, hue_cmode=cmode).color_mode == expected

    @pytest.mark.parametrize("device_type", [66, 76, 4])
    def test_other_types_have_no_colour(self, device_type: int) -> None:
        device = one(type=device_type, hue="127", sat="127", ctemp="300", hue_cmode="0")
        assert (
            device.hue_degrees,
            device.saturation,
            device.color_temp_k,
            device.color_mode,
        ) == (None, None, None, None)


class TestShutter:
    @pytest.mark.parametrize(
        ("form", "expected"),
        [
            pytest.param(
                {"on_time": 300, "off_time": 280, "turn_time": 500},
                (30.0, 28.0, 500),
                id="ints",
            ),
            pytest.param(
                {"on_time": "25", "off_time": "5", "turn_time": "7"},
                (2.5, 0.5, 7),
                id="strings",
            ),
            pytest.param({"on_time": 0}, (0.0, None, None), id="zero-on-only"),
            pytest.param({}, (None, None, None), id="no-form"),
        ],
    )
    def test_times_from_form(
        self, form: dict[str, Any], expected: tuple[Any, Any, Any]
    ) -> None:
        device = merge_form(one(type=76), form)
        assert (device.on_time, device.off_time, device.turn_time) == expected

    @pytest.mark.parametrize("device_type", [4, 66, 79])
    def test_times_only_for_shutters(self, device_type: int) -> None:
        device = merge_form(
            one(type=device_type), {"on_time": 300, "off_time": 280, "turn_time": 5}
        )
        assert (device.on_time, device.off_time, device.turn_time) == (
            None,
            None,
            None,
        )

    @pytest.mark.parametrize(
        ("value", "expected"),
        [
            pytest.param(1, True, id="on"),
            pytest.param("1", True, id="on-string"),
            pytest.param(0, False, id="off"),
            pytest.param(-1, None, id="unknown"),
        ],
    )
    def test_shutter_turn(self, value: Any, expected: bool | None) -> None:
        assert one(type=76, shutter_turn=value).shutter_turn is expected

    def test_shutter_turn_missing(self) -> None:
        assert absent("shutter_turn", type=76).shutter_turn is None

    def test_shutter_turn_from_ssform(self) -> None:
        device = merge_form(absent("shutter_turn", type=76), {"shutter_turn": 1})
        assert device.shutter_turn is True

    def test_shutter_turn_only_for_shutters(self) -> None:
        assert one(type=4, shutter_turn=1).shutter_turn is None


class TestThermostat:
    def test_status_tokens(self) -> None:
        device = one(type=79, status=TRV_STATUS)
        assert (
            device.target_temperature,
            device.valve_pct,
            device.thermostat_off,
            device.thermostat_auto,
            device.readings["temperature"],
        ) == (21.0, 35.0, False, True, 20.5)

    def test_manual_off(self) -> None:
        device = one(
            type=79,
            status="{WEB_MSG_TRV_OFF} {WEB_MSG_TRV_MANUAL} {WEB_MSG_TRV_SETPOINT} 5",
        )
        assert (device.thermostat_off, device.thermostat_auto) == (True, False)
        assert device.target_temperature == 5.0

    def test_empty_status_79(self) -> None:
        device = one(type=79, status="")
        assert (
            device.target_temperature,
            device.valve_pct,
            device.thermostat_off,
            device.thermostat_auto,
            dict(device.readings),
        ) == (None, None, False, None, {})

    @pytest.mark.parametrize("device_type", [4, 20, 54, 78])
    def test_other_types_have_no_thermostat_state(self, device_type: int) -> None:
        device = one(type=device_type, status=TRV_STATUS)
        assert (
            device.target_temperature,
            device.valve_pct,
            device.thermostat_off,
            device.thermostat_auto,
        ) == (None, None, None, None)

    @pytest.mark.parametrize(
        ("raw", "expected"),
        [
            pytest.param(5, 0.5, id="half"),
            pytest.param("5", 0.5, id="string"),
            pytest.param(-15, -1.5, id="negative"),
            pytest.param(12, 1.0, id="rounds-to-half"),
            pytest.param(0, 0.0, id="zero"),
        ],
    )
    def test_offset_from_form(self, raw: Any, expected: float) -> None:
        device = merge_form(one(type=79, status=TRV_STATUS), {"thermo_offset": raw})
        assert device.temperature_offset == expected

    def test_offset_without_form(self) -> None:
        assert one(type=79).temperature_offset is None

    def test_offset_only_for_thermostats(self) -> None:
        assert merge_form(one(type=4), {"thermo_offset": 5}).temperature_offset is None


class TestLock:
    @pytest.mark.parametrize(
        ("nuki", "expected"),
        [
            pytest.param("0", "open", id="open"),
            pytest.param("1", "locked", id="locked"),
            pytest.param("3", "unlocked", id="unlocked"),
            pytest.param("-1", None, id="unknown"),
            pytest.param("2", None, id="other"),
            pytest.param("", None, id="empty"),
            pytest.param("x", None, id="non-numeric"),
        ],
    )
    def test_lock_state(self, nuki: str, expected: str | None) -> None:
        assert one(type=57, nuki=nuki).lock_state == expected

    def test_missing_nuki(self) -> None:
        assert absent("nuki", type=57).lock_state is None

    def test_other_types_have_no_lock_state(self) -> None:
        assert one(type=4, nuki="1").lock_state is None


class TestInfrared:
    def test_modes_from_form_keys(self) -> None:
        device = merge_form(
            one(type=52),
            {
                "mode_name_1": "Cool",
                "mode_name_2": "Heat",
                "appliance_1.mode_name_3": "Fan",
                "mode_name_4": "",
                "appliance_2.mode_name_5": "",
                "mode_name_x": "bad",
                "other": "ignored",
            },
        )
        assert dict(device.ir_modes) == {1: "Cool", 2: "Heat", 3: "Fan"}

    def test_modes_from_list_row_keys(self) -> None:
        device = one(
            type=52, **{"mode_name_1": "Cool", "appliance_1.mode_name_2": "Heat"}
        )
        assert dict(device.ir_modes) == {1: "Cool", 2: "Heat"}

    def test_no_modes(self) -> None:
        assert dict(one(type=52).ir_modes) == {}


class TestMeter:
    @pytest.mark.parametrize(
        ("factor", "expected"),
        [
            pytest.param(1000, 1000, id="int"),
            pytest.param("500", 500, id="string"),
            pytest.param("", None, id="empty"),
            pytest.param("x", None, id="non-numeric"),
        ],
    )
    def test_factor(self, factor: Any, expected: int | None) -> None:
        assert merge_form(one(type=50), {"factor": factor}).meter_factor == expected

    def test_no_form(self) -> None:
        assert one(type=50).meter_factor is None

    def test_factor_only_for_meters(self) -> None:
        assert merge_form(one(type=4), {"factor": 1000}).meter_factor is None


class TestConfig:
    @pytest.mark.parametrize("device_type", [4, 17, 37, 50, 81])
    @pytest.mark.parametrize(
        ("raw", "expected"),
        [
            pytest.param(1, True, id="one"),
            pytest.param("1", True, id="one-string"),
            pytest.param(0, False, id="zero"),
        ],
    )
    def test_flags(self, device_type: int, raw: Any, expected: bool) -> None:
        device = merge_form(
            one(type=device_type), {"always_off": raw, "schar_latch_rpt": raw}
        )
        assert (device.always_off, device.latch_report) == (expected, expected)

    def test_flags_absent(self) -> None:
        device = merge_form(one(type=4), {"sname": "x"})
        assert (device.always_off, device.latch_report) == (None, None)

    def test_always_off_from_pss_row(self) -> None:
        assert one(type=53, always_off=1).always_off is True

    def test_responses_normalised(self) -> None:
        device = merge_form(
            one(type=17),
            {
                "sresp_panic": 1,
                "sresp_fire": "2",
                "sresp_medical": 3,
                "sresp_emergency": 0,
                "sresp_button_1": 4,
                "sresp_button_2": "5",
                "sresp_button_3": 6,
                "sresp_button_4": 7,
                "unrelated": 9,
            },
        )
        assert dict(device.responses) == {
            "sresp_button_123": 1,
            "sresp_button_456": 2,
            "sresp_button_789": 3,
            "sresp_emergency": 0,
            "sresp_button_1": 4,
            "sresp_button_2": 5,
            "sresp_button_3": 6,
            "sresp_button_4": 7,
        }

    @pytest.mark.parametrize("bad", ["", "x", None])
    def test_responses_skip_non_int_values(self, bad: Any) -> None:
        device = merge_form(one(type=17), {"sresp_panic": bad, "sresp_fire": 2})
        assert dict(device.responses) == {"sresp_button_456": 2}

    def test_no_responses(self) -> None:
        assert dict(merge_form(one(type=17), {"sname": "x"}).responses) == {}


class TestMergeKeepsExistingFields:
    def test_list_values_win_and_old_fields_survive(self) -> None:
        before = one(type=76, level=40, status="{WEB_MSG_DIMMER_ON}", name="Blind")
        after = merge_form(before, {"on_time": 300, "name": "other", "level": 99})
        assert (after.level, after.name, after.raw_status, after.on_time) == (
            40,
            "Blind",
            "{WEB_MSG_DIMMER_ON}",
            30.0,
        )
        assert (after.device_id, after.area, after.zone) == (
            before.device_id,
            before.area,
            before.zone,
        )

    def test_overlay_of_pss_row_keeps_typed_state(self) -> None:
        sensor = parse_device_rows(
            {"senrows": [row(sid="d", type=50, status="")]}, "senrows"
        )
        pss = parse_device_rows(
            {"pssrows": [row(id="d", sid="d", type=50, always_off=1)]}, "pssrows"
        )
        (merged,) = merge_device_lists(sensor, pss).values()
        assert merged.always_off is True


class TestEndToEnd:
    async def test_shutter_form(self, full_devices: dict[str, Device]) -> None:
        device = full_devices["syn-10"]
        assert (
            device.level,
            device.on_time,
            device.off_time,
            device.turn_time,
            device.shutter_turn,
            device.always_off,
        ) == (100, 30.0, 28.0, 500, False, False)

    async def test_thermostat_form(self, full_devices: dict[str, Device]) -> None:
        device = full_devices["syn-12"]
        assert (
            device.target_temperature,
            device.valve_pct,
            device.thermostat_off,
            device.thermostat_auto,
            device.temperature_offset,
            device.readings["temperature"],
        ) == (21.0, 35.0, False, True, 0.5, 20.5)

    async def test_meter_form(self, full_devices: dict[str, Device]) -> None:
        device = full_devices["syn-14"]
        assert (device.meter_factor, device.always_off, device.level) == (
            1000,
            False,
            None,
        )

    async def test_ir_modes(self, full_devices: dict[str, Device]) -> None:
        assert dict(full_devices["syn-16"].ir_modes) == {1: "Cool", 2: "Heat"}

    async def test_lock(self, full_devices: dict[str, Device]) -> None:
        assert full_devices["syn-07"].lock_state == "locked"

    async def test_dimmer_and_colour_light(
        self, full_devices: dict[str, Device]
    ) -> None:
        dimmer, light = full_devices["syn-08"], full_devices["syn-09"]
        assert (dimmer.level, dimmer.hue_degrees, dimmer.color_mode) == (80, None, None)
        assert (
            light.level,
            light.hue_degrees,
            light.saturation,
            light.color_temp_k,
            light.color_mode,
        ) == (60, 180, 50, ctemp_to_kelvin(300), None)

    async def test_config_from_ssform(self, full_devices: dict[str, Device]) -> None:
        device = full_devices["syn-01"]
        assert (device.always_off, device.latch_report, dict(device.responses)) == (
            False,
            None,
            {},
        )
