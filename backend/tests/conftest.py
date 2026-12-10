"""Shared fixtures.

The database URL must be set before any ``app`` module is imported, because
``app.core.config.settings`` and the SQLAlchemy engine are created at import
time. Each test gets fresh tables in a throwaway SQLite file.
"""

import os
import tempfile
import uuid
from collections.abc import Callable, Iterator
from pathlib import Path

_TMP_DIR = Path(tempfile.mkdtemp(prefix="filo-tests-"))
os.environ["DATABASE_URL"] = f"sqlite:///{_TMP_DIR / 'test.db'}"
os.environ["DEV_LOG_TO_WS"] = "false"
os.environ["WIKI_ENABLED"] = "false"
os.environ["WIKI_DIR"] = str(_TMP_DIR / "wiki")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app.core.config import settings  # noqa: E402
from app.core.db import Base, SessionLocal, engine, init_db  # noqa: E402
from app.main import app  # noqa: E402
from app.models.checklist_item import ChecklistItem  # noqa: E402
from app.models.session import Session as SessionModel  # noqa: E402


@pytest.fixture(autouse=True)
def db_reset() -> Iterator[None]:
    init_db()
    yield
    Base.metadata.drop_all(bind=engine)


@pytest.fixture
def db() -> Iterator[Session]:
    with SessionLocal() as session:
        yield session


@pytest.fixture
def client() -> Iterator[TestClient]:
    with TestClient(app) as c:
        yield c


@pytest.fixture
def session_with_items(db: Session) -> Callable[[int], str]:
    """Factory: create a session with ``n`` items at orders ``0..n-1``."""

    def create(n: int) -> str:
        session_id = str(uuid.uuid4())
        db.add(SessionModel(id=session_id, title="Test session"))
        for idx in range(n):
            db.add(
                ChecklistItem(
                    id=str(uuid.uuid4()),
                    session_id=session_id,
                    title=f"Item {idx}",
                    order=idx,
                )
            )
        db.commit()
        return session_id

    return create


@pytest.fixture
def session_id(session_with_items: Callable[[int], str]) -> str:
    """An empty session row."""
    return session_with_items(0)


@pytest.fixture
def wiki_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """An isolated wiki folder with the wiki enabled."""
    root = tmp_path / "wiki"
    monkeypatch.setattr(settings, "wiki_dir", str(root))
    monkeypatch.setattr(settings, "wiki_enabled", True)
    return root
