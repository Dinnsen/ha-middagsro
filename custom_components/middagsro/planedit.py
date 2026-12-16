"""Changes to a meal plan after it is made.

- Swap one dish for another (the AI suggests three), with its shopping items
  and recipe.
- The basic items (pantry) the recipes use, which are not on the shopping
  list, and putting one on it after all.
- Adding a REMA product found by searching, and removing an added item.
"""

from __future__ import annotations

import copy
from datetime import date, datetime, timedelta
import json
import logging
import math
import re
from typing import Any
import uuid

from homeassistant.exceptions import HomeAssistantError
from homeassistant.util import dt as dt_util

from .amounts import package_size
from .api import Offer, RemaError
from .dishes import TEXT_TYPE, is_cooked, matches_any
from .ingredients import spec_for
from .matching import choice_key, named_apart, noon
from .mealie import MealieError
from .mealplan import (
    ALLERGY_DA,
    AVOID_DA,
    WEEKDAYS_DA,
    MealPlanner,
    _failed,
    _household_lines,
    _invalid,
    _names_match,
    _tokens,
    fit_amounts,
    late_offers,
    line_packages,
    line_spec,
    nutrition_target,
    plan_total,
    put_exact_products,
    recipe_factor,
    rule_lines,
    to_base,
)
from .recipes import (
    async_save_recipe,
    disliked_names,
    favorite_recipe,
    find_recipe,
    ingredient_texts,
    prompt_recipes,
    recipe_from_day,
)
from .safety import approve
from .words import _uses_item, pantry_words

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
    return plan, day


def cooked_day(plan: dict[str, Any], day: dict[str, Any]) -> dict[str, Any]:
    """The day a dish is cooked: for a leftovers day, the day it is from."""
    source = day.get("uses_leftovers_from")
    if not source and day.get("type") != "rester":
        return day
    found = next((d for d in plan["days"] if d["date"] == source), None)
    if found is None:
        found = next(
            (
                d
                for d in reversed(plan["days"])
                if d["date"] < day["date"]
                and not d.get("uses_leftovers_from")
                and d.get("type") != "rester"
            ),
            None,
        )
    return found or day


def is_leftovers_day(day: dict[str, Any]) -> bool:
    """A day that eats the leftovers of another day's dinner."""
    return bool(day.get("uses_leftovers_from")) or day.get("type") == "rester"


def release_source(plan: dict[str, Any], day: dict[str, Any]) -> dict[str, Any] | None:
    """A leftovers day stops being one: the day its food was from no longer makes
    a double portion, unless another day still eats the leftovers. Returns that
    day when it changed."""
    if not is_leftovers_day(day):
        return None
    source = cooked_day(plan, day)
    day["uses_leftovers_from"] = None
    if source is day:
        return None
    still = any(
        other is not day and other.get("uses_leftovers_from") == source["date"]
        for other in plan["days"]
    )
    if still or not source.get("makes_leftovers"):
        return None
    source["makes_leftovers"] = False
    return source


def leftovers_dish(dish: str) -> str:
    return f"Rester af {dish[:1].lower()}{dish[1:]}"


def update_total(plan: dict[str, Any]) -> None:
    """The plan's price after a change, and whether it is over budget."""
    plan["total"] = plan_total(plan["shopping"])
    budget = plan.get("budget")
    plan["over_budget"] = bool(budget) and plan["total"] > budget


async def _async_offers(planner: MealPlanner, plan: dict[str, Any]) -> list[Offer]:
    """The offers of the avis the plan is built on (none if it can't be read)."""
    catalog = plan.get("catalog") or {}
    if not catalog.get("id"):
        return []
    try:
        return await planner.client.async_get_offers(catalog["id"])
    except RemaError as err:
        _LOGGER.debug("Could not load the offers for the plan: %s", err)
        return []


def _rules(settings: dict[str, Any], weekday: bool) -> list[str]:
    """The family's rules that a dish must follow."""
    out: list[str] = []
    allergies = [ALLERGY_DA[a] for a in settings["allergies"]]
    if settings["allergies_other"].strip():
        allergies.append(settings["allergies_other"].strip())
    if allergies:
        out.append(f"- Allergier – må ALDRIG indgå: {', '.join(allergies)}.")
    avoid = [AVOID_DA[a] for a in settings["avoid"]]
    if settings["avoid_other"].strip():
        avoid.append(settings["avoid_other"].strip())
    if avoid:
        out.append(f"- Undgå helt: {', '.join(avoid)}.")
    if settings["disliked_dishes"]:
        out.append("- Familien kan ikke lide: " + "; ".join(settings["disliked_dishes"]) + ".")
    if weekday:
        out.append(f"- Højst {settings['max_cook_minutes_weekday']} minutters aktiv tilberedning.")
    if settings["wishes"].strip():
        out.append(f"- Ønsker: {settings['wishes'].strip()}")
    out += rule_lines(settings)
    if target := nutrition_target(settings):
        out.append(f"- Næring: {target}.")
    return out


