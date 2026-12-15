# OpenVidu Jarvis — plan

A demo and a series of posts: a real-time voice assistant that lives in an OpenVidu room, runs tasks
on its own computer (a container with a desktop) and shares its screen when the user asks. The end
goal is for everything to run locally, models included.

## Decisions

| Topic | Decision | Reason |
|---|---|---|
| OpenVidu | 3.10.0, Community, OpenVidu Platform, Local (Development) deployment | It is the latest release, and Platform gives direct access to LiveKit Agents |
| Voice agent | LiveKit Agents 1.9 (Python 3.12), VAD → STT → LLM → TTS pipeline | The framework OpenVidu documents for custom agents |
| Models while iterating (phases 1–4) | NaN's OpenAI-compatible API: `whisper` (STT), `qwen4-35b-a3b` and then `qwen3.6` (voice LLM), `kokoro` (TTS) | Open models, the same ones that would later run locally |
| Start modes | `scripts/demo.sh up local`, the default, or `scripts/demo.sh up api` | Not everybody has the GPU. Local mode refuses to start when the models do not fit, rather than running slowly |
| Local mode | faster-whisper and Kokoro (`speech/`), and ISTA-DASLab's Qwen4-35B-A3B on llama.cpp for both the voice and Hermes | Qwen4 is the one that works best as Hermes' model ([LOCAL_MODELS.md](LOCAL_MODELS.md)) |
| API mode | Any OpenAI-compatible endpoint, with its own URL, key and model for each of LLM, STT and TTS | Many providers only offer the LLM |
| Task executor | Hermes Agent (Nous Research), runs API with SSE events | An open harness with a terminal, a browser over CDP, MCP and a Docker backend |
| Agent's screen | Virtual desktop in the sandbox, captured and published as a screen share by a `jarvis-screen` participant | Full control: it is published and withdrawn on demand |
| Frontend | Vite + React + `@livekit/components-react`, with a minimal token server | Our own interface, designed for the demo |
| Language | English by default, in the code and in Jarvis; Spanish can be picked for each session | The demo and the posts are for everybody; Spanish is kept complete, voice included |
| Configuration and secrets | Environment variables, or `jarvis.local`, which git ignores | No secret in the repository |

## Architecture

```
Browser (web/)  ──WebRTC──►  OpenVidu Local 3.10.0 (LiveKit Server)
  user's microphone                │
  Jarvis' audio + transcript       │
  Jarvis' screen                   │
  task panel                       │
                   ┌───────────────┴────────────────────┐
             agent-jarvis (agent/)                jarvis-screen (sandbox/)
             VAD → STT → LLM → TTS                publishes the desktop
             tools:                                     ▲
              start_task / task_status /                │ X11 capture
              cancel_task / show_screen / hide_screen   │
                   │  HTTP + SSE                         │
                   ▼                                     │
             Sandbox (sandbox/): Hermes Agent ──► virtual desktop
                                                  + Chromium (CDP) + terminal
                   │
             Models: jarvis-speech (faster-whisper + Kokoro) and jarvis-llm
             (priority gate + llama.cpp with Qwen4) on the GPU; or your APIs
```

Separating voice and execution is the central decision: a conversation needs answers in a second or
two, and a task can take minutes. The voice agent hands the work to Hermes, stays available to talk
and reports on it from the events.

## Phases

Each phase ends with something to show and an automated test.

### Phase 0 — Infrastructure
- [x] Repository skeleton, plan, `CLAUDE.md` with the version, edition and product pinned
- [x] `scripts/openvidu.sh`: clones release 3.10.0 of `openvidu-local-deployment` and starts it
- [x] `scripts/dev-config.sh`: exports the configuration

### Phase 1 — Talking to Jarvis
- [x] Voice agent on a hosted API, explicit dispatch (`agent_name="jarvis"`)
- [x] Frontend: join the room, agent's audio, state and transcript
- [x] E2e test: a synthetic participant asks a question and the answer is transcribed

### Phase 2 — Jarvis' computer
- [x] `sandbox/` image: virtual desktop, browser, terminal and control API
- [x] Screen publisher: captures the display and publishes it as a screen share
- [x] `show_screen` / `hide_screen` tools in the agent; the screen takes the centre of the frontend
- [x] E2e test: ask for the screen by voice and check that a video track with content arrives

### Phase 3 — Jarvis does things
- [x] Hermes in the sandbox, with its Bot Desktop (Chromium visible on the desktop)
- [x] `start_task` / `task_status` / `cancel_task` tools; Jarvis announces the result at the end
- [x] Task panel in the frontend (events over a data channel)
- [x] E2e test: a real task from start to finish, watching the screen

### Phase 4 — The OpenVidu way
- [x] Docker image of the agent and `agent-jarvis.yaml`: OpenVidu launches the agent
- [x] The project's `compose.yaml` (sandbox and web) on OpenVidu's network
- [x] A single command to start the demo

### Phase 5 — Local models
Research and measurements in [LOCAL_MODELS.md](LOCAL_MODELS.md).
- [x] Local OpenAI-compatible servers (LLM, STT and TTS), in containers with the GPU, as the default
- [x] GPU memory budget: RTX 5060 Laptop with 8 GB (speech 2.6 GB, LLM 4.4 GB)
- [x] Measure latency against the hosted API
- [x] Hermes on the local model
- [x] Two start modes, local and API, and a check that the local models fit

### Phase 6 — Demo and blog
- [ ] Demo script, recording with Egress and latency metrics

## Status (15 December 2026)

