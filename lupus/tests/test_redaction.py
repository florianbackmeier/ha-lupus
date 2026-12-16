"""Redactor and find_leaks (testing-strategy §2, redaction.py docstrings)."""

from __future__ import annotations

import string
import urllib.parse

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from lupus.redaction import Redactor, find_leaks

CATEGORIES = {"ipv4", "ipv6", "mac", "email", "url-credentials", "phone", "secret"}


def _kv(key: str, value: str) -> str:
    return '{"' + key + '":"' + value + '"}'


PLACEHOLDER_CASES = [
    pytest.param((), _kv("name", "Living Room"), _kv("name", "Device 1"), id="name"),
    pytest.param((), _kv("sname", "Bob"), _kv("sname", "Device 1"), id="sname"),
    pytest.param((), _kv("Name", "Bob"), _kv("Name", "Device 1"), id="name-case"),
    pytest.param(
        (), _kv("name", 'A \\"quoted\\" one'), _kv("name", "Device 1"), id="name-escape"
    ),
    pytest.param(
        (), _kv("name", "Alice\tB\rC\x0cD"), _kv("name", "Device 1"), id="name-ctrl"
    ),
    *[
        pytest.param((), _kv(key, "value-123"), _kv(key, "redacted"), id=f"key-{key}")
        for key in (
            "pass",
            "password",
            "Password",
            "pwd",
            "token",
            "authToken",
            "secret",
            "user",
            "username",
            "AdminUser",
            "login",
            "smstext",
            "message",
        )
    ],
    *[
        pytest.param(
            (), _kv(key, "0171 1234567"), _kv(key, "+49000000001"), id=f"phone-{key}"
        )
        for key in ("phone", "mobile", "tel", "phone1", "Mobile_nr")
    ],
    pytest.param(
        (), "call +4915112345678 now", "call +49000000001 now", id="phone-in-text"
    ),
    pytest.param(
        (),
        _kv("url1", "rtsp://cam.local/live?x=1"),
        _kv("url1", "http://camera-1.invalid/stream"),
        id="url-key",
    ),
    pytest.param(
        (),
        _kv("ipcam_URL", "http://x/y"),
        _kv("ipcam_URL", "http://camera-1.invalid/stream"),
        id="url-key-case",
    ),
    *[
        pytest.param((), _kv(key, "AB-123"), _kv(key, "serial-1"), id=f"serial-{key}")
        for key in ("serial", "uid", "mac", "imei", "imsi", "iccid")
    ],
    pytest.param((), "host 192.168.1.20 ok", "host ip-1.invalid ok", id="ipv4"),
    pytest.param((), "addr 2001:db8::1 end", "addr ip6-1.invalid end", id="ipv6"),
    pytest.param((), "id AA-BB-CC-DD-EE-FF end", "id mac-1 end", id="mac-dash"),
    pytest.param((), "id aa:bb:cc:dd:ee:ff end", "id mac-1 end", id="mac-colon"),
    pytest.param((), "mail me@example.org now", "mail email-1 now", id="email"),
    pytest.param(
        (),
        "http://admin:hunter2@example.org/x",
        "http://example.org/x",
        id="url-credentials",
    ),
    pytest.param(
        ("tok-ABCDEF",),
        "x tok-ABCDEF y tok-ABCDEF",
        "x redacted y redacted",
        id="secret",
    ),
    pytest.param(
        ("hunter two!",),
        "pw=" + urllib.parse.quote("hunter two!", safe=""),
        "pw=redacted",
        id="secret-urlencoded",
    ),
    pytest.param(
        ("alpha", "beta-9"), "alpha/beta-9", "redacted/redacted", id="two-secrets"
    ),
]


@pytest.mark.parametrize(("secrets", "text", "expected"), PLACEHOLDER_CASES)
def test_placeholder_per_kind(
    secrets: tuple[str, ...], text: str, expected: str
) -> None:
    assert Redactor(secrets).redact(text) == expected


@pytest.mark.parametrize(("secrets", "text", "expected"), PLACEHOLDER_CASES)
def test_redacted_output_is_clean(
    secrets: tuple[str, ...], text: str, expected: str
) -> None:
    assert find_leaks(Redactor(secrets).redact(text), secrets) == []