def _offer_lines(offers: list[Offer], when: date, late: dict[int, date]) -> list[str]:
    """The avis's offers that can be bought for a dish on a day, as "o<i> | ..." lines."""
    lines = []
    for idx, offer in enumerate(offers):
        starts = late.get(idx)
        if starts and starts > when:
            continue
        price = f"{offer.price:g} kr." if offer.price is not None else "?"
        lines.append(f"o{idx} | {offer.heading} | {price} | {offer.quantity or ''}".rstrip(" |"))
    return lines


def _describe(line: dict[str, Any]) -> str:
    text = str(line["name"])
    if line.get("amount") and line.get("unit") and line["unit"] != "pk":
        text += f" ({line['amount']:g} {line['unit']})"
    return text


# ------------------------------------------------------------------ the list follows the plan


def _key(name: str) -> str:
    return spec_for(name).key


def resolve_uses(plan: dict[str, Any], day: dict[str, Any]) -> tuple[list[str], list[str]]:
    """The shopping lines a dish's items are, by name or by what the thing is
    ("KYLLINGEBRYSTFILET" is the line "Kyllingebryst"), and the items that are
    on no line."""
    lines = plan["shopping"]
    by_name = {str(line["name"]).lower(): line for line in lines}
    resolved: list[str] = []
    missing: list[str] = []
    for name in day.get("uses") or []:
        line = by_name.get(str(name).lower())
        if line is None:
            key = _key(str(name))
            line = next(
                (
                    candidate
                    for candidate in lines
                    if (candidate.get("key") or _key(candidate["name"])) == key
                    and not named_apart(candidate["name"], str(name))
                ),
                None,
            )
        if line is None:
            missing.append(str(name))
        elif line["name"] not in resolved:
            resolved.append(line["name"])
    return resolved, missing


async def async_sync_shopping(planner: MealPlanner, plan: dict[str, Any]) -> list[dict[str, Any]]:
    """Make the shopping list follow the plan after a day was changed by hand.

    Every dinner's items are on the list (an item the AI named but left off is
    added), lines no dinner uses any more leave it (not the family's own: weekly
    items, added items, items already sent or bought elsewhere), and the amounts
    follow the recipes (down as well as up, unless set by hand). Only for plans
    whose dishes say which items they use. Returns the lines removed.
    """
    cooked = [d for d in plan["days"] if is_cooked(d)]
    if not cooked or not all("uses" in d for d in cooked):
        return []
    pantry = pantry_words(planner.store.settings["pantry"])
    new_lines: list[dict[str, Any]] = []
    for day in cooked:
        resolved, missing = resolve_uses(plan, day)
        # The recipe's basic items (salt, karry ...): the family has them.
        basic = [
            text.lower()
            for ingredient in day.get("ingredients") or []
            if ingredient.get("basic")
            for text in (
                str(ingredient.get("name") or ""),
                str((ingredient.get("product") or {}).get("name") or ""),
            )
            if text
        ]
        for name in missing:
            if any(_uses_item(item, name) for item in pantry) or any(
                text in name.lower() for text in basic
            ):
                continue  # the family has it
            line = planner._clean_line({"name": name, "search": name, "category": "Andet"})
            if line is None:
                continue
            plan["shopping"].append(line)
            new_lines.append(line)
            resolved.append(line["name"])
        day["uses"] = resolved
    used = {str(name).lower() for d in cooked for name in d["uses"]}
    removed = [
        line
        for line in plan["shopping"]
        if str(line["name"]).lower() not in used
        and not (
            line.get("must_have")
            or line.get("added")
            or line.get("sent")
            or line.get("pantry")
            or line.get("bought")
            or line.get("freezer_taken")
        )
    ]
    if removed:
        plan["shopping"] = [line for line in plan["shopping"] if line not in removed]
    if new_lines:
        offers = await _async_offers(planner, plan)
        first = date.fromisoformat(plan["start_date"])
        await planner._async_price_lines(
            new_lines, offers, planner.price_time(first), late_offers(offers, first)
        )
    fit_amounts(plan, lower=True)
    update_total(plan)
    return removed


