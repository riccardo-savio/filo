import { useEffect, useState } from "react";
import type { AudioSource } from "../lib/types";

interface Props {
  title: string;
  startedAt: Date | null;
  source: AudioSource;
  recording: boolean;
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
    <header className="flex items-center justify-between gap-4 p-4 border-b border-slate-200 bg-white">
      <div className="min-w-0">
        <h1 className="text-lg font-semibold truncate">{title}</h1>
        <p className="text-xs text-slate-500 tabular-nums">
          {recording ? fmtElapsed(elapsed) : "non registrando"}
        </p>
      </div>
      <div className="flex items-center gap-3">
        <label className="text-sm flex items-center gap-2">
          <span className="text-slate-600">Sorgente</span>
          <select
            disabled={recording}
            value={source}
            onChange={(e) => onSourceChange(e.target.value as AudioSource)}
            className="rounded border border-slate-300 px-2 py-1 text-sm"
            title="La condivisione audio da schermo funziona solo per singole schede di Chrome/Edge."
          >
            <option value="microphone">Microfono</option>
            <option value="tab">
              Scheda Chrome (con 'Condividi audio scheda')
            </option>
            <option value="chrome">Microfono – trascrizione di Chrome</option>
            <option value="demo">Demo (trascrizione simulata)</option>
          </select>
        </label>
        {ended ? (
          <span className="text-sm text-slate-500">Sessione terminata</span>
        ) : ending ? (
          <span className="text-sm text-slate-500">Terminazione in corso…</span>
        ) : (
          <>
            {recording ? (
              <button
                onClick={onStop}
                className="px-4 py-2 text-sm font-medium rounded bg-slate-200 text-slate-800 hover:bg-slate-300"
              >
                Interrompi
              </button>
            ) : (
              <button
                onClick={onStart}
                disabled={offline}
                className="px-4 py-2 text-sm font-medium rounded bg-slate-900 text-white hover:bg-slate-800 disabled:opacity-50"
              >
                Avvia
              </button>
            )}
            <button
              onClick={onEnd}
              className="px-4 py-2 text-sm font-medium rounded bg-rose-600 text-white hover:bg-rose-700"
            >
              Termina riunione
            </button>
          </>
        )}
      </div>
    </header>
  );
}
