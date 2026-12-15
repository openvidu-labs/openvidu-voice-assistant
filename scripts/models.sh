#!/usr/bin/env bash
# Download the model files of local mode into .models/ (git ignores it):
#
#   scripts/models.sh            Kokoro, plus the LLM chosen by JARVIS_LOCAL_LLM (qwen4)
#   scripts/models.sh qwen3.6    Kokoro, plus Qwen3.6
#
# It first checks that this machine can run them and that they fit on the disk.
# Whisper is not here: the speech service downloads it into a Docker volume on its
# first start. Downloads resume where they stopped.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
DIR="$ROOT/.models"
export JARVIS_MODELS=local JARVIS_LOCAL_LLM="${1:-${JARVIS_LOCAL_LLM:-}}"
[[ -n "$JARVIS_LOCAL_LLM" ]] || unset JARVIS_LOCAL_LLM
# shellcheck source=dev-config.sh
source "$ROOT/scripts/dev-config.sh"
mkdir -p "$DIR"

HF=https://huggingface.co
KOKORO=https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.1
urls=("$KOKORO/kokoro-v1.0.onnx" "$KOKORO/voices-v1.0.bin")
case "$JARVIS_LOCAL_LLM" in
  qwen4)
    # ISTA-DASLab's GSQ-RCO quantization: 3 bits per weight at the base model's
    # accuracy. The second file is the model's n-gram embedding table (22 GB), which
    # stays on disk; llama-server reads it with --ple.
    repo=$HF/ISTA-DASLab/Qwen4-35B-A3B-GSQ-RCO-GGUF/resolve/main
    urls+=("$repo/Qwen4-35B-A3B-GSQ-RCO-IQ3_XXS-00001-of-00002.gguf"
           "$repo/ngram/Qwen4-35B-A3B-ngram-Q8_0.gguf") ;;
  qwen3.6)
    urls+=("$HF/unsloth/Qwen3.6-35B-A3B-GGUF/resolve/main/Qwen3.6-35B-A3B-UD-IQ4_XS.gguf") ;;
esac

"$ROOT/scripts/check-local.sh" --no-files

# Bytes still to download, against the free space.
pending=() need=0
for url in "${urls[@]}"; do
  file="$DIR/${url##*/}"
  if [[ -f "$file" ]]; then
    echo "have  ${url##*/}"
    continue
  fi
  pending+=("$url")
  size="$(curl -fsSIL "$url" | tr -d '\r' | awk 'tolower($1) == "content-length:" { n = $2 } END { print n + 0 }')"
  [[ ! -f "$file.part" ]] || size=$((size - $(stat -c %s "$file.part")))
  need=$((need + size))
done
free="$(df --output=avail -B1 "$DIR" | tail -n1)"
if ((need > free)); then
  echo "error: not enough disk space in .models/: $((need / 1000000000)) GB to download, $((free / 1000000000)) GB free" >&2
  exit 1
fi

for url in ${pending[@]+"${pending[@]}"}; do
  file="$DIR/${url##*/}"
  echo "fetch ${url##*/}"
  curl -fL --retry 5 -C - -o "$file.part" "$url"
  mv "$file.part" "$file"
done
