import { act, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { DEMO_LINES } from "../lib/demoScript";
import { useDemoTranscript } from "./useDemoTranscript";

describe("useDemoTranscript", () => {
  beforeEach(() => {
    vi.useFakeTimers();
  });
  afterEach(() => {
    vi.useRealTimers();
  });

  it("plays every scripted line once, in order", () => {
    const onText = vi.fn();
    const { result } = renderHook(() =>
      useDemoTranscript({ onText, intervalMs: 10 }),
    );

    act(() => result.current.start());
    act(() => vi.advanceTimersByTime(10 * (DEMO_LINES.length + 5)));

    expect(onText.mock.calls.map(([line]) => line)).toEqual(DEMO_LINES);
  });

  it("stays recording after the last line until stopped", () => {
    const { result } = renderHook(() =>
      useDemoTranscript({ onText: vi.fn(), intervalMs: 10 }),
    );

    act(() => result.current.start());
    act(() => vi.advanceTimersByTime(10 * (DEMO_LINES.length + 5)));
    expect(result.current.recording).toBe(true);

    act(() => result.current.stop());
    expect(result.current.recording).toBe(false);
  });
});
