# OpenVidu Jarvis

A real-time voice assistant that lives in an [OpenVidu](https://openvidu.io) room. You talk to
it from the browser. When you ask for something that needs a computer, it does it on its own (a
container with a Linux desktop) and, if you ask, shares its screen with you while it works.

- **OpenVidu 3.10** (Local, Community) is the media server.
- **LiveKit Agents** runs the voice agent: voice detection, transcription, LLM and speech.
- **Hermes Agent** runs the tasks, with its desktop and browser in view.
- **Open models on your own GPU**, or any OpenAI-compatible API: you choose when you start it.

Jarvis and the web app speak English by default, and Spanish if you pick it on the start page.

## Getting started

You need Linux, Docker with Compose, `git` and `curl`. Then choose one of the two modes:

| | [A: Local mode](#option-a-local-mode) | [B: API mode](#option-b-api-mode) |
|---|---|---|
| Where the models run | on this machine | on the APIs you configure |
| Needs | an NVIDIA GPU with 7 GB of free memory, and 23 GB of free RAM | API keys |
| Disk | 38 GB of models and ~15 GB of Docker images | ~6 GB of Docker images |
| Your voice and your tasks | stay on this machine | go to those APIs |

Both also download OpenVidu's own images the first time.

### Option A: Local mode

Everything runs on your GPU: faster-whisper, Kokoro and Qwen4-35B-A3B.

Requirements:

- An NVIDIA GPU with at least **7 GB of memory free** (so an 8 GB card), and its driver.
- At least **23 GB of RAM available**: most of the language model stays in RAM.
- The [NVIDIA Container Toolkit](https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/latest/install-guide.html),
  set up for CDI: `sudo nvidia-ctk cdi generate --output=/etc/cdi/nvidia.yaml`

```bash
scripts/models.sh          # once: download the models into .models/
scripts/demo.sh up local
```

Both commands check first that the models fit on this machine. If they do not, they stop
without downloading or starting anything and tell you what is missing. In that case, use API
mode. `scripts/check-local.sh` runs only the check.

The first start takes a few minutes: it downloads Whisper and compiles GPU kernels. After every
start, Jarvis prepares the task executor in the background for up to a minute. You can talk to
it meanwhile, but a task you ask for in that minute takes longer.

### Option B: API mode

No GPU. Jarvis needs three things, and each one has its own URL, key and model. They can come
from different providers, or all from the same one if it offers all three:

| Piece | Endpoint it must offer |
|---|---|
| **LLM**, with tool calling | `POST {URL}/chat/completions` |
| **STT**, speech to text | `POST {URL}/audio/transcriptions` |
| **TTS**, text to speech | `POST {URL}/audio/speech`, with `response_format: pcm` (24 kHz) |

Put them in `jarvis.local`, a file that git ignores:

```bash
cp jarvis.local.example jarvis.local
```

```bash
# jarvis.local
JARVIS_API_LLM_URL=https://llm.example.com/v1
JARVIS_API_LLM_KEY=your-llm-key
JARVIS_API_LLM_MODEL=model-name

JARVIS_API_STT_URL=https://stt.example.com/v1
JARVIS_API_STT_KEY=your-stt-key
JARVIS_API_STT_MODEL=model-name

JARVIS_API_TTS_URL=https://tts.example.com/v1
JARVIS_API_TTS_KEY=your-tts-key
JARVIS_API_TTS_MODEL=model-name
JARVIS_API_TTS_VOICE_EN=voice-name
```

Or export the same names in your shell; an exported variable wins over the file:

```bash
export JARVIS_API_LLM_KEY=your-llm-key
```

Then start it:

```bash
scripts/demo.sh up api
```

It checks first that nothing is missing, that the endpoints answer and that none of them turns
down its key. Good to know:

- The URL is the base that ends right before `/chat/completions`, usually in `/v1`.
- If one provider serves all three, repeat its URL and key.
- If the LLM thinks before it answers, replies are slow: set
  `JARVIS_API_LLM_REASONING_EFFORT=none`, or the lowest level it accepts.
- `JARVIS_API_TTS_VOICE_ES` is the voice for Spanish. If it is empty, the English one is used.
- Tasks use the LLM's endpoint too. `JARVIS_API_EXECUTOR_MODEL` picks another model for them.
- The server must be reachable from a container: `localhost` will not work.
- The keys are also written to `.openvidu/community/agent-jarvis.yaml`, where OpenVidu reads the
  agent's configuration. Git ignores it, but other users of this machine can read it.

Tested with [NaN](https://api.nan.builders/v1) for all three: LLM `qwen3.6` with reasoning effort
`none`, STT `whisper`, TTS `kokoro` with the voices `bm_george` and `em_alex`, and
`deepseek-v4-flash` for the tasks.

### Try it

Open <http://localhost:3000>, press **Talk to Jarvis** and say, for example:

- "Jarvis, show me your screen."
- "What's the weather like in Madrid today?"
- "Open the OpenVidu documentation and tell me which AI agents it offers."

```bash
scripts/demo.sh status     # which mode is running, and the health of each piece
scripts/demo.sh down       # stop everything
```

To change mode, run `up` with the other one. Going to API mode frees the GPU.

## Configuration

Settings go in `jarvis.local` or in the environment.

| Variable | Default | What for |
|---|---|---|
| `JARVIS_MODELS` | `local` | Mode of `scripts/demo.sh up` when you do not name one: `local` or `api` |
| `JARVIS_LANGUAGE` | `en` | Default language, `en` or `es`. The web app sets it for each session |
| `JARVIS_LOCAL_LLM` | `qwen4` | Local mode: `qwen4` or `qwen3.6` (18 GB to download, but worse at running tasks) |
| `JARVIS_LOCAL_VOICE_EN` / `_ES` | `bm_george` / `em_alex` | Local mode: Kokoro voices |
| `JARVIS_LOCAL_CONTEXT` | `65536` | Local mode: tokens of context, shared by the voice and the tasks |
| `JARVIS_API_*` | | API mode: see above and [jarvis.local.example](jarvis.local.example) |

## Architecture

```
Browser (web/) ──WebRTC──► OpenVidu Local 3.10.0
                                │
         ┌──────────────────────┴──────────────────────┐
   agent-jarvis (agent/)                         jarvis-screen
   launched by OpenVidu                          (published by the sandbox)
   VAD → STT → LLM → TTS                               ▲
         │ HTTP + SSE                                  │ x11grab
         ▼                                             │
   jarvis-sandbox (sandbox/): control API ── Hermes Agent ── Bot Desktop (Xfce + Chromium)

Models in local mode (GPU):
   jarvis-speech (speech/): faster-whisper + Kokoro     ◄── agent
   jarvis-llm (llm/): priority gate                     ◄── agent (/v1), Hermes (/background/v1)
     └─ jarvis-llama: llama-server with Qwen4-35B-A3B
```

More in [docs/PLAN.md](docs/PLAN.md) (plan, decisions and status) and
[docs/LOCAL_MODELS.md](docs/LOCAL_MODELS.md) (local models, measurements and pitfalls).

## Tests

They need [`uv`](https://docs.astral.sh/uv/); the latency benchmark also needs `jq`, and the
browser test a Chromium installed with `agent/.venv/bin/playwright install chromium`.

```bash
(cd agent && uv sync)
agent/.venv/bin/pytest -q tests/unit
```

The end-to-end tests talk to the running demo:

```bash
source scripts/dev-config.sh       # in API mode: export JARVIS_MODELS=api first
# A synthetic user talks to Jarvis through OpenVidu
agent/.venv/bin/python tests/e2e/scripted_user.py \
  --say "Jarvis, show me your screen." --expect-screen --out .scratch/e2e
# A real Chromium uses the web app, with screenshots
agent/.venv/bin/python tests/e2e/browser_ui.py \
  --say 9 "Jarvis, show me your screen." --shots 7,30 --out .scratch/ui
# Latency per turn; latency and tool use of the LLM
tests/e2e/latency_bench.sh
agent/.venv/bin/python tests/e2e/llm_bench.py --check-tools "$JARVIS_LLM_MODEL"
# Voice latency while Hermes keeps the LLM busy (local mode)
agent/.venv/bin/python tests/e2e/llm_priority.py --hold
```

## Licence

[Apache 2.0](LICENSE). The models, and the programs that run them, have their own licences.
