"""
Module-level singleton tracking the currently active session runtime.

Single-user PoC: only one session may be live at a time. A second WS
connection is refused while one is active. The manager also exposes the
live runtime to REST handlers (so that manual toggles emit a checklist
broadcast immediately).
"""

from __future__ import annotations

import asyncio
import logging

from app.services.session_runtime import SessionRuntime

log = logging.getLogger(__name__)


class _Manager:
    def __init__(self) -> None:
        self._runtime: SessionRuntime | None = None
        self._lock = asyncio.Lock()

    async def attach(self, runtime: SessionRuntime) -> bool:
        async with self._lock:
            if self._runtime is not None:
                return False
            self._runtime = runtime
            return True

    async def detach(self, runtime: SessionRuntime) -> None:
        async with self._lock:
            if self._runtime is runtime:
                self._runtime = None

    async def stop_session(self, session_id: str) -> None:
        """Stop and detach the live runtime for ``session_id``, if any."""
        runtime = self.current_for(session_id)
        if runtime is not None:
            await runtime.stop()
            await self.detach(runtime)

    def current(self) -> SessionRuntime | None:
        return self._runtime

    def current_for(self, session_id: str) -> SessionRuntime | None:
        if self._runtime is not None and self._runtime.session_id == session_id:
            return self._runtime
        return None


manager = _Manager()
