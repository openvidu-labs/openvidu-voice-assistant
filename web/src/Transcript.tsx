import { useChat, useTranscriptions } from '@livekit/components-react';
import { Keyboard, MessagesSquare, SendHorizontal } from 'lucide-react';
import { type FormEvent, type KeyboardEvent, useEffect, useMemo, useRef, useState } from 'react';
import { useI18n } from './i18n';

// Skip segments without words, e.g. the "..." a model sometimes says before a tool call.
export const HAS_WORDS = /[\p{L}\p{N}]/u;

type Entry = { id: string; fromAgent: boolean; text: string; ts: number; typed: boolean };

/**
 * The conversation: what was said (transcriptions of both sides) and what the user typed.
 * Typed messages go to the agent on the `lk.chat` topic, which LiveKit Agents takes as
 * a user turn; Jarvis answers aloud as usual.
 */
export function Transcript() {
  const { t: s } = useI18n();
  const transcriptions = useTranscriptions();
  const { chatMessages, send, isSending } = useChat();
  const [draft, setDraft] = useState('');
  const end = useRef<HTMLDivElement>(null);

  const entries = useMemo(() => {
    const spoken: Entry[] = transcriptions
      .filter((t) => HAS_WORDS.test(t.text))
      .map((t) => ({
        id: t.streamInfo.id,
        fromAgent: t.participantInfo.identity.startsWith('agent-'),
        text: t.text,
        ts: t.streamInfo.timestamp,
        typed: false,
      }));
    const typed: Entry[] = chatMessages.map((m) => ({
      id: m.id,
      fromAgent: !!m.from?.identity.startsWith('agent-'),
      text: m.message,
      ts: m.timestamp,
      typed: true,
    }));
    return [...spoken, ...typed].sort((a, b) => a.ts - b.ts);
  }, [transcriptions, chatMessages]);

  useEffect(() => {
    end.current?.scrollIntoView({ behavior: 'smooth', block: 'end' });
  }, [entries.length, entries.at(-1)?.text]);

  async function submit(e?: FormEvent) {
    e?.preventDefault();
    const text = draft.trim();
    if (!text || isSending) return;
    setDraft('');
    await send(text);
  }

  function onKeyDown(e: KeyboardEvent<HTMLTextAreaElement>) {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      void submit();
    }
  }

  return (
    <section className="card transcript">
      <h2 className="card-header">
        <span className="icon-square">
          <MessagesSquare size={14} />
        </span>
        {s.conversation}
      </h2>
      <div className="messages">
        {entries.length === 0 && <p className="empty">{s.conversationEmpty}</p>}
        {entries.map((m) => (
          <div key={m.id} className={`message ${m.fromAgent ? 'agent' : 'user'}`}>
            <span className="who">
              {m.typed && <Keyboard size={11} />} {m.fromAgent ? 'Jarvis' : s.you}
            </span>
            <p>{m.text}</p>
          </div>
        ))}
        <div ref={end} />
      </div>
      <form className="chat-input" onSubmit={submit}>
        <textarea
          rows={1}
          value={draft}
          placeholder={s.chatPlaceholder}
          onChange={(e) => setDraft(e.target.value)}
          onKeyDown={onKeyDown}
          aria-label={s.chatPlaceholder}
        />
        <button
          type="submit"
          className="send-button"
          disabled={!draft.trim() || isSending}
          title={s.send}
        >
          <SendHorizontal size={16} />
        </button>
      </form>
    </section>
  );
}
