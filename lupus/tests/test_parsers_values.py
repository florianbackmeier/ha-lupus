"""Token and value parsers (API reference §5, §9.1): pure functions, never raise."""

from __future__ import annotations

from collections.abc import Callable

import pytest
from hypothesis import given
from hypothesis import strategies as st

from lupus import parsers

type Parser[T] = Callable[[str | None], T]

NUMERIC_PARSERS: list[tuple[str, str]] = [
    ("parse_power_w", "PSM_POWER"),
    ("parse_energy_kwh", "POWER_METER_ENERGY"),
    ("parse_temperature_c", "TS_DEGREE"),
    ("parse_humidity_pct", "RH_HUMIDITY"),
    ("parse_light", "LM_LUX"),
    ("parse_wind_angle", "WIND_ANGLE"),
    ("parse_wind_strength", "WIND_STRENGTH"),
    ("parse_gust_strength", "GUST_STRENGTH"),
    ("parse_pressure_mbar", "PRESSURE"),
    ("parse_noise_db", "NOISE"),
    ("parse_co2_ppm", "CO2"),
    ("parse_valve_pct", "TRV_VALVE"),
    ("parse_setpoint_c", "TRV_SETPOINT"),
]


def numeric_param(name: str, token: str) -> object:
    return pytest.param(getattr(parsers, name), token, id=name)


NUMERIC_CASES = [numeric_param(n, t) for n, t in NUMERIC_PARSERS]


class TestRssi:
    @pytest.mark.parametrize(
        ("raw", "expected"),
        [
            pytest.param("{WEB_MSG_STRONG}\t6", 6, id="strong-tab"),
            pytest.param("{WEB_MSG_GOOD}\t5", 5, id="good-tab"),
            pytest.param("{WEB_MSG_STRONG} 8", 8, id="space-after-clean_json_text"),
            pytest.param("{WEB_MSG_RSSI}\t9", 9, id="synthetic-rssi-token"),
            pytest.param("{WEB_MSG_NA}", 0, id="na-means-no-number"),
            pytest.param("", 0, id="empty"),
            pytest.param(None, 0, id="none"),
            pytest.param("garbage", 0, id="garbage"),
            pytest.param("{WEB_MSG_STRONG}\tx", 0, id="non-numeric-value"),
        ],
    )
    def test_rssi(self, raw: str | None, expected: int) -> None:
        assert parsers.parse_rssi(raw) == expected

    @given(st.text())
    def test_never_raises_and_is_a_non_negative_int(self, raw: str) -> None:
        value = parsers.parse_rssi(raw)
        assert isinstance(value, int)
        assert value >= 0


class TestContactStatus:
    @pytest.mark.parametrize(
        ("raw", "expected"),
        [
            pytest.param("{WEB_MSG_DC_CLOSE}", "CLOSE", id="dc-close"),
            pytest.param("{WEB_MSG_DC_OPEN}", "OPEN", id="dc-open"),
            pytest.param("{WEB_MSG_DL_LOCK}", "LOCK", id="dl-lock"),
            pytest.param(
                "{WEB_MSG_DC_OPEN} {WEB_MSG_PSS_ON}", "OPEN", id="first-token"
            ),
            pytest.param("", None, id="empty"),
            pytest.param(None, None, id="none"),
            pytest.param("{WEB_MSG_PSS_ON}", None, id="other-token"),
            pytest.param("{WEB_MSG_DC_", None, id="truncated"),
        ],
    )
    def test_contact_status(self, raw: str | None, expected: str | None) -> None:
        assert parsers.parse_contact_status(raw) == expected

    @given(st.text())
    def test_never_raises_and_returns_str_or_none(self, raw: str) -> None:
        result = parsers.parse_contact_status(raw)
        assert result is None or isinstance(result, str)


class TestDimmer:
    @pytest.mark.parametrize(
        ("raw", "expected"),
        [
            pytest.param("{WEB_MSG_DIMMER_ON}", True, id="on"),
            pytest.param("{WEB_MSG_DIMMER_OFF}", False, id="off"),
            pytest.param("", None, id="empty"),
            pytest.param(None, None, id="none"),
            pytest.param("{WEB_MSG_PSS_ON}", None, id="other-token"),
        ],
    )
    def test_dimmer_on(self, raw: str | None, expected: bool | None) -> None:
        assert parsers.parse_dimmer_on(raw) is expected


