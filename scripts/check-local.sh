#!/usr/bin/env bash
# Can this machine run Jarvis' models? Exits 1 and says why when it cannot.
#
#   scripts/check-local.sh             GPU, memory and model files (scripts/demo.sh up local)
#   scripts/check-local.sh --no-files  GPU and memory only (scripts/models.sh, before downloading)
#
# The limits are strict on purpose. With less memory llama-server would still start, with
# more of the model on the CPU, and Jarvis would just be slow with nothing to say why.
set -euo pipefail
cd "$(dirname "$0")/.."
export JARVIS_MODELS=local
# shellcheck source=dev-config.sh
source scripts/dev-config.sh

llm="$JARVIS_LOCAL_LLM"
case "$llm" in
  # ram: what the whole demo takes, most of it the weights locked in RAM (MiB)
  qwen4)   files=(Qwen4-35B-A3B-GSQ-RCO-IQ3_XXS-00001-of-00002.gguf Qwen4-35B-A3B-ngram-Q8_0.gguf); ram=23000 ;;
  qwen3.6) files=(Qwen3.6-35B-A3B-UD-IQ4_XS.gguf); ram=25000 ;;
esac
# Free GPU memory down to which the measured speed holds (docs/LOCAL_MODELS.md): the
# speech service takes 2.6 GB of it and llama-server the rest.
vram=7000

# What a running demo already uses counts as free: its containers are about to be replaced.
own_pids() {
  local c
  for c in jarvis-speech jarvis-llama; do
    docker top "$c" -eo pid 2>/dev/null | tail -n +2 || true
  done
}

own_vram() {  # MiB
  nvidia-smi --query-compute-apps=pid,used_memory --format=csv,noheader,nounits 2>/dev/null |
    awk -F', *' -v pids="$1" 'BEGIN { n = split(pids, p, /[ \n]+/); for (i = 1; i <= n; i++) own[p[i]] = 1 }
                             own[$1] { sum += $2 } END { print sum + 0 }'
}

own_ram() {  # MiB: what Docker accounts to the containers, plus the locked model file
  [[ -n "$1" ]] || { echo 0; return; }
  {
    docker stats --no-stream --format '{{.Name}} {{.MemUsage}}' 2>/dev/null | grep -E '^(jarvis-|agent-jarvis )' || true
    for pid in $1; do grep '^VmLck:' "/proc/$pid/status" 2>/dev/null || true; done
  } | awk '$1 == "VmLck:" { sum += $2 / 1024; next }
           { n = $2 + 0; sum += $2 ~ /GiB/ ? n * 1024 : $2 ~ /MiB/ ? n : 0 } END { print int(sum) }'
}

problems=() missing=()
pids="$(own_pids)"

if ! command -v nvidia-smi >/dev/null; then
  problems+=("no NVIDIA driver (nvidia-smi not found)")
elif ! free_vram="$(nvidia-smi --query-gpu=memory.free --format=csv,noheader,nounits 2>/dev/null | head -n1)" ||
     [[ ! "$free_vram" =~ ^[0-9]+$ ]]; then
  problems+=("nvidia-smi sees no NVIDIA GPU")
else
  free_vram=$((free_vram + $(own_vram "$pids")))
  ((free_vram >= vram)) ||
    problems+=("not enough GPU memory: $free_vram MiB free, $vram MiB needed (nvidia-smi lists what is using it)")
  if ! compgen -G '/etc/cdi/nvidia*.yaml' >/dev/null && ! compgen -G '/var/run/cdi/nvidia*.yaml' >/dev/null; then
    problems+=("Docker cannot use the GPU: install the NVIDIA Container Toolkit and run
    sudo nvidia-ctk cdi generate --output=/etc/cdi/nvidia.yaml")
  fi
fi

free_ram=$(($(awk '/^MemAvailable:/ { print int($2 / 1024) }' "${JARVIS_MEMINFO:-/proc/meminfo}") + $(own_ram "$pids")))
((free_ram >= ram)) ||
  problems+=("not enough RAM: $free_ram MiB available, $ram MiB needed")

if [[ "${1:-}" != --no-files ]]; then
  for f in kokoro-v1.0.onnx voices-v1.0.bin "${files[@]}"; do
    [[ -f ".models/$f" ]] || missing+=("$f")
  done
fi

if ((${#problems[@]})); then
  {
    echo "error: this machine cannot run Jarvis' models ($llm):"
    printf '  - %s\n' "${problems[@]}"
    echo
    echo "Use API mode instead: it needs no GPU, only an API key for an OpenAI-compatible"
    echo "endpoint. Set it up as README.md explains (\"Option B: API mode\") and run:"
    echo "  scripts/demo.sh up api"
  } >&2
  exit 1
fi
if ((${#missing[@]})); then
  {
    echo "error: model files missing in .models/:"
    printf '  - %s\n' "${missing[@]}"
    echo "Download them with: scripts/models.sh $llm"
  } >&2
  exit 1
fi
echo "Local models fit: $free_vram MiB of GPU memory and $free_ram MiB of RAM available"
