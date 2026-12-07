import type {
  ChecklistItem,
  ChecklistItemIn,
  NoteBlock,
  NoteSection,
  Session,
  Template,
} from "./types";

const BASE =
  (import.meta.env.VITE_BACKEND_ORIGIN as string | undefined)?.replace(
    /\/$/,
    "",
  ) ?? "";

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${BASE}${path}`, {
    headers: { "Content-Type": "application/json" },
    ...init,
  });
  if (!res.ok) {
    const text = await res.text().catch(() => "");
    throw new Error(`${res.status} ${res.statusText}: ${text}`);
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
