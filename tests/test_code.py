"""The HA-side alarm code helpers (D-7)."""

import pytest

from custom_components.lupus.code import hash_code, verify_code


@pytest.mark.parametrize("code", ["1234", "00000000", "9876"])
def test_correct_code_verifies(code: str) -> None:
    assert verify_code(code, hash_code(code)) is True


@pytest.mark.parametrize(
    "attempt",
    [
        pytest.param("1235", id="wrong"),
        pytest.param("", id="empty"),
        pytest.param("12345", id="longer"),
        pytest.param(None, id="none"),
    ],
)
def test_wrong_or_missing_code_fails(attempt: str | None) -> None:
    assert verify_code(attempt, hash_code("1234")) is False


def test_hashes_of_the_same_code_differ() -> None:
    first, second = hash_code("1234"), hash_code("1234")

    assert first != second
    assert verify_code("1234", first)
    assert verify_code("1234", second)


def test_stored_string_does_not_contain_the_code() -> None:
    # Letters cannot occur in a hex salt or digest, so a match would be a real leak.
    code = "plain-secret"
    stored = hash_code(code)

    assert "$" in stored
    assert code not in stored


@pytest.mark.parametrize(
    "stored",
    [
        pytest.param("", id="empty"),
        pytest.param("nodollar", id="no-separator"),
        pytest.param("1234", id="plain-code"),
    ],
)
@pytest.mark.parametrize("attempt", ["1234", None])
def test_malformed_stored_value_returns_false(stored: str, attempt: str | None) -> None:
    assert verify_code(attempt, stored) is False
