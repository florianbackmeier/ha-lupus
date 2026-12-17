"""Camera access (API reference 2 and 3): passthru path, client stream, stills, stream."""

from __future__ import annotations

import asyncio
import socket
from typing import TYPE_CHECKING, Any
from urllib.parse import parse_qsl, urlsplit

import pytest
from aiohttp import web
from helpers import basic, lower_headers

from lupus import (
    LupusAuthenticationError,
    LupusCameraError,
    LupusConnectionError,
    LupusError,
    LupusPanel,
    LupusResponseError,
    LupusTimeoutError,
)
from lupus.camera import passthru_path
from lupus.models import Camera

if TYPE_CHECKING:
    from collections.abc import AsyncIterator, Awaitable, Callable

    from conftest import ClientFactory, ManualClock, PanelStarter, ServerStarter

    from lupus.testing import FakePanel

    type Built = tuple[FakePanel, LupusPanel]
    type Builder = Callable[..., Awaitable[Built]]

# Placeholders only; real camera URLs are secrets and never appear in tests.
URL_1 = "http://cam.example/stream.cgi?ch=1&fmt=mjpeg"
URL_2 = "http://cam.example/video.mjpg"
PATH = "/action/passthru?cam=1&cmd=x"
JPEG_START = b"\xff\xd8"
JPEG_END = b"\xff\xd9"
TWO_MIB = 2 * 1024 * 1024


def camera(url: str, slot: int = 1) -> Camera:
    return Camera(
        slot=slot, name="Cam", url=url, type=0, digest_auth=False, proxy=False
    )


@pytest.mark.parametrize(
    ("url", "slot", "expected"),
    [
        pytest.param(
            "http://cam.example/video.mjpg",
            3,
            "/action/passthru?cam=3&cmd=video.mjpg",
            id="no-query",
        ),
        pytest.param(
            "http://cam.example/video.mjpg?a=1&b=x",
            1,
            "/action/passthru?cam=1&cmd=video.mjpg&a=1&b=x",
            id="query-appended",
        ),
        pytest.param(
            "http://cam.example/video.mjpg?u=a/b%20c&t=1:2",
            2,
            "/action/passthru?cam=2&cmd=video.mjpg&u=a/b%20c&t=1:2",
            id="query-kept-unencoded",
        ),
        pytest.param(
            "https://user:secret@cam.example:8080/mjpeg.cgi?ch=2",
            8,
            "/action/passthru?cam=8&cmd=mjpeg.cgi&ch=2",
            id="credentials-and-port-not-in-the-path",
        ),
    ],
)
def test_passthru_path(url: str, slot: int, expected: str) -> None:
    assert passthru_path(camera(url, slot)) == expected


@pytest.mark.parametrize(
    "url",
    [
        pytest.param("http://cam.example/a b.cgi", id="space-in-path"),
        pytest.param("http://cam.example/a.cgi?x=1 2", id="space-in-query"),
        pytest.param("http://cam.example/a.cgi?x=1\n", id="newline"),
        pytest.param("http://cam.example/a.cgi?x=1\r\nHost: evil", id="crlf"),
        pytest.param("http://cam.example/a\t.cgi", id="tab"),
        pytest.param("http://cam.example/a\x00.cgi", id="nul"),
        pytest.param("http://cam.example/a\x7f.cgi", id="del"),
        pytest.param("http:///video.mjpg", id="no-host"),
        pytest.param("/video.mjpg", id="path-only"),
        pytest.param("", id="empty"),
    ],
)
def test_passthru_path_rejects_unsafe_or_hostless_urls(url: str) -> None:
    with pytest.raises(LupusCameraError):
        passthru_path(camera(url))


@pytest.mark.parametrize(
    "url",
    [
        pytest.param("http://cam.example/a&b.cgi", id="ampersand-in-path"),
        pytest.param("http://cam.example/a=b.cgi", id="equals-in-path"),
        pytest.param("http://cam.example/v.cgi?cam=2", id="query-cam"),
        pytest.param("http://cam.example/v.cgi?CAM=2", id="query-cam-upper"),
        pytest.param("http://cam.example/v.cgi?x=1&cmd=y", id="query-cmd-second"),
        pytest.param("http://cam.example/v.cgi?Cmd=y&x=1", id="query-cmd-mixed-case"),
        pytest.param("http://cam.example/v.cgi?cam", id="query-cam-without-value"),
    ],
)
def test_passthru_path_rejects_path_delimiters_and_reserved_query_keys(
    url: str,
) -> None:
    """The path goes into ``cmd=`` unencoded, so it may not carry delimiters, and the
    camera's own query may not override the panel's ``cam`` and ``cmd``."""
    with pytest.raises(LupusCameraError):
        passthru_path(camera(url))


