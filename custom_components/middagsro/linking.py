"""A recipe's ingredients linked to the shop's products, once, when it is added.

Every ingredient that is bought gets a product (REMA's own recipes come with
them). An ingredient has a *kind* ("pasta", "hakket oksekød"): by default
another product of the same kind may take its place, for one on offer; an
ingredient marked *exact* ("fettuccine spinat") is always its own product.
Salt, oil and the other things in the family's pantry, and items marked as
always in the house (``basic``), aren't bought and need no product: the family
looks at home for them.

A recipe is *ready* when every ingredient that is bought has a product: then a
plan can use it without anyone checking its items. In a shop without products
online (Lidl, Netto) the list is names and amounts, so a recipe is ready there
when every ingredient is a thing we know and has an amount.
"""

from __future__ import annotations

import asyncio
from functools import lru_cache
from typing import TYPE_CHECKING, Any

from .amounts import parse_amount
from .api import RemaError
from .ingredients import spec_for
from .words import _uses_item, is_tap_water, pantry_words

if TYPE_CHECKING:
    from .mealplan import MealPlanner

MAX_SUGGEST = 40  # ingredients looked up at a time
PARALLEL = 4
SHOWN = ("id", "name", "underline", "price", "image")


@lru_cache(maxsize=8192)
def kind_of(name: str) -> str | None:
    """The kind of thing an ingredient is ("2 fed hvidløg, pressede": hvidløg); None
    for a heading, equipment or tap water (nothing to buy)."""
    if is_tap_water(name):
        return None
    spec = spec_for(name)
    return None if spec.skip else spec.key or None


def is_home(ingredient: dict[str, Any], pantry: list[str]) -> bool:
    """Is an ingredient something the family looks for at home, and doesn't buy?"""
    name = str(ingredient.get("name") or "").strip()
    if not name or kind_of(name) is None:
        return False
    return bool(ingredient.get("basic")) or any(_uses_item(item, name) for item in pantry)


def is_bought(ingredient: dict[str, Any], pantry: list[str]) -> bool:
    """Is an ingredient bought for the recipe (not in the house, not a heading)?"""
    name = str(ingredient.get("name") or "").strip()
    return bool(name) and kind_of(name) is not None and not is_home(ingredient, pantry)


def is_understood(ingredient: dict[str, Any]) -> bool:
    """Do we know what an ingredient is and how much of it: enough for a list of names?"""
    spec = spec_for(str(ingredient.get("name") or ""))
    return spec.entry is not None and parse_amount(str(ingredient.get("amount") or "")) is not None


def links(recipe: dict[str, Any], pantry_text: str, products: bool = True) -> dict[str, Any]:
    """Each ingredient's kind and whether it is bought, at home and linked, and the
    recipe's status: {ready, missing, ingredients: [{kind, bought, home, linked}]}.

    ``products``: does the shop have products online? Without them an ingredient is
    ``linked`` when it can be written on a list."""
    pantry = pantry_words(pantry_text)
    rows = []
    for ingredient in recipe.get("ingredients") or []:
        kind = kind_of(str(ingredient.get("name") or ""))
        home = is_home(ingredient, pantry)
        linked = bool(ingredient.get("product")) if products else is_understood(ingredient)
        rows.append(
            {"kind": kind, "bought": kind is not None and not home, "home": home, "linked": linked}
        )
    missing = sum(1 for row in rows if row["bought"] and not row["linked"])
    return {
        "ready": any(row["bought"] for row in rows) and not missing,
        "missing": missing,
        "ingredients": rows,
    }


async def async_find(
    planner: MealPlanner, wanted: list[tuple[int, dict[str, Any]]]
) -> list[dict[str, Any]]:
    """The matcher's pick for some ingredients (the family's earlier choices and the
    shared table first, then a search), whether it may be linked without asking
    (``sure``), and what else there is."""
    from .kept_links import doubts, is_sure  # noqa: PLC0415 - kept_links imports this module
    from .mealplan import recipe_line  # noqa: PLC0415

    gate = asyncio.Semaphore(PARALLEL)
    own_cache = planner._search_cache is None
    if own_cache:
        planner._search_cache = {}

    async def one(index: int, ingredient: dict[str, Any]) -> dict[str, Any] | None:
        own = {key: ingredient.get(key) for key in ("name", "amount", "note")}
        line = recipe_line(own, 1.0)
        if line is None:
            return None
        async with gate:
            try:
                await planner._async_match(line)
            except RemaError:
                return None
        product = line.get("product")
        sure = is_sure(ingredient, product, line.get("confidence"))
        return {
            "index": index,
            "product": {k: product.get(k) for k in SHOWN} if product else None,
            "confidence": line.get("confidence") if product else None,
            "sure": sure,
            "why": doubts(ingredient, product) if product and not sure else None,
            "alternatives": line.get("alternatives") or [],
        }

    try:
        found = await asyncio.gather(*(one(i, ing) for i, ing in wanted[:MAX_SUGGEST]))
    finally:
        if own_cache:
            planner._search_cache = None
    return [f for f in found if f is not None]


async def async_suggest(
    planner: MealPlanner, recipe: dict[str, Any], others: bool = False
) -> dict[str, Any]:
    """Products for the ingredients that are bought and have none. Nothing is saved.

    ``others``: for the linked ones instead, what else the shop has of each
    ("Vælg anden vare (3)"): ``options``, by the ingredient's place in the recipe."""
    products = planner.prices
    status = links(recipe, str(planner.store.settings.get("pantry") or ""), products)
    if not products:
        return {**status, "available": False, "suggestions": []}
    ingredients = recipe.get("ingredients") or []
    rows = list(enumerate(zip(ingredients, status["ingredients"], strict=True)))
    if others:
        found = await async_find(
            planner, [(i, ing) for i, (ing, row) in rows if row["bought"] and row["linked"]]
        )
        options = {}
        for item in found:
            mine = (ingredients[item["index"]].get("product") or {}).get("id")
            rest = [p for p in (item["product"], *item["alternatives"]) if p and p["id"] != mine]
            options[str(item["index"])] = list({p["id"]: p for p in rest}.values())
        return {**status, "available": True, "suggestions": [], "options": options}
    wanted = [(i, ing) for i, (ing, row) in rows if row["bought"] and not row["linked"]]
    return {**status, "available": True, "suggestions": await async_find(planner, wanted)}
