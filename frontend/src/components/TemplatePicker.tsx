import type { Template } from "../lib/types";

interface Props {
  templates: Template[];
  selectedId: string | null;
  onSelect: (id: string | null) => void;
}

export function TemplatePicker({ templates, selectedId, onSelect }: Props) {
  return (
    <div className="flex flex-col gap-2">
      <button
        type="button"
        onClick={() => onSelect(null)}
        className={`text-left rounded border px-3 py-2 text-sm ${
          selectedId === null
            ? "border-slate-900 bg-slate-900 text-white"
            : "border-slate-300 hover:bg-slate-100"
        }`}
      >
        Partire da zero
      </button>
      {templates.map((t) => (
        <button
          key={t.id}
          type="button"
          onClick={() => onSelect(t.id)}
          className={`text-left rounded border px-3 py-2 text-sm ${
            selectedId === t.id
              ? "border-slate-900 bg-slate-900 text-white"
              : "border-slate-300 hover:bg-slate-100"
          }`}
        >
          <div className="font-medium">{t.name}</div>
          <div className="text-xs opacity-75">{t.items.length} punti</div>
        </button>
      ))}
    </div>
  );
}
