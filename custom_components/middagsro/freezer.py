"""Separate batch-cooking plans with explicit, per-dish portions."""

from __future__ import annotations

import copy
from datetime import timedelta
import json
import logging
import re
from typing import Any
import uuid

from homeassistant.exceptions import HomeAssistantError
from homeassistant.util import dt as dt_util

from . import candidates as cd
from .dishes import food_conflicts, matches_any
from .inventory import inventory, prompt_items
from .linking import kind_of
from .mealplan import WEEKDAYS_DA, MealPlanner
from .needs import async_sync
from .recipes import recipe_to_day, scale_amount
from .safety import WHAT, rules_of
from .structures import schema_library, swap_structure
from .week import Answer, Dish, Slot, Solver, Week
from .wishes import read_note
from .words import is_tap_water

_LOGGER = logging.getLogger(__name__)


def build_prompt(settings: dict[str, Any], count: int, note: str) -> str:
    """Request complete base recipes, never household or percentage scaling."""
    return (
        f"Lav en fryserplan med præcis {count} forskellige retter til én fælles maddag. "
        "Hver opskrift skal være til præcis 4 portioner. Brug IKKE husstandens størrelse "
        "eller portionsprocent. Brugeren vælger bagefter portioner pr. ret. "
        "Vælg retter hvor sovsen/gryderetten kan fryses for sig og serveres med friskkogt "
        "pasta, ris eller andet tilbehør. Medtag KUN selve fryserrettens ingredienser og "
        "fremgangsmåde, IKKE ris/pasta eller andet separat tilbehør i ingredienslisten. "
        "Skriv forslag til tilbehør i tip. Væsken må gerne omfatte vand. "
        "Angiv alle mængder i ingredients.amount (fx '400 g', '2 stk', '1 dl'). "
        "Alle mængder i instruktionerne skal henvise til ingredienslisten; skriv ikke "
        "faste gram/antal/portioner i steps eller tip, da opskriften senere skaleres. "
        "Giv komplette trin til madlavningen på dansk. "
        f"Må ALDRIG indgå: {', '.join(WHAT[rule] for rule in rules_of(settings)) or 'intet særligt'}. "
        f"Andre allergier: {settings.get('allergies_other', '')}. "
        f"Andet I undgår: {settings.get('avoid_other', '')}. "
        f"Ønsker til maden: {settings.get('wishes', '')}. "
        f"Familiens faste ønsker: {json.dumps(settings.get('rules', []), ensure_ascii=False)}. "
        f"Ønsker til fryserplanen: {note[:2000]}. "
        + prompt_items(settings.get("_freezer_inventory") or [])
        + 'Svar KUN JSON: {"days":[{"dish":"Kødsovs","servings":4,'
        '"ingredients":[{"name":"Hakket oksekød","amount":"400 g"}],'
        '"steps":[{"text":"Brun kødet.","minutes":5}],'
        '"active_minutes":20,"total_minutes":60,"tip":"Server med friskkogt pasta."}]}.'
    )


async def _price(planner: MealPlanner, plan: dict[str, Any], fresh: list[str]) -> None:
    """The list follows the dishes' portions; what the family said about it stays."""
    await async_sync(planner, plan, new_days=fresh)
    plan.pop("missing_products", None)


# What is cooked on the day it is eaten, not frozen with the dish.
_FRESH = frozenset(
    {"ris", "pasta", "spaghetti", "nudler", "risnudler", "bulgur", "couscous", "quinoa", "salat",
     "brød", "rugbrød", "baguette", "naanbrød", "pitabrød", "tortilla", "agurk", "cherrytomater"}
)  # fmt: skip
_FREEZES = frozenset({"gryde", "suppe", "fars", "pasta"})


def freezable(dish: Dish) -> bool:
    """Is a dish as good from the freezer: stews, soups, sauces and meatballs, not fish,
    salads or anything fried?"""
    if dish.form not in _FREEZES or dish.protein in ("fisk", "skaldyr"):
        return False
    return dish.form != "pasta" or bool(
        re.search(r"lasagne|kødsovs|bolognese|ragu", dish.name.lower())
    )


