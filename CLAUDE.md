# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

Filo is a **PoC** real-time meeting topic tracker. Browser captures meeting audio → FastAPI backend streams it to an OpenAI-compatible **Voxtral Mini 3B** endpoint (transcription) and **gpt-oss-120b** (topic classification against a user-defined checklist). **Italian-only, single-user, no auth, local-only.** See `README.md` for the full overview, env-var table, and project layout.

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
npm run lint     # ESLint (flat config, typescript-eslint + react-hooks)
npm run format   # Prettier
```

CI (`.github/workflows/ci.yml`) runs lint, format check, type-check and tests for both sides; `main` requires it green.

## Architecture — what's load-bearing

**Adapters are the single change point for external HTTP contracts.** Both Voxtral and gpt-oss are wrapped in small adapter classes at `backend/app/adapters/{transcription,llm}.py`. They speak the OpenAI request/response shapes — any OpenAI-compatible server works; adjust shapes here only. The rest of the code does not touch HTTP. On adapter failure, log a warning and return empty — the system stays up.

**ClassifierRules is the core business logic** (`backend/app/services/topic_classifier.py`). It's a pure function over the classifier's JSON output and current checklist state. The state machine:

- `open` → `candidate` when `CONF_CANDIDATE ≤ confidence < CONF_DISCUSS` (0.6 / 0.85 by default)
- `open` → `discussed` when `confidence ≥ CONF_DISCUSS`
- `candidate` → `discussed` **only by explicit user confirm** (no auto-promotion)
- `candidate` → `open` on user reject, with `REJECT_COOLDOWN_CYCLES` (default 2 ≈ 50s) during which the classifier must not re-flag the item
- `discussed` → `open` (un-discuss) is immediately re-eligible (no cooldown)
- Already-`discussed` items are never re-classified; malformed LLM output is a no-op

These invariants are covered by `tests/test_classifier_rules.py` — preserve them when editing.

**Per-session runtime is a singleton.** `session_manager.py` enforces one active session at a time. `session_runtime.py` owns the per-session asyncio classifier loop (period `CLASSIFIER_PERIOD_S`, default 25s), the `TranscriptBuffer` sliding window (`CLASSIFIER_WINDOW_S`, default 90s), and the WebSocket push of transcript + checklist deltas. The classifier skips a cycle if fewer than `CLASSIFIER_MIN_NEW_WORDS` arrived since the last run.

**Wire protocol.** The browser sends 3s WebM/Opus slices over the WebSocket at `/ws/...` as binary frames. With the "trascrizione di Chrome" source it instead sends JSON text frames `{"type": "transcript_text", "text": ...}` recognised by Chrome's Web Speech API, which bypass Voxtral and go straight into the `TranscriptBuffer`. The backend pushes two delta kinds back over the same socket: transcript deltas and checklist deltas. REST endpoints under `/api` cover session CRUD, templates, and manual item toggles (confirm/reject/un-discuss).

## Non-goals (do not propose unless asked)

No auth, no RAG/vector DB, no summarization, no diarization, no multi-language, no Docker/K8s. Tech stack is fixed: FastAPI + SQLAlchemy + SQLite, React + Vite + TS + Tailwind.

## Tests

The suite is small and intentional: `ClassifierRules` (state transitions, thresholds, cooldown decrement, malformed-output safety) and `TranscriptBuffer` (sliding window). The LLM/ASR adapters are **not** exercised — keep it that way; add adapter tests only with recorded fixtures, never live HTTP.
