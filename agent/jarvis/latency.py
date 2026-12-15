"""Per-turn response latency, from the metrics LiveKit Agents attaches to each message.

For every user turn followed by a spoken reply it reports, in seconds:

    end_to_end           end of the user's speech -> Jarvis starts speaking (agent side)
    transcription_delay  end of speech -> final transcript (includes the VAD silence wait)
    end_of_turn_delay    end of speech -> decision that the user finished their turn
    llm_ttft             LLM request -> first token
    llm_ttfs             LLM request -> first sentence handed to TTS
    tts_ttfb             TTS request -> first audio byte

WebRTC transport and the browser's jitter buffer come on top of end_to_end.
"""

from __future__ import annotations

from typing import Any

from livekit.agents import ChatMessage


class TurnLatency:
    def __init__(self) -> None:
        self._user: dict[str, Any] | None = None

    def on_message(self, msg: ChatMessage) -> dict[str, float] | None:
        """Feed every conversation message; returns a report after each first reply."""
        m = dict(msg.metrics or {})
        if msg.role == "user":
            self._user = m if "stopped_speaking_at" in m else None
            return None
        if msg.role != "assistant" or self._user is None or "started_speaking_at" not in m:
            return None
        user, self._user = self._user, None
        report = {
            "end_to_end": m["started_speaking_at"] - user["stopped_speaking_at"],
            "transcription_delay": user.get("transcription_delay"),
            "end_of_turn_delay": user.get("end_of_turn_delay"),
            "llm_ttft": m.get("llm_node_ttft"),
            "llm_ttfs": m.get("llm_node_ttfs"),
            "tts_ttfb": m.get("tts_node_ttfb"),
        }
        return {k: round(v, 3) for k, v in report.items() if v is not None}
