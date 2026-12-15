"""Scripted user for end-to-end tests: talks to Jarvis through OpenVidu.

Joins a room as a regular participant (dispatching the `jarvis` agent through its
token), waits for Jarvis' greeting, then says each utterance with TTS. It records
Jarvis' audio, transcribes every answer with STT, measures the response latency
and, when Jarvis shares its screen, saves frames of it.

Run with the agent's environment:

    source scripts/dev-config.sh
    agent/.venv/bin/python tests/e2e/scripted_user.py \\
        --say "Hi Jarvis, how are you?" --say "Show me your screen" --expect-screen

Writes a JSON report and audio/frames under --out.
"""

from __future__ import annotations

import argparse
import asyncio
import io
import json
import os
import sys
import time
import uuid
import wave
from dataclasses import dataclass, field
from pathlib import Path

import httpx
from livekit import api, rtc
from livekit.protocol.agent_dispatch import RoomAgentDispatch
from livekit.protocol.room import RoomConfiguration

SAMPLE_RATE = 24000
SILENCE_RMS = 300  # int16 RMS below this counts as silence
# Audio buffered by the microphone source: frames leave about this late.
MIC_QUEUE_MS = 100


def trailing_silence(pcm: bytes, threshold: int = 500) -> float:
    """Seconds of near-silence at the end of int16 mono PCM (TTS pads its output)."""
    data = memoryview(pcm).cast("h")
    i = len(data) - 1
    while i > 0 and abs(data[i]) < threshold:
        i -= 1
    return (len(data) - 1 - i) / SAMPLE_RATE


def samples(frame: rtc.AudioFrame) -> memoryview:
    data = frame.data
    return data if data.format == "h" else memoryview(data).cast("B").cast("h")


def pcm_bytes(frame: rtc.AudioFrame) -> bytes:
    return samples(frame).tobytes()


def rms(frame: rtc.AudioFrame) -> float:
    data = samples(frame)
    if not len(data):
        return 0.0
    return (sum(s * s for s in data[::8]) / max(1, len(data[::8]))) ** 0.5


@dataclass
class Turn:
    said: str
    started_speaking_at: float = 0.0
    finished_speaking_at: float = 0.0
    first_reply_audio_at: float | None = None
    reply_audio: bytearray = field(default_factory=bytearray)
    reply_transcript_stt: str = ""
    agent_text: list[str] = field(default_factory=list)


class _TaskSet(set):
    """Background tasks whose exceptions are printed instead of lost."""

    def add(self, task: asyncio.Task) -> None:  # type: ignore[override]
        super().add(task)
        task.add_done_callback(self._done)

    @staticmethod
    def _done(task: asyncio.Task) -> None:
        if not task.cancelled() and task.exception():
            print(f"[error] background task failed: {task.exception()!r}", flush=True)


