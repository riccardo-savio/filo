import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { api } from "../lib/api";
import { dropTarget } from "../lib/notesOrder";
import { useReducedMotion } from "../lib/motion";
import { track } from "../lib/pendingSaves";
import { IconClose } from "./icons";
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

// Inline inputs blend into the line: transparent, violet focus ring.
const INPUT =
  "focus-ring rounded-md bg-transparent px-2 py-1 text-sm text-ink-100 placeholder:text-ink-300 focus-visible:ring-offset-0";

/** A note is one line: any whitespace run containing a newline becomes a space. */
const oneLine = (t: string) => t.replace(/\s*[\r\n]\s*/g, " ");

/** Enter commits (blur); Shift+Enter adds nothing; IME confirmation is ignored. */
function enterToCommit(e: React.KeyboardEvent<HTMLTextAreaElement>) {
  if (e.key !== "Enter" || e.nativeEvent.isComposing) return;
  e.preventDefault();
  if (!e.shiftKey) e.currentTarget.blur();
}

/** Single-row textarea that wraps and grows to fit its content. */
function GrowArea({
  inputRef,
  value,
  className = "",
  ...rest
}: Omit<React.TextareaHTMLAttributes<HTMLTextAreaElement>, "rows"> & {
  inputRef?: React.MutableRefObject<HTMLTextAreaElement | null>;
  value: string;
}) {
  const local = useRef<HTMLTextAreaElement | null>(null);
  useLayoutEffect(() => {
    const el = local.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${el.scrollHeight}px`;
  }, [value]);
  // Re-measure when the width changes (wrapping differs), not just the text.
  useEffect(() => {
    const el = local.current;
    if (!el || typeof ResizeObserver === "undefined") return;
    let width = el.clientWidth;
    const ro = new ResizeObserver(() => {
      if (el.clientWidth === width) return;
      width = el.clientWidth;
      el.style.height = "auto";
      el.style.height = `${el.scrollHeight}px`;
    });
    ro.observe(el);
    return () => ro.disconnect();
  }, []);
  return (
    <textarea
      {...rest}
      rows={1}
      value={value}
      ref={(el) => {
        local.current = el;
        if (inputRef) inputRef.current = el;
      }}
      className={`${className} resize-none overflow-hidden`}
    />
  );
}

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
      <div className="flex flex-col gap-5">
        {sections.map((s) => (
          <section key={s.id}>
            <h3 className="font-display text-[15px] font-semibold text-white">
              {s.title}
            </h3>
            <ul className="mt-1 flex flex-col gap-1 text-sm text-ink-100">
              {s.blocks.map((b) => (
                <li key={b.id} className="px-2 py-1">
                  {b.text}
                </li>
              ))}
            </ul>
          </section>
        ))}
      </div>
    );
  }

  return (
    <div className="flex flex-col gap-5">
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
          className={`${INPUT} border border-ink-600 bg-ink-900`}
          onBlur={(e) => {
            const title = e.currentTarget.value.trim();
            setAddingSection(false);
            if (title) void save(api.addSection(sessionId, title));
          }}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.nativeEvent.isComposing)
              e.currentTarget.blur();
          }}
        />
      ) : (
        <button
          type="button"
          className="btn-ghost focus-ring self-start rounded-lg px-2 py-1 text-sm"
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
  const [newText, setNewText] = useState("");

  function renameOnBlur() {
    const next = (title ?? section.title).trim();
    if (next && next !== section.title)
      void save(api.renameSection(section.id, next));
    else setTitleDraft(null);
  }

  function addOnBlur(text: string) {
    setAdding(false);
    setNewText("");
    const trimmed = oneLine(text).trim();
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
        className="focus-ring w-full rounded-md bg-transparent px-2 py-1 font-display text-[15px] font-semibold text-white focus-visible:ring-offset-0"
        value={title ?? section.title}
        onChange={(e) =>
          setTitleDraft({ base: section.title, value: e.target.value })
        }
        onBlur={renameOnBlur}
        onKeyDown={(e) => {
          if (e.key === "Enter" && !e.nativeEvent.isComposing)
            e.currentTarget.blur();
        }}
      />
      <ul className="mt-1 flex flex-col gap-0.5">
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
            <span className="min-w-0 flex-1 px-2 py-1 text-sm text-ink-100">
              {r.text}
            </span>
            {r.failed && <span className="text-xs text-warn">non salvato</span>}
          </li>
        ))}
        {adding && (
          <li>
            <GrowArea
              autoFocus
              aria-label="Nuova riga"
              className={`${INPUT} w-full border border-ink-600 bg-ink-900`}
              value={newText}
              onChange={(e) => setNewText(oneLine(e.target.value))}
              onBlur={(e) => addOnBlur(e.currentTarget.value)}
              onKeyDown={enterToCommit}
            />
          </li>
        )}
      </ul>
      <button
        type="button"
        className="btn-ghost focus-ring mt-1 rounded-lg px-2 py-1 text-sm"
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
  const inputRef = useRef<HTMLTextAreaElement | null>(null);
  const reduced = useReducedMotion();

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
    const text = oneLine(draft).trim();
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
      className={`group flex items-start gap-2 rounded-md px-1 transition-colors hover:bg-ink-700 ${
        block.author === "user"
          ? "bg-cyan/[0.08]"
          : isFresh
            ? "bg-violet/10"
            : ""
      }`}
    >
      <GrowArea
        inputRef={inputRef}
        aria-label="Riga"
        className={`${INPUT} min-w-0 flex-1`}
        value={draft ?? block.text}
        onFocus={() => {
          focused.current = true;
        }}
        onChange={(e) => {
          const value = oneLine(e.target.value);
          setDraft(value);
          report(value, true);
          if (value.trim() === block.text) setUnsaved(false);
        }}
        onBlur={commit}
        onKeyDown={enterToCommit}
      />
      {block.author === "user" && (
        <span className="chip border-cyan/30 bg-cyan/10 text-cyan">tua</span>
      )}
      {unsaved && <span className="text-xs text-warn">non salvato</span>}
      {block.author === "llm" &&
        (reduced ? (
          isFresh && (
            <span className="chip border-violet/40 bg-violet/15 text-violet-300">
              nuovo
            </span>
          )
        ) : (
          <span
            aria-hidden={!isFresh}
            className={`chip border-violet/40 bg-violet/15 text-violet-300 transition-opacity duration-300 ${
              isFresh ? "opacity-100" : "opacity-0"
            }`}
          >
            nuovo
          </span>
        ))}
      <button
        type="button"
        aria-label="Elimina riga"
        className="focus-ring rounded p-1 text-ink-300 hover:text-bad"
        onClick={() => {
          reportDraft(null);
          void save(api.deleteBlock(block.id));
        }}
      >
        <IconClose className="h-3.5 w-3.5" aria-hidden="true" />
      </button>
    </li>
  );
}
