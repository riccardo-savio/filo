# filo

Real-time meeting topic tracker (PoC). The browser captures meeting audio,
the backend transcribes it live with **Voxtral Mini 3B** and runs a
classifier on **gpt-oss-120b** that marks topics off a user-defined
checklist as they come up in conversation.

Italian-only, single-user, local-only. Not production-ready.

---

## Architecture

```
Browser (React + Vite + TS)
  ├─ MediaRecorder (WebM/Opus, 3s slices)
  └─ WebSocket ──▶ FastAPI backend
                    │
                    ├─ AudioIngest → VoxtralAdapter (transcription)
                    ├─ TranscriptBuffer (90s sliding window)
                    ├─ TopicClassifier (asyncio task, 25s period)
                    │     └─ GptOssAdapter (chat completions, JSON mode)
                    └─ WebSocket push: transcript deltas + checklist deltas
```

Checklist items move between three states:

| State       | Set by                                              |
|-------------|-----------------------------------------------------|
| `open`      | initial, or user un-discusses, or user rejects      |
| `candidate` | classifier at 0.6 ≤ confidence < 0.85               |
| `discussed` | classifier at confidence ≥ 0.85, or user confirms   |

Rejected candidates return to `open` with a 2-cycle cooldown (~50s) before
the classifier is allowed to flag them again.

Both external services are wrapped in small adapter classes
(`backend/app/adapters/{transcription,llm}.py`): they speak the OpenAI
request/response shapes, so any OpenAI-compatible server works and the HTTP
contract can be adapted in one place.

---

## Prerequisites

- Python 3.11+
- Node 20+ with npm
- A browser with `MediaRecorder` + `getUserMedia` (Chrome/Edge/Firefox).
  Sharing a tab's audio additionally requires `getDisplayMedia`.
- Running Voxtral Mini 3B and gpt-oss-120b services exposing OpenAI-compatible
  endpoints (configurable via env vars — see below). For quick UI testing
  without them, the adapters log warnings and return empty strings on HTTP
  failures, so the rest of the system stays up.

---

## Setup

### Backend

```bash
cd backend
uv sync --extra dev       # or: python3.11 -m venv .venv && pip install -e ".[dev]"
cp .env.example .env      # edit as needed
```

### Frontend

```bash
cd frontend
npm install
cp .env.example .env      # usually not needed — Vite proxies /api and /ws
```

---

## Run

In two terminals:

```bash
# terminal 1
cd backend
uv run uvicorn app.main:app --reload --port 8000
```

```bash
# terminal 2
cd frontend
npm run dev    # serves at http://localhost:5173
```

Open <http://localhost:5173>. Pick the seeded "Prima call commerciale"
template (or start from scratch), click **Avvia**, grant mic permission,
and start speaking Italian — transcript and checklist updates appear live.

---

## Tests and checks

```bash
cd backend
uv run pytest             # tests
uv run ruff check .       # lint
uv run ruff format .      # format
uv run mypy               # strict type-check

cd frontend
npm run lint              # ESLint
npm run format            # Prettier
npm run build             # type-check + bundle
```

CI runs all of the above on every push and pull request.

The suite focuses on `ClassifierRules`: confidence thresholds, cooldown
decrement, already-covered items never re-flagged, malformed LLM output is
a no-op. The LLM adapter is not hit.

---

## Configuration

### Backend — `backend/.env`

| Variable                     | Default                      | Purpose                                                  |
|------------------------------|------------------------------|----------------------------------------------------------|
| `TRANSCRIPTION_API_URL`      | `http://localhost:8001`      | Base URL of the Voxtral-compatible endpoint              |
| `TRANSCRIPTION_MODEL`        | `voxtral-mini-3b`            | `model` field sent to the transcription API              |
| `TRANSCRIPTION_API_KEY`      | *(empty)*                    | Optional bearer token                                    |
| `LLM_API_URL`                | `http://localhost:8002`      | Base URL of the gpt-oss chat-completions endpoint        |
| `LLM_MODEL`                  | `gpt-oss-120b`               | `model` field sent to the LLM                            |
| `LLM_API_KEY`                | *(empty)*                    | Optional bearer token                                    |
| `CLASSIFIER_PERIOD_S`        | `25`                         | Seconds between classifier runs                          |
| `CLASSIFIER_MIN_NEW_WORDS`   | `50`                         | Skip a cycle if fewer new words arrived since last run   |
| `CLASSIFIER_WINDOW_S`        | `90`                         | Transcript window length (seconds) sent to the LLM       |
| `CONF_DISCUSS`               | `0.85`                       | ≥ this → auto-mark `discussed`                           |
| `CONF_CANDIDATE`             | `0.6`                        | ≥ this (but < `CONF_DISCUSS`) → mark `candidate`         |
| `REJECT_COOLDOWN_CYCLES`     | `2`                          | Cycles a rejected item is excluded from classification   |
| `DATABASE_URL`               | `sqlite:///./filo.db`        | SQLAlchemy URL                                           |
| `CORS_ORIGINS`               | `http://localhost:5173`      | Comma-separated allowed origins                          |

### Frontend — `frontend/.env`

| Variable               | Purpose                                                        |
|------------------------|----------------------------------------------------------------|
| `VITE_BACKEND_ORIGIN`  | Optional override for the backend origin (rare in dev)         |

---

## Project layout

```
backend/
  app/
    main.py                # FastAPI entry + CORS + lifespan
    api/
      sessions.py          # REST: sessions, templates, manual item toggles
      ws.py                # WebSocket: audio frames in, deltas out
    core/
      config.py            # pydantic-settings
      db.py                # SQLAlchemy engine + SessionLocal + init
      logging.py           # structured logging config
    models/                # ORM models: Session, ChecklistItem, Template
    schemas/               # Pydantic DTOs
    services/
      transcript_buffer.py # sliding-window transcript store
      topic_classifier.py  # pure ClassifierRules (unit-tested here)
      session_runtime.py   # per-session runtime + classifier loop
      session_manager.py   # single-active-session singleton
    adapters/
      transcription.py     # VoxtralAdapter (swap here for real contract)
      llm.py               # GptOssAdapter (swap here for real contract)
    prompts/
      classifier.py        # SYSTEM_PROMPT + FEW_SHOT_EXAMPLES + build_messages
    seeds/
      templates.py         # "Prima call commerciale"
  tests/
    test_classifier_rules.py

frontend/
  src/
    components/{Checklist,Transcript,SessionControls,TemplatePicker}.tsx
    hooks/{useAudioCapture,useSessionSocket}.ts
    pages/{PreSession,LiveSession}.tsx
    lib/{api,types}.ts
    App.tsx
    main.tsx
```

---

## Known fill-in-later

- The exact shape of the Voxtral and gpt-oss HTTP requests. All HTTP is
  localized inside the two adapter files above — swapping in a real contract
  does not ripple through the rest of the code.
- Few-shot examples in `backend/app/prompts/classifier.py` are a first draft
  and will benefit from iteration against real meeting recordings.
