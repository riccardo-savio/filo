import { useEffect, useRef } from "react";
import type { DevLogEntry } from "../lib/types";

interface Props {
  entries: DevLogEntry[];
}

const sourceColor: Record<string, string> = {
  classifier: "text-violet-300",
  corrector: "text-cyan",
  extractor: "text-warn",
  audio: "text-ink-300",
  vad: "text-ok",
};

const levelColor: Record<string, string> = {
  debug: "text-ink-300",
  info: "text-ink-100",
  warn: "text-warn",
  error: "text-bad",
};

function fmtTime(ts: number): string {
  const d = new Date(ts);
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`;
}

export function DevLog({ entries }: Props) {
  const bodyRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    bodyRef.current?.scrollTo({
      top: bodyRef.current.scrollHeight,
      behavior: "smooth",
    });
  }, [entries]);

  return (
    <div
      ref={bodyRef}
      className="h-full space-y-0.5 overflow-y-auto rounded-lg border border-ink-600 bg-ink-900 p-3 font-mono text-xs"
    >
      {entries.length === 0 && (
        <div className="text-ink-300">(nessun evento)</div>
      )}
      {entries.map((e, i) => (
        <div key={i} className="flex gap-2">
          <span className="tabular-nums text-ink-300">{fmtTime(e.ts)}</span>
          <span
            className={`${sourceColor[e.source] ?? "text-ink-300"} w-20 shrink-0`}
          >
            [{e.source}]
          </span>
          <span className={levelColor[e.level] ?? "text-ink-100"}>
            {e.message}
          </span>
        </div>
      ))}
    </div>
  );
}
