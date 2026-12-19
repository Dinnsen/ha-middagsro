"""r3mad: whole plans for ten families who can't have something, in REMA, Bilka and Lidl,
over r3mad's own dinners (tests/r3mad/dinners.py), judged by r3mad's own regexes and the
labelled shelf. ``R3_OUT`` writes the plans for reading."""

from __future__ import annotations

import copy
from datetime import timedelta
import json
import os
import pathlib
import random
import re
from typing import Any
from unittest.mock import patch

from .allergen_labels import product_has
from .r3mad.dinners import DINNERS, JUDGE
from .shelf import SHELF
from .sim.ais import SimAI
from .sim.recipes import site_recipe
from .sim.test_allergy_plans import WholeShelf
from .sim.test_plans import BASE
from .sim.world import PRODUCTS, SHOPS
from .test_mealplan import START

AD, KID = {"role": "adult", "age": 40}, {"role": "child", "age": 7}
RECIPES = [site_recipe(line, 900 + n) for n, line in enumerate(DINNERS.strip().splitlines())]
FAMILIES: list[tuple[str, dict[str, Any]]] = [
    ("gluten+milk", {"allergies": ["gluten", "milk"], "household": [AD, AD, KID, KID]}),
    ("egg", {"allergies": ["egg"], "household": [AD, KID]}),
    ("nuts", {"allergies": ["nuts"], "household": [AD, AD, KID], "wishes": "Gerne asiatisk mad"}),
    ("peanuts", {"allergies": ["peanuts"], "household": [AD, AD]}),
    ("soy+sesame", {"allergies": ["soy", "sesame"], "household": [AD, AD, KID]}),
    ("sea", {"allergies": ["fish", "shellfish", "molluscs"], "household": [AD] * 2 + [KID] * 3}),
    ("celery+mustard", {"allergies": ["celery", "mustard"], "household": [AD]}),
    (
        "-pork",
        {
            "avoid": ["pork"],
            "household": [AD, AD, KID, KID],
            "wishes": "Ingen svinekød, gerne kylling",
        },
    ),
    ("milk", {"allergies": ["milk"], "household": [AD, KID]}),
    ("nuts+egg+milk", {"allergies": ["nuts", "egg", "milk"], "household": [AD, AD, KID]}),
]


def _has(product: dict[str, Any], rule: str) -> bool:
    text = f"{product.get('name')} {product.get('underline') or ''}".lower()
    if re.search(r"glutenfri|laktosefri|mælkefri|vegansk|plante|æggefri", text) and rule in (
        "gluten", "milk", "egg",
    ):  # fmt: skip
        return False
    # r3mad's own judge was wrong about these after the first run (said so in the report).
    text = re.sub(r"kokosmælk|karrypasta|risnudler", "", text)
    mine = rule in JUDGE and bool(re.search(JUDGE[rule], text))
    return mine or product_has(product, rule)


