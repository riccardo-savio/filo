/** Longest `before` / `last` shown, so an hour of speech never grows the strip. */
const MAX_CHARS = 160;

/** A sentence ends at `.`, `!`, `?` or `…` followed by whitespace. */
const SENTENCE_BREAK = /(?<=[.!?…])\s+/;

/**
 * The tail of a transcript as subtitles: the last `n` sentences, split into
 * the final one (`last`, a trailing unfinished sentence included) and the
 * ones just before it (`before`). Each part is capped at the last 160 chars,
 * cut at a word boundary; unpunctuated text therefore ends up entirely in
 * `last`.
 */
export function lastSentences(
  text: string,
  n = 2,
): { before: string; last: string } {
  const clean = text.replace(/\s+/g, " ").trim();
  if (!clean) return { before: "", last: "" };
  const sentences = clean.split(SENTENCE_BREAK);
  const last = sentences[sentences.length - 1];
  if (last.length > MAX_CHARS) return { before: "", last: tail(last) };
  return { before: tail(sentences.slice(-n, -1).join(" ")), last };
}

/** The last MAX_CHARS of `s`, without a leading partial word. */
function tail(s: string): string {
  if (s.length <= MAX_CHARS) return s;
  const start = s.length - MAX_CHARS;
  const cut = s.slice(start);
  if (s[start - 1] === " ") return cut;
  const space = cut.indexOf(" ");
  return space === -1 ? cut : cut.slice(space + 1);
}
