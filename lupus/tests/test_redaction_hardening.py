"""Redactor hardening: learned values, IPv4/phone forms, key families, idempotence."""

from __future__ import annotations

import pytest

from lupus.redaction import Redactor, find_leaks


def _kv(key: str, value: str) -> str:
    return '{"' + key + '":"' + value + '"}'


@pytest.mark.parametrize(
    ("learned", "free_text", "expected"),
    [
        pytest.param(
            _kv("name", "Max Mustermann"),
            _kv("msg", "Max Mustermann opened"),
            _kv("msg", "Device 1 opened"),
            id="name",
        ),
        pytest.param(
            _kv("sname", "Garage Door"),
            "log: Garage Door tamper",
            "log: Device 1 tamper",
            id="sname",
        ),
        pytest.param(
            _kv("serial", "AB-12345"),
            "unit AB-12345 ok",
            "unit serial-1 ok",
            id="serial",
        ),
        pytest.param(
            _kv("phone", "12345678"),
            "ref 12345678 end",
            "ref +49000000001 end",
            id="phone",
        ),
        pytest.param(
            _kv("url1", "rtsp://cam.local/live"),
            "see rtsp://cam.local/live now",
            "see http://camera-1.invalid/stream now",
            id="url",
        ),
    ],
)
def test_values_learned_by_key_are_replaced_in_free_text(
    learned: str, free_text: str, expected: str
) -> None:
    redactor = Redactor()
    redactor.redact(learned)
    assert redactor.redact(free_text) == expected


def test_free_text_seen_before_the_key_is_replaced_on_a_second_pass() -> None:
    redactor = Redactor()
    first = _kv("msg", "Max Mustermann opened")
    redactor.redact(first)
    redactor.redact(_kv("name", "Max Mustermann"))
    assert redactor.redact(first) == _kv("msg", "Device 1 opened")


def test_short_values_are_not_learned() -> None:
    redactor = Redactor()
    redactor.redact(_kv("name", "Max"))
    assert redactor.redact("Max is here") == "Max is here"


def test_leaks_reports_known_values_still_present() -> None:
    redactor = Redactor()
    redactor.redact(_kv("name", "Max Mustermann"))
    assert redactor.leaks("someone: Max Mustermann") == ["known-value"]


def test_leaks_is_clean_after_redacting_known_values() -> None:
    redactor = Redactor()
    redactor.redact(_kv("name", "Max Mustermann"))
    assert redactor.leaks(redactor.redact("someone: Max Mustermann")) == []


def test_a_value_equal_to_its_own_placeholder_is_not_a_known_value_leak() -> None:
    redactor = Redactor()
    redactor.redact(_kv("name", "Device 1"))
    assert redactor.leaks("Device 1") == []


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        pytest.param("see 192.168.1.20.", "see ip-1.invalid.", id="trailing-full-stop"),
        pytest.param("192.168.001.020", "ip-1.invalid", id="zero-padded"),
        pytest.param("at 10.0.0.1, ok", "at ip-1.invalid, ok", id="comma"),
        pytest.param("1.2.3", "1.2.3", id="version-untouched"),
        pytest.param("at 12:34:56 ok", "at 12:34:56 ok", id="time-untouched"),
    ],
)
def test_ipv4_forms(text: str, expected: str) -> None:
    assert Redactor().redact(text) == expected


@pytest.mark.parametrize(
    "text",
    [
        pytest.param("see 192.168.1.20.", id="trailing-full-stop"),
        pytest.param("192.168.001.020", id="zero-padded"),
    ],
)
def test_ipv4_forms_are_flagged(text: str) -> None:
    assert "ipv4" in find_leaks(text)


@pytest.mark.parametrize("text", ["1.2.3", "12:34:56", "v1.2.3."])
def test_non_ip_text_is_not_flagged(text: str) -> None:
    assert find_leaks(text) == []


PHONES = [
    pytest.param("+49 171 2345678", id="international-spaces"),
    pytest.param("0049171234567", id="double-zero"),
    pytest.param("0171 2345678", id="national-space"),
    pytest.param("0171/2345678", id="national-slash"),
    pytest.param("+4915112345678", id="compact"),
]


