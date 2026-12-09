import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { api } from "../lib/api";
import type { Session } from "../lib/types";
import { PreSession } from "./PreSession";

vi.mock("../lib/api", () => ({
  api: {
    listTemplates: vi.fn(),
    createSession: vi.fn(),
    listSessions: vi.fn(),
    getSession: vi.fn(),
  },
}));

const session: Session = {
  id: "s1",
  title: "Nuova sessione",
  created_at: "2026-01-01T00:00:00Z",
  ended_at: null,
  transcript: "",
  items: [],
};

afterEach(() => {
  vi.clearAllMocks();
});

describe("PreSession", () => {
  beforeEach(() => {
    vi.mocked(api.listSessions).mockResolvedValue([]);
  });

  it("starts a session with no checklist items", async () => {
    vi.mocked(api.listTemplates).mockResolvedValue([]);
    vi.mocked(api.createSession).mockResolvedValue(session);
    const onCreated = vi.fn();
    render(<PreSession onSessionCreated={onCreated} />);

    await userEvent.click(
      screen.getByRole("button", { name: /crea sessione/i }),
    );

    await waitFor(() =>
      expect(api.createSession).toHaveBeenCalledWith("Nuova sessione", []),
    );
    expect(onCreated).toHaveBeenCalledWith(session);
    expect(screen.queryByText(/almeno un punto/i)).toBeNull();
  });

  it("lists paused sessions and resumes one", async () => {
    const paused: Session = { ...session, id: "p1", title: "Riunione sospesa" };
    const done: Session = {
      ...session,
      id: "d1",
      title: "Riunione finita",
      ended_at: "2026-01-01T01:00:00Z",
    };
    vi.mocked(api.listTemplates).mockResolvedValue([]);
    vi.mocked(api.listSessions).mockResolvedValue([done, paused]);
    vi.mocked(api.getSession).mockResolvedValue(paused);
    const onCreated = vi.fn();
    render(<PreSession onSessionCreated={onCreated} />);

    expect(await screen.findByText("Riunioni in pausa")).toBeTruthy();
    expect(screen.getByText("Riunione sospesa")).toBeTruthy();
    expect(screen.queryByText("Riunione finita")).toBeNull();

    await userEvent.click(screen.getByRole("button", { name: /riprendi/i }));

    await waitFor(() => expect(api.getSession).toHaveBeenCalledWith("p1"));
    expect(onCreated).toHaveBeenCalledWith(paused);
  });
});
