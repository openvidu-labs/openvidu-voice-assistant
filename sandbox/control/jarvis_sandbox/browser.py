"""Bring the browser tab the agent is working on to the front.

Hermes deliberately opens its tabs in the background in a local Chrome (a person
may be using it). On Jarvis' computer the person is watching, so this follower
polls Chromium's DevTools HTTP endpoint and activates the tab that was just opened
or navigated.
"""

from __future__ import annotations

import asyncio
import logging
import os
from pathlib import Path

import httpx

logger = logging.getLogger("jarvis.sandbox.browser")

PORT_FILE = Path(os.environ.get("HERMES_HOME", "/opt/data")) / "bot-desktop" / (
    "browser-profile/DevToolsActivePort"
)


def _devtools_port() -> int | None:
    try:
        return int(PORT_FILE.read_text().splitlines()[0])
    except (OSError, ValueError, IndexError):
        return None


async def follow_active_tab(interval: float = 0.7) -> None:
    urls: dict[str, str] = {}  # target id -> last seen URL
    port_in_use: int | None = None
    async with httpx.AsyncClient(timeout=2) as http:
        while True:
            await asyncio.sleep(interval)
            port = _devtools_port()
            if port is None:
                continue
            if port != port_in_use:  # a new browser: learn its tabs without reacting
                port_in_use, urls = port, {}
            try:
                targets = (await http.get(f"http://127.0.0.1:{port}/json/list")).json()
            except (httpx.HTTPError, ValueError):
                continue
            pages = [t for t in targets if t.get("type") == "page"]
            if not pages:
                continue
            first_poll = not urls
            changed = [t for t in pages if urls.get(t["id"]) != t.get("url")]
            urls = {t["id"]: t.get("url", "") for t in pages}
            if first_poll or not changed:
                continue
            # /json/list lists the most recently focused tab first.
            target = changed[0] if len(changed) == 1 else changed[-1]
            if target["id"] != pages[0]["id"]:
                try:
                    await http.get(f"http://127.0.0.1:{port}/json/activate/{target['id']}")
                    logger.info("brought tab to front: %s", target.get("url", "")[:120])
                except httpx.HTTPError:
                    pass
