"""The worker's contract: its exit codes, its records, /health and its stop."""

import asyncio
import json
import logging
import signal
import socket
import threading

import pytest

from src import worker
from src.core import health
from src.core.config import get_settings
from src.core.liveness import Progress

#: Every one a shell may hold: the dev recipe loads the unit's env file.
SETTINGS = (
    "LIVE_INTERVAL_S",
    "LIVE_MONITOR_ID",
    "LOG_LEVEL",
    "STALE_AFTER_S",
    "STATUS_CHECKIN_KEY",
    "STATUS_URL",
)


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    """Settings read afresh, and the root logger put back."""
    for name in SETTINGS:
        monkeypatch.delenv(name, raising=False)
    root = logging.getLogger()
    handlers, level = root.handlers[:], root.level
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()
    root.handlers[:], root.level = handlers, level


def records(capsys) -> list[dict]:
    return [json.loads(line) for line in capsys.readouterr().out.splitlines()]


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


async def get(port: int, path: str = "/health") -> tuple[int, dict]:
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    writer.write(f"GET {path} HTTP/1.1\r\nHost: x\r\n\r\n".encode())
    raw = await reader.read()
    writer.close()
    head, _, body = raw.partition(b"\r\n\r\n")
    return int(head.split()[1]), json.loads(body)


def test_sigterm_finishes_the_turn_then_exits_0(monkeypatch, capsys):
    finished = []

    async def turn(stop):
        signal.raise_signal(signal.SIGTERM)
        await asyncio.wait_for(stop.wait(), 5)
        finished.append(True)

    monkeypatch.setattr(worker, "work_once", turn)
    assert worker.main([]) == 0
    assert finished == [True]
    ready, stopped = records(capsys)
    assert (ready["message"], stopped["message"]) == ("ready", "stopped")
    assert ready["revision"] == "dev"
    assert ready["port"] is None


def test_an_idle_turn_ends_at_the_signal(monkeypatch):
    async def stopping():
        stop = asyncio.Event()
        stop.set()
        await asyncio.wait_for(worker.work_once(stop), 1)

    asyncio.run(stopping())


def test_invalid_settings_exit_2_and_never_quote_the_value(monkeypatch, capsys):
    monkeypatch.setenv("LIVE_INTERVAL_S", "hunter2")
    assert worker.main([]) == 2
    out = capsys.readouterr()
    assert "hunter2" not in out.out + out.err
    assert "live_interval_s" in out.out


@pytest.mark.parametrize("name", ["LIVE_INTERVAL_S", "STALE_AFTER_S"])
def test_a_duration_of_zero_is_invalid(monkeypatch, name):
    """An interval of 0 checks in as fast as threads start."""
    monkeypatch.setenv(name, "0")
    assert worker.main([]) == 2


def test_a_turn_that_raises_exits_1(monkeypatch, capsys):
    async def turn(stop):
        raise RuntimeError("no broker")

    monkeypatch.setattr(worker, "work_once", turn)
    assert worker.main([]) == 1
    assert records(capsys)[-1]["message"] == "worker failed"


def test_health_answers_while_it_works(monkeypatch):
    port, answers = free_port(), []

    async def turn(stop):
        answers.append(await get(port))
        signal.raise_signal(signal.SIGTERM)
        await asyncio.sleep(0)

    monkeypatch.setattr(worker, "work_once", turn)
    assert worker.main(["--port", str(port)]) == 0
    assert answers[0] == (200, {"status": "ok", "revision": "dev"})


async def test_health_is_503_once_stale_and_404_elsewhere():
    now = [0.0]
    progress = Progress(60, clock=lambda: now[0])
    port = free_port()
    async with await health.serve_health("127.0.0.1", port, progress, "abc"):
        assert (await get(port, "/"))[0] == 404
        now[0] = 61.0
        assert await get(port) == (
            503,
            {"status": "stale", "revision": "abc", "age_s": 61},
        )
        progress.mark()
        assert (await get(port))[0] == 200


async def test_a_client_that_sends_nothing_is_dropped(monkeypatch):
    monkeypatch.setattr(health, "_READ_SECONDS", 0.05)
    port = free_port()
    async with await health.serve_health("127.0.0.1", port, Progress(60), "abc"):
        reader, writer = await asyncio.open_connection("127.0.0.1", port)
        assert await asyncio.wait_for(reader.read(), 5) == b""
        writer.close()


@pytest.mark.parametrize("key", [None, "", "\n"])
def test_a_monitor_with_no_key_is_an_error_and_still_starts(monkeypatch, capsys, key):
    monkeypatch.setenv("LIVE_MONITOR_ID", "01TEST")
    if key is not None:
        monkeypatch.setenv("STATUS_CHECKIN_KEY", key)

    async def turn(stop):
        signal.raise_signal(signal.SIGTERM)
        await asyncio.sleep(0)

    monkeypatch.setattr(worker, "work_once", turn)
    assert worker.main([]) == 0
    first, ready, _ = records(capsys)
    assert first["level"] == "ERROR"
    assert ready["liveness"] is False


def test_a_worker_that_dies_in_its_first_turn_never_checks_in(monkeypatch):
    monkeypatch.setenv("LIVE_MONITOR_ID", "01TEST")
    monkeypatch.setenv("STATUS_CHECKIN_KEY", "k")
    sent = []
    monkeypatch.setattr(worker, "post_checkin", lambda *args: sent.append(args))

    async def turn(stop):
        await asyncio.sleep(0.05)
        raise RuntimeError("no broker")

    monkeypatch.setattr(worker, "work_once", turn)
    assert worker.main([]) == 1
    assert not sent


def test_with_a_key_it_checks_in(monkeypatch):
    monkeypatch.setenv("LIVE_MONITOR_ID", "01TEST")
    monkeypatch.setenv("STATUS_CHECKIN_KEY", "k")
    sent, called = [], threading.Event()

    def post(*args):
        sent.append(args)
        called.set()

    monkeypatch.setattr(worker, "post_checkin", post)

    turns = []

    async def turn(stop):
        turns.append(1)
        if len(turns) == 1:
            return  # the first check-in waits for a finished turn
        await asyncio.to_thread(called.wait, 5)
        signal.raise_signal(signal.SIGTERM)
        await asyncio.sleep(0)

    monkeypatch.setattr(worker, "work_once", turn)
    assert worker.main([]) == 0
    assert sent[0] == ("http://status:9000", "01TEST", "k", "dev")
