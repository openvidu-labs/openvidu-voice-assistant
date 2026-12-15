"""Local speech service for Jarvis: OpenAI-compatible STT and TTS on the GPU.

    POST /v1/audio/transcriptions   faster-whisper (multipart: file, language, prompt)
    POST /v1/audio/speech           Kokoro (JSON: input, voice, speed, response_format)
    GET  /v1/models | /health

The voice agent talks to it through the LiveKit `openai` plugin, exactly as it talks to a
hosted API: swapping one for the other is a base URL.
"""

from __future__ import annotations

import asyncio
import io
import logging
import os
import re
import struct
import time
import wave
from typing import Annotated

import numpy as np
import onnxruntime as ort
import soxr
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import Response, StreamingResponse
from faster_whisper import WhisperModel
from kokoro_onnx import Kokoro
from pydantic import BaseModel

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("speech")

WHISPER_MODEL = os.environ.get("WHISPER_MODEL", "large-v3-turbo")
WHISPER_COMPUTE = os.environ.get("WHISPER_COMPUTE", "int8_float16")
DEVICE = os.environ.get("SPEECH_DEVICE", "cuda")
KOKORO_MODEL = os.environ.get("KOKORO_MODEL", "/models/kokoro-v1.0.onnx")
KOKORO_VOICES = os.environ.get("KOKORO_VOICES", "/models/voices-v1.0.bin")
TTS_RATE = 24000

# Kokoro voice prefix -> espeak language (https://huggingface.co/hexgrad/Kokoro-82M).
VOICE_LANG = {"a": "en-us", "b": "en-gb", "e": "es", "f": "fr-fr", "h": "hi", "i": "it",
              "j": "ja", "p": "pt-br", "z": "cmn"}

log.info("loading whisper %s (%s) on %s", WHISPER_MODEL, WHISPER_COMPUTE, DEVICE)
whisper = WhisperModel(WHISPER_MODEL, device=DEVICE, compute_type=WHISPER_COMPUTE)
# cuDNN's exhaustive search tries every convolution algorithm for every new input
# length: ~50 s at start and stalls on later sentences. Its heuristic is as fast here.
cuda = ("CUDAExecutionProvider", {"cudnn_conv_algo_search": "HEURISTIC"})
providers = [cuda, "CPUExecutionProvider"] if DEVICE == "cuda" else ["CPUExecutionProvider"]
kokoro = Kokoro.from_session(ort.InferenceSession(KOKORO_MODEL, providers=providers), KOKORO_VOICES)

# The first call compiles GPU kernels (~10 s for whisper): pay it at start, not on a
# user turn. Kokoro's warm-up text fills a whole batch (510 phonemes, the most it
# synthesizes at once), so ONNX Runtime reserves its peak memory now: the LLM server,
# started next, takes whatever VRAM is left, and a long sentence later would not fit.
WARM_UP_TEXT = (
    "Hi, I'm Jarvis, the voice assistant built on OpenVidu. I can answer your questions, show "
    "you my screen, and do things on my own computer while we keep talking: open web pages, "
    "look something up, write documents, or run programs. When a task is done I will tell you "
    "how it went, and if you want to watch me work, all you have to do is ask. Everything runs "
    "on this machine, without any cloud service, with open models for speech recognition, "
    "language and speech synthesis, and nothing you say ever leaves this room."
)
t = time.perf_counter()
list(whisper.transcribe(np.zeros(16000, np.float32), language="en")[0])
kokoro.create(WARM_UP_TEXT, voice="bm_george", lang="en-gb")
log.info("warm-up done in %.1f s", time.perf_counter() - t)

app = FastAPI(title="Jarvis speech")

# One inference at a time per model. Each model reserved its peak memory at warm-up;
# two runs of the same model at once need a second set of buffers, and the LLM server
# has taken the rest of the VRAM. Whisper and Kokoro can still overlap.
stt_lock = asyncio.Lock()
tts_lock = asyncio.Lock()


def exit_on_gpu_error(e: Exception) -> None:
    """A CUDA error leaves the model unusable for good: exit so Docker restarts us."""
    if "CUDA" in str(e) or "cuda" in str(e):
        log.critical("GPU error, exiting for a restart: %s", e)
        os._exit(1)


