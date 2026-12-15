import { useEffect, useState } from "react";
import type { AudioSource } from "../lib/types";
import { Waveform } from "./Waveform";

interface Props {
  title: string;
  startedAt: Date | null;
  source: AudioSource;
  recording: boolean;
  /** Input level 0..1 for the waveform; omit for sources without an analyser. */
  getLevel?: () => number;
  ended?: boolean;
  ending?: boolean;
  /** Socket not open (connecting or lost): capture cannot start. */
  offline?: boolean;
  onSourceChange: (s: AudioSource) => void;
  onStart: () => void;
  onStop: () => void;
  onEnd: () => void;
}

function fmtElapsed(ms: number): string {
  const totalSec = Math.floor(ms / 1000);
  const h = Math.floor(totalSec / 3600);
  const m = Math.floor((totalSec % 3600) / 60);
  const s = totalSec % 60;
  const pad = (n: number) => String(n).padStart(2, "0");
  return h > 0 ? `${h}:${pad(m)}:${pad(s)}` : `${pad(m)}:${pad(s)}`;
}

export function SessionControls({
  title,
  startedAt,
  source,
  recording,
  getLevel,
  ended = false,
  ending = false,
  offline = false,
  onSourceChange,
  onStart,
  onStop,
  onEnd,
}: Props) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (!recording) return;
    const id = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(id);
  }, [recording]);

  const elapsed = startedAt ? Math.max(0, now - startedAt.getTime()) : 0;

  return (
    <header className="flex shrink-0 items-center justify-between gap-4 border-b border-ink-600 bg-ink-800 px-4 py-3">
      <h1
        title={title}
        className="min-w-0 truncate font-display text-lg font-semibold text-white"
      >
        {title}
      </h1>
      <div className="flex shrink-0 items-center gap-3">
        {!ended && (
          <>
            <Waveform active={recording} getLevel={getLevel} />
            <span className="w-36 whitespace-nowrap text-right font-mono text-sm tabular-nums text-ink-300">
              {recording ? fmtElapsed(elapsed) : "non registrando"}
            </span>
            <label className="flex items-center gap-2 text-sm">
              <span className="hidden text-ink-300 lg:inline">Sorgente</span>
              <select
                aria-label="Sorgente"
                disabled={recording}
                value={source}
                onChange={(e) => onSourceChange(e.target.value as AudioSource)}
                className="focus-ring max-w-[15rem] truncate rounded-lg border border-ink-600 bg-ink-700 px-2 py-1 text-sm text-ink-100 disabled:opacity-50"
                title="La condivisione audio da schermo funziona solo per singole schede di Chrome/Edge."
              >
                <option value="microphone">Microfono</option>
                <option value="tab">
                  Scheda Chrome (con 'Condividi audio scheda')
                </option>
                <option value="chrome">
                  Microfono – trascrizione di Chrome
                </option>
                <option value="demo">Demo (trascrizione simulata)</option>
              </select>
            </label>
          </>
        )}
        {ended ? (
          <span className="whitespace-nowrap text-sm text-ink-300">
            Sessione terminata
          </span>
        ) : ending ? (
          <span className="whitespace-nowrap text-sm text-ink-300">
            Terminazione in corso…
          </span>
        ) : (
          <>
            {recording ? (
              <button onClick={onStop} className="btn-ghost whitespace-nowrap">
                Interrompi
              </button>
            ) : (
              <button
                onClick={onStart}
                disabled={offline}
                className="btn-primary whitespace-nowrap"
              >
                Avvia
              </button>
            )}
            <button onClick={onEnd} className="btn-danger whitespace-nowrap">
              Termina riunione
            </button>
          </>
        )}
      </div>
    </header>
  );
}
