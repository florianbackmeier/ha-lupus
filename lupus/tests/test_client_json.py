"""clean_json_text and RawResponse (API reference §2, response cleanup)."""

from __future__ import annotations

import dataclasses

import pytest
from hypothesis import given
from hypothesis import strategies as st

from lupus import RawResponse, clean_json_text


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        pytest.param("a\tb", "a b", id="tab-becomes-space"),
        pytest.param("a\rb", "ab", id="cr-removed"),
        pytest.param("a\nb", "ab", id="lf-removed"),
        pytest.param("a\x0cb", "ab", id="ff-removed"),
        pytest.param("a\r\n\x0c\tb", "a b", id="mixed"),
        pytest.param('{"k":"v"}', '{"k":"v"}', id="clean-unchanged"),
        pytest.param("", "", id="empty"),
        pytest.param("ä\u00a0€", "ä\u00a0€", id="non-ascii-unchanged"),
    ],
)
def test_clean_json_text_table(raw: str, expected: str) -> None:
    assert clean_json_text(raw) == expected


@given(st.text())
def test_clean_json_text_removes_every_control_character(raw: str) -> None:
    cleaned = clean_json_text(raw)
    assert not set(cleaned) & {"\r", "\n", "\x0c", "\t"}


@given(st.text(alphabet=st.characters(blacklist_characters="\r\n\x0c\t")))
def test_clean_json_text_is_identity_without_control_characters(raw: str) -> None:
    assert clean_json_text(raw) == raw


@given(st.text())
def test_clean_json_text_is_idempotent(raw: str) -> None:
    assert clean_json_text(clean_json_text(raw)) == clean_json_text(raw)


@given(st.text())
def test_clean_json_text_length_never_grows_and_tabs_keep_their_slot(raw: str) -> None:
    removed = sum(raw.count(c) for c in "\r\n\x0c")
    assert len(clean_json_text(raw)) == len(raw) - removed


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        pytest.param(b"hello", "hello", id="ascii"),
        pytest.param("grüße €".encode(), "grüße €", id="utf8"),
        pytest.param(b"a\xffb", "a�b", id="invalid-byte-replaced"),
        pytest.param(b"", "", id="empty"),
        pytest.param(b"a\tb\rc\x0cd", "a\tb\rc\x0cd", id="control-chars-kept"),
    ],
)
def test_raw_response_text(body: bytes, expected: str) -> None:
    assert RawResponse(status=200, body=body).text == expected


def test_raw_response_is_frozen_and_comparable() -> None:
    response = RawResponse(status=200, body=b"x")
    assert response == RawResponse(status=200, body=b"x")
    with pytest.raises(dataclasses.FrozenInstanceError):
        response.status = 500  # type: ignore[misc]
