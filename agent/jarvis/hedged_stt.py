"""Hedged requests for a non-streaming STT.

Whisper on a shared API usually answers in 0.6-1.0 s, but now and then a request
takes several seconds, and the user waits for all of it. When the first request has
not answered after ``hedge_after`` seconds, the same audio is sent again and the
first answer wins: the occasional slow request stops costing a whole turn.
"""

from __future__ import annotations

import asyncio
import logging

from livekit.agents import APIConnectOptions, stt
from livekit.agents.types import NOT_GIVEN, NotGivenOr
from livekit.agents.utils import AudioBuffer

logger = logging.getLogger("jarvis.stt")


class HedgedSTT(stt.STT):
    def __init__(self, inner: stt.STT, *, hedge_after: float = 1.2) -> None:
        super().__init__(capabilities=inner.capabilities)
        self._inner = inner
        self._hedge_after = hedge_after

    @property
    def model(self) -> str:
        return self._inner.model

    @property
    def provider(self) -> str:
        return self._inner.provider

    async def _recognize_impl(
        self,
        buffer: AudioBuffer,
        *,
        language: NotGivenOr[str] = NOT_GIVEN,
        conn_options: APIConnectOptions,
    ) -> stt.SpeechEvent:
        def request() -> asyncio.Task[stt.SpeechEvent]:
            return asyncio.create_task(
                self._inner.recognize(buffer, language=language, conn_options=conn_options)
            )

        pending = {request()}
        done, _ = await asyncio.wait(pending, timeout=self._hedge_after)
        if not done:
            logger.info("STT slower than %.1f s: sending a backup request", self._hedge_after)
            pending.add(request())

        error: BaseException | None = None
        while pending:
            done, pending = await asyncio.wait(pending, return_when=asyncio.FIRST_COMPLETED)
            for task in done:
                if task.exception() is None:
                    for other in pending:
                        other.cancel()
                    return task.result()
                error = task.exception()
        assert error is not None
        raise error

    def prewarm(self) -> None:
        """Open the connection to the STT service before the first request.

        AgentSession calls this when the session starts. The OpenAI STT plugin has no
        prewarm of its own, so its first transcription would pay for DNS and TLS."""
        self._inner.prewarm()
        client = getattr(self._inner, "_client", None)  # the plugin's OpenAI client
        if client is not None:
            # Keep a reference: the event loop holds tasks only weakly.
            self._prewarm_task = asyncio.ensure_future(client.models.list())
            self._prewarm_task.add_done_callback(lambda t: t.cancelled() or t.exception())

    async def aclose(self) -> None:
        await self._inner.aclose()
