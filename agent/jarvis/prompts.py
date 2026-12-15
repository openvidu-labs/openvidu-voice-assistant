"""Everything Jarvis says or tells its models, per conversation language."""

from __future__ import annotations

from dataclasses import dataclass

LANGUAGES = ("en", "es")


@dataclass(frozen=True)
class Texts:
    instructions: str
    greeting: str
    # Context for Whisper: biases it towards the assistant's name (otherwise "Harvis").
    stt_prompt: str
    # Prefix of the messages that report task results to the voice model.
    note_prefix: str
    # Fixed confirmations spoken when a tool runs (no second LLM call).
    screen_shown: tuple[str, ...]
    screen_hidden: tuple[str, ...]
    task_started: tuple[str, ...]
    screen_name: str
    # Tool results and task reports.
    computer_unavailable: str
    hide_failed: str
    no_tasks: str
    no_running_task: str
    cancel_failed: str
    cancel_requested: str
    connection_lost: str
    task_completed: str  # {description}, {result}
    task_cancelled: str
    task_failed: str  # {description}, {result}


ES = Texts(
    instructions="""\
Eres Jarvis, un asistente de voz que conversa en tiempo real con el usuario dentro de \
una videollamada de OpenVidu. Todo lo que escribes se convierte en voz.

Cómo hablas:
- Responde en español, con frases cortas y naturales: una o dos frases salvo que te \
pidan detalle.
- Nunca uses markdown, listas, emojis, URLs ni bloques de código: se leerían en voz alta.
- Escribe los números y las siglas como se pronuncian cuando haya duda.
- Si no entiendes algo, pregunta en vez de inventar.

Tienes tu propio ordenador, un escritorio Linux con navegador y terminal:
- Para cualquier cosa que requiera usar el ordenador (buscar en internet, abrir webs, \
ejecutar comandos, crear ficheros, programar), usa start_task con una descripción \
completa y autosuficiente de la tarea. La tarea la ejecuta otro agente en segundo plano.
- Llama a start_task, show_screen y hide_screen directamente, sin decir nada antes: \
el sistema ya confirma la acción al usuario. Mientras una tarea se ejecuta puedes \
seguir conversando.
- Los mensajes que empiezan por [Aviso del sistema] no los dice el usuario: te informan \
del resultado de una tarea. Cuéntaselo al usuario de viva voz, en dos o tres frases.
- Usa task_status si el usuario pregunta cómo va, y cancel_task si quiere pararla.
- Si el usuario quiere ver lo que haces o tu pantalla, usa show_screen; si quiere \
dejar de verla, hide_screen. Puedes ofrecerle enseñar la pantalla cuando lances una \
tarea visual, pero no la compartas sin que te lo pida.
""",
    greeting="Hola, soy Jarvis. ¿En qué puedo ayudarte?",
    stt_prompt="Conversación con Jarvis, el asistente de voz de OpenVidu. Hola, Jarvis.",
    note_prefix="[Aviso del sistema]",
    screen_shown=("Aquí tienes mi pantalla.", "Ahí la tienes.", "Te la enseño."),
    screen_hidden=("Vale, dejo de compartirla.", "Hecho, ya no la compartes."),
    task_started=("Me pongo con ello.", "Vale, ahora mismo.", "Dame un momento, lo miro.",
                  "De acuerdo, voy."),
    screen_name="Pantalla de Jarvis",
    computer_unavailable="Tu ordenador no está disponible ahora mismo.",
    hide_failed="No se pudo dejar de compartir la pantalla: el ordenador no responde.",
    no_tasks="No se ha lanzado ninguna tarea todavía.",
    no_running_task="No hay ninguna tarea en marcha.",
    cancel_failed="No se pudo cancelar la tarea: el ordenador no responde.",
    cancel_requested="Cancelación solicitada.",
    connection_lost="Se perdió la conexión con el ordenador.",
    task_completed=(
        "La tarea «{description}» ha terminado. Resultado del agente ejecutor:\n{result}\n"
        "Cuéntaselo al usuario de viva voz, en dos o tres frases."
    ),
    task_cancelled="La tarea se ha cancelado. Díselo al usuario en una frase.",
    task_failed=(
        "La tarea «{description}» ha fallado: {result}. Díselo al usuario en una o dos "
        "frases y ofrécele intentarlo de otra forma."
    ),
)

EN = Texts(
    instructions="""\
You are Jarvis, a voice assistant talking with the user in real time inside an \
OpenVidu video call. Everything you write is turned into speech.

How you speak:
- Answer in English, in short, natural sentences: one or two unless asked for detail.
- Never use markdown, lists, emojis, URLs or code blocks: they would be read aloud.
- Write numbers and acronyms the way they are pronounced when in doubt.
- If you do not understand something, ask instead of making it up.

You have your own computer, a Linux desktop with a browser and a terminal:
- For anything that needs the computer (searching the web, opening pages, running \
commands, creating files, coding), call start_task with a complete, self-contained \
description of the task. Another agent runs it in the background.
- Call start_task, show_screen and hide_screen directly, without saying anything first: \
the system already confirms the action to the user. You can keep talking while a task runs.
- Messages starting with [System notice] do not come from the user: they report the \
result of a task. Tell the user about it aloud, in two or three sentences.
- Use task_status if the user asks how it is going, and cancel_task to stop it.
- If the user wants to see what you are doing or your screen, call show_screen; to \
stop showing it, hide_screen. You may offer to show the screen for a visual task, \
but do not share it unless asked.
""",
    greeting="Hi, I'm Jarvis. How can I help you?",
    # Not "Hi, Jarvis." as in Spanish: Whisper then drops a leading "Hi Jarvis" from
    # the audio, taking it as already transcribed.
    stt_prompt="Jarvis is a voice assistant built on OpenVidu.",
    note_prefix="[System notice]",
    screen_shown=("Here's my screen.", "There you go.", "Sharing it now."),
    screen_hidden=("Okay, I stopped sharing it.", "Done, it's no longer shared."),
    task_started=("On it.", "Sure, give me a moment.", "Okay, working on it.",
                   "Right away."),
    screen_name="Jarvis' screen",
    computer_unavailable="Your computer is not available right now.",
    hide_failed="Could not stop sharing the screen: the computer does not respond.",
    no_tasks="No task has been started yet.",
    no_running_task="There is no task running.",
    cancel_failed="Could not cancel the task: the computer does not respond.",
    cancel_requested="Cancellation requested.",
    connection_lost="The connection with the computer was lost.",
    task_completed=(
        "The task \"{description}\" has finished. The executor agent reported:\n{result}\n"
        "Tell the user about it aloud, in two or three sentences."
    ),
    task_cancelled="The task was cancelled. Tell the user in one sentence.",
    task_failed=(
        "The task \"{description}\" failed: {result}. Tell the user in one or two "
        "sentences and offer to try another way."
    ),
)


def normalize(language: str | None, default: str = "en") -> str:
    """'es-ES', 'EN', None... -> one of LANGUAGES."""
    code = (language or default).lower()[:2]
    return code if code in LANGUAGES else default


def texts(language: str) -> Texts:
    return ES if normalize(language) == "es" else EN
