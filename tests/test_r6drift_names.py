"""Round 6, r6drift: ``sent_as`` (round 5's fix) for lines sent by 3.1, which never kept it.
needs._async_name_sent works the name out from the shop's list, at the start of a sync.
Taking a line off ("Slet", plan/line delete: planedit.py:912-914) runs async_unlist
*before* any sync, so a 3.1 line deleted before its plan was synced once is looked for by
today's name, "Spaghetti (glutenfri) (580 g)", which the list never had."""

# ruff: noqa: F811
from __future__ import annotations

import copy
from typing import Any

import pytest

from tests import test_drift_sweeps as sweeps
from tests.sim import family as fs
from tests.sim.test_family import october, world  # noqa: F401
from tests.test_etilbud import site  # noqa: F401

from . import drift as z


def _names_on_list(world: fs.World) -> dict[str, int]:
    return {k: v for k, v in world.rema.amounts().items() if not k.isdigit() and k != "kaffe"}


async def _upgraded(world: fs.World, hass_storage: Any, rule: str, old: bool) -> dict[str, Any]:
    """3.1.x: the week sent by name, then the allergy ticked; then the update to 3.2
    (``old``: the lines have no ``sent_as``, as 3.1 wrote them). Home Assistant starts."""
    # ``world.store`` follows the reload (tests/sim/family.py)
    world.household = fs.HOUSEHOLDS["family"]
    await world.reset()
    await world.act(("gen", 866, 874))
    tap = z.Tap(world, hass_storage)
    tap.start()
    plan = world.store.latest_plan
    await z.call(world, "send", plan_id=plan["id"], part="all")
    await z.settle(world)
    await z.call(world, "settings", settings={**world.store.settings, "allergies": [rule]})
    await z.settle(world)
    for line in plan["shopping"]:
        if old:
            line.pop("sent_as", None)
    await world.store.async_save()
    await z.settle(world)
    assert old == all("sent_as" not in x for x in plan["shopping"] if x.get("sent"))
    await sweeps._restart(world, hass_storage, (copy.deepcopy(hass_storage), tap.shops()))
    await z.settle(world)
    plan = world.store.get_plan(plan["id"])
    # fix-r6drift: named once at the start (needs.async_name_sent), before any sync
    named = [x for x in plan["shopping"] if x.get("sent") and not x.get("product")]
    assert all(x.get("sent_as") for x in named if not x.get("avis_item")), named
    return plan


@pytest.mark.parametrize("world", ["lidl"], indirect=True)
@pytest.mark.parametrize("rule", ["gluten", "lactose"])
@pytest.mark.parametrize("old", [True, False])
async def test_31_line_deleted_before_any_sync(
    world: fs.World, hass_storage: Any, rule: str, old: bool
) -> None:
    """After the update the family's first tap is "Slet" on sent lines. Nothing deleted may
    stay on the shop's list. Control (``old`` False): a 3.2 line with ``sent_as`` is taken
    off."""
    plan = await _upgraded(world, hass_storage, rule, old)
    sent = _names_on_list(world)
    victims = [
        x for x in plan["shopping"]
        if x.get("sent") and not x.get("must_have") and not x.get("added")
        and not x.get("product") and x.get("free")
    ]  # fmt: skip
    assert victims, "no line sent by name got a free-from word"
    for line in victims:
        await z.call(world, "plan/line", plan_id=plan["id"], line_id=line["id"], delete=True)
    await z.settle(world)
    left = _names_on_list(world)
    gone = {x["name"].lower() for x in victims}
    stays = {k: v for k, v in left.items() if any(k.startswith(n) for n in gone)}
    print("sent", sent, "left", left, "deleted", sorted(gone))
    assert not stays, f"deleted from the plan, still on {world.planner.shop}'s list: {stays}"


@pytest.mark.parametrize("world", ["lidl"], indirect=True)
@pytest.mark.parametrize("rule", ["gluten", "lactose"])
@pytest.mark.parametrize("old", [True, False])
async def test_31_line_have_before_any_sync(
    world: fs.World, hass_storage: Any, rule: str, old: bool
) -> None:
    """The same with "Har det" (plan/review have) on a sent line."""
    plan = await _upgraded(world, hass_storage, rule, old)
    victims = [
        x for x in plan["shopping"]
        if x.get("sent") and not x.get("must_have") and not x.get("added")
        and not x.get("product") and x.get("free")
    ]  # fmt: skip
    assert victims
    for line in victims:
        await z.call(world, "plan/review", plan_id=plan["id"], line_id=line["id"], action="have")
    await z.settle(world)
    left = _names_on_list(world)
    gone = {x["name"].lower() for x in victims}
    stays = {k: v for k, v in left.items() if any(k.startswith(n) for n in gone)}
    assert not stays, f"'Har det', still on {world.planner.shop}'s list: {stays}"


@pytest.mark.parametrize("world", ["rema"], indirect=True)
@pytest.mark.parametrize("rule", ["gluten", "lactose"])
@pytest.mark.parametrize("old", [True, False])
async def test_31_own_line_removed_before_any_sync(
    world: fs.World, hass_storage: Any, rule: str, old: bool
) -> None:
    """REMA: the family's own line by name ("Spaghetti"), sent by 3.1, the allergy ticked;
    after the update they take it off the plan (plan/remove). It stays in the REMA app."""
    await world.reset()
    await world.act(("gen", 866, 874))
    tap = z.Tap(world, hass_storage)
    tap.start()
    plan = world.store.latest_plan
    name = {"gluten": "Spaghetti", "lactose": "Piskefløde"}[rule]
    got = await z.call(world, "plan/add", plan_id=plan["id"], name=name, amount=1)
    line_id = got["result"]["id"]
    await z.call(world, "send", plan_id=plan["id"], line_id=line_id)
    await z.call(world, "settings", settings={**world.store.settings, "allergies": [rule]})
    await z.settle(world)
    if old:
        for line in plan["shopping"]:
            line.pop("sent_as", None)
    await world.store.async_save()
    await sweeps._restart(world, hass_storage, (copy.deepcopy(hass_storage), tap.shops()))
    await z.settle(world)
    assert name.lower() in _names_on_list(world), world.rema.amounts()
    await z.call(world, "plan/remove", plan_id=plan["id"], line_id=line_id)
    await z.settle(world)
    left = _names_on_list(world)
    assert name.lower() not in left, f"taken off the plan, still in the REMA app: {left}"
