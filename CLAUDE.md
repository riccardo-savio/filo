# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

Filo is a **PoC** real-time meeting topic tracker. Browser captures meeting audio → FastAPI backend streams it to an OpenAI-compatible **Voxtral Mini 3B** endpoint (transcription) and **gpt-oss-120b** (topic classification against a user-defined checklist), or to a deterministic mock LLM (`LLM_PROVIDER=mock`). **Italian-only, single-user, no auth, local-only.** See `README.md` for the full overview, env-var table, and project layout.

## Commands

Backend (from `backend/`, managed with `uv`):

```bash
uv sync --extra dev                                 # install deps
uv run uvicorn app.main:app --reload --port 8000   # run dev server
uv run pytest                                       # run all tests
uv run pytest tests/test_classifier_rules.py        # run a single test file
uv run pytest -k cooldown                           # run tests matching a pattern
uv run ruff check . && uv run ruff format .         # lint + format
uv run mypy                                         # strict type-check of app/
```

Frontend (from `frontend/`):

```bash
npm run dev      # Vite dev server on :5173, proxies /api and /ws to :8000
npm run build    # tsc -b && vite build  (also serves as type-check)
npm test         # Vitest (jsdom)
npm run lint     # ESLint (flat config, typescript-eslint + react-hooks)
npm run format   # Prettier
```

CI (`.github/workflows/ci.yml`) runs lint, format check, type-check and tests for both sides; `main` requires it green.

## Architecture — what's load-bearing

**Adapters are the single change point for external HTTP contracts.** Transcription and chat completions are wrapped in `OpenAITranscriptionAdapter` / `OpenAIChatAdapter` (`backend/app/adapters/{transcription,llm}.py`). They speak the OpenAI request/response shapes, so any OpenAI-compatible server works (defaults: Voxtral Mini 3B, gpt-oss-120b); adjust shapes here only. The rest of the code does not touch HTTP. On adapter failure, log a warning and return empty — the system stays up. `LLM_PROVIDER=mock` swaps in `MockLLMAdapter` (`adapters/mock_llm.py`, picked by `adapters/factory.py`): a deterministic keyword matcher that lets the app run with no model server. It recognises prompts by their `SYSTEM_PROMPT` and re-parses the classifier user message, so changing `prompts/classifier.py` formatting must keep `tests/test_mock_llm.py` green.

**LLM output is untrusted.** `app/schemas/llm.py` parses each prompt's JSON into Pydantic models tolerantly: a wrong top-level shape returns `None` (cycle skipped), malformed list entries are dropped one by one. Never let LLM output raise.

**ClassifierRules is the core business logic** (`backend/app/services/topic_classifier.py`). It's a pure function over the classifier's JSON output and current checklist state. The LLM answers with a categorical `level` (`discussed` | `candidate`) plus optional verbatim `evidence` — there are no numeric thresholds. The state machine:

- `open` → `candidate` / `discussed` per the LLM's `level`, only for items with no active cooldown
- `candidate` → `discussed` **only by explicit user confirm** (no auto-promotion)
- `candidate` → `open` on user reject, with `REJECT_COOLDOWN_CYCLES` (default 2) classifier cycles during which the item must not be re-flagged
- `discussed` → `open` (un-discuss) is immediately re-eligible (no cooldown)
- Cooldowns tick down every cycle, even when the LLM output is missing or malformed; already-`candidate`/`discussed` items are never re-classified

Manual transitions (confirm / reject / toggle) are pure functions in `services/item_transitions.py`. These invariants are covered by `tests/test_classifier_rules.py` and `tests/test_item_transitions.py` — preserve them when editing.

**Per-session runtime is a singleton.** `session_manager.py` enforces one active session (one WebSocket) at a time. `session_runtime.py` owns, per session: a bounded FIFO audio queue drained by a transcription worker (oldest clip dropped when full), the `TranscriptBuffer`, and four periodic LLM cycles sharing one `_periodic()` loop — classifier (`CLASSIFIER_PERIOD_S`, default 12 s, 90 s window), corrector (polishes the transcript tail, 12 s), extractor (suggests new topics into an in-memory `SuggestionStore`, 30 s) and notes (`NOTES_PERIOD_S` 20 s, `NOTES_WINDOW_S` 120 s, `NOTES_MIN_NEW_WORDS` 30; prompt in `prompts/notes.py`, handled by the mock LLM too). Each cycle is skipped when fewer than its `*_MIN_NEW_WORDS` arrived since its last run. Blocking SQLite work reached from async code goes through `asyncio.to_thread` (see `services/checklist_store.py`); keep it that way.