async def async_sync_plan(planner: MealPlanner, plan_id: str) -> dict[str, Any]:
    """Put the plan's shopping list right by hand (and take removed items off the shop's list)."""
    plan = planner.store.get_plan(plan_id)
    if plan is None:
        raise _invalid("plan_not_found")
    removed = await async_sync_shopping(planner, plan)
    await planner.async_unlist(removed)
    await planner.store.async_save()
    planner._notify()
    return plan


# ------------------------------------------------------------------ swapping


def build_swap_prompt(
    *,
    settings: dict[str, Any],
    plan: dict[str, Any],
    day: dict[str, Any],
    offer_lines: list[str],
    mealie: list[dict[str, Any]] | None = None,
    own: list[dict[str, Any]] | None = None,
    earlier: list[str] | None = None,
    shop: str = "REMA 1000",
    vegetarian: bool = False,
) -> str:
    """Ask the AI for three other dishes for a day."""
    when = date.fromisoformat(day["date"])
    others = [
        d["dish"]
        for d in plan["days"]
        if d["date"] != day["date"] and d.get("uses_leftovers_from") != day["date"]
    ]
    out = [
        f"Du er en erfaren dansk madplanlægger. Familien handler i {shop}.",
        (
            f"Familien mangler aftensmad {WEEKDAYS_DA[when.weekday()]} {day['date']}. "
            "Foreslå TRE retter, der er forskellige fra hinanden."
        )
        if day.get("type") in NO_DISH
        else (
            f"Familien vil skifte aftensmaden {WEEKDAYS_DA[when.weekday()]} {day['date']}: "
            f"{day['dish']}. Foreslå TRE andre retter, der er forskellige fra hinanden."
        ),
        "",
        "HUSSTAND:",
        *_household_lines(settings),
        "",
        "KRAV:",
        *_rules(settings, when.weekday() < 5),
        "- Ikke de andre retter i ugen: " + "; ".join(others) + ".",
    ]
    if earlier:
        out.append(
            "- Heller ikke retter fra de seneste uger, eller varianter af dem: "
            + "; ".join(earlier)
            + "."
        )
    if day.get("makes_leftovers"):
        out.append("- Retten laves i dobbelt portion; resten spises en anden dag.")
    if vegetarian:
        out.append("- Alle tre retter SKAL være vegetarretter (intet kød og ingen fisk).")
    elif day.get("type") == "vegetar":
        out.append("- Gerne en vegetarret, da den gamle var det.")
    if offer_lines:
        out += [
            "",
            f"Brug gerne ugens tilbud i {shop} (id | vare | pris | mængde):",
            *offer_lines,
        ]
    if mealie:
        out += [
            "",
            "Familiens egne opskrifter i Mealie – foreslå gerne dem, der passer (skriv deres id "
            "i mealie, og brug opskriftens navn som dish):",
            *(f"{r['slug']} | {r['name']}" for r in mealie),
        ]
    if own:
        out += [
            "",
            "Fra familiens opskriftssamling (retter de synes om, ❤️ = favorit) – foreslå gerne "
            "en, der passer (skriv dens id i recipe_id, og brug opskriftens navn som dish):",
            *(f"{r['id']} | {'❤️ ' if r['favorite'] else ''}{r['name']}" for r in own),
        ]
    out += [
        "",
        "SVARFORMAT: Svar KUN med gyldig JSON uden markdown, præcis sådan:",
        json.dumps(
            {
                "options": [
                    {
                        "dish": "Kyllingewok med nudler og broccoli",
                        "type": "normal | vegetar",
                        "active_minutes": 20,
                        "total_minutes": 25,
                        "why": "Én kort sætning, fx hvilket tilbud den bruger",
                        "mealie": None,
                        "recipe_id": None,
                    }
                ]
            },
            ensure_ascii=False,
        ),
    ]
    return "\n".join(out)


