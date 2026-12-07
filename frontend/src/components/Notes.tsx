import { useEffect, useRef, useState } from "react";
import { api } from "../lib/api";
import { dropTarget } from "../lib/notesOrder";
import { track } from "../lib/pendingSaves";
import type { NoteBlock, NoteSection } from "../lib/types";

interface Props {
  sessionId: string;
  sections: NoteSection[];
  readOnly: boolean;
}

const FRESH_MS = 4000;

export function Notes({ sessionId, sections, readOnly }: Props) {
  const [dragged, setDragged] = useState<string | null>(null);
  const [focusId, setFocusId] = useState<string | null>(null);
  const [addingSection, setAddingSection] = useState(false);
  const [fresh, setFresh] = useState<ReadonlySet<string>>(new Set());
  const seen = useRef<Set<string> | null>(null);
  const timers = useRef<number[]>([]);

  // Mark LLM blocks that appeared since the previous render as "nuovo".
  useEffect(() => {
    const ids = sections.flatMap((s) => s.blocks.map((b) => b.id));
    if (seen.current === null) {
      seen.current = new Set(ids);
      return;
    }
    const known = seen.current;
    const added = sections
      .flatMap((s) => s.blocks)
      .filter((b) => !known.has(b.id) && b.author === "llm")
      .map((b) => b.id);
    ids.forEach((id) => known.add(id));
    if (added.length === 0) return;
    setFresh((prev) => new Set([...prev, ...added]));
    timers.current.push(
      window.setTimeout(() => {
        setFresh((prev) => {
          const next = new Set(prev);
          added.forEach((id) => next.delete(id));
          return next;
        });
      }, FRESH_MS),
    );
  }, [sections]);

  useEffect(() => {
    const pending = timers.current;
    return () => pending.forEach((t) => window.clearTimeout(t));
  }, []);

  function drop(overBlock: string | null, overSection: string) {
    const id = dragged;
    setDragged(null);
    if (!id) return;
    const target = dropTarget(sections, id, overBlock, overSection);
    if (target) void track(api.patchBlock(id, target)).catch(() => undefined);
  }

  if (readOnly) {
    return (
      <div className="flex flex-col gap-4">
        {sections.map((s) => (
          <section key={s.id}>
            <h3 className="font-semibold">{s.title}</h3>
            <ul className="mt-1 flex flex-col gap-1 text-sm">
              {s.blocks.map((b) => (
                <li key={b.id}>{b.text}</li>
              ))}
            </ul>
          </section>
        ))}
      </div>
    );
  }

  return (
    <div className="flex flex-col gap-4">
      {sections.map((s) => (
        <SectionView
          key={s.id}
          sessionId={sessionId}
          section={s}
          fresh={fresh}
          focusId={focusId}
          onFocused={() => setFocusId(null)}
          onCreated={setFocusId}
          onDragStart={setDragged}
          onDrop={drop}
        />
      ))}
      {addingSection ? (
        <input
          autoFocus
          aria-label="Nuova sezione"
          placeholder="Titolo sezione"
          className="rounded border border-slate-300 px-2 py-1 text-sm"
          onBlur={(e) => {
            const title = e.currentTarget.value.trim();
            setAddingSection(false);
            if (title)
              void track(api.addSection(sessionId, title)).catch(
                () => undefined,
              );
          }}
          onKeyDown={(e) => {
            if (e.key === "Enter") e.currentTarget.blur();
          }}
        />
      ) : (
        <button
          type="button"
          className="self-start text-sm text-slate-500 hover:text-slate-800"
          onClick={() => setAddingSection(true)}
        >
          + sezione
        </button>
      )}
    </div>
  );
}

interface SectionProps {
  sessionId: string;
  section: NoteSection;
  fresh: ReadonlySet<string>;
  focusId: string | null;
  onFocused: () => void;
  onCreated: (blockId: string) => void;
  onDragStart: (blockId: string | null) => void;
  onDrop: (overBlock: string | null, overSection: string) => void;
}

