"""Changes to a meal plan after it is made.

- Swap one dish for another (three suggestions, candidates.py), with its recipe.
- The basic items (pantry) the recipes use, which are not on the shopping
  list, and putting one on it after all.
- Adding a REMA product found by searching, and removing an added item.

A command changes the days, or what the family says about a line, and nothing more:
the shopping list is made to follow by needs.py.
"""

from __future__ import annotations

import copy
from datetime import date, datetime, timedelta
import logging
import math
import re
from typing import Any
import uuid

from homeassistant.exceptions import HomeAssistantError
from homeassistant.util import dt as dt_util

from . import candidates as cd
from .amounts import package_size
from .api import RemaError
from .dishes import TEXT_TYPE, is_cooked
from .gate import settle
from .matching import broad_choice_key, choice_key, noon
from .mealie import MealieError
from .mealplan import (
    WEEKDAYS_DA,
    MealPlanner,
    _failed,
    _invalid,
    _tokens,
    line_category,
    line_packages,
    line_spec,
    plan_total,
    to_base,
)
from .needs import async_sync, cooked_day, follow_dinners, in_pantry, know_lines, line_of, take_off
from .recipes import async_save_recipe, favorite_recipe, find_recipe, recipe_from_day
from .safety import approve, as_shown, heard, shop_of, take_back, unheard
from .words import pantry_words

_LOGGER = logging.getLogger(__name__)

PANTRY_CATEGORY = "Basisvarer"
EMPTY_TYPE = "tom"  # a day whose dish was deleted; a new one can be chosen
# Days without a dish: a new one can be chosen, and they have no items of their own.
NO_DISH = (EMPTY_TYPE, TEXT_TYPE)
ADDED_CATEGORY = "Tilføjet"
_AMOUNT = re.compile(r"(\d+(?:[.,]\d+)?)\s*(kg|g|gr|ml|dl|cl|l|liter)\b", re.IGNORECASE)


# ------------------------------------------------------------------ helpers


def _plan_and_day(
    planner: MealPlanner, plan_id: str, day_date: str
) -> tuple[dict[str, Any], dict[str, Any]]:
    plan = planner.store.get_plan(plan_id)
    if plan is None:
        raise _invalid("plan_not_found")
    day = next((d for d in plan["days"] if d["date"] == day_date), None)
    if day is None:
        raise _invalid("day_not_found")
    know_lines(plan, planner.store.settings)
    return plan, day


def is_leftovers_day(day: dict[str, Any]) -> bool:
    """A day that eats the leftovers of another day's dinner."""
    return bool(day.get("uses_leftovers_from")) or day.get("type") == "rester"


def leftovers_dish(dish: str) -> str:
    return f"Rester af {dish[:1].lower()}{dish[1:]}"


def update_total(plan: dict[str, Any]) -> None:
    """The plan's price after a change, and whether it is over budget."""
    plan["total"] = plan_total(plan["shopping"])
    budget = plan.get("budget")
    plan["over_budget"] = bool(budget) and plan["total"] > budget


async def async_sync_plan(planner: MealPlanner, plan_id: str) -> dict[str, Any]:
    """Put the plan's shopping list right by hand (and take removed items off the shop's list)."""
    plan = planner.store.get_plan(plan_id)
    if plan is None:
        raise _invalid("plan_not_found")
    await async_sync(planner, plan)
    await planner.store.async_save()
    planner._notify()
    return plan


# ------------------------------------------------------------------ swapping


def _clean_option(raw: Any) -> dict[str, Any] | None:
    if not isinstance(raw, dict) or not str(raw.get("dish") or "").strip():
        return None

    def minutes(value: Any) -> int:
        try:
            return max(0, min(600, int(float(value))))
        except (TypeError, ValueError):
            return 0

    kind = str(raw.get("type") or "normal").strip().lower()
    return {
        "dish": str(raw["dish"]).strip()[:300],
        "type": "vegetar" if kind == "vegetar" else "normal",
        "active_minutes": minutes(raw.get("active_minutes")),
        "total_minutes": minutes(raw.get("total_minutes")),
        "why": str(raw.get("why") or "").strip()[:300],
        **{
            key: str(raw[key])[:500] if raw.get(key) else None
            for key in ("recipe_id", "mealie", "slug", "url", "source")
        },
    }


def _target(
    plan: dict[str, Any], picked: dict[str, Any], leftovers: str
) -> tuple[dict[str, Any], bool]:
    """The day a new dish goes on, and whether a leftovers day becomes a day of its own.

    leftovers="day" (the default): the dish is cooked on the day chosen, and a
    leftovers day stops being leftovers. "source": the dish whose leftovers the
    day eats is changed instead (the leftovers follow it).
    """
    if leftovers == "source":
        return cooked_day(plan, picked), False
    return picked, is_leftovers_day(picked)


