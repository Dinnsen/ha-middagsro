"""A recipe that is used keeps its products.

The life of a recipe from one of the family's sites:
- ``async_link``: when it is found for a plan, or opened in the panel, the products that
  are surely its ingredients are linked. The rest are left open and shown as such.
- ``keep_used``: when a plan is made with it, what the shopping list found for the open
  ones goes on the recipe too, again only when it is sure.
- ``note_used``: what the family keeps, chooses or says is wrong on the list is written
  on the recipe, and can be taken back (``undo``). The next time there is nothing to ask.
- ``async_check``: before a plan is priced the products are looked up: one that is gone
  twice, three days apart, leaves its ingredient open; a new size is taken over.

A link says who made it: {"by": "auto" | "family", "at": day, "shop": where}. The family's
always wins over ours. What REMA links itself has no mark.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import date, timedelta
from functools import lru_cache
import logging
import math
import re
from typing import TYPE_CHECKING, Any

from homeassistant.util import dt as dt_util

from .amounts import line_packages
from .api import Product, RemaError
from .dishes import food_conflicts
from .gate import fits, meant
from .ingredients import spec_for
from .linking import async_find, is_bought, links
from .matching import named_apart
from .recipe_page import one_line
from .recipes import find_recipe, is_trusted, recipe_minutes
from .words import _tokens, ingredient_name, pantry_words

if TYPE_CHECKING:
    from datetime import datetime

    from .mealplan import MealPlanner
    from .storage import RemaPlanStore

_LOGGER = logging.getLogger(__name__)

GONE_AFTER = timedelta(days=3)  # missing at two looks this far apart: it is gone

# ------------------------------------------------------------------ may it be linked unasked?

# What a step tells to do, and no food: "Smør fadet", "lad det hvile på is".
_DOING = {"smør", "smøres", "smørt", "is"}
_ORGANIC = {"øko", "økologisk", "økologiske"}
_CITRUS = {"citron", "citroner", "lime", "appelsin"}


def doubts(ingredient: dict[str, Any], product: dict[str, Any]) -> str | None:
    """Why a product may not be linked to an ingredient without asking; None when it may:
    the gate (gate.py), and what only the recipe's note tells."""
    name = str(ingredient.get("name") or "")
    sure, why = fits(meant(ingredient), product)
    if not sure:
        return why
    if set(_tokens(name)) & {"frisk", "friske"} and spec_for(name).key == "pasta":
        return "frisk"  # fresh pasta's name does not say it is fresh
    label = set(_tokens(f"{product.get('name') or ''} {product.get('underline') or ''}"))
    peel = re.search(r"skal", str(ingredient.get("note") or ""), re.IGNORECASE)
    if (
        set(_tokens(name)) & _CITRUS
        and peel
        and not (label & _ORGANIC or product.get("is_organic"))
    ):
        return "skallen bruges: vælg en økologisk"
    return None


def is_sure(
    ingredient: dict[str, Any], product: dict[str, Any] | None, confidence: str | None
) -> bool:
    """May this product be linked to the ingredient without asking the family?"""
    if not product or confidence != "high":
        return False
    if product.get("id") in ((ingredient.get("link") or {}).get("wrong") or []):
        return False  # the family said so
    return doubts(ingredient, product) is None


@lru_cache(maxsize=32768)
def _forbidden(
    text: str,
    allergies: tuple[str, ...],
    other: str,
    avoid: tuple[str, ...] = (),
    not_liked: str = "",
) -> tuple[tuple[str, str], ...]:
    """food_conflicts for one text: a plan looks at hundreds of recipes, and their words
    are the same ones again and again."""
    rules = {
        "allergies": allergies, "allergies_other": other, "avoid": avoid, "avoid_other": not_liked,
    }  # fmt: skip
    return tuple(food_conflicts([text], rules))


