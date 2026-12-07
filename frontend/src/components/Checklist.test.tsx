import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { api } from "../lib/api";
import type { ChecklistItem } from "../lib/types";
import { Checklist } from "./Checklist";

vi.mock("../lib/api", () => ({
  api: {
    confirmItem: vi.fn().mockResolvedValue(undefined),
    rejectItem: vi.fn().mockResolvedValue(undefined),
    toggleItem: vi.fn().mockResolvedValue(undefined),
  },
}));

const item = (
  id: string,
  state: ChecklistItem["state"],
  evidence: string | null = null,
): ChecklistItem => ({
  id,
  title: `Tema ${id}`,
  description: null,
  state,
  evidence,
  confidence: null,
  order: 0,
});

afterEach(() => {
  vi.clearAllMocks();
});

describe("Checklist", () => {
  it("labels each item with its state", () => {
    render(
      <Checklist
        items={[
          item("a", "open"),
          item("b", "candidate"),
          item("c", "discussed"),
        ]}
      />,
    );

    expect(screen.getByText("Da discutere")).toBeInTheDocument();
    expect(screen.getByText("Da confermare")).toBeInTheDocument();
    expect(screen.getByText("Discusso")).toBeInTheDocument();
  });

  it("lets the user confirm or reject a candidate", async () => {
    render(<Checklist items={[item("b", "candidate")]} />);

    await userEvent.click(screen.getByRole("button", { name: "Conferma" }));
    await userEvent.click(screen.getByRole("button", { name: "Rifiuta" }));

    expect(api.confirmItem).toHaveBeenCalledWith("b");
    expect(api.rejectItem).toHaveBeenCalledWith("b");
    expect(api.toggleItem).not.toHaveBeenCalled();
  });

  it("toggles an open item to done", async () => {
    render(<Checklist items={[item("a", "open")]} />);

    await userEvent.click(
      screen.getByRole("button", { name: "Segna come fatto" }),
    );

    expect(api.toggleItem).toHaveBeenCalledWith("a");
  });

  it("reveals the evidence quote of a discussed item on demand", async () => {
    render(
      <Checklist items={[item("c", "discussed", "il budget è pronto")]} />,
    );
    expect(screen.queryByText(/il budget è pronto/)).not.toBeInTheDocument();

    await userEvent.click(
      screen.getByRole("button", { name: "mostra evidenza" }),
    );

    expect(screen.getByText(/il budget è pronto/)).toBeInTheDocument();
  });
});
