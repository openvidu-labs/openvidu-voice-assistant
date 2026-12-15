"""Compare LLMs for the voice agent: time to first token and to first full sentence,
with Jarvis' real system prompt and tools, streaming, through the OpenAI-compatible API;
and, with --check-tools, whether each model calls the right tool.

    source scripts/dev-config.sh
    agent/.venv/bin/python tests/e2e/llm_bench.py "$JARVIS_LLM_MODEL" --runs 5 --check-tools
    agent/.venv/bin/python tests/e2e/llm_bench.py other --language es --base-url http://localhost:8081/v1
"""

from __future__ import annotations

import argparse
import asyncio
import os
import re
import statistics
import sys
import time
from pathlib import Path

from openai import AsyncOpenAI

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "agent"))
from jarvis import prompts

TOOLS = [
    {"type": "function", "function": {"name": n, "description": d, "parameters": p}}
    for n, d, p in [
        ("show_screen", "Share Jarvis' computer screen with the user.",
         {"type": "object", "properties": {}}),
        ("hide_screen", "Stop sharing Jarvis' computer screen.",
         {"type": "object", "properties": {}}),
        ("start_task", "Start a task on Jarvis' computer, run in the background.",
         {"type": "object", "properties": {"description": {"type": "string"}},
          "required": ["description"]}),
        ("task_status", "Report the state of the tasks.", {"type": "object", "properties": {}}),
        ("cancel_task", "Cancel the running task.", {"type": "object", "properties": {}}),
    ]
]

# Jarvis speaks two languages, with a prompt for each: test data for both.
QUESTIONS = {
    "en": [
        "What is the capital of Italy?",
        "Tell me a fun fact about octopuses.",
        "How many days are there in a leap year?",
    ],
    "es": [
        "¿Cuál es la capital de Italia?",
        "Dime un dato curioso sobre los pulpos.",
        "¿Cuántos días tiene un año bisiesto?",
    ],
}
# Extra request fields, set from --reasoning-effort.
EXTRA: dict = {}
SENTENCE_END = re.compile(r"[.!?¿¡]\s|[.!?]$")


async def one(client: AsyncOpenAI, model: str, texts: prompts.Texts, question: str) -> tuple[float, float, bool]:
    messages = [
        {"role": "system", "content": texts.instructions},
        {"role": "assistant", "content": texts.greeting},
        {"role": "user", "content": question},
    ]
    start = time.perf_counter()
    first = sentence = None
    text = ""
    used_tool = False
    stream = await client.chat.completions.create(
        model=model, messages=messages, tools=TOOLS, stream=True, temperature=0.6,
        max_tokens=200, **EXTRA,
    )
    async for chunk in stream:
        if not chunk.choices:
            continue
        delta = chunk.choices[0].delta
        if delta.tool_calls:
            used_tool = True
        if delta.content:
            now = time.perf_counter() - start
            first = first or now
            text += delta.content
            if sentence is None and len(text) > 15 and SENTENCE_END.search(text):
                sentence = now
    end = time.perf_counter() - start
    return first or end, sentence or end, used_tool


TOOL_CASES = {
    "en": [
        ("Show me your screen, please.", "show_screen"),
        ("Search the web for today's weather in Madrid.", "start_task"),
        ("Stop sharing the screen.", "hide_screen"),
        ("How is that thing I asked for going?", "task_status"),
        ("Open the OpenVidu website and tell me its main headline.", "start_task"),
        ("What is OpenVidu?", None),
        ("What is WebRTC, in one sentence?", None),
    ],
    "es": [
        ("Jarvis, enséñame tu pantalla.", "show_screen"),
        ("Busca en internet qué tiempo hace hoy en Madrid.", "start_task"),
        ("Deja de compartir la pantalla.", "hide_screen"),
        ("¿Cómo va lo que te pedí?", "task_status"),
        ("Abre la web de OpenVidu y dime el titular de la portada.", "start_task"),
        ("¿Qué es OpenVidu?", None),
        ("¿Qué es WebRTC, en una frase?", None),
    ],
}


async def check_tools(client: AsyncOpenAI, model: str, language: str) -> None:
    ok = 0
    cases = TOOL_CASES[language]
    for question, want in cases:
        resp = await client.chat.completions.create(
            model=model, tools=TOOLS, temperature=0.6, **EXTRA,
            messages=[{"role": "system", "content": prompts.texts(language).instructions},
                      {"role": "user", "content": question}],
        )
        msg = resp.choices[0].message
        got = msg.tool_calls[0].function.name if msg.tool_calls else None
        ok += got == want
        if got != want:
            print(f"  {model}: '{question}' -> {got} (expected {want})")
    print(f"{model}: tools {ok}/{len(cases)} correct")


async def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("models", nargs="+")
    p.add_argument("--runs", type=int, default=4)
    p.add_argument("--base-url", default=os.environ.get("JARVIS_LLM_BASE_URL"))
    p.add_argument("--check-tools", action="store_true")
    p.add_argument("--language", choices=prompts.LANGUAGES, default="en")
    # Like the agent: some hosted models need "none"; llama.cpp has reasoning off already,
    # and some templates change behaviour when it is sent.
    p.add_argument("--reasoning-effort", default=os.environ.get("JARVIS_LLM_REASONING_EFFORT") or "omit",
                   help="value, or 'omit'")
    args = p.parse_args()
    if args.reasoning_effort != "omit":
        EXTRA["reasoning_effort"] = args.reasoning_effort
    client = AsyncOpenAI(base_url=args.base_url,
                         api_key=os.environ.get("JARVIS_LLM_API_KEY") or "local")
    if args.check_tools:
        for model in args.models:
            await check_tools(client, model, args.language)
    print(f"{'model':22} {'ttft p50':>9} {'1st sentence p50':>17} {'p90':>6} {'tool misuse':>12}")
    for model in args.models:
        ttft, ttfs, misuse = [], [], 0
        for _ in range(args.runs):
            for q in QUESTIONS[args.language]:
                try:
                    a, b, tool = await one(client, model, prompts.texts(args.language), q)
                except Exception as e:  # noqa: BLE001
                    print(f"{model}: {e}")
                    continue
                ttft.append(a)
                ttfs.append(b)
                misuse += tool  # these questions need no tool
        if not ttfs:
            continue
        ttfs.sort()
        print(f"{model:22} {statistics.median(ttft):9.2f} {statistics.median(ttfs):17.2f} "
              f"{ttfs[int(len(ttfs) * 0.9) - 1]:6.2f} {misuse:>8}/{len(ttfs)}")


if __name__ == "__main__":
    asyncio.run(main())
