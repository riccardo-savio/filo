import { useEffect, useState } from "react";
import { api } from "../lib/api";
import { TemplatePicker } from "../components/TemplatePicker";
import type { ChecklistItemIn, Session, Template } from "../lib/types";

interface Props {
  onSessionCreated: (s: Session) => void;
}

export function PreSession({ onSessionCreated }: Props) {
  const [templates, setTemplates] = useState<Template[]>([]);
  const [selectedTemplateId, setSelectedTemplateId] = useState<string | null>(
    null,
  );
  const [title, setTitle] = useState("Nuova sessione");
  const [items, setItems] = useState<ChecklistItemIn[]>([
    { title: "", description: "" },
  ]);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    api
      .listTemplates()
      .then(setTemplates)
      .catch((e) => setError(String(e)));
  }, []);

  useEffect(() => {
    if (selectedTemplateId === null) {
      setItems([{ title: "", description: "" }]);
      return;
    }
    const t = templates.find((x) => x.id === selectedTemplateId);
    if (t) {
      setTitle(t.name);
      setItems(t.items.map((i) => ({ ...i })));
    }
  }, [selectedTemplateId, templates]);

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
    if (cleaned.length === 0) {
      setError("Aggiungi almeno un punto alla checklist.");
      return;
    }
    setBusy(true);
    try {
      const sess = await api.createSession(title.trim() || "Sessione", cleaned);
      onSessionCreated(sess);
    } catch (e) {
      setError(String(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="max-w-4xl mx-auto p-6 grid md:grid-cols-[240px_1fr] gap-6">
      <aside>
        <h2 className="text-sm font-semibold uppercase tracking-wide text-slate-500 mb-2">
          Template
        </h2>
        <TemplatePicker
          templates={templates}
          selectedId={selectedTemplateId}
          onSelect={setSelectedTemplateId}
        />
      </aside>
      <section className="flex flex-col gap-4">
        <label className="flex flex-col gap-1">
          <span className="text-sm text-slate-600">Titolo sessione</span>
          <input
            className="rounded border border-slate-300 px-3 py-2"
            value={title}
            onChange={(e) => setTitle(e.target.value)}
          />
        </label>
        <div className="flex flex-col gap-2">
          <h3 className="text-sm font-semibold uppercase tracking-wide text-slate-500">
            Checklist
          </h3>
          {items.map((it, i) => (
            <div
              key={i}
              className="grid grid-cols-[1fr_auto] gap-2 items-start rounded border border-slate-200 p-2 bg-white"
            >
              <div className="flex flex-col gap-1">
                <input
                  className="rounded border border-slate-300 px-2 py-1"
                  placeholder="Titolo punto"
                  value={it.title}
                  onChange={(e) => updateItem(i, { title: e.target.value })}
                />
                <input
                  className="rounded border border-slate-200 px-2 py-1 text-sm"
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
                className="text-slate-500 hover:text-rose-600 text-xl px-2"
                onClick={() => removeItem(i)}
              >
                ×
              </button>
            </div>
          ))}
          <button
            type="button"
            onClick={addItem}
            className="self-start text-sm text-slate-600 hover:text-slate-900"
          >
            + Aggiungi punto
          </button>
        </div>
        {error && <p className="text-sm text-rose-600">{error}</p>}
        <button
          type="button"
          disabled={busy}
          onClick={start}
          className="self-start px-4 py-2 rounded bg-slate-900 text-white font-medium hover:bg-slate-800 disabled:opacity-50"
        >
          Crea sessione
        </button>
      </section>
    </div>
  );
}
