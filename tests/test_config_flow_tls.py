"""Config flow and setup with a pinned certificate (trust on first use)."""

import importlib.resources
import json
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant.common import MockConfigEntry

from custom_components.lupus.const import CONF_CERTIFICATE
from lupus import (
    LupusAuthenticationError,
    LupusClient,
    LupusConnectionError,
    certificate_sha256,
)
from lupus.testing import FakePanel

from .conftest import DOMAIN, PASSWORD, entry_data
from .helpers import load, unload
from .helpers_tls import OLD_PEM, PEM
from .test_config_flow import (
    FIXTURE_DEVICE_IDS,
    TITLE,
    reachable_get_json,
    start_flow,
)

FETCH = "custom_components.lupus.config_flow.async_fetch_certificate"
HOST = "panel.example:8443"


def tls_input(*, ssl: bool = True, verify_ssl: bool = False) -> dict[str, Any]:
    return entry_data(HOST) | {"ssl": ssl, "verify_ssl": verify_ssl}


class Flow:
    """Patches around one flow step: a mocked client and a mocked certificate fetch."""

    def __init__(self, fetch: AsyncMock) -> None:
        self.fetch = fetch
        self.client_cls = MagicMock()
        self.client_cls.return_value.get_json = AsyncMock(
            side_effect=reachable_get_json
        )
        self.client_cls.return_value.logout = AsyncMock()

    def __enter__(self) -> Flow:
        self._patches = [
            patch(FETCH, self.fetch),
            patch("custom_components.lupus.config_flow.LupusClient", self.client_cls),
            patch("custom_components.lupus.config_flow.async_get_clientsession"),
        ]
        for p in self._patches:
            p.start()
        return self

    def __exit__(self, *exc: object) -> None:
        for p in self._patches:
            p.stop()

    @property
    def pins_used(self) -> list[Any]:
        return [
            c.kwargs.get("pinned_certificate") for c in self.client_cls.call_args_list
        ]


def fetching(pem: str = PEM) -> AsyncMock:
    return AsyncMock(return_value=pem)


@pytest.mark.usefixtures("mock_setup_entry")
async def test_user_step_with_ssl_and_no_verification_fetches_and_stores_the_pin(
    hass: HomeAssistant,
) -> None:
    flow_id = await start_flow(hass)
    user = tls_input()

    with Flow(fetching()) as flow:
        result = await hass.config_entries.flow.async_configure(flow_id, user)

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == user | {
        "device_ids": FIXTURE_DEVICE_IDS,
        CONF_CERTIFICATE: PEM,
    }
    flow.fetch.assert_awaited_once()
    assert flow.fetch.await_args_list[0].args[0] == HOST
    assert flow.pins_used == [PEM]


@pytest.mark.parametrize(
    "user",
    [
        pytest.param(tls_input(verify_ssl=True), id="ssl-with-verification"),
        pytest.param(tls_input(ssl=False), id="plain-http"),
        pytest.param(tls_input(ssl=False, verify_ssl=True), id="plain-http-verify"),
    ],
)
@pytest.mark.usefixtures("mock_setup_entry")
async def test_user_step_without_an_unverified_tls_connection_does_not_pin(
    hass: HomeAssistant, user: dict[str, Any]
) -> None:
    flow_id = await start_flow(hass)

    with Flow(fetching()) as flow:
        result = await hass.config_entries.flow.async_configure(flow_id, user)

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert CONF_CERTIFICATE not in result["data"]
    flow.fetch.assert_not_awaited()
    assert flow.pins_used == [None]


async def test_a_failing_fetch_is_cannot_connect_and_the_form_recovers(
    hass: HomeAssistant,
) -> None:
    flow_id = await start_flow(hass)

    with Flow(AsyncMock(side_effect=LupusConnectionError("no tls"))):
        result = await hass.config_entries.flow.async_configure(flow_id, tls_input())

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "cannot_connect"}


def pinned_entry(certificate: str | None = OLD_PEM, **data: Any) -> MockConfigEntry:
    stored = {} if certificate is None else {CONF_CERTIFICATE: certificate}
    return MockConfigEntry(
        domain=DOMAIN,
        title=TITLE,
        data=tls_input() | {"device_ids": FIXTURE_DEVICE_IDS} | stored | data,
    )


