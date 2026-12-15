import type {
  ChecklistItem,
  ChecklistItemIn,
  NoteBlock,
  NoteSection,
  Session,
  Template,
  WikiRun,
  WikiRunSummary,
} from "./types";

const BASE =
  (import.meta.env.VITE_BACKEND_ORIGIN as string | undefined)?.replace(
    /\/$/,
    "",
  ) ?? "";

/** Non-2xx response; `message` keeps the "<status> <statusText>: <body>" form. */
export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly body: string,
    statusText: string,
  ) {
    super(`${status} ${statusText}: ${body}`);
  }

  /** The backend's `{"detail": "..."}` text, falling back to the raw body. */
  get detail(): string {
    try {
      const d = (JSON.parse(this.body) as { detail?: unknown }).detail;
      if (typeof d === "string") return d;
    } catch {
      // not JSON
    }
    return this.body || this.message;
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${BASE}${path}`, {
    headers: { "Content-Type": "application/json" },
    ...init,
  });
  if (!res.ok) {
    const text = await res.text().catch(() => "");
    throw new ApiError(res.status, text, res.statusText);
  }
  if (res.status === 204) return undefined as T;
  return (await res.json()) as T;
}

export const api = {
  listTemplates: () => request<Template[]>("/api/templates"),
  getTemplate: (id: string) => request<Template>(`/api/templates/${id}`),
  createTemplate: (name: string, items: ChecklistItemIn[]) =>
    request<Template>("/api/templates", {
      method: "POST",
      body: JSON.stringify({ name, items }),
    }),
  deleteTemplate: (id: string) =>
    request<void>(`/api/templates/${id}`, { method: "DELETE" }),

  createSession: (title: string, items: ChecklistItemIn[]) =>
    request<Session>("/api/sessions", {
      method: "POST",
      body: JSON.stringify({ title, items }),
    }),
  listSessions: () => request<Session[]>("/api/sessions"),
  getSession: (id: string) => request<Session>(`/api/sessions/${id}`),
  endSession: (id: string) =>
    request<Session>(`/api/sessions/${id}/end`, { method: "POST" }),

  confirmItem: (id: string) =>
    request<ChecklistItem>(`/api/items/${id}/confirm`, { method: "POST" }),
  rejectItem: (id: string) =>
    request<ChecklistItem>(`/api/items/${id}/reject`, { method: "POST" }),
  toggleItem: (id: string) =>
    request<ChecklistItem>(`/api/items/${id}/toggle`, { method: "POST" }),

  addItem: (sessionId: string, item: ChecklistItemIn) =>
    request<ChecklistItem>(`/api/sessions/${sessionId}/items`, {
      method: "POST",
      body: JSON.stringify(item),
    }),
  acceptSuggestion: (sessionId: string, suggestionId: string) =>
    request<ChecklistItem>(
      `/api/sessions/${sessionId}/suggestions/${suggestionId}/accept`,
      { method: "POST" },
    ),
  rejectSuggestion: (sessionId: string, suggestionId: string) =>
    request<void>(
      `/api/sessions/${sessionId}/suggestions/${suggestionId}/reject`,
      { method: "POST" },
    ),

  listNotes: (sessionId: string) =>
    request<NoteSection[]>(`/api/sessions/${sessionId}/notes`),
  addSection: (sessionId: string, title: string) =>
    request<NoteSection>(`/api/sessions/${sessionId}/notes/sections`, {
      method: "POST",
      body: JSON.stringify({ title }),
    }),
  renameSection: (sectionId: string, title: string) =>
    request<NoteSection>(`/api/notes/sections/${sectionId}`, {
      method: "PATCH",
      body: JSON.stringify({ title }),
    }),
  addBlock: (sessionId: string, sectionId: string, text: string) =>
    request<NoteBlock>(`/api/sessions/${sessionId}/notes/blocks`, {
      method: "POST",
      body: JSON.stringify({ section_id: sectionId, text }),
    }),
  patchBlock: (
    blockId: string,
    patch: { text?: string; section_id?: string; index?: number },
  ) =>
    request<NoteBlock>(`/api/notes/blocks/${blockId}`, {
      method: "PATCH",
      body: JSON.stringify(patch),
    }),
  deleteBlock: (blockId: string) =>
    request<void>(`/api/notes/blocks/${blockId}`, { method: "DELETE" }),

  listWikiRuns: () => request<WikiRunSummary[]>("/api/wiki/runs"),

  /** `null` when no wiki run exists (yet) for the session (404). */
  getWiki: async (sessionId: string): Promise<WikiRun | null> => {
    try {
      return await request<WikiRun>(`/api/sessions/${sessionId}/wiki`);
    } catch (e) {
      if (e instanceof ApiError && e.status === 404) return null;
      throw e;
    }
  },
  retryWiki: (sessionId: string) =>
    request<WikiRun>(`/api/sessions/${sessionId}/wiki/retry`, {
      method: "POST",
    }),
  revertWiki: (sessionId: string) =>
    request<WikiRun>(`/api/sessions/${sessionId}/wiki/revert`, {
      method: "POST",
    }),
};

export function wsUrl(sessionId: string): string {
  // When a backend origin is configured we use its ws scheme; otherwise rely
  // on Vite's proxy (same-origin /ws/...).
  if (BASE) {
    const wsBase = BASE.replace(/^http/, "ws");
    return `${wsBase}/ws/sessions/${sessionId}`;
  }
  const proto = window.location.protocol === "https:" ? "wss" : "ws";
  return `${proto}://${window.location.host}/ws/sessions/${sessionId}`;
}
