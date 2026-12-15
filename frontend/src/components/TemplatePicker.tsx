import type { Template } from "../lib/types";

interface Props {
  templates: Template[];
  selectedId: string | null;
  onSelect: (id: string | null) => void;
}

function optionClass(selected: boolean): string {
  return `focus-ring text-left rounded-lg border px-3 py-2 text-sm transition-colors ${
    selected
      ? "border-violet bg-violet/15 text-white"
      : "border-ink-600 bg-ink-800 text-ink-100 hover:bg-ink-700"
  }`;
}

export function TemplatePicker({ templates, selectedId, onSelect }: Props) {
  return (
    <div className="flex flex-col gap-2">
      <button
        type="button"
        aria-pressed={selectedId === null}
        onClick={() => onSelect(null)}
        className={optionClass(selectedId === null)}
      >
        Partire da zero
      </button>
      {templates.map((t) => (
        <button
          key={t.id}
          type="button"
          aria-pressed={selectedId === t.id}
          onClick={() => onSelect(t.id)}
          className={optionClass(selectedId === t.id)}
        >
          <div className="font-medium">{t.name}</div>
          <div className="text-xs text-ink-300">{t.items.length} punti</div>
        </button>
      ))}
    </div>
  );
}
