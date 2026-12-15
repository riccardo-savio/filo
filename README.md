# filo

[![CI](https://github.com/riccardo-savio/filo/actions/workflows/ci.yml/badge.svg)](https://github.com/riccardo-savio/filo/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

**Keep a meeting on track without taking notes.** Filo listens to an Italian
meeting, transcribes it live, ticks topics off your checklist as they come
up and keeps a set of editable live notes, so you can see at a glance what's
still left to cover.

![Filo home: a "Nuova riunione" box and the recent meetings with their state](docs/assets/home.jpg)

> Proof of concept: Italian-only, single-user, local-only, no auth.

---

## Try it in two minutes (no model needed)

The **mock LLM** and the **demo source** let you run Filo end to end without
any speech or language model:

```bash
# terminal 1 — backend (Python 3.11+, uv)
cd backend
uv sync --extra dev
LLM_PROVIDER=mock uv run uvicorn app.main:app --port 8000

# terminal 2 — frontend (Node 20+)
cd frontend
npm install
npm run dev
```

Open <http://localhost:5173>, type a title and click **Nuova riunione**
(open **Opzioni** first to pick the **Prima call commerciale** template or
write your own checklist), choose **Demo (trascrizione simulata)** as the
source and press **Avvia**. A scripted sales call plays in: the notes fill in
as it goes, and with the checklist panel open you see items tick themselves
off, while those the classifier is unsure about wait for you to confirm.

---

## How it works

```
Browser (React + Vite + TS)
  ├─ audio source: mic / tab (10 s WebM/Opus clips every 8 s, 2 s overlap)
  │               or Chrome speech recognition / scripted demo (text)
  └─ WebSocket ──▶ FastAPI backend
                    │
                    ├─ audio queue → transcription adapter (bounded, FIFO)
                    ├─ TranscriptBuffer (overlap-deduped, sliding window)
                    ├─ periodic LLM cycles (asyncio tasks)
                    │    ├─ classifier  — which open topics were discussed?
                    │    ├─ corrector   — polish the transcript tail
                    │    ├─ extractor   — suggest topics that aren't on the list
                    │    └─ notes       — write and update the live notes
                    ├─ WebSocket push: transcript, checklist, suggestions, notes
                    └─ on "Termina riunione": wiki ingest (plan → pages → index/log)
                         └─ markdown folder under git, read in Obsidian
```

A cycle is skipped when too few new words arrived since the last one, so a
quiet meeting costs nothing.

### The interface

The look is a dark "Studio scuro" theme (Space Grotesk, Inter and JetBrains
Mono, bundled locally; animations are switched off under
`prefers-reduced-motion`).

**Home.** A **Nuova riunione** box with the title, an **Opzioni** disclosure
(checklist template or your own items) and the **Riunioni recenti** list:
each meeting shows its state (*In pausa* with **Riprendi**, or *Terminata*
with **Apri**) and, once ingested, a wiki chip such as *Wiki aggiornata*.

![The meeting screen: notes as a document, subtitle strip at the bottom and the side rail on the right](docs/assets/live-session.jpg)

**Meeting screen.** The notes are the centre of the page, written like a
document: sections with one-line entries, new LLM lines flagged *nuovo*. A
subtitle strip at the bottom shows the last two sentences of the transcript.
The header carries the title, a live waveform of the incoming audio, the
timer, the source picker, **Avvia** / **Interrompi** and **Termina riunione**.
The side rail on the right opens the **Checklist**, **Suggerimenti**,
**Trascrizione** and **Dev log** panels; each overlays the notes instead of
squeezing them and closes with Escape.

![The end-of-meeting summary: wiki pages written, links and undo, above the notes](docs/assets/wiki-summary.jpg)

**After the meeting.** The screen becomes read-only and shows the wiki
summary above the notes: the pages written with their outcome, links that
open them in Obsidian, and **Annulla aggiornamento** (see
[Personal wiki](#personal-wiki)).

### Checklist states

| State       | Set by                                                         |
|-------------|----------------------------------------------------------------|
| `open`      | initial; user rejects a candidate; user re-opens an item       |
| `candidate` | classifier, when the topic was touched but not clearly covered |
| `discussed` | classifier, when clearly covered; or user confirms / marks it  |

The classifier answers with a categorical `level` (`discussed` or
`candidate`) plus a verbatim evidence quote, never a numeric score. Only the
user moves an item out of `candidate`: confirming marks it discussed,
rejecting sends it back to `open` with a cooldown (`REJECT_COOLDOWN_CYCLES`)
during which the classifier may not flag it again. Re-opening a discussed
item makes it eligible again immediately.

### Live notes

The notes editor is the main panel of the live view (checklist and
suggestions open from the side rail): it holds sections and text blocks that the `notes`
cycle writes as the meeting goes on. You can add and rename sections, and add,
edit, move and delete blocks; notes are stored in their own tables
(`note_sections`, `note_blocks`), each with an `author` (`llm` or `user`). The
LLM only ever adds sections, appends blocks and edits or deletes **its own**
blocks. Any edit of yours turns a block into a user-owned one that the LLM no
longer touches, and every block you delete leaves a tombstone, so the LLM can
never write that line again (matching ignores punctuation, case and accents).
Editing a block's text also tombstones the old wording, so the LLM cannot add
back the line you rewrote. A renamed section remembers its previous titles, so
the LLM adds into it instead of recreating the old one. Every notes write, and
ending the session, holds one process-wide lock from the moment ownership is
re-checked until commit, so an edit made while an LLM call is in flight always
wins and nothing the LLM writes lands after the session ended.

### Session lifecycle

The checklist is optional: a session can be created with no items and still
gets transcript and notes. Closing the browser tab or losing the connection
**pauses** the session: the transcript and notes are saved and the session
stays open. The setup page lists these under **Riunioni in pausa**, and
**Riprendi** reconnects: the saved transcript is reloaded as history, kept
outside every LLM window so old speech isn't treated as new. A session ends
only through **Termina riunione** (`POST /api/sessions/{id}/end`), which stops
its runtime and closes the socket with code 4005; connecting to an
already-ended session is refused with 4005 too, and the live view then turns
read-only. In the live view, **Avvia** (enabled once the socket is open) and
**Interrompi** only control audio capture, and a lost connection shows
**Connessione persa** with a **Riconnetti** button.

### Personal wiki

When you press **Termina riunione**, Filo folds the meeting into a personal
wiki: a plain markdown folder (default `~/FiloWiki`, set with `WIKI_DIR`) that
you can open in [Obsidian](https://obsidian.md) as a vault. The folder is
created at startup, together with its own git repository and a `.gitignore`
that keeps Obsidian's UI state (`.obsidian/workspace*.json`) and `.trash/` out
of the history (written only if missing, so you can change it):

```
WIKI.md          the rules the model follows (edit them freely)
index.md         one line per page, rebuilt after every ingest
log.md           one line per ingested meeting
riunioni/        one file per meeting: notes + link to the transcript
trascrizioni/    the full transcript of each meeting
pagine/          topic pages (people, projects, themes) with a frontmatter
```

Pages, meetings and transcripts link to each other with `[[wikilinks]]`, and
the end-of-meeting summary offers links that open the files in Obsidian
(`obsidian://open?path=...`). The ingest never runs while a meeting is live,
only after `POST /api/sessions/{id}/end`, and only one runs at a time: ending
several meetings back to back queues them. It writes the meeting and
transcript files, asks the LLM which pages to create or update (at most
`WIKI_MAX_PAGES_PER_INGEST`), rewrites each page, then rebuilds `index.md` and
appends to `log.md`. The transcript is cut to `WIKI_TRANSCRIPT_MAX_CHARS`
(head and tail kept). The result is shown in the live view once the meeting
has ended and is stored in its own table (`wiki_runs`). `GET /api/wiki/runs`
lists every run's status (with review and failed page counts), which the home
uses for the wiki chips.

Every page ends up as one of: **nuova**, **aggiornata**, **da controllare**
(written, but some existing lines are gone from the new text: the removed
lines are listed so you can check them), **in conflitto** (you edited the file
while Filo was working on it: Filo's version is dropped, yours is kept),
**non riuscita** (the LLM answer was unusable) or **saltata** (empty content
or unsafe page name). A page name can never point outside `pagine/`.

**Git history.** Filo commits as `Filo <filo@localhost>`, whatever your git
config says: identity, hooks and commit signing are overridden, and it only
ever uses the repository inside the wiki folder, never a parent one. The
history reads like this:

- `Modifiche manuali`: your own edits, committed before Filo reads or
  rewrites the file in question (also while an ingest is running), so Filo's
  commits never contain your work.
- `Riunione: <titolo>`: the meeting and transcript files. Never undone.
- `Wiki: <titolo> — <pagina>`: one commit per page, made right after writing it.
- `Wiki: <titolo>`: closing commit with `index.md` and `log.md`.
- `Wiki: annullato <titolo>`: after an undo, the rebuilt `index.md` and the
  `log.md` line saying the update was undone.

Without git installed the wiki is still written, as files only, and undo is
not available.

**Undo and retry.** **Annulla aggiornamento** reverts the run's page commits
(`Wiki: <titolo> — <pagina>`), newest first, then rebuilds `index.md` and
logs the undo (`Wiki: annullato <titolo>`); your manual changes and the
meeting files stay. Any meeting can be undone, not only the last one, as long
as no later change touched the same pages: if a revert conflicts (a later
meeting or your own edit changed the same page), the partial reverts are
rolled back and the request fails with 409 and a message in Italian (git's
output goes to the server log). Retrying redoes a
failed or reverted run in full or, for a finished run, only its failed or
conflicting pages. Only one ingest or revert per session can be active: a
second request gets 409 (`aggiornamento già in corso`). A run left
unfinished by a server restart is marked failed at startup and can be
retried. Set `WIKI_ENABLED=false` to turn the whole feature off.

### Model servers

Both external calls go through small adapters
(`backend/app/adapters/{transcription,llm}.py`) that speak the OpenAI API, so
any OpenAI-compatible server works: LM Studio, Ollama, vLLM, OpenAI.
Defaults are Voxtral Mini 3B for transcription and gpt-oss-120b for the LLM.
On any HTTP failure the adapters log a warning and return nothing, so the
session keeps running.

Without a transcription server you can still use the **Chrome speech
recognition** source (microphone transcribed by the browser) or the demo.

---

## Configuration

Copy `backend/.env.example` to `backend/.env`; it has ready-made profiles for
LM Studio, Ollama and OpenAI.

| Variable                   | Default                    | Purpose                                                         |
|----------------------------|----------------------------|-----------------------------------------------------------------|
| `LLM_PROVIDER`             | `openai`                   | `openai` (any compatible server) or `mock` (no server)          |
| `LLM_API_URL`              | `http://localhost:8002/v1` | Chat-completions base URL, including `/v1`                      |
| `LLM_MODEL`                | `gpt-oss-120b`             | `model` sent to the LLM                                         |
| `LLM_API_KEY`              | *(empty)*                  | Optional bearer token                                           |
| `LLM_JSON_MODE`            | `json_object`              | `json_object` (vLLM, OpenAI), `json_schema` (LM Studio), `none` |
| `LLM_REASONING_EFFORT`     | *(empty)*                  | Sent as `reasoning_effort` when set (gpt-oss: low/medium/high)  |
| `LLM_TIMEOUT_S`            | `30`                       | LLM request timeout (raise it for local servers' cold start)    |
| `TRANSCRIPTION_API_URL`    | `http://localhost:8001/v1` | Transcription base URL, including `/v1`                         |
| `TRANSCRIPTION_MODEL`      | `voxtral-mini-3b`          | `model` sent to the transcription API                           |
| `TRANSCRIPTION_API_KEY`    | *(empty)*                  | Optional bearer token                                           |
| `CLASSIFIER_PERIOD_S`      | `12`                       | Seconds between classifier cycles                               |
| `CLASSIFIER_MIN_NEW_WORDS` | `20`                       | Skip a classifier cycle below this many new words               |
| `CLASSIFIER_WINDOW_S`      | `90`                       | Transcript window (seconds) the classifier sees                 |
| `REJECT_COOLDOWN_CYCLES`   | `2`                        | Classifier cycles a rejected candidate is ignored               |
| `CORRECTOR_PERIOD_S`       | `12`                       | Seconds between transcript-polish cycles                        |
| `CORRECTOR_WINDOW_CHARS`   | `800`                      | Characters of transcript tail the corrector rewrites            |
| `CORRECTOR_MIN_NEW_WORDS`  | `15`                       | Skip a corrector cycle below this many new words                |
| `EXTRACTOR_PERIOD_S`       | `30`                       | Seconds between topic-suggestion cycles                         |
| `EXTRACTOR_WINDOW_S`       | `120`                      | Transcript window (seconds) the extractor sees                  |
| `EXTRACTOR_MIN_NEW_WORDS`  | `40`                       | Skip an extractor cycle below this many new words               |
| `NOTES_PERIOD_S`           | `20`                       | Seconds between live-notes cycles                               |
| `NOTES_WINDOW_S`           | `120`                      | Transcript window (seconds) the notes writer sees               |
| `NOTES_MIN_NEW_WORDS`      | `30`                       | Skip a notes cycle below this many new words                    |
| `WIKI_ENABLED`             | `true`                     | Update the personal wiki when a meeting ends                    |
| `WIKI_DIR`                 | `~/FiloWiki`               | Wiki folder (created with its own git repository)               |
| `WIKI_MAX_PAGES_PER_INGEST`| `8`                        | Most pages the LLM may create or update per meeting             |
| `WIKI_LLM_TIMEOUT_S`       | `120`                      | LLM request timeout for wiki calls                              |
| `WIKI_TRANSCRIPT_MAX_CHARS`| `40000`                    | Transcript characters sent to the wiki prompts                  |
| `DEV_LOG_TO_WS`            | `true`                     | Stream internal events to the UI's dev log pane                 |
| `DATABASE_URL`             | `sqlite:///./filo.db`      | SQLAlchemy URL                                                  |
| `CORS_ORIGINS`             | `http://localhost:5173`    | Comma-separated allowed origins                                 |

Frontend: `VITE_BACKEND_ORIGIN` optionally overrides the backend origin; by
default Vite proxies `/api` and `/ws` to `127.0.0.1:8000` (change the port
with `FILO_BACKEND_PORT`).

---

## Development

```bash
cd backend
uv run pytest             # tests
uv run ruff check .       # lint
uv run ruff format .      # format
uv run mypy               # strict type-check

cd frontend
npm test                  # Vitest
npm run lint              # ESLint
npm run format            # Prettier
npm run build             # type-check + bundle
```

CI runs all of the above on every push and pull request.

The backend tests cover the classifier state machine, the manual item
transitions, tolerant parsing of LLM output, the transcript buffer, the
note ownership rules and notes store, the wiki helpers, git wrapper and ingest
pipeline (real git, inside a temporary folder), the session pause/resume
lifecycle, the runtime's audio queue and timer loops, the mock LLM, and the
REST and WebSocket endpoints against a throwaway SQLite database. They never call a
real model: external services are replaced by in-memory fakes.

### Project layout

```
backend/app/
  main.py                  FastAPI app, CORS, lifespan (DB init + seeds)
  api/sessions.py          REST: sessions (+ /end), templates, item actions, suggestions
  api/notes.py             REST: live-notes sections and blocks
  api/wiki.py              REST: wiki run list (GET /api/wiki/runs), status, retry, revert
  api/ws.py                WebSocket: audio / text in, live updates out
  adapters/                OpenAI-compatible transcription + chat clients,
                           deterministic mock LLM, provider factory
  core/                    settings, SQLAlchemy engine, logging
  models/, schemas/        ORM models and Pydantic DTOs (schemas/llm.py: LLM output)
  prompts/                 classifier, corrector, extractor and notes prompts
  services/
    topic_classifier.py    ClassifierRules: pure state machine over LLM output
    item_transitions.py    confirm / reject / toggle rules
    session_runtime.py     per-session audio queue, LLM cycles, broadcasts
    session_manager.py     single-active-session registry
    transcript_buffer.py   overlap-deduped transcript + sliding windows
    suggestions.py         in-memory pool of suggested topics
    note_rules.py          pure ownership rules for LLM note edits
    notes_store.py         notes DB access, ownership re-checked per write
    notes_lock.py          one lock serialising notes writes and session end
    checklist_store.py     DB helpers shared by API and runtime
    wiki_files.py          pure markdown helpers: index, frontmatter, removed lines
    wiki_git.py            isolated git wrapper (fixed identity, no hooks)
    wiki_setup.py          wiki folder skeleton + git init
    wiki_ingest.py         one ingest attempt: commits, pages, outcomes
    wiki_runner.py         scheduling, startup recovery, revert
  seeds/templates.py       default checklist templates

frontend/src/
  pages/                   PreSession (home), LiveSession (meeting screen)
  components/              Notes, SubtitleStrip, SideRail, Checklist, Suggestions, Transcript,
                           DevLog, WikiSummary, MeetingList, Waveform, SessionControls, icons
  hooks/                   audio capture, Chrome speech, demo script, WebSocket
  state/liveSession.ts     reducer for server-driven live state
  lib/                     REST client, WS event parsing, types, demo script,
                           subtitles, waveform, motion
```

---

## License

[MIT](LICENSE)
