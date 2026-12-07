import { useEffect, useRef, useState } from "react";
import type { DevLogEntry } from "../lib/types";

interface Props {
  entries: DevLogEntry[];
}

const sourceColor: Record<string, string> = {
  classifier: "text-indigo-400",
  corrector: "text-violet-400",
  extractor: "text-amber-400",
  audio: "text-sky-400",
  vad: "text-emerald-400",
};

const levelColor: Record<string, string> = {
  debug: "text-slate-400",
  info: "text-slate-700",
  warn: "text-amber-600",
  error: "text-rose-600",
};

function fmtTime(ts: number): string {
  const d = new Date(ts);
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`;
}

export function DevLog({ entries }: Props) {
  const [open, setOpen] = useState(true);
  const bodyRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    bodyRef.current?.scrollTo({
      top: bodyRef.current.scrollHeight,
      behavior: "smooth",
    });
  }, [entries, open]);

  return (
    <aside className="border-t border-slate-200 bg-slate-900 text-slate-100">
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        className="w-full flex items-center justify-between px-4 py-2 text-xs uppercase tracking-wider text-slate-400 hover:text-slate-200"
      >
        <span>Dev log · {entries.length}</span>
        <span>{open ? "nascondi" : "mostra"}</span>
      </button>
      {open && (
        <div
          ref={bodyRef}
          className="h-40 overflow-y-auto font-mono text-xs px-4 pb-2 space-y-0.5"
        >
          {entries.length === 0 && (
            <div className="text-slate-500">(nessun evento)</div>
          )}
          {entries.map((e, i) => (
            <div key={i} className="flex gap-2">
              <span className="text-slate-500 tabular-nums">
                {fmtTime(e.ts)}
              </span>
              <span
                className={`${sourceColor[e.source] ?? "text-slate-300"} w-20 shrink-0`}
              >
                [{e.source}]
              </span>
              <span className={levelColor[e.level] ?? "text-slate-100"}>
                {e.message}
              </span>
            </div>
          ))}
        </div>
      )}
    </aside>
  );
}