async def async_swap_options(
    planner: MealPlanner,
    plan_id: str,
    day_date: str,
    leftovers: str = "day",
    vegetarian: bool = False,
) -> dict[str, Any]:
    """Three other dishes for a day (or, with leftovers="source", for the day a leftovers
    day is from): real recipes that fit the week, others when it is asked again."""
    plan, picked = _plan_and_day(planner, plan_id, day_date)
    day, detach = _target(plan, picked, leftovers)
    if detach:  # asked as a day without a dish: nothing of it to replace
        day = {**day, "type": EMPTY_TYPE, "dish": "", "makes_leftovers": False}
    seen = planner.suggested.setdefault(f"{plan['id']} {day['date']} {vegetarian}", set())
    options = await cd.async_swap_options(planner, plan, day, vegetarian=vegetarian, seen=seen)
    if not options:
        raise _failed("swap_failed", error="ingen af opskrifterne passer til dagen")
    names = {o["dish"] for o in options}
    if names & seen:  # they have been round them all
        seen.clear()
    seen |= names
    return {
        "plan_id": plan["id"],
        "date": day["date"],
        "dish": picked["dish"] if detach else day["dish"],
        "options": options,
    }


async def async_swap_dish(
    planner: MealPlanner,
    plan_id: str,
    day_date: str,
    option: dict[str, Any],
    leftovers: str = "day",
) -> dict[str, Any]:
    """Put another dish on a day, with its recipe; the shopping list follows the recipe.

    On a leftovers day the dish is cooked that day, and the day the leftovers
    were from no longer makes a double portion (unless leftovers="source": then
    that day's dish is changed, and the leftovers follow it). The AI only writes the recipe
    of a dish there is none for; when it can't, the day keeps the dish it has.
    """
    plan, picked = _plan_and_day(planner, plan_id, day_date)
    day, detach = _target(plan, picked, leftovers)
    choice = _clean_option(option)
    if choice is None:
        raise _invalid("swap_failed", error="ingen ret valgt")
    recipe = await _async_choice(planner, choice)
    if recipe is None and not planner.ai_available():
        raise _invalid("no_ai_task")
    new = copy.deepcopy(day)
    if detach:
        _empty(new)  # leftovers no more: a day of its own
    # Chosen by the family: nothing to approve, and nothing left of the dish before it.
    for key in ("new_dish", "ai_recipe", "why", "cooked_for", "recipe_error", "nutrition"):
        new.pop(key, None)
    new.update(
        dish=choice["dish"],
        type=choice["type"],
        favorite_id=None,
        active_minutes=choice["active_minutes"],
        total_minutes=choice["total_minutes"],
        uses=[],
        mealie=recipe.get("mealie") if recipe else None,
        recipe_id=recipe.get("id") if recipe else None,
        ingredients=[],
        steps=[],
        tip="",
    )
    if recipe is None:
        new["ai_recipe"] = True
    await planner._async_recipe(new, plan)
    if error := new.get("recipe_error"):
        _LOGGER.warning("The recipe for %s could not be written: %s", choice["dish"], error)
        raise _failed("swap_failed", error=error)
    if own := find_recipe(planner.store, new["recipe_id"]):
        own["times_planned"] = own.get("times_planned", 0) + 1
        own["last_planned"] = day["date"]
    day.clear()
    day.update(new)
    for leftover in plan["days"]:
        if leftover.get("uses_leftovers_from") == day["date"]:
            leftover["dish"] = leftovers_dish(choice["dish"])
            await planner._async_recipe(leftover, plan)
    await async_sync(planner, plan, new_days=[day["date"]])
    await _async_changed(planner, plan)
    return plan


async def _async_choice(planner: MealPlanner, choice: dict[str, Any]) -> dict[str, Any] | None:
    """The recipe for the dish the family chose: the one suggested, or their own by its name."""
    try:
        found = await cd.async_take(planner, choice)
    except (HomeAssistantError, RemaError, MealieError) as err:
        _LOGGER.warning("Could not read the recipe for %s: %s", choice["dish"], err)
        found = None
    if found is None:
        found = favorite_recipe(planner.store, choice["dish"])
    return found if found and found.get("ingredients") else None


async def _async_changed(planner: MealPlanner, plan: dict[str, Any]) -> None:
    """A plan's dinners were changed: save it, fill Mealie's calendar and tell the panel."""
    await planner.store.async_save()
    await planner.async_mealie_sync(plan)
    planner._notify()


# ------------------------------------------------------------------ pantry


