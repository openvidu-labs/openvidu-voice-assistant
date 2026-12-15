"""Priority gate in front of llama-server: the voice agent first, Hermes in the gaps.

llama.cpp batches the requests of every slot together and has no priorities: while
Hermes' slot processes a long prompt (a web page it just read, thousands of tokens), a
voice request waits behind it for 10 s or more. The gate forwards two kinds of traffic
to the same server:

    /v1/...              the voice agent: straight through, always.
    /background/v1/...   Hermes: held while a voice request is running and for a moment
                         after, and preempted while it still waits for its first byte
                         (processing its prompt): the gate drops the connection,
                         llama-server cancels the request, and the gate sends it again
                         once the voice is done. llama-server keeps the part of the
                         prompt it had processed, so the retry carries on from there.

Hermes only sees a slower answer. Everything else (GET /health, /props, /v1/models) is
passed through untouched.

    POST /gate/hold?seconds=N   the voice agent announces a request (the user started
                                talking): background work yields now, so the GPU is
                                free when the request comes, instead of finishing the
                                batch it is on (up to ~3 s).
"""

from __future__ import annotations

import asyncio
import logging
import os
import time
from collections.abc import AsyncIterator

import httpx
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, StreamingResponse
from starlette.routing import Route

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("llm-gate")

UPSTREAM = os.environ.get("LLAMA_URL", "http://jarvis-llama:8080")
BACKGROUND = "/background"
# The voice agent calls the model again within a second or two (a tool call, then the
# reply; the next turn): background work waits this long after the last voice request.
GRACE_S = float(os.environ.get("GATE_GRACE_S", "2"))
HOP_BY_HOP = {"host", "content-length", "connection", "transfer-encoding", "keep-alive"}

client = httpx.AsyncClient(base_url=UPSTREAM, timeout=httpx.Timeout(30.0, read=None))


class Gate:
    def __init__(self) -> None:
        self.voice_running = 0
        self.voice_ended_at = 0.0
        self.hold_until = 0.0
        self.clear = asyncio.Event()
        self.clear.set()
        # One event per background request that can still be preempted.
        self.preemptable: set[asyncio.Event] = set()

    def close(self) -> None:
        self.clear.clear()
        for preempt in self.preemptable:
            preempt.set()

    def voice_started(self) -> None:
        self.voice_running += 1
        self.close()

    def hold(self, seconds: float) -> None:
        self.hold_until = time.monotonic() + seconds
        self.close()
        asyncio.get_running_loop().call_later(seconds, self._reopen)

    def voice_ended(self) -> None:
        self.voice_running -= 1
        self.voice_ended_at = time.monotonic()
        if self.voice_running == 0:
            asyncio.get_running_loop().call_later(GRACE_S, self._reopen)

    def _reopen(self) -> None:
        now = time.monotonic()
        if (self.voice_running == 0 and now - self.voice_ended_at >= GRACE_S * 0.99
                and now >= self.hold_until - 0.01):
            self.clear.set()


gate = Gate()


def upstream_request(request: Request, path: str, body: bytes) -> httpx.Request:
    headers = {k: v for k, v in request.headers.items() if k.lower() not in HOP_BY_HOP}
    url = httpx.URL(path=path, query=request.url.query.encode())
    return client.build_request(request.method, url, headers=headers, content=body)


async def open_stream(req: httpx.Request) -> tuple[httpx.Response, AsyncIterator[bytes], bytes]:
    """Send the request and wait for the first byte of the body."""
    resp = await client.send(req, stream=True)
    try:
        chunks = resp.aiter_raw()
        first = await anext(chunks, b"")
    except BaseException:
        await resp.aclose()
        raise
    return resp, chunks, first


def relay(resp: httpx.Response, chunks: AsyncIterator[bytes], first: bytes,
          on_close=None) -> StreamingResponse:
    async def body() -> AsyncIterator[bytes]:
        try:
            if first:
                yield first
            async for chunk in chunks:
                yield chunk
        finally:
            await resp.aclose()
            if on_close:
                on_close()

    headers = {k: v for k, v in resp.headers.items() if k.lower() not in HOP_BY_HOP}
    return StreamingResponse(body(), status_code=resp.status_code, headers=headers)


async def voice(request: Request, path: str, body: bytes) -> StreamingResponse:
    gate.voice_started()
    try:
        resp, chunks, first = await open_stream(upstream_request(request, path, body))
    except BaseException:
        gate.voice_ended()
        raise
    # The gate stays closed until the reply has been generated, not just started.
    return relay(resp, chunks, first, on_close=gate.voice_ended)


async def background(request: Request, path: str, body: bytes) -> StreamingResponse:
    preemptions = 0
    while True:
        await gate.clear.wait()
        preempt = asyncio.Event()
        gate.preemptable.add(preempt)
        sending = asyncio.create_task(open_stream(upstream_request(request, path, body)))
        preempted = asyncio.create_task(preempt.wait())
        try:
            await asyncio.wait({sending, preempted}, return_when=asyncio.FIRST_COMPLETED)
        finally:
            gate.preemptable.discard(preempt)
            preempted.cancel()
        if sending.done():
            resp, chunks, first = sending.result()
            if preemptions:
                log.info("background request done after %d preemption(s)", preemptions)
            return relay(resp, chunks, first)
        # Dropping the connection makes llama-server cancel the request.
        sending.cancel()
        await asyncio.gather(sending, return_exceptions=True)
        preemptions += 1
        log.info("background request preempted by the voice agent")


async def proxy(request: Request) -> StreamingResponse:
    path = request.url.path
    is_background = path.startswith(BACKGROUND + "/")
    if is_background:
        path = path[len(BACKGROUND):]
    body = await request.body()
    if request.method != "POST":  # health, props, model lists: no inference
        resp, chunks, first = await open_stream(upstream_request(request, path, body))
        return relay(resp, chunks, first)
    if is_background:
        return await background(request, path, body)
    return await voice(request, path, body)


async def hold(request: Request) -> JSONResponse:
    seconds = min(max(float(request.query_params.get("seconds", "5")), 0.0), 30.0)
    gate.hold(seconds)
    return JSONResponse({"held_for": seconds})


async def status(_: Request) -> JSONResponse:
    return JSONResponse({"voice_running": gate.voice_running, "background_open": gate.clear.is_set(),
                         "background_waiting_first_byte": len(gate.preemptable)})


app = Starlette(routes=[
    Route("/gate", status),
    Route("/gate/hold", hold, methods=["POST"]),
    Route("/{path:path}", proxy, methods=["GET", "POST", "OPTIONS", "DELETE", "PUT"]),
])
