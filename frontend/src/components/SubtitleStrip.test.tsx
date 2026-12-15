import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { SubtitleStrip } from "./SubtitleStrip";

describe("SubtitleStrip", () => {
  it("keeps short subtitles left-aligned despite the rtl overflow trick", () => {
    render(<SubtitleStrip text="Uno. Due." />);
    const line = screen.getByText("Due.").closest("p") as HTMLElement;
    expect(line.getAttribute("dir")).toBe("rtl");
    expect(line.classList.contains("text-left")).toBe(true);
  });
});