def _sum_amounts(amounts: list[str]) -> tuple[float, str] | None:
    """'25 g' and '50 g' -> 75 g; None if they can't all be added up."""
    total = 0.0
    kind: str | None = None
    for text in amounts:
        match = _AMOUNT.search(text or "")
        if not match:
            return None
        base = to_base(float(match.group(1).replace(",", ".")), match.group(2))
        if base is None or (kind and base[0] != kind):
            return None
        kind = base[0]
        total += base[1]
    if kind is None or total <= 0:
        return None
    return total, kind


def pantry_needs(plan: dict[str, Any], pantry: str) -> list[dict[str, Any]]:
    """The basic items the plan's recipes use (not on the shopping list)."""
    on_list = {
        str(line.get("pantry") or "").lower() for line in plan["shopping"] if line.get("pantry")
    }
    needs = []
    for item in pantry_words(pantry):
        uses = [
            {"date": day["date"], "dish": day["dish"], "name": ing["name"], "amount": ing["amount"]}
            for day in plan["days"]
            for ing in day.get("ingredients") or []
            if in_pantry(ing.get("name") or "", [item])
        ]
        if not uses:
            continue
        total = _sum_amounts([u["amount"] for u in uses])
        needs.append(
            {
                "name": item,
                "uses": uses,
                "amount": round(total[0]) if total else None,
                "unit": total[1] if total else None,
                "on_list": item.lower() in on_list,
            }
        )
    return needs


def _new_line(name: str, search: str, category: str, **extra: Any) -> dict[str, Any]:
    return {
        "id": uuid.uuid4().hex[:8],
        "name": name,
        "amount": 1,
        "unit": "pk",
        "search": search,
        "category": category,
        "offer": None,
        "offer_name": None,
        "must_have": False,
        "product_id": None,
        "buy_from": None,
        "added": True,
        **extra,
    }


async def async_add_pantry_item(planner: MealPlanner, plan_id: str, item: str) -> dict[str, Any]:
    """Put a basic item the recipes use on the shopping list, by the family's rules."""
    plan = planner.store.get_plan(plan_id)
    if plan is None:
        raise _invalid("plan_not_found")
    need = next(
        (
            n
            for n in pantry_needs(plan, planner.store.settings["pantry"])
            if n["name"] == item.lower()
        ),
        None,
    )
    if need is None:
        raise _invalid("line_not_found")
    # One recipe calling it something more precise ("hvedemel"): search for that.
    names = {u["name"].strip().lower() for u in need["uses"]}
    search = next(iter(names)) if len(names) == 1 and len(_tokens(next(iter(names)))) == 1 else item
    line = _new_line(item.capitalize(), search, PANTRY_CATEGORY, pantry=item.lower())
    if need["amount"] and need["unit"] in ("g", "ml"):
        line.update(amount=need["amount"], unit=need["unit"])
    await planner._async_match(line, planner.price_time(date.fromisoformat(plan["start_date"])))
    plan["shopping"].append(line)
    update_total(plan)
    await planner.store.async_save()
    planner._notify()
    return line


# ------------------------------------------------------------------ search


async def async_add_product(
    planner: MealPlanner,
    plan_id: str,
    product_id: int,
    amount: int = 1,
    part: str = "main",
    listed: bool = False,
) -> dict[str, Any]:
    """Put a REMA product found by searching on the plan's list (or the late list).

    ``listed``: straight on the shop's list (shoplist.py), not in the plan's basket.
    """
    plan = planner.store.get_plan(plan_id)
    if plan is None:
        raise _invalid("plan_not_found")
    buy_from: str | None = None
    if part == "late":
        later = sorted(line["buy_from"] for line in plan["shopping"] if line.get("buy_from"))
        if not later:
            raise _invalid("no_late_list")
        buy_from = later[0]
    first = date.fromisoformat(buy_from or plan["start_date"])
    at: datetime | None = noon(first) if buy_from else planner.price_time(first)
    try:
        products = await planner.client.async_get_products([product_id], at)
    except RemaError as err:
        raise HomeAssistantError(str(err)) from err
    if not products:
        raise _invalid("product_not_found")
    product = products[0]
    packages = max(1, min(99, amount))
    line = _new_line(product.name, product.name, ADDED_CATEGORY, buy_from=buy_from)
    line.update(amount=packages, product_id=product.id)
    planner._apply(line, product, packages)
    if listed:
        line["listed"] = dt_util.now().isoformat()
    plan["shopping"].append(line)
    update_total(plan)
    await planner.store.async_save()
    planner._notify()
    return line


