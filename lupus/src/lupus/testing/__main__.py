"""``python -m lupus.testing --port 8099 [--fixture NAME]``: serve the fake panel."""

import argparse
import asyncio
import contextlib
from collections.abc import Sequence

from .fake_panel import DEFAULT_FIXTURE, FakePanel


async def _serve(host: str, port: int, fixture: str) -> None:
    panel = FakePanel(fixture=fixture)
    await panel.start(host, port)
    print(f"FakePanel serving fixture {fixture!r} on http://{panel.host}")
    try:
        await asyncio.Event().wait()
    finally:
        await panel.stop()


def main(argv: Sequence[str] | None = None) -> int:
    """Serve until interrupted. The credentials are ``user`` / ``pass``."""
    parser = argparse.ArgumentParser(
        prog="python -m lupus.testing", description=__doc__
    )
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8099)
    parser.add_argument(
        "--fixture", default=DEFAULT_FIXTURE, help="folder name or path"
    )
    args = parser.parse_args(argv)
    with contextlib.suppress(KeyboardInterrupt):
        asyncio.run(_serve(args.host, args.port, args.fixture))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
