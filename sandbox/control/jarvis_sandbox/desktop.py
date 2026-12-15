"""Keep Hermes' Bot Desktop (Xvnc + Xfce) running and expose its X environment."""

from __future__ import annotations

import asyncio
import logging
import os
from pathlib import Path

logger = logging.getLogger("jarvis.sandbox.desktop")

HERMES_HOME = Path(os.environ.get("HERMES_HOME", "/opt/data"))
ENV_FILE = HERMES_HOME / "bot-desktop" / "env"


def display_env() -> dict[str, str] | None:
    """DISPLAY and XAUTHORITY of the running desktop, as Hermes publishes them."""
    if not ENV_FILE.is_file():
        return None
    env = {}
    for line in ENV_FILE.read_text().splitlines():
        key, sep, value = line.partition("=")
        if sep and key in ("DISPLAY", "XAUTHORITY"):
            env[key] = value
    return env if "DISPLAY" in env else None


async def _hermes(*args: str) -> tuple[int, str]:
    proc = await asyncio.create_subprocess_exec(
        "hermes", *args,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
    )
    out, _ = await proc.communicate()
    return proc.returncode or 0, out.decode(errors="replace").strip()


async def is_running() -> bool:
    code, out = await _hermes("computer-use", "screen", "status")
    return code == 0 and "running on DISPLAY" in out


async def ensure_running() -> bool:
    if await is_running() and display_env():
        return True
    code, out = await _hermes("computer-use", "screen", "start")
    logger.info("starting desktop: %s", out.splitlines()[-1] if out else code)
    for _ in range(20):
        if display_env():
            return True
        await asyncio.sleep(0.5)
    return False


async def watchdog(interval: float = 20) -> None:
    """Start the desktop at boot and restart it if it stops."""
    while True:
        try:
            if not await ensure_running():
                logger.warning("desktop is not running")
        except Exception:
            logger.exception("desktop watchdog failed")
        await asyncio.sleep(interval)
