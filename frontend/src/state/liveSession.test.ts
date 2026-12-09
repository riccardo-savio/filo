import { describe, expect, it } from "vitest";
import type { ChecklistItem, DevLogEntry, Session } from "../lib/types";
import {
  MAX_LOG_ENTRIES,
  initLiveState,
  liveSessionReducer,
} from "./liveSession";

const item = (id: string, state: ChecklistItem["state"]): ChecklistItem => ({
  id,
  title: `Item ${id}`,
  description: null,
  state,
  evidence: null,
  confidence: null,
  order: 0,
});

const session: Session = {
  id: "s1",
  title: "Call",
  created_at: "2026-12-07T10:00:00Z",
  ended_at: null,
  transcript: "inizio",
  items: [item("a", "open")],
};

const log = (n: number): DevLogEntry => ({
  ts: n,
  source: "test",
  level: "info",
  message: `log ${n}`,
});

describe("liveSessionReducer", () => {
  it("starts from the session's items and transcript", () => {
    const state = initLiveState(session);

    expect(state.items).toEqual(session.items);
    expect(state.transcript).toBe("inizio");
    expect(state.suggestions).toEqual([]);
    expect(state.error).toBeNull();
  });

  it("replaces the checklist on checklist_delta", () => {
    const items = [item("a", "discussed"), item("b", "candidate")];

    const next = liveSessionReducer(initLiveState(session), {
      type: "ws",
      event: { type: "checklist_delta", items },
      ts: 1,
    });

    expect(next.items).toEqual(items);
  });

  it("replaces the transcript on transcript_set", () => {
    const next = liveSessionReducer(initLiveState(session), {
      type: "ws",
      event: { type: "transcript_set", text: "nuovo testo" },
      ts: 1,
    });

    expect(next.transcript).toBe("nuovo testo");
  });

  it("surfaces server errors", () => {
    const next = liveSessionReducer(initLiveState(session), {
      type: "ws",
      event: { type: "error", message: "another session is active" },
      ts: 1,
    });

    expect(next.error).toBe("another session is active");
  });

  it("turns server log events into log entries", () => {
    const next = liveSessionReducer(initLiveState(session), {
      type: "ws",
      event: { type: "log", source: "classifier", level: "warn", message: "x" },
      ts: 42,
    });

    expect(next.logs).toEqual([
      { ts: 42, source: "classifier", level: "warn", message: "x" },
    ]);
  });

  it(`keeps only the last ${MAX_LOG_ENTRIES} log entries`, () => {
    let state = initLiveState(session);
    for (let n = 0; n <= MAX_LOG_ENTRIES; n++) {
      state = liveSessionReducer(state, { type: "log", entry: log(n) });
    }

    expect(state.logs).toHaveLength(MAX_LOG_ENTRIES);
    expect(state.logs[0].ts).toBe(1);
    expect(state.logs[state.logs.length - 1].ts).toBe(MAX_LOG_ENTRIES);
  });

  it("sets and clears the error", () => {
    const withError = liveSessionReducer(initLiveState(session), {
      type: "error",
      message: "boom",
    });
    const cleared = liveSessionReducer(withError, {
      type: "error",
      message: null,
    });

    expect(withError.error).toBe("boom");
    expect(cleared.error).toBeNull();
  });
});

describe("liveSessionReducer notes", () => {
  it("replaces notes on notes_set", () => {
    const sections = [
      { id: "s1", title: "T", author: "llm" as const, order: 0, blocks: [] },
    ];
    const state = initLiveState(session);
    expect(state.notes).toEqual([]);

    const next = liveSessionReducer(state, {
      type: "ws",
      event: { type: "notes_set", sections },
      ts: 1,
    });

    expect(next.notes).toEqual(sections);
  });

  it("sets ended on the ended action", () => {
    const state = initLiveState(session);
    expect(state.ended).toBe(false);
    expect(liveSessionReducer(state, { type: "ended" }).ended).toBe(true);
    expect(
      initLiveState({ ...session, ended_at: "2026-12-07T11:00:00Z" }).ended,
    ).toBe(true);
  });
});
