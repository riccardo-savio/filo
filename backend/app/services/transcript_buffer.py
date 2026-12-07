import time
from dataclasses import dataclass, field


@dataclass
class _Segment:
    t: float  # monotonic timestamp when the segment arrived
    text: str


@dataclass
class _Correction:
    # Exact raw substring that was polished (a contiguous suffix of raw_text
    # at capture time).
    raw: str
    polished: str  # the LLM's cleaned version of `raw`


@dataclass
class TranscriptBuffer:
    """
    Holds the session transcript in two layers:

    - `raw_text` grows forever as transcribed chunks arrive. Each append goes
      through `_strip_overlap` so characters shared between the current
      tail and the incoming chunk (from the client's clip overlap) don't
      end up duplicated.

    - `_correction` is an optional "polished" replacement for a contiguous
      suffix of `raw_text` that a corrector LLM pass produced. The replacement
      is applied lazily in `display_text` / `classifier_window_text` so that
      (a) the raw data is never lost, and (b) when a newer correction
      arrives we just swap the whole `_Correction` atomically.
    """

    window_seconds: int = 90
    segments: list[_Segment] = field(default_factory=list)
    _raw: str = ""
    _total_words: int = 0
    _correction: _Correction | None = None

    # ------------------------------------------------------------------ writes

    def append(self, text: str, now: float | None = None) -> None:
        text = text.strip()
        if not text:
            return
        deduped = _strip_overlap(self._raw, text)
        if not deduped.strip():
            return
        ts = time.monotonic() if now is None else now
        self.segments.append(_Segment(t=ts, text=deduped))
        self._raw = (self._raw + " " + deduped).strip() if self._raw else deduped
        self._total_words += len(deduped.split())

    def apply_correction(self, raw_snapshot: str, polished: str) -> bool:
        """
        Install a polished replacement for `raw_snapshot`.
        Returns False if the snapshot is no longer present in raw_text
        (e.g. the buffer was reset or the caller passed stale data).
        """
        if raw_snapshot and raw_snapshot in self._raw:
            self._correction = _Correction(raw=raw_snapshot, polished=polished.strip())
            return True
        return False

    # ------------------------------------------------------------------ reads

    @property
    def raw_text(self) -> str:
        return self._raw

    @property
    def total_words(self) -> int:
        return self._total_words

    @property
    def display_text(self) -> str:
        """Raw transcript with the latest correction spliced in, if any."""
        if self._correction is None:
            return self._raw
        idx = self._raw.find(self._correction.raw)
        if idx < 0:
            return self._raw
        return (
            self._raw[:idx]
            + self._correction.polished
            + self._raw[idx + len(self._correction.raw) :]
        )

    def classifier_window_text(
        self, now: float | None = None, seconds: int | None = None
    ) -> str:
        """
        The last `seconds` of speech, with the current correction applied
        if it lies inside the window.
        """
        ts = time.monotonic() if now is None else now
        window = seconds if seconds is not None else self.window_seconds
        cutoff = ts - window
        raw_window = " ".join(s.text for s in self.segments if s.t >= cutoff)
        if self._correction is None:
            return raw_window
        if self._correction.raw in raw_window:
            return raw_window.replace(
                self._correction.raw, self._correction.polished, 1
            )
        return raw_window

    def corrector_snapshot(self, max_chars: int = 800) -> str:
        """Last `max_chars` of display_text, used as input to the corrector LLM."""
        d = self.display_text
        return d[-max_chars:] if len(d) > max_chars else d

    def new_words_since(self, marker: int) -> int:
        return max(0, self._total_words - marker)


def _strip_overlap(
    tail: str, incoming: str, min_overlap: int = 10, max_overlap: int = 200
) -> str:
    """
    Remove from `incoming` a prefix that duplicates the tail of `tail`.

    Client clips overlap by ~2s, so the transcription service will see the same words
    twice at the join. We strip the longest case-insensitive prefix of
    `incoming` that equals a suffix of `tail`, capped at `max_overlap`
    characters and ignored below `min_overlap` (prevents spurious matches
    on common words like 'ciao').
    """
    if not tail or not incoming:
        return incoming
    t_tail = tail[-max_overlap:].lower()
    i_head = incoming[:max_overlap].lower()
    limit = min(len(t_tail), len(i_head))
    for k in range(limit, min_overlap - 1, -1):
        if t_tail[-k:] == i_head[:k]:
            return incoming[k:].lstrip()
    return incoming
