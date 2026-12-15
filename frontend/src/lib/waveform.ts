export const MIN_BAR = 0.15;

/**
 * Bar heights (MIN_BAR..1) for a waveform: scaled by `level` (0..1) with a
 * smooth per-bar phase driven by `t` (seconds) so the bars move.
 */
export function barHeights(level: number, count: number, t: number): number[] {
  const l = Math.min(1, Math.max(0, level));
  return Array.from({ length: count }, (_, i) => {
    const wave = 0.5 + 0.5 * Math.sin(t * 6 + i * 0.9);
    return MIN_BAR + (1 - MIN_BAR) * l * wave;
  });
}
