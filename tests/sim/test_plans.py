"""Whole plans made offline: several families, shops and AIs, week after week.

The release gate for the plan: nothing the family can't have, nothing unknown, invented or
repeated, every dinner made and everything in it bought. A small run in CI; for thousands of
weeks: ``SIM_WEEKS=60 SIM_SEEDS=5 pytest tests/sim -s`` (SIM_OUT=<file> keeps the rows).
"""

from __future__ import annotations

from collections import Counter
import copy
from datetime import timedelta
import json
import math
import os
import pathlib
import random
from typing import Any
from unittest.mock import patch

import pytest

from custom_components.middagsro import candidates as cd, make
from custom_components.middagsro.recipes import recipe_to_day
from custom_components.middagsro.week import Dish
from homeassistant.core import HomeAssistant

from ..test_mealplan import START
from .ais import MODES, SimAI
from .families import FAMILIES
from .judge import better_offers, judge
from .world import ALL, PRODUCTS, SHOPS, WORLD, Shop, collection, rema_entries

WEEKS = int(os.environ.get("SIM_WEEKS", "2"))
SEEDS = int(os.environ.get("SIM_SEEDS", "1"))
# What no plan may have, whoever the AI is.
NEVER = (
    "allergy", "unknown id", "repeat", "invented", "no dinner", "no recipe", "leftovers with a recipe",
    "leftovers of nothing", "not bought or shown", "too much", "a side for dinner", "same meat",
    "two of a kind", "vegetarian days", "waits for a yes", "too long on a weekday", "failed", "offer missed",
)  # fmt: skip
BASE = {
    "budget": 0, "days": 7, "leftover_days": 2, "fixed_days": [], "allergies": [], "avoid": [],
    "must_haves": [], "pantry": "salt, peber, olie, smør, mel, sukker, eddike", "rules": [],
    "min_vegetarian": 0, "max_vegetarian": 1, "ai_task_entity": "ai_task.assistant", "wishes": "",
    "egg_min": "caged",
}  # fmt: skip


def _only(name: str, every: Any) -> list[str]:
    """What an environment variable picks out, for looking at one case."""
    return os.environ[name].split(",") if os.environ.get(name) else list(every)


MAKER_INIT = make._Maker.__init__


async def simulate(
    planner: Any, client: Any, freezer: Any, shop: Shop, family: dict[str, Any], mode: str, weeks: int, seed: str
) -> list[dict[str, Any]]:  # fmt: skip
    """Weeks in a row for one family in one shop with one AI."""
    store = planner.store
    family = {**family}
    note = family.pop("note", "")
    store.plans, store.choices, store.approved = [], {}, {}
    store.recipes = collection(shop, 28)
    planner.rema_catalog.recipes = rema_entries() if shop.name == "REMA 1000" else {}
    client.has_prices = shop.prices
    client.dealer_id = shop.dealer_id or "11deC"
    client.async_search_products.side_effect = shop.search
    client.async_get_products.side_effect = shop.products
    client.async_get_offers.side_effect = shop.offers
    client.async_get_offer_products.side_effect = shop.offer_products
    await store.async_set_settings(
        {**BASE, "recipe_sites": ["valdemarsro"], "recipe_sites_in_plan": True, **family}
    )
    names = {r["name"] for r in (*WORLD["recipes"], *ALL)}
    sources = {r["name"]: r for r in (*WORLD["recipes"], *ALL)}
    product_ids = {p + shop.shift for p in PRODUCTS}
    rows: list[dict[str, Any]] = []
    for week in range(weeks):
        start = START + timedelta(days=7 * week)
        freezer.move_to(f"{(start - timedelta(days=4)).isoformat()} 10:00:00")
        rng = random.Random(f"{seed}{week}")
        shop.draw(start, rng, overlap=bool(week % 2))
        planner._avis = None
        ai = SimAI(mode, f"{seed}{week}{mode}")
        await store.async_set_note(note)

        async def sites(ids: list[str], words: list[str], **_: Any) -> list[dict[str, Any]]:
            return copy.deepcopy(ALL)

        async def page(url: str, *_: Any) -> dict[str, Any]:
            return copy.deepcopy(next(r for r in ALL if r["url"] == url))

        makers: list[Any] = []

        def remember(self: Any, *args: Any, seen: list[Any] = makers) -> None:
            MAKER_INIT(self, *args)
            seen.append(self)

        with (
            patch.object(make._Maker, "__init__", new=remember),
            patch("homeassistant.components.ai_task.async_generate_data", new=ai),
            patch.object(planner.sites, "async_candidates", new=sites),
            patch.object(planner.sites, "async_recipe", new=page),
            patch.object(planner, "_get_catalogs", new=lambda: tuple(shop.catalogs)),
        ):
            earlier = store.recent_dishes(start, 3)
            before = store.latest_plan
            planner.async_start_generation(start)
            await planner._task
            plan = store.latest_plan
            row: dict[str, Any] = {"shop": shop.name, "mode": mode, "week": week, "seed": seed}
            if planner.status["state"] != "idle" or plan is before:
                rows.append({**row, "counts": {"plans": 1, "failed": 1},
                             "examples": [f"failed: {planner.status['message']}"]})  # fmt: skip
                continue
            args: dict[str, Any] = {
                "names": names, "recipe_ids": {r["id"] for r in store.recipes}, "product_ids": product_ids,
                "earlier": earlier, "sources": sources, "prices": shop.prices,
            }  # fmt: skip
            counts, examples = judge(plan, {**BASE, **family}, **args)
            maker = makers[-1]
            if counts["main on offer"] < math.ceil(counts["dinners"] / 2):
                if missed := better_offers(
                    plan,
                    [d for d in maker.dishes if id(d) not in maker.out],
                    {**BASE, **family, "note": note},
                ):
                    counts["offer missed"] += 1
                    examples.append(f"offer missed: {missed}")
                else:
                    counts["weeks with too few offers"] += 1
            # The family swaps a dinner: the same rules hold for what it is offered.
            swap = await _swap(planner, plan, rng)
            if swap is not None:
                found, texts = judge(swap, {**BASE, **family}, **{**args, "sources": {}})
                fresh = sum(d.again is None for d in maker.dishes)
                for what in (
                    "allergy",
                    "repeat",
                    "invented",
                    "same meat",
                    "two of a kind",
                    "a side for dinner",
                ):
                    if what in ("same meat", "two of a kind") and fresh < 20:
                        continue  # with so few recipes left there may be no other
                    if what == "repeat" and swap.get("told"):
                        continue  # only dishes from the last weeks are left, and it is said
                    if found[what] > counts[what]:
                        counts[f"swap: {what}"] += 1
                        examples += [f"swap: {t}" for t in texts if t.startswith(what)]
                counts["swaps"] += 1
        counts["prompt"] = max((len(p) for p in ai.prompts), default=0)
        row.update(counts=counts, examples=examples, made=plan["made"], checks=[c["requirement"] for c in plan["checklist"]],
                   days=[d["dish"] for d in plan["days"]])  # fmt: skip
        row["lines"] = [
            [line["name"], (line.get("product") or {}).get("name"), line.get("packages"), line.get("offer_name"),
             line.get("offer_missed"), (line.get("product") or {}).get("is_advertised"), line.get("confidence"), line.get("swapped_from")]
            for line in plan["shopping"]
        ]  # fmt: skip
        rows.append(row)
        plan["sent_at"] = plan["created"]
        for day in plan["days"]:
            day.pop("new_dish", None)  # eaten after all
    return rows