async def test_reconfigure_with_the_pinned_certificate_probes_and_updates(
    hass: HomeAssistant, mock_setup_entry: AsyncMock
) -> None:
    """The panel shows the stored certificate: no confirmation, as before."""
    entry = pinned_entry(OLD_PEM)
    entry.add_to_hass(hass)
    result = await entry.start_reconfigure_flow(hass)

    with Flow(fetching(OLD_PEM)) as flow:
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], tls_input()
        )

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    assert entry.data[CONF_CERTIFICATE] == OLD_PEM
    assert set(flow.pins_used) == {OLD_PEM}
    assert len(mock_setup_entry.mock_calls) == 1


async def test_reconfigure_with_another_certificate_asks_before_sending_anything(
    hass: HomeAssistant,
) -> None:
    entry = pinned_entry(OLD_PEM)
    entry.add_to_hass(hass)
    result = await entry.start_reconfigure_flow(hass)

    with Flow(fetching(PEM)) as flow:
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], tls_input()
        )

    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "confirm_certificate"
    assert result["description_placeholders"] == {
        "old": certificate_sha256(OLD_PEM),
        "new": certificate_sha256(PEM),
    }
    flow.fetch.assert_awaited_once()
    flow.client_cls.assert_not_called()
    assert entry.data[CONF_CERTIFICATE] == OLD_PEM


async def test_confirming_the_new_certificate_probes_with_it_and_stores_it(
    hass: HomeAssistant, mock_setup_entry: AsyncMock
) -> None:
    entry = pinned_entry(OLD_PEM)
    entry.add_to_hass(hass)
    result = await entry.start_reconfigure_flow(hass)

    with Flow(fetching(PEM)) as flow:
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], tls_input()
        )
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {})

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    assert flow.pins_used == [PEM]
    assert entry.data[CONF_CERTIFICATE] == PEM
    assert len(mock_setup_entry.mock_calls) == 1


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        pytest.param(LupusConnectionError("x"), "cannot_connect", id="connection"),
        pytest.param(LupusAuthenticationError("x"), "invalid_auth", id="auth"),
    ],
)
async def test_probe_errors_on_the_confirmation_step_show_on_its_form(
    hass: HomeAssistant, error: Exception, expected: str
) -> None:
    entry = pinned_entry(OLD_PEM)
    entry.add_to_hass(hass)
    result = await entry.start_reconfigure_flow(hass)

    with Flow(fetching(PEM)) as flow:
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], tls_input()
        )
        flow.client_cls.return_value.get_json = AsyncMock(side_effect=error)
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {})

    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "confirm_certificate"
    assert result["errors"] == {"base": expected}
    assert entry.data[CONF_CERTIFICATE] == OLD_PEM


async def test_a_different_panel_behind_the_new_certificate_aborts(
    hass: HomeAssistant,
) -> None:
    entry = pinned_entry(OLD_PEM, device_ids=["somebody-else"])
    entry.add_to_hass(hass)
    result = await entry.start_reconfigure_flow(hass)

    with Flow(fetching(PEM)):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], tls_input()
        )
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {})

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "wrong_panel"
    assert entry.data[CONF_CERTIFICATE] == OLD_PEM


async def test_reconfigure_without_a_stored_certificate_pins_at_first_use(
    hass: HomeAssistant, mock_setup_entry: AsyncMock
) -> None:
    entry = pinned_entry(None)
    entry.add_to_hass(hass)
    result = await entry.start_reconfigure_flow(hass)

    with Flow(fetching(PEM)) as flow:
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], tls_input()
        )

    assert result["reason"] == "reconfigure_successful"
    flow.fetch.assert_awaited_once()
    assert entry.data[CONF_CERTIFICATE] == PEM


@pytest.mark.parametrize(
    "new",
    [
        pytest.param(tls_input(verify_ssl=True), id="verification-on"),
        pytest.param(tls_input(ssl=False), id="plain-http"),
    ],
)
async def test_reconfigure_without_an_unverified_tls_connection_does_not_pre_fetch(
    hass: HomeAssistant, mock_setup_entry: AsyncMock, new: dict[str, Any]
) -> None:
    entry = pinned_entry(OLD_PEM)
    entry.add_to_hass(hass)
    result = await entry.start_reconfigure_flow(hass)

    with Flow(fetching(PEM)) as flow:
        result = await hass.config_entries.flow.async_configure(result["flow_id"], new)

    assert result["reason"] == "reconfigure_successful"
    flow.fetch.assert_not_awaited()
    assert entry.data[CONF_CERTIFICATE] is None


