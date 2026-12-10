"""Pure helpers for the personal wiki's markdown files.

Nothing here talks to git or the network; `build_index` and `read_page_meta`
only read files. Page names and file content may come from LLM output, so
every function is tolerant and never lets a name escape its directory.
"""

import re
import unicodedata
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

import yaml

_FORBIDDEN_NAME_CHARS = set('/\\:*?"<>|#^[]')
_FRONTMATTER_RE = re.compile(
    r"\A---\r?\n(?:(.*?)\r?\n)?---[ \t]*(?:\r?\n|\Z)", re.DOTALL
)
_SINTESI_MAX = 160


def slugify(title: str) -> str:
    folded = unicodedata.normalize("NFKD", title.casefold())
    ascii_only = "".join(c for c in folded if not unicodedata.combining(c))
    slug = re.sub(r"[^a-z0-9]+", "-", ascii_only).strip("-")[:60].strip("-")
    return slug or "riunione"


def sanitize_page_name(raw: str) -> str | None:
    cleaned = "".join(
        c
        for c in raw
        if c not in _FORBIDDEN_NAME_CHARS and unicodedata.category(c) != "Cc"
    )
    cleaned = re.sub(r"\s+", " ", cleaned).strip(". ")
    cleaned = cleaned[:100].strip(". ")
    return cleaned or None


def resolve_page_path(pages_dir: Path, name: str) -> Path | None:
    clean = sanitize_page_name(name)
    if clean is None:
        return None
    path = pages_dir / f"{clean}.md"
    if pages_dir.is_dir():
        wanted = clean.casefold()
        for existing in sorted(pages_dir.glob("*.md")):
            if existing.stem.casefold() == wanted:
                path = existing
                break
    if path.resolve().parent != pages_dir.resolve():
        return None
    return path


def split_frontmatter(text: str) -> tuple[dict[str, Any] | None, str]:
    """Split off a leading YAML mapping; anything else is left in the body.

    A delimited block that is not a mapping (broken YAML, a list, plain text)
    may be the user's own writing, so it is kept: ``(None, text)``.
    """
    match = _FRONTMATTER_RE.match(text)
    if match is None:
        return None, text
    raw = match.group(1) or ""
    try:
        meta = {} if not raw.strip() else yaml.safe_load(raw)
    except yaml.YAMLError:
        return None, text
    if not isinstance(meta, dict):
        return None, text
    body = text[match.end() :]
    if body.startswith("\n"):
        body = body[1:]
    return {str(k): v for k, v in meta.items()}, body


def split_llm_page(text: str) -> tuple[dict[str, Any] | None, str]:
    """Split the LLM's page: a leading delimited block never stays in the body.

    A usable mapping is the meta; anything else (broken YAML, a list) is
    dropped, and Filo's meta is rebuilt from the body.
    """
    meta, body = split_frontmatter(text)
    if meta is not None:
        return meta, body
    match = _FRONTMATTER_RE.match(text)
    if match is None:
        return None, text
    body = text[match.end() :]
    return None, body[1:] if body.startswith("\n") else body


def join_frontmatter(meta: dict[str, Any], body: str) -> str:
    dumped = yaml.safe_dump(meta, allow_unicode=True, sort_keys=False)
    return f"---\n{dumped}---\n\n{body}"


def _first_body_line(body: str) -> str:
    block = _FRONTMATTER_RE.match(body)  # an unusable frontmatter left in the body
    if block is not None:
        body = body[block.end() :]
    for line in body.splitlines():
        stripped = line.strip()
        if stripped and not stripped.startswith("#"):
            return stripped[:_SINTESI_MAX]
    return ""


def normalize_page_meta(
    meta: dict[str, Any] | None, body: str, meeting_link: str, today: date
) -> dict[str, Any]:
    meta = dict(meta or {})
    tipo = meta.pop("tipo", None) or "tema"
    sintesi = meta.pop("sintesi", None) or _first_body_line(body)
    raw_fonti = meta.pop("fonti", None)
    fonti: list[Any] = []
    for fonte in [*(raw_fonti if isinstance(raw_fonti, list) else []), meeting_link]:
        if fonte not in fonti:
            fonti.append(fonte)
    meta.pop("aggiornata", None)
    return {
        "tipo": tipo,
        "sintesi": sintesi,
        "fonti": fonti,
        "aggiornata": today.isoformat(),
        **meta,
    }


def _collapse(line: str) -> str:
    return " ".join(line.split()).casefold()


def removed_lines(old_body: str, new_body: str) -> list[str]:
    """Old lines with words in them that no new line contains (``---`` is not)."""
    new_lines = [_collapse(line) for line in new_body.splitlines()]
    removed: list[str] = []
    for line in old_body.splitlines():
        key = _collapse(line)
        has_words = any(c.isalnum() for c in key)
        if has_words and not any(key in candidate for candidate in new_lines):
            removed.append(line)
    return removed


def truncate_transcript(text: str, max_chars: int) -> str:
    if len(text) <= max_chars:
        return text
    marker = "\n[…]\n"
    keep = max(max_chars - len(marker), 0)
    head = keep // 2
    tail = keep - head
    return text[:head] + marker + (text[len(text) - tail :] if tail else "")


@dataclass(frozen=True)
class MeetingNote:
    section: str
    lines: list[str]


def render_meeting(
    title: str,
    day: date,
    duration_min: int,
    notes: list[MeetingNote],
    transcript_link: str,
) -> str:
    meta = {
        "titolo": title,
        "data": day.isoformat(),
        "durata_min": duration_min,
        "trascrizione": transcript_link,
    }
    parts = [f"# {title}\n"]
    for note in notes:
        bullets = "".join(f"- {line}\n" for line in note.lines)
        parts.append(f"## {note.section}\n{bullets}")
    if not notes:
        parts.append("_Nessun appunto._\n")
    return join_frontmatter(meta, "\n".join(parts))


def render_transcript(title: str, day: date, text: str) -> str:
    return f"# Trascrizione — {title} ({day.isoformat()})\n\n{text}"


def read_page_meta(path: Path) -> tuple[str, str]:
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return path.stem, ""
    meta, body = split_frontmatter(text)
    sintesi = meta.get("sintesi") if meta else None
    if isinstance(sintesi, str) and sintesi.strip():
        return path.stem, sintesi.strip()
    return path.stem, _first_body_line(body)


def build_index(pages_dir: Path) -> str:
    pages = sorted(pages_dir.glob("*.md"), key=lambda p: p.stem.casefold())
    if not pages:
        return "# Indice\n\n_Nessuna pagina._\n"
    lines = []
    for page in pages:
        stem, sintesi = read_page_meta(page)
        lines.append(f"- [[{stem}]] — {sintesi}" if sintesi else f"- [[{stem}]]")
    return "# Indice\n\n" + "\n".join(lines) + "\n"