async def async_add_text(
    planner: MealPlanner,
    plan_id: str,
    name: str,
    amount: int = 1,
    part: str = "main",
    listed: bool = False,
) -> dict[str, Any]:
    """Put something typed on the plan's list as free text (another shop has no products)."""
    plan = planner.store.get_plan(plan_id)
    if plan is None:
        raise _invalid("plan_not_found")
    text = " ".join(str(name or "").split())[:200]
    if not text:
        raise _invalid("line_not_found")
    buy_from: str | None = None
    if part == "late":
        later = sorted(line["buy_from"] for line in plan["shopping"] if line.get("buy_from"))
        if not later:
            raise _invalid("no_late_list")
        buy_from = later[0]
    packages = max(1, min(99, amount))
    line = _new_line(text, text, ADDED_CATEGORY, buy_from=buy_from)
    line.update(amount=packages, packages=packages, cost=None, product=None)
    if listed:
        line["listed"] = dt_util.now().isoformat()
    plan["shopping"].append(line)
    update_total(plan)
    await planner.store.async_save()
    planner._notify()
    return line


async def async_remove_line(planner: MealPlanner, plan_id: str, line_id: str) -> None:
    """Take an item that was added by hand (or a basic item) off the plan's list."""
    plan = planner.store.get_plan(plan_id)
    if plan is None:
        raise _invalid("plan_not_found")
    kept = [
        line for line in plan["shopping"] if not (line.get("added") and line.get("id") == line_id)
    ]
    if len(kept) == len(plan["shopping"]):
        raise _invalid("line_not_found")
    gone = [line for line in plan["shopping"] if line not in kept]
    plan["shopping"] = kept
    await planner.async_unlist(gone, plan)  # what the shop doesn't take off stays (needs.py)
    update_total(plan)
    await planner.store.async_save()
    planner._notify()


# ------------------------------------------------------------------ days


def _is_cooked(day: dict[str, Any]) -> bool:
    return is_cooked(day)


def _empty(day: dict[str, Any]) -> None:
    day.update(
        dish="",
        type=EMPTY_TYPE,
        favorite_id=None,
        uses_leftovers_from=None,
        makes_leftovers=False,
        active_minutes=0,
        total_minutes=0,
        ingredients=[],
        steps=[],
        tip="",
        uses=[],
        nutrition=None,
        recipe_id=None,
    )
    day.pop("recipe_error", None)
    day.pop("new_dish", None)


async def async_approve_day(
    planner: MealPlanner, plan_id: str, day_date: str, dish: str | None = None
) -> dict[str, Any]:
    """Say yes to a new dish on the plan: it goes in the collection, its items
    linked to the products the plan found for them, and the list can be sent.

    ``dish``: the dish on the family's screen, as for :func:`async_keep_day`: another phone
    may have put another new dish on the day (refused, with what it is now), and a yes that
    doesn't say which dish it was given to is a yes to none."""
    plan, day = _plan_and_day(planner, plan_id, day_date)
    if dish is None:
        _LOGGER.warning("A yes to %s without the dish it was for was not kept", day_date)
        return plan
    _same_dish(day, dish)
    if not day.get("new_dish"):
        raise _invalid("day_not_new")
    recipe = recipe_from_day(day)
    ingredients = []
    for index, raw in enumerate(recipe["ingredients"]):
        item = dict(raw)
        line = line_of(plan, day, index)
        if line is not None and line.get("product"):
            product = line["product"]
            item["product"] = {
                "id": product["id"],
                "name": str(product.get("name") or ""),
                "underline": str(product.get("underline") or ""),
            }
        ingredients.append(item)
    saved = await async_save_recipe(planner.store, {**recipe, "ingredients": ingredients})
    day["recipe_id"] = saved["id"]
    day.pop("new_dish", None)
    await planner.store.async_save()
    planner._notify()
    return plan


def _same_dish(day: dict[str, Any], dish: str) -> None:
    """A yes is for the dish the family saw: refused when the day has another one now."""
    if " ".join(dish.split()) != " ".join(str(day.get("dish") or "").split()):
        raise _invalid("dish_changed", shown=dish, dish=str(day.get("dish") or "ingen ret"))


async def async_keep_day(
    planner: MealPlanner, plan_id: str, day_date: str, why: list[str], dish: str | None = None
) -> dict[str, Any]:
    """The family has the dinner though it doesn't suit them, for the reasons they were
    shown; none takes it back. What is bought for it is still asked about by itself.

    ``dish``: the dinner on their screen. A yes is for that dish only: another phone may
    have changed the day meanwhile (refused, with what it is now). A yes that doesn't say
    which dish it was given to is a yes to none."""
    plan, day = _plan_and_day(planner, plan_id, day_date)
    if not why:
        day.pop("unsafe_ok", None)
    elif dish is None:
        _LOGGER.warning("A yes to %s without the dish it was for was not kept", day_date)
        return plan
    else:
        _same_dish(day, dish)
        day["unsafe_ok"] = {"dish": day.get("dish"), "why": why}
    await planner.store.async_save()
    planner._notify()
    return plan


