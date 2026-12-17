"""Shared fixtures for the integration tests.

Harness spike findings (Phase 0; copy into docs/testing-strategy.md section 3)
================================================================================

Verified by running a plain ``aiohttp`` ``web.TCPSite`` on ``127.0.0.1:0`` next to the
``hass`` fixture of ``pytest-homeassistant==2026.12.2`` (Python 3.14):

* A **real localhost server works** inside the HA harness; no in-process transport is
  needed and FakePanel's public API stays unchanged.
* ``pytest-homeassistant`` calls ``pytest_socket.disable_socket(allow_unix_socket=True)``
  for every test, so creating a TCP socket raises ``SocketBlockedError`` (the test
  fails, and ``UserWarning: A test tried to use socket.socket`` is emitted). The
  **``socket_enabled`` fixture is required** by every test that starts FakePanel or lets
  the library talk to it. It is requested here by the ``fake_panel`` fixture, so tests
  that use FakePanel need nothing extra. ``socket_enabled`` re-allows sockets for that
  test only; ``allow_hosts`` is not needed because only ``127.0.0.1`` is ever used.
* ``async_get_clientsession(hass, ...)`` works against the localhost server unchanged
  (the same session the integration will use), and the probe left no lingering tasks or
  timers: ``expected_lingering_tasks`` / ``expected_lingering_timers`` were NOT needed for
  a plain request round trip.
* ``enable_custom_integrations`` is required for ``custom_components/lupus`` to be found;
  it is requested by the autouse fixture below.
* FakePanel must be stopped in fixture teardown (``await panel.stop()``) before the
  ``hass`` fixture tears down; the async generator fixture below does this.
* Setup-retry (``SETUP_RETRY``) entries schedule a retry timer. HA cancels it on unload;
  tests that end in ``SETUP_RETRY`` unload the entry explicitly, so no lingering timer
  has to be tolerated (VERIFY once the integration exists; if the harness still reports
  one, prefer unloading over ``expected_lingering_timers``).

Status when this file was written: ``LupusClient`` and ``FakePanel`` were still
``NotImplementedError`` stubs, so only the probe (not the Lupus setup path) could be run.
"""

import socket
from collections.abc import AsyncGenerator, Generator
from unittest.mock import AsyncMock, patch

import pytest
from pytest_homeassistant.common import MockConfigEntry

from lupus.testing import FakePanel

# Literal on purpose: the conftest must import even while custom_components/lupus/const.py
# does not exist, so that harness sanity tests stay runnable.
DOMAIN = "lupus"
USERNAME = "user"
PASSWORD = "pass"
WRONG_PASSWORD = "not-the-password"


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations: None) -> None:
    """Make custom_components/lupus discoverable in every test."""


@pytest.fixture
def panel_fixture() -> str:
    """Name of the fixture folder FakePanel starts with; override per module or test."""
    return "synthetic_xt2"


@pytest.fixture
async def fake_panel(
    socket_enabled: None, panel_fixture: str
) -> AsyncGenerator[FakePanel]:
    """A started FakePanel on a free localhost port, stopped on teardown."""
    panel = FakePanel(fixture=panel_fixture, username=USERNAME, password=PASSWORD)
    await panel.start()
    yield panel
    await panel.stop()


@pytest.fixture
def closed_port_host(socket_enabled: None) -> str:
    """``127.0.0.1:<port>`` where nothing listens."""
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    return f"127.0.0.1:{port}"


def entry_data(host: str, password: str = PASSWORD) -> dict[str, str | bool]:
    """Config entry data / config flow input for a plain-HTTP panel."""
    return {
        "host": host,
        "username": USERNAME,
        "password": password,
        "ssl": False,
        "verify_ssl": False,
        "model": "XT2 Plus",
    }


@pytest.fixture
def user_input(fake_panel: FakePanel) -> dict[str, str | bool]:
    """Valid config flow input for ``fake_panel``."""
    return entry_data(fake_panel.host)


@pytest.fixture
def mock_config_entry(fake_panel: FakePanel) -> MockConfigEntry:
    """A config entry for ``fake_panel`` (not yet added to hass)."""
    return MockConfigEntry(
        domain=DOMAIN,
        title="Lupus Electronics",
        # Fixed so that registry snapshots (identifiers, unique ids) are stable.
        entry_id="01LUPUSTESTENTRY00000000A",
        data=entry_data(fake_panel.host),
    )


@pytest.fixture
def mock_setup_entry() -> Generator[AsyncMock]:
    """Skip the real setup after a config flow created an entry."""
    with patch("custom_components.lupus.async_setup_entry", return_value=True) as mock:
        yield mock