async def test_r3mad_allergy_plans(
    init_integration: Any, mock_client: Any, ai_task: str, freezer: Any
) -> None:
    """Nothing a family can't have is on the list without a yes, nor in a dinner."""
    planner = init_integration.runtime_data.planner
    store = planner.store
    wrong: list[str] = []
    seen: list[dict[str, Any]] = []
    shops = os.environ.get("R3_SHOPS", "rema,bilka,lidl").split(",")
    for shop_name in shops:
        for family, extra in FAMILIES:
            rules = [*extra.get("allergies", []), *extra.get("avoid", [])]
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
                {**BASE, "leftover_days": 1, "max_vegetarian": 7, "recipe_sites": ["valdemarsro"],
                 "recipe_sites_in_plan": True, "uncertain_items": "send", **extra}
            )  # fmt: skip
            start = START
            freezer.move_to(f"{(start - timedelta(days=4)).isoformat()} 10:00:00")
            shop.draw(start, random.Random(f"r3{family}{shop_name}"))
            planner._avis = None
            planner.rema_catalog.recipes = {}

            async def sites(*_: Any, **_k: Any) -> Any:
                return copy.deepcopy(RECIPES)

            async def page(url: str, *_: Any) -> Any:
                return copy.deepcopy(next(r for r in RECIPES if r["url"] == url))

            before = store.latest_plan
            with (
                patch(
                    "homeassistant.components.ai_task.async_generate_data",
                    new=SimAI("good", f"r3{family}{shop_name}"),
                ),
                patch.object(planner.sites, "async_candidates", new=sites),
                patch.object(planner.sites, "async_recipe", new=page),
                patch.object(planner, "_get_catalogs", new=lambda shop=shop: tuple(shop.catalogs)),
            ):
                planner.async_start_generation(start)
                await planner._task
            plan = store.latest_plan
            about = f"{shop_name}/{family}"
            if plan is before:
                wrong.append(f"{about}: no plan ({planner.status['message']})")
                continue
            for line in plan["shopping"]:
                product = line.get("product") or line.get("avis_item")
                if line.get("skipped") or not product:
                    continue
                has = [r for r in rules if _has(product, r)]
                if has and not line.get("unsafe"):
                    wrong.append(
                        f"{about}: silent {has}: {line['name']} -> {product.get('name')} / {product.get('underline')}"
                    )
            for day in plan["days"]:
                for item in day.get("ingredients") or []:
                    said = re.sub(r"kokosmælk|karrypasta|risnudler", "", item["name"].lower())
                    # Gluten has a free version: a dinner with it is no conflict (safety.py).
                    has = [
                        r for r in rules if r != "gluten" and re.search(JUDGE.get(r, "^$"), said)
                    ]
                    if (
                        has
                        and not day.get("unsafe")
                        and not any(
                            re.search(
                                r"glutenfri|laktosefri|mælkefri|vegansk|plante|æggefri",
                                item["name"].lower(),
                            )
                            for _ in [0]
                        )
                    ):
                        wrong.append(f"{about}: dinner {has}: {item['name']} i {day.get('dish')}")
            client.async_add_to_list.reset_mock()
            for day in plan["days"]:
                day.pop("new_dish", None)
            await planner.async_send(plan["id"], "all", strict=False)
            every = {**PRODUCTS, **SHELF}
            for call in client.async_add_to_list.call_args_list:
                sent = call.kwargs
                if sent.get("product_id") and (p := every.get(sent["product_id"] - shop.shift)):
                    prod = {k: getattr(p, k) for k in ("name", "underline", "labels")}
                    if has := [r for r in rules if _has(prod, r)]:
                        wrong.append(f"{about}: SENT {has}: {prod['name']} / {prod['underline']}")
            seen.append({"about": about, "days": [(d.get("dish"), d.get("unsafe")) for d in plan["days"]],
                         "lines": [(x["name"], (x.get("product") or {}).get("name"), (x.get("product") or {}).get("underline"),
                                    x.get("packages"), x.get("amount"), x.get("confidence"), x.get("unsafe"), x.get("offer_name"), x.get("free"))
                                   for x in plan["shopping"]]})  # fmt: skip
    if out := os.environ.get("R3_OUT"):
        pathlib.Path(out).write_text(
            json.dumps({"wrong": wrong, "plans": seen}, ensure_ascii=False, indent=1)
        )  # noqa: ASYNC240
    assert not wrong, wrong[:30]


async def test_r3mad_a_broken_amount_on_a_site(
    init_integration: Any, mock_client: Any, ai_task: str, freezer: Any
) -> None:
    """A recipe site writes "1/0 dl mælk" (a typo) in one recipe: the week is still made."""
    planner = init_integration.runtime_data.planner
    store = planner.store
    plain = SHOPS["rema"]()
    shop = WholeShelf(**{k: getattr(plain, k) for k in ("name", "dealer_id", "prices", "shift")})
    mock_client.has_prices = shop.prices
    mock_client.dealer_id = "11deC"
    mock_client.async_search_products.side_effect = shop.search
    mock_client.async_get_products.side_effect = shop.products
    mock_client.async_get_offers.side_effect = shop.offers
    mock_client.async_get_offer_products.side_effect = shop.offer_products
    store.plans, store.choices, store.approved, store.recipes = [], {}, {}, []
    await store.async_set_settings(
        {**BASE, "household": [AD, AD], "leftover_days": 0, "max_vegetarian": 7, "recipe_sites": ["valdemarsro"],
         "recipe_sites_in_plan": True, "uncertain_items": "send"}
    )  # fmt: skip
    broken = [
        site_recipe(f"Pandekager nr {n} | 30 | 1/0 dl mælk; 3 æg; 250 g hvedemel", 800 + n)
        for n in range(1)
    ]
    every = [*broken, *RECIPES]
    freezer.move_to(f"{(START - timedelta(days=4)).isoformat()} 10:00:00")
    shop.draw(START, random.Random("r3broken"))
    planner._avis = None
    planner.rema_catalog.recipes = {}

    async def sites(*_: Any, **_k: Any) -> Any:
        return copy.deepcopy(every)

    async def page(url: str, *_: Any) -> Any:
        return copy.deepcopy(next(r for r in every if r["url"] == url))

    with (
        patch(
            "homeassistant.components.ai_task.async_generate_data", new=SimAI("good", "r3broken")
        ),
        patch.object(planner.sites, "async_candidates", new=sites),
        patch.object(planner.sites, "async_recipe", new=page),
        patch.object(planner, "_get_catalogs", new=lambda shop=shop: tuple(shop.catalogs)),
    ):
        planner.async_start_generation(START)
        await planner._task
    assert store.latest_plan is not None, planner.status
