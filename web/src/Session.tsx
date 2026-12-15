import {
  VideoTrack,
  useLocalParticipant,
  useTracks,
  useTranscriptions,
  useVoiceAssistant,
} from '@livekit/components-react';
import { Track } from 'livekit-client';
import { useEffect, useState } from 'react';
import { type Live, useAudioLevel } from './audio';
import { useI18n } from './i18n';
import { JarvisOrb, type OrbState } from './JarvisOrb';
import { LatencyChip } from './LatencyChip';
import { TaskPanel } from './TaskPanel';
import { HAS_WORDS, Transcript } from './Transcript';
import { Brand, type Theme, ThemeToggle, Window } from './ui';
import { VoiceDock } from './VoiceDock';

const SCREEN_IDENTITY = 'jarvis-screen';

function orbState(state: string, hasAgent: boolean): OrbState {
  if (!hasAgent) return 'connecting';
  switch (state) {
    case 'thinking':
      return 'thinking';
    case 'speaking':
      return 'speaking';
    case 'listening':
    case 'idle':
      return 'listening';
    case 'disconnected':
    case 'failed':
      return 'off';
    default:
      return 'connecting';
  }
}

/** True while the level stays above a threshold, with a short hold to avoid flicker. */
function useSpeaking(level: Live<number>, threshold = 0.14, holdMs = 450): boolean {
  const [speaking, setSpeaking] = useState(false);
  useEffect(() => {
    let last = 0;
    const id = setInterval(() => {
      const now = performance.now();
      if (level.current > threshold) last = now;
      setSpeaking(now - last < holdMs);
    }, 80);
    return () => clearInterval(id);
  }, [level, threshold, holdMs]);
  return speaking;
}

/** Subtitles at the bottom of the window: what Jarvis says, or that it hears you. */
function Caption({ state, userSpeaking }: { state: OrbState; userSpeaking: boolean }) {
  const { t } = useI18n();
  const transcriptions = useTranscriptions();
  const lastAgent = [...transcriptions]
    .reverse()
    .find((s) => s.participantInfo.identity.startsWith('agent-') && HAS_WORDS.test(s.text));

  if (userSpeaking) {
    return (
      <p className="caption user">
        <span className="speaking-dot" /> {t.hearingYou}…
      </p>
    );
  }
  if (state === 'speaking' && lastAgent) {
    return <p className="caption agent">{lastAgent.text}</p>;
  }
  return null;
}

function StatusPill({ state, userSpeaking }: { state: OrbState; userSpeaking: boolean }) {
  const { t } = useI18n();
  const kind = userSpeaking ? 'user' : state;
  return (
    <span className={`status-pill ${kind}`}>
      <span className="status-dot" />
      {userSpeaking ? t.hearingYou : t.state[state]}
    </span>
  );
}

export function Session({
  roomName,
  theme,
  onToggleTheme,
}: {
  roomName: string;
  theme: Theme;
  onToggleTheme: () => void;
}) {
  const { lang, t } = useI18n();
  const { state, audioTrack, agent } = useVoiceAssistant();
  const { microphoneTrack, isMicrophoneEnabled } = useLocalParticipant();
  const agentLevel = useAudioLevel(audioTrack?.publication?.track);
  const userLevel = useAudioLevel(isMicrophoneEnabled ? microphoneTrack?.track : undefined);
  const userSpeaking = useSpeaking(userLevel);

  const screens = useTracks([Track.Source.ScreenShare], { onlySubscribed: true });
  const screen = screens.find((s) => s.participant.identity === SCREEN_IDENTITY);
  const orb = orbState(state, !!agent);

  return (
    <div className="session">
      <header className="app-header">
        <Brand />
        <StatusPill state={orb} userSpeaking={userSpeaking} />
        <div className="header-actions">
          <LatencyChip />
          <span className="lang-badge">{lang.toUpperCase()}</span>
          <ThemeToggle theme={theme} onToggle={onToggleTheme} />
        </div>
      </header>

      <main className="stage">
        <Window
          className="stage-window"
          title={screen ? `jarvis — ${t.live}` : `jarvis@openvidu — ${roomName}`}
          right={screen ? <span className="live-dot" /> : undefined}
        >
          {screen ? (
            <VideoTrack trackRef={screen} className="screen-video" />
          ) : (
            <JarvisOrb className="orb-canvas" state={orb} agentLevel={agentLevel} userLevel={userLevel} />
          )}
          <Caption state={orb} userSpeaking={userSpeaking} />
        </Window>
        <VoiceDock userLevel={userLevel} />
      </main>

      <aside className="sidebar">
        {screen && (
          // While the screen takes the stage, Jarvis moves to the sidebar.
          <div className="card jarvis-card">
            <div className="mini-window">
              <JarvisOrb className="orb-canvas" state={orb} agentLevel={agentLevel} userLevel={userLevel} />
            </div>
            <div className="jarvis-card-text">
              <span className="card-title">Jarvis</span>
              <StatusPill state={orb} userSpeaking={userSpeaking} />
            </div>
          </div>
        )}
        <TaskPanel />
        <Transcript />
      </aside>
    </div>
  );
}