def read_wav(data: bytes) -> np.ndarray:
    """16 kHz mono float32 from a WAV file (what the LiveKit plugin uploads)."""
    try:
        with wave.open(io.BytesIO(data)) as w:
            rate, channels, width = w.getframerate(), w.getnchannels(), w.getsampwidth()
            frames = w.readframes(w.getnframes())
    except wave.Error as e:
        raise HTTPException(415, f"only WAV audio is supported: {e}") from e
    if width != 2:
        raise HTTPException(415, "only 16-bit PCM WAV is supported")
    audio = np.frombuffer(frames, np.int16).astype(np.float32) / 32768
    if channels > 1:
        audio = audio.reshape(-1, channels).mean(axis=1)
    if rate != 16000:
        audio = soxr.resample(audio, rate, 16000)
    return audio


@app.post("/v1/audio/transcriptions")
async def transcriptions(
    file: Annotated[UploadFile, File()],
    model: Annotated[str, Form()] = "whisper",
    language: Annotated[str | None, Form()] = None,
    prompt: Annotated[str | None, Form()] = None,
    response_format: Annotated[str, Form()] = "json",
):
    audio = read_wav(await file.read())

    def transcribe():
        segments, info = whisper.transcribe(
            audio, language=language or None, initial_prompt=prompt or None,
            beam_size=1, vad_filter=False, condition_on_previous_text=False,
        )
        return " ".join(s.text.strip() for s in segments).strip(), info

    t = time.perf_counter()
    async with stt_lock:
        try:
            text, info = await asyncio.to_thread(transcribe)
        except RuntimeError as e:
            exit_on_gpu_error(e)
            raise
    log.info("stt %.1fs audio in %.2fs: %s", len(audio) / 16000, time.perf_counter() - t, text)
    if response_format == "text":
        return Response(text, media_type="text/plain")
    return {"text": text, "language": info.language, "duration": info.duration}


class SpeechRequest(BaseModel):
    input: str
    voice: str = "bm_george"
    model: str = "kokoro"
    speed: float = 1.0
    response_format: str = "pcm"


SENTENCE_END = re.compile(r"(?<=[.!?…])\s+")
SENTENCE_PAUSE = bytes(int(TTS_RATE * 0.25) * 2)  # 16-bit silence, as Kokoro's own streaming


def wav_header(rate: int) -> bytes:
    """Header for a streamed 16-bit mono WAV of unknown length."""
    return (b"RIFF" + struct.pack("<I", 0xFFFFFFFF) + b"WAVEfmt " +
            struct.pack("<IHHIIHH", 16, 1, 1, rate, rate * 2, 2, 16) +
            b"data" + struct.pack("<I", 0xFFFFFFFF))


@app.post("/v1/audio/speech")
async def speech(req: SpeechRequest):
    if req.response_format not in ("pcm", "wav"):
        raise HTTPException(400, "response_format must be pcm or wav")
    lang = VOICE_LANG.get(req.voice[:1], "en-us")

    async def audio():
        if req.response_format == "wav":
            yield wav_header(TTS_RATE)
        t = time.perf_counter()
        # Sentence by sentence, so the first audio leaves as soon as it exists. The lock
        # is held per sentence, never across a yield: a client that goes away mid-stream
        # cannot leave it taken.
        for i, sentence in enumerate(SENTENCE_END.split(req.input.strip())):
            if not sentence:
                continue
            async with tts_lock:
                try:
                    samples, _ = await asyncio.to_thread(
                        kokoro.create, sentence, voice=req.voice, speed=req.speed, lang=lang)
                except RuntimeError as e:
                    exit_on_gpu_error(e)
                    raise
            if i == 0:
                log.info("tts first audio in %.2fs: %s", time.perf_counter() - t, req.input[:60])
            else:
                yield SENTENCE_PAUSE
            yield (np.clip(samples, -1, 1) * 32767).astype(np.int16).tobytes()

    media = "audio/wav" if req.response_format == "wav" else "audio/pcm"
    return StreamingResponse(audio(), media_type=media)


@app.get("/v1/models")
def models():
    return {"object": "list", "data": [{"id": "whisper", "object": "model"},
                                       {"id": "kokoro", "object": "model"}]}


@app.get("/health")
def health():
    return {"ok": True, "device": DEVICE, "whisper": WHISPER_MODEL}