async def _swap(planner: Any, plan: dict[str, Any], rng: random.Random) -> dict[str, Any] | None:
    """The plan with another dish on one of its days, as the first suggestion has it."""
    days = [d for d in plan["days"] if d["type"] in ("normal", "vegetar")]
    if not days:
        return None
    day = rng.choice(days)
    options = await cd.async_swap_options(planner, plan, day)
    real = [o for o in options if o["source"] != "ai"]
    # The AI's own ideas only fill up, and never before a real recipe is tried.
    assert len(real) == len(options) or len(real) < 3, options
    if not (options := real):
        return None
    recipe = await cd.async_take(planner, options[0])
    assert recipe is not None, options[0]
    out = copy.deepcopy(plan)
    out["shopping"] = []
    out["told"] = "for nylig" in options[0]["why"]
    changed = next(d for d in out["days"] if d["date"] == day["date"])
    dish = Dish("x", options[0]["dish"], recipe)
    changed.update(dish=dish.name, type=options[0]["type"])
    recipe_to_day(
        {**recipe, "active_minutes": dish.active, "total_minutes": dish.total}, changed, 1.0
    )
    return out


def report(rows: list[dict[str, Any]]) -> Counter[str]:
    total: Counter[str] = Counter()
    for row in rows:
        total.update({k: v for k, v in row["counts"].items() if k != "prompt"})
    if out := os.environ.get("SIM_OUT"):
        pathlib.Path(out).write_text(
            json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8"
        )
    print("\n" + "\n".join(f"{k:28} {v}" for k, v in sorted(total.items())))
    return total


@pytest.fixture
def storage_contents() -> dict[str, Any]:
    return {"settings": BASE}


async def test_weeks(
    hass: HomeAssistant, init_integration: Any, mock_client: Any, ai_task: str, freezer: Any
) -> None:
    """Every family, shop and AI in turn; nothing that must never happen does."""
    planner = init_integration.runtime_data.planner
    rows: list[dict[str, Any]] = []
    number = 0
    for seed in range(SEEDS):
        for shop in _only("SIM_SHOPS", SHOPS):
            for family in _only("SIM_FAMILIES", FAMILIES):
                modes = _only("SIM_MODES", MODES if SEEDS > 1 else [MODES[number % len(MODES)]])
                number += 1
                for mode in modes:
                    found = await simulate(
                        planner, mock_client, freezer, SHOPS[shop](), FAMILIES[family], mode, WEEKS, f"{seed}{shop}{family}"
                    )  # fmt: skip
                    for row in found:
                        row["family"] = family
                    rows += found
    total = report(rows)
    bad = [
        f"{row['family']}/{row['shop']}/{row['mode']}/{row['week']}: {text}"
        for row in rows
        for text in row["examples"]
        if text.split(": ")[0] in NEVER or text.startswith("swap")
    ]
    assert not bad, "\n".join(bad[:40])
    assert total["too little"] <= 0.02 * total["amounts"]
