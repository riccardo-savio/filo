import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import type { Session, WikiRunSummary } from "../lib/types";
import { MeetingList } from "./MeetingList";

function sess(i: number, over: Partial<Session> = {}): Session {
  return {
    id: `s${i}`,
    title: `Riunione ${i}`,
    created_at: new Date(Date.UTC(2026, 0, 1, 0, i)).toISOString(),
    ended_at: null,
    transcript: "",
    items: [],
    ...over,
  };
}

function run(
  id: string,
  status: WikiRunSummary["status"],
  review = 0,
  failed = 0,
): WikiRunSummary {
  return { session_id: id, status, review, failed };
}

function rowOf(title: string): HTMLElement {
  return screen.getByText(title).closest("li") as HTMLElement;
}

describe("MeetingList", () => {
  it("shows state chip and action per session", () => {
    const onOpen = vi.fn();
    render(
      <MeetingList
        sessions={[sess(1), sess(2, { ended_at: "2026-01-01T01:00:00Z" })]}
        runs={[]}
        onOpen={onOpen}
      />,
    );
    const paused = within(rowOf("Riunione 1"));
    expect(paused.getByText("In pausa")).toBeTruthy();
    expect(paused.getByRole("button", { name: "Riprendi" })).toBeTruthy();
    const ended = within(rowOf("Riunione 2"));
    expect(ended.getByText("Terminata")).toBeTruthy();
    expect(ended.getByRole("button", { name: "Apri" })).toBeTruthy();
  });

  it.each([
    [run("s1", "done"), "Wiki aggiornata"],
    [run("s1", "done", 3), "Da controllare (3)"],
    [run("s1", "failed"), "Wiki non riuscita"],
    [run("s1", "done", 0, 2), "Wiki non riuscita"],
    [run("s1", "pending"), "In corso…"],
    [run("s1", "running"), "In corso…"],
    [run("s1", "reverted"), "Annullata"],
    [run("s1", "running", 0, 1), "In corso…"],
    [run("s1", "reverted", 0, 1), "Annullata"],
  ])("wiki chip for %j is %s", (r, label) => {
    render(<MeetingList sessions={[sess(1)]} runs={[r]} onOpen={vi.fn()} />);
    expect(within(rowOf("Riunione 1")).getByText(label)).toBeTruthy();
  });

  it("reads naive backend timestamps as UTC", () => {
    render(
      <MeetingList
        sessions={[sess(1, { created_at: "2026-12-15T10:03:00" })]}
        runs={[]}
        onOpen={vi.fn()}
      />,
    );
    const hm = new Intl.DateTimeFormat("it-IT", {
      hour: "2-digit",
      minute: "2-digit",
    }).format(new Date("2026-12-15T10:03:00Z"));
    expect(rowOf("Riunione 1").textContent).toContain(hm);
  });

  it("shows no wiki chip without a run", () => {
    render(<MeetingList sessions={[sess(1)]} runs={[]} onOpen={vi.fn()} />);
    expect(screen.queryByText(/wiki|da controllare|annullata/i)).toBeNull();
  });

  it("shows the 20 newest until Mostra tutte", async () => {
    const sessions = Array.from({ length: 25 }, (_, i) => sess(i + 1));
    render(<MeetingList sessions={sessions} runs={[]} onOpen={vi.fn()} />);
    expect(screen.getAllByRole("listitem")).toHaveLength(20);
    expect(screen.getByText("Riunione 25")).toBeTruthy();
    expect(screen.queryByText("Riunione 5")).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Mostra tutte" }));
    expect(screen.getAllByRole("listitem")).toHaveLength(25);
    expect(screen.queryByRole("button", { name: "Mostra tutte" })).toBeNull();
  });

  it("calls onOpen with the session", async () => {
    const onOpen = vi.fn();
    const a = sess(1);
    const b = sess(2, { ended_at: "2026-01-01T01:00:00Z" });
    render(<MeetingList sessions={[a, b]} runs={[]} onOpen={onOpen} />);
    await userEvent.click(screen.getByRole("button", { name: "Riprendi" }));
    expect(onOpen).toHaveBeenLastCalledWith(a);
    await userEvent.click(screen.getByRole("button", { name: "Apri" }));
    expect(onOpen).toHaveBeenLastCalledWith(b);
  });
});
