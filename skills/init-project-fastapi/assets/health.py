"""GET /health for a worker, on asyncio alone.

It answers `{"status": "ok", "revision": ...}`, which the deploy's verify reads,
and 503 once the loop is stale. Every other request is a 404. One answer per
connection, and a client that sends nothing is dropped after 5 seconds.
"""

import asyncio
import contextlib
import json

from src.core.liveness import Progress

_READ_SECONDS = 5.0


async def serve_health(
    host: str,
    port: int,
    progress: Progress,
    revision: str,
) -> asyncio.Server:
    """Listen on host:port. The caller closes what this returns."""

    async def answer(
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
    ) -> None:
        # A client that hangs up, stalls or sends no end of headers is its own
        # problem, never the worker's.
        try:
            with contextlib.suppress(
                TimeoutError,
                ConnectionError,
                asyncio.IncompleteReadError,
                asyncio.LimitOverrunError,
            ):
                async with asyncio.timeout(_READ_SECONDS):
                    head = await reader.readuntil(b"\r\n\r\n")
                    status, body = _answer(head, progress, revision)
                    payload = json.dumps(body).encode()
                    writer.write(
                        f"HTTP/1.1 {status}\r\nContent-Type: application/json\r\n"
                        f"Content-Length: {len(payload)}\r\n"
                        "Connection: close\r\n\r\n".encode()
                        + payload
                    )
                    await writer.drain()
        finally:
            writer.close()

    return await asyncio.start_server(answer, host, port)


def _answer(head: bytes, progress: Progress, revision: str) -> tuple[str, dict]:
    if not head.startswith((b"GET /health ", b"GET /health?")):
        return "404 Not Found", {"status": "not found"}
    if progress.stale:
        age = round(progress.age_s)
        body = {"status": "stale", "revision": revision, "age_s": age}
        return "503 Service Unavailable", body
    return "200 OK", {"status": "ok", "revision": revision}
