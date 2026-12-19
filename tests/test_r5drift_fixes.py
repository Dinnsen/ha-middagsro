"""Round 5, r5drift, the fixes: lines sent before Middagsro kept the name they were written
with (``sent_as``) are found by the name the shop's list has, and an item that waits to go
back on eTilbudsavis is never put on the shop's own list."""

# ruff: noqa: F811
from __future__ import annotations

import pytest

from custom_components.middagsro import mealplan as mp
from custom_components.middagsro.safety import mark_line
from tests.sim import family as fs
from tests.sim.test_family import october, world  # noqa: F401
from tests.test_etilbud import site  # noqa: F401

from . import drift as z


def _names_on_list(world: fs.World) -> dict[str, int]:
    return {k: v for k, v in world.rema.amounts().items() if not k.isdigit() and k != "kaffe"}


@pytest.mark.parametrize("world", ["lidl"], indirect=True)
@pytest.mark.parametrize("when", ["before", "after"])
async def test_sent_before_sent_as_then_allergy_then_delete(world: fs.World, when: str) -> None:
    """3.1 data: sent by name, without ``sent_as``. The gluten allergy is told before or after
    the update; deleting the lines takes every one off the shop's list."""
    world.household = fs.HOUSEHOLDS["family"]
    await world.reset()
    await world.act(("gen", 866, 874))
    plan = world.store.latest_plan
    await z.call(world, "send", plan_id=plan["id"], part="all")
    await z.settle(world)
    assert _names_on_list(world)
    gluten = {**world.store.settings, "allergies": ["gluten"]}
    if when == "before":  # told under 3.1: the lines' words changed, the names didn't
        world.store.settings["allergies"] = ["gluten"]
        for line in plan["shopping"]:
            mark_line(line, gluten)
    for line in plan["shopping"]:
        line.pop("sent_as", None)
    if when == "after":
        await z.call(world, "settings", settings=gluten)
    await z.settle(world)
    assert any(line.get("free") for line in plan["shopping"] if line.get("sent"))
    for line in list(plan["shopping"]):
        if line.get("sent") and not line.get("must_have") and not line.get("added"):
            await z.call(world, "plan/line", plan_id=plan["id"], line_id=line["id"], delete=True)
    await z.settle(world)
    assert not _names_on_list(world)


def test_list_entry_keeps_the_name_it_was_sent_as() -> None:
    line = {"name": "Spaghetti", "amount": 580, "unit": "g", "free": ["glutenfri"]}
    assert mp.list_entry(line)["name"] == "Spaghetti (glutenfri) (580 g)"
    sent = {**line, "sent": "x", "sent_as": "Spaghetti (580 g)"}
    assert mp.list_entry(sent)["name"] == "Spaghetti (580 g)"
    # Off the list: written anew, with the word the family can't do without.
    assert mp.list_entry({**sent, "sent": None})["name"] == "Spaghetti (glutenfri) (580 g)"


def test_in_etilbud() -> None:
    assert mp.in_etilbud({"put_again": "etilbud"})
    assert mp.in_etilbud({"etilbud": {"id": "a"}})
    assert not mp.in_etilbud({"put_again": True})


def _people_day(plan: dict) -> list:
    return [
        [(i["name"], i["amount"]) for i in d["ingredients"]]
        for d in plan["days"]
        if d.get("people")
    ]


@pytest.mark.parametrize("world", ["rema", "lidl"], indirect=True)
async def test_household_mark_followed_by_the_retry(world: fs.World) -> None:
    """The power goes right after the household is saved: the plans' mark was saved with it,
    and the retry soon after the start makes them follow (no edit, no send needed)."""
    world.household = fs.HOUSEHOLDS["family"]
    await world.reset()
    for action in [("gen", 728, 776), ("people", 788, 8)]:
        await world.act(action)
    plan = world.store.latest_plan
    home = world.store.settings
    await z.call(world, "settings", settings={**home, "household": fs.HOUSEHOLDS["big"]})
    want = _people_day(plan)
    await z.call(world, "settings", settings={**home, "household": fs.HOUSEHOLDS["family"]})
    assert _people_day(plan) != want
    await world.store.async_set_settings({**home, "household": fs.HOUSEHOLDS["big"]})
    assert plan.get("follow")  # saved with the household; the power went before the rest
    await world.planner.async_retry_lists()
    assert not plan.get("follow")
    assert _people_day(plan) == want
