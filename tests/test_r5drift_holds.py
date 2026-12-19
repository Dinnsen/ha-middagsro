"""Round 5, r5drift: the hold on a choice made before an allergy (safety.note_new_rules),
across a restart, a household change, the automatic send and a yes; and old yeses moved to
"<shop>|<product>" on load."""

# ruff: noqa: F811
from __future__ import annotations

import copy
from typing import Any

import pytest

from custom_components.middagsro.safety import product_key, shop_of
from tests import test_drift_sweeps as sweeps
from tests.sim import family as fs
from tests.sim.test_family import october, world  # noqa: F401
from tests.test_etilbud import site  # noqa: F401

from . import drift as z

CREAM = 1013


async def _held(world: fs.World, hass_storage: Any, how: str) -> tuple[dict[str, Any], str]:
    """A plan; the family's own cream on it (added, or a must-have); then milk allergy."""
    if how == "must":
        world.base_settings = {
            "must_haves": [{"name": "Piskefløde", "product_id": CREAM, "amount": 1}]
        }
    await world.reset()
    await world.act(("gen", 866, 874))
    plan = world.store.latest_plan
    if how == "added":
        got = await z.call(world, "plan/add", plan_id=plan["id"], product_id=CREAM, amount=3)
        line_id = got["result"]["id"]
    else:
        line_id = next(x["id"] for x in plan["shopping"] if x.get("must_have")
                       and (x.get("product") or {}).get("id") == CREAM)  # fmt: skip
    await z.call(world, "settings", settings={**world.store.settings, "allergies": ["milk"]})
    await z.settle(world)
    line = next(x for x in plan["shopping"] if x["id"] == line_id)
    assert line.get("unsafe"), line
    return plan, line_id


def _line(world: fs.World, line_id: str) -> dict[str, Any]:
    return next(x for x in world.store.latest_plan["shopping"] if x["id"] == line_id)


def _cream_sent(world: fs.World) -> int:
    return world.rema.amounts().get(str(CREAM), 0) + sum(
        v for k, v in world.rema.amounts().items() if "piskefløde" in k
    )


@pytest.mark.parametrize("world", ["rema", "bilka", "nemlig"], indirect=True)
@pytest.mark.parametrize("how", ["added", "must"])
async def test_hold_survives_restart_and_household(
    world: fs.World, hass_storage: Any, how: str
) -> None:
    _plan, line_id = await _held(world, hass_storage, how)
    before = _cream_sent(world)
    await world.store.async_save()
    tap = z.Tap(world, hass_storage)
    tap.start()
    await sweeps._restart(world, hass_storage, (copy.deepcopy(hass_storage), tap.shops()))
    assert _line(world, line_id).get("unsafe"), "the hold is gone after a restart"
    await z.call(
        world, "settings", settings={**world.store.settings, "household": fs.HOUSEHOLDS["two"]}
    )
    assert _line(world, line_id).get("unsafe"), "the hold is gone after a household change"
    pid = world.store.latest_plan["id"]
    refused = await z.call(world, "send", plan_id=pid, line_id=line_id)
    assert not refused["success"], refused
    await world.planner._async_send_due(pid, "main")
    await z.settle(world)
    assert _cream_sent(world) == before, f"{how} cream sent while it waits for a yes"
    # The yes: then it goes, once.
    line = _line(world, line_id)
    shown = {"for": product_key(line, shop_of(world.planner)), "why": list(line["unsafe"])}
    got = await z.call(world, "plan/review", plan_id=pid, line_id=line_id, action="keep",
                       shown=shown)  # fmt: skip
    assert got["success"], got
    assert not _line(world, line_id).get("unsafe")
    sent = await z.call(world, "send", plan_id=pid, line_id=line_id)
    assert sent["success"], sent
    await z.call(world, "send", plan_id=pid, line_id=line_id)
    await world.planner._async_send_due(pid, "main")
    await z.settle(world)
    want = _line(world, line_id)["packages"]
    assert _cream_sent(world) == before + want, (_cream_sent(world), before, want)


@pytest.mark.parametrize("world", ["rema"], indirect=True)
async def test_old_yes_and_new_yes_for_one_product_both_kept(
    world: fs.World, hass_storage: Any
) -> None:
    """A store with a yes kept by the product alone (3.1.x) and one kept by shop and
    product (3.2, e.g. after going back to 3.1.4 and up again): both reasons are kept."""
    await world.reset()
    store = world.store
    shop = store.dealer
    await store.async_save()
    key = f"middagsro.{world.entry.entry_id}.mealplans"
    data = hass_storage[key]["data"]
    data["approved"] = {f"{shop}|1013".lower(): ["laktoseintolerans"], "1013": ["ikke kød"]}
    tap = z.Tap(world, hass_storage)
    tap.start()
    await sweeps._restart(world, hass_storage, (copy.deepcopy(hass_storage), tap.shops()))
    got = world.store.approved.get(f"{shop}|1013".lower())
    assert set(got or []) == {"laktoseintolerans", "ikke kød"}, world.store.approved
