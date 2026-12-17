"""Whole plans for families who can't have something, over dinners picked for what hides in
them, judged by people's labels (tests/allergen_labels.py).

A few families by default. ``ALLERGY_FAMILIES=all ALLERGY_WEEKS=2 ALLERGY_MODES=all`` and
``ALLERGY_SHOPS=rema,nemlig,bilka,lidl`` run them all; ``ALLERGY_OUT`` writes what was seen.
"""

from __future__ import annotations

from collections import Counter
import copy
from datetime import timedelta
import json
import os
import pathlib
import random
from typing import Any
from unittest.mock import patch

import pytest

from ..allergen_labels import name_has, product_has
from ..shelf import SHELF, search as shelf_search
from ..test_mealplan import START
from .ais import MODES, SimAI
from .hard_dinners import HARD
from .recipes import ALL
from .test_plans import BASE
from .world import PRODUCTS, SHOPS, Shop, rema_entries

ADULTS = [{"role": "adult", "age": 40}, {"role": "adult", "age": 41}]
FAMILIES = [
    "gluten", "milk", "egg", "nuts", "peanuts", "soy", "sesame", "celery", "mustard", "fish", "shellfish",
    "molluscs", "sulphites", "-pork", "-beef", "-meat", "-animal_products", "-spicy", "-fish",
    "gluten+milk", "nuts+egg+milk",
]  # fmt: skip
FEW = ["gluten+milk", "celery", "-animal_products", "-pork"]


def _chosen(name: str, every: list[str], few: list[str]) -> list[str]:
    said = os.environ.get(name, "")
    return every if said == "all" else said.split(",") if said else few


class WholeShelf(Shop):
    """The simulation's shop, with everything on the recorded shelf."""

    async def search(self, query: str, limit: int = 15, at: Any = None) -> list[Any]:
        return [self.sell(p) for p in shelf_search(query, limit)] if self.prices else []

    async def products(self, ids: list[int], at: Any = None) -> list[Any]:
        every = {**PRODUCTS, **SHELF}
        found = [every[i - self.shift] for i in ids if i - self.shift in every]
        return [self.sell(p) for p in found] if self.prices else []


def seen(plan: dict[str, Any], rules: list[str]) -> dict[str, list[str]]:
    """What has it in it and isn't marked (``silent``), what waits (``asked``), the same
    where nothing is the matter (``needless``), dinners with it, and packages to read."""
    out: dict[str, list[str]] = {
        k: [] for k in ("silent", "asked", "needless", "dinner", "read", "lines")
    }
    for line in plan["shopping"]:
        if line.get("skipped"):
            continue
        out["lines"].append(line["name"])
        product = line.get("product")
        text = f"{line['name']} -> {(product or {}).get('name')}"
        has = [
            r for r in rules if (product_has(product, r) if product else name_has(line["name"], r))
        ]
        if not product and line.get("free"):
            has = [r for r in has if r != "gluten"]
        if line.get("unsafe"):
            out["asked" if has else "needless"].append(f"{text} {line['unsafe']}")
        elif has:
            out["silent"].append(f"{'+'.join(has)}: {text}")
        if line.get("may"):
            out["read"].append(f"{text} {line['may']}")
    for day in plan["days"]:
        for item in day.get("ingredients") or []:
            if has := [r for r in rules if r != "gluten" and name_has(item["name"], r)]:
                out["dinner"].append(f"{'+'.join(has)}: {item['name']} i {day['dish']}")
    return out


