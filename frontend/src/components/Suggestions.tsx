import { useState } from "react";
import type { Suggestion, SuggestionConfidence } from "../lib/types";

const confidenceLabel: Record<SuggestionConfidence, string> = {
  high: "alta",
  medium: "media",
};

const confidenceStyle: Record<SuggestionConfidence, string> = {
  high: "bg-emerald-100 text-emerald-800",
  medium: "bg-amber-100 text-amber-800",
};

interface Props {
  suggestions: Suggestion[];
  onAccept: (id: string) => Promise<unknown> | void;
  onReject: (id: string) => Promise<unknown> | void;
}

export function Suggestions({ suggestions, onAccept, onReject }: Props) {
  if (suggestions.length === 0) {
    return (
      <div className="flex-1 flex items-center justify-center text-sm text-slate-400 italic">
        <p className="max-w-xs text-center">
          In attesa di nuovi suggerimenti dalla conversazione…
        </p>
      </div>
    );
  }
  return (
    <ul className="flex flex-col gap-2">
      {suggestions.map((s) => (
        <SuggestionCard
          key={s.id}
          suggestion={s}
          onAccept={onAccept}
          onReject={onReject}
        />
      ))}
    </ul>
  );
}

function SuggestionCard({
  suggestion,
  onAccept,
  onReject,
}: {
  suggestion: Suggestion;
  onAccept: Props["onAccept"];
  onReject: Props["onReject"];
}) {
  const [busy, setBusy] = useState(false);
  const [showEvidence, setShowEvidence] = useState(false);

  async function run(fn: () => Promise<unknown> | void) {
    setBusy(true);
    try {
      await fn();
    } finally {
      setBusy(false);
    }
  }

  return (
    <li
      className={`rounded-lg border-2 border-amber-300 bg-amber-50 p-3 shadow-sm ${
        busy ? "opacity-60" : ""
      }`}
    >
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <div className="flex items-baseline gap-2 flex-wrap">
            <span className="text-amber-600 text-sm">✦</span>
            <span className="font-medium">{suggestion.title}</span>
            {suggestion.confidence && (
              <span
                className={`text-[10px] uppercase tracking-wide rounded px-1.5 py-0.5 ${confidenceStyle[suggestion.confidence]}`}
              >
                conf {confidenceLabel[suggestion.confidence]}
              </span>
            )}
          </div>
          {suggestion.description && (
            <p className="text-sm text-slate-700 mt-0.5">
              {suggestion.description}
            </p>
          )}
          {suggestion.rationale && (
            <p className="text-xs text-slate-600 italic mt-1">
              {suggestion.rationale}
            </p>
          )}
          {suggestion.evidence && (
            <>
              <button
                type="button"
                className="text-xs text-amber-700 underline mt-1"
                onClick={() => setShowEvidence((v) => !v)}
              >
                {showEvidence ? "nascondi evidenza" : "mostra evidenza"}
              </button>
              {showEvidence && (
                <blockquote className="text-sm italic text-slate-700 border-l-2 border-amber-400 pl-2 mt-1">
                  "{suggestion.evidence}"
                </blockquote>
              )}
            </>
          )}
        </div>
        <div className="flex flex-col gap-1 shrink-0">
          <button
            type="button"
            disabled={busy}
            className="px-2 py-1 text-xs rounded bg-emerald-600 text-white hover:bg-emerald-700 disabled:opacity-50"
            onClick={() => run(() => onAccept(suggestion.id))}
          >
            Aggiungi
          </button>
          <button
            type="button"
            disabled={busy}
            className="px-2 py-1 text-xs rounded bg-slate-200 text-slate-800 hover:bg-slate-300 disabled:opacity-50"
            onClick={() => run(() => onReject(suggestion.id))}
          >
            Ignora
          </button>
        </div>
      </div>
    </li>
  );
}
