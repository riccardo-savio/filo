import { describe, expect, it } from "vitest";
import { dropTarget } from "./notesOrder";
import type { NoteSection } from "./types";

const sec = (id: string, blocks: string[]): NoteSection => ({
  id,
  title: id,
  author: "user",
  order: 0,
  blocks: blocks.map((b, i) => ({ id: b, text: b, author: "user", order: i })),
});
const sections = [sec("s1", ["a", "b", "c"]), sec("s2", ["d"])];

describe("dropTarget", () => {
  it("moves within a section before the hovered block", () => {
    expect(dropTarget(sections, "a", "c", "s1")).toEqual({
      section_id: "s1",
      index: 1,
    });
    expect(dropTarget(sections, "c", "a", "s1")).toEqual({
      section_id: "s1",
      index: 0,
    });
  });

  it("moves to the end of another section", () => {
    expect(dropTarget(sections, "a", null, "s2")).toEqual({
      section_id: "s2",
      index: 1,
    });
  });

  it("moves before a block of another section", () => {
    expect(dropTarget(sections, "a", "d", "s2")).toEqual({
      section_id: "s2",
      index: 0,
    });
  });

  it("moves to the end of its own section", () => {
    expect(dropTarget(sections, "a", null, "s1")).toEqual({
      section_id: "s1",
      index: 2,
    });
  });

  it("returns null when dropped on itself", () => {
    expect(dropTarget(sections, "a", "a", "s1")).toBeNull();
  });
});

describe("dropTarget no-op moves", () => {
  it("returns null when the block would stay at its index", () => {
    expect(dropTarget(sections, "a", "b", "s1")).toBeNull();
    expect(dropTarget(sections, "c", null, "s1")).toBeNull();
  });
});
