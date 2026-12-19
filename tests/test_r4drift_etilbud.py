"""Round 4, r4drift: eTilbudsavis' bin / Tøm / logout, then commands and Fortryd."""

# ruff: noqa: F811
from __future__ import annotations

from typing import Any

import pytest

from tests.sim.test_family import october, world  # noqa: F401
from tests.test_drift_findings import Case, case  # noqa: F401
from tests.test_etilbud import site  # noqa: F401


def _line(c: Case) -> dict[str, Any]:
    plan = c.w.store.latest_plan
    return next(
        x for x in plan["shopping"] if x.get("etilbud") and x.get("for") and not x.get("must_have")
    )


def _by_id(c: Case, lid: str) -> dict[str, Any] | None:
    return next((x for x in c.w.store.latest_plan["shopping"] if x["id"] == lid), None)


async def _undo(c: Case) -> Any:
    ch = c.w.planner.last_change
    assert ch is not None
    return await c.do(("plan/undo", {"plan_id": ch.plan_id, "token": ch.token}))


@pytest.mark.parametrize("world", ["rema", "nemlig"], indirect=True)
@pytest.mark.parametrize("way", ["bin", "empty", "logout"])
async def test_bin_delete_undo_send_delete(case: Case, way: str) -> None:
    """The family bins an item in eTilbudsavis (theirs now). They delete its line, Fortryd,
    then send the week to the shop: Middagsro puts it on the shop's list. Then they delete
    the line again: Middagsro's own item must come off the shop's list."""
    w = case.w
    await case.at("etilbud")
    plan = w.store.latest_plan
    line = _line(case)
    lid = line["id"]
    if way == "bin":
        a = await case.do(("etilbud/item", {"client_id": line["etilbud"]["id"], "delete": True}))
    elif way == "empty":
        a = await case.do(("list/empty", {}))
    else:
        a = await case.do(("etilbud/logout", {}))
    assert a["success"], a
    assert w.rema.amounts() == {}, "nothing on the shop's list yet"
    a = await case.do(("plan/line", {"plan_id": plan["id"], "line_id": lid, "delete": True}))
    assert a["success"], a
    a = await _undo(case)
    assert a["success"], a
    back = _by_id(case, lid)
    assert back is not None
    print("after undo", {k: back.get(k) for k in ("sent", "etilbud", "etilbud_left", "packages")})
    a = await case.do(("send", {"plan_id": plan["id"], "part": "all"}))
    assert a["success"], a
    on = dict(w.rema.amounts())
    back = _by_id(case, lid)
    print("after send", on, {k: back.get(k) for k in ("sent", "etilbud", "etilbud_left")})
    a = await case.do(("plan/line", {"plan_id": plan["id"], "line_id": lid, "delete": True}))
    assert a["success"], a
    left = dict(w.rema.amounts())
    said = {k: v for k, v in on.items() if k not in left or left[k] != v}
    assert said, (
        f"Middagsro sent {back['name']} to the shop, then its line went: still there {left} (was {on})"
    )
