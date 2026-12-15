import asyncio
import time

import pytest
from livekit import rtc
from livekit.agents import ChatMessage, stt
from livekit.agents.types import NOT_GIVEN

from jarvis.hedged_stt import HedgedSTT
from jarvis.latency import TurnLatency


class FakeSTT(stt.STT):
    """Answers request i after delays[i] seconds."""

    def __init__(self, delays: list[float]) -> None:
        super().__init__(capabilities=stt.STTCapabilities(streaming=False, interim_results=False))
        self.delays = delays
        self.calls = 0

    async def _recognize_impl(self, buffer, *, language=NOT_GIVEN, conn_options):
        i = self.calls
        self.calls += 1
        await asyncio.sleep(self.delays[i])
        return stt.SpeechEvent(
            type=stt.SpeechEventType.FINAL_TRANSCRIPT,
            alternatives=[stt.SpeechData(language="en", text=f"request {i}")],
        )


AUDIO = [rtc.AudioFrame.create(16000, 1, 1600)]


@pytest.mark.asyncio
async def test_fast_answer_sends_one_request():
    inner = FakeSTT([0.05])
    event = await HedgedSTT(inner, hedge_after=0.3).recognize(AUDIO)
    assert event.alternatives[0].text == "request 0"
    assert inner.calls == 1


@pytest.mark.asyncio
async def test_slow_answer_is_overtaken_by_the_backup():
    inner = FakeSTT([2.0, 0.05])
    start = time.perf_counter()
    event = await HedgedSTT(inner, hedge_after=0.1).recognize(AUDIO)
    assert event.alternatives[0].text == "request 1"
    assert inner.calls == 2
    assert time.perf_counter() - start < 0.5


def test_turn_latency_report():
    latency = TurnLatency()
    user = ChatMessage(role="user", content=["hello"], metrics={
        "stopped_speaking_at": 100.0, "transcription_delay": 0.9, "end_of_turn_delay": 1.0})
    assert latency.on_message(user) is None
    reply = ChatMessage(role="assistant", content=["hello"], metrics={
        "started_speaking_at": 102.25, "llm_node_ttft": 0.4, "llm_node_ttfs": 0.5,
        "tts_node_ttfb": 0.3})
    report = latency.on_message(reply)
    assert report == {"end_to_end": 2.25, "transcription_delay": 0.9, "end_of_turn_delay": 1.0,
                      "llm_ttft": 0.4, "llm_ttfs": 0.5, "tts_ttfb": 0.3}
    # A second reply to the same user turn (e.g. after a tool call) is not a new turn.
    assert latency.on_message(reply) is None