def batch_recipe(dish: Dish) -> dict[str, Any]:
    """The part of a recipe that is frozen, for four; what is cooked fresh is in the tip."""
    whole = "lasagne" in dish.name.lower()  # its pasta is in it
    left: list[str] = []
    kept = []
    for item in dish.recipe["ingredients"]:
        kind = kind_of(str(item["name"]))
        if not whole and (kind in _FRESH or (dish.form == "fars" and kind == "kartofler")):
            left.append(str(item["name"]))
        else:
            kept.append(item)
    factor = 4 / (dish.recipe.get("servings") or 4)
    tip = str(dish.recipe.get("tip") or "")
    if left:
        tip = f"Frys retten uden {', '.join(left)}, og lav det friskt på dagen. {tip}".strip()
    return {
        **dish.recipe,
        "servings": 4,
        "ingredients": [
            {**i, "amount": scale_amount(i.get("amount") or "", factor) or "1 pk"} for i in kept
        ],
        "tip": tip,
    }


async def _async_choose(
    planner: MealPlanner, count: int, note: str, stock: list[dict[str, Any]]
) -> list[Dish]:
    """The dishes for the freezer among the family's and the shop's real recipes: the AI's
    choice of them, and the rules' for what it leaves out. Fewer when there are not enough."""
    today = dt_util.now().date()
    settings = planner.store.settings
    avis = await planner._async_offers(today)
    web = await planner._async_web(settings, today, avis[1])
    every, _left = await cd.async_pool(
        planner, today, avis, settings=settings, recent=[], web=web, stock=stock
    )
    dishes = [d for d in every if freezable(d)]
    if not dishes:
        return []
    week = Week(
        [Slot(today + timedelta(days=i)) for i in range(min(count, len(dishes)))],
        max_veg=count if not settings["max_vegetarian"] else max(1, settings["max_vegetarian"]),
        wants=[
            w
            for w in read_note(note, [], [d.name for d in dishes])
            if w.kind in ("dish", "not", "use")
        ],
        seed=f"frys{today.isoformat()}",
    )
    answer = Answer()
    solver = Solver(week, dishes)
    if len(dishes) > len(week.slots) and planner.ai_available():
        shown = cd.shortlist(solver, dishes, 24)
        try:
            raw = await planner._async_ask_ai(
                cd.freezer_prompt(shown, len(week.slots), settings, note),
                "Fryserplan",
                structure=swap_structure(schema_library(), [d.id for d in shown]),
            )
        except HomeAssistantError as err:
            _LOGGER.warning("The AI chose no dishes for the freezer (%s); the rules do", err)
            raw = {}
        rows = raw.get("options")
        ids = (
            [str(r.get("id")) for r in rows if isinstance(r, dict)]
            if isinstance(rows, list)
            else []
        )
        ids = [i for i in dict.fromkeys(ids) if i in {d.id for d in shown}]
        answer.picks = dict(zip((slot.day for slot in week.slots), ids, strict=False))
    chosen = await planner.hass.async_add_executor_job(Solver(week, dishes, answer).solve)
    return [dish for dish in chosen if dish is not None]


async def _async_write(
    planner: MealPlanner, count: int, stock: list[dict[str, Any]], have: list[str]
) -> list[dict[str, Any]]:
    """Whole recipes for the freezer from the AI, when there are too few real ones."""
    note = planner.store.freezer_note
    if have:
        note = f"{note} Ikke disse, dem er der allerede: {', '.join(have)}.".strip()
    raw = await planner._async_ask_ai(
        build_prompt({**planner.store.settings, "_freezer_inventory": stock}, count, note),
        "Fryserplan",
    )
    raw_days = raw.get("days")
    if isinstance(raw_days, list):  # one dish more than asked for is no fault
        raw_days = [
            d
            for d in raw_days
            if not (isinstance(d, dict) and matches_any(str(d.get("dish") or ""), have))
        ][:count]
    if not isinstance(raw_days, list) or len(raw_days) != count:
        raise ValueError("AI'en gav ikke det valgte antal fryserretter. Prøv igen.")
    today = dt_util.now().date()
    days = planner._clean_days(raw_days, [today + timedelta(days=i) for i in range(count)])
    for raw_day, day in zip(raw_days, days, strict=True):
        if (
            not isinstance(raw_day, dict)
            or raw_day.get("servings") != 4
            or not raw_day.get("dish")
            or not day["ingredients"]
            or not day["steps"]
            or any(not i["amount"] for i in day["ingredients"])
        ):
            raise ValueError("En fryserret mangler en komplet opskrift til 4 portioner. Prøv igen.")
        if bad := food_conflicts(
            [str(i["name"]) for i in day["ingredients"]], planner.store.settings
        ):
            raise ValueError(f"AI'en brugte {bad[0][0]}, men familien har {bad[0][1]}. Prøv igen.")
        day.update(ai_recipe=True, new_dish=True)  # nobody has said yes to it yet
    return days


