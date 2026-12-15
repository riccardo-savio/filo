import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { SideRail, type RailPanel } from "./SideRail";

const panels: RailPanel[] = [
  { id: "checklist", label: "Checklist", icon: <span />, badge: 0 },
  { id: "suggestions", label: "Suggerimenti", icon: <span />, badge: 3 },
  { id: "transcript", label: "Trascrizione completa", icon: <span /> },
  { id: "log", label: "Dev log", icon: <span />, visible: false },
];

describe("SideRail", () => {
  it("gives every icon button an accessible label", () => {
    render(<SideRail panels={panels} activeId={null} onToggle={vi.fn()} />);
    expect(screen.getByRole("button", { name: /^checklist/i })).toBeTruthy();
    expect(screen.getByRole("button", { name: /^suggerimenti/i })).toBeTruthy();
    expect(
      screen.getByRole("button", { name: /^trascrizione completa/i }),
    ).toBeTruthy();
  });

  it("shows a badge only when its count is above zero", () => {
    render(<SideRail panels={panels} activeId={null} onToggle={vi.fn()} />);
    const suggestions = screen.getByRole("button", { name: /^suggerimenti/i });
    expect(suggestions.textContent).toContain("3");
    const checklist = screen.getByRole("button", { name: /^checklist/i });
    expect(checklist.textContent).not.toContain("0");
  });

  it("does not render hidden panels", () => {
    render(<SideRail panels={panels} activeId={null} onToggle={vi.fn()} />);
    expect(screen.queryByRole("button", { name: /dev log/i })).toBeNull();
  });

  it("calls onToggle with the panel id and marks the active icon expanded", async () => {
    const onToggle = vi.fn();
    render(
      <SideRail panels={panels} activeId="transcript" onToggle={onToggle} />,
    );

    await userEvent.click(
      screen.getByRole("button", { name: /^suggerimenti/i }),
    );

    expect(onToggle).toHaveBeenCalledWith("suggestions");
    expect(
      screen
        .getByRole("button", { name: /^trascrizione completa/i })
        .getAttribute("aria-expanded"),
    ).toBe("true");
    expect(
      screen
        .getByRole("button", { name: /^suggerimenti/i })
        .getAttribute("aria-expanded"),
    ).toBe("false");
  });
});
