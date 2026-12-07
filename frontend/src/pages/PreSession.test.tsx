import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { api } from "../lib/api";
import type { Session } from "../lib/types";
import { PreSession } from "./PreSession";

vi.mock("../lib/api", () => ({
  api: {
    listTemplates: vi.fn(),
    createSession: vi.fn(),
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
});
