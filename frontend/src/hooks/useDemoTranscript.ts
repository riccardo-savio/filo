import { useCallback, useEffect, useRef, useState } from "react";
import { DEMO_LINES } from "../lib/demoScript";

interface Opts {
  /** Receives one scripted line at a time, as if the browser recognised it. */
  onText: (text: string) => void;
  intervalMs?: number;
}

/**
 * Plays DEMO_LINES through `onText` at a speaking-like pace, so the app can
 * be tried (and recorded) without a microphone. After the last line it
 * stays "recording", like a quiet microphone, until `stop` is called; so
 * pressing start again cannot replay the script into the same session.
 */
export function useDemoTranscript({ onText, intervalMs = 2500 }: Opts) {
  const [recording, setRecording] = useState(false);
  const timerRef = useRef<ReturnType<typeof setInterval> | null>(null);
  const onTextRef = useRef(onText);
  useEffect(() => {
    onTextRef.current = onText;
  });

  const stop = useCallback(() => {
    if (timerRef.current !== null) clearInterval(timerRef.current);
    timerRef.current = null;
    setRecording(false);
  }, []);

  const start = useCallback(() => {
    stop();
    let next = 0;
    setRecording(true);
    timerRef.current = setInterval(() => {
      onTextRef.current(DEMO_LINES[next]);
      next += 1;
      if (next >= DEMO_LINES.length && timerRef.current !== null) {
        clearInterval(timerRef.current);
        timerRef.current = null;
      }
    }, intervalMs);
  }, [intervalMs, stop]);

  useEffect(() => stop, [stop]);

  return { recording, start, stop };
}
