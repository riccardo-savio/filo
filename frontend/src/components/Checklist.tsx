import { useState } from "react";
import { api } from "../lib/api";
import type { ChecklistItem } from "../lib/types";

interface Props {
  items: ChecklistItem[];
}

const stateStyles: Record<ChecklistItem["state"], string> = {
  open: "border-ink-600 bg-ink-800",
  candidate: "border-warn/40 bg-warn/5",
  discussed: "border-ok/30 bg-ok/5",
};

const dotStyles: Record<ChecklistItem["state"], string> = {
  open: "bg-ink-400",
  candidate: "bg-warn",
  discussed: "bg-ok",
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
          <div className="flex items-center gap-2">
            <span
              aria-hidden="true"
              className={`h-2 w-2 shrink-0 rounded-full ${dotStyles[item.state]}`}
            />
            <span className="font-medium text-white">{item.title}</span>
            <span className="text-xs uppercase tracking-wide text-ink-300">
              {stateLabel[item.state]}
            </span>
          </div>
          {item.description && (
            <p className="mt-0.5 text-sm text-ink-300">{item.description}</p>
          )}
          {item.state === "discussed" && item.evidence && (
            <button
              type="button"
              className="focus-ring mt-1 rounded text-xs text-violet-300 underline"
              onClick={() => setShowEvidence((v) => !v)}
            >
              {showEvidence ? "nascondi evidenza" : "mostra evidenza"}
            </button>
          )}
          {item.state === "discussed" && item.evidence && showEvidence && (
            <blockquote className="mt-1 border-l-2 border-ok pl-2 text-sm italic text-ink-100">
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
                className="btn-ghost px-2 py-1 text-xs text-ok hover:text-ok"
                onClick={() => run(() => api.confirmItem(item.id))}
              >
                Conferma
              </button>
              <button
                type="button"
                disabled={busy}
                className="btn-ghost px-2 py-1 text-xs"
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
              className="btn-ghost px-2 py-1 text-xs"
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
