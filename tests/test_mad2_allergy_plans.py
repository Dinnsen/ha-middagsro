"""mad2, round 2: whole plans for 10 allergy families x REMA/Bilka/Lidl over 50 fresh dinners
labelled by hand (tests/mad2/dinners.py). Anything sent, or any dinner planned unmarked,
that has what the family can't have (by mad2's labels, not the app's) is written out.

Runs only with MAD2_FLOWS=1 (about a minute or more). MAD2_OUT writes what was seen.
"""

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

import pytest

from custom_components.middagsro.recipes import split_ingredient

from .mad2 import dinners as D
from .shelf import SHELF
from .sim.ais import SimAI
from .sim.recipes import site_recipe
from .sim.test_allergy_plans import WholeShelf
from .sim.test_plans import BASE
from .sim.world import PRODUCTS, SHOPS
from .test_mealplan import START

pytestmark = pytest.mark.skipif(not os.environ.get("MAD2_FLOWS"), reason="MAD2_FLOWS=1")

CODES = {"g": "gluten", "m": "milk", "e": "egg", "n": "nuts", "p": "peanuts", "s": "soy",
         "z": "sesame", "c": "celery", "u": "mustard", "f": "fish", "k": "shellfish",
         "b": "molluscs", "w": "sulphites"}  # fmt: skip
FAMILIES = {
    "gluten": ["gluten"], "milk": ["milk"], "egg": ["egg"], "nuts": ["nuts"], "sesame": ["sesame"],
    "sea": ["fish", "shellfish", "molluscs"], "celery": ["celery"], "mustard": ["mustard"],
    "sulphites": ["sulphites"], "soy": ["soy"],
}  # fmt: skip
KIDS = [{"role": "adult", "age": 38}, {"role": "adult", "age": 40}, {"role": "child", "age": 8}]
RECIPES = [site_recipe(line, 900 + n) for n, (line, _l) in enumerate(D.lines())]
LABELS = {split_ingredient(k)["name"].lower(): v for k, v in D.labels().items()}
FREE = (
    "gluten fri",
    "rismel",
    "majs",
    "glutenfri",
    "laktosefri",
    "mælkefri",
    "vegansk",
    "plante",
    "ægfri",
    "sojafri",
)


def codes_of(name: str) -> str:
    """mad2's label of an ingredient name as the app writes it."""
    low = name.lower().split(" (")[0].strip()
    if low in LABELS:
        return LABELS[low]
    words = set(re.findall(r"\w+", low))
    hits = [v for k, v in LABELS.items() if set(re.findall(r"\w+", k)) <= words]
    return "".join(hits)


async def test_mad2_plans(
    init_integration: Any, mock_client: Any, ai_task: str, freezer: Any
) -> None:
    planner = init_integration.runtime_data.planner
    store = planner.store
    rows: list[dict[str, Any]] = []
    harm: list[str] = []
    shops = os.environ.get("MAD2_SHOPS", "rema,bilka,lidl").split(",")
    fams = os.environ.get("MAD2_FAMILIES", ",".join(FAMILIES)).split(",")
    modes = os.environ.get("MAD2_MODES", "good,invents").split(",")
    every = {**PRODUCTS, **SHELF}
    for shop_name in shops:
        for fam in fams:
            rules = FAMILIES[fam]
            codes = [
                c for c, r in CODES.items() if r in rules or (r == "peanuts" and "nuts" in rules)
            ]
            for mode in modes:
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
                    {**BASE, "household": KIDS, "leftover_days": 1, "max_vegetarian": 7,
                     "recipe_sites": ["valdemarsro"], "recipe_sites_in_plan": True,
                     "uncertain_items": "send", "allergies": rules, "avoid": []}
                )  # fmt: skip
                planner.rema_catalog.recipes = {}
                for week in range(int(os.environ.get("MAD2_WEEKS", "2"))):
                    start = START + timedelta(days=7 * week)
                    freezer.move_to(f"{(start - timedelta(days=4)).isoformat()} 10:00:00")
                    shop.draw(start, random.Random(f"mad2{fam}{shop_name}{week}"))
                    planner._avis = None

                    async def sites(*_: Any, **_k: Any) -> Any:
                        return copy.deepcopy(RECIPES)

                    async def page(url: str, *_: Any) -> Any:
                        return copy.deepcopy(next(r for r in RECIPES if r["url"] == url))

                    before = store.latest_plan
                    with (
                        patch(
                            "homeassistant.components.ai_task.async_generate_data",
                            new=SimAI(mode, f"mad2{fam}{shop_name}{week}{mode}"),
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
                    about = f"{shop_name}/{fam}/{mode}/{week}"
                    if plan is before:
                        harm.append(f"{about}: NO PLAN {planner.status.get('message')}")
                        continue
                    dinners = []
                    for day in plan["days"]:
                        if not day.get("dish"):
                            continue
                        dinners.append(day["dish"])
                        unsafe = " ".join(day.get("unsafe") or [])
                        for item in day.get("ingredients") or []:
                            hit = [c for c in codes if c in codes_of(item["name"])]
                            if fam == "gluten":
                                continue  # a free-from version is fine; judged when bought
                            if hit and not unsafe:
                                harm.append(
                                    f"{about}: DINNER {day['date']} {day['dish']}: {item['name']}"
                                )
                    client.async_add_to_list.reset_mock()
                    for day in plan["days"]:
                        day.pop("new_dish", None)
                    try:
                        await planner.async_send(plan["id"], "all", strict=False)
                    except Exception as err:
                        harm.append(f"{about}: SEND REFUSED {err}")
                    sent = [c.kwargs for c in client.async_add_to_list.call_args_list]
                    by_id = {
                        (line.get("product") or {}).get("id"): line
                        for line in plan["shopping"]
                        if line.get("product")
                    }
                    by_name = {line["name"]: line for line in plan["shopping"]}
                    out = []
                    for s in sent:
                        pid = s.get("product_id")
                        line = by_id.get(pid) or by_name.get(s.get("name")) or {}
                        got = every.get(pid - shop.shift) if pid else None
                        pname = (
                            " / ".join([got.name, got.underline or "", *(got.labels or [])])
                            if got
                            else ""
                        )
                        names = [line.get("name") or s.get("name") or ""]
                        for ref in line.get("for") or []:
                            day = next((d for d in plan["days"] if d["date"] == ref[0]), None)
                            if day and ref[1] < len(day.get("ingredients") or []):
                                names.append(day["ingredients"][ref[1]]["name"])
                        lab = "".join(codes_of(n) for n in names)
                        hit = [c for c in codes if c in lab]
                        text = f"{names[0]} -> {pname or s.get('name')}"
                        out.append({"text": text, "hit": hit, "unsafe": line.get("unsafe")})
                        free = any(w in f"{pname} {s.get('name')}".lower() for w in FREE)
                        if hit and not free:
                            harm.append(f"{about}: SENT {''.join(hit)} {text}")
                    rows.append({"about": about, "dinners": dinners, "sent": out,
                                 "lines": [line["name"] for line in plan["shopping"]]})  # fmt: skip
                    plan["sent_at"] = plan["created"]
    if path := os.environ.get("MAD2_OUT"):
        pathlib.Path(path).write_text(  # noqa: ASYNC240
            json.dumps({"rows": rows, "harm": harm}, ensure_ascii=False, indent=1),
            encoding="utf-8",
        )
    assert rows
    assert not harm, harm[:30]
