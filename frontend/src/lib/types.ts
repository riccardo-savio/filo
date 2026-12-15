export type ItemState = "open" | "candidate" | "discussed";

export interface ChecklistItemIn {
  title: string;
  description?: string | null;
}

export interface ChecklistItem {
  id: string;
  title: string;
  description: string | null;
  state: ItemState;
  evidence: string | null;
  confidence: number | null;
  order: number;
}

export interface Session {
  id: string;
  title: string;
  created_at: string;
  ended_at: string | null;
  transcript: string;
  items: ChecklistItem[];
}

export interface Template {
  id: string;
  name: string;
  items: ChecklistItemIn[];
}

export type LogLevel = "debug" | "info" | "warn" | "error";

export interface DevLogEntry {
  ts: number;
  source: string;
  level: LogLevel;
  message: string;
}

export type SuggestionConfidence = "high" | "medium";

export interface Suggestion {
  id: string;
  title: string;
  description: string | null;
  rationale: string;
  evidence: string | null;
  confidence: SuggestionConfidence | null;
}

export type NoteAuthor = "llm" | "user";

export interface NoteBlock {
  id: string;
  text: string;
  author: NoteAuthor;
  order: number;
}

export interface NoteSection {
  id: string;
  title: string;
  author: NoteAuthor;
  order: number;
  blocks: NoteBlock[];
}

export type WSEvent =
  | { type: "transcript_set"; text: string }
  | { type: "checklist_delta"; items: ChecklistItem[] }
  | { type: "suggestions_set"; suggestions: Suggestion[] }
  | { type: "notes_set"; sections: NoteSection[] }
  | { type: "log"; source: string; level: LogLevel; message: string }
  | { type: "error"; message: string };

// "chrome": microphone transcribed by Chrome's own speech recognition
// instead of the backend transcription service.
// "demo": a scripted transcript (no microphone), see lib/demoScript.ts.
export type AudioSource = "microphone" | "tab" | "chrome" | "demo";

export type WikiRunStatus =
  "pending" | "running" | "done" | "failed" | "reverted";

export type WikiPageOutcome =
  "created" | "updated" | "review" | "conflict" | "failed" | "skipped";

export interface WikiPage {
  name: string;
  action: "create" | "update";
  outcome: WikiPageOutcome;
  /** Absolute path on disk. */
  path: string | null;
  removed: string[];
  error: string | null;
}

export interface WikiRun {
  status: WikiRunStatus;
  error: string | null;
  meeting_path: string | null;
  transcript_path: string | null;
  pages: WikiPage[];
  can_retry: boolean;
  can_revert: boolean;
}

export interface WikiRunSummary {
  session_id: string;
  status: WikiRunStatus;
  review: number;
  failed: number;
}