def conflicts(recipe: dict[str, Any], settings: dict[str, Any]) -> list[tuple[str, str]]:
    """What in a recipe the family can't have: in its name, in any of its ingredients
    with the other choice and the brackets ("piskefløde (eller kokosmælk)"), and in the
    products they are linked to. For an allergy its steps and tip are read too: "server
    med ristede peanuts" is not always among the ingredients."""
    texts = [str(recipe.get("name") or "")]
    for ingredient in recipe.get("ingredients") or []:
        product = ingredient.get("product") or {}
        texts += [
            str(ingredient.get("name") or ""),
            *str(ingredient.get("note") or "").split(";"),
            f"{product.get('name') or ''}, {product.get('underline') or ''}".strip(", "),
        ]
    rules = (
        tuple(settings.get("allergies") or ()),
        str(settings.get("allergies_other") or ""),
        tuple(settings.get("avoid") or ()),
        str(settings.get("avoid_other") or ""),
    )
    found = list(dict.fromkeys(hit for text in texts if text for hit in _forbidden(text, *rules)))
    if not rules[0] and not rules[1]:
        return found
    steps = [str(s.get("text") or "") for s in recipe.get("steps") or []]
    words = {w for text in [*steps, str(recipe.get("tip") or "")] for w in _tokens(text)}
    for word in sorted(words - _DOING):
        for hit in _forbidden(word, *rules[:2]):
            if hit[1] not in {rule for _, rule in found}:
                found.append(hit)
    return found


# ------------------------------------------------------------------ linking


def _today() -> str:
    return dt_util.now().date().isoformat()


def put(ingredient: dict[str, Any], product: dict[str, Any], by: str, shop: str) -> bool:
    """Link a product to an ingredient. True when that changed anything."""
    link = ingredient.get("link") or {}
    same = (ingredient.get("product") or {}).get("id") == product["id"]
    if same and (by == "auto" or link.get("by") == "family"):
        return False
    if not same:
        ingredient["product"] = {
            "id": int(product["id"]),
            "name": str(product.get("name") or "")[:120],
            "underline": str(product.get("underline") or "")[:120],
        }
    new: dict[str, Any] = {"by": by, "at": _today(), "shop": shop}
    if wrong := [i for i in link.get("wrong") or [] if i != product["id"]]:
        new["wrong"] = wrong
    ingredient["link"] = new
    return True


def stamp(recipe: dict[str, Any], shop: str) -> dict[str, Any]:
    """A recipe from the panel: the links made there get the day and the shop."""
    ingredients = []
    for item in recipe.get("ingredients") or []:
        link = item.get("link") if isinstance(item, dict) else None
        if isinstance(link, dict) and item.get("product") and not link.get("shop"):
            item = {**item, "link": {**link, "at": _today(), "shop": shop}}  # noqa: PLW2901
        ingredients.append(item)
    return {**recipe, "ingredients": ingredients} if "ingredients" in recipe else recipe


async def async_link(planner: MealPlanner, recipe: dict[str, Any]) -> dict[str, Any]:
    """Put the sure products on a recipe's open ingredients (the caller saves it).
    {linked: how many, open: [the names of those left to ask about]}."""
    pantry = pantry_words(str(planner.store.settings.get("pantry") or ""))
    wanted = [
        (index, item)
        for index, item in enumerate(recipe["ingredients"])
        if not item.get("product") and is_bought(item, pantry)
    ]
    linked = 0
    if wanted and planner.prices:
        for found in await async_find(planner, wanted):
            product = found["product"] or {}
            shown = f"{product.get('name') or ''}, {product.get('underline') or ''}"
            if found["sure"] and not food_conflicts([shown], planner.store.settings):
                linked += put(
                    recipe["ingredients"][found["index"]], found["product"], "auto", planner.shop
                )
    return {"linked": linked, "open": open_items(planner, recipe)}


def open_items(planner: MealPlanner, recipe: dict[str, Any]) -> list[str]:
    """The names of a recipe's ingredients that are bought and have no product (in a shop
    without products: those that can't be written on a list)."""
    status = links(recipe, str(planner.store.settings.get("pantry") or ""), planner.prices)
    rows = zip(recipe["ingredients"], status["ingredients"], strict=True)
    return [i["name"] for i, row in rows if row["bought"] and not row["linked"]]


# ------------------------------------------------------------------ the plan's lines


