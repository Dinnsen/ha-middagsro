"""Round 6, r6drift: a line waiting to go back on eTilbudsavis (``put_again: "etilbud"``,
round 5's fix: mealplan.in_etilbud keeps it out of every send to the shop's own list).

The state: the week is in eTilbudsavis, the household changes so one item is lowered,
Middagsro takes the row off and eTilbudsavis stops answering before it is put on again."""

# ruff: noqa: F811
from __future__ import annotations

from typing import Any

import pytest

from custom_components.middagsro import etilbud as et
from tests.sim import family as fs
from tests.sim.test_family import october, world  # noqa: F401
from tests.test_etilbud import site  # noqa: F401

from . import drift as z

START = [("gen", 728, 776), ("people", 788, 8), ("esend", 1, 1)]


async def _waiting(world: fs.World, hass_storage: Any) -> dict[str, Any]:
    world.household = fs.HOUSEHOLDS["family"]
    await world.reset()
    for action in START:
        await world.act(action)
    tap = z.Tap(world, hass_storage)
    tap.start(fail_first="site.async_add", until_end=True)
    got = await z.call(
        world, "settings", settings={**world.store.settings, "household": fs.HOUSEHOLDS["big"]}
    )
    tap.start()
    assert got["success"], got
    line = next(
        (x for x in world.store.latest_plan["shopping"] if x.get("put_again") == "etilbud"),
        None,
    )
    assert line is not None, "no line waits to go back on eTilbudsavis"
    return line


async def _send(world: fs.World) -> dict[str, Any]:
    got = await z.call(world, "send", plan_id=world.store.latest_plan["id"], part="all")
    await z.settle(world)
    return got


SHOPS = ["rema", "lidl"]  # a webshop's lowered line is not put on again (no such state)


async def _leave(world: fs.World, how: str) -> None:
    shared = et.etilbud_list(world.hass)
    if how == "logout":
        await shared.async_logout()
    else:
        await shared.async_remove_list()


@pytest.mark.parametrize("world", SHOPS, indirect=True)
@pytest.mark.parametrize("how", ["logout", "remove list"])
@pytest.mark.parametrize("cmd", ["sync", "clear day", "packs", "swap"])
async def test_etilbud_left_while_a_line_waits_then_any_change(
    world: fs.World, hass_storage: Any, how: str, cmd: str
) -> None:
    """The family stops using eTilbudsavis (logs out, or takes the list out of Middagsro)
    while a line waits to go back on it. From then on every change to the plan fails, and so
    does the 20-minute retry: needs.async_sync -> _async_put_again -> etilbud.async_again ->
    _async_sync reads ``self.data["list_id"]`` (etilbud.py:742), a KeyError nobody catches
    (async_again catches HomeAssistantError/RemaError only, etilbud.py:1010). The plan can't
    be changed until the line is given up, which never happens: the retry crashes before it
    counts (mealplan.py:2277)."""
    await _waiting(world, hass_storage)
    await _leave(world, how)
    name, msg = z.commands(world)[cmd]
    got = await z.call(world, name, **msg)
    assert got["success"], f"{cmd}: {got.get('error')}"
    await world.planner.async_retry_lists()  # must not raise


@pytest.mark.parametrize("world", SHOPS, indirect=True)
@pytest.mark.parametrize("waits", [True, False])
async def test_waiting_line_moved_to_another_shop(
    world: fs.World, hass_storage: Any, waits: bool
) -> None:
    """The family buys the waiting item in another shop ("Køb i en anden butik", chains/move).
    async_move_line unlists only lines with sent/sending/etilbud (chains.py:747), so
    ``put_again: "etilbud"`` stays; the next retry puts the item back on eTilbudsavis as
    well. TWICE: on Lister for the other shop and on the eTilbudsavis list. Control
    (``waits`` False): a line that is on eTilbudsavis is taken off it when moved."""
    if waits:
        line = await _waiting(world, hass_storage)
    else:
        world.household = fs.HOUSEHOLDS["family"]
        await world.reset()
        for action in START:
            await world.act(action)
        z.Tap(world, hass_storage).start()
        line = next(x for x in world.store.latest_plan["shopping"] if x.get("etilbud"))
    plan = world.store.latest_plan
    got = await z.call(
        world, "chains/move", plan_id=plan["id"], line_id=line["id"], dealer_id=world.away,
        price=8.0, heading=line["name"],
    )  # fmt: skip
    await world.planner.async_retry_lists()
    await z.settle(world)
    site = z.facts(world)["site"]
    name = line["name"].lower()
    print(got.get("error"), {k: line.get(k) for k in ("buy_at", "put_again", "etilbud")}, site)
    assert not (line.get("buy_at") and name in site), (
        f"{line['name']} is to be bought at {line['buy_at']} and is on eTilbudsavis: {site[name]}"
    )


@pytest.mark.parametrize("world", ["rema", "lidl", "bilka", "nemlig"], indirect=True)
@pytest.mark.parametrize("after", [False, True])
async def test_etilbud_send_failed_then_shop_send(
    world: fs.World, hass_storage: Any, after: bool
) -> None:
    """ "Send til eTilbudsavis" fails at its first write (``after``: the write got there and
    the answer was lost). The family gives up on eTilbudsavis this week and taps "Send" to
    the shop. Every line must end on exactly one list: on eTilbudsavis if it got there,
    else on the shop's own list. A pending ``etilbud`` mark that never got there keeps the
    line out of the shop's send (mealplan.in_etilbud, mealplan.py:856) and nothing retries
    it (waits_for_shop doesn't look at it, mealplan.py:886)."""
    world.household = fs.HOUSEHOLDS["family"]
    await world.reset()
    await world.act(("gen", 728, 776))
    tap = z.Tap(world, hass_storage)
    tap.start(fail_first="site.async_add", after=after)
    plan = world.store.latest_plan
    got = await z.call(world, "etilbud/send", plan_id=plan["id"])
    tap.start()
    print("etilbud send:", got.get("error"))
    await z.settle(world)
    sent = await _send(world)
    print("shop send:", sent.get("success"), sent.get("error"))
    await world.planner.async_retry_lists()
    await z.settle(world)
    facts = z.facts(world)
    nowhere = [
        x["name"] for x in world.store.latest_plan["shopping"]
        if not x.get("skipped") and not x.get("buy_at")
        and not x.get("sent") and not x.get("cart") and not x.get("listed")
        and not (x.get("etilbud") or {}).get("on")
    ]  # fmt: skip
    print("shop", facts["shop"], "site", facts["site"])
    assert not nowhere, f"on no list: {nowhere} " + str(
        [x.get("etilbud") for x in world.store.latest_plan["shopping"] if x["name"] in nowhere]
    )