def test_identifier_placeholder_and_replacement() -> None:
    redactor = Redactor()
    assert redactor.add_identifier("ABCD1234") == "dev-1"
    assert redactor.redact("id ABCD1234 and ABCD1234.txt") == "id dev-1 and dev-1.txt"


def test_identifiers_are_numbered_in_registration_order() -> None:
    redactor = Redactor()
    assert [redactor.add_identifier(x) for x in ("ZZZZ1", "AAAA2", "MMMM3")] == [
        "dev-1",
        "dev-2",
        "dev-3",
    ]


def test_registering_an_identifier_twice_returns_the_same_placeholder() -> None:
    redactor = Redactor()
    first = redactor.add_identifier("ABCD1234")
    redactor.add_identifier("OTHER999")
    assert redactor.add_identifier("ABCD1234") == first


def test_four_character_identifiers_are_replaced() -> None:
    redactor = Redactor()
    redactor.add_identifier("A1B2")
    assert redactor.redact('{"id":"A1B2","x":"A1B2"}') == '{"id":"dev-1","x":"dev-1"}'


def test_identifier_is_replaced_inside_a_larger_text() -> None:
    redactor = Redactor()
    redactor.add_identifier("S3R1AL77")
    assert redactor.redact("deviceEditGet__S3R1AL77.txt") == "deviceEditGet__dev-1.txt"


@pytest.mark.parametrize(
    ("first", "second", "template"),
    [
        pytest.param(_kv("name", "A"), _kv("name", "B"), "Device {n}", id="names"),
        pytest.param("10.0.0.1", "10.0.0.2", "ip-{n}.invalid", id="ipv4"),
        pytest.param("2001:db8::1", "2001:db8::2", "ip6-{n}.invalid", id="ipv6"),
        pytest.param("aa:bb:cc:dd:ee:01", "aa:bb:cc:dd:ee:02", "mac-{n}", id="mac"),
        pytest.param("a@example.org", "b@example.org", "email-{n}", id="email"),
        pytest.param("+4915100000001", "+4915100000002", "+4900000000{n}", id="phone"),
        pytest.param(
            _kv("url1", "http://a/x"),
            _kv("url1", "http://b/x"),
            "http://camera-{n}.invalid/stream",
            id="camera",
        ),
        pytest.param(
            _kv("serial", "S-1"), _kv("serial", "S-2"), "serial-{n}", id="serial"
        ),
    ],
)
def test_same_input_same_placeholder_different_input_different_placeholder(
    first: str, second: str, template: str
) -> None:
    redactor = Redactor()
    out_first = redactor.redact(first)
    out_second = redactor.redact(second)
    assert out_first != out_second
    assert redactor.redact(first) == out_first
    assert redactor.redact(second) == out_second
    assert redactor.redact(first + " " + second) == out_first + " " + out_second


@pytest.mark.parametrize(
    ("first", "second", "expected_first", "expected_second"),
    [
        pytest.param("10.0.0.1", "10.0.0.2", "ip-1.invalid", "ip-2.invalid", id="ipv4"),
        pytest.param(
            "a@example.org", "b@example.org", "email-1", "email-2", id="email"
        ),
        pytest.param(
            "+4915100000001",
            "+4915100000002",
            "+49000000001",
            "+49000000002",
            id="phone",
        ),
        pytest.param(
            _kv("name", "A"),
            _kv("name", "B"),
            _kv("name", "Device 1"),
            _kv("name", "Device 2"),
            id="name",
        ),
    ],
)
def test_counters_start_at_one_and_increase(
    first: str, second: str, expected_first: str, expected_second: str
) -> None:
    redactor = Redactor()
    assert redactor.redact(first) == expected_first
    assert redactor.redact(second) == expected_second


def test_counters_are_independent_per_kind() -> None:
    assert Redactor().redact("a@example.org at 10.0.0.1") == "email-1 at ip-1.invalid"


def test_each_redactor_numbers_on_its_own() -> None:
    assert Redactor().redact("10.0.0.9") == Redactor().redact("10.0.0.1")


