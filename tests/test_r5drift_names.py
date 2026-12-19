"""Round 5, r5drift: a line sent by its name, then the family tells an allergy with a
free-from word (gluten, lactose). The name Middagsro looks for on the shop's list is
``safety.sent_name`` of the settings *now* ("Spaghetti (glutenfri)"), not the name it sent
("Spaghetti"): what is taken off, lowered or counted is never found, and the old item stays
on the list to be bought."""

# ruff: noqa: F811
from __future__ import annotations

import pytest

from custom_components.middagsro import mealplan as mp
from tests.sim import family as fs
from tests.sim.test_family import october, world  # noqa: F401
from tests.test_etilbud import site  # noqa: F401

from . import drift as z


def _names_on_list(world: fs.World) -> dict[str, int]:
    return {k: v for k, v in world.rema.amounts().items() if not k.isdigit() and k != "kaffe"}


@pytest.mark.parametrize("world", ["lidl"], indirect=True)
@pytest.mark.parametrize("rule", ["gluten", "lactose", "control"])
async def test_sent_by_name_then_allergy_then_delete(world: fs.World, rule: str) -> None:
    """Send the week; tick an allergy in Indstillinger; delete every line from the plan.
    Nothing Middagsro sent may be left on the shop's list."""
    world.household = fs.HOUSEHOLDS["family"]
    await world.reset()
    plan = world.store.latest_plan
    await world.act(("gen", 866, 874))
    plan = world.store.latest_plan
    await z.call(world, "send", plan_id=plan["id"], part="all")
    await z.settle(world)
    sent = _names_on_list(world)
    assert sent, "nothing was sent by name (the test needs a name line)"
    if rule != "control":
        await z.call(world, "settings", settings={**world.store.settings, "allergies": [rule]})
    await z.settle(world)
    for line in list(plan["shopping"]):
        if line.get("sent") and not line.get("must_have") and not line.get("added"):
            await z.call(world, "plan/line", plan_id=plan["id"], line_id=line["id"], delete=True)
    await z.settle(world)
    left = _names_on_list(world)
    names = sorted(mp.list_entry(x)["name"] for x in plan["shopping"] if x.get("sent"))
    print("sent", sent, "left", left, "plan says", names)
    assert not left, f"deleted from the plan, still on {world.planner.shop}'s list: {left}"


@pytest.mark.parametrize("world", ["rema", "lidl"], indirect=True)
@pytest.mark.parametrize("rule", ["gluten", "lactose", "control"])
async def test_own_name_sent_then_allergy_then_removed(world: fs.World, rule: str) -> None:
    """The family's own line by name ("Spaghetti", "Piskefløde"), sent; then the allergy;
    then they take their line off the plan. It stays on the shop's list."""
    await world.reset()
    await world.act(("gen", 866, 874))
    plan = world.store.latest_plan
    name = {"gluten": "Spaghetti", "lactose": "Piskefløde", "control": "Spaghetti"}[rule]
    got = await z.call(world, "plan/add", plan_id=plan["id"], name=name, amount=1)
    assert got["success"], got
    line_id = got["result"]["id"]
    await z.call(world, "send", plan_id=plan["id"], line_id=line_id)
    await z.settle(world)
    assert name.lower() in _names_on_list(world), world.rema.amounts()
    if rule != "control":  # without the allergy it is taken off (the control passes)
        await z.call(world, "settings", settings={**world.store.settings, "allergies": [rule]})
    await z.call(world, "plan/remove", plan_id=plan["id"], line_id=line_id)
    await z.settle(world)
    left = _names_on_list(world)
    assert name.lower() not in left, f"taken off the plan, still on the list: {left}"


@pytest.mark.parametrize("world", ["lidl"], indirect=True)
async def test_sent_by_name_then_gluten_then_judge(world: fs.World) -> None:
    """The sim's judge, right after the allergy is ticked (seed 22 of test_zz_r5drift_random):
    the plan says it sent "Spaghetti (glutenfri) (800 g)", the list has "Spaghetti (800 g)"."""
    world.household = fs.HOUSEHOLDS["four adults"]
    await world.reset()
    for action in [("gen", 866, 874), ("send", 460, 689)]:
        await world.act(action)
    world.check()
    await world.call("settings", settings={**world.store.settings, "allergies": ["gluten"]})
    await world.hass.async_block_till_done()
    world.check()