def test_passthru_path_accepts_keys_that_only_contain_cam_or_cmd() -> None:
    assert (
        passthru_path(camera("http://cam.example/v.cgi?camera=1&cmdx=2&xcam=3"))
        == "/action/passthru?cam=1&cmd=v.cgi&camera=1&cmdx=2&xcam=3"
    )


def test_camera_error_is_a_lupus_error() -> None:
    assert issubclass(LupusCameraError, LupusError)


async def drain(stream: AsyncIterator[bytes], limit: int = 1000) -> bytes:
    data = b""
    count = 0
    async for chunk in stream:
        data += chunk
        count += 1
        if count >= limit:
            break
    return data


async def settled(fake: FakePanel) -> int:
    """``open_streams`` once the server noticed the client is gone."""
    for _ in range(100):
        if fake.open_streams == 0:
            break
        await asyncio.sleep(0.01)
    return fake.open_streams


class TestClientStream:
    async def test_yields_the_raw_multipart_body(
        self, start_panel: PanelStarter, make_client: ClientFactory
    ) -> None:
        fake = await start_panel()
        client = make_client(fake.host)

        data = await drain(client.stream(PATH))

        assert b"image/jpeg" in data
        assert all(frame in data for frame in fake.camera_frames)
        assert await settled(fake) == 0

    async def test_sends_basic_auth_only_and_never_asks_for_a_token(
        self, start_panel: PanelStarter, make_client: ClientFactory
    ) -> None:
        fake = await start_panel()
        client = make_client(fake.host)

        await drain(client.stream(PATH))

        [request] = fake.passthru_log
        headers = lower_headers(request)
        assert request.form == {"cam": "1", "cmd": "x"}
        assert headers["authorization"] == basic()
        assert "x-token" not in headers
        assert fake.request_log == []

    @pytest.mark.parametrize(
        ("status", "error"),
        [
            pytest.param(401, LupusAuthenticationError, id="401"),
            pytest.param(403, LupusResponseError, id="403"),
            pytest.param(404, LupusResponseError, id="404"),
            pytest.param(500, LupusResponseError, id="500"),
            pytest.param(503, LupusResponseError, id="503"),
        ],
    )
    async def test_http_errors(
        self,
        start_panel: PanelStarter,
        make_client: ClientFactory,
        status: int,
        error: type[LupusError],
    ) -> None:
        fake = await start_panel(camera_status=status)
        client = make_client(fake.host)

        with pytest.raises(error):
            await drain(client.stream(PATH))

    async def test_wrong_password_is_an_authentication_error(
        self, start_panel: PanelStarter, make_client: ClientFactory
    ) -> None:
        fake = await start_panel()
        client = make_client(fake.host, password="not-the-password")

        with pytest.raises(LupusAuthenticationError):
            await drain(client.stream(PATH))

    async def test_connection_error(self, make_client: ClientFactory) -> None:
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            host = f"127.0.0.1:{sock.getsockname()[1]}"
        client = make_client(host)

        with pytest.raises(LupusConnectionError) as error:
            await drain(client.stream(PATH))

        # The aiohttp error text may carry the host; it is not chained.
        assert error.value.__cause__ is None

    async def test_a_stalled_stream_hits_the_per_read_timeout(
        self, start_server: ServerStarter, make_client: ClientFactory
    ) -> None:
        async def stall(request: web.Request) -> web.StreamResponse:
            response = web.StreamResponse()
            await response.prepare(request)
            await response.write(b"first")
            await asyncio.sleep(5)
            return response

        client = make_client(await start_server({"passthru": stall}), timeout=0.2)

        with pytest.raises(LupusTimeoutError):
            await drain(client.stream(PATH))

    async def test_a_stream_may_outlive_the_request_timeout(
        self, start_panel: PanelStarter, make_client: ClientFactory
    ) -> None:
        """Only reads are timed: an endless stream keeps flowing past ``timeout``."""
        fake = await start_panel(camera_endless=True)
        client = make_client(fake.host, timeout=0.25)
        received = 0

        async with asyncio.timeout(10):
            stream = client.stream(PATH)
            loop = asyncio.get_running_loop()
            started = loop.time()
            async for chunk in stream:
                received += len(chunk)
                if loop.time() - started > 0.6:
                    break
            await stream.aclose()

        assert received > 0
        assert await settled(fake) == 0

    async def test_a_stream_does_not_wait_for_the_request_lock(
        self, start_panel: PanelStarter, make_client: ClientFactory
    ) -> None:
        fake = await start_panel(camera_endless=True)
        client = make_client(fake.host)
        stream = client.stream(PATH)
        await anext(stream)

        async with asyncio.timeout(5):
            body = await client.get_json("/action/panelCondGet")

        assert body
        await stream.aclose()
        assert await settled(fake) == 0