def test_phone_counter_is_zero_padded_to_three_digits() -> None:
    redactor = Redactor()
    numbers = " ".join(f"+4915100000{i:03d}" for i in range(1, 13))
    out = redactor.redact(numbers)
    assert out.split()[-1] == "+49000000012"


def test_secrets_are_removed_everywhere_including_keys_values_and_urls() -> None:
    redactor = Redactor(["Zq81-pw"])
    text = '{"a":"Zq81-pw","b":"x Zq81-pw y","u":"http://h/?p=Zq81-pw"}'
    assert "Zq81-pw" not in redactor.redact(text)


@pytest.mark.parametrize(
    "text",
    [
        pytest.param('{"status":"{WEB_MSG_DC_CLOSE}"}', id="status"),
        pytest.param('{"rssi":"{WEB_MSG_RSSI}\t9"}', id="rssi-with-tab"),
        pytest.param(
            '{"source":"{WEB_MSG_DEVICE_AREA_ZONE}\t1\t1"}', id="source-two-tabs"
        ),
        pytest.param(
            '{"status":"{WEB_MSG_PSM_POWER} 0.0 {WEB_MSG_POWER_METER_ENERGY} 12.5"}',
            id="power-energy",
        ),
        pytest.param('{"msg":"{WEB_MSG_TRV_OFF}"}', id="msg-key"),
        pytest.param("{WEB_MSG_TS_DEGREE}\t-3.5", id="bare-token"),
    ],
)
def test_web_msg_tokens_are_untouched(text: str) -> None:
    assert Redactor().redact(text) == text


@pytest.mark.parametrize(
    "text",
    [
        pytest.param('{"bypass":0,"scond_bypass":0,"zone":3}', id="numbers-only"),
        pytest.param('{"area":1,"mode":0,"user":0}', id="numeric-under-sensitive-key"),
        pytest.param('{"updates":{"alarm_ex":0,"rssi":6}}', id="nested-numbers"),
        pytest.param("2026-12-15 10:00:00", id="timestamp"),
        pytest.param("version 1.2.3 build", id="version"),
        pytest.param("plain text without leaks", id="plain"),
        pytest.param("", id="empty"),
    ],
)
def test_text_without_leaks_is_unchanged(text: str) -> None:
    assert Redactor().redact(text) == text


@pytest.mark.parametrize(
    "text",
    [
        pytest.param('{"rssi":"{WEB_MSG_RSSI}\t9\r\n\x0c"}', id="web-msg-only"),
        pytest.param(
            '{"name":"x","rssi":"{WEB_MSG_RSSI}\t9\r\n\x0c"}', id="after-name"
        ),
    ],
)
def test_control_characters_survive_byte_for_byte(text: str) -> None:
    out = Redactor().redact(text)
    assert [out.count(c) for c in ("\t", "\r", "\n", "\x0c")] == [
        text.count(c) for c in ("\t", "\r", "\n", "\x0c")
    ]


def test_control_characters_outside_redacted_values_are_preserved_exactly() -> None:
    text = '{"name":"Kitchen","note":"a\tb\rc\x0cd"}\r\n'
    assert Redactor().redact(text) == '{"name":"Device 1","note":"a\tb\rc\x0cd"}\r\n'


def test_redaction_does_not_reserialise_the_json() -> None:
    text = '{ "name" :  "X" ,\n  "zone":1 }'
    assert Redactor().redact(text) == '{ "name" :  "Device 1" ,\n  "zone":1 }'


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        pytest.param("192.168.1.20", ["ipv4"], id="ipv4"),
        pytest.param("2001:db8::1", ["ipv6"], id="ipv6"),
        pytest.param("fe80::1ff:fe23:4567:890a", ["ipv6"], id="ipv6-link-local"),
        pytest.param("aa:bb:cc:dd:ee:ff", ["mac"], id="mac-colon"),
        pytest.param("AA-BB-CC-DD-EE-FF", ["mac"], id="mac-dash"),
        pytest.param("me@example.org", ["email"], id="email"),
        pytest.param("+4915112345678", ["phone"], id="phone"),
        pytest.param("+12345678", ["phone"], id="phone-8-digits"),
    ],
)
def test_find_leaks_reports_the_category(text: str, expected: list[str]) -> None:
    leaks = find_leaks("before " + text + " after")
    assert set(expected) <= set(leaks)


