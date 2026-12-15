#!/usr/bin/env bash
# Start or stop the whole Jarvis demo with one command.
#
#   scripts/demo.sh up [local]  run the models on this machine's GPU (default). Fails if
#                               they do not fit. Needs scripts/models.sh once.
#   scripts/demo.sh up api      use OpenAI-compatible APIs, configured with JARVIS_API_*
#                               variables or the file jarvis.local. No GPU needed.
#   scripts/demo.sh down        stop everything
#   scripts/demo.sh status      health of each piece
#
# Both modes also start OpenVidu Local, the agent (launched by OpenVidu), the sandbox and
# the web app. Then open http://localhost:3000 and press "Talk to Jarvis".
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

usage() { echo "usage: $0 up [local|api] | down | status" >&2; exit 2; }

cmd="${1:-up}"
case "$cmd ${2:-}" in
  "up local" | "up api") export JARVIS_MODELS="$2" ;;
  "up ") ;;  # JARVIS_MODELS, or local
  "down " | "status ") export JARVIS_MODELS=local ;;  # only for the names and ports
  *) usage ;;
esac
# shellcheck source=dev-config.sh
source scripts/dev-config.sh

AGENT_CONFIG=.openvidu/community/agent-jarvis.yaml

api_error() {
  echo "error: API mode cannot start:" >&2
  printf '  - %s\n' "$@" >&2
  echo "See README.md, \"Option B: API mode\"." >&2
  exit 1
}

# Everything set, reachable from a container, and no key turned down.
api_preflight() {
  local problems=() api setting name url key code
  [[ -n "$JARVIS_TTS_VOICE_EN" ]] || problems+=("JARVIS_API_TTS_VOICE_EN is not set")
  for api in LLM STT TTS; do
    for setting in URL KEY MODEL; do
      name="JARVIS_API_${api}_$setting"
      [[ -n "${!name:-}" ]] || problems+=("$name is not set")
    done
  done
  ((${#problems[@]} == 0)) || api_error "${problems[@]}"

  for api in LLM STT TTS; do
    name="JARVIS_${api}_BASE_URL" url="${!name}"
    name="JARVIS_${api}_API_KEY" key="${!name}"
    if [[ "$url" =~ ^https?://(localhost|127\.) ]]; then
      problems+=("JARVIS_API_${api}_URL is $url: inside a container that is the container itself; use an address Docker can reach")
      continue
    fi
    # Not every API lists its models, so only a refusal or no answer at all is an error.
    # The key goes through stdin, out of the process list.
    code="$(printf 'header = "Authorization: Bearer %s"\n' "$key" |
      curl -sS -o /dev/null -m 15 -w '%{http_code}' -K - "${url%/}/models" 2>/dev/null)" || code=000
    case "$code" in
      000) problems+=("JARVIS_API_${api}_URL does not answer: $url") ;;
      401 | 403) problems+=("JARVIS_API_${api}_KEY is not accepted by $url (HTTP $code)") ;;
    esac
  done
  ((${#problems[@]} == 0)) || api_error "${problems[@]}"
}

status() {
  if docker ps --format '{{.Names}}' | grep -qx jarvis-llama; then
    echo "Mode       local"
    printf 'Speech     '; curl -fsS http://localhost:8790/health || printf down; echo
    printf 'LLM        '; curl -fsS http://localhost:8780/health || printf down
    echo " ($(sed -n 's/^  llm_model: "\(.*\)"/\1/p' "$AGENT_CONFIG" 2>/dev/null))"
  else
    echo "Mode       api"
    sed -nE 's/^  (llm|stt|tts)_(base_url|model): /           \1 \2 /p' "$AGENT_CONFIG" 2>/dev/null || true
  fi
  printf 'OpenVidu   '; curl -fsS -o /dev/null -w '%{http_code}\n' http://localhost:7880/ || echo down
  printf 'Agent      '
  if [[ "$(docker logs agent-jarvis 2>&1 | grep -c '"registered worker"')" -gt 0 ]]; then
    echo registered
  else
    echo "not registered"
  fi
  printf 'Sandbox    '; curl -fsS http://localhost:8700/health || echo down
  echo
  printf 'Web        '; curl -fsS "http://localhost:${JARVIS_WEB_PORT:-3000}/api/health" || echo down
  echo
}

up() {
  # Check first: nothing is started when the mode cannot work.
  if [[ "$JARVIS_MODELS" == local ]]; then
    scripts/check-local.sh
  else
    api_preflight
    # Give the GPU back if local mode was running.
    docker compose --profile local rm -sf llm llama speech >/dev/null 2>&1 || true
  fi
  echo "Starting Jarvis in $JARVIS_MODELS mode"
  docker build -q -t "${JARVIS_AGENT_IMAGE:-openvidu-jarvis-agent:dev}" agent >/dev/null
  scripts/openvidu.sh agent on
  scripts/openvidu.sh up
  # The operator reads agent files at startup: restart OpenVidu so it picks up
  # a changed agent-jarvis.yaml or a rebuilt agent image.
  scripts/openvidu.sh restart >/dev/null
  # In local mode, compose starts the speech service, then the LLM (it sizes itself to
  # the GPU memory the speech service leaves), and waits for both.
  if ! docker compose up -d --build --wait; then
    echo "error: the services did not come up; logs: docker compose --profile local logs" >&2
    exit 1
  fi
  echo "Waiting for the services…"
  local ready=false
  for _ in $(seq 1 60); do
    if curl -fsS http://localhost:8700/health 2>/dev/null | grep -q '"desktop":true,"hermes":true' &&
       [[ "$(docker logs agent-jarvis 2>&1 | grep -c '"registered worker"')" -gt 0 ]] &&
       curl -fsS "http://localhost:${JARVIS_WEB_PORT:-3000}/api/health" >/dev/null 2>&1; then
      ready=true
      break
    fi
    sleep 2
  done
  status
  [[ $ready == true ]] ||
    echo "warning: not everything was healthy after 2 minutes: what is marked down above still needs a look." >&2
  echo "Open http://localhost:${JARVIS_WEB_PORT:-3000}"
}

case "$cmd" in
  up) up ;;
  down)
    docker compose --profile local down
    scripts/openvidu.sh down
    ;;
  status) status ;;
esac
