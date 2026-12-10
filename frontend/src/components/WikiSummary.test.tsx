import { act, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { api, ApiError } from "../lib/api";
import type { WikiRun } from "../lib/types";
import { WikiSummary } from "./WikiSummary";

vi.mock("../lib/api", () => ({
  api: { getWiki: vi.fn(), retryWiki: vi.fn(), revertWiki: vi.fn() },
  ApiError: class ApiError extends Error {
    detail: string;
    constructor(
      readonly status: number,
      body: string,
      statusText: string,
    ) {
      super(`${status} ${statusText}: ${body}`);
      this.detail = (JSON.parse(body) as { detail: string }).detail;
    }
  },
}));

const run = (over: Partial<WikiRun> = {}): WikiRun => ({
  status: "done",
  error: null,
  meeting_path: "/w/riunioni/2026 01.md",
  transcript_path: "/w/trascrizioni/t.md",
  pages: [],
  can_retry: false,
  can_revert: false,
  ...over,
});

const page = (over = {}) => ({
  name: "Budget",
  action: "update" as const,
  outcome: "updated" as const,
  path: "/w/pagine/Budget.md",
  removed: [],
  error: null,
  ...over,
});

const flush = (ms: number) =>
  act(async () => {
    await vi.advanceTimersByTimeAsync(ms);
  });

beforeEach(() => {
  vi.useFakeTimers();
});
afterEach(() => {
  vi.useRealTimers();
  vi.resetAllMocks();
});

describe("WikiSummary", () => {
  it("polls while running and stops at done", async () => {
    vi.mocked(api.getWiki)
      .mockResolvedValueOnce(run({ status: "running" }))
      .mockResolvedValue(run({ status: "done" }));
    render(<WikiSummary sessionId="s" />);
    await flush(0);
    expect(screen.getByText("Aggiornamento wiki in corso…")).toBeTruthy();
    await flush(1500);
    expect(screen.getByText("Wiki aggiornata")).toBeTruthy();
    await flush(10_000);
    expect(api.getWiki).toHaveBeenCalledTimes(2);
  });

  it("shows page outcomes with encoded Obsidian links", async () => {
    vi.mocked(api.getWiki).mockResolvedValue(
      run({
        pages: [
          page(),
          page({ name: "Nuova", outcome: "created", path: null }),
          page({ name: "X", outcome: "conflict" }),
        ],
      }),
    );
    render(<WikiSummary sessionId="s" />);
    await flush(0);
    expect(screen.getByText("aggiornata")).toBeTruthy();
    expect(screen.getByText("nuova")).toBeTruthy();
    expect(screen.getByText("in conflitto")).toBeTruthy();
    const links = screen.getAllByText("Apri in Obsidian ↗");
    expect(links).toHaveLength(2);
    expect(links[0].getAttribute("href")).toBe(
      "obsidian://open?path=%2Fw%2Fpagine%2FBudget.md",
    );
    expect(
      screen.getByText("Appunti della riunione").getAttribute("href"),
    ).toBe("obsidian://open?path=%2Fw%2Friunioni%2F2026%2001.md");
    expect(screen.getByText("Trascrizione")).toBeTruthy();
  });

  it("lists removed lines of a review page once expanded", async () => {
    vi.mocked(api.getWiki).mockResolvedValue(
      run({
        pages: [page({ outcome: "review", removed: ["riga rimossa"] })],
      }),
    );
    render(<WikiSummary sessionId="s" />);
    await flush(0);
    const summary = screen.getByText("da controllare");
    expect(screen.getByText("riga rimossa")).not.toBeVisible();
    fireEvent.click(summary);
    expect(screen.getByText("riga rimossa")).toBeVisible();
  });

  it("reverts and shows the reverted status", async () => {
    vi.mocked(api.getWiki).mockResolvedValue(run({ can_revert: true }));
    vi.mocked(api.revertWiki).mockResolvedValue(run({ status: "reverted" }));
    vi.mocked(api.getWiki).mockResolvedValue(run({ status: "reverted" }));
    const onError = vi.fn();
    vi.mocked(api.getWiki).mockResolvedValueOnce(run({ can_revert: true }));
    render(<WikiSummary sessionId="s" onError={onError} />);
    await flush(0);
    expect(screen.queryByText("Riprova")).toBeNull();
    fireEvent.click(screen.getByText("Annulla aggiornamento"));
    await flush(0);
    expect(api.revertWiki).toHaveBeenCalledWith("s");
    expect(screen.getByText("Aggiornamento annullato")).toBeTruthy();
    expect(onError).not.toHaveBeenCalled();
  });

  it("shows Riprova only when can_retry and resumes polling", async () => {
    vi.mocked(api.getWiki).mockResolvedValue(
      run({ status: "failed", error: "boom", can_retry: true }),
    );
    vi.mocked(api.retryWiki).mockResolvedValue(run({ status: "pending" }));
    render(<WikiSummary sessionId="s" />);
    await flush(0);
    expect(screen.getByText("Aggiornamento non riuscito: boom")).toBeTruthy();
    expect(screen.queryByText("Annulla aggiornamento")).toBeNull();
    vi.mocked(api.getWiki).mockResolvedValue(run());
    fireEvent.click(screen.getByText("Riprova"));
    await flush(0);
    expect(api.retryWiki).toHaveBeenCalledWith("s");
    expect(screen.getByText("Wiki aggiornata")).toBeTruthy();
  });

  it("retries a 404 and then shows the summary", async () => {
    vi.mocked(api.getWiki).mockResolvedValueOnce(null).mockResolvedValue(run());
    render(<WikiSummary sessionId="s" />);
    await flush(0);
    expect(screen.getByText("Preparazione aggiornamento wiki…")).toBeTruthy();
    await flush(1500);
    expect(screen.getByText("Wiki aggiornata")).toBeTruthy();
  });

  it("gives up on a persistent 404", async () => {
    vi.mocked(api.getWiki).mockResolvedValue(null);
    render(<WikiSummary sessionId="s" />);
    await flush(11_000);
    expect(screen.getByText("Wiki non attiva")).toBeTruthy();
  });

  it("keeps polling after a transient failure past the grace window", async () => {
    vi.mocked(api.getWiki).mockResolvedValue(run({ status: "running" }));
    render(<WikiSummary sessionId="s" />);
    await flush(11_000);
    vi.mocked(api.getWiki)
      .mockRejectedValueOnce(new Error("network"))
      .mockResolvedValue(run());
    await flush(1500);
    expect(screen.queryByText("Wiki non attiva")).toBeNull();
    await flush(1500);
    expect(screen.getByText("Wiki aggiornata")).toBeTruthy();
    expect(screen.queryByText("Wiki non attiva")).toBeNull();
  });

  it("shows a connection line on a failed poll and keeps the last run", async () => {
    vi.mocked(api.getWiki)
      .mockResolvedValueOnce(run({ status: "running" }))
      .mockRejectedValueOnce(new Error("network"))
      .mockResolvedValue(run({ status: "running" }));
    render(<WikiSummary sessionId="s" />);
    await flush(0);
    await flush(1500);
    expect(screen.getByText("Aggiornamento wiki in corso…")).toBeTruthy();
    expect(
      screen.getByText("Connessione al server non riuscita, riprovo…"),
    ).toBeTruthy();
  });

  it("reports the backend detail of a 409 from retry and revert", async () => {
    vi.mocked(api.getWiki).mockResolvedValue(
      run({ status: "failed", can_retry: true, can_revert: true }),
    );
    vi.mocked(api.retryWiki).mockRejectedValue(
      new ApiError(
        409,
        JSON.stringify({ detail: "aggiornamento già in corso" }),
        "Conflict",
      ),
    );
    vi.mocked(api.revertWiki).mockRejectedValue(
      new ApiError(
        409,
        JSON.stringify({ detail: "conflitto: pagina modificata" }),
        "Conflict",
      ),
    );
    const onError = vi.fn();
    render(<WikiSummary sessionId="s" onError={onError} />);
    await flush(0);
    fireEvent.click(screen.getByText("Riprova"));
    await flush(0);
    expect(onError).toHaveBeenLastCalledWith("aggiornamento già in corso");
    fireEvent.click(screen.getByText("Annulla aggiornamento"));
    await flush(0);
    expect(onError).toHaveBeenLastCalledWith("conflitto: pagina modificata");
  });

  it("does not poll after unmount", async () => {
    vi.mocked(api.getWiki).mockResolvedValue(run({ status: "running" }));
    const { unmount } = render(<WikiSummary sessionId="s" />);
    await flush(0);
    unmount();
    await flush(10_000);
    expect(api.getWiki).toHaveBeenCalledTimes(1);
  });
});
