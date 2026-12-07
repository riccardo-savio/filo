import { useState } from "react";
import { api } from "../lib/api";
import type { ChecklistItem } from "../lib/types";

interface Props {
  items: ChecklistItem[];
}

const stateStyles: Record<ChecklistItem["state"], string> = {
  open: "bg-white border-slate-200",
  candidate: "bg-amber-50 border-amber-300",
  discussed: "bg-emerald-50 border-emerald-300",
};

const stateLabel: Record<ChecklistItem["state"], string> = {
  open: "Da discutere",
  candidate: "Da confermare",
  discussed: "Discusso",
};

export function Checklist({ items }: Props) {
  return (
    <ul className="flex flex-col gap-2">
      {items.map((it) => (
        <Item key={it.id} item={it} />
      ))}
    </ul>
  );
}

function Item({ item }: { item: ChecklistItem }) {
  const [busy, setBusy] = useState(false);
  const [showEvidence, setShowEvidence] = useState(false);

  async function run(fn: () => Promise<unknown>) {
    setBusy(true);
    try {
      await fn();
    } finally {
      setBusy(false);
    }
  }

  return (
    <li
      className={`rounded-lg border p-3 transition-colors ${
        stateStyles[item.state]
      } ${busy ? "opacity-60" : ""}`}
    >
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <div className="flex items-baseline gap-2">
            <span className="font-medium">{item.title}</span>
            <span className="text-xs uppercase tracking-wide text-slate-500">
              {stateLabel[item.state]}
            </span>
          </div>
          {item.description && (
            <p className="text-sm text-slate-600 mt-0.5">{item.description}</p>
          )}
          {item.state === "discussed" && item.evidence && (
            <button
              type="button"
              className="text-xs text-emerald-700 underline mt-1"
              onClick={() => setShowEvidence((v) => !v)}
            >
              {showEvidence ? "nascondi evidenza" : "mostra evidenza"}
            </button>
          )}
          {item.state === "discussed" && item.evidence && showEvidence && (
            <blockquote className="text-sm italic text-slate-700 border-l-2 border-emerald-400 pl-2 mt-1">
              "{item.evidence}"
            </blockquote>
          )}
        </div>
        <div className="flex flex-col gap-1 shrink-0">
          {item.state === "candidate" && (
            <>
              <button
                type="button"
                disabled={busy}
                className="px-2 py-1 text-xs rounded bg-emerald-600 text-white hover:bg-emerald-700 disabled:opacity-50"
                onClick={() => run(() => api.confirmItem(item.id))}
              >
                Conferma
              </button>
              <button
                type="button"
                disabled={busy}
                className="px-2 py-1 text-xs rounded bg-slate-200 text-slate-800 hover:bg-slate-300 disabled:opacity-50"
                onClick={() => run(() => api.rejectItem(item.id))}
              >
                Rifiuta
              </button>
            </>
          )}
          {item.state !== "candidate" && (
            <button
              type="button"
              disabled={busy}
              className="px-2 py-1 text-xs rounded border border-slate-300 hover:bg-slate-100 disabled:opacity-50"
              onClick={() => run(() => api.toggleItem(item.id))}
            >
              {item.state === "open" ? "Segna come fatto" : "Riapri"}
            </button>
          )}
        </div>
      </div>
    </li>
  );
}
