"""The "no alarm code" repair issue (device-mapping 1.1, D-7)."""

import importlib.resources
import json

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.helpers import issue_registry as ir
from pytest_homeassistant.common import MockConfigEntry

from custom_components.lupus.code import hash_code
from lupus.testing import FakePanel

from .conftest import DOMAIN, PASSWORD, USERNAME
from .helpers import load, unload


def issue_id(entry: MockConfigEntry) -> str:
    return f"no_alarm_code_{entry.entry_id}"


def get_issue(hass: HomeAssistant, entry: MockConfigEntry) -> ir.IssueEntry | None:
    return ir.async_get(hass).async_get_issue(DOMAIN, issue_id(entry))


def lupus_issues(hass: HomeAssistant) -> list[ir.IssueEntry]:
    return [i for i in ir.async_get(hass).issues.values() if i.domain == DOMAIN]


async def test_issue_created_without_code(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry
) -> None:
    await load(hass, mock_config_entry)
    issue = get_issue(hass, mock_config_entry)
    assert issue is not None
    assert issue.severity is ir.IssueSeverity.WARNING
    assert issue.is_fixable is False
    assert issue.is_persistent is False
    assert issue.translation_key == "no_alarm_code"


async def test_no_issue_with_code(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry
) -> None:
    await load(hass, mock_config_entry, {"code": hash_code("1234")})
    assert get_issue(hass, mock_config_entry) is None


async def test_issue_deleted_when_code_is_set(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry
) -> None:
    await load(hass, mock_config_entry)
    assert get_issue(hass, mock_config_entry) is not None
    hass.config_entries.async_update_entry(
        mock_config_entry, options={"code": hash_code("1234")}
    )
    await hass.async_block_till_done(wait_background_tasks=True)
    assert get_issue(hass, mock_config_entry) is None


async def test_issue_comes_back_when_code_is_removed(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry
) -> None:
    await load(hass, mock_config_entry, {"code": hash_code("1234")})
    hass.config_entries.async_update_entry(mock_config_entry, options={})
    await hass.async_block_till_done(wait_background_tasks=True)
    assert get_issue(hass, mock_config_entry) is not None


async def test_issue_deleted_on_unload(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry
) -> None:
    await load(hass, mock_config_entry)
    await unload(hass, mock_config_entry)
    assert get_issue(hass, mock_config_entry) is None


async def test_issue_deleted_on_remove(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry
) -> None:
    await load(hass, mock_config_entry)
    await hass.config_entries.async_remove(mock_config_entry.entry_id)
    await hass.async_block_till_done()
    assert get_issue(hass, mock_config_entry) is None


async def test_reload_does_not_duplicate(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry
) -> None:
    await load(hass, mock_config_entry)
    await hass.config_entries.async_reload(mock_config_entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert [i.issue_id for i in lupus_issues(hass)] == [issue_id(mock_config_entry)]


async def test_one_issue_per_entry(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry, fake_panel: FakePanel
) -> None:
    second_panel = FakePanel(
        fixture="synthetic_xt2", username=USERNAME, password=PASSWORD
    )
    await second_panel.start()
    try:
        second = MockConfigEntry(
            domain=DOMAIN,
            entry_id="01LUPUSTESTENTRY00000000B",
            data={**mock_config_entry.data, "host": second_panel.host},
        )
        await load(hass, mock_config_entry)
        await load(hass, second)
        assert {i.issue_id for i in lupus_issues(hass)} == {
            issue_id(mock_config_entry),
            issue_id(second),
        }
    finally:
        await hass.config_entries.async_unload(second.entry_id)
        await hass.config_entries.async_unload(mock_config_entry.entry_id)
        await second_panel.stop()


@pytest.mark.parametrize("language", ["en", "de"])
@pytest.mark.parametrize("field", ["title", "description"])
def test_issue_texts_are_translated(language: str, field: str) -> None:
    folder = importlib.resources.files("custom_components.lupus") / "translations"
    texts = json.loads((folder / f"{language}.json").read_text())
    assert texts["issues"]["no_alarm_code"][field].strip()
