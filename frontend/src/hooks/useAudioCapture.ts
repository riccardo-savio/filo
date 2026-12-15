import { useCallback, useEffect, useRef, useState } from "react";
import type { AudioSource } from "../lib/types";

interface UseAudioCaptureOpts {
  clipMs?: number; // default 10000 — length of each standalone clip
  overlapMs?: number; // default 2000 — overlap between adjacent clips
  silenceRms?: number; // default 0.015 — clips below this RMS are dropped
  onChunk: (blob: Blob) => void;
  onSkipped?: (info: { reason: string; peakRms: number }) => void;
  onError?: (err: Error) => void;
}

const PREFERRED_MIME_TYPES = [
  "audio/webm;codecs=opus",
  "audio/webm",
  "audio/ogg;codecs=opus",
];

function pickMimeType(): string | undefined {
  for (const t of PREFERRED_MIME_TYPES) {
    if (
      typeof MediaRecorder !== "undefined" &&
      MediaRecorder.isTypeSupported(t)
    ) {
      return t;
    }
  }
  return undefined;
}

/**
 * Staggered MediaRecorders give us clips with overlap (each recorder runs
 * for `clipMs` and a new one starts every `clipMs - overlapMs`). Every
 * recorder's onstop emits a complete, self-contained WebM file.
 *
 * VAD: while the mic stream is live we route it through an AnalyserNode
 * and sample time-domain RMS every 250ms. Each recorder accumulates the
 * peak RMS during its own window; at stop, if peak is below `silenceRms`
 * we drop the clip — avoiding both a round-trip to Voxtral and the
 * Whisper-family hallucinations that follow from silent audio.
 */
export function useAudioCapture({
  clipMs = 10000,
  overlapMs = 2000,
  silenceRms = 0.015,
  onChunk,
  onSkipped,
  onError,
}: UseAudioCaptureOpts) {
  const [recording, setRecording] = useState(false);
  const activeRef = useRef(false);
  const streamRef = useRef<MediaStream | null>(null);
  const audioCtxRef = useRef<AudioContext | null>(null);
  const analyserRef = useRef<AnalyserNode | null>(null);
  const levelBufRef = useRef<Float32Array<ArrayBuffer> | null>(null);
  const inFlight = useRef<Set<MediaRecorder>>(new Set());

  const getLevel = useCallback((): number => {
    const a = analyserRef.current;
    if (!a) return 0;
    let buf = levelBufRef.current;
    if (!buf || buf.length !== a.fftSize) {
      buf = new Float32Array(a.fftSize);
      levelBufRef.current = buf;
    }
    a.getFloatTimeDomainData(buf);
    let sum = 0;
    for (let i = 0; i < buf.length; i++) sum += buf[i] * buf[i];
    return Math.min(1, Math.sqrt(sum / buf.length));
  }, []);

  const stride = Math.max(1000, clipMs - overlapMs);

  const stop = useCallback(() => {
    activeRef.current = false;
    for (const r of inFlight.current) {
      try {
        if (r.state !== "inactive") r.stop();
      } catch {
        /* ignore */
      }
    }
    inFlight.current.clear();
    streamRef.current?.getTracks().forEach((t) => t.stop());
    streamRef.current = null;
    analyserRef.current = null;
    audioCtxRef.current?.close().catch(() => {});
    audioCtxRef.current = null;
    setRecording(false);
  }, []);

  const start = useCallback(
    async (source: AudioSource) => {
      try {
        const stream =
          source === "microphone"
            ? await navigator.mediaDevices.getUserMedia({ audio: true })
            : await navigator.mediaDevices.getDisplayMedia({
                audio: true,
                video: true,
              });
        const audioOnly = new MediaStream(stream.getAudioTracks());
        if (audioOnly.getAudioTracks().length === 0) {
          stream.getTracks().forEach((t) => t.stop());
          if (source === "tab") {
            throw new Error(
              "nessun audio catturato. Il browser cattura audio solo da una " +
                "SCHEDA (non da finestre o schermo intero): nel selettore di " +
                "condivisione scegli 'Scheda di Chrome' e spunta 'Condividi " +
                "audio scheda'. Firefox non supporta la cattura audio dallo " +
                "schermo.",
            );
          }
          throw new Error("nessun audio catturato dal microfono");
        }
        streamRef.current = stream;

        // VAD plumbing — AnalyserNode reads the live stream. We never
        // connect it to the AudioContext destination; no playback.
        const audioCtx = new AudioContext();
        if (audioCtx.state === "suspended") await audioCtx.resume();
        const analyser = audioCtx.createAnalyser();
        analyser.fftSize = 2048;
        audioCtx.createMediaStreamSource(audioOnly).connect(analyser);
        audioCtxRef.current = audioCtx;
        analyserRef.current = analyser;

        const mimeType = pickMimeType();
        activeRef.current = true;
        setRecording(true);

        const sampleRms = (): number => {
          const a = analyserRef.current;
          if (!a) return 0;
          const buf = new Float32Array(a.fftSize);
          a.getFloatTimeDomainData(buf);
          let sum = 0;
          for (let i = 0; i < buf.length; i++) sum += buf[i] * buf[i];
          return Math.sqrt(sum / buf.length);
        };

        const spawn = () => {
          if (!activeRef.current) return;
          const chunks: BlobPart[] = [];
          let peakRms = 0;

          const recorder = new MediaRecorder(
            audioOnly,
            mimeType ? { mimeType } : undefined,
          );
          inFlight.current.add(recorder);

          const vadInterval = setInterval(() => {
            const r = sampleRms();
            if (r > peakRms) peakRms = r;
          }, 250);

          recorder.ondataavailable = (ev) => {
            if (ev.data && ev.data.size > 0) chunks.push(ev.data);
          };
          recorder.onerror = (ev) => {
            onError?.(
              new Error(
                `MediaRecorder error: ${
                  (ev as ErrorEvent).message ?? "unknown"
                }`,
              ),
            );
          };
          recorder.onstop = () => {
            clearInterval(vadInterval);
            inFlight.current.delete(recorder);
            if (chunks.length === 0) return;
            if (peakRms < silenceRms) {
              onSkipped?.({
                reason: `silenzio (peak RMS ${peakRms.toFixed(4)} < ${silenceRms})`,
                peakRms,
              });
              return;
            }
            const blob = new Blob(chunks, { type: mimeType ?? "audio/webm" });
            if (blob.size > 0) onChunk(blob);
          };
          recorder.start();
          setTimeout(() => {
            if (recorder.state !== "inactive") recorder.stop();
          }, clipMs);
        };

        spawn();
        const interval = setInterval(() => {
          if (!activeRef.current) {
            clearInterval(interval);
            return;
          }
          spawn();
        }, stride);
      } catch (err) {
        stop();
        onError?.(err instanceof Error ? err : new Error(String(err)));
      }
    },
    [clipMs, onChunk, onError, onSkipped, silenceRms, stop, stride],
  );

  useEffect(() => () => stop(), [stop]);

  return { recording, start, stop, getLevel };
}
