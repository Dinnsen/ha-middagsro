"""One lock per planner around everything that changes a plan or a list.

The rule, kept by every place that takes it:

1. A command the family taps (websocket.py, services, an automatic send) holds its
   planner's lock from its start to its answer, its own writes to a shop included: one
   change at a time, and nothing changes under it.
2. Work nobody waits for (the eTilbudsavis poll and its follow-up, the 20-minute retry)
   and the AI never wait for the internet while they hold it. They read first, outside,
   take the lock only to apply what they read, and apply it only if nothing they read
   was changed meanwhile; else they read again, or leave it to the next time.
3. Inside: the task that took the lock, and the tasks it awaits (also those it gathers).
   A timer, a debouncer or a background task started meanwhile is no part of it, even
   though it starts with a copy of the command's context: it waits like anyone else.
4. Order: the planners' locks by entry id, then the eTilbudsavis list's own.
"""

from __future__ import annotations

import asyncio
from contextvars import ContextVar
from types import TracebackType

# Per task: for each take, innermost last, whether it was the one that waited (True) or
# went straight through (False). Only what the task's own exits let go of.
_TAKES: ContextVar[tuple[bool, ...]] = ContextVar("middagsro_plan_lock_takes", default=())


def _awaits(holder: asyncio.Task[object], task: asyncio.Task[object]) -> bool:
    """Does ``holder`` wait for ``task``, itself or through the tasks it waits for?"""
    seen: set[int] = set()
    todo: list[object] = [holder]
    while todo:
        node = todo.pop()
        if node is task:
            return True
        if id(node) in seen:
            continue
        seen.add(id(node))
        if isinstance(node, asyncio.Task):
            # What a task waits for (CPython's own name, in C and in Python).
            todo.append(getattr(node, "_fut_waiter", None))
        else:
            todo.extend(getattr(node, "_children", ()))  # asyncio.gather's
    return False


class PlanLock:
    """One change of a family's plans and lists at a time (the rule above)."""

    def __init__(self) -> None:
        """Make the lock."""
        self._lock = asyncio.Lock()
        self._holder: asyncio.Task[object] | None = None

    def held_here(self) -> bool:
        """Is the lock held by the command this code runs in (rule 3)?"""
        task = asyncio.current_task()
        holder = self._holder
        return task is not None and holder is not None and _awaits(holder, task)

    def locked(self) -> bool:
        """Is any command holding the lock?"""
        return self._lock.locked()

    async def __aenter__(self) -> None:
        """Wait for the lock, unless this command holds it already."""
        if self.held_here():
            _TAKES.set((*_TAKES.get(), False))
            return
        await self._lock.acquire()
        self._holder = asyncio.current_task()
        _TAKES.set((*_TAKES.get(), True))

    async def __aexit__(
        self,
        kind: type[BaseException] | None,
        err: BaseException | None,
        trace: TracebackType | None,
    ) -> None:
        """Let the next command in, when this was the outermost take."""
        *rest, waited = _TAKES.get()
        _TAKES.set(tuple(rest))
        if waited:
            self._holder = None
            self._lock.release()