function SectionView({
  sessionId,
  section,
  fresh,
  focusId,
  onFocused,
  onCreated,
  onDragStart,
  onDrop,
}: SectionProps) {
  // The draft is tied to the server title it was typed over; once the server
  // title changes the draft is stale and ignored.
  const [titleDraft, setTitleDraft] = useState<{
    base: string;
    value: string;
  } | null>(null);
  const title = titleDraft?.base === section.title ? titleDraft.value : null;
  const [adding, setAdding] = useState(false);

  function renameOnBlur() {
    const next = (title ?? section.title).trim();
    if (next && next !== section.title)
      void track(api.renameSection(section.id, next)).catch(() => undefined);
    else setTitleDraft(null);
  }

  function addOnBlur(text: string) {
    setAdding(false);
    const trimmed = text.trim();
    if (!trimmed) return;
    void track(api.addBlock(sessionId, section.id, trimmed))
      .then((b) => onCreated(b.id))
      .catch(() => undefined);
  }

  return (
    <section
      onDragOver={(e) => e.preventDefault()}
      onDrop={(e) => {
        e.preventDefault();
        onDrop(null, section.id);
      }}
    >
      <input
        aria-label="Titolo sezione"
        className="w-full bg-transparent font-semibold"
        value={title ?? section.title}
        onChange={(e) =>
          setTitleDraft({ base: section.title, value: e.target.value })
        }
        onBlur={renameOnBlur}
        onKeyDown={(e) => {
          if (e.key === "Enter") e.currentTarget.blur();
        }}
      />
      <ul className="mt-1 flex flex-col gap-1">
        {section.blocks.map((b) => (
          <BlockRow
            key={b.id}
            block={b}
            isFresh={fresh.has(b.id)}
            autoFocus={focusId === b.id}
            onFocused={onFocused}
            onDragStart={() => onDragStart(b.id)}
            onDrop={() => onDrop(b.id, section.id)}
          />
        ))}
        {adding && (
          <li>
            <input
              autoFocus
              aria-label="Nuova riga"
              className="w-full rounded border border-slate-300 px-2 py-1 text-sm"
              onBlur={(e) => addOnBlur(e.currentTarget.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter") e.currentTarget.blur();
              }}
            />
          </li>
        )}
      </ul>
      <button
        type="button"
        className="mt-1 text-sm text-slate-500 hover:text-slate-800"
        onClick={() => setAdding(true)}
      >
        + aggiungi riga
      </button>
    </section>
  );
}

interface BlockRowProps {
  block: NoteBlock;
  isFresh: boolean;
  autoFocus: boolean;
  onFocused: () => void;
  onDragStart: () => void;
  onDrop: () => void;
}

function BlockRow({
  block,
  isFresh,
  autoFocus,
  onFocused,
  onDragStart,
  onDrop,
}: BlockRowProps) {
  const [draft, setDraft] = useState<string | null>(null);
  const focused = useRef(false);
  const inputRef = useRef<HTMLInputElement>(null);

  // Adopt server text unless the user is typing in this row.
  useEffect(() => {
    if (!focused.current) setDraft(null);
  }, [block.text]);

  useEffect(() => {
    if (autoFocus) {
      inputRef.current?.focus();
      onFocused();
    }
  }, [autoFocus, onFocused]);

  function commit() {
    focused.current = false;
    if (draft === null) return;
    const text = draft.trim();
    if (text && text !== block.text)
      void track(api.patchBlock(block.id, { text })).catch(() => undefined);
    else setDraft(null);
  }

  return (
    <li
      draggable
      onDragStart={() => onDragStart()}
      onDragOver={(e) => e.preventDefault()}
      onDrop={(e) => {
        e.preventDefault();
        e.stopPropagation();
        onDrop();
      }}
      className="flex items-center gap-2"
    >
      <input
        ref={inputRef}
        aria-label="Riga"
        className="min-w-0 flex-1 rounded border border-transparent px-2 py-1 text-sm hover:border-slate-200 focus:border-slate-400"
        value={draft ?? block.text}
        onFocus={() => {
          focused.current = true;
        }}
        onChange={(e) => setDraft(e.target.value)}
        onBlur={commit}
        onKeyDown={(e) => {
          if (e.key === "Enter") e.currentTarget.blur();
        }}
      />
      {block.author === "user" && (
        <span className="text-xs text-cyan-600">tua</span>
      )}
      {isFresh && <span className="text-xs text-emerald-600">nuovo</span>}
      <button
        type="button"
        aria-label="Elimina riga"
        className="text-slate-400 hover:text-red-600"
        onClick={() =>
          void track(api.deleteBlock(block.id)).catch(() => undefined)
        }
      >
        ×
      </button>
    </li>
  );
}
