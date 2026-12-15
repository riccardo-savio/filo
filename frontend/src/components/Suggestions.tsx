import { useState } from "react";
import type { Suggestion, SuggestionConfidence } from "../lib/types";

const confidenceLabel: Record<SuggestionConfidence, string> = {
  high: "alta",
  medium: "media",
};

const confidenceStyle: Record<SuggestionConfidence, string> = {
  high: "border-ok/40 bg-ok/10 text-ok",
  medium: "border-warn/40 bg-warn/10 text-warn",
};

interface Props {
  suggestions: Suggestion[];
  onAccept: (id: string) => Promise<unknown> | void;
  onReject: (id: string) => Promise<unknown> | void;
}

export function Suggestions({ suggestions, onAccept, onReject }: Props) {
  if (suggestions.length === 0) {
    return (
      <div className="flex-1 flex items-center justify-center text-sm italic text-ink-300">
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
      className={`rounded-lg border border-dashed border-violet/60 bg-violet/5 p-3 ${
        busy ? "opacity-60" : ""
      }`}
    >
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <div className="flex items-baseline gap-2 flex-wrap">
            <span className="text-sm text-violet-300">✦</span>
            <span className="font-medium text-white">{suggestion.title}</span>
            {suggestion.confidence && (
              <span
                className={`rounded-full border px-1.5 py-0.5 text-[10px] uppercase tracking-wide ${confidenceStyle[suggestion.confidence]}`}
              >
                conf {confidenceLabel[suggestion.confidence]}
              </span>
            )}
          </div>
          {suggestion.description && (
            <p className="mt-0.5 text-sm text-ink-100">
              {suggestion.description}
            </p>
          )}
          {suggestion.rationale && (
            <p className="mt-1 text-xs italic text-ink-300">
              {suggestion.rationale}
            </p>
          )}
          {suggestion.evidence && (
            <>
              <button
                type="button"
                className="focus-ring mt-1 rounded text-xs text-violet-300 underline"
                onClick={() => setShowEvidence((v) => !v)}
              >
                {showEvidence ? "nascondi evidenza" : "mostra evidenza"}
              </button>
              {showEvidence && (
                <blockquote className="mt-1 border-l-2 border-violet pl-2 text-sm italic text-ink-100">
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
            className="btn-primary px-2 py-1 text-xs"
            onClick={() => run(() => onAccept(suggestion.id))}
          >
            Aggiungi
          </button>
          <button
            type="button"
            disabled={busy}
            className="btn-ghost px-2 py-1 text-xs"
            onClick={() => run(() => onReject(suggestion.id))}
          >
            Ignora
          </button>
        </div>
      </div>
    </li>
  );
}