def build_swap_items_prompt(
    *,
    settings: dict[str, Any],
    plan: dict[str, Any],
    day: dict[str, Any],
    dish: str,
    offer_lines: list[str],
    known_uses: bool,
    ingredients: list[str] | None = None,
    shop: str = "REMA 1000",
) -> str:
    """Ask the AI for the shopping items of the new dish."""
    others = [
        d["dish"]
        for d in plan["days"]
        if d["date"] != day["date"]
        and not d.get("uses_leftovers_from")
        and d.get("type") != "rester"
    ]
    servings = int(day.get("servings") or 4)
    out = [
        f"Du er en erfaren dansk madplanlægger. Familien handler i {shop}.",
        f'Aftensmaden {day["date"]} bliver "{dish}".'
        if day.get("type") in NO_DISH
        else f'Retten "{day["dish"]}" {day["date"]} skiftes ud med "{dish}".',
        f"Den skal laves til {servings} personer"
        + (" i dobbelt portion (rester en anden dag)." if day.get("makes_leftovers") else "."),
        "",
        "HUSSTAND:",
        *_household_lines(settings),
        "",
        "Indkøbslisten har nu: " + ", ".join(_describe(line) for line in plan["shopping"]) + ".",
        f"Ugens andre retter: {'; '.join(others)}.",
        f"Basisvarer familien har (skal IKKE på listen): {settings['pantry'].strip() or 'salt og peber'}.",
        "",
        "Svar med:",
        "- add: de varer, der skal købes til den nye ret (navn, mængde som tal, enhed g/kg/ml/l "
        "eller pk/stk, søgeord til REMA's varesøgning, kategori og evt. tilbuddets id). Står en "
        "vare allerede på listen, og skal der mere til, så skriv kun den ekstra mængde.",
        "- uses: navnene på ALLE de varer fra listen og fra add, som den nye ret bruger.",
        "Brug de nemmeste hverdagsvarer (hakkede tomater på dåse til kødsovs, ikke friske tomater).",
        *([f"Familiens egen opskrift bruger: {', '.join(ingredients)}."] if ingredients else []),
        *(
            [
                "Står der en REMA-vare i parentes, så brug den vares navn som søgeord – det er "
                "den vare, opskriften er lavet til. Basisvarer kommer kun på listen, hvis "
                "familien ikke har dem."
            ]
            if ingredients and any("(REMA-vare:" in i for i in ingredients)
            else []
        ),
    ]
    if not known_uses:
        out.append(
            "- remove: navnene på de varer på listen, som KUN blev købt til den gamle ret "
            "(ikke varer, som ugens andre retter også bruger)."
        )
    if offer_lines:
        out += ["", "Ugens tilbud (id | vare | pris | mængde):", *offer_lines]
    out += [
        "",
        "SVARFORMAT: Svar KUN med gyldig JSON uden markdown, præcis sådan:",
        json.dumps(
            {
                "add": [
                    {
                        "name": "Kyllingebryst",
                        "amount": 600,
                        "unit": "g",
                        "search": "kyllingebryst",
                        "category": "Kød",
                        "offer": "o4",
                    }
                ],
                "uses": ["Kyllingebryst", "Broccoli"],
                "remove": ["Lasagneplader"],
            },
            ensure_ascii=False,
        ),
    ]
    return "\n".join(out)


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
        "mealie": str(raw["mealie"])[:200] if raw.get("mealie") else None,
        "recipe_id": str(raw["recipe_id"])[:40] if raw.get("recipe_id") else None,
    }


async def _async_mealie_list(planner: MealPlanner) -> list[dict[str, Any]]:
    """The family's recipes in Mealie (names), when the plan should start from them."""
    if not (planner.store.settings["mealie_recipes"] and planner.mealie.available):
        return []
    try:
        return [
            {"slug": r["slug"], "name": r.get("name") or r["slug"]}
            for r in await planner.mealie.async_summaries()
        ][:150]
    except MealieError as err:
        _LOGGER.debug("Could not read the recipes in Mealie: %s", err)
        return []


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
    """Three other dishes for a day (or, with leftovers="source", for the day a
    leftovers day is from)."""
    plan, picked = _plan_and_day(planner, plan_id, day_date)
    day, detach = _target(plan, picked, leftovers)
    if detach:  # asked as a day without a dish: nothing of it to replace
        day = {**day, "type": EMPTY_TYPE, "dish": "", "makes_leftovers": False}
    if not planner.ai_available():
        raise _invalid("no_ai_task")
    offers = await _async_offers(planner, plan)
    when = date.fromisoformat(day["date"])
    late = late_offers(offers, date.fromisoformat(plan["start_date"]))
    mealie = await _async_mealie_list(planner)
    earlier = planner.store.recent_dishes(
        date.fromisoformat(plan["start_date"]), planner.store.settings["no_repeat_weeks"]
    )
    recent = [d["dish"] for d in plan["days"]] + earlier
    own = prompt_recipes(planner.store, recent)
    prompt = build_swap_prompt(
        settings=_with_dislikes(planner),
        plan=plan,
        day=day,
        offer_lines=_offer_lines(offers, when, late),
        mealie=mealie,
        own=own,
        earlier=earlier,
        shop=planner.shop,
        vegetarian=vegetarian,
    )
    raw = await planner._async_ask_ai(prompt, "REMA 1000 andre retter")
    options = [o for o in (_clean_option(item) for item in raw.get("options") or []) if o]
    known = {r["slug"] for r in mealie}
    ours = {r["id"] for r in own}
    for option in options:
        if option["mealie"] not in known:
            option["mealie"] = None
        if option["recipe_id"] not in ours:
            option["recipe_id"] = None
    # A suggestion the family had in the last weeks is no suggestion.
    avoid = [
        d["dish"] for d in plan["days"] if d["date"] != day["date"] and d is not picked
    ] + earlier
    fresh = [o for o in options if matches_any(o["dish"], avoid) is None]
    options = (fresh or options)[:3]
    if not options:
        raise _failed("swap_failed", error="AI'en kom ikke med nogen forslag")
    return {
        "plan_id": plan["id"],
        "date": day["date"],
        "dish": picked["dish"] if detach else day["dish"],
        "options": options,
    }


