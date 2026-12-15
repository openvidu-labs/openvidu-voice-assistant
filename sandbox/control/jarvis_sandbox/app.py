"""HTTP control API of Jarvis' computer.

Used by the voice agent; see agent/jarvis/sandbox.py for the client side.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from . import browser, desktop
from .screen import ScreenPublisher
from .tasks import TERMINAL, TaskManager

logger = logging.getLogger("jarvis.sandbox")

WIDTH, HEIGHT = (int(v) for v in os.environ.get("JARVIS_SCREEN_SIZE", "1280x720").split("x"))
FPS = int(os.environ.get("JARVIS_SCREEN_FPS", "15"))

tasks = TaskManager(language=os.environ.get("JARVIS_LANGUAGE", "en"))
screen: ScreenPublisher | None = None


@asynccontextmanager
async def lifespan(_: FastAPI):
    background = [
        asyncio.create_task(desktop.watchdog()),
        asyncio.create_task(browser.follow_active_tab()),
    ]
    if os.environ.get("JARVIS_EXECUTOR_WARM_UP") == "1":
        background.append(asyncio.create_task(tasks.warm_up()))
    yield
    for task in background:
        task.cancel()
    if screen:
        await screen.stop()


app = FastAPI(title="Jarvis sandbox", lifespan=lifespan)


class ScreenStart(BaseModel):
    livekit_url: str
    token: str


class TaskCreate(BaseModel):
    description: str
    language: str | None = None  # es | en; the executor answers in it


@app.get("/health")
async def health() -> dict:
    return {
        "ok": True,
        "desktop": desktop.display_env() is not None,
        "hermes": await tasks.hermes_health(),
        "screen": bool(screen and screen.publishing),
    }


@app.post("/screen/start")
async def screen_start(req: ScreenStart) -> dict:
    global screen
    env = desktop.display_env()
    if env is None and await desktop.ensure_running():
        env = desktop.display_env()
    if env is None:
        raise HTTPException(503, "desktop not running")
    if screen:
        await screen.stop()
    screen = ScreenPublisher(env, WIDTH, HEIGHT, FPS)
    # Joining the room and publishing take a second or two: answer now so the voice
    # agent can confirm at once; the screen appears while it speaks.
    publisher = screen

    async def publish() -> None:
        try:
            await publisher.start(req.livekit_url, req.token)
        except Exception:
            logger.exception("could not publish the screen")
            await publisher.stop()

    asyncio.create_task(publish())
    return {"publishing": "starting"}


@app.post("/screen/stop")
async def screen_stop() -> dict:
    if screen:
        await screen.stop()
    return {"publishing": False}


@app.get("/screen")
async def screen_status() -> dict:
    return {"publishing": bool(screen and screen.publishing),
            "frames": screen.frames if screen else 0}


@app.post("/tasks")
async def task_create(req: TaskCreate) -> dict:
    try:
        task = await tasks.create(req.description, req.language)
    except Exception as e:
        logger.exception("could not start task")
        raise HTTPException(502, f"executor unavailable: {e}") from e
    return task.summary()


@app.get("/tasks/{task_id}")
async def task_get(task_id: str) -> dict:
    task = tasks.get(task_id)
    if not task:
        raise HTTPException(404, "no such task")
    return task.summary()


@app.post("/tasks/{task_id}/cancel")
async def task_cancel(task_id: str) -> dict:
    task = tasks.get(task_id)
    if not task:
        raise HTTPException(404, "no such task")
    await tasks.cancel(task)
    return task.summary()


@app.get("/tasks/{task_id}/events")
async def task_events(task_id: str) -> StreamingResponse:
    task = tasks.get(task_id)
    if not task:
        raise HTTPException(404, "no such task")

    async def stream() -> AsyncIterator[str]:
        queue = tasks.subscribe(task)
        try:
            while True:
                try:
                    event, data = await asyncio.wait_for(queue.get(), timeout=15)
                except TimeoutError:
                    yield ": keepalive\n\n"
                    continue
                yield f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"
                if event in TERMINAL:
                    return
        finally:
            tasks.unsubscribe(task, queue)

    return StreamingResponse(stream(), media_type="text/event-stream")
