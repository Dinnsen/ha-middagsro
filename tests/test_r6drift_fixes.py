"""Round 6, r6drift, the fixes: every way of taking a line sent by 3.1 off the list finds it,
also when the start couldn't name it; a failed or given-up eTilbudsavis keeps nothing off
every list; a line has one owner (its shop or eTilbudsavis); a plan that gives up waiting
also gives up following the household, and keeps what the family should look for."""

# ruff: noqa: F811
from __future__ import annotations

from typing import Any

import pytest

from custom_components.middagsro import etilbud as et, mealplan as mp, needs
from custom_components.middagsro.store_selection import async_switch
from homeassistant.util import dt as dt_util
from tests.sim import family as fs
from tests.sim.test_family import october, world  # noqa: F401
from tests.test_etilbud import site  # noqa: F401

from . import drift as z
from .conftest import make_plan
from .test_store_selection import second_entry  # noqa: F401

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


def test_give_up_lets_go_of_follow_and_keeps_the_names_told() -> None:
    """A day without an answer: ``follow`` goes with the wait; a later day with nothing new
    to name leaves the names the family was told; one with more adds them."""
    plan: dict[str, Any] = {
        "follow": True,
        "shopping": [
            {"name": "Mælk", "stuck": True},
            {"name": "Ost", "etilbud": {"id": "x"}},  # on its way there, answer lost
            {"name": "Æg", "etilbud": {"id": "y", "on": True}},
        ],
    }
    assert needs.give_up_waiting(plan) == ["Mælk", "Ost"]
    assert "follow" not in plan and not mp.waits_for_shop(plan)
    assert "etilbud" not in plan["shopping"][1] and plan["shopping"][2]["etilbud"]["on"]
    assert needs.give_up_waiting(plan) == []
    assert plan["list_gave_up"]["names"] == ["Mælk", "Ost"]
    plan["shopping"][0]["put_again"] = True
    plan["shopping"].append({"name": "Smør", "taking": 0})
    needs.give_up_waiting(plan)
    assert plan["list_gave_up"]["names"] == ["Mælk", "Ost", "Smør"]


def test_on_its_way_to_etilbud_waits_for_the_retry() -> None:
    """Only an answer lost on the way there leaves a mark that isn't ``on``: the retry
    looks it up (waits_for_shop)."""
    assert mp.waits_for_shop({"shopping": [{"etilbud": {"id": "x"}}]})
    assert not mp.waits_for_shop({"shopping": [{"etilbud": {"id": "x", "on": True}}]})


@pytest.mark.parametrize("world", ["rema"], indirect=True)
async def test_etilbud_read_lost_then_shop_send_tells_it(
    world: fs.World, hass_storage: Any
) -> None:
    """The send to eTilbudsavis lost its answer and the list there can't be read back: the
    shop's "Send" doesn't say OK while those lines are nowhere known; once eTilbudsavis
    answers, what never got there is sent to the shop."""
    world.household = fs.HOUSEHOLDS["family"]
    await world.reset()
    await world.act(("gen", 728, 776))
    tap = z.Tap(world, hass_storage)
    tap.start(fail_first="site.async_add", until_end=True)
    plan = world.store.latest_plan
    got = await z.call(world, "etilbud/send", plan_id=plan["id"])
    assert not got["success"]
    assert any(mp.on_way_to_etilbud(x) for x in plan["shopping"])
    sent = await z.call(world, "send", plan_id=plan["id"], part="all")
    assert not sent["success"] and "eTilbudsavis" in str(sent), sent
    tap.start()
    sent = await z.call(world, "send", plan_id=plan["id"], part="all")
    assert sent["success"], sent
    assert not any(mp.on_way_to_etilbud(x) for x in plan["shopping"])
    assert all(
        x.get("sent") or x.get("skipped") or x.get("buy_at") or x.get("must_have")
        for x in plan["shopping"]
    ), [x["name"] for x in plan["shopping"] if not x.get("sent")]


@pytest.mark.parametrize("world", ["rema"], indirect=True)
@pytest.mark.parametrize("how", ["logout", "remove list"])
async def test_etilbud_gone_every_job_says_so(world: fs.World, how: str) -> None:
    """Without a login or a list, every job on eTilbudsavis answers with its own error (a
    HomeAssistantError the callers know), never a KeyError."""
    await world.reset()
    shared = et.etilbud_list(world.hass)
    await (shared.async_logout() if how == "logout" else shared.async_remove_list())
    for job in (
        shared.async_items(["x"]),
        shared.async_take(["x"]),
        shared.async_tick("x", True),
    ):
        with pytest.raises(et.EtilbudError):
            await job
    plan = world.store.latest_plan or {"shopping": []}
    assert await shared.async_again(world.planner, plan, {"id": "x", "name": "Mælk"})


async def test_switching_shop_with_another_household_marks_the_plans(
    hass: Any,
    init_integration: Any,
    second_entry: Any,
) -> None:
    """A shop switched to takes the family's household along (store_selection._FAMILY):
    its plans not over yet follow it, as when it is saved in Indstillinger."""
    store = second_entry.runtime_data.store
    start = dt_util.now().date().isoformat()
    store.plans.insert(0, make_plan("plan-next", start=start))
    init_integration.runtime_data.store.settings.update(
        household=[{"role": "adult"}, {"role": "child", "age": 2}]
    )
    await async_switch(hass, init_integration, second_entry, "new", False, None)
    assert store.get_plan("plan-next").get("follow")
