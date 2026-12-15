"""Voice latency while Hermes keeps the local LLM busy (llm/gate.py).

Sends a long prompt on the gate's background lane, as Hermes does after reading a web
page, and while it is being processed a short streamed question on the voice lane.
Prints how long the voice waited for its first token; with --hold, the agent's "user
started talking" signal is sent first, as the agent does.

    agent/.venv/bin/python tests/e2e/llm_priority.py [--hold] [--url http://localhost:8780]
"""

from __future__ import annotations

import argparse
import json
import threading
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def post(url: str, body: dict | None = None):
    data = json.dumps(body).encode() if body is not None else b""
    req = urllib.request.Request(url, data, {"content-type": "application/json"}, method="POST")
    return urllib.request.urlopen(req, timeout=600)


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--url", default="http://localhost:8780")
    p.add_argument("--hold", action="store_true", help="announce the turn like the agent does")
    args = p.parse_args()
    # ~9k tokens of this project's docs; cache_prompt off so every run starts cold.
    text = "".join((ROOT / f).read_text() for f in ("docs/PLAN.md", "docs/LOCAL_MODELS.md")) * 3
    t0 = time.perf_counter()

    def background() -> None:
        post(f"{args.url}/background/v1/chat/completions", {
            "messages": [{"role": "user", "content": text[:30000] + "\nSummarize."}],
            "max_tokens": 1, "cache_prompt": False,
        }).read()
        print(f"background prompt done at {time.perf_counter() - t0:.1f} s")

    worker = threading.Thread(target=background)
    worker.start()
    time.sleep(3)
    if args.hold:  # the user talks for ~1.5 s, then the turn reaches the LLM
        post(f"{args.url}/gate/hold?seconds=8").read()
        time.sleep(1.5)
    sent = time.perf_counter()
    first = None
    with post(f"{args.url}/v1/chat/completions", {
        "messages": [{"role": "user", "content": "What is the capital of Italy? One sentence."}],
        "max_tokens": 30, "stream": True,
    }) as resp:
        for line in resp:
            if line.startswith(b"data: {"):
                choices = json.loads(line[6:])["choices"]
                if first is None and choices and choices[0]["delta"].get("content"):
                    first = time.perf_counter() - sent
    total = time.perf_counter() - sent
    print(f"voice: first token after {first:.2f} s, reply complete after {total:.2f} s")
    worker.join()


if __name__ == "__main__":
    main()
