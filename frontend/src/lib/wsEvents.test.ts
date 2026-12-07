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
