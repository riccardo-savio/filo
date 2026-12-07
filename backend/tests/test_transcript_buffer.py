"""Unit tests for the overlap dedup + correction splicing in TranscriptBuffer."""
from app.services.transcript_buffer import TranscriptBuffer


def test_plain_append_preserves_text() -> None:
    b = TranscriptBuffer()
    b.append("ciao a tutti")
    b.append("come va oggi")
    assert b.raw_text == "ciao a tutti come va oggi"


def test_overlap_is_stripped_on_append() -> None:
    b = TranscriptBuffer()
    b.append("oggi parliamo del budget per quest anno")
    b.append("budget per quest anno e vogliamo allocare")
    assert b.raw_text == (
        "oggi parliamo del budget per quest anno e vogliamo allocare"
    )


def test_overlap_is_case_insensitive() -> None:
    b = TranscriptBuffer()
    b.append("Abbiamo deciso di procedere")
    b.append("ABBIAMO DECISO DI procedere con la demo")
    # after dedup, incoming becomes " con la demo" (leading space stripped)
    assert b.raw_text == "Abbiamo deciso di procedere con la demo"


def test_short_overlap_ignored() -> None:
    b = TranscriptBuffer()
    b.append("parliamo del budget")
    # 'o' at boundary is < min_overlap; should not be stripped
    b.append("ora la proposta")
    assert b.raw_text == "parliamo del budget ora la proposta"


def test_correction_splices_into_display_text() -> None:
    b = TranscriptBuffer()
    b.append("allora allora parliamo del budget per quest anno")
    ok = b.apply_correction(
        "allora allora parliamo del budget per quest anno",
        "Allora, parliamo del budget per quest'anno.",
    )
    assert ok
    assert b.display_text == "Allora, parliamo del budget per quest'anno."
    # raw_text is never mutated
    assert b.raw_text == "allora allora parliamo del budget per quest anno"


def test_correction_survives_later_raw_appends() -> None:
    b = TranscriptBuffer()
    b.append("parliamo del budget")
    b.apply_correction("parliamo del budget", "Parliamo del budget.")
    b.append("oggi vogliamo decidere")
    # correction still visible, new raw appended after it
    assert b.display_text == "Parliamo del budget. oggi vogliamo decidere"


def test_stale_correction_is_rejected() -> None:
    b = TranscriptBuffer()
    b.append("ciao a tutti")
    ok = b.apply_correction("not in the transcript", "whatever")
    assert not ok
    assert b.display_text == "ciao a tutti"


def test_classifier_window_applies_correction() -> None:
    b = TranscriptBuffer(window_seconds=90)
    b.append("parliamo del budget", now=0)
    b.append("oggi vogliamo decidere", now=1)
    b.apply_correction("parliamo del budget", "Parliamo del budget.")
    got = b.classifier_window_text(now=2, seconds=90)
    assert got == "Parliamo del budget. oggi vogliamo decidere"