class TestNumericTokens:
    @pytest.mark.parametrize(
        ("parser", "raw", "expected"),
        [
            pytest.param(
                parsers.parse_power_w,
                "{WEB_MSG_PSM_POWER}\t24.5 {WEB_MSG_POWER_METER_ENERGY}\t142.7 "
                "{WEB_MSG_POWER_METER_ENERGY_RECEIVED}\t0.2",
                24.5,
                id="power-real-capture",
            ),
            pytest.param(
                parsers.parse_energy_kwh,
                "{WEB_MSG_PSM_POWER}\t24.5 {WEB_MSG_POWER_METER_ENERGY}\t142.7 "
                "{WEB_MSG_POWER_METER_ENERGY_RECEIVED}\t0.2",
                142.7,
                id="energy-is-not-the-received-energy",
            ),
            pytest.param(
                parsers.parse_energy_kwh,
                "{WEB_MSG_PSS_ON} {WEB_MSG_PSM_POWER}\t49.5 "
                "{WEB_MSG_POWER_METER_ENERGY}\t175.6 {WEB_MSG_POWER_METER_ENERGY_RECEIVED}\t0.0",
                175.6,
                id="energy-after-pss-token",
            ),
            pytest.param(
                parsers.parse_power_w,
                "{WEB_MSG_PSM_POWER} 120.0 {WEB_MSG_POWER_METER_ENERGY} 33.1",
                120.0,
                id="power-synthetic",
            ),
            pytest.param(
                parsers.parse_power_w,
                "{WEB_MSG_POWER_METER_ENERGY} 33.1 {WEB_MSG_PSM_POWER} 7",
                7.0,
                id="tokens-in-any-order",
            ),
            pytest.param(
                parsers.parse_power_w,
                "{WEB_MSG_PSM_POWER}\t0",
                0.0,
                id="power-zero-int",
            ),
            pytest.param(
                parsers.parse_temperature_c,
                "{WEB_MSG_TS_DEGREE} -3.5",
                -3.5,
                id="negative-temperature",
            ),
            pytest.param(
                parsers.parse_temperature_c,
                "{WEB_MSG_TRV_AUTO} {WEB_MSG_TRV_VALVE} 35 {WEB_MSG_TRV_SETPOINT} 21.0 "
                "{WEB_MSG_TS_DEGREE} 20.5",
                20.5,
                id="temperature-in-thermostat-status",
            ),
            pytest.param(
                parsers.parse_valve_pct,
                "{WEB_MSG_TRV_AUTO} {WEB_MSG_TRV_VALVE} 35 {WEB_MSG_TRV_SETPOINT} 21.0 "
                "{WEB_MSG_TS_DEGREE} 20.5",
                35.0,
                id="valve",
            ),
            pytest.param(
                parsers.parse_setpoint_c,
                "{WEB_MSG_TRV_AUTO} {WEB_MSG_TRV_VALVE} 35 {WEB_MSG_TRV_SETPOINT} 21.0 "
                "{WEB_MSG_TS_DEGREE} 20.5",
                21.0,
                id="setpoint",
            ),
            pytest.param(
                parsers.parse_humidity_pct,
                "{WEB_MSG_TS_DEGREE} 20.0 {WEB_MSG_RH_HUMIDITY} 41 {WEB_MSG_LM_LUX} 12",
                41.0,
                id="humidity",
            ),
            pytest.param(
                parsers.parse_light,
                "{WEB_MSG_TS_DEGREE} 20.0 {WEB_MSG_RH_HUMIDITY} 41 {WEB_MSG_LM_LUX} 12",
                12.0,
                id="light",
            ),
            pytest.param(
                parsers.parse_pressure_mbar,
                "{WEB_MSG_TS_DEGREE} 21.5 {WEB_MSG_RH_HUMIDITY} 48 {WEB_MSG_PRESSURE} 1012 "
                "{WEB_MSG_CO2} 640",
                1012.0,
                id="pressure",
            ),
            pytest.param(
                parsers.parse_co2_ppm,
                "{WEB_MSG_TS_DEGREE} 21.5 {WEB_MSG_RH_HUMIDITY} 48 {WEB_MSG_PRESSURE} 1012 "
                "{WEB_MSG_CO2} 640",
                640.0,
                id="co2",
            ),
            pytest.param(
                parsers.parse_wind_angle,
                "{WEB_MSG_WIND_ANGLE} 270",
                270.0,
                id="wind-angle",
            ),
            pytest.param(
                parsers.parse_wind_strength,
                "{WEB_MSG_WIND_STRENGTH} 12 {WEB_MSG_GUST_STRENGTH} 30",
                12.0,
                id="wind-strength",
            ),
            pytest.param(
                parsers.parse_gust_strength,
                "{WEB_MSG_WIND_STRENGTH} 12 {WEB_MSG_GUST_STRENGTH} 30",
                30.0,
                id="gust-strength",
            ),
            pytest.param(
                parsers.parse_noise_db, "{WEB_MSG_NOISE} 42", 42.0, id="noise"
            ),
        ],
    )
    def test_extracts_each_token_independently(
        self, parser: Parser[float | None], raw: str, expected: float
    ) -> None:
        assert parser(raw) == pytest.approx(expected)

    @pytest.mark.parametrize(("parser", "token"), NUMERIC_CASES)
    @pytest.mark.parametrize(
        "raw",
        [
            pytest.param(None, id="none"),
            pytest.param("", id="empty"),
            pytest.param("{WEB_MSG_PSS_ON}", id="other-token-only"),
            pytest.param("no tokens at all", id="plain-text"),
        ],
    )
    def test_absent_value_is_none(
        self, parser: Parser[float | None], token: str, raw: str | None
    ) -> None:
        assert parser(raw) is None

    @pytest.mark.parametrize(("parser", "token"), NUMERIC_CASES)
    @pytest.mark.parametrize(
        "value",
        [
            pytest.param("abc", id="letters"),
            pytest.param("1.2.3", id="two-dots"),
            pytest.param("--", id="only-signs"),
            pytest.param(".", id="only-dot"),
            pytest.param("", id="token-without-value"),
        ],
    )
    def test_malformed_value_is_none_not_an_exception(
        self, parser: Parser[float | None], token: str, value: str
    ) -> None:
        assert parser("{WEB_MSG_" + token + "} " + value) is None

    @pytest.mark.parametrize(("parser", "token"), NUMERIC_CASES)
    @given(garbage=st.text())
    def test_never_raises_on_arbitrary_text(
        self, parser: Parser[float | None], token: str, garbage: str
    ) -> None:
        result = parser(garbage)
        assert result is None or isinstance(result, float)

    @pytest.mark.parametrize(("parser", "token"), NUMERIC_CASES)
    @given(
        value=st.floats(min_value=0, max_value=100, allow_nan=False).map(
            lambda f: round(f, 1)
        )
    )
    def test_round_trip_through_the_token_text(
        self, parser: Parser[float | None], token: str, value: float
    ) -> None:
        # Humidity is clamped to 0..100, so 0..100 round-trips for every parser.
        assert parser(f"{{WEB_MSG_{token}}} {value}") == pytest.approx(value)

    @pytest.mark.parametrize(
        ("raw", "expected"),
        [
            pytest.param("{WEB_MSG_RH_HUMIDITY} 150", 100.0, id="above-range"),
            pytest.param("{WEB_MSG_RH_HUMIDITY} 100", 100.0, id="upper-bound"),
            pytest.param("{WEB_MSG_RH_HUMIDITY} 0", 0.0, id="lower-bound"),
            pytest.param("{WEB_MSG_RH_HUMIDITY} 100.4", 100.0, id="just-above"),
        ],
    )
    def test_humidity_is_clamped_to_0_100(self, raw: str, expected: float) -> None:
        assert parsers.parse_humidity_pct(raw) == expected

    @given(value=st.integers(min_value=0, max_value=10_000))
    def test_humidity_always_within_range(self, value: int) -> None:
        result = parsers.parse_humidity_pct(f"{{WEB_MSG_RH_HUMIDITY}} {value}")
        assert result is not None
        assert 0.0 <= result <= 100.0


