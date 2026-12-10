from datetime import date
from pathlib import Path

from app.services.wiki_files import (
    MeetingNote,
    build_index,
    join_frontmatter,
    normalize_page_meta,
    read_page_meta,
    removed_lines,
    render_meeting,
    render_transcript,
    resolve_page_path,
    sanitize_page_name,
    slugify,
    split_frontmatter,
    split_llm_page,
    truncate_transcript,
)

TODAY = date(2026, 12, 9)
LINK = "[[riunioni/2026-12-09-kickoff]]"


def test_slugify() -> None:
    assert slugify("Kickoff: Migrazione CRM — è ora!") == "kickoff-migrazione-crm-e-ora"
    assert slugify("???") == "riunione"
    long = slugify("parola " * 40)
    assert len(long) <= 60
    assert not long.endswith("-")


def test_sanitize_page_name() -> None:
    assert sanitize_page_name("../../etc/passwd") == "etcpasswd"
    assert sanitize_page_name("riunioni/foo") == "riunionifoo"
    assert sanitize_page_name("  .hidden. ") == "hidden"
    assert sanitize_page_name("a:b*c?") == "abc"
    assert sanitize_page_name("///") is None
    assert sanitize_page_name("Marco   Rossi") == "Marco Rossi"


def test_resolve_page_path_reuses_case_variant(tmp_path: Path) -> None:
    existing = tmp_path / "Marco Rossi.md"
    existing.write_text("x")
    assert resolve_page_path(tmp_path, "marco rossi") == existing
    assert resolve_page_path(tmp_path, "Nuova") == tmp_path / "Nuova.md"


def test_resolve_page_path_stays_inside(tmp_path: Path) -> None:
    hostile = ["../x", "..", "a/../../b", "/etc/passwd", "..\\x", ".", "", "x\x00y"]
    for name in hostile:
        path = resolve_page_path(tmp_path, name)
        if path is not None:
            assert path.parent == tmp_path


def test_split_llm_page() -> None:
    meta, body = split_llm_page("---\ntipo: tema\n---\n\nCiao\n")
    assert meta == {"tipo": "tema"} and body == "Ciao\n"
    for junk in (
        "---\ntipo: a\nsintesi: B: c\n---\n\nCiao\n",
        "---\n- a\n- b\n---\n\nCiao\n",
        "---\nsolo testo\n---\n\nCiao\n",
    ):
        assert split_llm_page(junk) == (None, "Ciao\n")
    assert split_llm_page("Ciao\n") == (None, "Ciao\n")


def test_split_frontmatter() -> None:
    meta, body = split_frontmatter("---\ntipo: tema\nfonti: [a]\n---\n\nCiao\n")
    assert meta == {"tipo": "tema", "fonti": ["a"]}
    assert body == "Ciao\n"
    assert split_frontmatter("Solo testo") == (None, "Solo testo")
    assert split_frontmatter("---\na: [unclosed\n---\nx") == (
        None,
        "---\na: [unclosed\n---\nx",
    )
    assert split_frontmatter("---\n- a\n- b\n---\nx") == (None, "---\n- a\n- b\n---\nx")


def test_join_frontmatter_roundtrip() -> None:
    text = join_frontmatter({"sintesi": "è così", "n": 1}, "Corpo\n")
    assert text == "---\nsintesi: è così\nn: 1\n---\n\nCorpo\n"
    assert split_frontmatter(text) == ({"sintesi": "è così", "n": 1}, "Corpo\n")


def test_normalize_page_meta() -> None:
    meta = normalize_page_meta(None, "# Titolo\n\nPrima riga utile.\n", LINK, TODAY)
    assert list(meta) == ["tipo", "sintesi", "fonti", "aggiornata"]
    assert meta["tipo"] == "tema"
    assert meta["sintesi"] == "Prima riga utile."
    assert meta["fonti"] == [LINK]
    assert meta["aggiornata"] == "2026-12-09"

    meta = normalize_page_meta(
        {"fonti": [LINK, "altra"], "extra": 1, "tipo": "persona"}, "x", LINK, TODAY
    )
    assert meta["fonti"] == [LINK, "altra"]
    assert meta["tipo"] == "persona"
    assert meta["extra"] == 1
    assert list(meta)[-1] == "extra"


