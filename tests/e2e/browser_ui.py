"""Browser test of the web frontend: a real Chromium talks to Jarvis.

The microphone is a WAV file (Chromium's fake capture device) holding the user's
utterances separated by silence; the script opens the web app, presses the start
button and takes screenshots while the conversation runs.

    source scripts/dev-config.sh
    agent/.venv/bin/python tests/e2e/browser_ui.py --url http://localhost:3000 \\
        --say 8 "Jarvis, show me your screen." --say 25 "Open the OpenVidu website." \\
        --shots 20,45,90
"""

from __future__ import annotations

import argparse
import asyncio
import io
import os
import wave
from pathlib import Path

import httpx
from playwright.async_api import async_playwright

SAMPLE_RATE = 24000


async def tts(text: str, voice: str) -> bytes:
    async with httpx.AsyncClient(timeout=60) as http:
        resp = await http.post(
            f"{os.environ['JARVIS_TTS_BASE_URL']}/audio/speech",
            headers={"Authorization": f"Bearer {os.environ['JARVIS_TTS_API_KEY']}"},
            json={"model": os.environ["JARVIS_TTS_MODEL"], "voice": voice, "input": text, "response_format": "pcm"},
        )
        resp.raise_for_status()
        return resp.content


def user_voice(language: str) -> str:
    """With Kokoro, a voice that is not Jarvis'; other models have their own names."""
    if os.environ["JARVIS_TTS_MODEL"] == "kokoro":
        return "ef_dora" if language == "es" else "af_heart"
    return os.environ[f"JARVIS_TTS_VOICE_{language.upper()}"]


async def build_mic(utterances: list[tuple[float, str]], total: float, voice: str,
                    path: Path) -> None:
    """A WAV with each utterance starting at its offset (seconds) and silence around."""
    pcm = bytearray(int(total * SAMPLE_RATE) * 2)
    for offset, text in utterances:
        audio = await tts(text, voice)
        start = int(offset * SAMPLE_RATE) * 2
        pcm[start:start + len(audio)] = audio
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SAMPLE_RATE)
        w.writeframes(bytes(pcm))
    path.write_bytes(buf.getvalue())


async def main(args: argparse.Namespace) -> None:
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    shots = [float(s) for s in args.shots.split(",")]
    utterances = [(float(t), text) for t, text in args.say]  # may be empty
    mic = out / "mic.wav"
    await build_mic(utterances, max(shots) + 5, args.voice, mic)

    async with async_playwright() as p:
        browser = await p.chromium.launch(args=[
            "--use-fake-ui-for-media-stream",
            "--use-fake-device-for-media-stream",
            f"--use-file-for-fake-audio-capture={mic.resolve()}%noloop",
            "--autoplay-policy=no-user-gesture-required",
            # WebGL (the 3D orb) through the software renderer in headless mode.
            "--enable-unsafe-swiftshader",
        ])
        page = await browser.new_page(viewport={"width": args.width, "height": args.height},
                                      color_scheme=args.theme)
        page.on("console", lambda m: m.type == "error" and print(f"[console] {m.text}"))
        await page.goto(args.url)
        await asyncio.sleep(3)  # let WebGL start the 3D orb
        await page.screenshot(path=out / "00-welcome.png")
        # The fake microphone starts playing when the page captures it: the offsets in
        # --say count from the click.
        await page.get_by_role("radio", name="English" if args.lang == "en" else "Español").click()
        await page.locator("button.cta").click()
        # Screenshots and typed chat messages, in time order (seconds from the click).
        actions = [(t, "shot", "") for t in shots] + [(float(t), "type", text) for t, text in args.type]
        elapsed = 0.0
        for t, kind, text in sorted(actions):
            await asyncio.sleep(max(0.0, t - elapsed))
            elapsed = t
            if kind == "type":
                box = page.locator(".chat-input textarea")
                await box.fill(text)
                await box.press("Enter")
                print(f"[typed] {text}", flush=True)
            else:
                name = out / f"{int(t):03d}s.png"
                await page.screenshot(path=name)
                print(f"[shot] {name}", flush=True)
        await browser.close()


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--url", default="http://localhost:3000")
    p.add_argument("--say", nargs=2, action="append", default=[], metavar=("SECONDS", "TEXT"))
    p.add_argument("--type", nargs=2, action="append", default=[], metavar=("SECONDS", "TEXT"),
                   help="type a chat message at that time (repeatable)")
    p.add_argument("--shots", default="10,30,60")
    p.add_argument("--lang", choices=["en", "es"], default="en", help="conversation language")
    p.add_argument("--theme", choices=["light", "dark"], default="light")
    p.add_argument("--width", type=int, default=1440)
    p.add_argument("--height", type=int, default=860)
    p.add_argument("--voice", help="TTS voice for the user (default: another Kokoro voice, or Jarvis' own)")
    p.add_argument("--out", default=".scratch/ui")
    args = p.parse_args()
    args.voice = args.voice or user_voice(args.lang)
    asyncio.run(main(args))
