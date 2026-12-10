import { describe, expect, it } from "vitest";
import { obsidianUrl } from "./obsidian";

describe("obsidianUrl", () => {
  it("encodes the absolute path", () => {
    expect(obsidianUrl("/home/u/Filo Wiki/a.md")).toBe(
      "obsidian://open?path=%2Fhome%2Fu%2FFilo%20Wiki%2Fa.md",
    );
  });
});