def test_removed_lines() -> None:
    old = "Go-live a marzo\n\nBudget  approvato\nCosto 10k\n"
    assert removed_lines(old, old) == []
    assert (
        removed_lines("Go-live a marzo", "Go-live a marzo (superata il 2026-12-07)")
        == []
    )
    assert removed_lines("Budget  Approvato", "- budget approvato oggi") == []
    assert removed_lines(old, "Go-live a marzo\nBudget approvato") == ["Costo 10k"]


def test_truncate_transcript() -> None:
    assert truncate_transcript("breve", 100) == "breve"
    text = "A" * 500 + "Z" * 500
    out = truncate_transcript(text, 100)
    assert len(out) <= 100
    assert out.startswith("AAAA")
    assert out.endswith("ZZZZ")
    assert "[…]" in out


def test_render_meeting() -> None:
    out = render_meeting(
        "Kickoff",
        TODAY,
        42,
        [
            MeetingNote("Decisioni", ["Si parte", "Budget ok"]),
            MeetingNote("Azioni", ["X"]),
        ],
        "[[trascrizioni/2026-12-09-kickoff]]",
    )
    meta, body = split_frontmatter(out)
    assert meta == {
        "titolo": "Kickoff",
        "data": "2026-12-09",
        "durata_min": 42,
        "trascrizione": "[[trascrizioni/2026-12-09-kickoff]]",
    }
    assert body.startswith("# Kickoff\n")
    assert "## Decisioni\n- Si parte\n- Budget ok\n" in body
    assert "## Azioni\n- X\n" in body
    empty = render_meeting("K", TODAY, 1, [], "l")
    assert "_Nessun appunto._" in empty


def test_render_transcript() -> None:
    assert render_transcript("Kickoff", TODAY, "ciao") == (
        "# Trascrizione — Kickoff (2026-12-09)\n\nciao"
    )


def test_build_index(tmp_path: Path) -> None:
    assert build_index(tmp_path) == "# Indice\n\n_Nessuna pagina._\n"
    (tmp_path / "beta.md").write_text(
        join_frontmatter({"sintesi": "Seconda"}, "# Beta\n\nCorpo\n")
    )
    (tmp_path / "Alfa.md").write_text("# Alfa\n\nPagina scritta a mano.\n")
    assert read_page_meta(tmp_path / "Alfa.md") == ("Alfa", "Pagina scritta a mano.")
    assert build_index(tmp_path) == (
        "# Indice\n\n- [[Alfa]] — Pagina scritta a mano.\n- [[beta]] — Seconda\n"
    )


def test_frontmatter_roundtrip_with_dashes_in_value() -> None:
    meta = {"sintesi": "foo ---", "x": 1}
    assert split_frontmatter(join_frontmatter(meta, "Corpo\n")) == (meta, "Corpo\n")


def test_unusable_frontmatter_block_is_kept_in_body() -> None:
    # Only a mapping is frontmatter: any other delimited block may be the
    # user's own text, so it stays in the body (the sintesi still skips it).
    for text in (
        "---\na: [unclosed\n---\n\n# T\n\nVera riga.\n",
        "---\n- a\n- b\n---\n\n# T\n\nVera riga.\n",
        "---\nQuesta riga la ho scritta io\n---\n\n# T\n\nVera riga.\n",
    ):
        meta, body = split_frontmatter(text)
        assert meta is None
        assert body == text
        norm = normalize_page_meta(meta, body, LINK, TODAY)
        assert norm["sintesi"] == "Vera riga."


def test_empty_frontmatter_block_is_an_empty_mapping() -> None:
    assert split_frontmatter("---\n---\n\n# T\n\nVera riga.\n") == (
        {},
        "# T\n\nVera riga.\n",
    )


def test_removed_lines_ignores_lines_without_words() -> None:
    old = "---\nScritta a mano\n---\nAltro testo\n"
    assert removed_lines(old, "Altro testo\n") == ["Scritta a mano"]


def test_build_index_with_broken_frontmatter(tmp_path: Path) -> None:
    (tmp_path / "x.md").write_text("---\na: [unclosed\n---\n\n# T\n\nVera riga.\n")
    assert build_index(tmp_path) == "# Indice\n\n- [[x]] — Vera riga.\n"