def _with_dislikes(planner: MealPlanner) -> dict[str, Any]:
    """The settings, with the collection's thumbs-down dishes among the dishes they don't like."""
    settings = planner.store.settings
    return {
        **settings,
        "disliked_dishes": [*settings["disliked_dishes"], *disliked_names(planner.store)],
    }


def _names(items: Any) -> list[str]:
    if not isinstance(items, list):
        return []
    return [str(n).strip()[:200] for n in items if isinstance(n, str) and n.strip()]


async def async_swap_dish(
    planner: MealPlanner,
    plan_id: str,
    day_date: str,
    option: dict[str, Any],
    leftovers: str = "day",
) -> dict[str, Any]:
    """Put another dish on a day: its shopping items, prices and recipe.

    On a leftovers day the dish is cooked that day, and the day the leftovers
    were from no longer makes a double portion (unless leftovers="source": then
    that day's dish is changed, and the leftovers follow it).
    """
    plan, picked = _plan_and_day(planner, plan_id, day_date)
    day, detach = _target(plan, picked, leftovers)
    choice = _clean_option(option)
    if choice is None:
        raise _invalid("swap_failed", error="ingen ret valgt")
    if not planner.ai_available():
        raise _invalid("no_ai_task")
    settings = _with_dislikes(planner)
    offers = await _async_offers(planner, plan)
    first = date.fromisoformat(plan["start_date"])
    late = late_offers(offers, first)
    cooked = [
        d for d in plan["days"] if not d.get("uses_leftovers_from") and d.get("type") != "rester"
    ]
    # Plans from 0.7.0 know every dish's items: the old dish's own are found here.
    known_uses = (
        detach
        or day.get("type") in NO_DISH
        or (bool(day.get("uses")) and all("uses" in d for d in cooked))
    )
    recipe: dict[str, Any] | None = None
    if choice["mealie"]:
        try:
            recipe = await planner.mealie.async_recipe(choice["mealie"])
        except MealieError as err:
            _LOGGER.debug("Could not read %s from Mealie: %s", choice["mealie"], err)
    # The family's own recipe for the dish, when they have one they like.
    own = find_recipe(planner.store, choice["recipe_id"]) or favorite_recipe(
        planner.store, choice["dish"]
    )
    if own is None:
        choice["recipe_id"] = None
    else:
        choice["recipe_id"] = own["id"]
        if own["ingredients"]:
            recipe = {"ingredients": ingredient_texts(own)}
    prompt = build_swap_items_prompt(
        settings=settings,
        plan=plan,
        day={**day, "type": EMPTY_TYPE, "dish": "", "makes_leftovers": False} if detach else day,
        dish=choice["dish"],
        offer_lines=_offer_lines(offers, date.fromisoformat(day["date"]), late),
        known_uses=known_uses,
        ingredients=recipe["ingredients"] if recipe else None,
        shop=planner.shop,
    )
    raw = await planner._async_ask_ai(prompt, "REMA 1000 ny ret")

    if detach:
        # Leftovers no more: a day of its own, and the food day cooks one portion.
        release_source(plan, day)
        _empty(day)
    # The old dish's own items leave the list (a deleted dish has none left).
    if day.get("type") in NO_DISH:
        remove: set[str] = set()
    elif known_uses:
        others = {name.lower() for d in cooked if d is not day for name in d.get("uses") or []}
        remove = {n.lower() for n in day.get("uses") or []} - others
    else:
        remove = {n.lower() for n in _names(raw.get("remove"))}
    gone = [
        line
        for line in plan["shopping"]
        if not (line.get("must_have") or line.get("added")) and line["name"].lower() in remove
    ]
    plan["shopping"] = [line for line in plan["shopping"] if line not in gone]
    await planner.async_unlist(gone)

    # The new dish's items: more of one already on the list, or a new line.
    new_lines: list[dict[str, Any]] = []
    for item in raw.get("add") or []:
        line = planner._clean_line(item)
        if line is None:
            continue
        same = next(
            (
                existing
                for existing in plan["shopping"]
                if existing["name"].lower() == line["name"].lower()
                and existing.get("unit") == line["unit"]
                and not existing.get("must_have")
                and not existing.get("sent")  # already in the REMA app: buy the extra apart
            ),
            None,
        )
        if same is not None and line["amount"]:
            same["amount"] = (same.get("amount") or 0) + line["amount"]
            new_lines.append(same)
            continue
        plan["shopping"].append(line)
        new_lines.append(line)
    await planner._async_price_lines(new_lines, offers, planner.price_time(first), late)

    day.update(
        dish=choice["dish"],
        type=choice["type"],
        favorite_id=None,
        active_minutes=choice["active_minutes"] or day.get("active_minutes", 0),
        total_minutes=choice["total_minutes"] or day.get("total_minutes", 0),
        uses=_names(raw.get("uses")),
        mealie=choice["mealie"],
        recipe_id=choice["recipe_id"],
    )
    day.pop("new_dish", None)  # chosen by the family: nothing to approve
    if own is not None:
        own["times_planned"] = own.get("times_planned", 0) + 1
        own["last_planned"] = day["date"]
    if own is not None and (
        exact := put_exact_products(plan, day, own, recipe_factor(planner.store.settings, own, day))
    ):
        await planner._async_price_lines(exact, offers, planner.price_time(first), late)
    update_total(plan)
    await planner._async_recipe(day, plan)
    for leftover in plan["days"]:
        if leftover.get("uses_leftovers_from") == day["date"]:
            leftover["dish"] = leftovers_dish(choice["dish"])
            await planner._async_recipe(leftover, plan)
    await planner.async_unlist(await async_sync_shopping(planner, plan))
    update_total(plan)
    await planner.store.async_save()
    await planner.async_mealie_sync(plan)
    planner._notify()
    if day.get("recipe_error"):
        _LOGGER.warning(
            "The recipe for %s could not be written: %s", day["dish"], day["recipe_error"]
        )
    return plan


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
            if _uses_item(item, ing.get("name") or "")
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
    await planner.async_unlist([line for line in plan["shopping"] if line not in kept])
    plan["shopping"] = kept
    update_total(plan)
    await planner.store.async_save()
    planner._notify()


