"""Publish the sandbox desktop into an OpenVidu room as a screen share.

ffmpeg grabs the X display (x11grab) and writes raw I420 frames to a pipe; each
frame goes to a LiveKit VideoSource published with source SCREEN_SHARE.
"""

from __future__ import annotations

import asyncio
import logging
import os

from livekit import rtc

logger = logging.getLogger("jarvis.sandbox.screen")


class ScreenPublisher:
    def __init__(self, display_env: dict[str, str], width: int, height: int, fps: int) -> None:
        self._env = display_env
        self._width = width
        self._height = height
        self._fps = fps
        self._room: rtc.Room | None = None
        self._ffmpeg: asyncio.subprocess.Process | None = None
        self._pump: asyncio.Task | None = None
        self.frames = 0

    @property
    def publishing(self) -> bool:
        return self._pump is not None and not self._pump.done()

    async def start(self, livekit_url: str, token: str) -> None:
        if self.publishing:
            await self.stop()
        room = rtc.Room()

        @room.on("disconnected")
        def _on_disconnected(reason) -> None:  # room deleted or connection lost
            logger.info("screen publisher disconnected: %s", reason)
            if self._room is room:
                asyncio.create_task(self.stop())

        await room.connect(livekit_url, token)
        source = rtc.VideoSource(self._width, self._height, is_screencast=True)
        track = rtc.LocalVideoTrack.create_video_track("jarvis-screen", source)
        options = rtc.TrackPublishOptions(
            source=rtc.TrackSource.SOURCE_SCREENSHARE,
            video_encoding=rtc.VideoEncoding(max_framerate=self._fps, max_bitrate=3_000_000),
            simulcast=False,
        )
        await room.local_participant.publish_track(track, options)
        self._room = room
        self._ffmpeg = await asyncio.create_subprocess_exec(
            "ffmpeg", "-loglevel", "error", "-nostdin",
            "-f", "x11grab", "-draw_mouse", "1",
            "-framerate", str(self._fps),
            "-video_size", f"{self._width}x{self._height}",
            "-i", self._env["DISPLAY"],
            "-pix_fmt", "yuv420p", "-f", "rawvideo", "pipe:1",
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            env={**os.environ, **self._env},
        )
        self._pump = asyncio.create_task(self._pump_frames(source))
        logger.info("publishing %s at %dx%d@%d into room %s", self._env["DISPLAY"],
                    self._width, self._height, self._fps, room.name)

    async def _pump_frames(self, source: rtc.VideoSource) -> None:
        assert self._ffmpeg and self._ffmpeg.stdout
        frame_size = self._width * self._height * 3 // 2
        try:
            while True:
                data = await self._ffmpeg.stdout.readexactly(frame_size)
                frame = rtc.VideoFrame(self._width, self._height,
                                       rtc.VideoBufferType.I420, data)
                source.capture_frame(frame)
                self.frames += 1
        except asyncio.IncompleteReadError:
            err = b""
            if self._ffmpeg.stderr:
                err = await self._ffmpeg.stderr.read()
            logger.warning("screen capture ended: %s", err.decode(errors="replace").strip())

    async def stop(self) -> None:
        if self._ffmpeg and self._ffmpeg.returncode is None:
            self._ffmpeg.terminate()
            try:
                await asyncio.wait_for(self._ffmpeg.wait(), timeout=3)
            except TimeoutError:
                self._ffmpeg.kill()
        if self._pump:
            self._pump.cancel()
        if self._room:
            await self._room.disconnect()
        self._room = self._ffmpeg = self._pump = None
        logger.info("screen publishing stopped")