@pytest.mark.parametrize("language", ["en", "de"])
def test_the_confirmation_step_is_translated_with_both_fingerprints(
    language: str,
) -> None:
    folder = importlib.resources.files("custom_components.lupus") / "translations"
    step = json.loads((folder / f"{language}.json").read_text())["config"]["step"][
        "confirm_certificate"
    ]

    assert step["title"].strip()
    assert "{old}" in step["description"]
    assert "{new}" in step["description"]


async def test_reconfigure_to_verified_tls_clears_the_pin(
    hass: HomeAssistant, mock_setup_entry: AsyncMock
) -> None:
    entry = MockConfigEntry(
        domain=DOMAIN,
        title=TITLE,
        data=tls_input()
        | {"device_ids": FIXTURE_DEVICE_IDS, CONF_CERTIFICATE: OLD_PEM},
    )
    entry.add_to_hass(hass)
    result = await entry.start_reconfigure_flow(hass)

    with Flow(fetching()) as flow:
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], tls_input(verify_ssl=True)
        )

    assert result["reason"] == "reconfigure_successful"
    assert entry.data[CONF_CERTIFICATE] is None
    assert entry.data["verify_ssl"] is True
    flow.fetch.assert_not_awaited()


async def test_reconfigure_with_a_failing_fetch_keeps_the_old_pin(
    hass: HomeAssistant,
) -> None:
    entry = MockConfigEntry(
        domain=DOMAIN,
        title=TITLE,
        data=tls_input()
        | {"device_ids": FIXTURE_DEVICE_IDS, CONF_CERTIFICATE: OLD_PEM},
    )
    entry.add_to_hass(hass)
    result = await entry.start_reconfigure_flow(hass)

    with Flow(AsyncMock(side_effect=LupusConnectionError("gone"))):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], tls_input()
        )

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "cannot_connect"}
    assert entry.data[CONF_CERTIFICATE] == OLD_PEM


async def test_reauth_uses_the_stored_pin_and_does_not_fetch(
    hass: HomeAssistant, mock_setup_entry: AsyncMock
) -> None:
    entry = MockConfigEntry(
        domain=DOMAIN,
        title=TITLE,
        data=tls_input()
        | {
            "password": "stale",
            "device_ids": FIXTURE_DEVICE_IDS,
            CONF_CERTIFICATE: OLD_PEM,
        },
    )
    entry.add_to_hass(hass)
    result = await entry.start_reauth_flow(hass)

    with Flow(fetching()) as flow:
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"password": PASSWORD}
        )

    assert result["reason"] == "reauth_successful"
    flow.fetch.assert_not_awaited()
    assert flow.pins_used == [OLD_PEM]
    assert entry.data[CONF_CERTIFICATE] == OLD_PEM
    assert entry.data["password"] == PASSWORD


async def test_reauth_without_a_stored_pin_fetches_one(
    hass: HomeAssistant, mock_setup_entry: AsyncMock
) -> None:
    entry = MockConfigEntry(
        domain=DOMAIN,
        title=TITLE,
        data=tls_input() | {"password": "stale", "device_ids": FIXTURE_DEVICE_IDS},
    )
    entry.add_to_hass(hass)
    result = await entry.start_reauth_flow(hass)

    with Flow(fetching()) as flow:
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"password": PASSWORD}
        )

    assert result["reason"] == "reauth_successful"
    flow.fetch.assert_awaited_once()
    assert flow.pins_used == [PEM]
    assert entry.data[CONF_CERTIFICATE] == PEM


@pytest.mark.parametrize(
    ("verify_ssl", "expected"),
    [
        pytest.param(False, OLD_PEM, id="unverified-uses-the-pin"),
        pytest.param(True, None, id="verified-ignores-the-pin"),
    ],
)
async def test_setup_passes_the_stored_pin_only_when_verification_is_off(
    hass: HomeAssistant,
    fake_panel: FakePanel,
    mock_config_entry: MockConfigEntry,
    verify_ssl: bool,
    expected: str | None,
) -> None:
    entry = MockConfigEntry(
        domain=DOMAIN,
        entry_id=mock_config_entry.entry_id,
        data=mock_config_entry.data
        | {"verify_ssl": verify_ssl, CONF_CERTIFICATE: OLD_PEM},
    )

    with patch("custom_components.lupus.LupusClient", wraps=LupusClient) as client_cls:
        await load(hass, entry)

    assert entry.state is ConfigEntryState.LOADED
    assert client_cls.call_args.kwargs.get("pinned_certificate") == expected
    await unload(hass, entry)
