import { useState } from "react";

const FIELD =
  "focus-ring rounded-md border border-ink-600 bg-ink-900 px-2 py-1 text-sm text-ink-100 placeholder:text-ink-300 focus-visible:ring-offset-0";

interface Props {
  onAdd: (title: string, description: string | null) => Promise<unknown> | void;
}

export function AddItemForm({ onAdd }: Props) {
  const [title, setTitle] = useState("");
  const [description, setDescription] = useState("");
  const [expanded, setExpanded] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function submit() {
    const t = title.trim();
    if (!t) {
      setError("il titolo è obbligatorio");
      return;
    }
    setError(null);
    setBusy(true);
    try {
      await onAdd(t, description.trim() || null);
      setTitle("");
      setDescription("");
      setExpanded(false);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="mt-3 rounded-lg border border-dashed border-ink-600 bg-ink-800 p-2 flex flex-col gap-2">
      <div className="flex gap-2">
        <input
          className={`${FIELD} flex-1`}
          placeholder="Aggiungi un nuovo punto…"
          value={title}
          disabled={busy}
          onFocus={() => setExpanded(true)}
          onChange={(e) => setTitle(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey) {
              e.preventDefault();
              void submit();
            }
          }}
        />
        <button
          type="button"
          disabled={busy || !title.trim()}
          onClick={() => void submit()}
          aria-label="Aggiungi punto"
          className="btn-primary px-3 py-1"
        >
          +
        </button>
      </div>
      {expanded && (
        <input
          className={FIELD}
          placeholder="Descrizione (opzionale)"
          value={description}
          disabled={busy}
          onChange={(e) => setDescription(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter") {
              e.preventDefault();
              void submit();
            }
          }}
        />
      )}
      {error && <p className="text-xs text-bad">{error}</p>}
    </div>
  );
}