def _tied(
    store: RemaPlanStore, plan: dict[str, Any], line: dict[str, Any]
) -> list[tuple[dict[str, Any], dict[str, Any]]]:
    """The recipes' ingredients a line is for: by its ties ([[date, place], ...]), else
    the one with exactly its name on a dish that uses it."""
    if line.get("must_have") or line.get("added"):
        return []
    days = {d["date"]: d for d in plan.get("days") or [] if d.get("recipe_id")}
    out: list[tuple[dict[str, Any], dict[str, Any]]] = []
    ties = line.get("for")
    if isinstance(ties, list):
        for tie in ties:
            day = days.get(tie[0]) if isinstance(tie, list | tuple) and len(tie) == 2 else None
            recipe = find_recipe(store, day["recipe_id"]) if day else None
            mine = (day or {}).get("ingredients") or []
            if recipe is None or not isinstance(tie[1], int) or not 0 <= tie[1] < len(mine):
                continue
            name = mine[tie[1]].get("name")
            out += [(recipe, i) for i in recipe["ingredients"] if i["name"] == name][:1]
    else:
        name = str(line.get("name") or "").lower()
        for day in days.values():
            if name not in {str(u).lower() for u in day.get("uses") or []}:
                continue
            if (recipe := find_recipe(store, day["recipe_id"])) is None:
                continue
            found = [
                i
                for i in recipe["ingredients"]
                if name in (i["name"].lower(), ingredient_name(i["name"]).lower())
                and not named_apart(name, i["name"])
            ]
            out += [(recipe, i) for i in found] if len(found) == 1 else []
    return list({id(i): (r, i) for r, i in out}.values())


def _is_stand_in(line: dict[str, Any]) -> bool:
    """Bought this week only: an offer in the place of the usual one, another shop's."""
    return bool(line.get("swapped_from") or line.get("buy_at") or line.get("avis_item"))


def keep_used(store: RemaPlanStore, plan: dict[str, Any]) -> dict[str, int]:
    """A new plan's sure products go on the recipes they were found for (the caller saves
    the store). What the family has not answered yet stays open."""
    pantry = pantry_words(str(store.settings.get("pantry") or ""))
    count = {"linked": 0, "open": 0}
    for line in plan.get("shopping") or []:
        product = line.get("product")
        for _recipe, ingredient in _tied(store, plan, line):
            if ingredient.get("product") or not is_bought(ingredient, pantry):
                continue
            if (
                not _is_stand_in(line)
                and not line.get("unsafe")
                and is_sure(ingredient, product, line.get("confidence"))
            ):
                count["linked"] += put(ingredient, product, "auto", store.shop)
            else:
                count["open"] += 1
    return count


def note_used(
    store: RemaPlanStore, plan: dict[str, Any], line: dict[str, Any], *, chosen: bool = False
) -> list[str]:
    """After the family answered for a line: its recipes keep the product they kept or
    chose, and lose one they said is wrong. Returns the recipes' names; what was there
    before is kept on the line for ``undo``. "Har det" teaches a recipe nothing, and
    nothing changes what is marked "Altid præcis denne".

    ``chosen``: they picked the product themselves, so it counts also in place of an offer."""
    line.pop("kept", None)
    product = line.get("product") or {}
    if not product.get("id") or line.get("have") or line.get("unsafe") or line.get("unsafe_ok"):
        return []
    dropped = bool(line.get("skipped"))
    if not dropped and (not line.get("reviewed") or line.get("buy_at")):
        return []
    if not (dropped or chosen) and _is_stand_in(line):
        return []
    kept: list[dict[str, Any]] = []
    for recipe, ingredient in _tied(store, plan, line):
        if ingredient.get("exact") or ingredient.get("basic"):
            continue
        before = {k: dict(v) for k in ("product", "link") if (v := ingredient.get(k))}
        if dropped:
            if (ingredient.get("product") or {}).get("id") not in (None, product["id"]):
                continue
            ingredient.pop("product", None)
            wrong = [*((ingredient.get("link") or {}).get("wrong") or []), product["id"]]
            ingredient["link"] = {
                "by": "family", "at": _today(), "shop": store.shop, "wrong": wrong[-20:],
            }  # fmt: skip
        elif not put(ingredient, product, "family", store.shop):
            continue
        kept.append(
            {"recipe": recipe["id"], "name": recipe["name"], "item": ingredient["name"], **before}
        )
    if kept:
        line["kept"] = kept
    return list(dict.fromkeys(str(k["name"]) for k in kept))


