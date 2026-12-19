"""Round 6, r6drift, the fixes: every way of taking a line sent by 3.1 off the list finds it,
also when the start couldn't name it; a failed or given-up eTilbudsavis keeps nothing off
every list; a line has one owner (its shop or eTilbudsavis); a plan that gives up waiting
also gives up following the household, and keeps what the family should look for."""

# ruff: noqa: F811
from __future__ import annotations

from typing import Any

import pytest

from custom_components.middagsro import needs
from tests.sim import family as fs
from tests.sim.test_family import october, world  # noqa: F401
from tests.test_etilbud import site  # noqa: F401

from . import drift as z

# Every way the family takes a sent line off (or its dinner away) on its own.
ROUTES = ["delete", "have", "skip", "chain move", "clear day", "skip day", "swap"]


def _names_on_list(world: fs.World) -> dict[str, int]:
    return {k: v for k, v in world.rema.amounts().items() if not k.isdigit() and k != "kaffe"}


@pytest.mark.parametrize("world", ["lidl"], indirect=True)
@pytest.mark.parametrize("route", ROUTES)
async def test_31_line_unnamed_at_the_start_every_take_off_route(
    world: fs.World, hass_storage: Any, route: str
) -> None:
    """3.1 lines sent by name, the gluten allergy ticked, and the start couldn't read the
    list to name them (no ``sent_as``). The family's first tap takes the spaghetti off: the
    plain "spaghetti (580 g)" written there must go, whatever the route."""
    world.household = fs.HOUSEHOLDS["family"]
    await world.reset()
    await world.act(("gen", 866, 874))
    z.Tap(world, hass_storage).start()
    plan = world.store.latest_plan
    await z.call(world, "send", plan_id=plan["id"], part="all")
    await z.settle(world)
    await z.call(world, "settings", settings={**world.store.settings, "allergies": ["gluten"]})
    await z.settle(world)
    for line in plan["shopping"]:
        line.pop("sent_as", None)
    line = next(x for x in plan["shopping"] if x["name"] == "Spaghetti" and x.get("sent"))
    assert line.get("free"), line
    before = _names_on_list(world)
    assert "spaghetti (580 g)" in before, before
    pid = plan["id"]
    day = next(d for d in plan["days"] if d["date"] == line["for"][0][0])
    other = next(n for n in fs.OWN if all(n.lower() not in d["dish"].lower() for d in plan["days"]))
    rid = next((r["id"] for r in world.store.recipes if r["name"] == other), None)
    msg = {
        "delete": ("plan/line", {"line_id": line["id"], "delete": True}),
        "have": ("plan/review", {"line_id": line["id"], "action": "have"}),
        "skip": ("plan/review", {"line_id": line["id"], "action": "skip"}),
        "chain move": ("chains/move", {"line_id": line["id"], "dealer_id": world.away,
                                       "price": 8.0, "heading": line["name"]}),
        "clear day": ("day/clear", {"date": day["date"]}),
        "skip day": ("day/clear", {"date": day["date"], "skip": True}),
        "swap": ("swap", {"date": day["date"], "option": {
            "dish": other, "type": "normal", "recipe_id": rid}}),
    }[route]  # fmt: skip
    got = await z.call(world, msg[0], plan_id=pid, **msg[1])
    # Moved to another shop: the question about the allergy comes after it left this list.
    assert got["success"] or (route == "chain move" and "allergi" in str(got)), got
    await z.settle(world)
    left = _names_on_list(world)
    assert "spaghetti (580 g)" not in left, f"{route}: still on the list: {left}"
    assert not any(k.startswith("spaghetti") for k in left), left


async def test_name_sent_names_several_plans_with_one_read() -> None:
    """Named at the start: one read of the list for every plan; what is the same with and
    without an allergy word needs no read at all."""
    reads = []

    class Shop:
        async def async_get_primary_list(self) -> Any:
            reads.append(1)

            class Found:
                def find(self, product_id: Any, name: str) -> Any:
                    return object() if name == "Spaghetti (580 g)" else None

            return Found()

    class Planner:
        client = Shop()
        _take_items = object()

    def plan(*lines: dict[str, Any]) -> dict[str, Any]:
        return {"shopping": list(lines)}

    spag = {"name": "Spaghetti", "amount": 580, "unit": "g", "free": ["glutenfri"], "sent": "x"}
    milk = {"name": "Mælk", "amount": 1, "unit": "l", "sent": "x"}
    plans = [plan(dict(spag)), plan(dict(spag), dict(milk))]
    lines = needs.every_line(plans)
    assert await needs.async_name_sent(Planner(), lines)  # type: ignore[arg-type]
    assert len(reads) == 1
    assert [x["sent_as"] for p in plans for x in p["shopping"]] == [
        "Spaghetti (580 g)", "Spaghetti (580 g)", "Mælk (1 l)",
    ]  # fmt: skip
    assert not await needs.async_name_sent(Planner(), lines)  # type: ignore[arg-type]
    assert len(reads) == 1