CAMERA_FORM = {
    "forms": {
        "ipcamform": {
            "url1": URL_1,
            "name1": "Front",
            "type1": 0,
            "url2": URL_2,
            "name2": "Back",
            "type2": 0,
        }
    }
}


@pytest.fixture
def build(
    start_panel: PanelStarter, make_client: ClientFactory, clock: ManualClock
) -> Builder:
    async def _build(
        *, fake_args: dict[str, Any] | None = None, **panel_kwargs: Any
    ) -> Built:
        fake = await start_panel(fixture="synthetic_xt2_full", **(fake_args or {}))
        fake.set_response("ipcamGet", CAMERA_FORM)
        panel = LupusPanel(
            make_client(fake.host),
            form_budget=0,
            debounce=0.0,
            clock=clock,
            **panel_kwargs,
        )
        await panel.async_update_fast()
        await panel.async_update_slow()
        assert [c.slot for c in panel.cameras] == [1, 2]
        return fake, panel

    return _build


class TestStill:
    async def test_returns_the_first_complete_jpeg(self, build: Builder) -> None:
        fake, panel = await build()

        assert await panel.async_camera_still(1) == fake.camera_frames[0]

    @pytest.mark.parametrize(
        "frames",
        [
            pytest.param([b"\xff\xd8abc\xff\xd9", b"\xff\xd8zzz\xff\xd9"], id="two"),
            pytest.param([b"\xff\xd8" + b"\x00" * 70000 + b"\xff\xd9"], id="large"),
        ],
    )
    async def test_cuts_from_the_first_start_to_the_following_end(
        self, build: Builder, frames: list[bytes]
    ) -> None:
        _, panel = await build(fake_args={"camera_frames": frames})

        assert await panel.async_camera_still(1) == frames[0]

    async def test_request_carries_the_slot_and_command(self, build: Builder) -> None:
        fake, panel = await build()
        expected = dict(parse_qsl(urlsplit(passthru_path(panel.cameras[0])).query))

        await panel.async_camera_still(1)

        [request] = fake.passthru_log
        headers = lower_headers(request)
        assert request.form == expected
        assert expected["cam"] == "1"
        assert headers["authorization"] == basic()
        assert "x-token" not in headers

    async def test_the_stream_is_closed_after_the_frame(self, build: Builder) -> None:
        fake, panel = await build(fake_args={"camera_endless": True})

        await panel.async_camera_still(1)

        assert await settled(fake) == 0

    @pytest.mark.parametrize(
        ("advance", "fetches"),
        [
            pytest.param(0, 1, id="immediately"),
            pytest.param(9.5, 1, id="inside-ttl"),
            pytest.param(10.5, 2, id="after-ttl"),
        ],
    )
    async def test_the_frame_is_cached_for_the_default_ttl(
        self, build: Builder, clock: ManualClock, advance: float, fetches: int
    ) -> None:
        fake, panel = await build()
        await panel.async_camera_still(1)
        clock.now += advance

        await panel.async_camera_still(1)

        assert len(fake.passthru_log) == fetches

    async def test_ttl_is_configurable(
        self, build: Builder, clock: ManualClock
    ) -> None:
        fake, panel = await build(still_ttl=2.0)
        await panel.async_camera_still(1)
        clock.now += 1.5
        await panel.async_camera_still(1)
        clock.now += 1.0

        await panel.async_camera_still(1)

        assert len(fake.passthru_log) == 2

    async def test_stills_of_different_slots_never_overlap(
        self, build: Builder
    ) -> None:
        fake, panel = await build(fake_args={"camera_endless": True})

        await asyncio.gather(panel.async_camera_still(1), panel.async_camera_still(2))

        assert [r.form["cam"] for r in fake.passthru_log] == ["1", "2"]
        assert fake.max_open_streams == 1
        assert await settled(fake) == 0

    async def test_slots_are_cached_separately(self, build: Builder) -> None:
        fake, panel = await build()

        await panel.async_camera_still(1)
        await panel.async_camera_still(2)
        await panel.async_camera_still(1)

        assert [r.form["cam"] for r in fake.passthru_log] == ["1", "2"]

    async def test_concurrent_calls_share_one_fetch(self, build: Builder) -> None:
        fake, panel = await build()

        frames = await asyncio.gather(*(panel.async_camera_still(1) for _ in range(5)))

        assert len(fake.passthru_log) == 1
        assert set(frames) == {fake.camera_frames[0]}

    @pytest.mark.parametrize(
        "slot",
        [
            pytest.param(0, id="zero"),
            pytest.param(3, id="not-configured"),
            pytest.param(99, id="far"),
        ],
    )
    async def test_unknown_slot(self, build: Builder, slot: int) -> None:
        fake, panel = await build()

        with pytest.raises(LupusCameraError):
            await panel.async_camera_still(slot)

        assert fake.passthru_log == []

    @pytest.mark.parametrize(
        "frames",
        [
            pytest.param([], id="no-parts"),
            pytest.param([b"\xff\xd8truncated"], id="no-end-marker"),
            pytest.param([b"no start marker \xff\xd9"], id="no-start-marker"),
        ],
    )
    async def test_stream_without_a_complete_frame(
        self, build: Builder, frames: list[bytes]
    ) -> None:
        fake, panel = await build(fake_args={"camera_frames": frames})

        with pytest.raises(LupusCameraError):
            await panel.async_camera_still(1)

        assert await settled(fake) == 0

    async def test_more_than_two_mib_without_a_frame(self, build: Builder) -> None:
        fake, panel = await build(
            fake_args={"camera_frames": [b"\xff\xd8" + b"a" * (TWO_MIB + 4096)]}
        )

        with pytest.raises(LupusCameraError):
            await panel.async_camera_still(1)

        assert await settled(fake) == 0

    async def test_a_failure_is_not_cached(self, build: Builder) -> None:
        fake, panel = await build(fake_args={"camera_frames": [b"\xff\xd8x"]})
        with pytest.raises(LupusCameraError):
            await panel.async_camera_still(1)
        good = b"\xff\xd8ok\xff\xd9"
        fake.camera_frames[:] = [good]

        assert await panel.async_camera_still(1) == good

    @pytest.mark.parametrize(
        ("status", "error"),
        [
            pytest.param(401, LupusAuthenticationError, id="401"),
            pytest.param(500, LupusResponseError, id="500"),
        ],
    )
    async def test_http_errors_are_raised(
        self, build: Builder, status: int, error: type[LupusError]
    ) -> None:
        _, panel = await build(fake_args={"camera_status": status})

        with pytest.raises(error):
            await panel.async_camera_still(1)

    async def test_a_poll_completes_while_a_still_reads_an_endless_stream(
        self, build: Builder
    ) -> None:
        fake, panel = await build(
            fake_args={"camera_frames": [b"\xff\xd8endless"], "camera_endless": True}
        )
        still = asyncio.create_task(panel.async_camera_still(1))
        for _ in range(200):
            if fake.open_streams:
                break
            await asyncio.sleep(0.01)
        assert fake.open_streams == 1

        async with asyncio.timeout(5):
            await panel.async_update_fast()

        still.cancel()
        with pytest.raises(asyncio.CancelledError):
            await still
        assert await settled(fake) == 0