def undo(store: RemaPlanStore, line: dict[str, Any]) -> list[str]:
    """Take back what ``note_used`` last wrote for a line: the recipes are as before."""
    names = []
    for was in line.pop("kept", None) or []:
        recipe = find_recipe(store, was.get("recipe"))
        for ingredient in (recipe or {}).get("ingredients") or []:
            if ingredient["name"] != was.get("item"):
                continue
            for key in ("product", "link"):
                if was.get(key):
                    ingredient[key] = was[key]
                else:
                    ingredient.pop(key, None)
            names.append(str(was["name"]))
    return list(dict.fromkeys(names))


# ------------------------------------------------------------------ products change


def check_links(recipe: dict[str, Any], products: Iterable[Product], today: date) -> list[str]:
    """A recipe's products as the shop has them now (``products``: what it answered for
    their ids; not called when the shop could not be asked). Returns the names of the
    ingredients whose product is gone for good."""
    by_id = {p.id: p for p in products}
    lost = []
    for ingredient in recipe["ingredients"]:
        product = ingredient.get("product")
        if not product or not product.get("id"):
            continue
        link = ingredient.get("link") or {}
        now = by_id.get(product["id"])
        if now is not None:
            if link.pop("missed", None) and not link:
                ingredient.pop("link", None)
            if now.name and (now.name, now.underline or "") != (
                product.get("name"),
                product.get("underline"),
            ):  # 500 g is 400 g now
                product.update(name=now.name[:120], underline=(now.underline or "")[:120])
            continue
        missed = str(link.get("missed") or "")
        if not missed:
            ingredient["link"] = {**link, "missed": today.isoformat()}
        elif today - date.fromisoformat(missed) >= GONE_AFTER:
            ingredient["link"] = {
                k: v for k, v in link.items() if k not in ("missed", "by")
            } | {"was": product}  # fmt: skip
            ingredient.pop("product")
            ingredient.pop("exact", None)
            lost.append(str(ingredient["name"]))
    return lost


async def async_check(
    planner: MealPlanner, recipes: list[dict[str, Any]], at: datetime | None
) -> list[Product]:
    """The recipes' products as the shop has them at a time, to price them by; links that
    are gone or changed are put right (the caller saves). Empty when it can't be asked."""
    ids = sorted(
        {
            int(i["product"]["id"])
            for r in recipes
            for i in r["ingredients"]
            if isinstance(i.get("product"), dict) and i["product"].get("id")
        }
    )
    if not ids or not planner.prices:
        return []
    try:
        products = await planner.client.async_get_products(ids, at)
    except RemaError as err:
        _LOGGER.debug("The recipes' products were not looked up: %s", err)
        return []
    if products:  # none at all is a shop that did not answer, not that all are gone
        for recipe in recipes:
            if lost := check_links(recipe, products, dt_util.now().date()):
                _LOGGER.info("%s: no longer sold: %s", recipe["name"], ", ".join(lost))
    return products


def refresh_rema(store: RemaPlanStore, fresh: dict[str, dict[str, Any]]) -> int:
    """After REMA's recipes were read again: the copies in the collection get REMA's
    products as they are now (``fresh``: the recipes by slug), but for what the family
    chose itself. Returns how many were changed."""
    changed = 0
    for recipe in store.recipes:
        new = fresh.get(str(recipe.get("rema_slug") or ""))
        if new is None or recipe.get("edited"):
            continue
        by_name = {i["name"].lower(): i for i in new.get("ingredients") or []}
        before = [dict(i) for i in recipe["ingredients"]]
        for ingredient in recipe["ingredients"]:
            theirs = (ingredient.get("link") or {}).get("by") == "family" or ingredient.get("exact")
            found = by_name.get(ingredient["name"].lower())
            if theirs or not found or not found.get("product"):
                continue
            ingredient["product"] = dict(found["product"])
            ingredient.pop("link", None)
        changed += before != recipe["ingredients"]
    return changed


