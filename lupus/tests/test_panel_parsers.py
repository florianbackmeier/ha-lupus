"""``parse_cameras`` and ``parse_system_info`` (API reference §3, §9) and the Camera model."""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import FrozenInstanceError
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from lupus import clean_json_text
from lupus.models import Camera
from lupus.parsers import parse_cameras, parse_system_info
from lupus.testing.fake_panel import FIXTURES_DIR

SECRET_URL = "http://user:hunter2@camera-1.invalid/stream"

GARBAGE = [
    pytest.param(None, id="none"),
    pytest.param([], id="list"),
    pytest.param("text", id="string"),
    pytest.param(5, id="int"),
    pytest.param({}, id="empty-dict"),
    pytest.param({"forms": None}, id="forms-none"),
    pytest.param({"forms": []}, id="forms-list"),
]


def _cam_body(**fields: Any) -> dict[str, Any]:
    return {"forms": {"ipcamform": fields}}


def test_camera_is_frozen_and_slotted() -> None:
    camera = Camera(1, "Front", SECRET_URL, 2, True, False)
    with pytest.raises((FrozenInstanceError, AttributeError)):
        camera.name = "x"  # type: ignore[misc]
    assert not hasattr(camera, "__dict__")


def test_camera_url_is_not_in_repr_or_str() -> None:
    camera = Camera(1, "Front", SECRET_URL, 2, True, False)
    assert ("camera-1.invalid" in repr(camera), "hunter2" in str(camera)) == (
        False,
        False,
    )
    assert camera.url == SECRET_URL


def test_camera_equality_includes_the_url() -> None:
    first = Camera(1, "Front", "http://a.invalid/", 2, True, False)
    second = Camera(1, "Front", "http://b.invalid/", 2, True, False)
    assert first != second


def test_real_capture_has_one_camera() -> None:
    body = json.loads(
        clean_json_text((FIXTURES_DIR / "XT2_0.0.3.5L" / "ipcamGet.txt").read_text())
    )
    assert parse_cameras(body) == (
        Camera(1, "Device 9", "http://camera-1.invalid/stream", 2, False, False),
    )


def test_synthetic_empty_slot_gives_no_camera() -> None:
    body = json.loads(
        (FIXTURES_DIR / "synthetic_xt2_full" / "ipcamGet.txt").read_text()
    )
    assert parse_cameras(body) == ()


def test_slots_are_ordered_and_only_non_empty_urls_count() -> None:
    body = _cam_body(
        url1="http://one.invalid/",
        name1="One",
        type1=1,
        url2="",
        name2="Two",
        url3="http://three.invalid/",
        name3="Three",
        type3=3,
        digest_auth3=1,
        proxy3=1,
    )
    cameras = parse_cameras(body)
    assert [(c.slot, c.name, c.type, c.digest_auth, c.proxy) for c in cameras] == [
        (1, "One", 1, False, False),
        (3, "Three", 3, True, True),
    ]


def test_only_slots_one_to_nine_exist() -> None:
    body = _cam_body(url9="http://nine.invalid/", name9="Nine", url10="http://x/")
    assert [c.slot for c in parse_cameras(body)] == [9]


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        pytest.param(1, True, id="int-1"),
        pytest.param("1", True, id="str-1"),
        pytest.param(0, False, id="int-0"),
        pytest.param("0", False, id="str-0"),
    ],
)
def test_flags_accept_ints_and_strings(raw: object, expected: bool) -> None:
    body = _cam_body(url1="http://one.invalid/", digest_auth1=raw, proxy1=raw)
    (camera,) = parse_cameras(body)
    assert (camera.digest_auth, camera.proxy) == (expected, expected)


@pytest.mark.parametrize("body", GARBAGE)
def test_cameras_garbage_gives_empty_tuple(body: object) -> None:
    assert parse_cameras(body) == ()


@given(
    st.recursive(
        st.none() | st.booleans() | st.integers() | st.text(),
        lambda c: st.lists(c) | st.dictionaries(st.text(max_size=8), c),
        max_leaves=20,
    )
)
def test_cameras_never_raise_on_arbitrary_json(body: object) -> None:
    assert isinstance(parse_cameras(body), tuple)


def test_system_info_returns_sysform() -> None:
    body = {"forms": {"sysform": {"ac_t": 300, "auto_logout": 1}}}
    assert dict(parse_system_info(body)) == {"ac_t": 300, "auto_logout": 1}


@pytest.mark.parametrize(
    "body",
    [
        *GARBAGE,
        pytest.param({"forms": {}}, id="no-sysform"),
        pytest.param({"forms": {"sysform": "x"}}, id="sysform-not-a-dict"),
        pytest.param({"forms": {"sysform": None}}, id="sysform-none"),
    ],
)
def test_system_info_garbage_gives_empty_mapping(body: object) -> None:
    assert dict(parse_system_info(body)) == {}


@given(
    st.recursive(
        st.none() | st.integers() | st.text(),
        lambda c: st.lists(c) | st.dictionaries(st.text(max_size=8), c),
        max_leaves=20,
    )
)
def test_system_info_never_raises(body: object) -> None:
    assert isinstance(parse_system_info(body), Mapping)
