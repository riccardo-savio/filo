import { useEffect, useState } from "react";
import { api } from "../lib/api";
import { TemplatePicker } from "../components/TemplatePicker";
import { MeetingList } from "../components/MeetingList";
import type {
  ChecklistItemIn,
  Session,
  Template,
  WikiRunSummary,
} from "../lib/types";

interface Props {
  onSessionCreated: (s: Session) => void;
}

export function PreSession({ onSessionCreated }: Props) {
  const [templates, setTemplates] = useState<Template[]>([]);
  const [selectedTemplateId, setSelectedTemplateId] = useState<string | null>(
    null,
  );
  const [title, setTitle] = useState("");
  const [items, setItems] = useState<ChecklistItemIn[]>([
    { title: "", description: "" },
  ]);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [sessions, setSessions] = useState<Session[]>([]);
  const [runs, setRuns] = useState<WikiRunSummary[]>([]);
  const [optionsOpen, setOptionsOpen] = useState(false);

  useEffect(() => {
    api
      .listTemplates()
      .then(setTemplates)
      .catch((e) => setError(String(e)));
  }, []);

  useEffect(() => {
    api
      .listSessions()
      .then(setSessions)
      .catch((e) => setError(String(e)));
    // Wiki status chips are decoration: a failure here must not block the page.
    api
      .listWikiRuns()
      .then(setRuns)
      .catch(() => setRuns([]));
  }, []);

  async function open(sess: Session) {
    setError(null);
    try {
      onSessionCreated(await api.getSession(sess.id));
    } catch (e) {
      setError(String(e));
    }
  }

  function selectTemplate(id: string | null) {
    setSelectedTemplateId(id);
    if (id === null) {
      setItems([{ title: "", description: "" }]);
      return;
    }
    const t = templates.find((x) => x.id === id);
    if (t) {
      setTitle(t.name);
      setItems(t.items.map((i) => ({ ...i })));
    }
  }

  function updateItem(i: number, patch: Partial<ChecklistItemIn>) {
    setItems((prev) =>
      prev.map((it, idx) => (idx === i ? { ...it, ...patch } : it)),
    );
  }

  function addItem() {
    setItems((prev) => [...prev, { title: "", description: "" }]);
  }

  function removeItem(i: number) {
    setItems((prev) => prev.filter((_, idx) => idx !== i));
  }

  async function start() {
    setError(null);
    const cleaned = items
      .map((i) => ({
        title: i.title.trim(),
        description: (i.description ?? "").trim() || null,
      }))
      .filter((i) => i.title.length > 0);
    setBusy(true);
    try {
      const sess = await api.createSession(
        title.trim() || "Nuova sessione",
        cleaned,
      );
      onSessionCreated(sess);
    } catch (e) {
      setError(String(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="mx-auto flex max-w-[720px] flex-col gap-8 px-6 py-12">
      <header className="flex flex-col gap-1 text-center">
        <h1 className="font-display text-4xl font-bold tracking-tight text-white">
          Filo
        </h1>
        <p className="text-ink-300">Appunti automatici dalle tue riunioni</p>
      </header>

      <form
        className="flex flex-col gap-3 sm:flex-row"
        onSubmit={(e) => {
          e.preventDefault();
          if (!busy) void start();
        }}
      >
        <input
          className="focus-ring min-w-0 flex-1 rounded-xl border border-ink-600 bg-ink-800 px-4 py-3 font-display text-lg text-white placeholder:text-ink-300"
          aria-label="Titolo riunione"
          placeholder="Di cosa parlate?"
          value={title}
          onChange={(e) => setTitle(e.target.value)}
        />
        <button
          type="submit"
          disabled={busy}
          className="btn-primary px-6 py-3 text-base"
        >
          Nuova riunione
        </button>
      </form>
      {error && <p className="text-sm text-bad">{error}</p>}

      <div className="flex flex-col gap-3">
        <button
          type="button"
          aria-expanded={optionsOpen}
          aria-controls="pre-session-options"
          onClick={() => setOptionsOpen((o) => !o)}
          className="btn-ghost self-start"
        >
          <span aria-hidden="true">{optionsOpen ? "▾" : "▸"}</span>
          Opzioni
        </button>
        {optionsOpen && (
          <div
            id="pre-session-options"
            className="panel grid gap-6 p-4 md:grid-cols-[220px_1fr]"
          >
            <div className="flex flex-col gap-2">
              <h2 className="label">Template</h2>
              <TemplatePicker
                templates={templates}
                selectedId={selectedTemplateId}
                onSelect={selectTemplate}
              />
            </div>
            <div className="flex flex-col gap-2">
              <h2 className="label">Checklist (facoltativa)</h2>
              {items.map((it, i) => (
                <div
                  key={i}
                  className="grid grid-cols-[1fr_auto] items-start gap-2 rounded-lg border border-ink-600 bg-ink-900 p-2"
                >
                  <div className="flex flex-col gap-1">
                    <input
                      className="focus-ring rounded-md border border-ink-600 bg-ink-800 px-2 py-1 text-ink-100 placeholder:text-ink-300"
                      placeholder="Titolo punto"
                      value={it.title}
                      onChange={(e) => updateItem(i, { title: e.target.value })}
                    />
                    <input
                      className="focus-ring rounded-md border border-ink-600 bg-ink-800 px-2 py-1 text-sm text-ink-100 placeholder:text-ink-300"
                      placeholder="Descrizione (opzionale)"
                      value={it.description ?? ""}
                      onChange={(e) =>
                        updateItem(i, { description: e.target.value })
                      }
                    />
                  </div>
                  <button
                    type="button"
                    aria-label="rimuovi"
                    className="btn-ghost px-2 text-xl"
                    onClick={() => removeItem(i)}
                  >
                    ×
                  </button>
                </div>
              ))}
              <button
                type="button"
                onClick={addItem}
                className="btn-ghost self-start"
              >
                + Aggiungi punto
              </button>
            </div>
          </div>
        )}
      </div>

      <MeetingList
        sessions={sessions}
        runs={runs}
        onOpen={(x) => void open(x)}
      />
    </div>
  );
}
