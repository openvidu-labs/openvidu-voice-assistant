"""Jarvis configuration.

Each setting is read, in order of precedence, from an environment variable
(``JARVIS_<NAME>``), from the ``jarvis:`` section of the agent's OpenVidu
configuration file (``AGENT_CONFIG_FILE``, mounted by OpenVidu when it launches
the agent container) and finally from the defaults below.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, fields
from pathlib import Path

import yaml

AGENT_NAME = "jarvis"


@dataclass(frozen=True)
class Config:
    # Default conversation language (es | en); the web app chooses it per session.
    language: str = "en"
    # One OpenAI-compatible endpoint, key and model for each piece. The defaults are the
    # local services of compose.yaml (llama.cpp and the speech service) as published on
    # the host; scripts/dev-config.sh sets them for both modes. The local servers ignore
    # the key, but the OpenAI client wants one.
    llm_base_url: str = "http://localhost:8780/v1"
    llm_api_key: str = "local"
    llm_model: str = "qwen4-35b-a3b"
    # Sent with every LLM request when set. A hosted model that thinks before answering
    # needs "none" to reply in time; llama.cpp gets reasoning off at the server instead.
    llm_reasoning_effort: str = ""
    # Used when llm_model fails or gives no token within llm_first_token_timeout
    # seconds. A hang, not a slow answer: a hosted model's first token takes ~0.6 s but
    # sometimes 2 s, and switching then costs more than waiting. Empty disables it,
    # which is what a single local GPU wants.
    llm_fallback_model: str = ""
    llm_first_token_timeout: float = 3.0
    # Seconds the local LLM gate (llm/gate.py) holds Hermes back when the user starts
    # talking, so the model is free when their turn reaches it. 0 for a hosted API.
    llm_hold_on_speech: float = 0.0
    stt_base_url: str = "http://localhost:8790/v1"
    stt_api_key: str = "local"
    stt_model: str = "whisper"
    tts_base_url: str = "http://localhost:8790/v1"
    tts_api_key: str = "local"
    tts_model: str = "kokoro"
    # Kokoro voices: a British male for English (Jarvis is British), and a Spanish male.
    tts_voice_en: str = "bm_george"
    tts_voice_es: str = "em_alex"
    tts_speed: float = 1.0
    # Seconds of silence before the user's speech goes to the STT.
    vad_min_silence: float = 0.35
    # Seconds of voice before a sound counts as speech (Silero's default is 0.05). Given a
    # click or a blip of someone else's voice, Whisper does not answer "nothing": it
    # repeats its prompt, and "OpenVidu." showed up in the chat. Short words ("yes",
    # "no") last longer than this.
    vad_min_speech: float = 0.15
    # Seconds at the start of Jarvis' first reply during which the user's audio is
    # replaced by silence, in case it is echo (LiveKit's default is 3). 0 turns it off:
    # browsers cancel echo themselves, and otherwise whatever the user says over the
    # greeting loses its first words.
    aec_warmup: float = 0.0
    # Seconds before a second, backup STT request is sent (see hedged_stt.py).
    stt_hedge_after: float = 1.2
    sandbox_url: str = "http://localhost:8700"
    # LiveKit URL the sandbox's screen publisher uses to reach OpenVidu. It differs
    # from the agent's own LIVEKIT_URL when they run in different networks.
    sandbox_livekit_url: str = "ws://openvidu:7880"

    @classmethod
    def load(cls) -> Config:
        file_values: dict = {}
        config_file = os.environ.get("AGENT_CONFIG_FILE")
        if config_file and Path(config_file).is_file():
            with open(config_file) as f:
                file_values = (yaml.safe_load(f) or {}).get("jarvis", {}) or {}

        values = {}
        for field in fields(cls):
            raw = os.environ.get(f"JARVIS_{field.name.upper()}")
            if raw is None:
                raw = file_values.get(field.name)
            if raw is None or raw == "":
                continue
            if field.type == "float":
                values[field.name] = float(raw)
            else:
                values[field.name] = str(raw)
        return cls(**values)
