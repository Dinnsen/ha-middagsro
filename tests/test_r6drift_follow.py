"""Round 6, r6drift: the household follow mark (storage.async_set_settings -> plan["follow"],
MealPlanner.async_follow) after round 5's fix.

The mark is saved with the household. If the power goes before the plans followed (the
window round 5 closed), the mark is acted on at start (90 s), in the 20-minute retry and
before a send. These tests put the store in exactly that state: the settings saved by
``async_set_settings`` (mark and all), the follow not run."""

# ruff: noqa: F811
from __future__ import annotations

from typing import Any

import pytest

from tests.sim import family as fs
from tests.sim.test_family import october, world  # noqa: F401
from tests.test_etilbud import site  # noqa: F401

from . import drift as z

START = [("gen", 728, 776), ("people", 788, 8)]
STATES = {"sent": [*START, ("send", 342, 245)], "etilbud": [*START, ("esend", 1, 1)]}


async def _at(world: fs.World, hass_storage: Any, state: str) -> z.Tap:
    world.household = fs.HOUSEHOLDS["family"]
    await world.reset()
    for action in STATES[state]:
        await world.act(action)
    tap = z.Tap(world, hass_storage)
    tap.start()
    return tap


async def _saved_not_followed(world: fs.World, to: str) -> None:
    """Indstillinger saved a new household; the power went before the plans followed."""
    await world.store.async_set_settings({**world.store.settings, "household": fs.HOUSEHOLDS[to]})
    assert all(p.get("follow") for p in world.store.plans), "the mark is saved"


@pytest.mark.parametrize("state", list(STATES))
@pytest.mark.parametrize("household", [True, False])
async def test_follow_mark_stuck_when_the_shop_never_answers(
    world: fs.World, hass_storage: Any, state: str, household: bool
) -> None:
    """The household is saved while the shop doesn't answer (e.g. a REMA login that ran
    out), and one sent line couldn't be lowered (``stuck``). After a day the retry gives up
    and names that line for the family (``list_gave_up``, shown in Lister: "Se efter").
    needs.give_up_waiting leaves ``follow``, so the plan keeps waiting, the count starts
    over, and a day later it gives up again with no names: the panel's "Se efter <line>"
    is wiped while the line is still wrong on the shop's list. Control (``household``
    False): no household change, the names stay."""
    tap = await _at(world, hass_storage, state)
    plan = world.store.latest_plan
    line = next(x for x in plan["shopping"] if x.get("sent"))
    line["stuck"] = True
    if household:
        await _saved_not_followed(world, "big")
    tap.start(fail_at=0, until_end=True)
    names = []
    for _ in range(2):  # two days of 20-minute rounds
        for _ in range(72):
            await world.planner.async_retry_lists()
        names.append(list((plan.get("list_gave_up") or {}).get("names") or []))
    print(plan.get("follow"), names)
    assert names[0] == [line["name"]], names
    assert names[1] == names[0], (
        f"the second day wiped what to look for: {names}; follow={plan.get('follow')}"
    )