class TestThermostatTokens:
    @pytest.mark.parametrize(
        ("raw", "expected"),
        [
            pytest.param("{WEB_MSG_TRV_OFF}", True, id="off-token"),
            pytest.param(
                "{WEB_MSG_TRV_OFF} {WEB_MSG_TS_DEGREE} 12", True, id="off-among-others"
            ),
            pytest.param("{WEB_MSG_TRV_AUTO}", False, id="auto-is-not-off"),
            pytest.param("", False, id="empty"),
            pytest.param(None, False, id="none"),
        ],
    )
    def test_off_is_presence_of_token(self, raw: str | None, expected: bool) -> None:
        assert parsers.parse_thermostat_off(raw) is expected

    @pytest.mark.parametrize(
        ("raw", "expected"),
        [
            pytest.param("{WEB_MSG_TRV_AUTO} {WEB_MSG_TRV_VALVE} 35", True, id="auto"),
            pytest.param(
                "{WEB_MSG_TRV_MANUAL} {WEB_MSG_TRV_VALVE} 35", False, id="manual"
            ),
            pytest.param("{WEB_MSG_TRV_OFF}", None, id="neither"),
            pytest.param("", None, id="empty"),
            pytest.param(None, None, id="none"),
        ],
    )
    def test_auto(self, raw: str | None, expected: bool | None) -> None:
        assert parsers.parse_thermostat_auto(raw) is expected


