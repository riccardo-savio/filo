import { useState } from "react";
import type { Session, WikiRunSummary } from "../lib/types";

interface Props {
  sessions: Session[];
  runs: WikiRunSummary[];
  onOpen: (s: Session) => void;
}

const MAX_VISIBLE = 20;

const dateFormat = new Intl.DateTimeFormat("it-IT", {
  day: "2-digit",
  month: "short",
  hour: "2-digit",
  minute: "2-digit",
});

/** "15 dic, 10:30" (dd MMM, HH:mm). */
function formatDate(iso: string): string {
  // SQLite datetimes reach us as naive UTC: add the missing offset.
  const d = new Date(/(Z|[+-]\d{2}:?\d{2})$/.test(iso) ? iso : `${iso}Z`);
  if (Number.isNaN(d.getTime())) return "";
  const part = (t: string) =>
    dateFormat.formatToParts(d).find((x) => x.type === t)?.value ?? "";
  return `${part("day")} ${part("month")}, ${part("hour")}:${part("minute")}`;
}

function wikiChip(run: WikiRunSummary): { label: string; cls: string } | null {
  const failed = {
    label: "Wiki non riuscita",
    cls: "text-bad border-bad/40",
  };
  if (run.status === "failed") return failed;
  if (run.status === "pending" || run.status === "running")
    return { label: "In corso…", cls: "text-violet-300 border-violet/50" };
  if (run.status === "reverted")
    return { label: "Annullata", cls: "text-ink-300" };
  if (run.failed > 0) return failed;
  if (run.review > 0)
    return {
      label: `Da controllare (${run.review})`,
      cls: "text-warn border-warn/40",
    };
  return { label: "Wiki aggiornata", cls: "text-ok border-ok/40" };
}

export function MeetingList({ sessions, runs, onOpen }: Props) {
  const [showAll, setShowAll] = useState(false);
  const runBySession = new Map(runs.map((r) => [r.session_id, r]));
  const sorted = [...sessions].sort((a, b) =>
    b.created_at.localeCompare(a.created_at),
  );
  const visible = showAll ? sorted : sorted.slice(0, MAX_VISIBLE);

  if (sorted.length === 0) return null;

  return (
    <section className="flex flex-col gap-2" aria-label="Riunioni recenti">
      <h2 className="label">Riunioni recenti</h2>
      <ul className="flex flex-col gap-2">
        {visible.map((s) => {
          const paused = s.ended_at === null;
          const run = runBySession.get(s.id);
          const wiki = run ? wikiChip(run) : null;
          return (
            <li
              key={s.id}
              className="panel flex items-center justify-between gap-3 px-4 py-3"
            >
              <div className="min-w-0">
                <div className="truncate font-display font-medium text-white">
                  {s.title}
                </div>
                <div className="mt-1 flex flex-wrap items-center gap-2 text-xs text-ink-300">
                  <span>{formatDate(s.created_at)}</span>
                  <span
                    className={`chip ${paused ? "text-warn border-warn/40" : "text-ink-300"}`}
                  >
                    {paused ? "In pausa" : "Terminata"}
                  </span>
                  {wiki && (
                    <span className={`chip ${wiki.cls}`}>{wiki.label}</span>
                  )}
                </div>
              </div>
              <button
                type="button"
                className={paused ? "btn-primary" : "btn"}
                onClick={() => onOpen(s)}
              >
                {paused ? "Riprendi" : "Apri"}
              </button>
            </li>
          );
        })}
      </ul>
      {!showAll && sorted.length > MAX_VISIBLE && (
        <button
          type="button"
          className="btn-ghost self-start"
          onClick={() => setShowAll(true)}
        >
          Mostra tutte
        </button>
      )}
    </section>
  );
}
