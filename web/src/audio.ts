import {
  createAudioAnalyser,
  type LocalAudioTrack,
  type RemoteAudioTrack,
  Track,
} from 'livekit-client';
import { useEffect, useRef } from 'react';

/** A value that changes every animation frame; read it in render loops, not in JSX. */
export type Live<T> = { current: T };

type Analyser = ReturnType<typeof createAudioAnalyser>;

function analyse(track: Track | undefined, fftSize: number): Analyser | null {
  if (!track || track.kind !== Track.Kind.Audio || !track.mediaStreamTrack) return null;
  return createAudioAnalyser(track as LocalAudioTrack | RemoteAudioTrack, {
    cloneTrack: true,
    fftSize,
    smoothingTimeConstant: 0.5,
  });
}

/**
 * Smoothed loudness (0..1) of an audio track, with a fast attack and a slow release,
 * updated every animation frame without re-rendering React.
 */
export function useAudioLevel(track: Track | undefined): Live<number> {
  const level = useRef(0);
  useEffect(() => {
    const a = analyse(track, 512);
    if (!a) {
      level.current = 0;
      return;
    }
    let raf = 0;
    const tick = () => {
      // Speech sits around 0.05-0.35 of the analyser's RMS: stretch it to 0..1.
      const target = Math.min(1, a.calculateVolume() * 3.2);
      const k = target > level.current ? 0.45 : 0.1;
      level.current += (target - level.current) * k;
      raf = requestAnimationFrame(tick);
    };
    tick();
    return () => {
      cancelAnimationFrame(raf);
      level.current = 0;
      void a.cleanup();
    };
  }, [track]);
  return level;
}

/** Frequency bands (0..1) of an audio track, for waveform-style meters. */
export function useAudioBands(track: Track | undefined, bands: number): Live<Float32Array> {
  const values = useRef(new Float32Array(bands));
  useEffect(() => {
    const a = analyse(track, 256);
    if (!a) {
      values.current.fill(0);
      return;
    }
    const data = new Uint8Array(a.analyser.frequencyBinCount);
    // Voice lives in the lower bins: use the first ~60% of the spectrum.
    const usable = Math.floor(data.length * 0.6);
    let raf = 0;
    const tick = () => {
      a.analyser.getByteFrequencyData(data);
      for (let b = 0; b < bands; b++) {
        const from = Math.floor((b / bands) * usable);
        const to = Math.max(from + 1, Math.floor(((b + 1) / bands) * usable));
        let sum = 0;
        for (let i = from; i < to; i++) sum += data[i];
        const target = sum / (to - from) / 255;
        const prev = values.current[b];
        values.current[b] = prev + (target - prev) * (target > prev ? 0.5 : 0.15);
      }
      raf = requestAnimationFrame(tick);
    };
    tick();
    return () => {
      cancelAnimationFrame(raf);
      values.current.fill(0);
      void a.cleanup();
    };
  }, [track, bands]);
  return values;
}