Phases 0 to 5 are done. `scripts/demo.sh up` starts everything, and the demo works from end to end in a
real browser: Jarvis talks, shares its screen when asked, launches tasks in Hermes (which browses in
view) and announces the result aloud. In local mode, with every model on the machine itself, the median
reply takes 2.0–2.1 s and Hermes tasks 10–36 s ([LOCAL_MODELS.md](LOCAL_MODELS.md)).

How the questions the plan left open were solved:

- **Desktop**: there was no need to build it. The `nousresearch/hermes-agent:v1.0.3-desktop` image brings
  Hermes' Bot Desktop (Xvnc + Xfce + visible Chromium). The sandbox starts it and captures it with
  `ffmpeg -f x11grab`.
- **Visible tab**: Hermes opens its tabs in the background on purpose in a local Chrome. The sandbox
  follows Chromium over DevTools and brings the tab it is working on to the front.
- **Task results**: they reach the voice model as a user message with the prefix `[System notice]`. With
  `generate_reply(instructions=...)`, LiveKit adds a `system` message at the end, which Qwen's template does
  not accept, and the model never saw the result.
- **No cloud**: LiveKit Agents' "adaptive" interruption detection calls LiveKit Cloud, so `vad` mode is
  forced.

### Languages

English by default, and Spanish, to choose on the start page. The web app only remembers a language once
the user has picked it. The language travels in the agent's dispatch metadata
(`RoomAgentDispatch.metadata`) and changes the transcription, the prompts, the voice (`bm_george` /
`em_alex` with Kokoro), the fixed phrases, Hermes' instructions and the interface texts
(`agent/jarvis/prompts.py`, `web/src/i18n.tsx`).

Two findings along the way:

- Whisper's prompt must not end in a greeting ("Hi, Jarvis."): Whisper then skips that greeting when the
  user says it.
- LiveKit Agents replaces the user's audio with silence during the first 3 seconds of the agent's first
  sentence (AEC warm-up). If the user talked over the greeting, the start of the sentence was lost. It is
  turned off (`aec_warmup`): the browser already cancels the echo.

### Chat

Besides talking, the user can type. Messages travel as text streams on the `lk.chat` topic, which LiveKit
Agents already treats as a user turn (Jarvis answers aloud, as always). The conversation mixes them with
the transcripts in order of time, and typed ones carry a keyboard icon (`web/src/Transcript.tsx`).

### Interface

- Jarvis' 3D core with Three.js (`web/src/JarvisOrb.tsx`): a sphere deformed by noise in a custom shader, a
  geometric shell, gyroscope rings, particles and bloom. Each state (listening, thinking, speaking) has its
  own colour and rhythm, and Jarvis' voice deforms it in real time.
- Feedback on the user's voice: a halo and ripples around the core, a frequency wave and a ring on the
  microphone button, and "I'm listening" while they talk (`web/src/audio.ts`, `web/src/VoiceDock.tsx`).
- With the screen shared, the screen takes the stage and Jarvis moves to a card in the sidebar.
- The style of openvidu.io ("Two doors" design): light and dark themes, flat surfaces, Lexend and
  Instrument Sans, ink buttons and the brand yellow. The stage is a dark "code window", the same in both
  themes. Colours have a meaning: Platform's cyan for Jarvis, yellow while it thinks and Meet's green for
  the user's voice.

### Latency

It is measured on every turn with the metrics LiveKit Agents attaches to the messages
(`agent/jarvis/latency.py`), and the interface shows the last turn's. `tests/e2e/latency_bench.sh` asks five
short questions and prints the table.

A reply is a chain: the VAD waits for a silence before it considers the sentence finished → the audio goes
to Whisper (not streaming: it starts when the sentence ends) → the end-of-turn detector decides → the LLM
generates until it completes the first sentence → Kokoro synthesizes its first audio → WebRTC takes it to
the browser (~0.3 s).

What improved it on the hosted API used in phases 1–4:

| Stage | Before | After | Change |
|---|---|---|---|
| VAD silence before transcribing | 0.55 s | 0.35 s | `vad_min_silence` |
| Whisper | 0.7–1.3 s, peaks of 5 s | same, peaks cut short | backup request after 1.2 s (`hedged_stt.py`) |
| LLM, first sentence | 0.8–1.0 s (`qwen4-35b-a3b`) | 0.4–0.6 s (`qwen3.6`) | another model, with a fallback if there is no token in 3 s |
| Turns with a tool | 2 LLM calls + waiting for the screen to be published | 1 call + a fixed phrase | fixed confirmations; the screen is published in the background |
| Greeting | LLM call (~2 s) | fixed phrase (~1 s) | `session.say` |
| Retries at the API's limit of simultaneous requests | every 2 s | every 0.25 s | `SessionConnectOptions` |

Result, what the user hears after they stop talking: a **median of 3.3 s → 2.0–2.5 s** when the API responds
normally, with tails of 4–6 s when it is busy. Local mode gets a median of 2.0–2.1 s without those tails.

## Risks

| Risk | Mitigation |
|---|---|
| Accumulated latency of STT + LLM + TTS | Measured since phase 1; TTS sentence by sentence; fast models |
| Integrating Hermes without an interface (approvals, configuration) | Isolated prototype at the start of phase 3; the executor stays behind an interface |
| Publishing video from a container on the Docker network | Tried early, in phase 2 |
| 8 GB of GPU memory for all the local models | Solved in phase 5: a mixture of experts, with the experts that do not fit on the CPU (`--fit`) and locked in RAM. If the machine is too small, local mode refuses to start |
| A single GPU for the voice and Hermes | Two slots in `llama-server` and a priority gate (`llm/gate.py`): Hermes yields the model when the voice needs it. While it works, a voice reply takes 1.6–2.3 s |
| API providers differ in what they accept | Only standard OpenAI fields; `scripts/demo.sh up api` checks the settings, the endpoints and the keys before starting |