class TestRawNumbers:
    @pytest.mark.parametrize(
        ("raw", "expected"),
        [
            pytest.param("0", 0.0, id="zero"),
            pytest.param(0, 0.0, id="int-zero"),
            pytest.param("5", 0.5, id="half"),
            pytest.param("10", 1.0, id="one"),
            pytest.param(12, 1.0, id="1.2-rounds-down"),
            pytest.param(13, 1.5, id="1.3-rounds-up"),
            pytest.param(8, 1.0, id="0.8-rounds-up"),
            pytest.param(7, 0.5, id="0.7-rounds-down"),
            pytest.param(3, 0.5, id="0.3-rounds-up"),
            pytest.param(2, 0.0, id="0.2-rounds-down"),
            pytest.param("-25", -2.5, id="lower-limit"),
            pytest.param("25", 2.5, id="upper-limit"),
            pytest.param(-13, -1.5, id="negative-rounds-to-half"),
        ],
    )
    def test_thermo_offset_is_tenths_rounded_to_half_degrees(
        self, raw: str | int, expected: float
    ) -> None:
        assert parsers.thermo_offset_from_raw(raw) == expected

    @given(steps=st.integers(min_value=-5, max_value=5))
    def test_thermo_offset_round_trips_half_degree_steps(self, steps: int) -> None:
        offset = steps / 2
        assert parsers.thermo_offset_from_raw(str(int(offset * 10))) == offset

    @pytest.mark.parametrize(
        "raw", [pytest.param("abc", id="letters"), pytest.param("", id="empty")]
    )
    def test_thermo_offset_garbage_does_not_raise(self, raw: str) -> None:
        assert isinstance(parsers.thermo_offset_from_raw(raw), float)

    @pytest.mark.parametrize(
        ("raw", "expected"),
        [
            pytest.param("0", 0.0, id="zero"),
            pytest.param("35", 3.5, id="tenths"),
            pytest.param(1200, 120.0, id="int"),
            pytest.param("2400", 240.0, id="maximum-240s"),
        ],
    )
    def test_on_off_time_is_tenths_of_seconds(
        self, raw: str | int, expected: float
    ) -> None:
        assert parsers.on_off_time_from_raw(raw) == expected

    @pytest.mark.parametrize(
        "raw", [pytest.param("abc", id="letters"), pytest.param("", id="empty")]
    )
    def test_on_off_time_garbage_does_not_raise(self, raw: str) -> None:
        assert isinstance(parsers.on_off_time_from_raw(raw), float)

    @given(tenths=st.integers(min_value=0, max_value=2400))
    def test_on_off_time_round_trip(self, tenths: int) -> None:
        assert parsers.on_off_time_from_raw(str(tenths)) * 10 == pytest.approx(tenths)


