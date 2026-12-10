import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api import notes as notes_api
from app.api import sessions as sessions_api
from app.api import wiki as wiki_api
from app.api import ws as ws_api
from app.core.config import settings
from app.core.db import init_db
from app.core.logging import configure_logging
from app.seeds.templates import seed_default_templates
from app.services.session_manager import manager
from app.services.wiki_runner import recover_interrupted
from app.services.wiki_setup import ensure_wiki

log = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    configure_logging()
    init_db()
    seed_default_templates()
    if settings.wiki_enabled:
        try:
            await asyncio.to_thread(ensure_wiki, Path(settings.wiki_dir).expanduser())
        except Exception:
            log.exception("wiki setup failed")
        try:
            recovered = await asyncio.to_thread(recover_interrupted)
            if recovered:
                log.warning("marked %d interrupted wiki run(s) as failed", recovered)
        except Exception:
            log.exception("wiki run recovery failed")
    log.info("filo backend ready")
    yield
    # Pause (not end) any live session so its transcript is saved and the
    # singleton slot is freed even if the socket handler is cancelled.
    runtime = manager.current()
    if runtime is not None:
        try:
            await manager.stop_session(runtime.session_id)
        except Exception:
            log.exception("failed to pause the live session on shutdown")


app = FastAPI(title="filo", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(sessions_api.router, prefix="/api")
app.include_router(notes_api.router, prefix="/api")
app.include_router(wiki_api.router, prefix="/api")
app.include_router(ws_api.router)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}
