"""Round 3, r3drift: families (fresh seeds, cut short by the sim's shrinker) that broke a rule.

A day's people is said once (``people``): after the household changes, that day is still
cooked for those the family said, the other days as they were written. Fortryd after choosing
another product brings the old product back. Small by default; ``DRIFT_FULL=1``: Nemlig too."""

from __future__ import annotations

import os
from typing import Any

import pytest

from custom_components.middagsro.storage import RemaPlanStore
from tests.sim import family as fs
from tests.sim.test_family import october, world  # noqa: F401
from tests.test_etilbud import site  # noqa: F401

FULL = os.environ.get("DRIFT_FULL") == "1"

CASES = {
    # 12 at the table, a new household, then the list follows.
    "people 12, household, sync": [("fixed", 792, 465), ("gen", 443, 118), ("people", 496, 227),
                                   ("guests", 991, 298), ("sync", 1, 1)],
    # The same, then a day skipped and Fortryd.
    "undo skip after people+household": [("fixed", 792, 465), ("gen", 443, 118), ("people", 496, 227),
                                         ("guests", 991, 298), ("skip", 91, 555), ("back", 60, 945)],
    # Fortryd after choosing another product for a line.
    "undo product": [("fixed", 200, 785), ("gen", 991, 77), ("product", 329, 811), ("back", 670, 813)],
}  # fmt: skip


@pytest.mark.parametrize("world", ["rema", "nemlig"] if FULL else ["rema"], indirect=True)
@pytest.mark.parametrize("name", list(CASES))
async def test_family(world: fs.World, name: str) -> None:  # noqa: F811
    world.household = fs.HOUSEHOLDS["baby"]
    err, _at = await fs.play(world, CASES[name])
    assert err is None, f"{err}\n" + "\n".join(world.log)


async def test_stored_guests_are_said_once(hass: Any, hass_storage: Any) -> None:
    """3.2's betas kept a day's guests next to its people: loading keeps only people."""
    day = {"date": "2026-10-19", "dish": "Lasagne", "people": 12, "guests": 9.0}
    plan = {"id": "p", "start_date": "2026-10-19", "end_date": "2026-10-19", "days": [day]}
    hass_storage["middagsro.e.mealplans"] = {
        "version": 1,
        "key": "middagsro.e.mealplans",
        "data": {"settings": {}, "plans": [plan]},
    }
    store = RemaPlanStore(hass, "e")
    await store.async_load()
    assert store.plans[0]["days"][0]["people"] == 12
    assert "guests" not in store.plans[0]["days"][0]
