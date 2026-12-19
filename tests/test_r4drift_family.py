"""Round 4, r4drift: a day's people, then the household changes (fix-r3drift #2)."""

# ruff: noqa: F811
from __future__ import annotations

import pytest

from custom_components.middagsro.dishes import extra_eaters
from tests.sim import family as fs
from tests.sim.test_family import october, world  # noqa: F401
from tests.test_etilbud import site  # noqa: F401

CASES = {
    "41003 family: people, household": ("family", [("gen", 728, 776), ("people", 788, 41), ("guests", 338, 193)]),
    "41023 single: people, household": ("single", [("gen", 21, 978), ("people", 949, 140), ("guests", 23, 736)]),
    # 41147 (one person, the recipe again): 125 g salmon for 91 g is one fillet, not a fault.
}  # fmt: skip


@pytest.mark.parametrize("world", ["rema"], indirect=True)
@pytest.mark.parametrize("name", list(CASES))
async def test_people_then_household(world: fs.World, name: str) -> None:
    home, steps = CASES[name]
    world.household = fs.HOUSEHOLDS[home]
    err, _at = await fs.play(world, steps)
    if err is not None:
        plan = world.store.latest_plan
        for d in plan["days"]:
            if d.get("people") or d.get("uses_leftovers_from") or d.get("makes_leftovers"):
                print(d["date"], d["dish"], d.get("people"), d.get("makes_leftovers"),
                      d.get("uses_leftovers_from"), d.get("cooked_for"),
                      extra_eaters(d, world.store.settings),
                      [(i["name"], i["amount"]) for i in d["ingredients"]][:3])  # fmt: skip
        print(
            "household",
            len(world.store.settings["household"]),
            world.store.settings.get("portion_percent"),
        )
    assert err is None, f"{err}\n" + "\n".join(world.log)


@pytest.mark.parametrize("world", ["rema"], indirect=True)
@pytest.mark.parametrize("then", ["sync", "send"])
async def test_people_household_then(world: fs.World, then: str) -> None:
    """6 at the table on Wednesday (a family of 2+2), then the household is 2 adults: the
    6 are 6 adults now. After the next sync, or a send, the list is for 6."""
    world.household = fs.HOUSEHOLDS["family"]
    err, _at = await fs.play(world, [("gen", 728, 776), ("people", 788, 41)])
    assert err is None
    await world.call(
        "settings", settings={**world.store.settings, "household": fs.HOUSEHOLDS["two"]}
    )
    world.ai.portions = world.eats
    pid = world.store.latest_plan["id"]
    if then == "sync":
        await world.call("plan/sync", plan_id=pid)
    else:
        await world.call("send", plan_id=pid, part="all")
    day = next(d for d in world.store.latest_plan["days"] if d.get("people"))
    beef = next(i["amount"] for i in day["ingredients"] if "oksekød" in i["name"].lower())
    print(day["people"], extra_eaters(day, world.store.settings), beef, world.rema.amounts())
    assert beef == "750 g", f"{day['dish']} for {day['people']}: {beef}"
