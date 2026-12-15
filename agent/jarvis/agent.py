"""Jarvis voice agent: LiveKit Agents worker for OpenVidu."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import random
import time
from typing import Any

import httpx
from livekit import api, rtc
from livekit.agents import (
    NOT_GIVEN,
    Agent,
    AgentServer,
    AgentSession,
    APIConnectOptions,
    APIError,
    ChatMessage,
    ConversationItemAddedEvent,
    JobContext,
    JobProcess,
    RunContext,
    SessionConnectOptions,
    ToolResult,
    TurnHandlingOptions,
    UserInputTranscribedEvent,
    UserStateChangedEvent,
    function_tool,
    room_io,
)
from livekit.agents import llm as lk_llm
from livekit.plugins import openai, silero
from livekit.plugins.turn_detector.multilingual import MultilingualModel

from . import prompts
from .config import AGENT_NAME, Config
from .hedged_stt import HedgedSTT
from .latency import TurnLatency
from .sandbox import SandboxClient, SandboxUnavailable

logger = logging.getLogger("jarvis")

# Topic of the text messages that tell the web frontend about tasks and the screen.
UI_TOPIC = "jarvis.events"
SCREEN_IDENTITY = "jarvis-screen"
# Seconds a vanished user has to reconnect before the session ends.
USER_GRACE_S = 20


class Jarvis(Agent):
    def __init__(
        self, cfg: Config, ctx: JobContext, sandbox: SandboxClient, language: str
    ) -> None:
        self._t = prompts.texts(language)
        super().__init__(instructions=self._t.instructions)
        self._language = language
        self._cfg = cfg
        self._ctx = ctx
        self._sandbox = sandbox
        self._tasks: dict[str, dict[str, Any]] = {}
        self._watchers: set[asyncio.Task] = set()

    async def on_enter(self) -> None:
        # A fixed greeting: no LLM round trip, so Jarvis speaks as soon as it joins.
        # (generate_reply(instructions=...) would also add a second system message
        # right after the instructions, which some chat templates reject.)
        self.session.say(self._t.greeting)

    # ---- UI events -------------------------------------------------------------------

    async def _notify_ui(self, event: str, **data: Any) -> None:
        payload = json.dumps({"event": event, "ts": time.time(), **data}, ensure_ascii=False)
        try:
            await self._ctx.room.local_participant.send_text(payload, topic=UI_TOPIC)
        except Exception:
            logger.exception("could not send UI event %s", event)

    def _confirm(self, phrases: tuple[str, ...], output: str) -> ToolResult:
        """Confirm a tool action with a short fixed phrase instead of a second LLM call:
        the reply starts as soon as the tool returns."""
        self.session.say(random.choice(phrases))
        return ToolResult(output, reply_required=False)

    # ---- Screen ----------------------------------------------------------------------

    @function_tool()
    async def show_screen(self, context: RunContext) -> str | ToolResult:
        """Share Jarvis' computer screen with the user, so they can watch what Jarvis does.
        Use it only when the user asks to see the screen or what you are doing."""
        token = (
            api.AccessToken(
                os.environ["LIVEKIT_API_KEY"], os.environ["LIVEKIT_API_SECRET"]
            )
            .with_identity(SCREEN_IDENTITY)
            .with_name(self._t.screen_name)
            .with_attributes({"jarvis.role": "screen"})
            .with_grants(
                api.VideoGrants(
                    room_join=True,
                    room=self._ctx.room.name,
                    can_publish=True,
                    can_subscribe=False,
                    can_publish_data=False,
                    can_publish_sources=["screen_share"],
                )
            )
            .to_jwt()
        )
        try:
            await self._sandbox.start_screen(self._cfg.sandbox_livekit_url, token)
        except SandboxUnavailable as e:
            logger.warning("show_screen failed: %s", e)
            return self._t.computer_unavailable
        await self._notify_ui("screen", sharing=True)
        return self._confirm(self._t.screen_shown, "The screen is being shared.")

    @function_tool()
    async def hide_screen(self, context: RunContext) -> str | ToolResult:
        """Stop sharing Jarvis' computer screen with the user.
        Use it only when the user asks to stop sharing or hide the screen, never to start or
        prepare a task: tasks run with the screen shared."""
        try:
            await self._sandbox.stop_screen()
        except SandboxUnavailable as e:
            logger.warning("hide_screen failed: %s", e)
            return self._t.hide_failed
        await self._notify_ui("screen", sharing=False)
        return self._confirm(self._t.screen_hidden, "The screen is no longer shared.")

    # ---- Tasks -----------------------------------------------------------------------

    @function_tool()
    async def start_task(self, context: RunContext, description: str) -> str | ToolResult:
        """Start a task on Jarvis' computer, run in the background by an executor agent that
        can use a terminal, a web browser and files. Returns immediately; the result arrives
        later.

        Args:
            description: Complete, self-contained description of what to do and what to report
                back, in the user's language. Include every detail the user gave.
        """
        try:
            task = await self._sandbox.create_task(description, self._language)
        except SandboxUnavailable as e:
            logger.warning("start_task failed: %s", e)
            return self._t.computer_unavailable
        task_id = task["id"]
        self._tasks[task_id] = {"id": task_id, "description": description, "status": "running"}
        await self._notify_ui("task", id=task_id, status="running", description=description)
        watcher = asyncio.create_task(self._watch_task(task_id))
        self._watchers.add(watcher)
        watcher.add_done_callback(self._watchers.discard)
        return self._confirm(
            self._t.task_started,
            f"Task {task_id} started; it runs in the background and its result will "
            "arrive later.",
        )

    @function_tool()
    async def task_status(self, context: RunContext) -> str:
        """Report the state, recent steps and results of the tasks started in this
        conversation."""
        if not self._tasks:
            return self._t.no_tasks
        return json.dumps(list(self._tasks.values()), ensure_ascii=False)

    @function_tool()
    async def cancel_task(self, context: RunContext) -> str:
        """Cancel the task that is currently running."""
        running = [t for t in self._tasks.values() if t["status"] == "running"]
        if not running:
            return self._t.no_running_task
        for task in running:
            try:
                await self._sandbox.cancel_task(task["id"])
            except SandboxUnavailable as e:
                logger.warning("cancel_task failed: %s", e)
                return self._t.cancel_failed
        return self._t.cancel_requested

    async def cancel_running_tasks(self) -> None:
        """Stop this session's tasks: nobody is left to hear their results, and on a
        local GPU they would slow down the next session."""
        for task in self._tasks.values():
            if task["status"] == "running":
                try:
                    await self._sandbox.cancel_task(task["id"])
                    logger.info("cancelled task %s: the session ended", task["id"])
                except SandboxUnavailable as e:
                    logger.warning("could not cancel task %s: %s", task["id"], e)

    async def _watch_task(self, task_id: str) -> None:
        task = self._tasks[task_id]
        steps: list[str] = task.setdefault("steps", [])
        try:
            async for ev in self._sandbox.task_events(task_id):
                if ev.type == "step":
                    label = ev.data.get("label") or ev.data.get("tool", "")
                    steps.append(label)
                    del steps[:-5]
                    await self._notify_ui("task_step", id=task_id, **ev.data)
                elif ev.type in ("completed", "failed", "cancelled"):
                    task["status"] = ev.type
                    task["result"] = ev.data.get("result") or ev.data.get("error", "")
                    await self._notify_ui("task", id=task_id, status=ev.type, **ev.data)
                    await self._announce(task)
                    return
        except SandboxUnavailable as e:
            logger.warning("lost task %s: %s", task_id, e)
            task["status"] = "failed"
            task["result"] = self._t.connection_lost
            await self._notify_ui("task", id=task_id, status="failed", error=task["result"])
            await self._announce(task)

    async def _announce(self, task: dict[str, Any]) -> None:
        """Tell the user how a task ended, without talking over them."""
        session = self.session
        for _ in range(40):  # up to ~20 s waiting for the user to finish speaking
            if session.user_state != "speaking":
                break
            await asyncio.sleep(0.5)
        result = (task.get("result") or "")[:4000]
        if task["status"] == "completed":
            note = self._t.task_completed.format(description=task["description"], result=result)
        elif task["status"] == "cancelled":
            note = self._t.task_cancelled
        else:
            note = self._t.task_failed.format(description=task["description"], result=result)
        # Delivered as a user-role message: generate_reply(instructions=...) appends a
        # system message at the end of the conversation, which chat templates such as
        # Qwen's do not accept, so the model never saw the result.
        # No tools: the model sometimes answered a finished task by hiding the screen,
        # and the user never heard the result.
        session.generate_reply(user_input=f"{self._t.note_prefix} {note}", tool_choice="none")


async def _warm_up_llm(llm: openai.LLM, agent: Agent) -> None:
    """Send the system prompt and tools to the model before the user's first turn.

    A local server keeps the processed prompt in its cache, and the first turn then
    only adds the user's words. Cold, the prompt takes seconds (more right after the
    server starts), which would land on the first reply."""
    chat_ctx = lk_llm.ChatContext()
    chat_ctx.add_message(role="system", content=agent.instructions)
    chat_ctx.add_message(role="user", content="Hello")
    start = time.perf_counter()
    try:
        async with llm.chat(
            chat_ctx=chat_ctx, tools=list(agent.tools), extra_kwargs={"max_tokens": 1}
        ) as stream:
            async for _ in stream:
                pass
    except APIError as e:  # only an optimisation
        logger.warning("LLM warm-up failed: %s", e)
        return
    logger.info("LLM warm-up took %.2f s", time.perf_counter() - start)


def _hold_llm_while_user_speaks(session: AgentSession, cfg: Config, ctx: JobContext) -> None:
    """Tell the local LLM gate the user is talking, so Hermes yields the GPU before
    their turn reaches the model instead of after the batch it is processing."""
    url = cfg.llm_base_url.removesuffix("/").removesuffix("/v1") + "/gate/hold"
    http = httpx.AsyncClient(timeout=2.0)
    pending: set[asyncio.Task] = set()

    async def hold(seconds: float) -> None:
        try:
            await http.post(url, params={"seconds": seconds})
        except httpx.HTTPError as e:
            logger.debug("LLM gate hold failed: %s", e)

    @session.on("user_state_changed")
    def _on_user_state(ev: UserStateChangedEvent) -> None:
        # While they speak, and briefly after: transcription and the end-of-turn
        # decision come before the LLM request, which then keeps the gate closed.
        if ev.new_state == "speaking":
            seconds = cfg.llm_hold_on_speech
        elif ev.new_state == "listening" and ev.old_state == "speaking":
            seconds = 3.0
        else:
            return
        task = asyncio.create_task(hold(seconds))
        pending.add(task)
        task.add_done_callback(pending.discard)

    ctx.add_shutdown_callback(http.aclose)


server = AgentServer()


def prewarm(proc: JobProcess) -> None:
    # The STT is not streaming: it only gets the audio once the VAD has seen this much
    # silence, so this wait adds straight to every reply (Silero's default is 0.55 s).
    # A shorter wait can split a sentence at a pause; the end-of-turn model then waits
    # for the rest.
    cfg = Config.load()
    proc.userdata["vad"] = silero.VAD.load(
        min_silence_duration=cfg.vad_min_silence,
        min_speech_duration=cfg.vad_min_speech,
    )


server.setup_fnc = prewarm


@server.rtc_session(agent_name=AGENT_NAME)
async def entrypoint(ctx: JobContext) -> None:
    cfg = Config.load()
    # The web app puts the conversation language in the dispatch metadata.
    try:
        metadata = json.loads(ctx.job.metadata or "{}")
    except json.JSONDecodeError:
        metadata = {}
    language = prompts.normalize(metadata.get("language"), default=cfg.language)
    t = prompts.texts(language)
    ctx.log_context_fields = {"room": ctx.room.name, "language": language}
    sandbox = SandboxClient(cfg.sandbox_url)

    def make_llm(model: str) -> openai.LLM:
        return openai.LLM(
            model=model,
            base_url=cfg.llm_base_url,
            api_key=cfg.llm_api_key,
            reasoning_effort=cfg.llm_reasoning_effort or NOT_GIVEN,
            temperature=0.6,
        )

    primary_llm = make_llm(cfg.llm_model)
    llm: lk_llm.LLM = primary_llm
    if cfg.llm_fallback_model:
        llm = lk_llm.FallbackAdapter(
            [primary_llm, make_llm(cfg.llm_fallback_model)],
            first_token_timeout=cfg.llm_first_token_timeout,
            attempt_timeout=10.0,
        )
    stt = openai.STT(
        model=cfg.stt_model,
        base_url=cfg.stt_base_url,
        api_key=cfg.stt_api_key,
        language=language,
        prompt=t.stt_prompt,
        use_realtime=False,
    )
    stt = HedgedSTT(stt, hedge_after=cfg.stt_hedge_after)
    tts = openai.TTS(
        model=cfg.tts_model,
        voice=cfg.tts_voice_en if language == "en" else cfg.tts_voice_es,
        speed=cfg.tts_speed,
        base_url=cfg.tts_base_url,
        api_key=cfg.tts_api_key,
        response_format="pcm",
    )

    # Hosted APIs limit the simultaneous requests of a key, and Hermes may share it. A request turned away frees up within tenths of a second, so retry
    # quickly instead of LiveKit's default 2 s wait, which lands straight on the reply.
    quick_retry = APIConnectOptions(max_retry=4, retry_interval=0.25, timeout=10.0)
    session = AgentSession(
        stt=stt,
        llm=llm,
        tts=tts,
        conn_options=SessionConnectOptions(
            stt_conn_options=quick_retry,
            llm_conn_options=quick_retry,
            tts_conn_options=quick_retry,
        ),
        vad=ctx.proc.userdata["vad"],
        aec_warmup_duration=cfg.aec_warmup or None,
        turn_handling=TurnHandlingOptions(
            # Local end-of-turn model (runs on CPU inside the agent).
            turn_detection=MultilingualModel(),
            # Plain VAD interruptions: the "adaptive" mode calls a LiveKit Cloud
            # service, and everything here must work without the cloud.
            interruption={"mode": "vad"},
        ),
    )

    @session.on("user_input_transcribed")
    def _on_transcript(ev: UserInputTranscribedEvent) -> None:
        if ev.is_final:
            logger.info("user transcript: %s", ev.transcript)

    if cfg.llm_hold_on_speech > 0:
        _hold_llm_while_user_speaks(session, cfg, ctx)

    turn_latency = TurnLatency()

    @session.on("conversation_item_added")
    def _on_item(ev: ConversationItemAddedEvent) -> None:
        if not isinstance(ev.item, ChatMessage):
            return
        report = turn_latency.on_message(ev.item)
        if report:
            logger.info("turn latency %s", json.dumps(report))
            payload = json.dumps({"event": "latency", "ts": time.time(), **report})
            asyncio.create_task(
                ctx.room.local_participant.send_text(payload, topic=UI_TOPIC)
            )

    jarvis = Jarvis(cfg, ctx, sandbox, language)
    # Runs while the room connects and Jarvis greets the user.
    warm_up = asyncio.create_task(_warm_up_llm(primary_llm, jarvis))

    async def _stop_warm_up() -> None:
        warm_up.cancel()

    ctx.add_shutdown_callback(_stop_warm_up)

    await ctx.connect()
    # The user is the participant whose arrival dispatched the agent. Bind to them
    # explicitly so the screen publisher (also a standard participant) is never
    # taken for the user.
    user = await ctx.wait_for_participant()
    logger.info("talking with %s", user.identity)

    async def _close_sandbox() -> None:
        await jarvis.cancel_running_tasks()
        try:
            await sandbox.stop_screen()
        except SandboxUnavailable:
            pass
        await sandbox.aclose()

    ctx.add_shutdown_callback(_close_sandbox)

    # LiveKit closes the session when the user leaves cleanly (closing the tab). If the
    # connection just drops (network loss, crashed browser) it waits for a reconnection
    # forever, and the screen publisher keeps the room alive: give up after a grace period.
    grace: dict[str, asyncio.TimerHandle] = {}

    @ctx.room.on("participant_disconnected")
    def _on_left(p: rtc.RemoteParticipant) -> None:
        if p.identity == user.identity:
            logger.info("user left (reason %s); closing in %d s", p.disconnect_reason, USER_GRACE_S)
            grace["timer"] = asyncio.get_running_loop().call_later(
                USER_GRACE_S, lambda: session.shutdown(drain=False)
            )

    @ctx.room.on("participant_connected")
    def _on_back(p: rtc.RemoteParticipant) -> None:
        if p.identity == user.identity and (timer := grace.pop("timer", None)):
            timer.cancel()

    await session.start(
        agent=jarvis,
        room=ctx.room,
        room_options=room_io.RoomOptions(
            participant_identity=user.identity,
            participant_kinds=[rtc.ParticipantKind.PARTICIPANT_KIND_STANDARD],
            # The screen publisher would keep the room (and this job) alive after the
            # user leaves: delete the room when the session closes.
            delete_room_on_close=True,
        ),
    )
