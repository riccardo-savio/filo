import type { ReactNode } from "react";

export type PanelId = "checklist" | "suggestions" | "transcript" | "log";

export interface RailPanel {
  id: PanelId;
  label: string;
  icon: ReactNode;
  /** Things waiting for the user; a count badge (warn color) when > 0. */
  badge?: number;
  /** Defaults to true; a hidden panel has no icon. */
  visible?: boolean;
}

interface Props {
  panels: RailPanel[];
  activeId: PanelId | null;
  onToggle: (id: PanelId) => void;
  /** Extra controls pinned to the bottom of the rail. */
  footer?: ReactNode;
}

/** Vertical icon column on the right edge that opens the side panels. */
export function SideRail({ panels, activeId, onToggle, footer }: Props) {
  return (
    <nav
      aria-label="Pannelli"
      className="flex w-[52px] shrink-0 flex-col items-center gap-2.5 py-3"
    >
      {panels
        .filter((p) => p.visible !== false)
        .map((p) => {
          const active = p.id === activeId;
          const badge = p.badge ?? 0;
          return (
            <button
              key={p.id}
              type="button"
              data-panel-id={p.id}
              aria-label={badge > 0 ? `${p.label} (${badge})` : p.label}
              aria-expanded={active}
              title={p.label}
              onClick={() => onToggle(p.id)}
              className={`focus-ring relative flex h-9 w-9 items-center justify-center rounded-lg border transition-colors ${
                active
                  ? "border-violet/40 bg-violet/20 text-white"
                  : "border-ink-600 bg-ink-800 text-ink-300 hover:bg-ink-700 hover:text-ink-100"
              }`}
            >
              {p.icon}
              {badge > 0 && (
                <span
                  aria-hidden="true"
                  className="absolute -right-1.5 -top-1.5 min-w-4 rounded-full bg-warn px-1 text-[10px] font-semibold leading-4 text-ink-900 tabular-nums"
                >
                  {badge}
                </span>
              )}
            </button>
          );
        })}
      {footer && <div className="mt-auto">{footer}</div>}
    </nav>
  );
}
