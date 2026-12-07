"""SessionRuntime._periodic: the shared timer loop behind every LLM cycle."""

import asyncio

from app.services.session_runtime import SessionRuntime
from tests.fakes import FakeLLM, FakeTranscription, Outbox


def _runtime(session_id: str) -> SessionRuntime:
    return SessionRuntime(
        session_id=session_id,
        transcription=FakeTranscription(),
        llm=FakeLLM(),
        send=Outbox(),
    )


async def test_periodic_runs_cycle_repeatedly_and_survives_errors(
    session_id: str,
) -> None:
    runtime = _runtime(session_id)
    calls = 0

    async def cycle() -> None:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise RuntimeError("boom")

    task = asyncio.create_task(runtime._periodic("test", 0.01, cycle))
    await asyncio.sleep(0.1)
    runtime._stopped.set()
    await asyncio.wait_for(task, 1)

    assert calls >= 2


async def test_periodic_returns_promptly_when_stopped(session_id: str) -> None:
    runtime = _runtime(session_id)

    async def cycle() -> None:
        raise AssertionError("must not run after stop")

    task = asyncio.create_task(runtime._periodic("test", 60, cycle))
    runtime._stopped.set()

    await asyncio.wait_for(task, 1)
