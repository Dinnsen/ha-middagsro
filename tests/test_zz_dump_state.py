"""Not a test: what the panel reads, for six made-up families, printed for a browser harness.

DUMP=1 pytest tests/test_zz_dump_state.py -s  ->  lines "DUMP <scenario> <key> <base64 gzip json>".
"""

from __future__ import annotations

import base64
from datetime import date, datetime
import gzip
import json
import os
from typing import Any

import pytest

from tests.sim import family as fs
from tests.sim.test_family import october, site, world  # noqa: F401

pytestmark = pytest.mark.skipif(not os.environ.get("DUMP"), reason="for the browser harness")

FAMILY = fs.HOUSEHOLDS["family"]
SCENARIOS: dict[str, dict[str, Any]] = {
    "rema": {
        "ny": {"new": True},
        "fire": {"settings": {"days": 7}, "four": True},
        "allergi": {"settings": {"days": 7, "allergies": ["nuts", "milk"]}},
        "jul": {"settings": {"days": 7}, "start": date(2026, 12, 21), "now": "2026-12-19 10:00"},
    },
    "lidl": {"lidl": {"settings": {"days": 7, "ai_task_entity": None}}},
    "bilka": {"bilka": {"settings": {"days": 7}, "send": True}},
}


def _print(name: str, key: Any, value: Any) -> None:
    raw = json.dumps(value, default=str, ensure_ascii=False).encode()
    packed = base64.b64encode(gzip.compress(raw)).decode()
    print(f"\nDUMP\t{name}\t{json.dumps(key, sort_keys=True)}\t{packed}")


async def _dump(world: Any, name: str) -> None:
    async def ask(kind: str, **msg: Any) -> Any:
        key = {"type": f"middagsro/{kind}", **msg}
        try:
            answer = await world.call(kind, **msg)
        except Exception as err:  # noqa: BLE001
            answer = {"success": False, "error": {"message": str(err)}}
        value = answer.get("result") if answer.get("success") else {"_error": answer.get("error")}
        _print(name, key, value)
        return value

    state = await ask("state")
    plan = state.get("latest_plan") or {}
    pid = plan.get("id")
    await ask("chains")
    await ask("watch")
    await ask("favorites", week="current")
    await ask("candidates", start=state.get("default_start"), sort="cheapest")
    await ask("rema_recipes/list")
    await ask("list/compare")
    for recipe in state.get("recipes") or []:
        await ask("recipes/get", recipe_id=recipe["id"])
    if pid:
        await ask("health", plan_id=pid)
        await ask("pantry", plan_id=pid)
        await ask("chains/compare", plan_id=pid)
        await ask("baskets/compare", plan_id=pid)
        for day in plan.get("days") or []:
            await ask("recipe", plan_id=pid, date=day["date"])
            await ask("swap/options", plan_id=pid, date=day["date"])
    lines = plan.get("shopping") or []
    names = sorted({str(x["name"]) for x in lines})[:40]
    await ask("items/images", names=names)
    await ask("items/images", names=names, products=True)
    ids = sorted({int(x["product_id"]) for x in lines if x.get("product_id")})[:40]
    if ids:
        await ask("items/images", ids=ids)


async def test_dump(world: fs.World, freezer: Any, monkeypatch: Any, request: Any) -> None:  # noqa: F811
    """Each family's Middagsro as the panel reads it."""
    shop = request.node.callspec.params["world"]
    for name, how in SCENARIOS.get(shop, {}).items():
        world.base_settings = how.get("settings", {})
        world.household = FAMILY
        if how.get("now"):
            freezer.move_to(datetime.fromisoformat(how["now"]))
        monkeypatch.setattr(fs, "START", how.get("start", date(2026, 10, 18)))
        steps: list[tuple[str, int, int]] = []
        if not how.get("new"):
            steps.append(("gen", 7, 1))
        if how.get("four"):
            steps += [("send", 1, 1), ("skip", 3, 1), ("add", 5, 2)]
        if how.get("send"):
            steps += [("send", 1, 1)]
        err, at = await fs.play(world, steps)
        print(f"\nPLAY\t{name}\t{err}\t{at}")
        store = world.store
        if how.get("new"):
            store.set_up = False
            store.plans = []
        if how.get("four"):
            store.note = "Gerne fisk en dag, og noget hurtigt om onsdagen."
            plan = store.latest_plan
            free = [x for x in plan["shopping"] if not x.get("sent") and x.get("product")]
            if free:
                free[0].update(product=None, failed=True, confidence="low")
        await store.async_save()
        await _dump(world, name)