**Session lifecycle.** A WebSocket disconnect only *pauses* a session: the runtime stops, the transcript is saved, `ended_at` stays unset. Reconnecting resumes it: the saved transcript is reloaded into the `TranscriptBuffer` but aged so it sits outside every LLM window (history is not new speech). `POST /api/sessions/{id}/end` is the only way to end a session: it stops the runtime and the WebSocket closes with code 4005, which is also sent when connecting to an already-ended session (4004 unknown session, 4001 another session active). On app shutdown the live session is paused (transcript saved), not ended. The checklist is optional: a session may have no items.

**Live notes are user-first.** Tables `note_sections` / `note_blocks` carry an `author` (`llm` | `user`) and tombstoned deletes. `services/note_rules.py` is a pure function over the notes LLM's ops: the LLM may only add sections, append blocks, and edit/delete its **own** live blocks; any user change makes a block user-owned; every user delete tombstones, and the LLM can never re-add a deleted line (matching is punctuation/case/accent-insensitive). Editing a block's text leaves a hidden tombstone with the old text, so the LLM cannot re-add the wording the user replaced; renaming a section records its `previous_titles`, so an LLM `add_section` with an old title maps to the renamed section. `services/notes_store.py` re-checks ownership while holding `NOTES_WRITE_LOCK` (`services/notes_lock.py`) from its read to its commit; every user notes mutation and `mark_ended` take the same lock, so a user edit during an in-flight LLM call wins and no LLM write lands after the session ended. Covered by `tests/test_note_rules.py`; preserve these invariants. Note REST endpoints live in `api/notes.py`.

