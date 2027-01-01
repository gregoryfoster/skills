"""The check-in: sent while the loop turns, withheld when it stops."""

import asyncio
import contextlib
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from src.core.liveness import Progress, beat, post_checkin


async def beating(progress: Progress, post, seconds: float = 0.1) -> None:
    with contextlib.suppress(TimeoutError):
        async with asyncio.timeout(seconds):
            await beat(progress, post, interval_s=0.01)


def turning(**kwargs) -> Progress:
    """A loop that has finished a turn."""
    progress = Progress(60, **kwargs)
    progress.mark()
    return progress


async def test_nothing_is_sent_before_the_first_turn_finishes():
    progress, sent = Progress(60), []
    await beating(progress, lambda: sent.append(1))
    assert not sent, "a worker that dies in its first turn would look alive"
    progress.mark()
    await beating(progress, lambda: sent.append(1))
    assert sent


async def test_it_checks_in_only_while_there_is_progress(caplog):
    now, sent = [0.0], []
    progress = turning(clock=lambda: now[0])
    now[0] = 61.0
    await beating(progress, lambda: sent.append(1))
    assert not sent
    assert "no progress" in caplog.text
    progress.mark()
    await beating(progress, lambda: sent.append(1))
    assert sent


async def test_a_failure_is_a_warning_and_the_next_one_is_sent(caplog):
    tries = []

    def post():
        tries.append(1)
        raise OSError("co-status is down")

    await beating(turning(), post)
    assert len(tries) > 1
    assert "liveness check-in failed" in caplog.text


async def test_a_thread_that_cannot_start_is_only_a_failure(monkeypatch, caplog):
    def start(self):
        raise RuntimeError("can't start new thread")

    monkeypatch.setattr(threading.Thread, "start", start)
    await beating(turning(), lambda: None)
    assert caplog.text.count("liveness check-in failed") > 1


async def test_a_hung_check_in_holds_up_nothing():
    release, calls = threading.Event(), []

    def post():
        calls.append(1)
        release.wait(5)

    await asyncio.wait_for(beating(turning(), post), 2)
    release.set()
    assert calls == [1]


@pytest.fixture
def status():
    """A co-status that records what it's sent, and answers `code`."""

    class Handler(BaseHTTPRequestHandler):
        code, seen = 202, []

        def do_POST(self):
            body = self.rfile.read(int(self.headers["Content-Length"]))
            self.seen.append((self.path, self.headers["X-API-Key"], json.loads(body)))
            self.send_response(self.code)
            self.end_headers()

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    Handler.url = f"http://127.0.0.1:{server.server_port}"
    yield Handler
    server.shutdown()
    server.server_close()


def test_the_check_in_is_co_statuss(status):
    post_checkin(status.url, "01TEST", "k", "abc")
    body = {"status": "ok", "variables": {"revision": "abc"}}
    assert status.seen == [("/api/v1/monitors/01TEST/checkin", "k", body)]


@pytest.mark.parametrize("code", [200, 401, 500])
def test_any_answer_but_202_raises(status, code):
    status.code = code
    with pytest.raises(OSError, match=str(code)):
        post_checkin(status.url, "01TEST", "k", "abc")


def test_a_bad_key_is_refused_without_quoting_it():
    with pytest.raises(ValueError, match="not one ASCII token") as refused:
        post_checkin("http://127.0.0.1:1", "01TEST", "two words", "abc")
    assert "two words" not in str(refused.value)