# ------------------------------------------------------------------ days


def _is_cooked(day: dict[str, Any]) -> bool:
    return (
        not day.get("uses_leftovers_from")
        and day.get("type") not in ("rester", *NO_DISH)
        and bool(day.get("dish"))
    )


def _ingredient_lines(plan: dict[str, Any], day: dict[str, Any]) -> set[str]:
    """Shopping lines (ids) a day's recipe uses, by its items or its ingredients' names."""
    lines = [
        line
        for line in plan["shopping"]
        if not line.get("must_have") and not line.get("added") and line.get("id")
    ]
    if "uses" in day:
        wanted = {name.lower() for name in day.get("uses") or []}
        return {line["id"] for line in lines if line["name"].lower() in wanted}
    found: set[str] = set()
    for ing in day.get("ingredients") or []:
        words = set(_tokens(str(ing.get("name") or "")))
        for line in lines:
            name = set(_tokens(line["name"]))
            if name and (name <= words or (words and words <= name)):
                found.add(line["id"])
    return found


def own_lines(plan: dict[str, Any], day: dict[str, Any]) -> set[str]:
    """The shopping lines only this dish uses (not shared with another dish)."""
    others: set[str] = set()
    for other in plan["days"]:
        if other is not day and _is_cooked(other):
            others |= _ingredient_lines(plan, other)
    return _ingredient_lines(plan, day) - others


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


async def async_approve_day(planner: MealPlanner, plan_id: str, day_date: str) -> dict[str, Any]:
    """Say yes to a new dish on the plan: it goes in the collection, its items
    linked to the products the plan found for them, and the list can be sent."""
    plan, day = _plan_and_day(planner, plan_id, day_date)
    if not day.get("new_dish"):
        raise _invalid("day_not_new")
    recipe = recipe_from_day(day)
    ingredients = []
    for raw in recipe["ingredients"]:
        item = dict(raw)
        line = next(
            (
                line
                for line in plan["shopping"]
                if line.get("product") and not line.get("must_have") and _names_match(line, item)
            ),
            None,
        )
        if line is not None:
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


