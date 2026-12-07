import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { api } from "../lib/api";
import { flushPendingSaves, track } from "../lib/pendingSaves";
import type { Session, WSEvent } from "../lib/types";
import { LiveSession } from "./LiveSession";

vi.mock("../lib/api", () => ({
  api: {
    endSession: vi.fn(),
    patchBlock: vi.fn(),
  },
}));

let emit: (e: WSEvent) => void = () => {};
vi.mock("../hooks/useSessionSocket", () => ({
  useSessionSocket: (opts: { onEvent: (e: WSEvent) => void }) => {
    emit = opts.onEvent;
    return { state: "open", sendAudio: vi.fn(), sendText: vi.fn() };
  },
}));
vi.mock("../hooks/useAudioCapture", () => ({
  useAudioCapture: () => ({ recording: false, start: vi.fn(), stop: vi.fn() }),
}));
vi.mock("../hooks/useBrowserSpeech", () => ({
  useBrowserSpeech: () => ({ recording: false, start: vi.fn(), stop: vi.fn() }),
}));
vi.mock("../hooks/useDemoTranscript", () => ({
  useDemoTranscript: () => ({ recording: true, start: vi.fn(), stop: vi.fn() }),
}));

const session: Session = {
  id: "s1",
  title: "Riunione",
  created_at: "2026-01-01T00:00:00Z",
  ended_at: null,
  transcript: "",
  items: [],
};

Element.prototype.scrollTo = vi.fn();

afterEach(async () => {
  await flushPendingSaves();
  vi.clearAllMocks();
});

describe("LiveSession stop flow", () => {
  it("ends the session only after pending note saves settle, then goes read-only", async () => {
    let resolveSave: () => void = () => {};
    track(new Promise<void>((r) => (resolveSave = r)));
    let resolveEnd: (s: Session) => void = () => {};
    vi.mocked(api.endSession).mockReturnValue(
      new Promise<Session>((r) => (resolveEnd = r)),
    );

    render(<LiveSession session={session} onExit={vi.fn()} />);
    emit({
      type: "notes_set",
      sections: [
        {
          id: "sec1",
          title: "Tema",
          author: "llm",
          order: 0,
          blocks: [
            {
              id: "b1",
              text: "una nota",
              author: "user",
              order: 0,
            },
          ],
        },
      ],
    });
    await screen.findByDisplayValue("una nota");

    await userEvent.click(screen.getByRole("button", { name: /interrompi/i }));
    await new Promise((r) => setTimeout(r, 20));
    expect(api.endSession).not.toHaveBeenCalled();

    resolveSave();
    await waitFor(() => expect(api.endSession).toHaveBeenCalledWith("s1"));

    resolveEnd({ ...session, ended_at: "2026-01-01T01:00:00Z" });
    await waitFor(() =>
      expect(screen.queryByDisplayValue("una nota")).toBeNull(),
    );
    expect(screen.getByText("una nota")).toBeTruthy();
    expect(screen.queryByRole("button", { name: /avvia/i })).toBeNull();
  });
});
