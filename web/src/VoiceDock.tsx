import { DisconnectButton, useLocalParticipant, useTrackToggle } from '@livekit/components-react';
import { Track } from 'livekit-client';
import { Mic, MicOff, PhoneOff } from 'lucide-react';
import { useEffect, useRef } from 'react';
import { type Live, useAudioBands } from './audio';
import { useI18n } from './i18n';

const BANDS = 28;

/** Live waveform of the user's microphone, drawn on a canvas every frame. */
function VoiceWave({ track, muted }: { track: Track | undefined; muted: boolean }) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const bands = useAudioBands(muted ? undefined : track, BANDS);

  useEffect(() => {
    const el = canvas.current;
    if (!el) return;
    const ctx = el.getContext('2d')!;
    const dpr = window.devicePixelRatio || 1;
    let raf = 0;
    const draw = () => {
      const w = el.clientWidth;
      const h = el.clientHeight;
      if (el.width !== w * dpr) {
        el.width = w * dpr;
        el.height = h * dpr;
      }
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      ctx.clearRect(0, 0, w, h);
      const gap = 3;
      const bw = (w - gap * (BANDS - 1)) / BANDS;
      const grad = ctx.createLinearGradient(0, 0, w, 0);
      const style = getComputedStyle(el);
      grad.addColorStop(0, style.getPropertyValue('--user').trim() || '#06d362');
      grad.addColorStop(1, style.getPropertyValue('--user-2').trim() || '#05b855');
      ctx.fillStyle = muted ? style.getPropertyValue('--border').trim() || '#d9e0e3' : grad;
      for (let i = 0; i < BANDS; i++) {
        // Mirror the spectrum so the wave is symmetric around the centre.
        const v = bands.current[Math.abs(BANDS / 2 - i - 0.5) | 0] ?? 0;
        const bh = Math.max(3, Math.min(h, v * h * 1.6));
        const x = i * (bw + gap);
        const y = (h - bh) / 2;
        ctx.beginPath();
        ctx.roundRect(x, y, bw, bh, bw / 2);
        ctx.fill();
      }
      raf = requestAnimationFrame(draw);
    };
    draw();
    return () => cancelAnimationFrame(raf);
  }, [bands, muted]);

  return <canvas ref={canvas} className="voice-wave" aria-hidden />;
}

/** Microphone button whose ring follows the user's voice level. */
function MicButton({ level }: { level: Live<number> }) {
  const { t } = useI18n();
  const { enabled, toggle, pending } = useTrackToggle({ source: Track.Source.Microphone });
  const ring = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    let raf = 0;
    const tick = () => {
      ring.current?.style.setProperty('--level', enabled ? level.current.toFixed(3) : '0');
      raf = requestAnimationFrame(tick);
    };
    tick();
    return () => cancelAnimationFrame(raf);
  }, [enabled, level]);

  return (
    <button
      ref={ring}
      className={`mic-button ${enabled ? 'on' : 'off'}`}
      onClick={() => toggle()}
      disabled={pending}
      title={enabled ? t.mute : t.unmute}
    >
      {enabled ? <Mic size={18} /> : <MicOff size={18} />}
    </button>
  );
}

export function VoiceDock({ userLevel }: { userLevel: Live<number> }) {
  const { t } = useI18n();
  const { microphoneTrack, isMicrophoneEnabled } = useLocalParticipant();
  return (
    <footer className="dock card">
      <MicButton level={userLevel} />
      <div className="dock-voice">
        <span className="dock-label">{isMicrophoneEnabled ? t.yourVoice : t.micMuted}</span>
        <VoiceWave track={microphoneTrack?.track} muted={!isMicrophoneEnabled} />
      </div>
      <DisconnectButton className="leave-button" title={t.leave}>
        <PhoneOff size={17} />
      </DisconnectButton>
    </footer>
  );
}
