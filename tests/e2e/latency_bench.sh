#!/usr/bin/env bash
# Latency benchmark: five short questions (no tools) through OpenVidu, then a table
# with the agent's per-turn breakdown and the latency the user actually hears.
#   tests/e2e/latency_bench.sh [out-dir]
set -euo pipefail
cd "$(dirname "$0")/../.."
source scripts/dev-config.sh
out="${1:-.scratch/bench}"
agent/.venv/bin/python tests/e2e/scripted_user.py --out "$out" --reply-timeout 20 \
  --language en \
  --say "Hi Jarvis, how are you?" \
  --say "What is the capital of Italy?" \
  --say "Tell me a fun fact about octopuses." \
  --say "How many days are there in a leap year?" \
  --say "Okay, thank you." >/dev/null 2>&1 || true
jq -r '
  def f: if . == null then "  -  " else (. * 100 | round / 100 | tostring) end;
  ["heard", "agent e2e", "transcr.", "end turn", "llm ttft", "llm 1st sent.", "tts ttfb"],
  ( [.turns, .agent_latency] | transpose[] | select(.[0] != null) |
    [(.[0].latency_s | f), (.[1].end_to_end | f), (.[1].transcription_delay | f),
     (.[1].end_of_turn_delay | f), (.[1].llm_ttft | f), (.[1].llm_ttfs | f), (.[1].tts_ttfb | f)] )
  | @tsv' "$out/report.json" | column -t -s $'\t'
jq -r '[.turns[].latency_s | select(. != null)] | "median heard: \(sort | .[length/2|floor])s over \(length) turns"' "$out/report.json"
