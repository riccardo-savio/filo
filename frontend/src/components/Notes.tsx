import { useEffect, useRef, useState } from "react";
import { api } from "../lib/api";
import { dropTarget } from "../lib/notesOrder";
import { track } from "../lib/pendingSaves";
import type { NoteBlock, NoteSection } from "../lib/types";

interface Props {
  sessionId: string;
  sections: NoteSection[];
  readOnly: boolean;
  onError?: (message: string) => void;
}

const MIME = "application/x-filo-note";
const SAVE_ERROR = "Salvataggio appunti non riuscito";

type Save = (p: Promise<unknown>) => Promise<boolean>;

/** Text typed into a row and not saved yet (focused, or "non salvato"). */
interface Draft {
  text: string;
  focused: boolean;
}
type ReportDraft = (draft: Draft | null) => void;

/** A draft whose row the LLM deleted, re-added as a new user block. */
interface Recovered {
  key: string;
  sectionId: string;
  text: string;
  /** Set once the new block is saved; the entry goes when it shows up. */
  blockId?: string;
  failed?: boolean;
}

const FRESH_MS = 4000;

export function Notes({ sessionId, sections, readOnly, onError }: Props) {
  // Tracked save; resolves to false (after reporting) when it failed.
  const save: Save = (p) =>
    track(p).then(
      () => true,
      () => {
        onError?.(SAVE_ERROR);
        return false;
      },
    );
  const [dragged, setDragged] = useState<string | null>(null);
  const [focusId, setFocusId] = useState<string | null>(null);
  const [addingSection, setAddingSection] = useState(false);
  const [fresh, setFresh] = useState<ReadonlySet<string>>(new Set());
  const seen = useRef<Set<string> | null>(null);
  const timers = useRef<number[]>([]);
  // Unsaved drafts by block id, with the section their row was in.
  const drafts = useRef(new Map<string, Draft & { sectionId: string }>());
  const [recovered, setRecovered] = useState<Recovered[]>([]);

  function reportDraft(blockId: string, sectionId: string, d: Draft | null) {
    if (d) drafts.current.set(blockId, { ...d, sectionId });
    else drafts.current.delete(blockId);
  }

  // The LLM may delete one of its blocks (merging it into another) while the
  // user has unsaved text in it: re-add that text as a new user block.
  useEffect(() => {
    const present = new Set(sections.flatMap((s) => s.blocks.map((b) => b.id)));
    for (const [id, d] of drafts.current) {
      if (present.has(id)) continue;
      drafts.current.delete(id);
      const key = `recovered-${id}`;
      setRecovered((prev) => [
        ...prev,
        { key, sectionId: d.sectionId, text: d.text },
      ]);
      let created: NoteBlock | undefined;
      void save(
        api.addBlock(sessionId, d.sectionId, d.text).then((b) => {
          created = b;
        }),
      ).then((ok) => {
        const blockId = ok ? created?.id : undefined;
        if (blockId && d.focused) setFocusId(blockId);
        setRecovered((prev) =>
          prev.map((r) =>
            r.key === key ? { ...r, blockId, failed: !blockId } : r,
          ),
        );
      });
    }
    setRecovered((prev) => {
      const next = prev.filter((r) => !r.blockId || !present.has(r.blockId));
      return next.length === prev.length ? prev : next;
    });
    // `save` is recreated every render; only new server notes matter here.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [sections]);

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

  function drop(
    e: React.DragEvent,
    overBlock: string | null,
    overSection: string,
  ) {
    e.preventDefault();
    const id = dragged;
    setDragged(null);
    // Only our own drags: external drops carry no payload of ours.
    if (!id || !e.dataTransfer?.types?.includes(MIME)) return;
    const target = dropTarget(sections, id, overBlock, overSection);
    if (target) void save(api.patchBlock(id, target));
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
          onDragEnd={() => setDragged(null)}
          save={save}
          recovered={recovered.filter(
            (r) =>
              r.sectionId === s.id &&
              !(r.blockId && s.blocks.some((b) => b.id === r.blockId)),
          )}
          reportDraft={(blockId, d) => reportDraft(blockId, s.id, d)}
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
            if (title) void save(api.addSection(sessionId, title));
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
  onDrop: (
    e: React.DragEvent,
    overBlock: string | null,
    overSection: string,
  ) => void;
  onDragEnd: () => void;
  save: Save;
  recovered: Recovered[];
  reportDraft: (blockId: string, draft: Draft | null) => void;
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
  onDragEnd,
  save,
  recovered,
  reportDraft,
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
      void save(api.renameSection(section.id, next));
    else setTitleDraft(null);
  }

  function addOnBlur(text: string) {
    setAdding(false);
    const trimmed = text.trim();
    if (!trimmed) return;
    let created: NoteBlock | undefined;
    void save(
      api.addBlock(sessionId, section.id, trimmed).then((b) => {
        created = b;
      }),
    ).then((ok) => {
      if (ok && created) onCreated(created.id);
    });
  }

  return (
    <section
      onDragOver={(e) => e.preventDefault()}
      onDrop={(e) => {
        onDrop(e, null, section.id);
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
            onDrop={(e) => onDrop(e, b.id, section.id)}
            onDragEnd={onDragEnd}
            save={save}
            reportDraft={(d) => reportDraft(b.id, d)}
          />
        ))}
        {recovered.map((r) => (
          <li key={r.key} className="flex items-center gap-2">
            <span className="min-w-0 flex-1 px-2 py-1 text-sm">{r.text}</span>
            {r.failed && (
              <span className="text-xs text-red-600">non salvato</span>
            )}
          </li>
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
  onDrop: (e: React.DragEvent) => void;
  onDragEnd: () => void;
  save: Save;
  reportDraft: ReportDraft;
}

function BlockRow({
  block,
  isFresh,
  autoFocus,
  onFocused,
  onDragStart,
  onDrop,
  onDragEnd,
  save,
  reportDraft,
}: BlockRowProps) {
  const [draft, setDraft] = useState<string | null>(null);
  const [unsaved, setUnsavedState] = useState(false);
  const focused = useRef(false);
  // Mirrors `unsaved` for the effect below, which runs on server text only.
  const unsavedRef = useRef(false);
  const inputRef = useRef<HTMLInputElement>(null);

  function setUnsaved(value: boolean) {
    unsavedRef.current = value;
    setUnsavedState(value);
  }

  // Tell the parent about text not saved yet, so it can be re-added if the
  // LLM deletes this row.
  function report(text: string | null, isFocused: boolean) {
    const trimmed = text?.trim();
    reportDraft(
      trimmed && trimmed !== block.text
        ? { text: trimmed, focused: isFocused }
        : null,
    );
  }

  // Adopt server text unless the user is typing in this row or its draft
  // failed to save: an unsaved draft stays until saved or reverted.
  useEffect(() => {
    if (!focused.current && !unsavedRef.current) setDraft(null);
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
    if (text && text !== block.text) {
      report(text, false);
      setUnsaved(false);
      void save(api.patchBlock(block.id, { text })).then((ok) => {
        if (ok) reportDraft(null);
        else setUnsaved(true);
      });
    } else {
      setDraft(null);
      setUnsaved(false);
      reportDraft(null);
    }
  }

  return (
    <li
      draggable
      onDragStart={(e) => {
        e.dataTransfer.setData(MIME, block.id);
        onDragStart();
      }}
      onDragEnd={onDragEnd}
      onDragOver={(e) => e.preventDefault()}
      onDrop={(e) => {
        e.stopPropagation();
        onDrop(e);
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
        onChange={(e) => {
          const value = e.target.value;
          setDraft(value);
          report(value, true);
          if (value.trim() === block.text) setUnsaved(false);
        }}
        onBlur={commit}
        onKeyDown={(e) => {
          if (e.key === "Enter") e.currentTarget.blur();
        }}
      />
      {block.author === "user" && (
        <span className="text-xs text-cyan-600">tua</span>
      )}
      {unsaved && <span className="text-xs text-red-600">non salvato</span>}
      {block.author === "llm" && (
        <span
          aria-hidden={!isFresh}
          className={`text-xs text-violet-600 transition-opacity duration-1000 ${
            isFresh ? "opacity-100" : "opacity-0"
          }`}
        >
          nuovo
        </span>
      )}
      <button
        type="button"
        aria-label="Elimina riga"
        className="text-slate-400 hover:text-red-600"
        onClick={() => {
          reportDraft(null);
          void save(api.deleteBlock(block.id));
        }}
      >
        ×
      </button>
    </li>
  );
}