**Personal wiki (end-of-meeting ingest).** `/end` (only when the session actually ended now) calls `wiki_runner.schedule_ingest`; the wiki is never touched while a meeting is live. Layout under `WIKI_DIR` (default `~/FiloWiki`): `WIKI.md` (rules, fed to the prompts), `index.md`, `log.md`, `riunioni/`, `trascrizioni/`, `pagine/`; `wiki_setup.ensure_wiki` creates it, plus a default `.gitignore` (Obsidian `workspace*.json`, `.trash/`; only if missing), and runs `git init` at startup (idempotent). Pipeline in `services/wiki_ingest.py` (`run_ingest`, never raises: errors mark the run failed): write meeting + transcript, LLM plan (`prompts/wiki_plan.py`, at most `WIKI_MAX_PAGES_PER_INGEST`), one LLM call per page (`prompts/wiki_page.py`), then rebuild `index.md` and append `log.md`. `wiki_runner.py` runs ingests one at a time under a module lock (one task each), keeps a per-session busy guard (`claim_run`/`release_run`; a second retry/revert gets 409 "aggiornamento già in corso"), and on startup `recover_interrupted` marks `pending`/`running` runs `failed`. State lives in the new table `wiki_runs` (one row per session: status, paths, `meeting_commit`, `wiki_commits`, per-page outcomes); API in `api/wiki.py` (GET status, POST retry, POST revert). Filo's git calls go through `WikiGit` and are isolated: fixed identity `Filo <filo@localhost>`, identity, hooks and gpgsign overridden (other user git settings still apply), `--git-dir` pinned to the wiki's own `.git` (never a parent repo), `GIT_LITERAL_PATHSPECS=1` (file names are never globs or pathspec magic) and git's repo/config env overrides stripped. Without git the wiki is written as files only and undo is unavailable. **Commit discipline, preserve it:** (a) user changes are committed as "Modifiche manuali" before anything else, and again per path right before Filo reads or rewrites a page (and for the leftovers before the closing commit), so no Filo commit ever contains a user edit; (b) "Riunione: <titolo>" holds the meeting + transcript files and is never reverted; (c) each page is committed right after it is written as "Wiki: <titolo> — <pagina>" (if the commit fails the file is restored), then a closing "Wiki: <titolo>" holds `index.md` + `log.md`. Only the per-page SHAs are appended to `wiki_runs.wiki_commits` (across attempts); the closing commit is not recorded, so undoing an older meeting does not conflict on index/log with later ones. "Annulla aggiornamento" commits pending manual changes, reverts the page commits newest-first, then rebuilds `index.md` and appends "aggiornamento annullato" to `log.md` in one "Wiki: annullato <titolo>" commit; on a revert conflict the partial reverts are undone and the API answers 409 with a readable Italian message (`wiki_runner.REVERT_CONFLICT`; raw git output only in the server log). Retry: a `failed`/`reverted` run is redone in full; a `done` run with failed/conflicting pages redoes only those (no plan). A page is written only if its bytes are unchanged since they were read (else outcome `conflict`, the user's version stays). Outcomes: `created`, `updated`, `review` (`removed_lines` found old lines missing from the new body; listed in the UI; `split_frontmatter` strips only a valid YAML mapping, so a hand-written `---` block stays in the body and is compared too; the LLM's own output goes through `split_llm_page`, which also drops an unusable leading block so no junk frontmatter reaches the page), `conflict`, `failed`, `skipped`; page names from the LLM are sanitized and never leave `pagine/`. Pages link with Obsidian `[[wikilinks]]`; the frontend `WikiSummary` polls the run and builds `obsidian://` links.

**Wire protocol.** The browser sends 10 s WebM/Opus clips every 8 s (2 s overlap) over `/ws/sessions/{id}` as binary frames. The "trascrizione di Chrome" and "Demo" sources instead send JSON text frames `{"type": "transcript_text", "text": ...}` that bypass transcription and go straight into the `TranscriptBuffer`. The backend pushes `transcript_set`, `checklist_delta`, `suggestions_set`, `notes_set`, `log` (dev pane, `DEV_LOG_TO_WS`) and `error` events; the frontend decodes them with `lib/wsEvents.ts` into the `state/liveSession.ts` reducer. REST endpoints under `/api` cover session CRUD and `/end`, templates, item actions (confirm / reject / toggle / add), suggestions (accept / reject) and notes (sections: add / rename; blocks: add / edit / move / delete).

## Frontend UI ("Studio scuro")

Dark theme, notes-first meeting screen (notes document, subtitle strip with the last two sentences, side rail whose Checklist / Suggerimenti / Trascrizione / Dev log panels overlay the notes, header with live waveform and timer). Conventions:

- Design tokens live in `frontend/tailwind.config.js`; shared component classes in `frontend/src/index.css`. Icons are inline SVGs in `components/icons.tsx`: no icon or component libraries. Fonts come only from `@fontsource/*` (Space Grotesk, Inter, JetBrains Mono), never a network font.
- Palette rule: filled buttons use `violet-600`; violet text on dark surfaces uses `violet-300`; `violet` DEFAULT only for fills, borders, rings and waveform bars; cyan marks the user, success/warning/danger only states. Text contrast must stay at least 4.5:1 (never faint `#5d6578` for readable text); icon-only buttons need an `aria-label`.
- Animations respect `prefers-reduced-motion` (`lib/motion.ts`).
- Notes are single-line: the frontend collapses newlines to spaces when a user edit is saved (LLM text is not normalised there).
- UI copy stays Italian; keep existing labels ("Avvia", "Termina riunione", ...) since tests rely on them.

## Non-goals (do not propose unless asked)

No auth, no RAG/vector DB, no summarization beyond the wiki ingest, no diarization, no multi-language, no Docker/K8s. Tech stack is fixed: FastAPI + SQLAlchemy + SQLite, React + Vite + TS + Tailwind.

## Tests

Backend (`backend/tests/`): classifier rules, item transitions, LLM output parsing, transcript buffer, runtime (audio queue, periodic loop, notes cycle, stop during an in-flight call), session lifecycle (pause / resume / end), note ownership rules, notes REST API, mock LLM, and REST/WebSocket endpoints, plus the wiki (file helpers, git wrapper, ingest pipeline, wiki REST API; git runs for real, only inside `tmp_path`). `conftest.py` points `DATABASE_URL` at a throwaway SQLite file before importing the app and recreates tables per test; it sets `WIKI_ENABLED=false` and a throwaway `WIKI_DIR` globally (tests must never touch `~/FiloWiki`), and the `wiki_root` fixture gives an isolated, enabled wiki folder; external services are replaced by the fakes in `tests/fakes.py`. The real LLM/ASR adapters are **not** exercised — keep it that way; add adapter tests only with recorded fixtures, never live HTTP.

Frontend (`frontend/src/**/*.test.ts(x)`, Vitest + Testing Library, jsdom): WS event parsing, the live-session reducer, the session socket hook (reconnect, 4001 retry), note ordering, the pure helpers (`subtitles`, `waveform`, `motion`), and `Checklist`, `Notes`, `SideRail`, `SubtitleStrip`, `MeetingList`, `Waveform`, `SessionControls`, `PreSession`, `LiveSession` and `WikiSummary` interactions with the API module mocked.
