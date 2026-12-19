"""One lock per planner around everything that changes a plan or a list."""

from __future__ import annotations

import asyncio
from contextvars import ContextVar
from types import TracebackType


class PlanLock:
    """One change of a family's plans and lists at a time.

    Taken where a command starts (websocket.py, services, the nightly jobs). The code
    under it may take it again (the same command, also in tasks it starts while it
    holds it): that goes straight through, so no inner place can wait for its outer one.
    """

    def __init__(self) -> None:
        """Make the lock."""
        self._lock = asyncio.Lock()
        self._owner: object | None = None
        # Per task (and copied into the tasks it starts): what this task took, innermost last.
        self._mine: ContextVar[tuple[object | None, ...]] = ContextVar(
            f"middagsro_plan_lock_{id(self)}", default=()
        )

    def held_here(self) -> bool:
        """Is the lock held by the command this code runs in?"""
        return self._owner is not None and self._owner in self._mine.get()

    def locked(self) -> bool:
        """Is any command holding the lock?"""
        return self._lock.locked()

    async def __aenter__(self) -> None:
        """Wait for the lock, unless this command holds it already."""
        if self.held_here():
            self._mine.set((*self._mine.get(), None))
            return
        await self._lock.acquire()
        owner = object()
        self._owner = owner
        self._mine.set((*self._mine.get(), owner))

    async def __aexit__(
        self,
        kind: type[BaseException] | None,
        err: BaseException | None,
        trace: TracebackType | None,
    ) -> None:
        """Let the next command in, when this was the outermost take."""
        *rest, last = self._mine.get()
        self._mine.set(tuple(rest))
        if last is not None:
            self._owner = None
            self._lock.release()
