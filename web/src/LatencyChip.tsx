import { useTextStream } from '@livekit/components-react';
import { Timer } from 'lucide-react';
import { useMemo } from 'react';
import { useI18n } from './i18n';

// Per-turn latency the agent reports (agent/jarvis/latency.py).
type Latency = {
  end_to_end: number;
  transcription_delay?: number;
  end_of_turn_delay?: number;
  llm_ttft?: number;
  llm_ttfs?: number;
  tts_ttfb?: number;
};

const fmt = (v?: number) => (v === undefined ? '–' : `${v.toFixed(2)} s`);

export function LatencyChip() {
  const { t } = useI18n();
  const { textStreams } = useTextStream('jarvis.events');

  const last = useMemo(() => {
    for (let i = textStreams.length - 1; i >= 0; i--) {
      try {
        const ev = JSON.parse(textStreams[i].text);
        if (ev.event === 'latency') return ev as Latency;
      } catch {
        // still arriving
      }
    }
    return null;
  }, [textStreams]);

  if (!last) return null;
  const detail = [
    `${t.latency.transcription}: ${fmt(last.transcription_delay)}`,
    `${t.latency.endOfTurn}: ${fmt(last.end_of_turn_delay)}`,
    `${t.latency.llmToken}: ${fmt(last.llm_ttft)}`,
    `${t.latency.llmSentence}: ${fmt(last.llm_ttfs)}`,
    `${t.latency.tts}: ${fmt(last.tts_ttfb)}`,
  ].join('\n');

  return (
    <div className="latency-chip" title={detail}>
      <Timer size={14} /> <strong>{last.end_to_end.toFixed(1)} s</strong>
      <span className="latency-label">{t.response}</span>
    </div>
  );
}
