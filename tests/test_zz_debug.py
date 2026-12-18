"""Temporary: why an update empties a day."""

from __future__ import annotations

from typing import Any

from custom_components.middagsro import make

from .test_bad_moments import made, updated  # noqa: F401

__all__ = ["made"]


async def test_zz_why(made: Any) -> None:
    planner = made.runtime_data.planner
    first = planner.store.latest_plan
    print("FIRST", [(d["date"], d["dish"], d.get("type")) for d in first["days"]], first["total"], first.get("checklist"))
    solve, build = make._Maker._async_solve, make._Maker._async_build

    async def s(self: Any, without: Any = None) -> Any:
        out = await solve(self, without)
        print("SOLVE budget", self.budget, "rests", self.rests, {d.isoformat(): (x.name, x.id, x.source) if x else None for d, x in out.items()})
        print("PICKS", self.answer.picks, [(x.id, x.name, x.source, x.basket, x.again, x.planned) for x in self.dishes])
        return out

    async def b(self: Any, chosen: Any) -> Any:
        plan = await build(self, chosen)
        print("BUILD total", plan["total"])
        return plan

    make._Maker._async_solve, make._Maker._async_build = s, b
    try:
        await updated(made, {"days": []})
    finally:
        make._Maker._async_solve, make._Maker._async_build = solve, build
    plan = planner.store.latest_plan
    print("AFTER", [(d["date"], d["dish"]) for d in plan["days"]], plan["total"], plan.get("checklist"), planner.status)
    raise AssertionError("debug")
