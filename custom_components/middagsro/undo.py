"""The way back after a change to a plan: "Fortryd" instead of "Er du sikker?".

What a command changed is remembered (the last one only, and not over a restart). Taking it
back changes just that: what was sent, bought or changed by others since stays as it is,
and the list is made to follow the days again (needs.py). An item that was taken off the
shop's list by the change comes back as one to send.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
import copy
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any
import uuid

from .errors import _invalid
from .kept_links import undo as undo_kept
from .needs import async_sync

if TYPE_CHECKING:
    from .mealplan import MealPlanner

# What a command can change besides the lines: the days, and what the family has said.
_WEEK = ("days", "skipped", "skipped_days", "taken_off", "home_said")
_IN_SHOP = ("sent", "etilbud", "cart", "stuck", "etilbud_left")
_GONE = object()


@dataclass
class Change:
    """One command's change of a plan."""

    plan_id: str
    token: str
    before: dict[str, Any]
    after: dict[str, Any]
    said: dict[str, dict[str, tuple[Any, Any]]]  # remembered choices: (before, after)


def _picture(plan: dict[str, Any]) -> dict[str, Any]:
    return copy.deepcopy({key: plan.get(key) for key in (*_WEEK, "shopping")})


@asynccontextmanager
async def undoable(planner: MealPlanner, plan_id: str) -> AsyncIterator[None]:
    """Remember what the command inside changes, so it can be taken back."""
    store = planner.store
    plan = store.get_plan(plan_id)
    if plan:
        # Marked first: the family's own products carry the allergies they knew then
        # (safety._know), so one brought back after a new allergy waits for their yes.
        store.mark(plan)
    before = _picture(plan) if plan else None
    books: dict[str, dict[str, Any]] = {"choices": store.choices, "approved": store.approved}
    then = {name: copy.deepcopy(book) for name, book in books.items()}
    yield
    plan = store.get_plan(plan_id)
    if before is None or plan is None or (after := _picture(plan)) == before:
        return
    planner.last_change = Change(
        plan_id,
        uuid.uuid4().hex[:12],
        before,
        after,
        {
            name: {
                key: (then[name].get(key, _GONE), copy.deepcopy(book.get(key, _GONE)))
                for key in {*then[name], *book}
                if then[name].get(key, _GONE) != book.get(key, _GONE)
            }
            for name, book in books.items()
        },
    )


async def async_undo(
    planner: MealPlanner, plan_id: str, token: str
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Take the last change back. Refused when the days have been changed again since.

    Returns the plan, and the recipes that kept the family's answer and no longer do."""
    change = planner.last_change
    plan = planner.store.get_plan(plan_id)
    if (
        change is None
        or plan is None
        or (change.plan_id, change.token) != (plan_id, token)
        or any(plan.get(key) != change.after[key] for key in ("days", "skipped"))
    ):
        raise _invalid("undo_gone")
    planner.last_change = None
    kept = {line["id"]: line.get("kept") for line in change.before["shopping"]}
    now = plan["shopping"]
    _week_back(plan, change)
    # Before the recipes are taken back: that changes the lines (``kept``), and a line
    # changed since the command is kept as it is now (another product stayed after Fortryd).
    plan["shopping"] = _lines_back(now, change)
    recipes: list[dict[str, Any]] = []
    for line in now:
        if line.get("kept") and line["id"] in kept and line["kept"] != kept[line["id"]]:
            recipes += line["kept"]
            undo_kept(planner.store, line)
    books: dict[str, dict[str, Any]] = {
        "choices": planner.store.choices,
        "approved": planner.store.approved,
    }
    for name, book in books.items():
        for key, (then, since) in change.said[name].items():
            if book.get(key, _GONE) != since:
                continue
            if then is _GONE:
                book.pop(key, None)
            else:
                book[key] = then
    await async_sync(planner, plan)
    await planner.store.async_save()
    await planner.async_mealie_sync(plan)
    planner._notify()
    return plan, recipes


def _week_back(plan: dict[str, Any], change: Change) -> None:
    entries = {d["date"]: d.get("mealie_entry") for d in plan["days"]}
    waiting = plan.get("skipped_entries") or []
    for key in _WEEK:
        if change.before[key] is None:
            plan.pop(key, None)
        else:
            plan[key] = copy.deepcopy(change.before[key])
    for day in plan["days"]:
        # Its place in Mealie's calendar is what it is now, not what it was.
        entry = day.pop("mealie_entry", None)
        now = entries.get(day["date"])
        if day["date"] not in entries and entry in waiting:
            waiting.remove(entry)
            now = entry
        if now:
            day["mealie_entry"] = now


def _lines_back(lines: list[dict[str, Any]], change: Change) -> list[dict[str, Any]]:
    """The lines as before, but for those that others have changed since the command, and
    for what is in the shop's list: that is as it is there now."""
    now = {line["id"]: line for line in lines}
    after = {line["id"]: line for line in change.after["shopping"]}
    out: list[dict[str, Any]] = []
    for old in copy.deepcopy(change.before["shopping"]):
        line = now.pop(old["id"], None)
        if line is None:
            if old["id"] in after:
                continue  # deleted by somebody since
            for key in _IN_SHOP:
                old.pop(key, None)
            out.append(old)
        elif line != after.get(old["id"]) or line.get("sent") or line.get("cart"):
            out.append(line)
        else:
            for key in _IN_SHOP:  # taken off the shop's list by the change
                if not line.get(key):
                    old.pop(key, None)
            out.append(old)
    return out + [
        line for line in now.values() if line != after.get(line["id"]) or line.get("sent")
    ]
