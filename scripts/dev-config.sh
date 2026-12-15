# Configuration for Jarvis. Source it, do not execute it (scripts/demo.sh does it for you):
#
#   source scripts/dev-config.sh                     # local mode (default)
#   JARVIS_MODELS=api source scripts/dev-config.sh   # API mode
#
# What you can set, in the environment or in the file jarvis.local (see
# jarvis.local.example; git ignores it). The environment wins.
#
#   JARVIS_MODELS     local | api
#   JARVIS_LANGUAGE   en | es
#   JARVIS_LOCAL_*    local mode
#   JARVIS_API_*      API mode: one URL, key and model for each of LLM, STT and TTS
#
# Everything else exported here (JARVIS_LLM_BASE_URL, JARVIS_STT_API_KEY...) is derived
# from those and overwritten: it is what the agent, the sandbox and the tests read.
# That keeps the modes apart: API settings never leak into local mode, or back.

_root="$(cd "$(dirname "${BASH_SOURCE[0]:-$0}")/.." && pwd)"

# jarvis.local: KEY=value lines, parsed rather than executed. Names that came from the
# file are remembered, so sourcing this again picks up an edited file.
if [[ -r "$_root/jarvis.local" ]]; then
  _names=""
  while IFS= read -r _line || [[ -n "$_line" ]]; do
    _line="${_line%$'\r'}"
    _line="${_line#export }"
    _key="${_line%%=*}"
    [[ "$_key" != "$_line" ]] || continue
    case "$_key" in
      JARVIS_*[!A-Z0-9_]*) continue ;;
      JARVIS_?*) ;;
      *) continue ;;
    esac
    _value="${_line#*=}"
    case "$_value" in
      \"*\") _value="${_value#\"}"; _value="${_value%\"}" ;;
      \'*\') _value="${_value#\'}"; _value="${_value%\'}" ;;
    esac
    if ! printenv "$_key" >/dev/null || [[ " ${_JARVIS_FROM_FILE:-} " == *" $_key "* ]]; then
      export "$_key=$_value"
      _names="$_names $_key"
    fi
  done < "$_root/jarvis.local"
  export _JARVIS_FROM_FILE="$_names"
  unset _line _key _value _names
fi

# OpenVidu Local (Development) ships these public development credentials.
export LIVEKIT_URL="${LIVEKIT_URL:-ws://localhost:7880}"
export LIVEKIT_API_KEY="${LIVEKIT_API_KEY:-devkey}"
export LIVEKIT_API_SECRET="${LIVEKIT_API_SECRET:-secret}"

export JARVIS_MODELS="${JARVIS_MODELS:-local}"
# Default language; the web app lets the user pick English or Spanish for each session.
export JARVIS_LANGUAGE="${JARVIS_LANGUAGE:-en}"

case "$JARVIS_MODELS" in
  local)
    # llama.cpp (jarvis-llm) and faster-whisper + Kokoro (jarvis-speech) on this machine's
    # NVIDIA GPU: the services of compose.yaml's "local" profile.
    export COMPOSE_PROFILES=local
    # Which model jarvis-llama serves; scripts/models.sh downloads its files to .models/.
    #   qwen4    Qwen4-35B-A3B, ISTA-DASLab GSQ-RCO IQ3_XXS plus its n-gram table
    #   qwen3.6  Qwen3.6-35B-A3B, Unsloth UD-IQ4_XS
    export JARVIS_LOCAL_LLM="${JARVIS_LOCAL_LLM:-qwen4}"
    # JARVIS_LLM_SERVER_ARGS: model-specific llama-server arguments, for compose.yaml.
    case "$JARVIS_LOCAL_LLM" in
      qwen4)
        export JARVIS_LLM_MODEL=qwen4-35b-a3b
        export JARVIS_LLM_SERVER_ARGS="-m /models/Qwen4-35B-A3B-GSQ-RCO-IQ3_XXS-00001-of-00002.gguf --ple /models/Qwen4-35B-A3B-ngram-Q8_0.gguf --reasoning-effort off"
        ;;
      qwen3.6)
        export JARVIS_LLM_MODEL=qwen3.6
        export JARVIS_LLM_SERVER_ARGS="-m /models/Qwen3.6-35B-A3B-UD-IQ4_XS.gguf"
        ;;
      *) echo "error: JARVIS_LOCAL_LLM must be qwen4 or qwen3.6" >&2; return 1 2>/dev/null || exit 1 ;;
    esac
    # As published on the host (compose.yaml); the agent inside OpenVidu reaches them
    # through the Docker network instead (scripts/render-agent-config.sh). The servers
    # ignore the key, but OpenAI clients want one.
    export JARVIS_LLM_BASE_URL=http://localhost:8780/v1 JARVIS_LLM_API_KEY=local
    export JARVIS_STT_BASE_URL=http://localhost:8790/v1 JARVIS_STT_API_KEY=local
    export JARVIS_TTS_BASE_URL=http://localhost:8790/v1 JARVIS_TTS_API_KEY=local
    export JARVIS_STT_MODEL=whisper JARVIS_TTS_MODEL=kokoro
    export JARVIS_TTS_VOICE_EN="${JARVIS_LOCAL_VOICE_EN:-bm_george}"
    export JARVIS_TTS_VOICE_ES="${JARVIS_LOCAL_VOICE_ES:-em_alex}"
    # Reasoning is turned off in llama-server, and a single GPU has no fallback.
    export JARVIS_LLM_REASONING_EFFORT="" JARVIS_LLM_FALLBACK_MODEL=""
    # The agent tells the LLM gate when the user starts talking, so Hermes yields the
    # GPU before the turn reaches the model (llm/gate.py); seconds it holds.
    export JARVIS_LLM_HOLD_ON_SPEECH=8
    # Context of llama-server, shared by its two slots. Doubling it costs a third of the
    # generation speed: the KV cache displaces experts from the GPU.
    export JARVIS_LLM_CONTEXT="${JARVIS_LOCAL_CONTEXT:-65536}"
    # Hermes, in the sandbox container, shares the voice agent's model and server, on
    # the gate's background lane: it yields whenever the voice agent needs the model.
    export JARVIS_EXECUTOR_BASE_URL=http://jarvis-llm:8080/background/v1
    export JARVIS_EXECUTOR_API_KEY=local JARVIS_EXECUTOR_MODEL="$JARVIS_LLM_MODEL"
    # Thinking off: on this hardware a thought costs ~30 tokens/s.
    export JARVIS_EXECUTOR_REASONING=none
    # Hermes gets the server's context size and compresses its history at half of it (its
    # tasks stay at 12-25k tokens). Asking the server only works if it is up at that
    # moment, and Hermes then caches the answer even after the server changes.
    export JARVIS_EXECUTOR_CONTEXT="$JARVIS_LLM_CONTEXT"
    # Process Hermes' long prompt once at startup instead of in the user's first task.
    export JARVIS_EXECUTOR_WARM_UP=1
    ;;
  api)
    # Any OpenAI-compatible API. scripts/demo.sh checks that nothing is missing.
    export COMPOSE_PROFILES=
    export JARVIS_LLM_BASE_URL="${JARVIS_API_LLM_URL:-}" JARVIS_LLM_API_KEY="${JARVIS_API_LLM_KEY:-}"
    export JARVIS_STT_BASE_URL="${JARVIS_API_STT_URL:-}" JARVIS_STT_API_KEY="${JARVIS_API_STT_KEY:-}"
    export JARVIS_TTS_BASE_URL="${JARVIS_API_TTS_URL:-}" JARVIS_TTS_API_KEY="${JARVIS_API_TTS_KEY:-}"
    export JARVIS_LLM_MODEL="${JARVIS_API_LLM_MODEL:-}"
    export JARVIS_STT_MODEL="${JARVIS_API_STT_MODEL:-}" JARVIS_TTS_MODEL="${JARVIS_API_TTS_MODEL:-}"
    export JARVIS_TTS_VOICE_EN="${JARVIS_API_TTS_VOICE_EN:-}"
    export JARVIS_TTS_VOICE_ES="${JARVIS_API_TTS_VOICE_ES:-${JARVIS_API_TTS_VOICE_EN:-}}"
    export JARVIS_LLM_FALLBACK_MODEL="${JARVIS_API_LLM_FALLBACK_MODEL:-}"
    export JARVIS_LLM_REASONING_EFFORT="${JARVIS_API_LLM_REASONING_EFFORT:-}"
    export JARVIS_LLM_HOLD_ON_SPEECH=0
    # Hermes uses the LLM's API, with another model if you want one.
    export JARVIS_EXECUTOR_BASE_URL="$JARVIS_LLM_BASE_URL" JARVIS_EXECUTOR_API_KEY="$JARVIS_LLM_API_KEY"
    export JARVIS_EXECUTOR_MODEL="${JARVIS_API_EXECUTOR_MODEL:-$JARVIS_LLM_MODEL}"
    # Hermes' own defaults, and no hidden warm-up task: it would be billed.
    export JARVIS_EXECUTOR_REASONING="" JARVIS_EXECUTOR_CONTEXT="" JARVIS_EXECUTOR_WARM_UP=0
    ;;
  *) echo "error: JARVIS_MODELS must be local or api, not '$JARVIS_MODELS'" >&2; return 1 2>/dev/null || exit 1 ;;
esac
unset _root

# Sandbox control API, as seen from where the agent runs.
export JARVIS_SANDBOX_URL="${JARVIS_SANDBOX_URL:-http://localhost:8700}"
