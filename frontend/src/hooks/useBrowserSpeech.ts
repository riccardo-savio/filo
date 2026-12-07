import { useCallback, useEffect, useRef, useState } from "react";

// Minimal Web Speech API typings — TypeScript's lib.dom doesn't ship the
// recognition half of the API.
interface SpeechRecognitionResultLike {
  readonly isFinal: boolean;
  readonly 0: { readonly transcript: string };
}

interface SpeechRecognitionEventLike {
  readonly resultIndex: number;
  readonly results: ArrayLike<SpeechRecognitionResultLike>;
}

interface SpeechRecognitionLike {
  lang: string;
  continuous: boolean;
  interimResults: boolean;
  onresult: ((ev: SpeechRecognitionEventLike) => void) | null;
  onerror: ((ev: { error: string }) => void) | null;
  onend: (() => void) | null;
  start(): void;
  stop(): void;
}

type SpeechRecognitionCtor = new () => SpeechRecognitionLike;

function getRecognitionCtor(): SpeechRecognitionCtor | undefined {
  const w = window as unknown as {
    SpeechRecognition?: SpeechRecognitionCtor;
    webkitSpeechRecognition?: SpeechRecognitionCtor;
  };
  return w.SpeechRecognition ?? w.webkitSpeechRecognition;
}

// Errors after which Chrome simply fires onend and we restart.
const ROUTINE_ERRORS = new Set(["no-speech", "aborted"]);

interface UseBrowserSpeechOpts {
  lang?: string; // default "it-IT"
  onText: (text: string) => void;
  onError?: (err: Error) => void;
}

/**
 * Chrome's built-in speech recognition (Web Speech API). It always listens
 * to the default microphone (no tab audio) and Chrome performs recognition
 * on Google's servers. Only final phrases are emitted.
 *
 * Chrome ends a recognition session on its own after silence or roughly a
 * minute; while active we restart it from onend.
 */
export function useBrowserSpeech({
  lang = "it-IT",
  onText,
  onError,
}: UseBrowserSpeechOpts) {
  const [recording, setRecording] = useState(false);
  const activeRef = useRef(false);
  const recRef = useRef<SpeechRecognitionLike | null>(null);

  const stop = useCallback(() => {
    activeRef.current = false;
    const rec = recRef.current;
    recRef.current = null;
    try {
      // stop() (not abort) so the phrase in progress is still delivered.
      rec?.stop();
    } catch {
      /* ignore */
    }
    setRecording(false);
  }, []);

  const start = useCallback(() => {
    const Ctor = getRecognitionCtor();
    if (!Ctor) {
      onError?.(
        new Error(
          "riconoscimento vocale non supportato da questo browser: usa Chrome o Edge",
        ),
      );
      return;
    }
    const rec = new Ctor();
    rec.lang = lang;
    rec.continuous = true;
    rec.interimResults = false;

    rec.onresult = (ev) => {
      for (let i = ev.resultIndex; i < ev.results.length; i++) {
        const result = ev.results[i];
        if (!result.isFinal) continue;
        const text = result[0].transcript.trim();
        if (text) onText(text);
      }
    };
    rec.onerror = (ev) => {
      if (ROUTINE_ERRORS.has(ev.error)) return;
      // not-allowed, audio-capture, network, … — restarting would just loop.
      stop();
      onError?.(new Error(`riconoscimento vocale Chrome: ${ev.error}`));
    };
    rec.onend = () => {
      if (!activeRef.current || recRef.current !== rec) return;
      try {
        rec.start();
      } catch (err) {
        stop();
        onError?.(err instanceof Error ? err : new Error(String(err)));
      }
    };

    recRef.current = rec;
    activeRef.current = true;
    setRecording(true);
    try {
      rec.start();
    } catch (err) {
      stop();
      onError?.(err instanceof Error ? err : new Error(String(err)));
    }
  }, [lang, onError, onText, stop]);

  useEffect(() => () => stop(), [stop]);

  return { recording, start, stop };
}