async def async_clear_day(
    planner: MealPlanner, plan_id: str, day_date: str, skip: bool = False
) -> dict[str, Any]:
    """Delete a day's dish (a new one can be chosen later), or skip the day.

    The dish's own items leave the shopping list (and the shop's list, if they
    were sent); its leftovers go with it. A skipped day is kept aside with its
    items, so it can be taken back (:func:`async_restore_day`).
    """
    plan, day = _plan_and_day(planner, plan_id, day_date)
    removed = _take_day_away(plan, day)
    source = day.get("uses_leftovers_from")
    release_source(plan, day)
    if source and skip:
        day["uses_leftovers_from"] = source  # kept aside as it was, for taking it back
    if skip:
        if day.get("mealie_entry"):
            plan.setdefault("skipped_entries", []).append(day["mealie_entry"])
        aside = plan.setdefault("skipped_days", {})
        aside[day["date"]] = {
            "day": copy.deepcopy(day),
            "lines": copy.deepcopy(removed["lines"]),
            "leftovers": removed["leftovers"],
        }
        plan["days"] = [d for d in plan["days"] if d is not day]
        plan["skipped"] = sorted({*(plan.get("skipped") or []), day["date"]})
    else:
        _empty(day)
        day["mealie"] = None
    await planner.async_unlist(removed["lines"])
    await planner.async_unlist(await async_sync_shopping(planner, plan))
    update_total(plan)
    await planner.store.async_save()
    await planner.async_mealie_sync(plan)
    planner._notify()
    return plan


def _take_day_away(plan: dict[str, Any], day: dict[str, Any]) -> dict[str, Any]:
    """Take a day's dish out of the plan: its own items leave the list, and the
    days that eat its leftovers are emptied. Returns {lines, leftovers} as they were."""
    removed = own_lines(plan, day) if _is_cooked(day) else set()
    lines = [line for line in plan["shopping"] if line.get("id") in removed]
    plan["shopping"] = [line for line in plan["shopping"] if line.get("id") not in removed]
    leftovers: dict[str, dict[str, Any]] = {}
    for other in plan["days"]:
        if other is not day and other.get("uses_leftovers_from") == day["date"]:
            leftovers[other["date"]] = copy.deepcopy(other)
            _empty(other)
    return {"lines": lines, "leftovers": leftovers}


async def async_restore_day(planner: MealPlanner, plan_id: str, day_date: str) -> dict[str, Any]:
    """Take a skipped day back: with its dish and items as they were when it was
    skipped (the leftovers days too, if nothing else was chosen for them), or
    empty for a new dish when it was skipped before that was kept."""
    plan = planner.store.get_plan(plan_id)
    if plan is None:
        raise _invalid("plan_not_found")
    if day_date not in (plan.get("skipped") or []):
        raise _invalid("day_not_skipped")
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
        if source := day.get("uses_leftovers_from"):
            # Leftovers again, if the food day still cooks; else a day to fill.
            food = next((d for d in plan["days"] if d["date"] == source), None)
            if food is not None and _is_cooked(food):
                food["makes_leftovers"] = True
            else:
                _empty(day)
                day["mealie"] = None
    else:
        when = date.fromisoformat(day_date)
        day = {"date": day_date, "weekday": WEEKDAYS_DA[when.weekday()], "servings": None}
        _empty(day)
        day["mealie"] = None
    plan["days"] = sorted([*plan["days"], day], key=lambda d: d["date"])
    # Another day that shared its items may have been changed or deleted meanwhile.
    await planner.async_unlist(await async_sync_shopping(planner, plan))
    update_total(plan)
    await planner.store.async_save()
    await planner.async_mealie_sync(plan)
    planner._notify()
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
    removed = _take_day_away(plan, day)
    release_source(plan, day)
    _empty(day)
    day.update(dish=text, type=TEXT_TYPE, mealie=None, makes_leftovers=False)
    await planner.async_unlist(removed["lines"])
    await planner.async_unlist(await async_sync_shopping(planner, plan))
    update_total(plan)
    await planner.store.async_save()
    await planner.async_mealie_sync(plan)
    planner._notify()
    return plan