class ScriptedUser:
    def __init__(self, args: argparse.Namespace) -> None:
        self.args = args
        self.out = Path(args.out)
        self.out.mkdir(parents=True, exist_ok=True)
        self.room: rtc.Room  # created in run(), inside the event loop
        self.agent_audio_last_voice = 0.0
        self.agent_audio_started = asyncio.Event()
        self.current: Turn | None = None
        self.greeting = bytearray()
        self.agent_text: list[tuple[float, str]] = []
        self.ui_events: list[dict] = []
        self.screen_frames = 0
        self.screen_seen = asyncio.Event()
        self.http = httpx.AsyncClient(timeout=60)

    # ---- models ----------------------------------------------------------------------

    async def tts(self, text: str) -> bytes:
        resp = await self.http.post(
            f"{os.environ['JARVIS_TTS_BASE_URL']}/audio/speech",
            headers={"Authorization": f"Bearer {os.environ['JARVIS_TTS_API_KEY']}"},
            json={"model": os.environ["JARVIS_TTS_MODEL"], "voice": self.args.voice, "input": text,
                  "response_format": "pcm"},
        )
        resp.raise_for_status()
        return resp.content

    async def stt(self, pcm: bytes) -> str:
        if not pcm:
            return ""
        buf = io.BytesIO()
        with wave.open(buf, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(SAMPLE_RATE)
            w.writeframes(pcm)
        resp = await self.http.post(
            f"{os.environ['JARVIS_STT_BASE_URL']}/audio/transcriptions",
            headers={"Authorization": f"Bearer {os.environ['JARVIS_STT_API_KEY']}"},
            data={"model": os.environ["JARVIS_STT_MODEL"], "language": self.args.language},
            files={"file": ("reply.wav", buf.getvalue(), "audio/wav")},
        )
        resp.raise_for_status()
        return resp.json().get("text", "").strip()

    # ---- room ------------------------------------------------------------------------

    def token(self, room_name: str) -> str:
        return (
            api.AccessToken(os.environ["LIVEKIT_API_KEY"], os.environ["LIVEKIT_API_SECRET"])
            .with_identity(f"e2e-user-{uuid.uuid4().hex[:6]}")
            .with_name("E2E user")
            .with_grants(api.VideoGrants(room_join=True, room=room_name))
            .with_room_config(
                RoomConfiguration(agents=[RoomAgentDispatch(
                    agent_name="jarvis",
                    metadata=json.dumps({"language": self.args.language}),
                )])
            )
            .to_jwt()
        )

    async def consume_agent_audio(self, track: rtc.Track) -> None:
        stream = rtc.AudioStream(track, sample_rate=SAMPLE_RATE, num_channels=1)
        async for ev in stream:
            now = time.monotonic()
            loud = rms(ev.frame) > SILENCE_RMS
            if loud:
                self.agent_audio_last_voice = now
                self.agent_audio_started.set()
            turn = self.current
            if turn is None:
                self.greeting.extend(pcm_bytes(ev.frame))
            elif turn.finished_speaking_at:
                if loud and turn.first_reply_audio_at is None:
                    turn.first_reply_audio_at = now
                if turn.first_reply_audio_at is not None:
                    turn.reply_audio.extend(pcm_bytes(ev.frame))

    async def consume_screen(self, track: rtc.Track) -> None:
        stream = rtc.VideoStream(track)
        saved = 0
        async for ev in stream:
            self.screen_frames += 1
            self.screen_seen.set()
            # Save a frame now and then, as PNG, for visual inspection.
            if self.screen_frames in (5, 60, 200) or (
                self.screen_frames % 300 == 0 and saved < 6
            ):
                saved += 1
                self.save_frame(ev.frame, self.out / f"screen-{self.screen_frames:05d}.png")

    @staticmethod
    def save_frame(frame: rtc.VideoFrame, path: Path) -> None:
        from PIL import Image

        rgba = frame.convert(rtc.VideoBufferType.RGBA)
        Image.frombytes("RGBA", (rgba.width, rgba.height), bytes(rgba.data)).save(path)

    async def wait_agent_silent(self, quiet: float, timeout: float) -> None:
        start = time.monotonic()
        while time.monotonic() - start < timeout:
            if time.monotonic() - self.agent_audio_last_voice > quiet:
                return
            await asyncio.sleep(0.1)

    async def run(self) -> dict:
        # Not "jarvis-…": the web server closes those rooms whenever a browser starts a
        # session, and a test must survive someone opening the demo.
        room_name = self.args.room or f"e2e-{uuid.uuid4().hex[:6]}"
        # All model calls happen before joining and after leaving: during the
        # conversation the test must not compete with Jarvis for the GPU or for the
        # simultaneous requests a hosted API allows.
        speech = [await self.tts(text) for text in self.args.say]
        self.room = rtc.Room()
        tasks = _TaskSet()

        @self.room.on("track_subscribed")
        def _on_track(track: rtc.Track, pub: rtc.RemoteTrackPublication,
                      participant: rtc.RemoteParticipant) -> None:
            print(f"[room] subscribed {participant.identity} {track.kind} "
                  f"source={pub.source}", flush=True)
            if track.kind == rtc.TrackKind.KIND_AUDIO:
                tasks.add(asyncio.create_task(self.consume_agent_audio(track)))
            elif track.kind == rtc.TrackKind.KIND_VIDEO:
                tasks.add(asyncio.create_task(self.consume_screen(track)))

        def _on_text(reader: rtc.TextStreamReader, identity: str, topic: str) -> None:
            async def read() -> None:
                text = await reader.read_all()
                if topic == "jarvis.events":
                    self.ui_events.append(json.loads(text))
                    print(f"[ui] {text}", flush=True)
                elif text.strip() and identity.startswith("agent-"):
                    self.agent_text.append((time.monotonic(), text))
                    if self.current is not None:
                        self.current.agent_text.append(text)
            tasks.add(asyncio.create_task(read()))

        self.room.register_text_stream_handler(
            "lk.transcription", lambda r, i: _on_text(r, i, "lk.transcription"))
        self.room.register_text_stream_handler(
            "jarvis.events", lambda r, i: _on_text(r, i, "jarvis.events"))

        await self.room.connect(os.environ["LIVEKIT_URL"], self.token(room_name))
        print(f"[room] joined {room_name} as {self.room.local_participant.identity}", flush=True)

        source = rtc.AudioSource(SAMPLE_RATE, 1, queue_size_ms=MIC_QUEUE_MS)
        track = rtc.LocalAudioTrack.create_audio_track("mic", source)
        await self.room.local_participant.publish_track(
            track, rtc.TrackPublishOptions(source=rtc.TrackSource.SOURCE_MICROPHONE))

        # One pump feeds the microphone: queued speech when there is some, silence
        # otherwise (like a real, quiet user). capture_frame must not run concurrently.
        outgoing: asyncio.Queue[bytes] = asyncio.Queue()
        chunk = SAMPLE_RATE // 100 * 2  # 10 ms of int16 mono

        async def mic_pump() -> None:
            silent = rtc.AudioFrame.create(SAMPLE_RATE, 1, SAMPLE_RATE // 100)
            while True:
                try:
                    data = outgoing.get_nowait()
                    frame = rtc.AudioFrame(data, SAMPLE_RATE, 1, SAMPLE_RATE // 100)
                except asyncio.QueueEmpty:
                    frame = silent
                await source.capture_frame(frame)

        tasks.add(asyncio.create_task(mic_pump()))

        t0 = time.monotonic()
        try:
            await asyncio.wait_for(self.agent_audio_started.wait(), timeout=30)
            print(f"[agent] greeting started after {time.monotonic() - t0:.1f}s", flush=True)
        except TimeoutError:
            print("[agent] no greeting within 30 s", flush=True)
        await self.wait_agent_silent(quiet=1.5, timeout=30)

        turns: list[Turn] = []
        for text, audio in zip(self.args.say, speech):
            turn = Turn(said=text)
            self.current = turn
            turn.started_speaking_at = time.monotonic()
            for i in range(0, len(audio) - chunk + 1, chunk):
                outgoing.put_nowait(audio[i:i + chunk])
            while not outgoing.empty():
                await asyncio.sleep(0.005)
            # The last frame leaves the source buffer MIC_QUEUE_MS later, and the TTS
            # audio ends with silence: the user stopped speaking at this moment.
            turn.finished_speaking_at = (
                time.monotonic() + MIC_QUEUE_MS / 1000 - trailing_silence(audio)
            )
            print(f"[user] said: {text}", flush=True)

            # Wait for the reply to start and finish.
            deadline = time.monotonic() + self.args.reply_timeout
            while turn.first_reply_audio_at is None and time.monotonic() < deadline:
                await asyncio.sleep(0.1)
            if turn.first_reply_audio_at is not None:
                await self.wait_agent_silent(quiet=2.0, timeout=self.args.reply_timeout)
            latency = (turn.first_reply_audio_at - turn.finished_speaking_at
                       if turn.first_reply_audio_at else None)
            print(f"[agent] latency={latency and round(latency, 2)}s "
                  f"reply: {' '.join(turn.agent_text)[:120]}", flush=True)
            turns.append(turn)
            self.current = None

        if self.args.expect_screen:
            try:
                await asyncio.wait_for(self.screen_seen.wait(), timeout=20)
            except TimeoutError:
                pass

        if self.args.linger:
            print(f"[room] lingering {self.args.linger}s", flush=True)
            self.current = Turn(said="(linger)", finished_speaking_at=time.monotonic())
            await asyncio.sleep(self.args.linger)
            linger = self.current
            print(f"[agent] during linger: {' '.join(linger.agent_text)[:200]}", flush=True)
            turns.append(linger)

        await self.room.disconnect()
        for t in turns:
            t.reply_transcript_stt = await self.stt(bytes(t.reply_audio))
        agent_latency = [e for e in self.ui_events if e.get("event") == "latency"]
        report = {
            "room": room_name,
            "agent_latency": agent_latency,
            "greeting_stt": await self.stt(bytes(self.greeting)),
            "turns": [
                {
                    "said": t.said,
                    "latency_s": round(t.first_reply_audio_at - t.finished_speaking_at, 2)
                    if t.first_reply_audio_at else None,
                    "reply_stt": t.reply_transcript_stt,
                    "reply_text": " ".join(t.agent_text),
                }
                for t in turns
            ],
            "screen_frames": self.screen_frames,
            "ui_events": self.ui_events,
        }
        (self.out / "report.json").write_text(json.dumps(report, indent=2, ensure_ascii=False))
        for t in tasks:
            t.cancel()
        await self.http.aclose()
        return report


def user_voice(language: str) -> str:
    """With Kokoro, a voice that is not Jarvis'; other models have their own names."""
    if os.environ["JARVIS_TTS_MODEL"] == "kokoro":
        return "ef_dora" if language.startswith("es") else "af_heart"
    return os.environ[f"JARVIS_TTS_VOICE_{language[:2].upper()}"]


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    p.add_argument("--say", action="append", default=[], help="utterance (repeatable)")
    p.add_argument("--room", help="room name (default: random)")
    p.add_argument("--language", default=os.environ.get("JARVIS_LANGUAGE", "en"))
    p.add_argument("--voice", help="TTS voice for the user (default: another Kokoro voice, or Jarvis' own)")
    p.add_argument("--reply-timeout", type=float, default=30)
    p.add_argument("--expect-screen", action="store_true",
                   help="fail unless a screen-share video track arrives")
    p.add_argument("--linger", type=float, default=0,
                   help="seconds to stay after the last utterance (task results)")
    p.add_argument("--out", default=".scratch/e2e")
    args = p.parse_args()
    args.voice = args.voice or user_voice(args.language)

    report = asyncio.run(ScriptedUser(args).run())
    print(json.dumps(report, indent=2, ensure_ascii=False))
    ok = bool(report["greeting_stt"]) and all(t["reply_stt"] for t in report["turns"]
                                                if t["said"] != "(linger)")
    if args.expect_screen:
        ok = ok and report["screen_frames"] > 0
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
