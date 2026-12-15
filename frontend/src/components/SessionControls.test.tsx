import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { SessionControls } from "./SessionControls";

const props = {
  title: "Riunione",
  startedAt: null,
  source: "microphone" as const,
  recording: false,
  onSourceChange: vi.fn(),
  onStart: vi.fn(),
  onStop: vi.fn(),
  onEnd: vi.fn(),
};

describe("SessionControls", () => {
  it("shows the source select while the session is live", () => {
    render(<SessionControls {...props} />);
    expect(screen.getByLabelText("Sorgente")).toBeInTheDocument();
  });

  it("hides source, timer and waveform once ended", () => {
    render(<SessionControls {...props} ended />);
    expect(screen.queryByLabelText("Sorgente")).toBeNull();
    expect(screen.queryByText("non registrando")).toBeNull();
    expect(screen.getByText("Sessione terminata")).toBeInTheDocument();
  });
});