async def async_set_leftovers(
    planner: MealPlanner, plan_id: str, day_date: str, source_date: str | None = None
) -> dict[str, Any]:
    """Make a day a leftovers day: the rest of an earlier day's dinner.

    ``source_date``: the day the food is from (default: the nearest day before
    with a dinner). The day's own dish and its own items leave the list, and
    the food day is cooked in a double portion (its recipe is made again for
    that, and the list grows to match).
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
    removed = _take_day_away(plan, day)
    release_source(plan, day)
    _empty(day)
    day.update(
        type="rester",
        uses_leftovers_from=source["date"],
        dish=leftovers_dish(str(source["dish"])),
        mealie=None,
        servings=source.get("servings"),
    )
    await planner.async_unlist(removed["lines"])
    await planner._async_recipe(day, plan)
    if not source.get("makes_leftovers"):
        source["makes_leftovers"] = True
        try:
            await planner._async_recipe(source, plan)  # for two dinners
        except HomeAssistantError as err:
            _LOGGER.warning("The recipe for %s could not be made again: %s", source["dish"], err)
    await planner.async_unlist(await async_sync_shopping(planner, plan))
    update_total(plan)
    await planner.store.async_save()
    await planner.async_mealie_sync(plan)
    planner._notify()
    return plan


# ------------------------------------------------------------------ moving a dish

# What belongs to the date, not to the dinner: it stays when dinners change places.
_DATE_KEYS = ("date", "weekday", "mealie_entry")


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
    await planner.store.async_save()
    await planner.async_mealie_sync(plan)
    planner._notify()
    return plan


# ------------------------------------------------------------------ lines


async def async_review_line(
    planner: MealPlanner,
    plan_id: str,
    line_id: str,
    action: str,
    product_id: int | None = None,
) -> dict[str, Any]:
    """The family's answer to a line: keep the product (and use it for this
    ingredient from now on), choose another, leave the line out as the wrong
    product (and not take it for the ingredient again), leave it out because
    it is in the house already (nothing learned), take it back in, or forget
    the choice remembered for the ingredient."""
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
    key = choice_key(line)
    product = line.get("product") or {}
    if action == "keep":
        line["reviewed"] = True
        line.pop("skipped", None)
        approve(line, planner.store.approved)
        if product.get("id") and not line.get("must_have") and not line.get("added"):
            line["product_id"] = product["id"]  # chosen: not matched again at 02:00
            await planner.store.async_remember_choice(
                key, planner.shop, int(product["id"]), str(product.get("name") or line["name"])
            )
    elif action == "skip":
        line["reviewed"] = True
        line["skipped"] = True
        line.pop("have", None)
        await planner.async_unlist([line])
        if product.get("id"):
            await planner.store.async_reject_product(key, planner.shop, int(product["id"]))
    elif action == "have":
        # In the house already: left out this time, and nothing is learned from it.
        if line.get("skipped") and not line.get("have") and product.get("id"):
            await planner.store.async_unreject_product(key, planner.shop, int(product["id"]))
        line["reviewed"] = True
        line["skipped"] = True
        line["have"] = True
        await planner.async_unlist([line])
    elif action == "unskip":
        if line.get("skipped") and not line.get("have") and product.get("id"):
            await planner.store.async_unreject_product(key, planner.shop, int(product["id"]))
        line.pop("skipped", None)
        line.pop("reviewed", None)
        line.pop("have", None)
    elif action == "forget":
        await planner.store.async_forget_choice(key, planner.shop)
        line.pop("remembered", None)
        line.pop("reviewed", None)
        if line.get("note") == "Jeres valg fra en tidligere madplan":
            line["note"] = None
    else:
        raise _invalid("unknown_action", action=action)
    update_total(plan)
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
    if delete:
        plan["shopping"] = [item for item in plan["shopping"] if item is not line]
        await planner.async_unlist([line])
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
        count = packages or (
            line_packages(line, product, spec.piece_g)
            if not line.get("added")
            else int(line.get("packages") or 1)
        )
        previous = (line.get("product") or {}).get("id")
        planner._apply(line, product, max(1, min(99, count)))
        line.update(product_id=product.id, avis_item=None, note=None, confidence="high")
        for key in ("price_source", "alternatives", "skipped"):
            line.pop(key, None)
        line["reviewed"] = True
        # Chosen by hand: the product the family wants for this ingredient from now on.
        if not line.get("must_have") and not line.get("added"):
            await planner.store.async_remember_choice(
                choice_key(line, spec), planner.shop, product.id, product.name, previous
            )
    elif packages is not None:
        count = max(1, min(99, packages))
        line["packages"] = count
        line["packages_set"] = True  # the family's amount: the plan's changes keep it
        item = line.get("product") or line.get("avis_item") or {}
        price = item.get("price")
        line["cost"] = round(count * price, 2) if price else None
        if line.get("product"):
            line["product_id"] = line["product"]["id"]  # keep it as chosen
    update_total(plan)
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
