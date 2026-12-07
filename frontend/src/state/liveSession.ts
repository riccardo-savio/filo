import type {
  ChecklistItem,
  DevLogEntry,
  NoteSection,
  Session,
  Suggestion,
  WSEvent,
} from "../lib/types";

export const MAX_LOG_ENTRIES = 300;

export interface LiveState {
  items: ChecklistItem[];
  suggestions: Suggestion[];
  notes: NoteSection[];
  ended: boolean;
  transcript: string;
  logs: DevLogEntry[];
  error: string | null;
}

export type LiveAction =
  | { type: "ws"; event: WSEvent; ts: number }
  | { type: "log"; entry: DevLogEntry }
  | { type: "error"; message: string | null }
  | { type: "ended" };

export function initLiveState(session: Session): LiveState {
  return {
    items: session.items,
    suggestions: [],
    notes: [],
    ended: session.ended_at !== null,
    transcript: session.transcript,
    logs: [],
    error: null,
  };
}

function appendLog(logs: DevLogEntry[], entry: DevLogEntry): DevLogEntry[] {
  const next = [...logs, entry];
  return next.length > MAX_LOG_ENTRIES ? next.slice(-MAX_LOG_ENTRIES) : next;
}

function applyEvent(state: LiveState, event: WSEvent, ts: number): LiveState {
  switch (event.type) {
    case "transcript_set":
      return { ...state, transcript: event.text };
    case "checklist_delta":
      return { ...state, items: event.items };
    case "suggestions_set":
      return { ...state, suggestions: event.suggestions };
    case "notes_set":
      return { ...state, notes: event.sections };
    case "log":
      return {
        ...state,
        logs: appendLog(state.logs, {
          ts,
          source: event.source,
          level: event.level,
          message: event.message,
        }),
      };
    case "error":
      return { ...state, error: event.message };
  }
}

export function liveSessionReducer(
  state: LiveState,
  action: LiveAction,
): LiveState {
  switch (action.type) {
    case "ws":
      return applyEvent(state, action.event, action.ts);
    case "log":
      return { ...state, logs: appendLog(state.logs, action.entry) };
    case "error":
      return { ...state, error: action.message };
    case "ended":
      return { ...state, ended: true };
  }
}
