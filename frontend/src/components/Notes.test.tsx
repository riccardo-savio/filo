import {
  act,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { api } from "../lib/api";
import type { NoteSection } from "../lib/types";
import { Notes } from "./Notes";

vi.mock("../lib/api", () => ({
  api: {
    patchBlock: vi.fn().mockResolvedValue(undefined),
    deleteBlock: vi.fn().mockResolvedValue(undefined),
    addBlock: vi.fn().mockResolvedValue({ id: "new" }),
    addSection: vi.fn().mockResolvedValue(undefined),
    renameSection: vi.fn().mockResolvedValue(undefined),
  },
}));

const sections = (
  text = "Primo",
  author: "llm" | "user" = "llm",
): NoteSection[] => [
  {
    id: "s1",
    title: "Budget",
    author: "llm",
    order: 0,
    blocks: [{ id: "b1", text, author, order: 0 }],
  },
];

function stubReducedMotion(reduced: boolean) {
  vi.stubGlobal(
    "matchMedia",
    vi.fn().mockReturnValue({
      matches: reduced,
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
    }),
  );
}

afterEach(() => {
  vi.clearAllMocks();
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

describe("Notes", () => {
  it("saves an edited block once on blur", async () => {
    const user = userEvent.setup();
    render(<Notes sessionId="x" sections={sections()} readOnly={false} />);

    const input = screen.getByDisplayValue("Primo");
    await user.clear(input);
    await user.type(input, "Secondo");
    await user.tab();

    expect(api.patchBlock).toHaveBeenCalledTimes(1);
    expect(api.patchBlock).toHaveBeenCalledWith("b1", { text: "Secondo" });
  });

  it("does not save an unchanged block", async () => {
    const user = userEvent.setup();
    render(<Notes sessionId="x" sections={sections()} readOnly={false} />);

    await user.click(screen.getByDisplayValue("Primo"));
    await user.tab();

    expect(api.patchBlock).not.toHaveBeenCalled();
  });

  it("keeps the draft of the focused block when props change", async () => {
    const user = userEvent.setup();
    const { rerender } = render(
      <Notes sessionId="x" sections={sections()} readOnly={false} />,
    );

    const input = screen.getByDisplayValue("Primo");
    await user.type(input, "!");
    rerender(
      <Notes
        sessionId="x"
        sections={sections("Dal server")}
        readOnly={false}
      />,
    );

    expect(screen.getByDisplayValue("Primo!")).toBeTruthy();
  });

  it("deletes a block", async () => {
    const user = userEvent.setup();
    render(<Notes sessionId="x" sections={sections()} readOnly={false} />);

    await user.click(screen.getByRole("button", { name: /elimina/i }));

    expect(api.deleteBlock).toHaveBeenCalledWith("b1");
  });

  it("adds a block on the first blur with text", async () => {
    const user = userEvent.setup();
    render(<Notes sessionId="x" sections={sections()} readOnly={false} />);

    await user.click(screen.getByRole("button", { name: "+ aggiungi riga" }));
    await user.keyboard("Nuova");
    await user.tab();

    expect(api.addBlock).toHaveBeenCalledWith("x", "s1", "Nuova");
  });

  it("discards a blank new row without calling the API", async () => {
    const user = userEvent.setup();
    render(<Notes sessionId="x" sections={sections()} readOnly={false} />);

    await user.click(screen.getByRole("button", { name: "+ aggiungi riga" }));
    expect(screen.getAllByRole("textbox")).toHaveLength(3);
    await user.tab();

    expect(api.addBlock).not.toHaveBeenCalled();
    expect(screen.getAllByRole("textbox")).toHaveLength(2);
  });

  it("renames a section on blur", async () => {
    const user = userEvent.setup();
    render(<Notes sessionId="x" sections={sections()} readOnly={false} />);

    await user.type(screen.getByDisplayValue("Budget"), " 2027");
    await user.tab();

    expect(api.renameSection).toHaveBeenCalledWith("s1", "Budget 2027");
  });

  it("renders plain text without inputs when readOnly", () => {
    render(<Notes sessionId="x" sections={sections()} readOnly />);

    expect(screen.queryAllByRole("textbox")).toHaveLength(0);
    expect(screen.queryAllByRole("button")).toHaveLength(0);
    expect(screen.getByText("Primo")).toBeTruthy();
  });

  it("marks user blocks as tua", () => {
    render(
      <Notes
        sessionId="x"
        sections={sections("Mio", "user")}
        readOnly={false}
      />,
    );

    expect(screen.getByText("tua")).toBeTruthy();
  });
});

const MIME = "application/x-filo-note";
const two = (): NoteSection[] => [
  {
    id: "s1",
    title: "A",
    author: "user",
    order: 0,
    blocks: [
      { id: "b1", text: "uno", author: "user", order: 0 },
      { id: "b2", text: "due", author: "user", order: 1 },
    ],
  },
];

describe("Notes drag and drop", () => {
  it("ignores a drop that carries no drag of ours", () => {
    render(<Notes sessionId="x" sections={two()} readOnly={false} />);
    const row = screen.getByDisplayValue("due").closest("li")!;

    fireEvent.drop(row, { dataTransfer: { types: ["text/plain"] } });

    expect(api.patchBlock).not.toHaveBeenCalled();
  });

  it("ignores a drop after the drag was cancelled", () => {
    render(<Notes sessionId="x" sections={two()} readOnly={false} />);
    const rows = screen.getAllByRole("listitem");
    const dt = { setData: vi.fn(), types: [MIME] };

    fireEvent.dragStart(rows[1], { dataTransfer: dt });
    fireEvent.dragEnd(rows[1], { dataTransfer: dt });
    fireEvent.drop(rows[0], { dataTransfer: dt });

    expect(api.patchBlock).not.toHaveBeenCalled();
  });

  it("moves a block with a real drag", () => {
    render(<Notes sessionId="x" sections={two()} readOnly={false} />);
    const rows = screen.getAllByRole("listitem");
    const dt = { setData: vi.fn(), types: [MIME] };

    fireEvent.dragStart(rows[1], { dataTransfer: dt });
    fireEvent.drop(rows[0], { dataTransfer: dt });

    expect(api.patchBlock).toHaveBeenCalledWith("b2", {
      section_id: "s1",
      index: 0,
    });
  });
});

describe("Notes errors", () => {
  it("reports a failed save and marks the row unsaved", async () => {
    vi.mocked(api.patchBlock).mockRejectedValueOnce(new Error("boom"));
    const onError = vi.fn();
    const user = userEvent.setup();
    render(
      <Notes
        sessionId="x"
        sections={sections()}
        readOnly={false}
        onError={onError}
      />,
    );

    const input = screen.getByDisplayValue("Primo");
    await user.type(input, "!");
    await user.tab();

    expect(onError).toHaveBeenCalledWith("Salvataggio appunti non riuscito");
    expect(await screen.findByText("non salvato")).toBeTruthy();
    expect(screen.getByDisplayValue("Primo!")).toBeTruthy();
  });
});

describe("Notes drafts", () => {
  const withBlocks = (blocks: NoteSection["blocks"]): NoteSection[] => [
    { ...sections()[0], blocks },
  ];

  it("keeps an unsaved draft when the server text changes", async () => {
    vi.mocked(api.patchBlock).mockRejectedValueOnce(new Error("boom"));
    const user = userEvent.setup();
    const { rerender } = render(
      <Notes sessionId="x" sections={sections()} readOnly={false} />,
    );
    await user.type(screen.getByDisplayValue("Primo"), "!");
    await user.tab();
    await screen.findByText("non salvato");

    rerender(
      <Notes
        sessionId="x"
        sections={sections("Dal server")}
        readOnly={false}
      />,
    );

    expect(screen.getByDisplayValue("Primo!")).toBeTruthy();
    expect(screen.getByText("non salvato")).toBeTruthy();
  });

  it("clears non salvato when the draft is reverted to the server text", async () => {
    vi.mocked(api.patchBlock).mockRejectedValueOnce(new Error("boom"));
    const user = userEvent.setup();
    render(<Notes sessionId="x" sections={sections()} readOnly={false} />);
    const input = screen.getByDisplayValue("Primo");
    await user.type(input, "!");
    await user.tab();
    await screen.findByText("non salvato");

    await user.type(input, "{Backspace}");

    expect(screen.queryByText("non salvato")).toBeNull();
    await user.tab();
    expect(api.patchBlock).toHaveBeenCalledTimes(1);
  });

  it("re-adds a focused draft when the LLM deletes its row", async () => {
    vi.mocked(api.addBlock).mockResolvedValueOnce({
      id: "b9",
      text: "Primo!",
      author: "user",
      order: 1,
    });
    const user = userEvent.setup();
    const { rerender } = render(
      <Notes sessionId="x" sections={sections()} readOnly={false} />,
    );
    await user.type(screen.getByDisplayValue("Primo"), "!");

    rerender(
      <Notes sessionId="x" sections={withBlocks([])} readOnly={false} />,
    );

    expect(api.addBlock).toHaveBeenCalledTimes(1);
    expect(api.addBlock).toHaveBeenCalledWith("x", "s1", "Primo!");
    expect(screen.getByText("Primo!")).toBeTruthy();
    expect(api.patchBlock).not.toHaveBeenCalled();

    rerender(
      <Notes
        sessionId="x"
        sections={withBlocks([
          { id: "b9", text: "Primo!", author: "user", order: 0 },
        ])}
        readOnly={false}
      />,
    );
    await waitFor(() =>
      expect(screen.queryByText("Primo!", { selector: "span" })).toBeNull(),
    );
    expect(screen.getByDisplayValue("Primo!")).toBeTruthy();
    expect(api.addBlock).toHaveBeenCalledTimes(1);
  });

  it("re-adds an unsaved draft when the LLM deletes its row", async () => {
    vi.mocked(api.patchBlock).mockRejectedValueOnce(new Error("boom"));
    const user = userEvent.setup();
    const { rerender } = render(
      <Notes sessionId="x" sections={sections()} readOnly={false} />,
    );
    await user.type(screen.getByDisplayValue("Primo"), "!");
    await user.tab();
    await screen.findByText("non salvato");

    rerender(
      <Notes sessionId="x" sections={withBlocks([])} readOnly={false} />,
    );

    expect(api.addBlock).toHaveBeenCalledWith("x", "s1", "Primo!");
    expect(screen.getByText("Primo!")).toBeTruthy();
  });

  it("does not re-add a row the user deleted", async () => {
    const user = userEvent.setup();
    const { rerender } = render(
      <Notes sessionId="x" sections={sections()} readOnly={false} />,
    );
    await user.type(screen.getByDisplayValue("Primo"), "!");
    await user.click(screen.getByRole("button", { name: "Elimina riga" }));

    rerender(
      <Notes sessionId="x" sections={withBlocks([])} readOnly={false} />,
    );

    expect(api.deleteBlock).toHaveBeenCalledWith("b1");
    expect(api.addBlock).not.toHaveBeenCalled();
  });

  function withNewLlmLine() {
    const first = sections();
    const next: NoteSection[] = [
      {
        ...first[0],
        blocks: [
          ...first[0].blocks,
          { id: "b2", text: "Nuova", author: "llm", order: 1 },
        ],
      },
    ];
    return { first, next };
  }

  it("fades the nuovo chip when motion is allowed", () => {
    stubReducedMotion(false);
    const { first, next } = withNewLlmLine();
    const { rerender } = render(
      <Notes sessionId="x" sections={first} readOnly={false} />,
    );
    rerender(<Notes sessionId="x" sections={next} readOnly={false} />);
    const chips = screen.getAllByText("nuovo");
    expect(chips[chips.length - 1].className).toContain("transition-opacity");
  });

  it("shows the nuovo chip statically, then removes it, with reduced motion", () => {
    stubReducedMotion(true);
    vi.useFakeTimers();
    const { first, next } = withNewLlmLine();
    const { rerender } = render(
      <Notes sessionId="x" sections={first} readOnly={false} />,
    );
    rerender(<Notes sessionId="x" sections={next} readOnly={false} />);
    const chip = screen.getByText("nuovo");
    expect(chip.className).not.toContain("transition-opacity");
    act(() => {
      vi.advanceTimersByTime(4100);
    });
    expect(screen.queryByText("nuovo")).toBeNull();
  });
});

describe("Notes line editor", () => {
  it("renders block lines in a wrapping textarea and Enter commits", async () => {
    const user = userEvent.setup();
    render(
      <Notes sessionId="x" sections={sections("Primo")} readOnly={false} />,
    );
    const line = screen.getByLabelText("Riga");
    expect(line.tagName).toBe("TEXTAREA");
    await user.click(line);
    await user.type(line, " esteso{Enter}");
    await waitFor(() =>
      expect(api.patchBlock).toHaveBeenCalledWith("b1", {
        text: "Primo esteso",
      }),
    );
  });

  it("keeps a note on one line (paste and Shift+Enter)", async () => {
    const user = userEvent.setup();
    render(
      <Notes sessionId="x" sections={sections("Primo")} readOnly={false} />,
    );
    const line = screen.getByLabelText("Riga") as HTMLTextAreaElement;
    fireEvent.change(line, { target: { value: "a\n  b" } });
    expect(line.value).toBe("a b");
    await user.click(line);
    await user.keyboard("{Shift>}{Enter}{/Shift}");
    expect(line.value).toBe("a b");
    expect(api.patchBlock).not.toHaveBeenCalled();
  });

  it("ignores Enter while an IME composition is active", () => {
    render(
      <Notes sessionId="x" sections={sections("Primo")} readOnly={false} />,
    );
    const line = screen.getByLabelText("Riga");
    line.focus();
    fireEvent.change(line, { target: { value: "Primo e" } });
    fireEvent.keyDown(line, { key: "Enter", isComposing: true });
    expect(document.activeElement).toBe(line);
    expect(api.patchBlock).not.toHaveBeenCalled();
  });

  it("ignores Enter during IME composition in the section title inputs", async () => {
    const user = userEvent.setup();
    render(<Notes sessionId="x" sections={sections()} readOnly={false} />);
    const title = screen.getByLabelText("Titolo sezione");
    title.focus();
    fireEvent.keyDown(title, { key: "Enter", isComposing: true });
    expect(document.activeElement).toBe(title);

    await user.click(screen.getByRole("button", { name: "+ sezione" }));
    const input = screen.getByLabelText("Nuova sezione");
    fireEvent.keyDown(input, { key: "Enter", isComposing: true });
    expect(document.activeElement).toBe(input);
  });
});
