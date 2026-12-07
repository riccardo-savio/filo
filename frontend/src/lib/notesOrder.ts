import type { NoteSection } from "./types";

/**
 * Where a dragged block lands when dropped on `overBlock` (insert before it)
 * or, with `overBlock === null`, at the end of `overSection`. The index is the
 * 0-based position in the target section once the dragged block is removed
 * from it. Returns null when dropped on itself.
 */
export function dropTarget(
  sections: NoteSection[],
  dragged: string,
  overBlock: string | null,
  overSection: string,
): { section_id: string; index: number } | null {
  if (overBlock === dragged) return null;
  const section = sections.find((s) => s.id === overSection);
  if (!section) return null;
  const others = section.blocks.filter((b) => b.id !== dragged);
  if (overBlock === null)
    return { section_id: overSection, index: others.length };
  const index = others.findIndex((b) => b.id === overBlock);
  if (index < 0) return null;
  return { section_id: overSection, index };
}
