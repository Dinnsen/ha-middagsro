"""Round 5, r5drift: a line that waits for the family's yes (milk allergy, cream in a
dinner) is moved to another shop ("Køb i en anden butik"). chains.async_move_line puts it on
Lister for that shop (``listed``, ``buy_at``) without the one door (safety.async_clear),
while "list/put" refuses the same line (shoplist.py:311, stop_unsafe)."""

# ruff: noqa: F811
from __future__ import annotations

import pytest

from tests.sim import family as fs
from tests.sim.test_family import october, world  # noqa: F401
from tests.test_etilbud import site  # noqa: F401

from . import drift as z


@pytest.mark.parametrize("world", ["rema", "lidl", "bilka", "nemlig"], indirect=True)
@pytest.mark.parametrize("how", ["chains/move", "list/put"])
async def test_waiting_line_to_another_shop(world: fs.World, how: str) -> None:
    await world.reset()
    await world.act(("gen", 754, 711))
    await z.call(world, "settings", settings={**world.store.settings, "allergies": ["milk"]})
    plan = world.store.latest_plan
    line = next(
        x for x in plan["shopping"]
        if x.get("unsafe") and not x.get("must_have") and not x.get("added")
    )  # fmt: skip
    msg = {"plan_id": plan["id"]}
    if how == "chains/move":
        msg |= {"line_id": line["id"], "dealer_id": world.away, "price": 8.0,
                "heading": line["name"]}  # fmt: skip
    else:
        msg |= {"picks": [{"line_id": line["id"], "dealer_id": world.away, "price": 8.0,
                           "heading": line["name"]}]}  # fmt: skip
    got = await z.call(world, how, **msg)
    print(how, got.get("error"), {k: line.get(k) for k in ("listed", "buy_at", "unsafe")})
    assert not line.get("listed"), (
        f"{line['name']} waits for a yes ({line['unsafe']}) and is on Lister for another shop"
    )
