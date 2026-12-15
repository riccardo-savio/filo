import { useMemo } from "react";
import { lastSentences } from "../lib/subtitles";

interface Props {
  text: string;
}

/**
 * The live transcript as a one-line subtitle: the previous sentence muted,
 * the latest one bright. Decorative (aria-hidden): the full transcript panel
 * is the accessible source.
 */
export function SubtitleStrip({ text }: Props) {
  const { before, last } = useMemo(() => lastSentences(text), [text]);

  return (
    <div
      aria-hidden="true"
      className="mx-3 mb-3 flex h-10 shrink-0 items-center rounded-xl border border-ink-600 bg-gradient-to-r from-ink-800 to-ink-700 px-4 font-mono text-xs"
    >
      {/* rtl block + ltr content: on overflow the oldest words are clipped
          (with the ellipsis on the left), the newest stay in view. */}
      <p
        dir="rtl"
        className="min-w-0 flex-1 overflow-hidden text-ellipsis whitespace-nowrap text-left"
      >
        <span dir="ltr">
          {last ? (
            <>
              {before && <span className="text-ink-300">{before} </span>}
              <span className="text-white">{last}</span>
            </>
          ) : (
            <span className="text-ink-300">In attesa della trascrizione…</span>
          )}
        </span>
      </p>
    </div>
  );
}