async def async_clear_day(
    planner: MealPlanner, plan_id: str, day_date: str, skip: bool = False
) -> dict[str, Any]:
    """Delete a day's dish (a new one can be chosen later), or skip the day.

    The dish's own items leave the shopping list (and the shop's list, if they
    were sent); its leftovers go with it. A skipped day is kept aside with its
    items, so it can be taken back (:func:`async_restore_day`).
    """
    plan, day = _plan_and_day(planner, plan_id, day_date)
    leftovers = _empty_leftovers(plan, day)
    aside: dict[str, Any] = {}
    if skip:
        if day.get("mealie_entry"):
            plan.setdefault("skipped_entries", []).append(day["mealie_entry"])
        aside = {"day": copy.deepcopy(day), "lines": [], "leftovers": leftovers}
        plan.setdefault("skipped_days", {})[day["date"]] = aside
        plan["days"] = [d for d in plan["days"] if d is not day]
        plan["skipped"] = sorted({*(plan.get("skipped") or []), day["date"]})
    else:
        _empty(day)
        day["mealie"] = None
    left = await async_sync(planner, plan)
    if skip:
        # What the family said about its items comes back with the day.
        aside["lines"] = copy.deepcopy(left)
    await _async_changed(planner, plan)
    return plan


def _empty_leftovers(plan: dict[str, Any], day: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """The days that eat a day's leftovers are emptied, when its dish goes. Returns them as
    they were."""
    leftovers: dict[str, dict[str, Any]] = {}
    for other in plan["days"]:
        if other is not day and other.get("uses_leftovers_from") == day["date"]:
            leftovers[other["date"]] = copy.deepcopy(other)
            _empty(other)
    return leftovers


async def async_restore_day(planner: MealPlanner, plan_id: str, day_date: str) -> dict[str, Any]:
    """Take a skipped day back: with its dish, and what the family had said about its items
    (the leftovers days too, if nothing else was chosen for them), or empty for a new dish
    when it was skipped before that was kept."""
    plan = planner.store.get_plan(plan_id)
    if plan is None:
        raise _invalid("plan_not_found")
    if day_date not in (plan.get("skipped") or []):
        raise _invalid("day_not_skipped")
    know_lines(plan, planner.store.settings)
    plan["skipped"] = [d for d in plan["skipped"] if d != day_date]
    aside = (plan.get("skipped_days") or {}).pop(day_date, None)
    if aside:
        day = aside["day"]
        entry = day.get("mealie_entry")
        if entry and entry in (plan.get("skipped_entries") or []):
            plan["skipped_entries"].remove(entry)  # not removed from Mealie yet
        else:
            day.pop("mealie_entry", None)
        for line in aside.get("lines") or []:
            for key in ("sent", "etilbud"):  # taken off the lists when the day was skipped
                line.pop(key, None)
            line["id"] = uuid.uuid4().hex[:8]
            plan["shopping"].append(line)
        for other in plan["days"]:
            back = (aside.get("leftovers") or {}).get(other["date"])
            if back and other.get("type") == EMPTY_TYPE and not other.get("dish"):
                other.clear()
                other.update(back)
                other["dish"] = leftovers_dish(str(day["dish"]))
        if source := day.get("uses_leftovers_from"):
            # Leftovers again, if the food day still cooks (whatever it cooks now); else a
            # day to fill.
            food = next((d for d in plan["days"] if d["date"] == source), None)
            if food is not None and _is_cooked(food):
                day["dish"] = leftovers_dish(str(food["dish"]))
                await planner._async_recipe(day, {**plan, "days": [*plan["days"], day]})
            else:
                _empty(day)
                day["mealie"] = None
    else:
        when = date.fromisoformat(day_date)
        day = {"date": day_date, "weekday": WEEKDAYS_DA[when.weekday()], "servings": None}
        _empty(day)
        day["mealie"] = None
    plan["days"] = sorted([*plan["days"], day], key=lambda d: d["date"])
    await async_sync(planner, plan)
    await _async_changed(planner, plan)
    return plan


async def async_set_day_text(
    planner: MealPlanner, plan_id: str, day_date: str, text: str
) -> dict[str, Any]:
    """Write a day by hand ("Spiser ude", "Skolefest"): no dinner is made, so the
    dish's own items leave the list, as when it is deleted."""
    text = " ".join(str(text or "").split())[:120]
    if not text:
        raise _invalid("day_text_required")
    plan, day = _plan_and_day(planner, plan_id, day_date)
    _empty_leftovers(plan, day)
    _empty(day)
    day.update(dish=text, type=TEXT_TYPE, mealie=None, makes_leftovers=False)
    await async_sync(planner, plan)
    await _async_changed(planner, plan)
    return plan


async def async_set_leftovers(
    planner: MealPlanner, plan_id: str, day_date: str, source_date: str | None = None
) -> dict[str, Any]:
    """Make a day a leftovers day: the rest of an earlier day's dinner.

    ``source_date``: the day the food is from (default: the nearest day before
    with a dinner). The day's own dish and its own items leave the list, and
    the food day is cooked for that day too (its recipe's amounts and the list grow).
    """
    plan, day = _plan_and_day(planner, plan_id, day_date)
    sources = [d for d in plan["days"] if d["date"] < day["date"] and _is_cooked(d)]
    if source_date:
        source = next((d for d in sources if d["date"] == source_date), None)
    else:
        source = sources[-1] if sources else None
    if source is None:
        raise _invalid("leftovers_no_source")
    if day.get("uses_leftovers_from") == source["date"]:
        return plan
    _empty_leftovers(plan, day)
    _empty(day)
    day.update(
        type="rester",
        uses_leftovers_from=source["date"],
        dish=leftovers_dish(str(source["dish"])),
        mealie=None,
        servings=source.get("servings"),
    )
    await planner._async_recipe(day, plan)
    await async_sync(planner, plan)
    await _async_changed(planner, plan)
    return plan


async def async_set_people(
    planner: MealPlanner, plan_id: str, day_date: str, people: int
) -> dict[str, Any]:
    """How many eat on a day ("8 på lørdag"): the dinner's amounts follow, also when it is
    eaten as leftovers that day, and the list with them. A guest counts as an adult; fewer
    than the household is a share of it."""
    plan, day = _plan_and_day(planner, plan_id, day_date)
    settings = planner.store.settings
    follow_dinners(plan, settings)  # the amounts as they are, known to be for those before
    people = max(1, min(40, people))
    if people == (len(settings["household"]) or 2):
        day.pop("people", None)
    else:
        day["people"] = people  # what the family said; the household may change (needs.py)
    await async_sync(planner, plan)
    await _async_changed(planner, plan)
    return plan


async def async_say_home(
    planner: MealPlanner, plan_id: str, name: str, have: bool
) -> dict[str, Any]:
    """The answer to "Tjek hjemme": the family has it, or it goes on the list, as much as the
    dishes say. A dish chosen later that uses it is a new question."""
    plan = planner.store.get_plan(plan_id)
    if plan is None:
        raise _invalid("plan_not_found")
    row = next((r for r in plan.get("check_home") or [] if r["name"] == name), None)
    if row is None:
        raise _invalid("line_not_found")
    if not have:
        line = _new_line(
            name[:1].upper() + name[1:],
            name,
            line_category(name),
            added=False,
            at_home=row.get("kind") or name,  # "mel (glutenfri)" is kept for the flour
        )
        if total := _sum_amounts(row["amounts"]):
            line.update(amount=total[0], unit=total[1])
        await planner._async_match(line, planner.price_time(date.fromisoformat(plan["start_date"])))
        plan["shopping"].append(line)
    said = plan.setdefault("home_said", {})
    said[name] = sorted({*(said.get(name) or []), *(row.get("dishes") or [])})
    await async_sync(planner, plan)
    await planner.store.async_save()
    planner._notify()
    return plan


# ------------------------------------------------------------------ moving a dish

# What belongs to the date, not to the dinner: it stays when dinners change places.
_DATE_KEYS = ("date", "weekday", "mealie_entry", "people")


def _move_problems(plan: dict[str, Any]) -> set[tuple[str, str]]:
    """What is wrong with the order of a plan's days: (problem, dish) pairs."""
    problems: set[tuple[str, str]] = set()
    for day in plan["days"]:
        source = day.get("uses_leftovers_from")
        if source and source >= day["date"]:
            problems.add(("move_leftovers", str(day.get("dish"))))
        uses = {u.lower() for u in day.get("uses") or []}
        for line in plan.get("shopping") or []:
            buy_from = str(line.get("buy_from") or "")[:10]
            if buy_from and day["date"] < buy_from and line["name"].lower() in uses:
                problems.add(("move_offer", str(day.get("dish"))))
    return problems


async def async_move_day(
    planner: MealPlanner, plan_id: str, day_date: str, direction: str
) -> dict[str, Any]:
    """Swap a day's dinner with the day before ("up") or after ("down").

    Leftovers never come before the day the food is made, a dish built on an
    offer that starts on thursday isn't moved before it, and days that have
    passed stay as they were.
    """
    plan, day = _plan_and_day(planner, plan_id, day_date)
    step = -1 if direction == "up" else 1
    other_date = (date.fromisoformat(day_date) + timedelta(days=step)).isoformat()
    other = next((d for d in plan["days"] if d["date"] == other_date), None)
    if other is None:
        raise _invalid("move_edge")
    if min(day_date, other_date) < dt_util.now().date().isoformat():
        raise _invalid("move_past")
    saved = copy.deepcopy(plan["days"])
    before = _move_problems(plan)
    moved = {k: v for k, v in day.items() if k not in _DATE_KEYS}
    staying = {k: v for k, v in other.items() if k not in _DATE_KEYS}
    for target, content in ((day, staying), (other, moved)):
        for key in [k for k in target if k not in _DATE_KEYS]:
            del target[key]
        target.update(content)
    # Leftovers follow the dinner they are from.
    swap = {day_date: other_date, other_date: day_date}
    for d in plan["days"]:
        if d.get("uses_leftovers_from") in swap:
            d["uses_leftovers_from"] = swap[d["uses_leftovers_from"]]
    # Only what the move breaks counts: a plan the AI made a little wrong can still be moved.
    if new := sorted(_move_problems(plan) - before):
        plan["days"] = saved
        raise _invalid(new[0][0])
    await async_sync(planner, plan)
    await _async_changed(planner, plan)
    return plan


# ------------------------------------------------------------------ lines


async def async_review_line(
    planner: MealPlanner,
    plan_id: str,
    line_id: str,
    action: str,
    product_id: int | None = None,
    shown: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """The family's answer to a line: keep the product (and use it for this
    ingredient from now on), choose another, leave the line out as the wrong
    product (and not take it for the ingredient again), leave it out because
    it is in the house already (nothing learned), take it back in, or forget
    the choice remembered for the ingredient.

    ``shown``: the product and the reasons on the family's screen ({for, why}). A yes to
    something they can't have is for that; the line may have changed since ("unkeep"
    takes the yes back)."""
    if action == "choose":
        if product_id is None:
            raise _invalid("product_required")
        return await async_edit_line(planner, plan_id, line_id, product_id=product_id)
    plan = planner.store.get_plan(plan_id)
    if plan is None:
        raise _invalid("plan_not_found")
    line = next((item for item in plan["shopping"] if item.get("id") == line_id), None)
    if line is None:
        raise _invalid("line_not_found")
    know_lines(plan, planner.store.settings)
    key = choice_key(line)
    product = line.get("product") or {}
    if action != "forget":
        for said in ("covers", "beside"):
            line.pop(said, None)  # said anew: about the dinners it is for now
        line.pop("cleared", None)
    shop = shop_of(planner)
    if action == "keep" and not as_shown(line, shown, shop):
        raise _invalid("unsafe_changed", item=str(line["name"]), why=", ".join(line["unsafe"]))
    if action == "unkeep":
        unheard(line, planner.store.settings, (line.get("unsafe_ok") or {}).get("heard") or [])
        take_back(line, planner.store.approved)
        line.pop("reviewed", None)
    elif action == "keep":
        line["reviewed"] = True
        line.pop("skipped", None)
        told = heard(line, planner.store.settings) if line.get("unsafe") else []
        approve(line, planner.store.approved, shop)
        if told and line.get("unsafe_ok"):
            line["unsafe_ok"]["heard"] = told  # chosen anew, knowing the allergies now
        if product.get("id") and not line.get("must_have") and not line.get("added"):
            line["product_id"] = product["id"]  # chosen: not matched again at 02:00
            await planner.store.async_remember_choice(
                key, planner.shop, int(product["id"]), str(product.get("name") or line["name"])
            )
    elif action == "skip":
        line["reviewed"] = True
        line["skipped"] = True
        line.pop("have", None)
        await planner.async_unlist([line], plan)
        if product.get("id"):
            await planner.store.async_reject_product(key, planner.shop, int(product["id"]))
    elif action == "have":
        # In the house already: left out this time, and nothing is learned from it.
        if line.get("skipped") and not line.get("have") and product.get("id"):
            await planner.store.async_unreject_product(key, planner.shop, int(product["id"]))
        line["reviewed"] = True
        line["skipped"] = True
        line["have"] = True
        await planner.async_unlist([line], plan)
    elif action == "unskip":
        if line.get("skipped") and not line.get("have") and product.get("id"):
            await planner.store.async_unreject_product(key, planner.shop, int(product["id"]))
        line.pop("skipped", None)
        line.pop("reviewed", None)
        line.pop("have", None)
    elif action == "forget":
        for known in {key, broad_choice_key(line)} - {""}:
            await planner.store.async_forget_choice(known, planner.shop)
        line.pop("remembered", None)
        line.pop("reviewed", None)
        if line.get("note") == "Jeres valg fra en tidligere madplan":
            line["note"] = None
    else:
        raise _invalid("unknown_action", action=action)
    await async_sync(planner, plan)
    await planner.store.async_save()
    planner._notify()
    return plan


async def async_edit_line(
    planner: MealPlanner,
    plan_id: str,
    line_id: str,
    *,
    delete: bool = False,
    packages: int | None = None,
    product_id: int | None = None,
    bought: bool | None = None,
) -> dict[str, Any]:
    """Delete a shopping line, tick it off, change how many, or put another REMA product on it.

    A line changed by hand keeps its product: it is not matched again at 02:00.
    """
    plan = planner.store.get_plan(plan_id)
    if plan is None:
        raise _invalid("plan_not_found")
    line = next((item for item in plan["shopping"] if item.get("id") == line_id), None)
    if line is None:
        raise _invalid("line_not_found")
    know_lines(plan, planner.store.settings)
    if (
        (packages is not None or product_id is not None)
        and (line.get("sent") or line.get("sending"))
        and not line.get("buy_at")
    ):
        # On the shop's list already (also: sent from another phone meanwhile): changed there.
        raise _invalid("line_sent")
    if delete:
        take_off(plan, line)
        plan["shopping"] = [item for item in plan["shopping"] if item is not line]
        await planner.async_unlist([line], plan)
    elif bought is not None:
        line["bought"] = bought
    elif product_id is not None:
        day = line.get("buy_from")
        at = (
            noon(date.fromisoformat(day))
            if day
            else planner.price_time(date.fromisoformat(plan["start_date"]))
        )
        try:
            products = await planner.client.async_get_products([product_id], at)
        except RemaError as err:
            raise HomeAssistantError(str(err)) from err
        if not products:
            raise _invalid("product_not_found")
        product = products[0]
        spec = line_spec(line)
        own_number = packages or line.get("packages_set") or line.get("added")
        count = int(
            (packages or line.get("packages") or 1)
            if own_number
            else line_packages(line, product, spec.piece_g)
        )
        previous = (line.get("product") or {}).get("id")
        planner._apply(line, product, max(1, min(99, count)))
        line.update(product_id=product.id, avis_item=None, note=None)
        for key in ("price_source", "alternatives", "skipped"):
            line.pop(key, None)
        line["reviewed"] = True
        settle(line)
        # Chosen by hand: the product the family wants for this ingredient from now on.
        if not line.get("must_have") and not line.get("added"):
            await planner.store.async_remember_choice(
                choice_key(line, spec), planner.shop, product.id, product.name, previous
            )
    elif packages is not None:
        count = max(1, min(99, packages))
        line["packages"] = count
        line["packages_set"] = count  # the family's amount: the plan's changes keep it
        line.pop("covers", None)
        item = line.get("product") or line.get("avis_item") or {}
        price = item.get("price")
        line["cost"] = round(count * price, 2) if price else None
        if line.get("product"):
            line["product_id"] = line["product"]["id"]  # keep it as chosen
    await async_sync(planner, plan)
    await planner.store.async_save()
    planner._notify()
    return plan


async def async_set_left(
    planner: MealPlanner, plan_id: str, line_id: str, left: float
) -> dict[str, Any]:
    """How much of a weekly item used by the week is left: only the rest is bought.

    All of it left: the line is left out (Har det), and comes back when less is.
    """
    plan = planner.store.get_plan(plan_id)
    if plan is None:
        raise _invalid("plan_not_found")
    line = next((item for item in plan["shopping"] if item.get("id") == line_id), None)
    if line is None or not line.get("use_mode"):
        raise _invalid("line_not_found")
    if line.get("sent"):
        raise _invalid("line_sent")
    total = float(line.get("use_total") or line.get("amount") or 0)
    left = max(0.0, min(float(left), total))
    line["left"] = round(left, 3)
    wanted = round(total - left, 3)
    if wanted <= 0:
        line.update(skipped=True, have=True, reviewed=True)
        line["amount"] = 0
    else:
        for key in ("skipped", "have"):
            line.pop(key, None)
        line["amount"] = wanted
        item = line.get("product") or {}
        size = package_size(item.get("underline"))
        base = to_base(wanted, line.get("unit"))
        if base and base[0] == "pack":
            count = math.ceil(base[1] - 0.05)
        elif base and size and size[0] == base[0] and size[1] > 0:
            count = math.ceil(base[1] / size[1] - 0.05)
        else:
            count = int(line.get("packages") or 1)
        line["packages"] = max(1, min(99, count))
        price = item.get("price")
        line["cost"] = round(line["packages"] * price, 2) if price else None
    update_total(plan)
    await planner.store.async_save()
    planner._notify()
    return plan
