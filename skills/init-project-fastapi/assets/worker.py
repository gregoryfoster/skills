"""The worker: one loop, until SIGTERM. Replace `work_once()`.

`python -m src.worker [--host H --port P]`. With a port it also answers
GET /health. Exit 0 after a signal, 2 on invalid settings, which the unit doesn't
retry, and 1 on anything else, which it does.

Its records are a contract. The deploy reads `ready`, whose `revision` names the
build, so log it only once the worker can take work.
"""

import argparse
import asyncio
import contextlib
import signal
import sys
from functools import partial

from pydantic import ValidationError

from src.core.config import Settings, get_build_id, get_settings
from src.core.health import serve_health
from src.core.liveness import Progress, beat, post_checkin
from src.core.logging import configure_logging, get_logger

logger = get_logger(__name__)

IDLE_SECONDS = 5.0


async def work_once(stop: asyncio.Event) -> None:
    """One turn: take one piece of work and finish it, or wait briefly for some.

    A turn that began before SIGTERM runs to its end, so keep the longest one
    under both the unit's TimeoutStopSec= and STALE_AFTER_S. Anything it raises
    ends the process, so handle here what a retry would fix.
    """
    with contextlib.suppress(TimeoutError):
        await asyncio.wait_for(stop.wait(), IDLE_SECONDS)


async def run(settings: Settings, host: str, port: int | None) -> None:
    """Serve until SIGTERM or SIGINT."""
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for signum in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(signum, stop.set)

    revision = get_build_id()
    progress = Progress(settings.stale_after_s)
    health = await serve_health(host, port, progress, revision) if port else None
    beating = _start_beating(settings, progress, revision)
    facts = {"revision": revision, "liveness": beating is not None}
    logger.info("ready", extra=facts | {"port": port})
    try:
        while not stop.is_set():
            await work_once(stop)
            progress.mark()
    finally:
        if beating is not None:
            beating.cancel()
        if health is not None:
            health.close()
    logger.info("stopped", extra={"revision": revision})


def _start_beating(
    settings: Settings,
    progress: Progress,
    revision: str,
) -> asyncio.Task | None:
    """The co-status check-in, or None without a monitor (dev, CI) or a key.

    A missing key is an ERROR, never a refusal to start: the monitor's silence
    pages instead.
    """
    if not settings.live_monitor_id:
        return None
    secret = settings.status_checkin_key
    key = secret.get_secret_value().strip() if secret else ""
    if not key:
        logger.error("liveness check-in off: no status_checkin_key credential")
        return None
    post = partial(
        post_checkin,
        settings.status_url,
        settings.live_monitor_id,
        key,
        revision,
    )
    beating = beat(progress, post, interval_s=settings.live_interval_s)
    return asyncio.create_task(beating)


def main(argv: list[str] | None = None) -> int:
    """Check the settings, then run. The exit status is the process's."""
    parser = argparse.ArgumentParser(prog="python -m src.worker")
    parser.add_argument("--host", default="127.0.0.1", help="the address for /health")
    parser.add_argument("--port", type=int, help="serve /health on it (default: none)")
    args = parser.parse_args(argv)
    configure_logging()
    try:
        settings = get_settings()
    except ValidationError as exc:
        # Names and reasons only. pydantic's own message quotes the values.
        errors = [{"setting": e["loc"], "reason": e["type"]} for e in exc.errors()]
        logger.error("invalid settings", extra={"errors": errors})
        return 2
    try:
        asyncio.run(run(settings, args.host, args.port))
    except Exception:
        logger.exception("worker failed")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