def test_find_leaks_reports_url_credentials() -> None:
    assert "url-credentials" in find_leaks("http://admin:hunter2@example.org/x")


def test_find_leaks_reports_secrets() -> None:
    assert find_leaks("x tok-ABCDEF y", ["tok-ABCDEF"]) == ["secret"]


def test_find_leaks_ignores_secrets_not_given() -> None:
    assert find_leaks("x tok-ABCDEF y") == []


@pytest.mark.parametrize(
    "text",
    [
        pytest.param("", id="empty"),
        pytest.param("2026-12-15 10:00:00", id="timestamp"),
        pytest.param("1.2.3", id="three-part-version"),
        pytest.param("0.0.0", id="zero-version"),
        pytest.param("{WEB_MSG_DC_CLOSE}\t{WEB_MSG_RSSI} 9", id="web-msg"),
        pytest.param("+49000000001", id="phone-placeholder"),
        pytest.param("+49000000123", id="phone-placeholder-3-digit"),
        pytest.param("+1234567", id="seven-digits-not-a-phone"),
        pytest.param("ip-1.invalid ip6-1.invalid mac-1 email-1", id="placeholders"),
        pytest.param("http://camera-1.invalid/stream", id="camera-placeholder"),
        pytest.param("http://example.org/x", id="url-without-credentials"),
        pytest.param("Device 1 redacted dev-1 serial-1", id="name-placeholders"),
        pytest.param('{"updates":{"alarm_ex":0,"rssi":6}}', id="json"),
    ],
)
def test_find_leaks_is_empty_for_clean_text(text: str) -> None:
    assert find_leaks(text) == []


@pytest.mark.parametrize(
    ("text", "secrets", "value"),
    [
        pytest.param("ip 192.168.1.20", (), "192.168.1.20", id="ipv4"),
        pytest.param("m me@example.org", (), "me@example.org", id="email"),
        pytest.param("p +4915112345678", (), "+4915112345678", id="phone"),
        pytest.param("x tok-ABCDEF", ("tok-ABCDEF",), "tok-ABCDEF", id="secret"),
    ],
)
def test_find_leaks_never_returns_the_value(
    text: str, secrets: tuple[str, ...], value: str
) -> None:
    leaks = find_leaks(text, secrets)
    assert leaks
    assert set(leaks) <= CATEGORIES
    assert all(value not in leak for leak in leaks)


def test_text_full_of_leaks_is_clean_after_redaction() -> None:
    text = "\n".join(
        [
            '{"name":"Living Room","phone":"0171 1234567","token":"abc"}',
            "host 192.168.1.20 and 10.0.0.1, v6 2001:db8::1",
            "mac aa:bb:cc:dd:ee:ff / AA-BB-CC-DD-EE-FF",
            "mail me@example.org, +4915112345678",
            "http://admin:hunter2@example.org/x",
            "tok-ABCDEF and tok%2DABCDEF",
            '{"url1":"rtsp://cam:pw@10.9.8.7/live","imei":"3548"}',
            "id ABCD1234",
        ]
    )
    redactor = Redactor(["tok-ABCDEF"])
    redactor.add_identifier("ABCD1234")
    assert find_leaks(text, ["tok-ABCDEF"]) != []
    assert find_leaks(redactor.redact(text), ["tok-ABCDEF"]) == []


LEAK_SNIPPETS = [
    "192.168.1.20",
    "10.0.0.1",
    "2001:db8::1",
    "aa:bb:cc:dd:ee:ff",
    "me@example.org",
    "+4915112345678",
    "http://admin:hunter2@example.org/x",
]
SAFE_ALPHABET = string.ascii_letters + " \t\r\n\x0c{}_,"


