import type { WSEvent } from "./types";

const KNOWN_TYPES: ReadonlySet<string> = new Set<WSEvent["type"]>([
  "transcript_set",
  "checklist_delta",
  "suggestions_set",
  "notes_set",
  "log",
  "error",
]);

/**
 * Decode a server WebSocket message. Anything that is not a JSON object with
 * a known `type` is ignored (returns null) rather than crashing the UI.
 */
export function parseWSEvent(raw: unknown): WSEvent | null {
  if (typeof raw !== "string") return null;
  let data: unknown;
  try {
    data = JSON.parse(raw);
  } catch {
    return null;
  }
  if (
    typeof data !== "object" ||
    data === null ||
    !KNOWN_TYPES.has((data as { type?: unknown }).type as string)
  ) {
    return null;
  }
  return data as WSEvent;
}
