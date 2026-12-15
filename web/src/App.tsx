import { LiveKitRoom, RoomAudioRenderer, StartAudio } from '@livekit/components-react';
import { ArrowRight, Mic } from 'lucide-react';
import { useEffect, useRef, useState } from 'react';
import { I18nProvider, initialLang, type Lang, saveLang, STRINGS } from './i18n';
import { JarvisOrb } from './JarvisOrb';
import { Session } from './Session';
import { acquireSessionLock, type SessionLock } from './session-lock';
import { Brand, LangSwitch, ThemeToggle, useTheme, Window } from './ui';

type Connection = { serverUrl: string; token: string; roomName: string };

export function App() {
  const [lang, setLang] = useState<Lang>(initialLang);
  const [theme, toggleTheme] = useTheme();
  const [connection, setConnection] = useState<Connection | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const sessionLock = useRef<SessionLock | null>(null);
  const t = STRINGS[lang];

  useEffect(() => {
    document.documentElement.lang = lang;
  }, [lang]);
  useEffect(() => () => sessionLock.current?.release(), []);

  function chooseLang(next: Lang) {
    setLang(next);
    saveLang(next);
  }

  async function start() {
    setLoading(true);
    setError(null);
    // Taken before the token: a second tab must not create a room it cannot join.
    const lock = await acquireSessionLock();
    if (!lock) {
      setError(t.sessionBusy);
      setLoading(false);
      return;
    }
    sessionLock.current = lock;
    try {
      const res = await fetch('/api/token', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ language: lang }),
      });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      setConnection(await res.json());
    } catch (e) {
      lock.release();
      sessionLock.current = null;
      setError(`${t.connectError}: ${e instanceof Error ? e.message : String(e)}`);
    } finally {
      setLoading(false);
    }
  }

  function endSession() {
    sessionLock.current?.release();
    sessionLock.current = null;
    setConnection(null);
  }

  return (
    <I18nProvider lang={lang}>
      {!connection ? (
        <div className="welcome">
          <header className="app-header">
            <Brand />
            <div className="header-actions">
              <LangSwitch lang={lang} onChange={chooseLang} />
              <ThemeToggle theme={theme} onToggle={toggleTheme} />
            </div>
          </header>
          <main className="hero">
            <div className="hero-copy">
              <span className="pill">{t.eyebrow}</span>
              <h1>
                {t.heroA} <mark>Jarvis.</mark>
                <br />
                {t.heroB}
              </h1>
              <p className="lede">{t.lede}</p>
              <button className="btn-ink cta" onClick={start} disabled={loading}>
                <Mic size={17} />
                {loading ? t.connecting : t.cta}
                {!loading && <ArrowRight size={17} className="cta-arrow" />}
              </button>
              {error && <p className="error">{error}</p>}
              <p className="stack">{t.stack}</p>
            </div>
            <Window title={`jarvis — ${loading ? t.connecting : t.standby}`} className="hero-window">
              <JarvisOrb className="orb-canvas" state={loading ? 'connecting' : 'listening'} />
            </Window>
          </main>
        </div>
      ) : (
        <LiveKitRoom
          serverUrl={connection.serverUrl}
          token={connection.token}
          connect
          audio
          video={false}
          onDisconnected={endSession}
          className="room"
        >
          <RoomAudioRenderer />
          <StartAudio label={t.startAudio} className="start-audio" />
          <Session roomName={connection.roomName} theme={theme} onToggleTheme={toggleTheme} />
        </LiveKitRoom>
      )}
    </I18nProvider>
  );
}
