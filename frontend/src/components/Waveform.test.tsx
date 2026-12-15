import { cleanup, render } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { Waveform } from "./Waveform";

function stubReducedMotion(reduced: boolean) {
  vi.stubGlobal(
    "matchMedia",
    vi.fn().mockReturnValue({
      matches: reduced,
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
    }),
  );
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

function transforms(container: HTMLElement) {
  return Array.from(container.querySelectorAll("[data-bar]")).map(
    (b) => (b as HTMLElement).style.transform,
  );
}

describe("Waveform", () => {
  it("renders 8 static bars when not active", () => {
    stubReducedMotion(false);
    const raf = vi.spyOn(window, "requestAnimationFrame");
    const { container } = render(<Waveform active={false} />);
    expect(transforms(container)).toEqual(Array(8).fill("scaleY(0.15)"));
    expect(raf).not.toHaveBeenCalled();
  });

  it("stays static and never animates with reduced motion", () => {
    stubReducedMotion(true);
    const raf = vi.spyOn(window, "requestAnimationFrame");
    const { container } = render(<Waveform active getLevel={() => 1} />);
    expect(transforms(container)).toEqual(Array(8).fill("scaleY(0.15)"));
    expect(raf).not.toHaveBeenCalled();
  });

  it("animates when active", () => {
    stubReducedMotion(false);
    const raf = vi
      .spyOn(window, "requestAnimationFrame")
      .mockImplementation(() => 1);
    render(<Waveform active getLevel={() => 1} />);
    expect(raf).toHaveBeenCalled();
  });
});
