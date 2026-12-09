# filo

[![CI](https://github.com/riccardo-savio/filo/actions/workflows/ci.yml/badge.svg)](https://github.com/riccardo-savio/filo/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

**Keep a meeting on track without taking notes.** Filo listens to an Italian
meeting, transcribes it live, ticks topics off your checklist as they come
up and keeps a set of editable live notes, so you can see at a glance what's
still left to cover.

![Filo following a scripted sales call](docs/assets/demo.gif)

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

Open <http://localhost:5173>, pick the **Prima call commerciale** template,
click **Crea sessione**, choose **Demo (trascrizione simulata)** as the source
and press **Avvia**. A scripted sales call plays in; the checklist fills in on
its own, and items the classifier is unsure about wait for you to confirm.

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
                    └─ WebSocket push: transcript, checklist, suggestions, notes
```

A cycle is skipped when too few new words arrived since the last one, so a
quiet meeting costs nothing.

### Checklist states

![Live session: discussed items in green, candidates waiting for confirmation in amber](docs/assets/live-session.jpg)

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
suggestions sit beside it): it holds sections and text blocks that the `notes`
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
note ownership rules and notes store, the session pause/resume lifecycle, the
runtime's audio queue and timer loops, the mock LLM, and the REST and
WebSocket endpoints against a throwaway SQLite database. They never call a
real model: external services are replaced by in-memory fakes.

### Project layout

```
backend/app/
  main.py                  FastAPI app, CORS, lifespan (DB init + seeds)
  api/sessions.py          REST: sessions (+ /end), templates, item actions, suggestions
  api/notes.py             REST: live-notes sections and blocks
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
  seeds/templates.py       default checklist templates

frontend/src/
  pages/                   PreSession (setup), LiveSession (live view)
  components/              Checklist, Notes, Suggestions, Transcript, controls, dev log
  hooks/                   audio capture, Chrome speech, demo script, WebSocket
  state/liveSession.ts     reducer for server-driven live state
  lib/                     REST client, WS event parsing, types, demo script
```

---

## License

[MIT](LICENSE)
