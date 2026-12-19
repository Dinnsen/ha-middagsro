"""Round 5, r5drift: the household changes in Indstillinger while a shop fails, or the power
goes (ws_settings -> needs.async_sync on every plan not yet over), and then the family taps
"Send". The drift sweeps never had "settings" among their commands, and they end with a
sync, which hides a plan that did not follow: here the family sends, as they would."""

# ruff: noqa: F811
from __future__ import annotations

from typing import Any

import pytest

from tests import test_drift_sweeps as sweeps
from tests.sim import family as fs
from tests.sim.test_family import october, world  # noqa: F401
from tests.test_etilbud import site  # noqa: F401

from . import drift as z

# A family of 2+2 kids, "9 at the table" one day, the week sent (or in eTilbudsavis).
START = [("gen", 728, 776), ("people", 788, 8)]
STATES = {
    "draft": START,
    "sent": [*START, ("send", 342, 245)],
    "etilbud": [*START, ("esend", 1, 1)],
}
TO = {"two": fs.HOUSEHOLDS["two"], "big": fs.HOUSEHOLDS["big"]}


async def _at(world: fs.World, hass_storage: Any, state: str) -> z.Tap:
    world.household = fs.HOUSEHOLDS["family"]
    await world.reset()
    for action in STATES[state]:
        await world.act(action)
    return z.Tap(world, hass_storage)


def _people_day(world: fs.World) -> list[Any]:
    plan = world.store.latest_plan
    return [
        (d["date"], [(i["name"], i["amount"]) for i in d["ingredients"]])
        for d in plan["days"]
        if d.get("people")
    ]


async def _change(world: fs.World, to: str) -> dict[str, Any]:
    return await z.call(world, "settings", settings={**world.store.settings, "household": TO[to]})


async def _send(world: fs.World) -> None:
    plan = world.store.latest_plan
    await z.call(world, "send", plan_id=plan["id"], part="all")
    await z.settle(world)


@pytest.mark.parametrize("to", list(TO))
@pytest.mark.parametrize("state", list(STATES))
async def test_household_fails_once_then_send(
    world: fs.World, hass_storage: Any, state: str, to: str
) -> None:
    """A shop fails once while the plans follow the new household; the family sees the
    answer, taps "Gem" again if it was an error, then "Send"; the 20-minute retry runs. What
    is on the lists is as without the fault, and the people day is for the new household."""
    tap = await _at(world, hass_storage, state)
    kept = tap.keep()
    tap.start()
    ok = await _change(world, to)
    calls = list(tap.names)
    await z.settle(world)
    await _send(world)
    want, want_day = z.facts(world), _people_day(world)
    assert ok["success"], ok
    bad = []
    for n in range(len(calls)):
        write = calls[n].removeprefix("site.") in sweeps.WRITES
        for mode in ["fails", "gone", *(["done", "done+gone"] if write else [])]:
            await tap.back(kept)
            tap.start(fail_at=n, after=mode.startswith("done"), until_end=mode.endswith("gone"))
            got = await _change(world, to)
            tap.start()
            await z.settle(world)
            if not got["success"]:
                await _change(world, to)  # tapped again
                await z.settle(world)
            await _send(world)
            await world.planner.async_retry_lists()  # the 20-minute retry
            await z.settle(world)
            end = z.facts(world)
            where = f"{state} -> {to} | {calls[n]}#{n} {mode} | said {got.get('error')}"
            if diff := sweeps._diff(sweeps._shops(end), sweeps._shops(want)):
                bad.append(f"DIFF | {where} | (has, should) {diff}")
            if _people_day(world) != want_day:
                bad.append(f"DAY | {where} | {_people_day(world)} != {want_day}")
    print(calls)
    assert not bad, "\n".join(bad)


@pytest.mark.parametrize("to", list(TO))
@pytest.mark.parametrize("state", list(STATES))
async def test_household_power_cut_then_send(
    world: fs.World, hass_storage: Any, state: str, to: str
) -> None:
    """The power goes after any write while the plans follow the new household. After the
    restart Indstillinger shows the new household (it was saved first), so the family does
    not save it again: they tap "Send". What is sent must be for the new household."""
    tap = await _at(world, hass_storage, state)
    kept = tap.keep()
    shared = sweeps.et.etilbud_list(world.hass)
    bad = []
    with z.saves(tap):
        await world.store.async_save()
        await shared._store.async_save(shared.data)
        tap.start()
        tap.snaps = []
        ok = await _change(world, to)
        snaps, tap.snaps = tap.snaps, None
        assert ok["success"], ok
        await z.settle(world)
        await _send(world)
        want, want_day = z.facts(world), _people_day(world)
        for n, (what, snap) in enumerate(snaps):
            await tap.back(kept)
            await sweeps._restart(world, hass_storage, snap)
            z.Tap.__init__(tap, world, hass_storage)
            tap.start()
            await z.settle(world)
            if world.store.settings["household"] != TO[to]:
                await _change(world, to)  # not saved: the family saves again
                await z.settle(world)
            await _send(world)
            end = z.facts(world)
            where = f"{state} -> {to} | after {what} ({n + 1} of {len(snaps)})"
            if diff := sweeps._diff(sweeps._shops(end), sweeps._shops(want)):
                bad.append(f"DIFF | {where} | (has, should) {diff}")
            if _people_day(world) != want_day:
                bad.append(f"DAY | {where} | {_people_day(world)} != {want_day}")
    assert not bad, "\n".join(bad)


@pytest.mark.parametrize("world", ["rema", "lidl"], indirect=True)
async def test_etilbud_line_lowered_readd_lost_then_send(
    world: fs.World, hass_storage: Any
) -> None:
    """The week is in eTilbudsavis. The household grows a little smaller, so one item is
    lowered: Middagsro takes the row off eTilbudsavis and puts it on again with the new
    amount, but eTilbudsavis stops answering between the two. The line now looks unsent
    (``put_again: "etilbud"``, no ``etilbud``), and "Send" puts it on the shop's own list
    with the old amount; the 20-minute retry then lowers it there. The item has moved out of
    the family's eTilbudsavis list, which they shop from this week."""
    tap = await _at(world, hass_storage, "etilbud")
    on_site = dict(z.facts(world)["site"])
    tap.start(fail_first="site.async_add", until_end=True)
    ok = await _change(world, "big")
    tap.start()
    await z.settle(world)
    assert ok["success"], ok
    await _send(world)
    await world.planner.async_retry_lists()
    await z.settle(world)
    end = z.facts(world)
    print("before", on_site, "\nafter", end["site"], end["shop"])
    assert not end["shop"], (
        f"moved from eTilbudsavis to {world.planner.shop}'s own list: {end['shop']}"
    )
