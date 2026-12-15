import { createContext, type ReactNode, useContext } from 'react';

export type Lang = 'en' | 'es';
export const LANGS: Lang[] = ['en', 'es'];

const es = {
  eyebrow: 'Asistente de voz en tiempo real',
  heroA: 'Habla con',
  heroB: 'Míralo trabajar.',
  lede: 'Un agente de voz sobre OpenVidu: conversa contigo, usa su propio ordenador para hacer lo que le pides y te comparte la pantalla en directo.',
  standby: 'en espera',
  lightTheme: 'Tema claro',
  darkTheme: 'Tema oscuro',
  cta: 'Hablar con Jarvis',
  connecting: 'Conectando…',
  connectError: 'No se pudo conectar',
  sessionBusy: 'Ya hay otra pestaña hablando con Jarvis. Ciérrala y vuelve a intentarlo.',
  stack: 'OpenVidu · LiveKit Agents · Hermes · modelos abiertos',
  language: 'Idioma',
  brandSub: 'sobre OpenVidu',
  room: 'Sala de OpenVidu',
  state: {
    off: 'Desconectado',
    connecting: 'Despertando',
    listening: 'Escuchando',
    thinking: 'Pensando',
    speaking: 'Hablando',
  },
  hearingYou: 'Te escucho',
  live: 'pantalla en directo',
  yourVoice: 'Tu voz',
  micMuted: 'Micrófono silenciado',
  mute: 'Silenciar micrófono',
  unmute: 'Activar micrófono',
  leave: 'Salir',
  startAudio: 'Pulsa para activar el audio',
  tasks: 'Tareas',
  tasksEmpty: 'Pídele que busque algo, abra una web o ejecute un comando.',
  taskStatus: { running: 'Trabajando', completed: 'Hecha', failed: 'Falló', cancelled: 'Cancelada' },
  conversation: 'Conversación',
  conversationEmpty: 'Aquí aparecerá lo que habléis o escribáis.',
  chatPlaceholder: 'Escribe a Jarvis…',
  send: 'Enviar',
  you: 'Tú',
  response: 'respuesta',
  latency: {
    transcription: 'Transcripción',
    endOfTurn: 'Fin de turno',
    llmToken: 'LLM, primer token',
    llmSentence: 'LLM, primera frase',
    tts: 'Voz, primer audio',
  },
};

type Strings = typeof es;

const en: Strings = {
  eyebrow: 'Real-time voice assistant',
  heroA: 'Talk to',
  heroB: 'Watch it work.',
  lede: 'A voice agent on OpenVidu: it talks with you, uses its own computer to do what you ask and shares its screen live.',
  standby: 'standby',
  lightTheme: 'Light theme',
  darkTheme: 'Dark theme',
  cta: 'Talk to Jarvis',
  connecting: 'Connecting…',
  connectError: 'Could not connect',
  sessionBusy: 'Another tab is already talking to Jarvis. Close it and try again.',
  stack: 'OpenVidu · LiveKit Agents · Hermes · open models',
  language: 'Language',
  brandSub: 'on OpenVidu',
  room: 'OpenVidu room',
  state: {
    off: 'Disconnected',
    connecting: 'Waking up',
    listening: 'Listening',
    thinking: 'Thinking',
    speaking: 'Speaking',
  },
  hearingYou: "I'm listening",
  live: 'live screen',
  yourVoice: 'Your voice',
  micMuted: 'Microphone muted',
  mute: 'Mute microphone',
  unmute: 'Unmute microphone',
  leave: 'Leave',
  startAudio: 'Click to enable audio',
  tasks: 'Tasks',
  tasksEmpty: 'Ask it to search for something, open a website or run a command.',
  taskStatus: { running: 'Working', completed: 'Done', failed: 'Failed', cancelled: 'Cancelled' },
  conversation: 'Conversation',
  conversationEmpty: 'What you say or type will show up here.',
  chatPlaceholder: 'Message Jarvis…',
  send: 'Send',
  you: 'You',
  response: 'response',
  latency: {
    transcription: 'Transcription',
    endOfTurn: 'End of turn',
    llmToken: 'LLM, first token',
    llmSentence: 'LLM, first sentence',
    tts: 'Voice, first audio',
  },
};

export const STRINGS: Record<Lang, Strings> = { en, es };

// Holds a language only once the user has picked one.
const KEY = 'jarvis.language';

/** English unless the user picked another language here before. */
export function initialLang(): Lang {
  return localStorage.getItem(KEY) === 'es' ? 'es' : 'en';
}

export function saveLang(lang: Lang) {
  localStorage.setItem(KEY, lang);
}

const I18n = createContext<{ lang: Lang; t: Strings }>({ lang: 'en', t: en });

export function I18nProvider({ lang, children }: { lang: Lang; children: ReactNode }) {
  return <I18n.Provider value={{ lang, t: STRINGS[lang] }}>{children}</I18n.Provider>;
}

export function useI18n() {
  return useContext(I18n);
}
