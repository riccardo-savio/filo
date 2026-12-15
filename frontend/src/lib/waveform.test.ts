import { describe, expect, it } from "vitest";
import { barHeights } from "./waveform";

describe("barHeights", () => {
  it("is flat at 0.15 when the level is 0", () => {
    expect(barHeights(0, 8, 1.3)).toEqual(Array(8).fill(0.15));
  });

  it("stays within 0.15..1 and varies across bars at full level", () => {
    const h = barHeights(1, 8, 0.7);
    expect(h).toHaveLength(8);
    expect(Math.max(...h)).toBeLessThanOrEqual(1);
    expect(Math.min(...h)).toBeGreaterThanOrEqual(0.15);
    expect(new Set(h.map((x) => x.toFixed(4))).size).toBeGreaterThan(1);
  });

  it("moves over time", () => {
    expect(barHeights(1, 8, 0)).not.toEqual(barHeights(1, 8, 0.5));
  });
});
