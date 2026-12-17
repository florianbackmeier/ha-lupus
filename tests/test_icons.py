"""icons.json, brand images and manifest keys."""

import importlib.resources
import json
import struct
from typing import Any

import pytest
from homeassistant.core import HomeAssistant
from pytest_homeassistant.common import MockConfigEntry

from .helpers import FULL, load, translation_keys

PACKAGE = importlib.resources.files("custom_components.lupus")
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
ICON_DOMAINS = ("sensor", "event", "alarm_control_panel", "binary_sensor")
BRAND_FILES = [
    "icon.png",
    "icon@2x.png",
    "dark_icon.png",
    "dark_icon@2x.png",
    "logo.png",
    "logo@2x.png",
    "dark_logo.png",
    "dark_logo@2x.png",
]
MANIFEST_KEYS = [
    "domain",
    "name",
    "codeowners",
    "config_flow",
    "documentation",
    "integration_type",
    "iot_class",
    "issue_tracker",
    "loggers",
    "requirements",
    "version",
]


@pytest.fixture
def panel_fixture() -> str:
    return FULL


def icons() -> dict[str, Any]:
    document: dict[str, Any] = json.loads((PACKAGE / "icons.json").read_text())
    return document


def strings(node: Any) -> list[str]:
    values = node.values() if isinstance(node, dict) else node
    return [
        leaf
        for child in values
        for leaf in (strings(child) if isinstance(child, (dict, list)) else [child])
    ]


def test_icons_file_has_sections() -> None:
    document = icons()
    assert {"entity", "services"} <= set(document)


def test_every_icon_is_mdi() -> None:
    found = strings(icons())
    assert found
    assert all(isinstance(i, str) and i.startswith("mdi:") for i in found)


@pytest.mark.parametrize(
    ("path", "icon"),
    [
        pytest.param(
            ("services", "send_sms", "service"), "mdi:message-text", id="send_sms"
        ),
        pytest.param(
            ("entity", "sensor", "signal_strength", "default"),
            "mdi:signal",
            id="signal_strength",
        ),
        pytest.param(
            ("entity", "event", "panel_log", "default"),
            "mdi:text-box-outline",
            id="panel_log",
        ),
    ],
)
def test_required_icons(path: tuple[str, ...], icon: str) -> None:
    node: Any = icons()
    for part in path:
        node = node[part]
    assert node == icon


@pytest.mark.parametrize("domain", ICON_DOMAINS)
def test_icon_keys_have_translated_names(domain: str) -> None:
    names = json.loads((PACKAGE / "translations" / "en.json").read_text())["entity"]
    mentioned = set(icons()["entity"].get(domain, {}))
    assert mentioned <= set(names.get(domain, {}))


@pytest.mark.parametrize(
    ("domain", "key"),
    [
        pytest.param("sensor", "signal_strength", id="signal_strength"),
        pytest.param("event", "panel_log", id="panel_log"),
    ],
)
async def test_required_icon_keys_are_registered(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry, domain: str, key: str
) -> None:
    await load(hass, mock_config_entry)
    assert key in translation_keys(hass, mock_config_entry, domain)
    assert key in icons()["entity"][domain]


@pytest.mark.parametrize("name", BRAND_FILES)
def test_brand_images_are_png(name: str) -> None:
    data = (PACKAGE / "brand" / name).read_bytes()
    assert data.startswith(PNG_SIGNATURE)
    assert len(data) > len(PNG_SIGNATURE)


@pytest.mark.parametrize(
    ("name", "size"),
    [
        pytest.param("icon.png", (256, 256), id="icon"),
        pytest.param("icon@2x.png", (512, 512), id="icon2x"),
        pytest.param("dark_icon.png", (256, 256), id="dark_icon"),
        pytest.param("dark_icon@2x.png", (512, 512), id="dark_icon2x"),
    ],
)
def test_icons_are_square(name: str, size: tuple[int, int]) -> None:
    data = (PACKAGE / "brand" / name).read_bytes()
    # PNG IHDR: width and height are the first two big-endian words after the tag.
    assert struct.unpack(">II", data[16:24]) == size


@pytest.mark.parametrize("prefix", ["", "dark_"])
def test_logo_2x_is_twice_the_size(prefix: str) -> None:
    def dimensions(name: str) -> tuple[int, int]:
        data = (PACKAGE / "brand" / f"{prefix}{name}").read_bytes()
        return struct.unpack(">II", data[16:24])

    width, height = dimensions("logo.png")
    assert 128 <= height <= 256
    assert dimensions("logo@2x.png") == (width * 2, height * 2)


def test_manifest_keys() -> None:
    manifest = json.loads((PACKAGE / "manifest.json").read_text())
    assert set(MANIFEST_KEYS) <= set(manifest)
    assert manifest["iot_class"] == "local_polling"
    assert manifest["name"] == "Lupus Electronics"


@pytest.mark.parametrize("key", ["area_1", "area_2"])
@pytest.mark.parametrize("field", ["default", "state"])
def test_alarm_panels_keep_the_home_assistant_default_icons(
    key: str, field: str
) -> None:
    """A fixed icon would override the per-state icons core ships for every state."""
    node = icons()["entity"].get("alarm_control_panel", {}).get(key, {})

    assert field not in node
