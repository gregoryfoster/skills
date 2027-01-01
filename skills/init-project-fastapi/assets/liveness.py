"""Tell co-status this worker is making progress, and nothing when it isn't.

A worker can hang with its process up. So the check-in is sent only while the
loop turns: `Progress.mark()` at the end of each turn, an idle one included. The
first waits for the first turn, or a worker that dies in it, start after start,
would look alive. A stale loop sends nothing, never an alert, and the monitor's silence is what
pages. A hung loop then pages as a stopped process does. From
CannObserv/processor's liveness.py.

A check-in never holds up the work. It runs in a daemon thread, once per
interval with no retry, and a failure is one WARNING: the monitor's grace covers
a missed one.
"""

import asyncio
import contextlib
import json
import logging
import re
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from http import HTTPStatus

logger = logging.getLogger(__name__)

TIMEOUT_SECONDS = 10.0
#: One token of printable ASCII. Anything else is a bad paste, refused before
#: http.client sees it, whose error would quote it.
_KEY = re.compile(r"[\x21-\x7e]+")


class Progress:
    """When the loop last finished a turn."""

    def __init__(
        self,
        stale_after_s: float,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._stale_after_s = stale_after_s
        self._clock = clock
        self._last = clock()
        self.turned = asyncio.Event()  # set once any turn has finished

    def mark(self) -> None:
        """The loop finished a turn."""
        self._last = self._clock()
        self.turned.set()

    @property
    def age_s(self) -> float:
        """Seconds since the last turn finished."""
        return self._clock() - self._last

    @property
    def stale(self) -> bool:
        """Whether that is longer than any one turn should take."""
        return self.age_s > self._stale_after_s


def post_checkin(base_url: str, monitor_id: str, key: str, revision: str) -> None:
    """One `ok` to a co-status monitor. Raises when it isn't taken (202)."""
    if not _KEY.fullmatch(key):
        raise ValueError("the status_checkin_key credential is not one ASCII token")
    # S310: the scheme is the operator's own, from the unit's settings.
    request = urllib.request.Request(  # noqa: S310
        f"{base_url.rstrip('/')}/api/v1/monitors/{monitor_id}/checkin",
        data=json.dumps({"status": "ok", "variables": {"revision": revision}}).encode(),
        headers={"Content-Type": "application/json", "X-API-Key": key},
        method="POST",
    )
    opened = urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS)  # noqa: S310
    with opened as response:
        if response.status != HTTPStatus.ACCEPTED:
            raise urllib.error.URLError(f"co-status answered {response.status}")


async def beat(
    progress: Progress,
    post: Callable[[], None],
    *,
    interval_s: float,
) -> None:
    """From the first finished turn on, check in every `interval_s` while
    progress is fresh, until cancelled."""
    await progress.turned.wait()
    while True:
        if progress.stale:
            age = round(progress.age_s)
            logger.warning("no progress; not checking in", extra={"age_s": age})
        elif error := await _in_thread(post):
            logger.warning("liveness check-in failed", extra={"error": error})
        await asyncio.sleep(interval_s)


async def _in_thread(post: Callable[[], None]) -> str | None:
    """Run `post` in a daemon thread; its error as text, or None.

    Not asyncio.to_thread(): asyncio.run() waits for that pool at exit, so a
    check-in on a dead network would hold up the worker's stop.
    """
    loop = asyncio.get_running_loop()
    done: asyncio.Future[str | None] = loop.create_future()

    def settle(error: str | None) -> None:
        if not done.done():
            done.set_result(error)

    def target() -> None:
        error = None
        try:
            post()
        except Exception as exc:  # anything at all: never into the loop
            error = f"{type(exc).__name__}: {exc}"
        with contextlib.suppress(RuntimeError):  # the loop closed meanwhile
            loop.call_soon_threadsafe(settle, error)

    try:
        threading.Thread(target=target, name="liveness", daemon=True).start()
    except RuntimeError as exc:  # no thread to be had: the next one may start
        return f"{type(exc).__name__}: {exc}"
    return await done
