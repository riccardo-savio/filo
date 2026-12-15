import { useEffect, useRef } from "react";
import { useReducedMotion } from "../lib/motion";
import { MIN_BAR, barHeights } from "../lib/waveform";

const BARS = 8;
/** Gentle level for sources without an analyser (Chrome speech, Demo). */
const SYNTHETIC_LEVEL = 0.35;
/** Mic RMS is small; boost so normal speech fills the bars. */
const LEVEL_GAIN = 6;

interface Props {
  active: boolean;
  /** Current input level 0..1; omit for the synthetic level. */
  getLevel?: () => number;
}

function applyHeights(bars: (HTMLSpanElement | null)[], heights: number[]) {
  bars.forEach((el, i) => {
    if (el) el.style.transform = `scaleY(${heights[i]})`;
  });
}

export function Waveform({ active, getLevel }: Props) {
  const reduced = useReducedMotion();
  const barRefs = useRef<(HTMLSpanElement | null)[]>([]);
  const animate = active && !reduced;

  useEffect(() => {
    if (!animate) {
      applyHeights(barRefs.current, Array(BARS).fill(MIN_BAR));
      return;
    }
    let raf = 0;
    const tick = (ms: number) => {
      const level = getLevel
        ? Math.min(1, getLevel() * LEVEL_GAIN)
        : SYNTHETIC_LEVEL;
      applyHeights(barRefs.current, barHeights(level, BARS, ms / 1000));
      raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
  }, [animate, getLevel]);

  return (
    <div aria-hidden="true" className="flex h-6 items-center gap-0.5">
      {Array.from({ length: BARS }, (_, i) => (
        <span
          key={i}
          data-bar
          ref={(el) => {
            barRefs.current[i] = el;
          }}
          className="h-full w-1 origin-center rounded-full bg-gradient-to-t from-violet to-cyan"
          style={{ transform: `scaleY(${MIN_BAR})` }}
        />
      ))}
    </div>
  );
}