class TestCameraStream:
    async def test_yields_whole_frames_then_ends(self, build: Builder) -> None:
        fake, panel = await build()

        frames = [frame async for frame in panel.camera_stream(1)]

        assert frames == fake.camera_frames
        assert await settled(fake) == 0

    async def test_request_has_basic_auth_and_no_token(self, build: Builder) -> None:
        fake, panel = await build()

        [_ async for _ in panel.camera_stream(2)]

        [request] = fake.passthru_log
        headers = lower_headers(request)
        assert request.form["cam"] == "2"
        assert headers["authorization"] == basic()
        assert "x-token" not in headers

    async def test_unknown_slot_raises_on_first_iteration(self, build: Builder) -> None:
        fake, panel = await build()
        stream = panel.camera_stream(9)

        with pytest.raises(LupusCameraError):
            await anext(stream)

        assert fake.passthru_log == []

    async def test_more_than_two_mib_without_a_frame(self, build: Builder) -> None:
        fake, panel = await build(
            fake_args={"camera_frames": [b"\xff\xd8" + b"a" * (TWO_MIB + 4096)]}
        )

        with pytest.raises(LupusCameraError):
            await anext(panel.camera_stream(1))

        assert await settled(fake) == 0

    async def test_a_second_concurrent_stream_is_refused(self, build: Builder) -> None:
        fake, panel = await build(fake_args={"camera_endless": True})
        first = panel.camera_stream(1)
        await anext(first)

        with pytest.raises(LupusCameraError):
            await anext(panel.camera_stream(2))

        assert fake.max_open_streams == 1
        await first.aclose()
        assert await settled(fake) == 0

    async def test_the_slot_is_free_again_after_aclose(self, build: Builder) -> None:
        fake, panel = await build(fake_args={"camera_endless": True})
        first = panel.camera_stream(1)
        await anext(first)
        await first.aclose()

        second = panel.camera_stream(2)
        frame = await anext(second)

        assert frame.startswith(JPEG_START)
        assert frame.endswith(JPEG_END)
        await second.aclose()
        assert fake.max_open_streams == 1

    async def test_the_slot_is_free_again_after_the_stream_ended(
        self, build: Builder
    ) -> None:
        _, panel = await build()
        [_ async for _ in panel.camera_stream(1)]

        assert len([_ async for _ in panel.camera_stream(1)]) == 2

    async def test_the_slot_is_free_again_after_cancellation(
        self, build: Builder
    ) -> None:
        fake, panel = await build(fake_args={"camera_endless": True})

        async def consume() -> None:
            async for _ in panel.camera_stream(1):
                await asyncio.sleep(0)

        task = asyncio.create_task(consume())
        for _ in range(200):
            if fake.open_streams:
                break
            await asyncio.sleep(0.01)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert await settled(fake) == 0

        assert (await anext(panel.camera_stream(1))).startswith(JPEG_START)

    async def test_a_poll_completes_while_a_stream_is_open(
        self, build: Builder
    ) -> None:
        fake, panel = await build(fake_args={"camera_endless": True})
        stream = panel.camera_stream(1)
        await anext(stream)

        async with asyncio.timeout(5):
            await panel.async_update_fast()
            await panel.async_update_fast()

        assert fake.max_concurrent == 1
        await stream.aclose()
        assert await settled(fake) == 0

    async def test_a_still_is_possible_while_the_stream_is_open(
        self, build: Builder
    ) -> None:
        """Only streams are limited to one; stills use their own short connection."""
        fake, panel = await build(fake_args={"camera_endless": True})
        stream = panel.camera_stream(1)
        await anext(stream)

        async with asyncio.timeout(5):
            still = await panel.async_camera_still(2)

        assert still == fake.camera_frames[0]
        await stream.aclose()

    async def test_shutdown_closes_an_open_stream(self, build: Builder) -> None:
        """The consumer runs in its own task, as in Home Assistant."""
        fake, panel = await build(fake_args={"camera_endless": True})
        started = asyncio.Event()

        async def consume() -> None:
            async for _ in panel.camera_stream(1):
                started.set()

        task = asyncio.create_task(consume())
        async with asyncio.timeout(5):
            await started.wait()

        await panel.async_shutdown()

        assert await settled(fake) == 0
        await asyncio.wait([task], timeout=5)
        assert task.done()
