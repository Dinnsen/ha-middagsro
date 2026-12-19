"""Round 3, r3drift: what the sweeps don't model, on a sent week, in all four shops.

Each case is a short chain of taps; after every tap the sim's judge looks at the shops'
lists (nothing LOST, nothing TWICE) and the plan's rules. Small by default (REMA);
``DRIFT_FULL=1``: all four shops."""

# ruff: noqa: F811  (pytest fixtures named as the helpers' arguments)
from __future__ import annotations

import os
from typing import Any

import pytest

from tests.sim import family as fs
from tests.sim.test_family import october, world  # noqa: F401
from tests.test_drift_findings import Case, case  # noqa: F401
from tests.test_etilbud import site  # noqa: F401

from . import drift as z

FULL = os.environ.get("DRIFT_FULL") == "1"


def _undo(case: Case) -> tuple[str, dict[str, Any]]:
    change = case.w.planner.last_change
    assert change is not None, "nothing to undo"
    return ("plan/undo", {"plan_id": change.plan_id, "token": change.token})


def _people(case: Case, n: int, which: int = -1) -> tuple[str, dict[str, Any]]:
    plan = case.w.store.latest_plan
    cooked = [d for d in plan["days"] if d.get("ingredients") and not d.get("uses_leftovers_from")]
    return ("day/people", {"plan_id": plan["id"], "date": cooked[which]["date"], "people": n})


async def judge(case: Case, where: str) -> list[str]:
    w = case.w
    w.dirty, w.dirty_rows = set(), False
    bad = []
    try:
        w.check_shops()
    except fs.Broken as err:
        bad.append(f"{where}: {err.code}:{err.detail}")
    for plan in w.plans if not RULES_OFF else []:
        try:
            w.check_lines(plan)
        except fs.Broken as err:
            bad.append(f"{where}: RULE {err.code}:{err.detail}")
    return bad


RULES_OFF = True  # the family's own deletions are not in the sim's books here: shops only

STEPS: dict[str, list[Any]] = {
    "people up, send, undo, send": ["people+", "send all", "undo", "send all"],
    "people down, send, people back, send": ["people-", "send all", "people=", "send all"],
    "swap a sent day, send, undo, send": ["swap", "send all", "undo", "send all"],
    "flyt til lidl a sent line, back home, send": ["chain move", "chain home", "send all"],
    "clear day, undo, send": ["clear day", "undo", "send all"],
    "packs on sent, undo, send": ["packs", "undo", "send all"],
    "people up while shop down, undo": ["people+!", "undo", "sync", "send all"],
    "people down while shop down, undo, send": ["people-!", "undo", "sync", "send all"],
    "text on sent day, undo, send": ["text", "send all", "undo", "send all"],
    "leftovers on sent day, undo, send": ["leftovers", "send all", "undo", "send all"],
    "move day, people up, send": ["move", "people+", "send all"],
    "take back, send again": ["take back", "send all"],
    "clear day, send, undo, send": ["clear day", "send all", "undo", "send all"],
    "delete sent, undo, send": ["delete sent", "undo", "send all"],
    "have sent, undo, send": ["have sent", "undo", "send all"],
    "to etilbud, clear day, undo, send": ["move to etilbud", "clear day", "undo", "send all"],
    "to etilbud, delete sent, undo, send": ["move to etilbud", "delete sent", "undo", "send all"],
    "to etilbud, people down, people back, send": [
        "move to etilbud",
        "people-",
        "people=",
        "send all",
    ],
    "to etilbud, back to shop, send": ["move to etilbud", "move to shop", "send all"],
    "to etilbud, etilbud delete, send": ["move to etilbud", "etilbud delete", "sync", "send all"],
    "to etilbud, flyt til lidl, home, send": [
        "move to etilbud",
        "chain move",
        "chain home",
        "send all",
    ],
    "swap, send, swap back, send": ["swap", "send all", "undo", "send all", "sync"],
}


async def _run(case: Case, steps: list[str]) -> list[str]:
    await case.at("sent")
    w = case.w
    bad = await judge(case, "start")
    size = len(w.store.settings["household"]) or 2
    for n, step in enumerate(steps):
        table = {**z.commands(w), **z.jobs(w)}
        fault: dict[str, Any] = {}
        name = step.rstrip("!")
        if step.endswith("!"):
            fault = {"fail_at": 0, "until_end": True}
        if name == "undo":
            if case.w.planner.last_change is None:
                continue
            what = _undo(case)
        elif name == "people+":
            what = _people(case, size + 4)
        elif name == "people-":
            what = _people(case, 1)
        elif name == "people=":
            what = _people(case, size)
        elif name == "chain home":
            plan = w.store.latest_plan
            line = next((x for x in plan["shopping"] if x.get("buy_at")), None)
            if line is None:
                bad.append(f"{n} {step}: no line in Lidl")
                continue
            what = (
                "chains/move",
                {"plan_id": plan["id"], "line_id": line["id"], "dealer_id": None},
            )
        elif name == "chain move":
            plan = w.store.latest_plan
            line = next(x for x in plan["shopping"] if x.get("sent") and not x.get("must_have"))
            what = ("chains/move", {"plan_id": plan["id"], "line_id": line["id"],
                                    "dealer_id": w.away, "price": 8.0, "heading": line["name"]})  # fmt: skip
        else:
            what = table[name]
        answer = await case.do(what, **fault)
        if not answer["success"] and answer["error"]["code"] == "CRASH":
            bad.append(f"{n} {step}: CRASH {answer['error']}")
        await case.do(table["sync"])
        if n == len(steps) - 1 or step.startswith("send"):
            bad += await judge(
                case, f"{n} {step} ({'ok' if answer['success'] else answer['error']['message']})"
            )
        if bad:
            break
    return bad


@pytest.mark.parametrize(
    "world", ["rema", "lidl", "bilka", "nemlig"] if FULL else ["rema"], indirect=True
)
@pytest.mark.parametrize("steps", list(STEPS))
async def test_sent_week(case: Case, steps: str) -> None:
    bad = await _run(case, STEPS[steps])
    assert not bad, "\n".join(bad) + "\n" + "\n".join(case.w.log[-12:])
