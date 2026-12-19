"""Round 4, r4drift: longer Fortryd chains, Flyt til Lidl and back, eTilbudsavis' bin in
the middle, on a sent week. The sim's judge on the shops after each send and at the end."""

# ruff: noqa: F811
from __future__ import annotations

import pytest

from tests.sim.test_family import october, world  # noqa: F401
from tests.test_drift_findings import Case, case  # noqa: F401
from tests.test_etilbud import site  # noqa: F401
from tests.test_r3drift_seq import _run

STEPS = {
    "five undos": ["people+", "undo", "people-", "undo", "swap", "undo", "clear day", "undo",
                   "delete sent", "undo", "send all"],
    "five undos, send between": ["people+", "send all", "undo", "swap", "send all", "undo",
                                 "clear day", "send all", "undo", "have sent", "undo",
                                 "people-", "send all", "undo", "send all"],
    "lidl, undo, lidl, home, undo, send": ["chain move", "undo", "chain move", "chain home",
                                           "undo", "send all"],
    "lidl, send, home, send": ["chain move", "send all", "chain home", "send all"],
    "lidl, people+, home, people=, send": ["chain move", "people+", "chain home", "people=",
                                          "send all"],
    "lidl, clear day, undo, home, send": ["chain move", "clear day", "undo", "chain home",
                                          "send all"],
    "etilbud, bin, people+, people=, send": ["move to etilbud", "etilbud delete", "people+",
                                            "people=", "send all"],
    "etilbud, bin, undo, send": ["move to etilbud", "etilbud delete", "undo", "send all"],
    "etilbud, empty, clear day, undo, send": ["move to etilbud", "empty", "clear day", "undo",
                                             "send all"],
    "etilbud, people+, bin, undo, send": ["move to etilbud", "people+", "etilbud delete",
                                         "undo", "send all"],
    "etilbud, lidl, bin, home, send": ["move to etilbud", "chain move", "etilbud delete",
                                      "chain home", "send all"],
    "take back, undo, send": ["take back", "undo", "send all"],
    "swap, swap, undo, send, undo": ["swap", "send all", "swap", "undo", "send all"],
    "skip day, undo, skip day, send": ["skip day", "undo", "skip day", "send all", "undo",
                                      "send all"],
}  # fmt: skip


@pytest.mark.parametrize("world", ["rema", "nemlig", "lidl", "bilka"], indirect=True)
@pytest.mark.parametrize("steps", list(STEPS))
async def test_chain(case: Case, steps: str) -> None:
    bad = await _run(case, STEPS[steps])
    assert not bad, "\n".join(bad) + "\n" + "\n".join(case.w.log[-12:])
