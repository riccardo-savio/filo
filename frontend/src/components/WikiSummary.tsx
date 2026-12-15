import { useCallback, useEffect, useState } from "react";
import { api, ApiError } from "../lib/api";
import { obsidianUrl } from "../lib/obsidian";
import type { WikiPageOutcome, WikiRun } from "../lib/types";

const POLL_MS = 1500;
const NOT_FOUND_GRACE_MS = 10_000;

const OUTCOME_LABEL: Record<WikiPageOutcome, string> = {
  created: "nuova",
  updated: "aggiornata",
  review: "da controllare",
  conflict: "in conflitto",
  failed: "non riuscita",
  skipped: "saltata",
};

function statusLine(run: WikiRun): string {
  switch (run.status) {
    case "pending":
    case "running":
      return "Aggiornamento wiki in corso…";
    case "done":
      return "Wiki aggiornata";
    case "failed":
      return `Aggiornamento non riuscito: ${run.error ?? "errore sconosciuto"}`;
    case "reverted":
      return "Aggiornamento annullato";
  }
}

function errorText(e: unknown): string {
  return e instanceof ApiError ? e.detail : "Operazione wiki non riuscita";
}

const OUTCOME_STYLE: Record<WikiPageOutcome, string> = {
  created: "border-ok/40 bg-ok/10 text-ok",
  updated: "border-cyan/40 bg-cyan/10 text-cyan",
  review: "border-warn/40 bg-warn/10 text-warn",
  conflict: "border-bad/40 bg-bad/10 text-bad",
  failed: "border-bad/40 bg-bad/10 text-bad",
  skipped: "border-ink-600 bg-ink-700 text-ink-300",
};

const LINK =
  "focus-ring inline-flex items-center gap-1 rounded text-violet-300 hover:underline";

export function WikiSummary({
  sessionId,
  onError,
}: {
  sessionId: string;
  onError?: (message: string) => void;
}) {
  const [run, setRun] = useState<WikiRun | null>(null);
  const [inactive, setInactive] = useState(false);
  const [connError, setConnError] = useState(false);
  const [busy, setBusy] = useState(false);
  // Bumped to (re)start polling after retry / revert.
  const [pollKey, setPollKey] = useState(0);

  useEffect(() => {
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const started = Date.now();
    let received = false;

    const tick = async () => {
      let next: WikiRun | null = null;
      try {
        next = await api.getWiki(sessionId);
        setConnError(false);
      } catch {
        // Transient failure (network, 5xx): keep polling, keep the last run.
        if (cancelled) return;
        setConnError(true);
        timer = setTimeout(() => void tick(), POLL_MS);
        return;
      }
      if (cancelled) return;
      if (next) {
        received = true;
        setRun(next);
        setInactive(false);
        if (next.status !== "pending" && next.status !== "running") return;
      } else if (!received && Date.now() - started >= NOT_FOUND_GRACE_MS) {
        // 404 for the whole grace window: no wiki for this session.
        setInactive(true);
        return;
      }
      timer = setTimeout(() => void tick(), POLL_MS);
    };
    void tick();

    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [sessionId, pollKey]);

  const act = useCallback(
    async (call: (id: string) => Promise<WikiRun>) => {
      setBusy(true);
      try {
        setRun(await call(sessionId));
        setPollKey((k) => k + 1);
      } catch (e) {
        onError?.(errorText(e));
      } finally {
        setBusy(false);
      }
    },
    [sessionId, onError],
  );

  if (inactive) {
    return <p className="text-sm text-ink-300">Wiki non attiva</p>;
  }
  if (!run) {
    return (
      <p className="text-sm text-ink-300">Preparazione aggiornamento wiki…</p>
    );
  }

  return (
    <section aria-label="Aggiornamento wiki" className="panel space-y-3 p-4">
      <p className="font-display text-sm font-semibold text-white">
        {statusLine(run)}
      </p>
      {connError && (
        <p className="text-xs text-warn">
          Connessione al server non riuscita, riprovo…
        </p>
      )}

      {run.pages.length > 0 && (
        <ul className="space-y-1 text-sm">
          {run.pages.map((p, idx) => (
            <li key={`${idx}-${p.name}`}>
              <div className="flex flex-wrap items-baseline gap-2">
                <span className="font-medium text-white">{p.name}</span>
                {p.outcome === "review" && p.removed.length > 0 ? (
                  <details className="group">
                    <summary
                      className={`chip focus-ring cursor-pointer ${OUTCOME_STYLE[p.outcome]}`}
                    >
                      <span aria-hidden="true" className="mr-1 text-[10px]">
                        <span className="group-open:hidden">▸</span>
                        <span className="hidden group-open:inline">▾</span>
                      </span>
                      {OUTCOME_LABEL[p.outcome]}
                    </summary>
                    <ul className="mt-1 list-disc pl-5 text-ink-300">
                      {p.removed.map((line, i) => (
                        <li key={i}>{line}</li>
                      ))}
                    </ul>
                  </details>
                ) : (
                  <span className={`chip ${OUTCOME_STYLE[p.outcome]}`}>
                    {OUTCOME_LABEL[p.outcome]}
                  </span>
                )}
                {p.path && (
                  <a className={LINK} href={obsidianUrl(p.path)}>
                    Apri in Obsidian ↗
                  </a>
                )}
              </div>
              {p.error && <p className="text-xs text-bad">{p.error}</p>}
            </li>
          ))}
        </ul>
      )}

      {(run.meeting_path || run.transcript_path) && (
        <div className="flex gap-4 text-sm">
          {run.meeting_path && (
            <a className={LINK} href={obsidianUrl(run.meeting_path)}>
              Appunti della riunione
            </a>
          )}
          {run.transcript_path && (
            <a className={LINK} href={obsidianUrl(run.transcript_path)}>
              Trascrizione
            </a>
          )}
        </div>
      )}

      {(run.can_revert || run.can_retry) && (
        <div className="flex gap-2">
          {run.can_revert && (
            <button
              type="button"
              disabled={busy}
              onClick={() => void act(api.revertWiki)}
              className="btn"
            >
              Annulla aggiornamento
            </button>
          )}
          {run.can_retry && (
            <button
              type="button"
              disabled={busy}
              onClick={() => void act(api.retryWiki)}
              className="btn"
            >
              Riprova
            </button>
          )}
        </div>
      )}
    </section>
  );
}