async def async_generate(
    planner: MealPlanner, count: int, note: str | None = None, *, use_freezer: bool = False
) -> dict[str, Any]:
    """Create a batch plan independently of the weekly calendar and household settings.

    Made from real recipes that freeze well; the AI only writes the ones there are too few
    of, and those wait for the family's yes. The wishes are the freezer plan's own
    (``note``, kept for next time), never the weekly plan's.
    """
    if count not in (4, 5):
        raise ValueError("Vælg 4 eller 5 fryserretter.")
    if note is not None:
        planner.store.freezer_note = " ".join(note.split())[:2000]
        await planner.store.async_save()
    snapshot = inventory(planner.hass).items if use_freezer else []
    today = dt_util.now().date()
    dishes = await _async_choose(planner, count, planner.store.freezer_note, snapshot)
    days: list[dict[str, Any]] = []
    for dish in dishes:
        kept = await planner._async_keep(dish.recipe) if dish.source != "mealie" else {}
        day = planner._clean_days([], [today])[0]
        recipe_to_day(
            {**batch_recipe(dish), "active_minutes": dish.active, "total_minutes": dish.total}, day
        )
        day.update(dish=dish.name, recipe_id=kept.get("id"), mealie=dish.recipe.get("mealie"))
        days.append(day)
    if missing := count - len(days):
        days += await _async_write(planner, missing, snapshot, [d["dish"] for d in days])
    for number, day in enumerate(days):
        when = today + timedelta(days=number)
        day.update(
            date=when.isoformat(), weekday=WEEKDAYS_DA[when.weekday()],
            servings=4, makes_leftovers=False, uses_leftovers_from=None, type="normal",
        )  # fmt: skip
        day["base_ingredients"] = copy.deepcopy(day["ingredients"])
        day["uses"] = [i["name"] for i in day["ingredients"] if not is_tap_water(i["name"])]
    plan = {
        "id": uuid.uuid4().hex[:12],
        "kind": "freezer",
        "use_freezer": use_freezer,
        "inventory_snapshot": snapshot,
        "created": dt_util.now().isoformat(),
        "title": f"Fryserplan · {today.strftime('%d/%m/%Y')}",
        "start_date": today.isoformat(),
        "end_date": today.isoformat(),
        "week": today.isocalendar().week,
        "status": "draft",
        "sent_at": None,
        "portion_percent": 100,
        "budget": 0,
        "catalog": None,
        "summary": "Ret portioner pr. ret før indkøb. Tilbehør købes til spisedagen.",
        "days": days,
        "shopping": [],
        "checklist": [],
    }
    await _price(planner, plan, [d["date"] for d in days])
    await planner.store.async_add_plan(plan)
    planner._notify()
    return plan


async def async_portions(
    planner: MealPlanner, plan_id: str, day_date: str, portions: int
) -> dict[str, Any]:
    """Serialize edits with cart transfers and other portion changes."""
    async with planner._send_lock:
        return await _async_portions(planner, plan_id, day_date, portions)


async def _async_portions(
    planner: MealPlanner, plan_id: str, day_date: str, portions: int
) -> dict[str, Any]:
    """Absolute scaling from the original four portions; failed pricing is atomic."""
    plan = planner.store.get_plan(plan_id)
    if not plan or plan.get("kind") != "freezer":
        raise ValueError("Fryserplanen findes ikke.")
    if not 1 <= portions <= 100:
        raise ValueError("Vælg mellem 1 og 100 portioner.")
    # Once a transfer has started, changing totals could duplicate or underbuy products.
    confirmed = inventory(planner.hass).data.get("confirmed", {})
    if (
        plan.get("portions_locked")
        or plan["id"] in inventory(planner.hass).data["consumed"]
        or any(g["id"] in confirmed for g in plan.get("freezer_groups") or [])
        or any(day.get("inventory_group_id") in confirmed for day in plan["days"])
        or plan.get("sent_at")
        or any(line.get("sent") for line in plan["shopping"])
    ):
        raise ValueError(
            "Ret portioner før varer sendes eller lagerforbrug bekræftes. Lav en ny fryserplan."
        )
    candidate = copy.deepcopy(plan)
    day = next((d for d in candidate["days"] if d["date"] == day_date), None)
    if day is None:
        raise ValueError("Retten findes ikke i fryserplanen.")
    day["ingredients"] = [
        {**i, "amount": scale_amount(i["amount"], portions / 4)} for i in day["base_ingredients"]
    ]
    day["servings"] = portions
    await _price(planner, candidate, [])
    plan.clear()
    plan.update(candidate)
    await planner.store.async_save()
    planner._notify()
    return plan
