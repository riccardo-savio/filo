import { describe, expect, it } from "vitest";
import { lastSentences } from "./subtitles";

describe("lastSentences", () => {
  it("puts the final sentence in last and the one before it in before", () => {
    expect(lastSentences("Prima frase. Seconda frase.")).toEqual({
      before: "Prima frase.",
      last: "Seconda frase.",
    });
  });

  it("keeps only the last n sentences", () => {
    expect(lastSentences("Uno. Due! Tre? Quattro…")).toEqual({
      before: "Tre?",
      last: "Quattro…",
    });
  });

  it("treats a trailing unfinished sentence as last", () => {
    expect(lastSentences("Uno. Due.\nE poi stavamo dicendo")).toEqual({
      before: "Due.",
      last: "E poi stavamo dicendo",
    });
  });

  it("does not split on a dot inside a number", () => {
    expect(lastSentences("Costa 3.5 euro").last).toBe("Costa 3.5 euro");
  });

  it("returns empty strings for an empty transcript", () => {
    expect(lastSentences("  \n ")).toEqual({ before: "", last: "" });
  });

  it("caps an unpunctuated hour-long transcript at 160 chars without cutting a word", () => {
    const words = Array.from({ length: 3000 }, (_, i) => `parola${i}`);
    const text = words.join(" ");

    const { before, last } = lastSentences(text);

    expect(before).toBe("");
    expect(last.length).toBeLessThanOrEqual(160);
    expect(last.length).toBeGreaterThan(100);
    expect(text.endsWith(last)).toBe(true);
    // The first shown word is a whole word of the transcript.
    expect(words).toContain(last.split(" ")[0]);
    expect(text[text.length - last.length - 1]).toBe(" ");
  });
});