@settings(deadline=None)
@given(
    st.lists(
        st.one_of(
            st.text(alphabet=SAFE_ALPHABET, max_size=20),
            st.sampled_from(LEAK_SNIPPETS),
        ),
        max_size=8,
    )
)
def test_redact_is_idempotent_and_clean(parts: list[str]) -> None:
    redactor = Redactor()
    text = " ".join(parts)
    once = redactor.redact(text)
    assert redactor.redact(once) == once
    assert find_leaks(once) == []


@settings(deadline=None)
@given(st.text(alphabet=SAFE_ALPHABET))
def test_redact_never_changes_text_without_leaks(text: str) -> None:
    assert find_leaks(text) == []
    assert Redactor().redact(text) == text


@settings(deadline=None)
@given(
    st.lists(st.sampled_from(LEAK_SNIPPETS), min_size=1, max_size=5),
    st.text(alphabet=SAFE_ALPHABET, max_size=20),
)
def test_redact_is_deterministic_across_calls(snippets: list[str], filler: str) -> None:
    redactor = Redactor()
    text = filler.join(snippets)
    assert redactor.redact(text) == redactor.redact(text)


@pytest.mark.parametrize(
    "text",
    [
        pytest.param(_kv("name", "Living Room"), id="name"),
        pytest.param(_kv("name", "Device 1"), id="already-placeholder"),
        pytest.param('{"name":"A","sname":"B","pass":"x","phone":"0171"}', id="mixed"),
    ],
)
def test_redaction_is_idempotent_for_keyed_values(text: str) -> None:
    redactor = Redactor()
    once = redactor.redact(text)
    assert redactor.redact(once) == once
    assert Redactor().redact(once) == once


def test_device_placeholder_is_unchanged_by_a_new_redactor() -> None:
    assert Redactor().redact(_kv("name", "Device 1")) == _kv("name", "Device 1")


def test_add_secret_removes_it_from_now_on() -> None:
    redactor = Redactor()
    text = "token tok-LATE-77 end"
    assert redactor.redact(text) == text
    redactor.add_secret("tok-LATE-77")
    assert redactor.redact(text) == "token redacted end"


def test_add_secret_also_removes_the_urlencoded_form() -> None:
    redactor = Redactor()
    redactor.add_secret("late secret/1")
    assert redactor.redact("a=late%20secret%2F1") == "a=redacted"


def test_add_secret_ignores_the_empty_string() -> None:
    redactor = Redactor()
    redactor.add_secret("")
    assert redactor.redact("plain text") == "plain text"


def test_leaks_uses_the_redactors_own_secrets() -> None:
    redactor = Redactor(["tok-ABCDEF"])
    assert redactor.leaks("x tok-ABCDEF y") == ["secret"]


def test_leaks_includes_secrets_added_later() -> None:
    redactor = Redactor()
    assert redactor.leaks("x tok-LATE-77") == []
    redactor.add_secret("tok-LATE-77")
    assert redactor.leaks("x tok-LATE-77") == ["secret"]


def test_leaks_reports_pattern_categories_too() -> None:
    assert "ipv4" in Redactor().leaks("host 192.168.1.20")


def test_leaks_is_empty_after_redacting() -> None:
    redactor = Redactor(["tok-ABCDEF"])
    assert redactor.leaks(redactor.redact("x tok-ABCDEF 10.0.0.1")) == []


def test_zigbee_addresses_get_stable_placeholders_of_the_same_shape() -> None:
    redactor = Redactor()
    first = redactor.redact('{"id2":"dev-1 / ZM:00124b0000aaaa01"}')
    second = redactor.redact("ZM:847127fffe00bb02 ZM:00124b0000aaaa01")
    assert first == '{"id2":"dev-1 / ZM:ffffffffff000001"}'
    assert second == "ZM:ffffffffff000002 ZM:ffffffffff000001"


def test_redacting_a_zigbee_placeholder_again_changes_nothing() -> None:
    text = "ZM:ffffffffff000007"
    assert Redactor().redact(text) == text
    assert find_leaks(text) == []


def test_find_leaks_reports_a_zigbee_address() -> None:
    assert find_leaks("ZM:00124b0000aaaa01") == ["zigbee"]
