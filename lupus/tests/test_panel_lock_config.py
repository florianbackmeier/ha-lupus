"""Lock open is never retried, lock calls per device are serialised, config id check (D-25)."""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING, Any

import pytest
from write_helpers import FULL, FakeSleep, load, sent

from lupus import LupusCommandError, LupusPanel
from lupus.commands import LockAction

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from conftest import ClientFactory, PanelStarter

    from lupus.testing import FakePanel

type Built = tuple[FakePanel, LupusPanel]
type Builder = Callable[..., Awaitable[Built]]


@pytest.fixture
def sleep() -> FakeSleep:
    return FakeSleep()


@pytest.fixture
def build(
    start_panel: PanelStarter, make_client: ClientFactory, sleep: FakeSleep
) -> Builder:
    async def _build(**panel_kwargs: Any) -> Built:
        fake = await start_panel(fixture=FULL)
        options: dict[str, Any] = {
            "form_budget": 0,
            "debounce": 0.0,
            "sleep": sleep,
        } | panel_kwargs
        panel = LupusPanel(make_client(fake.host), **options)
        await panel.async_update_fast()
        await panel.async_update_slow()
        return fake, panel

    return _build


@pytest.mark.parametrize("result", [0, 2])
@pytest.mark.parametrize("retries", [None, 3])
async def test_open_is_sent_exactly_once_and_never_retried(
    build: Builder, sleep: FakeSleep, result: int, retries: int | None
) -> None:
    fake, panel = await build(**({} if retries is None else {"lock_retries": retries}))
    fake.write_result(result, times=20, endpoint="nukiCmd")
    with pytest.raises(LupusCommandError):
        await panel.async_lock("syn-07", LockAction.OPEN)
    assert (len(fake.writes), sleep.calls, dict(panel.pending)) == (1, [], {})


@pytest.mark.parametrize("action", [LockAction.UNLOCK, LockAction.LOCK])
async def test_unlock_and_lock_keep_retrying(
    build: Builder, sleep: FakeSleep, action: LockAction
) -> None:
    fake, panel = await build()
    fake.write_result(0, times=3, endpoint="nukiCmd")
    await panel.async_lock("syn-07", action)
    assert (len(fake.writes), sleep.calls) == (4, [1.0] * 3)


async def test_open_success_is_one_request_and_pending(build: Builder) -> None:
    fake, panel = await build()
    await panel.async_lock("syn-07", LockAction.OPEN)
    assert sent(fake) == [("POST", "/action/nukiCmd", {"id": "syn-07", "action": "3"})]
    assert dict(panel.pending) == {("syn-07", "lock"): LockAction.OPEN}


async def test_two_lock_calls_on_one_device_never_interleave(build: Builder) -> None:
    fake, panel = await build(lock_retries=3)
    fake.write_result(0, times=3, endpoint="nukiCmd")
    results = await asyncio.gather(
        panel.async_lock("syn-07", LockAction.LOCK),
        panel.async_lock("syn-07", LockAction.UNLOCK),
        return_exceptions=True,
    )
    assert [type(r) for r in results] == [LupusCommandError, type(None)]
    assert [w[2]["action"] for w in sent(fake)] == ["2", "2", "2", "1"]


async def test_a_waiting_lock_call_starts_after_the_first_has_finished(
    build: Builder,
) -> None:
    fake, panel = await build(lock_retries=4)
    fake.write_result(0, times=2, endpoint="nukiCmd")
    await asyncio.gather(
        panel.async_lock("syn-07", LockAction.LOCK),
        panel.async_lock("syn-07", LockAction.UNLOCK),
    )
    assert [w[2]["action"] for w in sent(fake)] == ["2", "2", "2", "1"]


def edit_form(device: str, **overrides: Any) -> dict[str, Any]:
    form = dict(load(FULL, f"deviceEditGet__{device}")["forms"]["ssform"])
    form.update(overrides)
    return {"forms": {"ssform": form}}


async def test_ssform_id_must_match_the_device(build: Builder) -> None:
    fake, panel = await build()
    fake.set_response(
        "deviceEditGet", edit_form("syn-01", id="syn-02"), device_id="syn-01"
    )
    with pytest.raises(LupusCommandError):
        await panel.async_set_device_config("syn-01", {"bypass": True})
    assert sent(fake) == []


async def test_ssform_without_an_id_is_refused(build: Builder) -> None:
    fake, panel = await build()
    body = edit_form("syn-01")
    del body["forms"]["ssform"]["id"]
    fake.set_response("deviceEditGet", body, device_id="syn-01")
    with pytest.raises(LupusCommandError):
        await panel.async_set_device_config("syn-01", {"bypass": True})
    assert sent(fake) == []


async def test_ssform_id_that_matches_is_accepted(build: Builder) -> None:
    fake, panel = await build()
    await panel.async_set_device_config("syn-01", {"bypass": True})
    assert [w[1] for w in sent(fake)] == ["/action/deviceEditPost"]


@pytest.mark.parametrize(
    "name",
    [
        pytest.param("", id="empty"),
        pytest.param("x" * 65, id="long"),
        pytest.param("a\u202eb", id="format-char"),
        pytest.param("a\nb", id="control"),
    ],
)
async def test_invalid_names_send_no_post(build: Builder, name: str) -> None:
    fake, panel = await build()
    with pytest.raises(ValueError, match=r"\S"):
        await panel.async_set_device_config("syn-01", {"name": name})
    assert sent(fake) == []


async def test_non_scalar_ssform_values_send_no_post(build: Builder) -> None:
    fake, panel = await build()
    fake.set_response("deviceEditGet", edit_form("syn-01", su=None), device_id="syn-01")
    with pytest.raises(ValueError, match=r"\S"):
        await panel.async_set_device_config("syn-01", {"bypass": True})
    assert sent(fake) == []
