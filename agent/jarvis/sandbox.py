"""Client for the sandbox control API (Jarvis' own computer).

The sandbox exposes a small HTTP API that hides which harness executes tasks:

    GET  /health
    POST /screen/start   {"livekit_url", "token"}   publish the desktop
    POST /screen/stop                                stop publishing it
    POST /tasks          {"description", "language"} -> {"id", ...}
    GET  /tasks/{id}                                 -> task state
    GET  /tasks/{id}/events                          SSE stream of task events
    POST /tasks/{id}/cancel
"""

from __future__ import annotations

import json
import logging
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any

import httpx

logger = logging.getLogger("jarvis.sandbox")


class SandboxUnavailable(Exception):
    pass


@dataclass
class TaskEvent:
    type: str  # started | step | completed | failed | cancelled
    data: dict[str, Any] = field(default_factory=dict)


class SandboxClient:
    def __init__(self, base_url: str) -> None:
        self._base_url = base_url.rstrip("/")
        self._http = httpx.AsyncClient(base_url=self._base_url, timeout=httpx.Timeout(15.0))

    async def aclose(self) -> None:
        await self._http.aclose()

    async def _request(self, method: str, path: str, **kwargs: Any) -> dict[str, Any]:
        try:
            resp = await self._http.request(method, path, **kwargs)
        except httpx.HTTPError as e:
            raise SandboxUnavailable(f"sandbox not reachable at {self._base_url}: {e}") from e
        if resp.status_code >= 400:
            raise SandboxUnavailable(f"sandbox {method} {path} -> {resp.status_code}: {resp.text}")
        return resp.json() if resp.content else {}

    async def health(self) -> dict[str, Any]:
        return await self._request("GET", "/health")

    async def start_screen(self, livekit_url: str, token: str) -> dict[str, Any]:
        return await self._request(
            "POST", "/screen/start", json={"livekit_url": livekit_url, "token": token}
        )

    async def stop_screen(self) -> dict[str, Any]:
        return await self._request("POST", "/screen/stop")

    async def create_task(self, description: str, language: str) -> dict[str, Any]:
        return await self._request(
            "POST", "/tasks", json={"description": description, "language": language}
        )

    async def get_task(self, task_id: str) -> dict[str, Any]:
        return await self._request("GET", f"/tasks/{task_id}")

    async def cancel_task(self, task_id: str) -> dict[str, Any]:
        return await self._request("POST", f"/tasks/{task_id}/cancel")

    async def task_events(self, task_id: str) -> AsyncIterator[TaskEvent]:
        """Yield task events until the task ends. Server-Sent Events, one JSON per event."""
        timeout = httpx.Timeout(15.0, read=None)
        try:
            async with self._http.stream(
                "GET", f"/tasks/{task_id}/events", timeout=timeout
            ) as resp:
                event_type = "message"
                async for line in resp.aiter_lines():
                    if line.startswith("event:"):
                        event_type = line[6:].strip()
                    elif line.startswith("data:"):
                        try:
                            data = json.loads(line[5:].strip())
                        except json.JSONDecodeError:
                            data = {"text": line[5:].strip()}
                        yield TaskEvent(type=event_type, data=data)
                        event_type = "message"
        except httpx.HTTPError as e:
            raise SandboxUnavailable(f"task event stream broken: {e}") from e