def prepare(store: RemaPlanStore, shop: str) -> None:
    """At start: put right what was stored before recipes were read as they are now.
    Names are on one line, REMA's recipes and the sites' get a time from their steps
    ("cirka"), and a link to another shop's product is none here: its number is another
    thing in this shop, so the ingredient is open again."""
    for recipe in store.recipes:
        if not isinstance(recipe.get("ingredients"), list):
            recipe["ingredients"] = []
        recipe["name"] = one_line(recipe.get("name"))
        for ingredient in recipe["ingredients"]:
            for key in ("name", "amount"):
                ingredient[key] = one_line(ingredient.get(key))
            other = (ingredient.get("link") or {}).get("shop")
            if other and other != shop:
                for key in ("product", "link", "exact"):
                    ingredient.pop(key, None)
        if recipe.get("source") in ("rema", "web") and not recipe.get("total_minutes"):
            total, about = recipe_minutes(recipe)
            if total:
                recipe.update(total_minutes=total, time_about=about)
    for plan in getattr(store, "plans", []):
        _trust_old_days(store, plan)


def _trust_old_days(store: RemaPlanStore, plan: dict[str, Any]) -> None:
    """A plan from before days said whose word a product is: REMA's own and the family's
    are taken as before, and are not asked about after the update."""
    for day in plan.get("days") or []:
        if (recipe := find_recipe(store, day.get("recipe_id"))) is None:
            continue
        sure = {
            (i["name"], i["product"]["id"])
            for i in recipe["ingredients"]
            if i.get("product") and is_trusted(i, recipe)
        }
        for item in day.get("ingredients") or []:
            if (item.get("name"), (item.get("product") or {}).get("id")) in sure:
                item["trusted"] = True
        ids = {product_id for _, product_id in sure}
        for line in plan.get("shopping") or []:
            tied = any(ref[:1] == [day.get("date")] for ref in line.get("for") or [])
            if line.get("recipe") and line.get("product_id") in ids and (tied or "for" not in line):
                line["trusted"] = True


# ------------------------------------------------------------------ what it costs


def price(
    recipe: dict[str, Any],
    products: Iterable[Product],
    offers: dict[str, list[Any]],
    settings: dict[str, Any],
) -> dict[str, Any]:
    """What a recipe costs this household now, in whole packages: {cost, per_person,
    saving, on_offer, unpriced, packages}. An item nobody knows the price of is named in
    ``unpriced`` and is never 0 kr.: the cost is what the others come to ("fra 64 kr.")."""
    from .candidates import offer_size, offer_swap  # noqa: PLC0415
    from .linking import kind_of  # noqa: PLC0415
    from .mealplan import recipe_factor, recipe_line  # noqa: PLC0415

    pantry = pantry_words(str(settings.get("pantry") or ""))
    by_id = {p.id: p for p in products}
    factor = recipe_factor(settings, recipe, {})
    cost = saving = 0.0
    on_offer: list[str] = []
    unpriced: list[str] = []
    packages: dict[str, int] = {}
    for ingredient in recipe["ingredients"]:
        if not is_bought(ingredient, pantry):
            continue
        name = str(ingredient["name"])
        line = recipe_line(ingredient, factor)
        if line is None:
            continue
        product = by_id.get(int((ingredient.get("product") or {}).get("id") or 0))
        each = product.price if product else None
        count = line_packages(line, product, spec_for(name).piece_g) if product else 1
        advertised = bool(product and product.is_advertised)
        if found := offer_swap(ingredient, each, advertised, offers):
            saving += (each - found[1]) * count if each else 0
            each = found[1]
            on_offer.append(name)
        elif product is not None and advertised:
            on_offer.append(name)
            if product.normal_price and each:
                saving += max(0.0, product.normal_price - each) * count
        elif each is None and not ingredient.get("product"):
            # A shop without products online: the offer of the thing itself, if there is one.
            mine = [o for o in offers.get(kind_of(name) or "", []) if o.price]
            if mine:
                offer = min(mine, key=lambda o: float(o.price))
                size, need = offer_size(offer), line.get("amount")
                if size and need and size[0] == line.get("unit") and size[1]:
                    count = max(1, math.ceil(need / size[1] - 0.05))
                each = float(offer.price)
                on_offer.append(name)
        if not each or each < 1:  # a placeholder in the shop's data is no price
            unpriced.append(name)
            continue
        packages[name] = count
        cost += each * count
    people = max(1.0, float(recipe.get("servings") or 4) * factor)
    return {
        "cost": round(cost, 2),
        "per_person": round(cost / people, 2),
        "saving": round(saving, 2),
        "on_offer": on_offer,
        "unpriced": unpriced,
        "packages": packages,
    }