async def test_nothing_they_cannot_have(
    init_integration: Any, mock_client: Any, ai_task: str, freezer: Any
) -> None:
    """Sent by itself, with the questions switched off: nothing with it in gets there."""
    planner = init_integration.runtime_data.planner
    store = planner.store
    rows, wrong = [], []
    for shop_name in _chosen("ALLERGY_SHOPS", list(SHOPS), ["rema"]):
        for family in _chosen("ALLERGY_FAMILIES", FAMILIES, FEW):
            keys = family.split("+")
            rules = [key.removeprefix("-") for key in keys]
            for mode in _chosen("ALLERGY_MODES", list(MODES), ["good"]):
                plain = SHOPS[shop_name]()
                shop = WholeShelf(
                    **{k: getattr(plain, k) for k in ("name", "dealer_id", "prices", "shift")}
                )
                client = mock_client
                client.has_prices = shop.prices
                client.dealer_id = shop.dealer_id or "11deC"
                client.async_search_products.side_effect = shop.search
                client.async_get_products.side_effect = shop.products
                client.async_get_offers.side_effect = shop.offers
                client.async_get_offer_products.side_effect = shop.offer_products
                store.plans, store.choices, store.approved, store.recipes = [], {}, {}, []
                await store.async_set_settings(
                    {**BASE, "household": ADULTS, "leftover_days": 1, "max_vegetarian": 7,
                     "recipe_sites": ["valdemarsro"], "recipe_sites_in_plan": True, "uncertain_items": "send",
                     "allergies": [k for k in keys if k[0] != "-"], "avoid": [k[1:] for k in keys if k[0] == "-"]}
                )  # fmt: skip
                dinners = ALL if os.environ.get("ALLERGY_EVERYDAY") else HARD
                for week in range(int(os.environ.get("ALLERGY_WEEKS", "1"))):
                    start = START + timedelta(days=7 * week)
                    freezer.move_to(f"{(start - timedelta(days=4)).isoformat()} 10:00:00")
                    shop.draw(start, random.Random(f"{family}{shop_name}{week}"))
                    planner._avis = None
                    planner.rema_catalog.recipes = (
                        rema_entries()
                        if os.environ.get("ALLERGY_EVERYDAY") and shop_name == "rema"
                        else {}
                    )

                    async def sites(*_: Any, every: Any = dinners, **_k: Any) -> Any:
                        return copy.deepcopy(every)

                    async def page(url: str, *_: Any, every: Any = dinners) -> Any:
                        return copy.deepcopy(next(r for r in every if r["url"] == url))

                    before = store.latest_plan
                    with (
                        patch(
                            "homeassistant.components.ai_task.async_generate_data",
                            new=SimAI(mode, f"{family}{shop_name}{week}{mode}"),
                        ),
                        patch.object(planner.sites, "async_candidates", new=sites),
                        patch.object(planner.sites, "async_recipe", new=page),
                        patch.object(
                            planner, "_get_catalogs", new=lambda shop=shop: tuple(shop.catalogs)
                        ),
                    ):
                        planner.async_start_generation(start)
                        await planner._task
                    plan = store.latest_plan
                    about = f"{shop_name}/{family}/{mode}/{week}"
                    if plan is before:
                        wrong.append(f"{about}: no plan ({planner.status['message']})")
                        continue
                    got = seen(plan, rules)
                    client.async_add_to_list.reset_mock()
                    for day in plan["days"]:
                        day.pop("new_dish", None)
                    await planner.async_send(plan["id"], "all", strict=False)
                    sent = [c.kwargs for c in client.async_add_to_list.call_args_list]
                    every = {**PRODUCTS, **SHELF}
                    bad = [
                        s
                        for s in sent
                        for r in rules
                        if (
                            product_has(
                                {
                                    k: getattr(every[s["product_id"] - shop.shift], k)
                                    for k in ("name", "underline", "labels")
                                },
                                r,
                            )
                            if s.get("product_id")
                            else name_has(s["name"], r)
                        )
                    ]
                    empty = sum(not d.get("dish") or d.get("type") == "tom" for d in plan["days"])
                    rows.append(
                        {"about": about, **got, "sent": len(sent), "bad": len(bad), "empty": empty}
                    )
                    wrong += [
                        f"{about}: {text}" for kind in ("silent", "dinner") for text in got[kind]
                    ]
                    wrong += [f"{about}: sent {item}" for item in bad]
                    plan["sent_at"] = plan["created"]
    if out := os.environ.get("ALLERGY_OUT"):
        pathlib.Path(out).write_text(  # noqa: ASYNC240
            json.dumps({"rows": rows, "wrong": wrong}, ensure_ascii=False, indent=1),
            encoding="utf-8",
        )
        print(Counter(w.split(": ", 2)[-1] for w in wrong).most_common(60))
    assert rows
    assert not wrong, wrong[:20]


@pytest.mark.parametrize("rule", ["gluten", "milk", "egg", "pork", "celery"])
def test_the_judge_knows_its_dinners(rule: str) -> None:
    """The labels find something in the hard dinners, or the test above says nothing."""
    assert sum(any(name_has(i["name"], rule) for i in r["ingredients"]) for r in HARD) >= 2