@pytest.mark.parametrize("phone", PHONES)
def test_phone_forms_are_redacted(phone: str) -> None:
    assert Redactor().redact(f"call {phone} now") == "call +49000000001 now"


@pytest.mark.parametrize("phone", PHONES)
def test_phone_forms_are_flagged(phone: str) -> None:
    assert "phone" in find_leaks(f"call {phone} now")


@pytest.mark.parametrize(
    "text",
    [
        pytest.param("+49000000001", id="single"),
        pytest.param("+49000000001+49000000002", id="concatenated"),
        pytest.param("+49000000001 and +49000000123", id="two"),
    ],
)
def test_phone_placeholders_are_never_leaks(text: str) -> None:
    assert find_leaks(text) == []


@pytest.mark.parametrize(
    "key",
    [
        "pin",
        "puk",
        "code",
        "key",
        "auth",
        "cred",
        "ssid",
        "wifi",
        "apn",
        "account",
        "ddns",
        "domain",
        "dns",
        "server",
        "mail",
        "host",
        "alarm_code",
        "WifiSSID",
        "dns1",
        "smtp_server",
        "hostname",
    ],
)
def test_secret_key_families(key: str) -> None:
    assert Redactor().redact(_kv(key, "value-1234")) == _kv(key, "redacted")


@pytest.mark.parametrize(
    "key", ["number", "sms", "contact", "receiver", "sms_number", "Contact1"]
)
def test_phone_key_families(key: str) -> None:
    assert Redactor().redact(_kv(key, "0171 55")) == _kv(key, "+49000000001")


@pytest.mark.parametrize("key", ["addr", "hwaddr", "wlan_hwaddr"])
def test_serial_key_families(key: str) -> None:
    assert Redactor().redact(_kv(key, "AB-9")) == _kv(key, "serial-1")


@pytest.mark.parametrize(
    "key", ["name", "sname", "name1", "name12", "sname2", "zone_name", "area_name"]
)
def test_name_key_patterns(key: str) -> None:
    assert Redactor().redact(_kv(key, "Living")) == _kv(key, "Device 1")


@pytest.mark.parametrize(
    "key", ["mode_name_1", "mode_name_12", "type_name_x", "rename", "nickname_x"]
)
def test_other_keys_with_name_in_them_are_not_names(key: str) -> None:
    assert Redactor().redact(_kv(key, "Home")) == _kv(key, "Home")


@pytest.mark.parametrize(
    "text",
    [
        pytest.param("see 192.168.1.20.", id="ip-full-stop"),
        pytest.param("192.168.001.020", id="ip-padded"),
        pytest.param("a 0171/2345678 b +49 171 2345678 c", id="phones"),
        pytest.param(_kv("pin", "1234"), id="pin"),
        pytest.param(_kv("hostname", "panel.local"), id="host"),
        pytest.param(_kv("number", "0171 5555"), id="number"),
        pytest.param(_kv("hwaddr", "AB-9"), id="hwaddr"),
        pytest.param(_kv("name1", "Living"), id="name1"),
        pytest.param(_kv("zone_name", "Hall"), id="zone-name"),
        pytest.param(_kv("mode_name_1", "Home"), id="mode-name"),
    ],
)
def test_redaction_is_idempotent(text: str) -> None:
    redactor = Redactor()
    once = redactor.redact(text)
    assert redactor.redact(once) == once
    assert Redactor().redact(once) == once
    assert find_leaks(once) == []


def test_two_passes_are_stable_for_values_learned_in_the_same_text() -> None:
    redactor = Redactor()
    text = '{"name":"Max Mustermann","msg":"Max Mustermann in"}'
    second = redactor.redact(redactor.redact(text))
    assert second == '{"name":"Device 1","msg":"Device 1 in"}'
    assert redactor.redact(second) == second


def test_identifiers_shorter_than_four_characters_are_registered_but_not_replaced() -> (
    None
):
    redactor = Redactor()
    assert redactor.add_identifier("ab1") == "dev-1"
    assert redactor.redact("ab1 and ab1") == "ab1 and ab1"
