"""#378 — a live-drift detector skips a producer that breaks off mid-answer.

`live-drift.md` specifies a stdlib detector whose exit 3 means "unreachable, a
skip". With urllib, catching `URLError` or `OSError` is not enough: a response
that breaks off raises `http.client.HTTPException`, unwrapped, and that is not
an `OSError`. The detector then crashed, and a skip was reported as an error.

The page carries the fetch as code, and these tests run that code against real
sockets. A stub that hands back `BytesIO` can never raise these errors, which is
how a detector's own tests stay green over the gap.
"""

from __future__ import annotations

import re
import socket
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest

SKILL = Path(__file__).resolve().parents[2] / "skills" / "vendoring-openapi-client"
LIVE_DRIFT = SKILL / "references" / "live-drift.md"

INTERNAL_ERROR = 2
UNREACHABLE = 3


@pytest.fixture(name="fetch_live")
def _fetch_live() -> Callable[..., object]:
    """`fetch_live` as the page prints it; taken first, so no server waits on it."""
    fences = re.findall(
        r"^```python\n(.*?)^```$", LIVE_DRIFT.read_text("utf-8"), re.M | re.S
    )
    found = [fence for fence in fences if "def fetch_live(" in fence]
    assert len(found) == 1, (
        "live-drift.md carries the detector's fetch as one python block"
    )
    namespace: dict[str, object] = {}
    exec(compile(found[0], str(LIVE_DRIFT), "exec"), namespace)  # noqa: S102
    fetch = namespace["fetch_live"]
    assert callable(fetch)
    return fetch


@contextmanager
def _producer(answer: bytes | None) -> Iterator[str]:
    """A server that sends `answer` once and hangs up; None holds the line open."""
    done = threading.Event()
    with socket.create_server(("127.0.0.1", 0)) as server:
        server.settimeout(2)

        def serve() -> None:
            try:
                connection, _ = server.accept()
            except TimeoutError:  # the caller failed before it connected
                return
            with connection:
                connection.recv(65536)
                if answer is None:
                    done.wait(10)
                else:
                    connection.sendall(answer)

        thread = threading.Thread(target=serve, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.getsockname()[1]}/openapi.json"
        finally:
            done.set()
            thread.join(10)


def _http(status: str, body: bytes, length: int | None = None) -> bytes:
    size = len(body) if length is None else length
    return f"HTTP/1.1 {status}\r\nContent-Length: {size}\r\n\r\n".encode() + body


SKIPS = {
    "body breaks off": _http("200 OK", b'{"openapi":', length=500),
    "chunk breaks off": b'HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n40\r\n{"a":',
    "malformed status line": b"garbage\r\n\r\n",
    "hangs up without answering": b"",
    "restarting behind a proxy": _http("503 Service Unavailable", b""),
    "never answers": None,
}

ERRORS = {
    "no such path": _http("404 Not Found", b""),
    "wants a key": _http("401 Unauthorized", b""),
    "not JSON": _http("200 OK", b"<html>"),
}


def test_a_whole_answer_is_the_parsed_spec(fetch_live: Callable[..., object]) -> None:
    with _producer(_http("200 OK", b'{"openapi": "3.1.0"}')) as url:
        assert fetch_live(url, timeout=5) == {"openapi": "3.1.0"}


@pytest.mark.parametrize("answer", SKIPS.values(), ids=SKIPS.keys())
def test_a_producer_that_cannot_answer_is_a_skip(
    fetch_live: Callable[..., object], answer: bytes | None
) -> None:
    with _producer(answer) as url, pytest.raises(SystemExit) as stopped:
        fetch_live(url, timeout=0.5 if answer is None else 5)
    assert stopped.value.code == UNREACHABLE


def test_a_refused_connection_is_a_skip(fetch_live: Callable[..., object]) -> None:
    with socket.create_server(("127.0.0.1", 0)) as server:
        port = server.getsockname()[1]
    with pytest.raises(SystemExit) as stopped:
        fetch_live(f"http://127.0.0.1:{port}/openapi.json", timeout=5)
    assert stopped.value.code == UNREACHABLE


@pytest.mark.parametrize("answer", ERRORS.values(), ids=ERRORS.keys())
def test_an_answer_no_retry_will_fix_is_an_error(
    fetch_live: Callable[..., object], answer: bytes
) -> None:
    """Reported as a skip, a moved path or a missing key would go unseen for good."""
    with _producer(answer) as url, pytest.raises(SystemExit) as stopped:
        fetch_live(url, timeout=5)
    assert stopped.value.code == INTERNAL_ERROR


@pytest.mark.parametrize(
    "url", ["http://127.0.0.1:80x/openapi.json", "localhost:8000/openapi.json"]
)
def test_a_malformed_url_is_an_error(
    fetch_live: Callable[..., object], url: str
) -> None:
    """CR 6016: urllib raises an `HTTPException` for one and a `URLError` for the
    other, and the skip would swallow both."""
    with pytest.raises(SystemExit) as stopped:
        fetch_live(url, timeout=5)
    assert stopped.value.code == INTERNAL_ERROR


def test_the_page_says_why_a_stub_is_not_enough() -> None:
    text = " ".join(LIVE_DRIFT.read_text("utf-8").split())
    assert "`http.client.HTTPException`" in text
    assert "`BytesIO`" in text
