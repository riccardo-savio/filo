import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { api } from "../lib/api";
import { flushPendingSaves, track } from "../lib/pendingSaves";
import type { NoteSection, Session } from "../lib/types";
import { LiveSession } from "./LiveSession";

vi.mock("../lib/api", () => ({
  api: {
    endSession: vi.fn(),
    patchBlock: vi.fn(),
    listNotes: vi.fn().mockResolvedValue([]),
  },
}));

const socket = vi.hoisted(() => ({
  sessionIds: [] as (string | null)[],
  emit: (() => {}) as (e: unknown) => void,
  close: (() => {}) as (code?: number) => void,
  state: "open" as string,
}));
vi.mock("../hooks/useSessionSocket", () => ({
  useSessionSocket: (opts: {
    sessionId: string | null;
    onEvent: (e: unknown) => void;
    onClose: (code: number) => void;
  }) => {
    socket.sessionIds.push(opts.sessionId);
    socket.emit = opts.onEvent;
    socket.close = (code = 1006) => opts.onClose(code);
    const state = opts.sessionId ? socket.state : "idle";
    return { state, sendAudio: vi.fn(), sendText: vi.fn() };
  },
}));
vi.mock("../hooks/useAudioCapture", () => ({
  useAudioCapture: () => ({ recording: false, start: vi.fn(), stop: vi.fn() }),
}));
vi.mock("../hooks/useBrowserSpeech", () => ({
  useBrowserSpeech: () => ({ recording: false, start: vi.fn(), stop: vi.fn() }),
}));
vi.mock("../hooks/useDemoTranscript", () => ({
  useDemoTranscript: () => ({
    recording: false,
    start: vi.fn(),
    stop: vi.fn(),
  }),
}));

const session: Session = {
  id: "s1",
  title: "Riunione",
  created_at: "2026-01-01T00:00:00Z",
  ended_at: null,
  transcript: "",
  items: [],
};

const sections: NoteSection[] = [
  {
    id: "sec1",
    title: "Tema",
    author: "llm",
    order: 0,
    blocks: [{ id: "b1", text: "una nota", author: "user", order: 0 }],
  },
];

Element.prototype.scrollTo = vi.fn();

afterEach(async () => {
  await flushPendingSaves();
  vi.clearAllMocks();
  socket.sessionIds = [];
  socket.state = "open";
});

const lastSocketId = () => socket.sessionIds[socket.sessionIds.length - 1];

describe("LiveSession", () => {
  it("opens the socket on mount and shows notes without pressing Avvia", async () => {
    render(<LiveSession session={session} onExit={vi.fn()} />);
    expect(lastSocketId()).toBe("s1");
    act(() => socket.emit({ type: "notes_set", sections }));
    expect(await screen.findByDisplayValue("una nota")).toBeTruthy();
  });

  it("ends without capture running, only after pending saves settle, then goes read-only", async () => {
    let resolveSave: () => void = () => {};
    track(new Promise<void>((r) => (resolveSave = r)));
    let resolveEnd: (s: Session) => void = () => {};
    vi.mocked(api.endSession).mockReturnValue(
      new Promise<Session>((r) => (resolveEnd = r)),
    );

    render(<LiveSession session={session} onExit={vi.fn()} />);
    act(() => socket.emit({ type: "notes_set", sections }));
    await screen.findByDisplayValue("una nota");

    await userEvent.click(
      screen.getByRole("button", { name: /termina riunione/i }),
    );
    await new Promise((r) => setTimeout(r, 20));
    expect(api.endSession).not.toHaveBeenCalled();
    expect(screen.queryByRole("button", { name: /avvia/i })).toBeNull();

    resolveSave();
    await waitFor(() => expect(api.endSession).toHaveBeenCalledWith("s1"));
    await waitFor(() => expect(lastSocketId()).toBeNull());

    resolveEnd({ ...session, ended_at: "2026-01-01T01:00:00Z" });
    await waitFor(() =>
      expect(screen.queryByDisplayValue("una nota")).toBeNull(),
    );
    expect(screen.getByText("una nota")).toBeTruthy();
    expect(screen.queryByRole("button", { name: /avvia/i })).toBeNull();
    expect(screen.queryByRole("button", { name: /termina/i })).toBeNull();
  });

  it("offers Riconnetti after an unexpected close and reopens the socket", async () => {
    render(<LiveSession session={session} onExit={vi.fn()} />);
    act(() => socket.close());

    expect(await screen.findByText("Connessione persa")).toBeTruthy();
    expect(lastSocketId()).toBeNull();

    await userEvent.click(screen.getByRole("button", { name: /riconnetti/i }));
    expect(lastSocketId()).toBe("s1");
    expect(screen.queryByText("Connessione persa")).toBeNull();
  });

  it("treats a 4005 close as the session ending elsewhere", async () => {
    render(<LiveSession session={session} onExit={vi.fn()} />);
    act(() => socket.emit({ type: "notes_set", sections }));
    await screen.findByDisplayValue("una nota");

    act(() => socket.close(4005));

    expect(await screen.findByText("Sessione terminata")).toBeTruthy();
    expect(screen.queryByText("Connessione persa")).toBeNull();
    expect(screen.getByText("una nota")).toBeTruthy();
    expect(lastSocketId()).toBeNull();
  });

  it("keeps Avvia disabled until the socket is open", () => {
    socket.state = "connecting";
    const { rerender } = render(
      <LiveSession session={session} onExit={vi.fn()} />,
    );
    const avvia = () =>
      screen.getByRole("button", { name: /avvia/i }) as HTMLButtonElement;
    expect(avvia().disabled).toBe(true);

    socket.state = "open";
    rerender(<LiveSession session={session} onExit={vi.fn()} />);
    expect(avvia().disabled).toBe(false);
  });

  it("loads the notes over REST once when the socket gives up before notes_set", async () => {
    vi.mocked(api.listNotes).mockResolvedValue(sections);
    render(<LiveSession session={session} onExit={vi.fn()} />);
    expect(screen.getByText("Caricamento appunti…")).toBeTruthy();

    act(() => socket.close(4001));

    expect(await screen.findByDisplayValue("una nota")).toBeTruthy();
    expect(api.listNotes).toHaveBeenCalledTimes(1);
    expect(api.listNotes).toHaveBeenCalledWith("s1");
  });

  it("loads the notes of an already ended session over REST", async () => {
    vi.mocked(api.listNotes).mockResolvedValue(sections);
    render(
      <LiveSession
        session={{ ...session, ended_at: "2026-01-01T01:00:00Z" }}
        onExit={vi.fn()}
      />,
    );

    expect(await screen.findByText("una nota")).toBeTruthy();
    expect(api.listNotes).toHaveBeenCalledTimes(1);
  });
});
