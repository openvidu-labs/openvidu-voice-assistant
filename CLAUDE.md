# OpenVidu Jarvis

This project connects to an OpenVidu 3.10.0 ce deployment, using
OpenVidu Platform (ce: Community edition; Platform: driven through the LiveKit SDKs).
When querying the OpenVidu documentation MCP, always pass version="3.10.0",
and read the answers for that edition and product.

The deployment is OpenVidu Local (Development), cloned at tag 3.10.0 into `.openvidu/`
by `scripts/openvidu.sh`, with its public development credentials (`devkey` / `secret`).

## Layout

- `agent/` — voice agent (LiveKit Agents 1.9, Python 3.12, uv). Launched by OpenVidu from
  `agent-jarvis.yaml`, rendered by `scripts/render-agent-config.sh`.
- `sandbox/` — Jarvis' computer: image on top of `nousresearch/hermes-agent:*-desktop`
  (Hermes Agent + Bot Desktop) plus the control API in `sandbox/control/jarvis_sandbox`.
- `speech/` — local STT and TTS service (faster-whisper + Kokoro on the GPU, OpenAI API).
  The local LLM is `llama-server` from the official llama.cpp image (`compose.yaml`, service
  `llama`), behind the priority gate in `llm/gate.py` (service `llm`, `jarvis-llm`): the voice
  agent uses `/v1`, Hermes `/background/v1` and yields to it. Model files live in `.models/`,
  downloaded by `scripts/models.sh`.
- `web/` — React frontend and token server. The host has no npm: use `web/npm.sh`, which
  runs npm in a `node:26-slim` container.
- `tests/unit` (pytest) and `tests/e2e` (scripted user and browser test against the
  running demo).
- `docs/PLAN.md` — plan, decisions and status; `docs/LOCAL_MODELS.md` — local models,
  measurements and pitfalls.

## Commands

```bash
source scripts/dev-config.sh          # env: models, OpenVidu URL and credentials
scripts/models.sh                     # once: local model files into .models/
scripts/demo.sh up local | up api     # whole demo; web on http://localhost:3000
scripts/demo.sh down | status
scripts/check-local.sh                # do the local models fit on this machine?
agent/.venv/bin/pytest -q tests/unit
agent/.venv/bin/python tests/e2e/scripted_user.py --say "Hi Jarvis" --out .scratch/e2e
agent/.venv/bin/python tests/e2e/browser_ui.py --say 9 "Show me your screen" --shots 7,30
(cd agent && uv run ruff check .)
(cd web && ./npm.sh run build)
```

Agent on the host instead of in OpenVidu (faster iteration): `scripts/openvidu.sh agent off`,
`scripts/openvidu.sh restart`, then `cd agent && .venv/bin/python agent.py dev`.

## Conventions

- English everywhere: code, comments, docs, script output, and the default language of
  Jarvis and the web app. Spanish only in what a Spanish session needs: `ES` in
  `agent/jarvis/prompts.py`, `web/src/i18n.tsx`, `RUN_INSTRUCTIONS` in the sandbox, and
  the test data for it.
- Two start modes. `local` runs the models on the GPU and refuses to start when they do not
  fit (`scripts/check-local.sh`). `api` uses OpenAI-compatible endpoints, with a URL, key
  and model each for LLM, STT and TTS.
- Users set `JARVIS_LOCAL_*` and `JARVIS_API_*`, in the environment or in `jarvis.local`
  (ignored by git; never `.env` files, a local hook blocks shell access to them).
  `scripts/dev-config.sh` derives what the code reads (`JARVIS_LLM_BASE_URL`,
  `JARVIS_STT_API_KEY`, `JARVIS_EXECUTOR_MODEL`...) and overwrites it, so one mode never
  leaks into the other. No secret is ever written to the repository.
- One 8 GB GPU holds the speech service and the LLM: the speech service must start first
  (`llama-server --fit` takes the VRAM it leaves, minus a 768 MB margin the speech service
  needs at runtime). Restarting `jarvis-llama` empties its prompt cache; the sandbox, which
  compose restarts with it, warms Hermes up again.
- Nothing may depend on LiveKit Cloud: e.g. interruption detection is forced to `vad`.
- Scratch output (test reports, screenshots) goes to `.scratch/`, ignored by git.