class TestHueAndSaturation:
    @pytest.mark.parametrize(
        ("raw", "degrees"),
        [
            pytest.param(0, 0, id="zero"),
            pytest.param(1, 1, id="floor-1.41"),
            pytest.param(100, 141, id="floor-141.7"),
            pytest.param(127, 180, id="half"),
            pytest.param(253, 358, id="floor-358.58"),
            pytest.param(254, 360, id="full"),
        ],
    )
    def test_hue_to_degrees_is_floor_360_over_254(self, raw: int, degrees: int) -> None:
        assert parsers.hue_to_degrees(raw) == degrees

    @pytest.mark.parametrize(
        ("degrees", "raw"),
        [
            pytest.param(0, 0, id="zero"),
            pytest.param(180, 127, id="half"),
            pytest.param(360, 254, id="full"),
        ],
    )
    def test_degrees_to_hue_anchors(self, degrees: int, raw: int) -> None:
        assert parsers.degrees_to_hue(degrees) == raw

    @given(raw=st.integers(min_value=0, max_value=254))
    def test_hue_round_trip_within_one_step(self, raw: int) -> None:
        assert abs(parsers.degrees_to_hue(parsers.hue_to_degrees(raw)) - raw) <= 1

    @given(degrees=st.integers(min_value=0, max_value=360))
    def test_degree_round_trip_within_one_quantisation_step(self, degrees: int) -> None:
        # One raw step is 360/254 = 1.42 degrees, so two degrees cover the quantisation.
        assert (
            abs(parsers.hue_to_degrees(parsers.degrees_to_hue(degrees)) - degrees) <= 2
        )

    @given(raw=st.integers(min_value=0, max_value=253))
    def test_hue_is_monotonic(self, raw: int) -> None:
        assert parsers.hue_to_degrees(raw) <= parsers.hue_to_degrees(raw + 1)

    @pytest.mark.parametrize(
        ("raw", "percent"),
        [
            pytest.param(0, 0, id="zero"),
            pytest.param(1, 0, id="floor-0.39"),
            pytest.param(3, 1, id="floor-1.18"),
            pytest.param(127, 50, id="half"),
            pytest.param(253, 99, id="floor-99.6"),
            pytest.param(254, 100, id="full"),
        ],
    )
    def test_saturation_to_percent_is_floor_100_over_254(
        self, raw: int, percent: int
    ) -> None:
        assert parsers.saturation_to_percent(raw) == percent

    @pytest.mark.parametrize(
        ("percent", "raw"),
        [
            pytest.param(0, 0, id="zero"),
            pytest.param(50, 127, id="half"),
            pytest.param(100, 254, id="full"),
        ],
    )
    def test_percent_to_saturation_anchors(self, percent: int, raw: int) -> None:
        assert parsers.percent_to_saturation(percent) == raw

    @given(percent=st.integers(min_value=0, max_value=100))
    def test_percent_round_trip_within_one_step(self, percent: int) -> None:
        assert (
            abs(
                parsers.saturation_to_percent(parsers.percent_to_saturation(percent))
                - percent
            )
            <= 1
        )

    @given(raw=st.integers(min_value=0, max_value=254))
    def test_saturation_round_trip_within_one_quantisation_step(self, raw: int) -> None:
        # One percent spans 2.54 raw steps, so three raw steps cover the quantisation.
        assert (
            abs(parsers.percent_to_saturation(parsers.saturation_to_percent(raw)) - raw)
            <= 3
        )


class TestColourTemperature:
    # API reference §5 marks the formula VERIFY: 169..500 looks like mireds. These tests pin
    # the ioBroker linear mapping (169 <-> 6500 K, 500 <-> 2200 K) only until a real bulb is
    # measured. Change them together with the formula, never to make an implementation pass.
    @pytest.mark.parametrize(
        ("ctemp", "kelvin"),
        [
            pytest.param(169, 6500, id="cold-end"),
            pytest.param(500, 2200, id="warm-end"),
        ],
    )
    def test_endpoints(self, ctemp: int, kelvin: int) -> None:
        assert parsers.ctemp_to_kelvin(ctemp) == kelvin
        assert parsers.kelvin_to_ctemp(kelvin) == ctemp

    def test_midpoint_is_linear_not_reciprocal(self) -> None:
        assert abs(parsers.ctemp_to_kelvin(334) - 4350) <= 14

    @given(ctemp=st.integers(min_value=169, max_value=499))
    def test_warmer_ctemp_means_lower_kelvin(self, ctemp: int) -> None:
        assert parsers.ctemp_to_kelvin(ctemp) > parsers.ctemp_to_kelvin(ctemp + 1)

    @given(ctemp=st.integers(min_value=169, max_value=500))
    def test_ctemp_round_trip_within_one_step(self, ctemp: int) -> None:
        assert abs(parsers.kelvin_to_ctemp(parsers.ctemp_to_kelvin(ctemp)) - ctemp) <= 1

    @given(kelvin=st.integers(min_value=2200, max_value=6500))
    def test_kelvin_round_trip_within_one_quantisation_step(self, kelvin: int) -> None:
        # One raw step is 4300/331 = 13 K.
        assert (
            abs(parsers.ctemp_to_kelvin(parsers.kelvin_to_ctemp(kelvin)) - kelvin) <= 13
        )


class TestSetpointRoundTrip:
    @given(half_steps=st.integers(min_value=10, max_value=70))
    def test_half_degree_setpoints_survive_the_status_text(
        self, half_steps: int
    ) -> None:
        setpoint = half_steps / 2
        assert (
            parsers.parse_setpoint_c(f"{{WEB_MSG_TRV_SETPOINT}} {setpoint}") == setpoint
        )
