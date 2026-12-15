"""Tasks executed by Hermes Agent, through its API server's runs API.

Each task is one Hermes run. Its event stream is read once and translated into
Jarvis' own small vocabulary, then fanned out to any number of subscribers (the
voice agent, the activity log on the desktop), with history replay for late
subscribers:

    step       {"tool", "label"}            a tool call started
    completed  {"result"}                   final answer
    failed     {"error"}
    cancelled  {}
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx

logger = logging.getLogger("jarvis.sandbox.tasks")

HERMES_URL = os.environ.get("HERMES_API_URL", "http://127.0.0.1:8642")
HERMES_KEY = os.environ.get("API_SERVER_KEY", "")
ACTIVITY_LOG = Path(os.environ.get("JARVIS_ACTIVITY_LOG", "/tmp/jarvis-activity.log"))

TERMINAL = {"completed", "failed", "cancelled"}

RUN_INSTRUCTIONS = {
    "es": (
        "Eres el ejecutor de tareas de Jarvis, un asistente de voz. Trabajas en un escritorio "
        "Linux que el usuario puede estar viendo en directo: usa el navegador visible y "
        "maximiza las ventanas que abras. Si una web muestra un aviso de cookies, recházalo para "
        "que no tape la página. Para buscar en internet usa DuckDuckGo (https://duckduckgo.com): "
        "Google muestra un captcha a los navegadores automatizados. No pidas aclaraciones, nadie puede responderte: "
        "toma decisiones razonables. Tu respuesta final se leerá en voz alta: escríbela en "
        "español, en texto plano sin markdown, breve (dos a cuatro frases) y con los datos "
        "concretos que se pidieron."
    ),
    "en": (
        "You are the task executor of Jarvis, a voice assistant. You work on a Linux desktop "
        "the user may be watching live: use the visible browser and maximise the windows you "
        "open. If a site shows a cookie banner, reject it so it does not cover the page. "
        "To search the web use DuckDuckGo (https://duckduckgo.com): Google shows automated "
        "browsers a captcha. Do not ask for clarification, nobody can answer: make reasonable decisions. "
        "Your final answer will be read aloud: write it in plain text without markdown, "
        "briefly (two to four sentences), with the concrete facts that were asked for."
    ),
}


@dataclass
class Task:
    id: str
    description: str
    run_id: str = ""
    status: str = "running"
    result: str = ""
    created_at: float = field(default_factory=time.time)
    events: list[tuple[str, dict[str, Any]]] = field(default_factory=list)
    subscribers: set[asyncio.Queue] = field(default_factory=set)

    def summary(self) -> dict[str, Any]:
        steps = [d.get("label", "") for t, d in self.events if t == "step"]
        return {"id": self.id, "description": self.description, "status": self.status,
                "result": self.result, "steps": steps[-10:]}


class TaskManager:
    def __init__(self, language: str = "en") -> None:
        self._tasks: dict[str, Task] = {}
        self._default_language = "es" if language.startswith("es") else "en"
        self._http = httpx.AsyncClient(
            base_url=HERMES_URL, headers={"Authorization": f"Bearer {HERMES_KEY}"},
            timeout=httpx.Timeout(30.0),
        )

    def get(self, task_id: str) -> Task | None:
        return self._tasks.get(task_id)

    async def hermes_health(self) -> bool:
        try:
            return (await self._http.get("/health")).status_code == 200
        except httpx.HTTPError:
            return False

    async def warm_up(self) -> None:
        """Run a trivial task, unseen, as soon as Hermes is up.

        Every Hermes run starts with the same ~12k-token prompt (its system prompt and
        tools). A local model server takes up to a minute with it the first time and then
        keeps it cached, so this moves that wait from the user's first task to startup.
        Local mode only: a hosted API would just bill it.
        """
        while not await self.hermes_health():
            await asyncio.sleep(2)
        lang = self._default_language
        start = time.monotonic()
        for _ in range(3):
            outcome = "no answer"
            try:
                resp = await self._http.post("/v1/runs", json={
                    "input": "Reply with just the word OK. Do not use any tool.",
                    "instructions": RUN_INSTRUCTIONS[lang],
                })
                resp.raise_for_status()
                async with self._http.stream(
                    "GET", f"/v1/runs/{resp.json()['run_id']}/events",
                    timeout=httpx.Timeout(30.0, read=None),
                ) as events:
                    async for line in events.aiter_lines():
                        kind = json.loads(line[5:]).get("event", "") if line.startswith("data:") else ""
                        if kind in ("run.completed", "run.failed", "run.cancelled", "run.interrupted"):
                            outcome = kind
                            break
            except (httpx.HTTPError, json.JSONDecodeError) as e:
                outcome = str(e)
            if outcome == "run.completed":
                logger.info("executor warmed up in %.0f s", time.monotonic() - start)
                return
            logger.warning("executor warm-up: %s", outcome)
            await asyncio.sleep(10)

    async def create(self, description: str, language: str | None = None) -> Task:
        task = Task(id=uuid.uuid4().hex[:8], description=description)
        lang = (language or self._default_language)[:2].lower()
        resp = await self._http.post("/v1/runs", json={
            "input": description,
            "instructions": RUN_INSTRUCTIONS.get(lang, RUN_INSTRUCTIONS[self._default_language]),
        })
        resp.raise_for_status()
        task.run_id = resp.json()["run_id"]
        self._tasks[task.id] = task
        self._activity(f"▶ New task: {description}")
        asyncio.create_task(self._follow(task))
        return task

    async def cancel(self, task: Task) -> None:
        if task.status == "running":
            await self._http.post(f"/v1/runs/{task.run_id}/stop")

    def subscribe(self, task: Task) -> asyncio.Queue:
        queue: asyncio.Queue = asyncio.Queue()
        for item in task.events:
            queue.put_nowait(item)
        if task.status in TERMINAL and not any(t in TERMINAL for t, _ in task.events):
            queue.put_nowait((task.status, {"result": task.result}))
        task.subscribers.add(queue)
        return queue

    def unsubscribe(self, task: Task, queue: asyncio.Queue) -> None:
        task.subscribers.discard(queue)

    def _emit(self, task: Task, event: str, data: dict[str, Any]) -> None:
        task.events.append((event, data))
        for queue in task.subscribers:
            queue.put_nowait((event, data))

    async def _follow(self, task: Task) -> None:
        """Read the Hermes run's SSE stream and translate it."""
        try:
            async with self._http.stream(
                "GET", f"/v1/runs/{task.run_id}/events", timeout=httpx.Timeout(30.0, read=None)
            ) as resp:
                async for line in resp.aiter_lines():
                    if not line.startswith("data:"):
                        continue
                    try:
                        ev = json.loads(line[5:])
                    except json.JSONDecodeError:
                        continue
                    if self._translate(task, ev):
                        return
        except httpx.HTTPError as e:
            logger.warning("lost Hermes run %s: %s", task.run_id, e)
        if task.status == "running":
            self._finish(task, "failed", {"error": "Lost the connection with the executor."})

    def _translate(self, task: Task, ev: dict[str, Any]) -> bool:
        """Handle one Hermes event; return True when the run has ended."""
        kind = ev.get("event", "")
        if kind == "tool.started":
            tool = ev.get("tool", "")
            label = (ev.get("preview") or tool).strip()
            self._activity(f"  • {tool}: {label}")
            self._emit(task, "step", {"tool": tool, "label": label})
        elif kind == "tool.completed" and ev.get("error"):
            self._activity(f"    ✗ {ev.get('tool', '')} failed")
        elif kind == "run.completed":
            result = (ev.get("output") or "").strip()
            self._finish(task, "completed", {"result": result})
            return True
        elif kind == "run.failed":
            self._finish(task, "failed", {"error": ev.get("error") or "Unknown error"})
            return True
        elif kind in ("run.cancelled", "run.interrupted"):
            self._finish(task, "cancelled", {})
            return True
        return False

    def _finish(self, task: Task, status: str, data: dict[str, Any]) -> None:
        task.status = status
        task.result = data.get("result") or data.get("error", "")
        icon = {"completed": "✔", "failed": "✗", "cancelled": "■"}[status]
        self._activity(f"{icon} Task {status}: {task.result[:300]}")
        self._emit(task, status, data)

    @staticmethod
    def _activity(text: str) -> None:
        """Append to the activity log shown in a terminal on the desktop."""
        try:
            with ACTIVITY_LOG.open("a") as f:
                f.write(f"{time.strftime('%H:%M:%S')} {text}\n")
        except OSError:
            pass
