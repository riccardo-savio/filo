import { describe, expect, it } from "vitest";
import { parseWSEvent } from "./wsEvents";

describe("parseWSEvent", () => {
  it("returns null for non-JSON payloads", () => {
    expect(parseWSEvent("not json")).toBeNull();
  });

  it("returns null for binary payloads", () => {
    expect(parseWSEvent(new ArrayBuffer(4))).toBeNull();
  });

  it("returns null for unknown event types", () => {
    expect(parseWSEvent('{"type":"nope"}')).toBeNull();
  });

  it("returns the typed event for a known type", () => {
    expect(parseWSEvent('{"type":"transcript_set","text":"ciao"}')).toEqual({
      type: "transcript_set",
      text: "ciao",
    });
  });
});

describe("parseWSEvent notes_set", () => {
  it("parses a notes_set event", () => {
    const sections = [
      {
        id: "s1",
        title: "Budget",
        author: "llm",
        order: 0,
        blocks: [{ id: "b1", text: "ok", author: "user", order: 0 }],
      },
    ];
    expect(
      parseWSEvent(JSON.stringify({ type: "notes_set", sections })),
    ).toEqual({ type: "notes_set", sections });
  });
});
