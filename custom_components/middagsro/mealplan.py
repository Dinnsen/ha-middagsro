"""Meal plans: prompt, AI generation, product matching and sending to REMA."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Iterable, Mapping
import copy
from datetime import date, datetime, timedelta
import hashlib
import json
import logging
import math
import re
from typing import TYPE_CHECKING, Any, Protocol
import uuid

from homeassistant.components import persistent_notification
from homeassistant.core import Context, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import device_registry as dr, entity_registry as er, issue_registry as ir
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.event import async_track_point_in_utc_time
from homeassistant.util import dt as dt_util

from . import kept_links, needs
from .amounts import line_packages, package_size, packages_needed, parse_amount, portion, to_base
from .api import (
    DANISH_TIME,
    Catalog,
    Offer,
    Product,
    RemaClient,
    RemaError,
    merge_catalogs,
    parse_time,
)
from .bilka import BilkaSearch
from .chains import SHOPS, ChainError, ChainOffers, other_shops, runs_on
from .const import DOMAIN
from .declarations import AT_ONCE
from .dishes import (
    TEXT_TYPE,
    extra_eaters,
    fixed_kind,
    fixed_on,
    food_conflicts,
    household_portions,
    is_cooked,
    on_day,
)
from .errors import _failed, _invalid
from .gate import container, said, settle
from .ingredients import catalogue_entry, spec_for
from .linking import is_bought
from .lock import PlanLock
from .matcher import ProductMatcher, is_lost
from .matching import (
    SEARCH_CONCURRENCY,
    apply_spec,
    line_spec,
    needs_review,
    offer_fits,
    plan_total,
    prices_from,
)
from .mealie import MealieError, MealieLink
from .messages import async_danish
from .phone import async_tell
from .recipes import async_save_recipe, find_recipe, recipe_to_day, split_ingredient
from .rema_catalog import RemaRecipeCatalog
from .rema_recipes import RemaRecipes
from .safety import (
    WHAT,
    allergy_keys,
    async_clear,
    diet_words,
    free_words,
    has_rules,
    is_unsafe,
    look,
    peanuts_too,
    sent_name,
)
from .sites import RecipeSites, async_candidates as async_site_recipes
from .storage import RemaPlanStore, ensure_line_ids
from .structures import choices_structure, recipe_structure, schema_library
from .words import (
    _tokens,
    canned_tomatoes,
    ingredient_name,
    is_tap_water,
    pantry_words,
    stock_cubes,
)

if TYPE_CHECKING:
    from .undo import Change

_LOGGER = logging.getLogger(__name__)

CHAIN_OFFERS_IN_PROMPT = 240  # other chains' offers the plan may be built on, in all
WEEKDAYS_DA = ("mandag", "tirsdag", "onsdag", "torsdag", "fredag", "lørdag", "søndag")
AVOID_DA = {
    "meat": "kød",
    "pork": "svinekød",
    "beef": "oksekød",
    "fish": "fisk",
    "shellfish": "skaldyr",
    "animal_products": "alle animalske produkter (maden skal være vegansk)",
    "spicy": "stærk mad",
}
ALLERGY_DA = {
    "gluten": "gluten",
    "lactose": "laktose",
    "milk": "mælkeprotein",
    "egg": "æg",
    "nuts": "nødder",
    "peanuts": "jordnødder",
    "soy": "soja",
    "sesame": "sesam",
    "celery": "selleri",
    "mustard": "sennep",
    "fish": "fisk",
    "shellfish": "krebsdyr",
    "molluscs": "bløddyr",
    "lupin": "lupin",
    "sulphites": "sulfitter",
}

ISSUE_NO_AI_TASK = "no_ai_task"
# A conversation agent can stand in for an AI Task (LiteLLM, Extended OpenAI …
# only offer agents); Home Assistant's own agent can't write a plan.
AGENT_DOMAIN = "conversation"
OWN_AGENT = "conversation.home_assistant"
CONTROL = 1  # conversation.ConversationEntityFeature.CONTROL: it may act on the house


def ai_choices(hass: HomeAssistant) -> list[dict[str, Any]]:
    """The AI Task entities, then the conversation agents that are AI models."""
    tasks: list[dict[str, Any]] = [
        {"entity_id": state.entity_id, "name": state.name, "kind": "ai_task"}
        for state in hass.states.async_all("ai_task")
    ]
    agents: list[dict[str, Any]] = [
        {
            "entity_id": state.entity_id,
            "name": f"{state.name} (OBS: kan styre jeres hjem)" if controls else state.name,
            "kind": "agent",
            # Texts from recipe pages reach it as a user's words: the panel warns.
            **({"controls": True} if controls else {}),
        }
        for state in hass.states.async_all(AGENT_DOMAIN)
        if state.entity_id != OWN_AGENT
        for controls in [bool(int(state.attributes.get("supported_features") or 0) & CONTROL)]
    ]
    return tasks + agents


AI_TASK_DOCS_URL = "https://www.home-assistant.io/integrations/ai_task/"

RECIPE_PORTIONS = 4  # what an AI recipe is written for; the household's share is arithmetic
AI_TIMEOUT = 300  # seconds to wait for the AI's answer to one question
RAW_ANSWER = 4000  # characters of the AI's answer kept with a plan, to find faults by
SEND_AGAIN = timedelta(hours=1)  # an automatic send the shop refused is tried again

# REMA abbreviates some words in product names.


# What an AI service says when it can't answer, and what the family can do about it.
_AI_NO_CREDIT = re.compile(
    r"\b402\b|prepayment|credits? (are )?depleted|insufficient[_ ]quota|exceeded your current "
    r"quota|billing|credit balance|payment required",
    re.IGNORECASE,
)
_AI_BUSY = re.compile(
    r"\b(429|529|503)\b|rate.?limit|resource_exhausted|overloaded|too many requests|unavailable",
    re.IGNORECASE,
)
_AI_KEY = re.compile(
    r"\b(401|403)\b|api key|api_key|permission_denied|unauthori[sz]ed|authentication",
    re.IGNORECASE,
)


def ai_provider(text: str, fallback: str | None = None) -> str:
    """Who the AI is from, as the error tells it (else the AI's name)."""
    lowered = text.lower()
    for word, name in (
        ("ai.studio", "Google AI Studio"),
        ("google", "Google AI Studio"),
        ("gemini", "Google AI Studio"),
        ("openai", "OpenAI"),
        ("anthropic", "Anthropic"),
        ("mistral", "Mistral"),
    ):
        if word in lowered:
            return name
    return fallback or "AI-tjenesten"


def ai_problem(err: Exception, name: str | None = None) -> HomeAssistantError | None:
    """An AI service's error the family can do something about, in plain words (else None)."""
    text = str(err)
    if _AI_NO_CREDIT.search(text):
        return _failed("ai_no_credit", provider=ai_provider(text, name))
    if _AI_KEY.search(text) and not _AI_BUSY.search(text):
        return _failed("ai_key_failed", provider=ai_provider(text, name))
    if _AI_BUSY.search(text):
        return _failed("ai_busy", provider=ai_provider(text, name))
    return None


def signal_plans_updated(entry_id: str) -> str:
    """Dispatcher signal sent when plans or generation status change."""
    return f"{DOMAIN}_{entry_id}_plans_updated"


def next_start(today: date, weekday: int) -> date:
    """The next day (today included) that is the given weekday."""
    return today + timedelta(days=(weekday - today.weekday()) % 7)


def plan_week(dates: list[date]) -> int:
    """The week a plan is named after: the week of its first monday.

    A plan from sunday to saturday follows REMA's avis, which is named after
    the week the monday is in.
    """
    monday = next((d for d in dates if d.weekday() == 0), dates[0])
    return monday.isocalendar().week


def plan_title(dates: list[date]) -> str:
    """The name of a plan, e.g. 'Madplan uge 43'."""
    return f"Madplan uge {plan_week(dates)}"


NO_OFFERS = "Ugens tilbud kunne ikke hentes, så planen er lavet uden dem"


def late_offers(offers: list[Offer], first_day: date) -> dict[int, date]:
    """Offers that only start after the plan's first day (e.g. thursday): index -> day."""
    late: dict[int, date] = {}
    for idx, offer in enumerate(offers):
        start = parse_time(offer.valid_from)
        if start is None:
            continue
        day = start.astimezone(DANISH_TIME).date()
        if day > first_day:
            late[idx] = day
    return late


def _alternative_from(item: dict[str, Any]) -> dict[str, Any]:
    """An alternative from a line's product dict (the one that was chosen before)."""
    return {
        key: item.get(key) for key in ("id", "name", "underline", "price", "is_organic", "image")
    }


def extract_json(data: Any) -> dict[str, Any]:
    """Get the JSON object out of an AI answer."""
    if isinstance(data, dict):
        found: dict[str, Any] = finite(data)
        return found
    text = str(data or "").strip()
    text = re.sub(r"^```(?:json)?\s*", "", text)
    text = re.sub(r"\s*```$", "", text)
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("The AI answer contained no JSON object")
    result = finite(json.loads(text[start : end + 1]))
    if not isinstance(result, dict):
        raise ValueError("The AI answer was not a JSON object")
    return result


def _num(value: Any, default: float | None = None) -> float | None:
    try:
        number = float(str(value).replace(",", "."))
    except (TypeError, ValueError):
        return default
    return number if math.isfinite(number) else default  # 1e999 is no amount


def finite(data: Any) -> Any:
    """An AI answer without the numbers that are none (NaN, infinity, 1e999)."""
    if isinstance(data, dict):
        return {key: finite(value) for key, value in data.items()}
    if isinstance(data, list):
        return [finite(value) for value in data]
    if isinstance(data, float) and not math.isfinite(data):
        return None
    return data


# ------------------------------------------------------------------ prompt


def fixed_day_text(settings: dict[str, Any], day: dict[str, Any]) -> str | None:
    """What the family fixed for this weekday ("Spaghetti og kødsovs"), if it is such a day."""
    try:
        when = date.fromisoformat(str(day.get("date")))
    except ValueError:
        return None
    for fixed in settings.get("fixed_days") or []:
        text = str(fixed.get("text") or "").strip()
        if text and fixed_kind(fixed) == "fixed" and fixed_on(fixed, when):
            return text
    return None


def rule_lines(settings: dict[str, Any]) -> list[str]:
    """The family's standing rules ("altid frisk broccoli til laks"), for every prompt."""
    return [f"- {rule}" for rule in settings.get("rules") or []]


def nutrition_target(settings: dict[str, Any]) -> str | None:
    """The nutrition the family aims for per adult's dinner, as a prompt line."""
    if not settings.get("nutrition_enabled"):
        return None
    return (
        f"{settings['kcal_min']}-{settings['kcal_max']} kcal pr. voksenportion, og energien "
        f"fordelt så tæt som muligt på {settings['protein_pct']} % protein, "
        f"{settings['carb_pct']} % kulhydrat og {settings['fat_pct']} % fedt"
    )


NUTRITION_KEYS = ("kcal", "protein_g", "carbs_g", "fat_g", "fiber_g")


def clean_nutrition(raw: Any) -> dict[str, float] | None:
    """The AI's estimate of a dish's nutrition per adult portion."""
    if not isinstance(raw, dict):
        return None
    out: dict[str, float] = {}
    for key in NUTRITION_KEYS:
        value = _num(raw.get(key))
        if value is not None and 0 <= value < 10000:
            out[key] = round(value, 1)
    return out if "kcal" in out else None


def _household_lines(settings: dict[str, Any]) -> list[str]:
    lines = []
    for member in settings["household"]:
        role = "Voksen" if member["role"] == "adult" else "Barn"
        lines.append(f"- {role}, {member['age']} år")
    return lines or ["- 2 voksne"]


def no_leftover_weekdays(settings: dict[str, Any]) -> set[int]:
    """The weekdays (0 = monday) the family never wants leftovers on."""
    return {int(w) for w in settings.get("no_leftover_weekdays") or []}


# Offers that are never dinner: the avis's household goods, sweets and drinks.
def build_recipe_prompt(
    *, settings: dict[str, Any], day: dict[str, Any], plan: dict[str, Any]
) -> str:
    """Instructions for the recipe of one dinner."""
    s = settings
    current = date.fromisoformat(day["date"])
    out = [
        "Du er en erfaren dansk kok, der skriver opskrifter til en børnefamilie.",
        f"Skriv opskriften på aftensmaden {WEEKDAYS_DA[current.weekday()]} {day['date']}: "
        f"{' '.join(str(day['dish']).split())}.",
        "",
        f"Opskriften skal være til præcis {RECIPE_PORTIONS} voksenportioner. Middagsro regner "
        "selv mængderne om til familien.",
        "Familien, der skal spise den:",
        *_household_lines(s),
    ]
    allergies = [ALLERGY_DA[a] for a in s["allergies"]]
    if peanuts_too(s):
        allergies.append(ALLERGY_DA["peanuts"])
    if s["allergies_other"].strip():
        allergies.append(s["allergies_other"].strip())
    if allergies:
        out.append(f"Allergier – må ALDRIG indgå: {', '.join(allergies)}.")
    avoid = [AVOID_DA[a] for a in s["avoid"]]
    if s["avoid_other"].strip():
        avoid.append(s["avoid_other"].strip())
    if avoid:
        out.append(f"Undgå helt: {', '.join(avoid)}.")
    if current.weekday() < 5:
        out.append(f"Højst {s['max_cook_minutes_weekday']} minutters aktiv tilberedning.")
    if s.get("rules"):
        out += [
            "FAMILIENS FASTE REGLER – gælder forud for alt andet i denne besked:",
            *rule_lines(s),
        ]
    fixed = fixed_day_text(s, day)
    if fixed:
        out.append(
            f'FAST DAG: familien har selv bestemt denne dag: "{fixed}". Lav den PRÆCIS så '
            "enkelt, som det står – ingen ingredienser ud over dem, beskrivelsen nævner (og "
            "basisvarer), ingen ekstra krydderier, urter eller bouillon. Færdige produkter "
            "(fx pastasovs på glas) bruges, som de er. Få korte trin."
        )
    if target := nutrition_target(s):
        out.append(f"Næring: {target}. Juster mængderne, så retten rammer det.")
    if plan.get("note"):
        out.append(
            f"Familiens ønsker til ugen (brug varer, de allerede har, hvor det passer): {plan['note']}"
        )

    def describe(line: dict[str, Any]) -> str:
        bought = (line.get("product") or line.get("avis_item") or {}).get("name")
        text = str(line["name"])
        if bought and bought.lower() != text.lower():
            text += f" [købes som {bought}]"
        return text

    lines = plan.get("shopping", [])
    uses = {name.lower() for name in day.get("uses") or []}
    mine = [line for line in lines if line["name"].lower() in uses]
    if mine:
        # Only this dish's items: the fresh tomatoes for snacks on another day
        # are not the lasagne's tomatoes.
        out.append(
            "Rettens varer fra indkøbslisten (brug dem, som de købes – fx hakkede tomater på "
            "dåse hældes i, de skal ikke hakkes; tilføj ikke nye dyre varer, men gerne billige "
            "smagsgivere som krydderier, krydderurter, hvidløg, bouillon og tomatpuré – de "
            "kommer på indkøbslisten): " + ", ".join(describe(line) for line in mine) + "."
        )
    elif lines:
        out.append(
            "Ugens indkøb (brug disse varer og basisvarerne; tilføj ikke nye dyre varer, men "
            "gerne billige smagsgivere som krydderier, krydderurter, hvidløg, bouillon og "
            "tomatpuré – de kommer på indkøbslisten): "
            + ", ".join(describe(line) for line in lines)
            + "."
        )
    out += [
        f"Basisvarer: {s['pantry'].strip() or 'salt og peber'}.",
        "",
        "Lav retten, som en dansk familie normalt laver den, med de nemmeste varer: hakkede "
        "tomater på dåse i kødsovs og lasagne, ikke friske tomater, der skal hakkes.",
        *(
            []
            if fixed
            else [
                "Den skal smage godt: krydr ordentligt (salt og peber er ikke nok), byg smag "
                "med løg, hvidløg, krydderurter, bouillon eller tomatpuré, og giv sovsen tid "
                "til at simre. Brug den kødtype, retten traditionelt laves af (hakkebøffer af "
                "oksekød, gullasch af oksekød i tern). Passer rettens kød på listen ikke til "
                "retten, så lav ikke en efterligning: lav den ret, kødet er til, og skriv i det "
                "første trin, hvad retten så er (fx kødboller i paprikasovs).",
            ]
        ),
        "Skriv til en uerfaren kok: præcise mængder, højst 10 korte trin med minutter, og ét "
        "kort tip, der gør det nemt for børnefamilien.",
        "Krav til opskriften:",
        "- Hvert krydderi står for sig med sin egen mængde (fx 2 tsk karrypulver, 1 tsk "
        'spidskommen) – aldrig bare "krydderier" eller "grøntsager". Et færdigt krydderi '
        "eller en karrypasta må gerne bruges, men så med sit navn.",
        "- Retten er det, navnet siger: kødboller formes af det rå fars og brunes, før de "
        "kommer i sovsen; en korma har en cremet sovs (fløde, yoghurt eller kokosmælk).",
        "- Trinnene står i den rækkefølge, man laver dem, og modsiger ikke hinanden (farsen "
        "steges ikke løs, hvis den skal formes til boller bagefter).",
        "- Alle ingredienser bruges i trinnene, og alt i trinnene står i ingredienslisten – "
        "også tilbehøret (ris, kartofler, brød), hvis retten serveres med det.",
        "",
        "SVARFORMAT: Svar KUN med gyldig JSON uden markdown og uden forklaring, præcis sådan:",
        json.dumps(
            {
                "ingredients": [{"name": "laksefilet", "amount": "600 g"}],
                "steps": [{"text": "Tænd ovnen på 200 grader.", "minutes": 1}],
                "tip": "Kort tip",
                "active_minutes": 20,
                "total_minutes": 35,
                "nutrition": {
                    "kcal": 750,
                    "protein_g": 50,
                    "carbs_g": 80,
                    "fat_g": 22,
                    "fiber_g": 9,
                },
            },
            ensure_ascii=False,
        ),
        "nutrition er dit bedste skøn over næringen i én voksenportion.",
    ]
    return "\n".join(out)


# ------------------------------------------------------------------ planner


_VAGUE_INGREDIENTS = {
    "krydderier",
    "krydderi",
    "krydderiblanding",
    "grøntsager",
    "grønt",
    "sovs",
    "sauce",
    "tilbehør",
    "diverse",
}


def recipe_problems(raw: Any, settings: dict[str, Any] | None = None) -> list[str]:
    """What is wrong with an AI recipe, in words the AI can act on (empty: nothing)."""
    if not isinstance(raw, dict):
        return ["Svaret var ikke en opskrift."]
    problems: list[str] = []
    if settings:
        names = [
            str(i.get("name") or "") for i in raw.get("ingredients") or [] if isinstance(i, dict)
        ]
        for ingredient, rule in food_conflicts(names, settings):
            problems.append(
                f"Opskriften bruger {ingredient}, men familien har {rule}: lav den uden, "
                "med noget andet i stedet."
            )
    vague = [
        str(i.get("name"))
        for i in raw.get("ingredients") or []
        if isinstance(i, dict) and str(i.get("name") or "").strip().lower() in _VAGUE_INGREDIENTS
    ]
    if vague:
        problems.append(
            f"Ingrediensen {', '.join(vague)} er for upræcis: skriv hvert krydderi eller "
            "hver grøntsag for sig med mængde."
        )
    steps = [
        {"text": s} if isinstance(s, str) else s
        for s in raw.get("steps") or []
        if (isinstance(s, str) and s.strip()) or (isinstance(s, dict) and s.get("text"))
    ]
    if len(steps) < 2:
        problems.append("Der er for få trin: skriv hele fremgangsmåden.")
    sentences = [
        part
        for step in steps
        for part in re.split(r"[.!;]", str(step["text"]).lower())
        if part.strip()
    ]
    fried = next(
        (
            i
            for i, part in enumerate(sentences)
            if re.search(r"\b(steg|brun)", part)
            and re.search(r"fars|kød|kylling", part)
            and not re.search(r"bolle|frikadelle", part)
        ),
        None,
    )
    formed = next((i for i, part in enumerate(sentences) if re.search(r"\bform", part)), None)
    if fried is not None and formed is not None and fried < formed:
        problems.append(
            "Farsen steges, før bollerne formes: form bollerne af den rå fars, og brun dem bagefter."
        )
    return problems


def written_day(day: date, text: str) -> dict[str, Any]:
    """A day with the family's own words and no dinner to make ("Rugbrødsdag")."""
    return {
        "date": day.isoformat(),
        "weekday": WEEKDAYS_DA[day.weekday()],
        "dish": text,
        "type": TEXT_TYPE,
        "favorite_id": None,
        "uses_leftovers_from": None,
        "makes_leftovers": False,
        "servings": None,
        "active_minutes": 0,
        "total_minutes": 0,
        "ingredients": [],
        "steps": [],
        "tip": "",
        "mealie": None,
        "recipe_id": None,
        "uses": [],
        "nutrition": None,
    }


def waiting_dishes(plan: dict[str, Any]) -> list[str]:
    """The new dishes on a plan that wait for the family's approval."""
    return [str(d.get("dish") or "") for d in plan.get("days") or [] if d.get("new_dish")]


def find_day_recipe(
    store: RemaPlanStore, name: str, plans: list[dict[str, Any]] | None = None
) -> dict[str, Any] | None:
    """The recipe a dish had on an earlier plan, as it was for that day's portions; not
    one the family never said yes to."""
    wanted = " ".join(str(name).lower().split())
    for plan in plans if plans is not None else store.plans:
        for day in plan.get("days") or []:
            if (
                " ".join(str(day.get("dish") or "").lower().split()) == wanted
                and is_cooked(day)
                and day.get("ingredients")
                and (plans is not None or not day.get("new_dish"))
            ):
                return {
                    "name": day["dish"],
                    "type": "vegetar" if day.get("type") == "vegetar" else "normal",
                    "servings": day.get("servings") or RECIPE_PORTIONS,
                    "active_minutes": day.get("active_minutes") or 0,
                    "total_minutes": day.get("total_minutes") or 0,
                    "ingredients": [dict(i) for i in day["ingredients"] if not i.get("rule")],
                    "steps": [dict(s) for s in day.get("steps") or []],
                    "tip": day.get("tip") or "",
                }
    return None


def list_problems(
    plan: dict[str, Any], settings: dict[str, Any], offers: list[Offer] | None = None
) -> list[str]:
    """What is wrong with a finished plan's list: an ingredient nobody buys or mentions, an
    offer that is another thing or over on the buying day, or items that can't be bought."""
    problems: list[str] = []
    pantry = pantry_words(str(settings.get("pantry") or ""))
    lines = [line for line in plan.get("shopping") or [] if isinstance(line, dict)]
    tied = {(str(d), int(i)) for line in lines for d, i in line.get("for") or []}
    taken = {str(i.get("name") or "").lower() for i in plan.get("freezer_used") or []}
    for day in plan.get("days") or []:
        if not is_cooked(day):
            continue
        for index, ingredient in enumerate(day.get("ingredients") or []):
            if not is_bought(ingredient, pantry) or (day["date"], index) in tied:
                continue
            name = str(ingredient["name"])
            if name.lower() in taken or needs.in_pantry(name, pantry):
                continue
            problems.append(f"{on_day(day)}: {name} står ikke på indkøbslisten")
    by_heading = {offer.heading: offer for offer in offers or []}
    for line in lines:
        named = line.get("offer_name")
        if not named or line.get("buy_at") or line.get("offer_missed"):
            continue
        offer = by_heading.get(named)
        if offer is None:
            continue
        ends = parse_time(offer.valid_to)
        buys = date.fromisoformat(str(line.get("buy_from") or plan["start_date"]))
        if not offer_fits(line, offer) or (ends and _local_day(ends) < buys):
            problems.append(f"Tilbuddet {named} passer ikke til {line['name']}")
    problems += [too_big for line in lines if (too_big := _much_left(line))]
    return problems


def _much_left(line: dict[str, Any]) -> str:
    """Meat or fish bought in a package far bigger than the dinners use (a 1.45 kg roast for
    one): said, so the family can freeze the rest or make it two dinners."""
    product = line.get("product") or {}
    size = package_size(product.get("underline")) if product else None
    if (
        line.get("skipped")
        or line.get("unit") != "g"
        or not size
        or size[0] != "g"
        or line.get("category") not in ("Kød", "Fisk")
    ):
        return ""
    need = float(line.get("amount") or 0)
    bought = size[1] * int(line.get("packages") or 1)
    if not need or bought < 3 * need or bought - need < 500:
        return ""
    return (
        f"{line['name']}: der købes {_grams(bought)}, retterne bruger {_grams(need)}. "
        "Resten kan fryses eller blive til en dag mere"
    )


def _grams(grams: float) -> str:
    return (
        f"{grams / 1000:.2f}".rstrip("0").rstrip(".").replace(".", ",") + " kg"
        if grams >= 1000
        else f"{grams:.0f} g"
    )


def recipe_factor(settings: dict[str, Any], recipe: dict[str, Any], day: dict[str, Any]) -> float:
    """How much of a recipe the household needs: twice when it makes leftovers."""
    home = household_portions(settings)
    visitors = extra_eaters(day, settings)
    portions = (
        (home * (2 if day.get("makes_leftovers") else 1) + visitors)
        * settings.get("portion_percent", 100)
        / 100
    )
    servings = recipe.get("servings") or 4
    if servings < 2:
        servings = 4  # "1 tærte" is not one serving: unknown, so a normal recipe's four
    # At most 4 times the recipe (more with bigger portions), so a misread serving
    # count can't multiply the shopping; freezer plans scale on their own.
    limit = (
        4.0 * max(1.0, settings.get("portion_percent", 100) / 100) * (1 + max(0.0, visitors) / home)
    )
    return float(max(0.25, min(limit, portions / servings)))


def recipe_line(ingredient: dict[str, Any], factor: float = 1.0) -> dict[str, Any] | None:
    """A shopping line for a recipe's ingredient ("600 g laksefilet"), scaled.

    Grams and millilitres are scaled and rounded up to tens; pieces and packages
    rounded up to whole ones. A spoonful or a clove is one package, whatever the
    scale. Without an amount it is one package. None for what is not bought: a
    heading in the recipe ("Dej:"), its equipment, water.
    """
    raw = said(ingredient)
    name = ingredient_name(raw)
    amount: float | None = None
    unit: str | None = None
    if parsed := parse_amount(str(ingredient.get("amount") or "")):
        number, raw_unit = parsed
        base = to_base(number, raw_unit)
        if raw_unit.startswith("port") and (side := portion(name, number)):
            base = ("g", side["g"])  # "4 portioner nudler" is about 300 g, not four bags
        if base is not None and base[0] in ("g", "ml"):
            amount, unit = base[1] * factor, base[0]
            amount = math.ceil(amount / 10) * 10 if amount > 10 else round(amount, 1)
            amount = int(amount) if float(amount).is_integer() else amount  # "5", not "5.0"
        elif base is not None:
            amount, unit = math.ceil(number * factor), ("stk" if base[0] == "stk" else "pk")
        elif raw_unit in ("", "styk", "stks", "x"):
            amount, unit = math.ceil(number * factor), "stk"
        elif raw_unit in (
            "ps",
            "bundt",
            "bdt",
            "bk",
            "bæger",
            "bægre",
            "rulle",
            "ruller",
            "portion",
        ):
            amount, unit = math.ceil(number * factor), "pk"
    unread = ""
    if amount is None:
        amount, unit = 1, "pk"
        written = str(ingredient.get("amount") or "")
        if any(c.isdigit() for c in written) and parse_amount(written) is None:
            unread = written[:40]  # "1/0 dl": one package, and it is said (law 7)
    product = ingredient.get("product") or {}
    line = {
        "id": uuid.uuid4().hex[:8],
        "name": name[:1].upper() + name[1:],
        "amount": amount,
        "unit": unit,
        "search": ingredient_name(str(product.get("name") or name))[:80],
        "category": line_category(name),
        "offer": None,
        "must_have": False,
        "product_id": product.get("id") or None,
        "recipe": True,
    }
    if packed := container(str(ingredient.get("amount") or ""), str(ingredient.get("note") or "")):
        line["tin"] = packed  # "bønner, 1 dåse" are no fresh ones (gate.py)
    if unread:
        line["amount_unread"] = unread
    if ingredient.get("trusted"):
        line["trusted"] = True  # its product is the recipe's own, or the family's
    if diet := diet_words(raw):
        line["diet"] = diet
    if "rummo" in _tokens(f"{ingredient.get('name') or ''} {product.get('name') or ''}"):
        line["product_id"] = None
    if query := stock_cubes(name):
        line.update(
            name=query[:1].upper() + query[1:], search=query, amount=1, unit="pk", stock_cubes=True
        )
    if not apply_spec(line, spec_for(raw, str(line["search"]), str(line["category"]))):
        return None
    return line


_CATEGORY_WORDS = {
    "Kød": ("kød", "kylling", "okse", "svin", "gris", "bacon", "pølse", "frikadell", "kebab", "lam", "kalkun"),
    "Fisk": ("laks", "torsk", "fisk", "rejer", "tun", "sej", "rødspætte", "kulmule", "muslinger"),
    "Mejeri": ("mælk", "fløde", "ost", "smør", "yoghurt", "skyr", "creme", "parmesan", "feta", "æg"),
    "Brød": ("brød", "boller", "pita", "tortilla", "wrap"),
    "Frost": ("frossen", "frosne", "frost"),
    "Frugt & grønt": (
        "løg", "kartof", "gulerod", "gulerødder", "broccoli", "spinat", "tomat", "agurk", "salat",
        "peber", "squash", "champignon", "citron", "lime", "æble", "banan", "porre", "hvidløg",
        "ingefær", "chili", "persille", "basilikum", "koriander", "avocado", "majs", "ærter",
        "bønner", "kål", "selleri", "aubergine", "græskar", "hokkaido", "svampe", "pære", "appelsin",
    ),
}  # fmt: skip


def line_category(name: str) -> str:
    """A shopping category for an ingredient's name, as the panel groups them."""
    if canned_tomatoes(name):
        return "Kolonial"  # chopped/peeled tomatoes are canned, not fresh produce
    words = _tokens(name)
    for category, hints in _CATEGORY_WORDS.items():
        if any(w == h or w.startswith(h) or w.endswith(h) for w in words for h in hints):
            return category
    return "Kolonial"


def on_a_list(line: dict[str, Any]) -> bool:
    """Has a line left the plan's own basket, for a shop's list (shoplist.py)?"""
    return any(
        line.get(key) for key in ("listed", "sent", "buy_at", "cart", "bought", "done", "cleared")
    )


def waits_in_basket(plan: dict[str, Any]) -> bool:
    """Is there something in the plan's basket that is on no shop's list yet?"""
    return any(not line.get("skipped") and not on_a_list(line) for line in plan["shopping"])


NO_DISH = "Vælg en ret"
INTERRUPTED = "Madplanen blev afbrudt, da Home Assistant genstartede. Lav den igen"
NOT_SOLD = "Butikken tog ikke imod varen, så den står på listen som tekst"


def is_sent(plan: dict[str, Any]) -> bool:
    """Is any of a plan's shopping on a list, in a basket or bought already?"""
    return bool(plan.get("sent_at")) or any(
        line.get(key)
        for line in plan.get("shopping") or []
        for key in ("sent", "etilbud", "bought", "cart")
    )


def list_entry(line: dict[str, Any]) -> dict[str, Any]:
    """A shopping line as it goes on the shop's list: a product, or a name."""
    if line.get("product"):
        return {"product_id": line["product"]["id"], "amount": line["packages"]}
    if line.get("avis_item"):
        # Only in the shops: the avis's name, as the webshop puts it on.
        return {"name": line["avis_item"]["name"], "amount": line["packages"]}
    if line.get("sent_as") and is_there(line):
        # As it was written there: what the family tells later never renames it.
        return {"name": str(line["sent_as"]), "amount": int(line.get("packages") or 1)}
    return {"name": name_label(line), "amount": int(line.get("packages") or 1)}


def name_label(line: dict[str, Any], free: bool = True) -> str:
    """What a line without a product is written as now: its name with the word the family
    can't do without, and how much ("Spaghetti (glutenfri) (580 g)"). ``free``: False
    gives the name without that word (how it was written before an allergy was told)."""
    amount = line.get("amount")
    label = sent_name(line if free else {**line, "free": None})
    if amount and line.get("unit") and line["unit"] != "pk":
        label += f" ({amount:g} {line['unit']})"
    return label


def in_etilbud(line: dict[str, Any]) -> bool:
    """Is a line's item on eTilbudsavis, on its way there, or waiting to go back on there
    with a new amount (etilbud.py)? Then it is never put on the shop's own list: the next
    try puts it on eTilbudsavis. One on its way there (``on_way_to_etilbud``) is looked up
    before a send; one that never got there has no mark."""
    return line.get("put_again") == "etilbud" or bool(line.get("etilbud"))


def on_way_to_etilbud(line: dict[str, Any]) -> bool:
    """Was a line's item on its way to eTilbudsavis when the answer (or the power) was
    lost? Until the list there is read, nobody knows whether it is there."""
    return bool(line.get("etilbud")) and not line["etilbud"].get("on")


def is_there(line: dict[str, Any]) -> bool:
    """Is a line's item on the shop's own list, or on its way there or off it?"""
    return bool(line.get("sent") or line.get("sending")) or line.get("taking") is not None


def apply_offer_swap(
    line: dict[str, Any],
    ingredient: dict[str, Any],
    by_kind: dict[str, list[Offer]],
    prices: dict[int, tuple[float | None, bool]],
    offers: list[Offer],
) -> None:
    """An item that may be another of its kind takes the week's cheaper offer of
    that kind: the line is matched to the offer instead of the recipe's product."""
    from .candidates import offer_swap  # noqa: PLC0415

    product = ingredient.get("product") or {}
    price, on_offer = prices.get(int(product.get("id") or 0), (None, False))
    found = offer_swap(ingredient, price, on_offer, by_kind)
    if found is None:
        return
    line["product_id"] = None
    line["offer"] = f"o{offers.index(found[0])}"
    line["swapped_from"] = str(product.get("name") or ingredient.get("name") or "")[:120]


# A line the shop's list isn't in step with yet (tried again by async_retry_lists).
_RETRIED = ("stuck", "put_again", "sending", "taking")
# How many 20-minute rounds a plan waits for its shop before it is let go: a day.
LIST_TRIES = 72


def waits_for_shop(plan: dict[str, Any]) -> bool:
    """Is something of a plan waiting for its shop's list to answer?"""
    return bool(plan.get("unlisting") or plan.get("follow")) or any(
        on_way_to_etilbud(line)
        or any(line.get(key) is not None and line.get(key) is not False for key in _RETRIED)
        for line in plan["shopping"]
    )


class AddItems(Protocol):
    """Puts items ({product_id|name, amount}) on the REMA list, telling about each."""

    async def __call__(
        self,
        items: list[dict[str, Any]],
        on_added: Callable[[dict[str, Any]], None] | None = None,
        before_write: Callable[[list[dict[str, Any]]], Awaitable[None]] | None = None,
    ) -> None: ...


class TakeItems(Protocol):
    """Takes items off the list again; each item is told its ``state`` (coordinator.py)."""

    async def __call__(
        self,
        items: list[dict[str, Any]],
        before_write: Callable[[list[dict[str, Any]]], Awaitable[None]] | None = None,
    ) -> int: ...


class MealPlanner(ProductMatcher):
    """Create meal plans with AI and send them to the REMA shopping list."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry_id: str,
        client: RemaClient,
        store: RemaPlanStore,
        get_catalogs: Callable[[], tuple[Catalog | None, ...]],
        add_items: AddItems,
        take_items: TakeItems | None = None,
    ) -> None:
        """Initialize the planner."""
        self.suggested: dict[str, set[str]] = {}  # what a swap has shown, until a restart
        self.last_change: Change | None = None  # what "Fortryd" takes back (undo.py)
        self.hass = hass
        self.entry_id = entry_id
        self.client = client
        self.store = store
        self._get_catalogs = get_catalogs
        self._add_items = add_items
        self._take_items = take_items
        # One command at a time changes the plans and lists (lock.py).
        self._send_lock = PlanLock()
        self.status: dict[str, Any] = {"state": "idle", "message": None, "started": None}
        self._task: asyncio.Task[None] | None = None
        self._auto_attempted: set[str] = set()
        self.mealie = MealieLink(hass)
        self.chains = ChainOffers(hass)
        self.rema_catalog = RemaRecipeCatalog(hass, entry_id, client)
        self.rema_catalog.pantry_of = lambda: str(self.store.settings.get("pantry") or "")
        self.rema_recipes = RemaRecipes(self)
        self.sites = RecipeSites(hass)
        # Bilka ToGo's prices (the shop's own search when the family shops in Bilka).
        self.bilka: BilkaSearch = getattr(client, "bilka", None) or BilkaSearch(hass)
        # Automatic sends waiting for REMA's prices: (plan id, key) -> cancel.
        self._sends: dict[tuple[str, str], Callable[[], None]] = {}
        # While a plan is made: what REMA answered, so the rounds don't search twice.
        self._search_cache: dict[tuple[str, str], list[Product]] | None = None
        self._avis: tuple[str, list[Offer]] | None = None
        self.ai_raw = ""  # the AI's last answer as it came (trimmed)

    # ------------------------------------------------------------- status

    @callback
    def _notify(self) -> None:
        async_dispatcher_send(self.hass, signal_plans_updated(self.entry_id))

    @callback
    def _set_status(self, state: str, message: str | None = None) -> None:
        started = self.status.get("started") if state != "generating" else dt_util.now().isoformat()
        self.status = {"state": state, "message": message, "started": started}
        self._notify()

    @callback
    def _progress(self, message: str) -> None:
        """Say what the running plan is doing now. Only from the plan's own task: the same
        steps also serve *Skift ret* and the freezer, and a swap must never set the plan to
        "being made" (nothing would set it back)."""
        task = self._task
        if task is None or task.done() or asyncio.current_task() is not task:
            return
        self.status = {**self.status, "state": "generating", "message": message}
        self._notify()

    @property
    def generating(self) -> bool:
        """True while a plan is being made."""
        return self._task is not None and not self._task.done()

    # ------------------------------------------------------------- generation

    def default_start(self) -> date:
        """The start date of the next plan.

        The family's first weekday, but today while next week's avis isn't out:
        a plan for next week can't be priced yet, the rest of this week can.
        """
        today = dt_util.now().date()
        start = next_start(today, self.store.settings["start_weekday"])
        try:
            self.avis_end(start)
        except ServiceValidationError:
            return today
        return start

    def free_start(self) -> date:
        """The start the panel suggests: the first day the family hasn't shopped for yet, when
        that can be priced; else as ``default_start`` (and the panel says what is replaced)."""
        start = self.default_start()
        taken = {
            str(iso)
            for plan in self.store.plans
            if is_sent(plan) or any(line.get("listed") for line in plan["shopping"])
            for iso in (*(d["date"] for d in plan["days"]), *(plan.get("skipped") or []))
        }
        free = start
        while free.isoformat() in taken:
            free += timedelta(days=1)
        if free != start:
            try:
                self.avis_end(free)
            except ServiceValidationError:
                return start
        return free

    def avis_end(self, start: date) -> date | None:
        """The last day a plan from start can be priced, or None for no limit.

        Raises if start is after every avis that is out: the prices aren't known yet.
        Without any avis known (REMA can't be reached), anything goes, as before.
        """
        known = [
            (c, _local_day(c.valid_from), _local_day(c.valid_to))
            for c in self._get_catalogs()
            if c and c.valid_from and c.valid_to
        ]
        if not known:
            return None
        covering = max(
            (k for k in known if k[1] <= start <= k[2]), key=lambda k: k[2], default=None
        )
        if covering is None:
            last = max(k[2] for k in known)
            if start > last:
                raise _invalid(
                    "avis_not_out",
                    date=f"{start.day}/{start.month}",
                    last=f"{last.day}/{last.month}",
                )
            return None
        end = covering[2]
        # A later avis takes over the day after: the plan can go on into it.
        if any(k[1] <= end + timedelta(days=1) <= k[2] for k in known if k is not covering):
            return None
        return end

    @callback
    def async_start_generation(
        self,
        start: date | None = None,
        send: bool = False,
        skip: set[date] | None = None,
        surprise: bool = False,
        picks: dict[str, dict[str, Any]] | None = None,
        day_kinds: dict[str, Any] | None = None,
        use_freezer: bool = False,
    ) -> None:
        """Start making a plan in the background. Days in skip get no dinner.

        surprise: dishes the family has never had (Overrask os).
        picks: {date: dish} the family chose themselves (from the collection, REMA or Mealie).
        """
        if self.generating:
            raise _invalid("already_generating")
        start = start or self.free_start()
        self.avis_end(start)
        if skip and not plan_dates(start, self.store.settings["days"], skip):
            raise _invalid("all_days_skipped")
        if not self.ai_available():
            self._async_create_ai_issue()  # the plan is made by the family's rules alone
        self._set_status("generating", "Laver madplan …")
        self._task = self.hass.async_create_background_task(
            self._async_run(
                start,
                send,
                skip or set(),
                surprise,
                picks or {},
                day_kinds=day_kinds,
                use_freezer=use_freezer,
            ),
            name=f"{DOMAIN} meal plan",
        )

    @callback
    def async_start_update(self, plan_id: str) -> None:
        """Update a plan to the settings as they are now, in the background.

        It starts from the plan the family has: the same first day and skipped
        days, and as many of its dishes as the new settings allow. The plan is
        replaced by the updated one. Not once its shopping has been sent (that
        would buy it twice): then a new plan is made instead.
        """
        if self.generating:
            raise _invalid("already_generating")
        plan = self.store.get_plan(plan_id)
        if plan is None or plan.get("kind") == "freezer":
            raise _invalid("plan_not_found")
        if is_sent(plan):
            raise _invalid("plan_already_sent")
        start = date.fromisoformat(plan["start_date"])
        skip = {d for d in (parse_date(v) for v in plan.get("skipped") or []) if d}
        # A day the family wrote themselves ("Spiser ude") stays as it is.
        skip |= {
            d
            for d in (
                parse_date(day["date"]) for day in plan["days"] if day.get("type") == TEXT_TYPE
            )
            if d
        }
        self._set_status("generating", "Opdaterer madplanen …")
        self._task = self.hass.async_create_background_task(
            self._async_run(start, False, skip, bool(plan.get("surprise")), {}, plan_id),
            name=f"{DOMAIN} meal plan update",
        )

    async def _async_run(
        self,
        start: date,
        send: bool,
        skip: set[date],
        surprise: bool = False,
        picks: dict[str, dict[str, Any]] | None = None,
        base_id: str | None = None,
        day_kinds: dict[str, Any] | None = None,
        use_freezer: bool = False,
    ) -> None:
        try:
            await self.store.async_making(start.isoformat())
            plan = await self.async_generate(
                start,
                skip,
                surprise=surprise,
                picks=picks,
                base_id=base_id,
                day_kinds=day_kinds,
                use_freezer=use_freezer,
            )
            if send:
                await self._async_send_when_ready(plan)
        except asyncio.CancelledError:
            # Unloaded mid-plan: the marker stays, so the next start says it too.
            self._set_status("error", INTERRUPTED)
            raise
        except Exception as err:
            if getattr(err, "translation_key", "") in ("ai_no_credit", "ai_busy", "ai_key_failed"):
                # Nothing wrong here: the AI service said no (credit, too busy, its key).
                _LOGGER.warning("Could not make a meal plan: %s", err.__cause__ or err)
            else:
                _LOGGER.exception("Could not make a meal plan")
            self._set_status("error", await async_danish(self.hass, err) or err.__class__.__name__)
        else:
            self._set_status("idle")
        # Not when it is cancelled: the next start tells that the plan was interrupted.
        await self.store.async_making(None)

    def _ai_name(self, entity_id: str | None) -> str | None:
        """The AI's name in Home Assistant (for an error about it)."""
        state = self.hass.states.get(entity_id) if entity_id else None
        return state.name if state is not None else None

    def _ai_entity(self) -> str | None:
        """The AI Task entity to use; None means Home Assistant's preferred one."""
        entity: str | None = self.store.settings.get("ai_task_entity")
        if entity and self.hass.states.get(entity) is not None:
            return entity
        # None lets Home Assistant use its preferred AI task entity; fall back to
        # the first one if no preference is set.
        prefs = self.hass.data.get("ai_task_preferences")
        if prefs is not None and getattr(prefs, "gen_data_entity_id", None):
            return None
        ids = self.hass.states.async_entity_ids("ai_task")
        return ids[0] if ids else entity

    def ai_available(self) -> bool:
        """True if there is an AI Task entity (or a chosen conversation agent) to make plans with."""
        chosen = str(self.store.settings.get("ai_task_entity") or "")
        if chosen.startswith(f"{AGENT_DOMAIN}.") and self.hass.states.get(chosen) is not None:
            return True
        prefs = self.hass.data.get("ai_task_preferences")
        if prefs is not None and getattr(prefs, "gen_data_entity_id", None):
            return True
        return bool(self.hass.states.async_entity_ids("ai_task"))

    @callback
    def _async_create_ai_issue(self) -> None:
        """Tell the user in Repairs that an AI Task is needed."""
        ir.async_create_issue(
            self.hass,
            DOMAIN,
            ISSUE_NO_AI_TASK,
            is_fixable=False,
            severity=ir.IssueSeverity.WARNING,
            translation_key=ISSUE_NO_AI_TASK,
            learn_more_url=AI_TASK_DOCS_URL,
        )

    async def _async_chain_offers(self, dates: list[date]) -> list[tuple[str, str, dict[str, Any]]]:
        """The family's other chains' offers that run during the plan, as (id, chain, offer).

        At most CHAIN_OFFERS_IN_PROMPT in all, shared between the chains, so the
        instructions stay readable.
        """
        chosen = other_shops(self)
        if not chosen:
            return []
        self._progress("Henter de andre butikkers tilbud …")
        per_chain = max(20, CHAIN_OFFERS_IN_PROMPT // len(chosen))
        result: list[tuple[str, str, dict[str, Any]]] = []
        for dealer_id in chosen:
            try:
                offers = await self.chains.async_offers(dealer_id)
            except (ChainError, ValueError, KeyError, TypeError, AttributeError) as err:
                _LOGGER.warning("Could not read %s's offers: %s", SHOPS[dealer_id], err)
                continue
            running = [o for o in offers if any(runs_on(o, d) for d in dates)][:per_chain]
            result += [(f"k{len(result) + i}", dealer_id, o) for i, o in enumerate(running)]
        return result

    async def _async_offers(self, start: date) -> tuple[Catalog | None, list[Offer]]:
        """Every offer that can be bought on the day a plan is shopped for: two aviser
        can run at once (around Christmas, or one from thursday)."""
        known = [c for c in self._get_catalogs() if c]
        dated = [(c, c.valid_from, c.valid_to) for c in known if c.valid_from and c.valid_to]
        covering = [c for c, first, last in dated if _local_day(first) <= start <= _local_day(last)]
        # The one with most offers first: its offers stay when both have one.
        covering.sort(key=lambda c: -(c.offer_count or 0))
        catalog = merge_catalogs(covering)
        if catalog is None:
            # No dates known (or none for that day): the current avis, unless it is over.
            catalog = next(
                (c for c in known if not c.valid_to or _local_day(c.valid_to) >= start), None
            )
        if catalog is None:
            return None, []
        if (
            self._avis is not None
            and self._search_cache is not None
            and self._avis[0] == catalog.id
        ):
            return catalog, self._avis[1]  # read once while a plan is made
        try:
            offers = await self.client.async_get_offers(catalog.id)
        except RemaError as err:
            _LOGGER.warning("Could not load offers for the meal plan: %s", err)
            return catalog, []
        self._avis = (catalog.id, offers)
        return catalog, offers

    def ai_task_available(self) -> bool:
        """True if an AI Task (not a conversation agent) is chosen or preferred: it can read photos."""
        chosen = str(self.store.settings.get("ai_task_entity") or "")
        if chosen.startswith(f"{AGENT_DOMAIN}."):
            return False
        prefs = self.hass.data.get("ai_task_preferences")
        if prefs is not None and getattr(prefs, "gen_data_entity_id", None):
            return True
        return bool(self.hass.states.async_entity_ids("ai_task"))

    def ai_model(self) -> str | None:
        """Which AI answers: the entity's name, and its model when the integration says."""
        prefs = self.hass.data.get("ai_task_preferences")
        entity_id = self._ai_entity() or getattr(prefs, "gen_data_entity_id", None)
        if not entity_id:
            return None
        name = self._ai_name(entity_id) or str(entity_id)
        entry = er.async_get(self.hass).async_get(str(entity_id))
        device = (
            dr.async_get(self.hass).async_get(entry.device_id)
            if entry and entry.device_id
            else None
        )
        model = getattr(device, "model", None)
        return f"{name} ({model})" if model else name

    async def _async_ask_ai(
        self,
        prompt: str,
        task_name: str,
        attachments: list[dict[str, Any]] | None = None,
        structure: Any | None = None,
    ) -> dict[str, Any]:
        """Ask the AI and get its answer as JSON (``structure``: the shape the answer
        must have, when the AI Task entity can be told; a conversation agent can't).
        It has AI_TIMEOUT seconds for each question."""
        from homeassistant.components.ai_task import async_generate_data  # noqa: PLC0415

        entity_id = self._ai_entity()
        self.ai_raw = ""

        async def ask_once(instructions: str) -> Any:
            if entity_id and entity_id.startswith(f"{AGENT_DOMAIN}."):
                return await self._async_ask_agent(entity_id, instructions)
            shapes: list[Any] = [structure, None] if structure is not None else [None]
            for shape in shapes:
                try:
                    result = await async_generate_data(
                        self.hass,
                        task_name=task_name,
                        entity_id=entity_id,
                        instructions=instructions,
                        attachments=attachments,
                        structure=shape,
                    )
                except HomeAssistantError as err:
                    if shape is not None and re.search(
                        r"schema|structure|response_format|json_schema", str(err), re.IGNORECASE
                    ):
                        _LOGGER.debug(
                            "%s can't take a structure (%s); asking freely", entity_id, err
                        )
                        continue  # once more without the shape
                    if "MAX_TOKENS" in str(err).upper():
                        raise _failed("ai_answer_too_long", error=str(err)) from err
                    if (problem := ai_problem(err, self._ai_name(entity_id))) is not None:
                        raise problem from err
                    raise
                return result.data
            raise AssertionError("unreachable")  # pragma: no cover

        async def ask(instructions: str) -> Any:
            try:
                async with asyncio.timeout(AI_TIMEOUT):
                    answer = await ask_once(instructions)
            except TimeoutError as err:
                raise _failed("ai_timeout", minutes=str(AI_TIMEOUT // 60)) from err
            self.ai_raw = (
                answer
                if isinstance(answer, str)
                else json.dumps(answer, ensure_ascii=False, default=str)
            )[:RAW_ANSWER]
            return answer

        try:
            return extract_json(await ask(prompt))
        except ValueError:
            _LOGGER.debug("AI answer was not valid JSON, asking again")
        try:
            return extract_json(
                await ask(
                    prompt + "\n\nDit forrige svar var ikke gyldig JSON. Svar nu KUN med selve "
                    "JSON-objektet."
                )
            )
        except ValueError as err:
            raise _failed("ai_invalid_json", error=str(err)) from err

    async def _async_ask_agent(self, agent_id: str, instructions: str) -> str:
        """Ask a conversation agent instead of an AI Task: its answer is the reply's text."""
        from homeassistant.components import conversation  # noqa: PLC0415
        from homeassistant.helpers import intent  # noqa: PLC0415

        try:
            result = await conversation.async_converse(
                self.hass,
                instructions,
                None,  # a new conversation each time
                Context(),
                language="da",
                agent_id=agent_id,
            )
        except ValueError as err:  # the agent is gone
            raise HomeAssistantError(str(err)) from err
        response = result.response
        speech = str(response.speech.get("plain", {}).get("speech") or "")
        if response.response_type == intent.IntentResponseType.ERROR:
            error = HomeAssistantError(speech or f"{agent_id} could not answer")
            raise ai_problem(error, self._ai_name(agent_id)) or error
        return speech

    # ------------------------------------------------------------- recipes

    @staticmethod
    def _is_leftovers(day: dict[str, Any]) -> bool:
        return bool(day.get("uses_leftovers_from")) or day.get("type") == "rester"

    async def _async_recipe(self, day: dict[str, Any], plan: dict[str, Any]) -> None:
        """Fill in ingredients and steps for one day, for the household."""
        day.pop("recipe_error", None)
        if self._is_leftovers(day):
            source = day.get("uses_leftovers_from")
            previous = next(
                (d for d in plan["days"] if d["date"] == source),
                None,
            ) or next(
                (
                    d
                    for d in reversed(plan["days"])
                    if d["date"] < day["date"] and not self._is_leftovers(d)
                ),
                None,
            )
            dish = previous["dish"] if previous else "gårsdagens ret"
            day["steps"] = [{"text": f"Varm resten af {dish} op, og server den.", "minutes": 10}]
            day["ingredients"] = []
            day["total_minutes"] = day["total_minutes"] or 15
            day["active_minutes"] = day["active_minutes"] or 5
            return
        recipe: dict[str, Any] | None = None
        if day.get("mealie"):
            try:
                recipe = await self._async_mealie_dish(str(day["mealie"]))
            except MealieError as err:
                _LOGGER.warning("Could not read %s from Mealie: %s", day["mealie"], err)
        own = find_recipe(self.store, day.get("recipe_id"))
        if recipe is None and own and (own["ingredients"] or own["steps"]):
            recipe = own
        if recipe is None:
            recipe = await self._async_write_recipe(day, plan)
        if recipe is None:
            # Why is on the day; what the dish before it was made of is not this one's.
            day.update(ingredients=[], steps=[], tip="", nutrition=None)
            return
        settings = {**self.store.settings, "portion_percent": plan.get("portion_percent", 100)}
        recipe_to_day(recipe, day, recipe_factor(settings, recipe, day))
        if recipe.get("nutrition"):
            day["nutrition"] = recipe["nutrition"]

    async def _async_write_recipe(
        self, day: dict[str, Any], plan: dict[str, Any]
    ) -> dict[str, Any] | None:
        """The AI's recipe for a dish nobody has one for, for RECIPE_PORTIONS adults and
        checked; None (and why, on the day) when there is none fit for the family."""
        prompt = build_recipe_prompt(settings=self.store.settings, day=day, plan=plan)
        task = f"REMA 1000 opskrift {day['date']}"
        shape = recipe_structure(schema_library())
        try:
            raw = await self._async_ask_ai(prompt, task, structure=shape)
        except HomeAssistantError as err:
            _LOGGER.warning("Could not write the recipe for %s: %s", day["date"], err)
            day["recipe_error"] = await async_danish(self.hass, err) or "AI'en svarede ikke"
            return None
        if problems := recipe_problems(raw, self.store.settings):
            # Once more with what was wrong; the better of the two is kept.
            fix = "\n".join(f"- {p}" for p in problems)
            try:
                again = await self._async_ask_ai(
                    f"{prompt}\n\nDin første opskrift havde fejl – ret dem:\n{fix}",
                    task,
                    structure=shape,
                )
            except HomeAssistantError as err:
                _LOGGER.debug("Could not have the recipe for %s put right: %s", day["date"], err)
            else:
                if len(recipe_problems(again, self.store.settings)) < len(problems):
                    raw = again
        cleaned = self._clean_days(
            [{**raw, "date": day["date"]}], [date.fromisoformat(day["date"])]
        )[0]
        names = [str(i["name"]) for i in cleaned["ingredients"]]
        if (bad := food_conflicts(names, self.store.settings)) or not names or not cleaned["steps"]:
            # Never a recipe with something the family can't have, nor half of one.
            day["recipe_error"] = (
                f"Opskriften bruger {bad[0][0]}, men familien har {bad[0][1]}"
                if bad
                else "AI'en skrev ikke en hel opskrift"
            )
            return None
        return {
            "name": str(day["dish"]),
            "type": "normal",
            "servings": RECIPE_PORTIONS,
            "active_minutes": cleaned["active_minutes"],
            "total_minutes": cleaned["total_minutes"],
            "ingredients": cleaned["ingredients"],
            "steps": cleaned["steps"],
            "tip": cleaned["tip"],
            "nutrition": clean_nutrition(raw.get("nutrition")),
        }

    # ------------------------------------------------------------- recipes from elsewhere

    async def _async_mealie_dish(self, slug: str) -> dict[str, Any] | None:
        """The family's own recipe in Mealie, in the collection's shape (not saved)."""
        return mealie_dish(await self.mealie.async_recipe(slug), slug)

    async def _async_web(
        self,
        settings: dict[str, Any],
        start: date,
        offers: list[Offer],
        *,
        new_pages: bool = True,
        wished: list[str] | None = None,
    ) -> list[dict[str, Any]]:
        """The recipes a plan can use besides the collection's and REMA's: the family's
        sites' for the week's main offers and the dishes they named, and their own in
        Mealie. What can't be read is left out; it never stops a plan. ``new_pages``: False
        for *Skift ret*, which uses the pages read for the plan and reads no new ones on
        every press."""
        found: list[dict[str, Any]] = []
        # The switch is about the sites beside REMA's own recipes: another shop has none, so
        # its plans use the sites the family chose whatever it says.
        rema = self.shop == "REMA 1000"
        if settings["recipe_sites"] and (settings["recipe_sites_in_plan"] or not rema):
            found += await self._async_site_recipes(
                settings["recipe_sites"], start, offers, new_pages=new_pages, wished=wished
            )
        if settings["mealie_recipes"] and self.mealie.available:
            self._progress("Henter jeres opskrifter fra Mealie …")
            try:
                for raw in await self.mealie.async_prompt_recipes([]):
                    if dish := mealie_dish(raw, str(raw.get("slug") or "")):
                        found.append(dish)
            except (MealieError, ValueError, KeyError, TypeError, AttributeError) as err:
                _LOGGER.warning("Could not read the recipes in Mealie: %s", err)
        return found

    async def _async_site_recipes(
        self,
        site_ids: list[str],
        start: date,
        offers: list[Offer],
        *,
        new_pages: bool = True,
        wished: list[str] | None = None,
    ) -> list[dict[str, Any]]:
        """Recipes from the family's sites (sites.py): read, checked, linked and priced.
        More of them where REMA's recipes are not at hand: then they are nearly all there is."""
        if not site_ids:
            return []
        self._progress("Finder opskrifter på jeres madsider …")
        alone = not self.rema_catalog.recipes or self.shop != "REMA 1000"
        return await async_site_recipes(
            self,
            start,
            avis=(None, offers),
            most=36 if alone else 12,
            alone=alone,
            new_pages=new_pages,
            wished=wished or [],
        )

    async def _async_keep(self, recipe: dict[str, Any]) -> dict[str, Any]:
        """A recipe that is used goes in the family's collection with its products. One
        they already have (and may have changed) is used as it is; a full collection is
        no reason to lose the plan."""
        if recipe.get("id") and (own := find_recipe(self.store, recipe["id"])) is not None:
            return own
        for key in ("url", "rema_slug"):
            if recipe.get(key) and (
                own := next((r for r in self.store.recipes if r.get(key) == recipe[key]), None)
            ):
                return own
        await kept_links.async_link(self, recipe)
        try:
            return await async_save_recipe(self.store, {**recipe, "id": None})
        except HomeAssistantError as err:
            _LOGGER.warning("%s was not saved in the collection: %s", recipe.get("name"), err)
            return recipe

    async def async_generate(
        self,
        start: date,
        skip: set[date] | None = None,
        *,
        surprise: bool = False,
        picks: dict[str, dict[str, Any]] | None = None,
        base_id: str | None = None,
        day_kinds: dict[str, Any] | None = None,
        use_freezer: bool = False,
    ) -> dict[str, Any]:
        """Make, price and store a plan (make.py). Returns the plan."""
        from .make import async_make  # noqa: PLC0415

        return await async_make(
            self,
            start,
            skip,
            surprise=surprise,
            picks=picks,
            base_id=base_id,
            day_kinds=day_kinds,
            use_freezer=use_freezer,
        )

    async def async_mealie_sync(self, plan: dict[str, Any], force: bool = False) -> int:
        """Put a plan's dinners in Mealie's calendar (when switched on, or asked)."""
        if not force and not (self.store.settings["mealie_calendar"] and self.mealie.available):
            return 0
        try:
            count = await self.mealie.async_sync_calendar(plan)
        except MealieError as err:
            if force:
                raise
            _LOGGER.warning("Could not fill Mealie's calendar: %s", err)
            return 0
        finally:
            await self.store.async_save()
        return count

    async def async_regenerate_recipe(self, plan_id: str, day_date: str) -> dict[str, Any]:
        """Write one day's recipe again. The AI writes it without the plan's lock (lock.py,
        rule 2); it is kept only if the day is as it was when the AI was asked."""
        day = self._day(plan_id, day_date)
        if not day.get("dish") or day.get("type") in ("tom", TEXT_TYPE):
            raise _invalid("day_no_dish")  # cleared, or a text, meanwhile: nothing to ask for
        before = copy.deepcopy(day)
        written = copy.deepcopy(day)
        await self._async_recipe(written, self.store.get_plan(plan_id) or {})
        async with self._send_lock:
            plan = self.store.get_plan(plan_id)
            day = self._day(plan_id, day_date)
            if plan is None or day != before:
                raise _invalid("day_changed")  # from another phone meanwhile
            if error := written.get("recipe_error"):
                day["recipe_error"] = error  # the recipe it had is better than none
            else:
                needs.know_lines(plan, self.store.settings)
                day.clear()
                day.update(written)
                await needs.async_sync(self, plan)
            await self.store.async_save()
            self._notify()
        if error:
            raise _failed("recipe_failed", error=str(error))
        return day

    def _day(self, plan_id: str, day_date: str) -> dict[str, Any]:
        plan = self.store.get_plan(plan_id)
        day: dict[str, Any] | None = (
            next((d for d in plan["days"] if d["date"] == day_date), None) if plan else None
        )
        if day is None:
            raise _invalid("day_not_found")
        return day

    async def _async_ai_choices(self, plan: dict[str, Any]) -> None:
        """One question to the AI about the lines the matcher is not sure of: which
        of the products found is the ingredient, or none of them. Its pick is a
        better first choice for the family's check; the line stays marked for it.
        """
        # A new plan's lines get their ids here: the AI's answer names them, and
        # the panel's Behold and Har det do too.
        ensure_line_ids(plan)
        unsure = [
            line
            for line in plan["shopping"]
            if needs_review(line) and line.get("alternatives") and not line.get("product_id")
        ]
        if not unsure or not self.ai_available():
            return
        options: dict[str, dict[int, dict[str, Any]]] = {}
        rows: list[str] = []
        for line in unsure:
            found = [line["product"]] if line.get("product") else []
            found += [a for a in line["alternatives"] if a["id"] not in {p["id"] for p in found}]
            options[line["id"]] = {int(p["id"]): p for p in found[:6]}
            need = (
                f" ({line['amount']:g} {line['unit']})"
                if line.get("amount") and line.get("unit") and line["unit"] != "pk"
                else ""
            )
            rows.append(
                f"{line['id']} | {line['name']}{need} | "
                + "; ".join(
                    f"{pid}: {p['name']}"
                    + (
                        f" ({str(p['underline']).split('/')[0].strip()})"
                        if p.get("underline")
                        else ""
                    )
                    for pid, p in options[line["id"]].items()
                )
            )
        prompt = "\n".join(
            [
                "Du hjælper en dansk familie med indkøb i REMA 1000. For hver ingrediens fra deres "
                "madplan står de varer, butikkens søgning fandt. Vælg den vare, der ER ingrediensen "
                "til en ret: den rigtige slags (fersk kød, ikke pålæg; frisk peberfrugt, ikke "
                "strimler på dåse; nudler, ikke cupnudler; almindelig størrelse), ikke en "
                "færdigret, en sauce eller noget med smag af ingrediensen. Er ingen af varerne "
                "ingrediensen, så svar null for den. Svar for alle linjer.",
                "",
                "linje-id | ingrediens | varer (vare-id: navn (størrelse)):",
                *rows,
                "",
                "SVARFORMAT: kun gyldig JSON, præcis sådan:",
                json.dumps(
                    {"choices": [{"line": unsure[0]["id"], "product": None}]}, ensure_ascii=False
                ),
            ]
        )
        try:
            raw = await self._async_ask_ai(
                prompt, "REMA 1000 varevalg", structure=choices_structure(schema_library())
            )
        except HomeAssistantError as err:
            _LOGGER.debug("The AI could not help choose products: %s", err)
            return
        picks = {
            str(c.get("line")): c.get("product")
            for c in raw.get("choices") or []
            if isinstance(c, dict)
        }
        by_id = {line["id"]: line for line in unsure}
        for line_id, pick in picks.items():
            line = by_id.get(line_id)
            if line is None:
                continue
            current = (line.get("product") or {}).get("id")
            if pick is None or not isinstance(pick, int):
                if current is not None:
                    line["confidence"] = "low"
                    line["note"] = "AI'en mener ikke, nogen af varerne passer – tjek den"
                continue
            if pick not in options[line_id] or pick == current:
                if pick == current and line.get("confidence") == "low":
                    line["confidence"] = "medium"
                continue
            try:
                products = await self.client.async_get_products([pick])
            except RemaError:
                continue
            product = next((p for p in products if p.id == pick and p.price), None)
            if product is None:
                continue
            spec = line_spec(line)
            self._apply(
                line,
                product,
                line_packages(line, product, spec.piece_g),
            )
            for key in ("confidence", "note"):
                line.pop(key, None)  # said about the product it had
            settle(line, free=self._free(line))
            if line["confidence"] != "high":
                line["note"] = "AI'en valgte denne blandt mulighederne – tjek den"
            line["alternatives"] = [a for a in line["alternatives"] if a["id"] != pick] + (
                [_alternative_from(options[line_id][current])]
                if current in options[line_id]
                else []
            )
        plan["total"] = plan_total(plan["shopping"])

    async def _async_price_lines(
        self,
        shopping: list[dict[str, Any]],
        offers: list[Offer],
        at: datetime | None = None,
        late: dict[int, date] | None = None,
    ) -> None:
        """Find and price REMA products for shopping lines (offers as "o<index>")."""
        settings = self.store.settings
        offer_names = {f"o{i}": offer.heading for i, offer in enumerate(offers)}
        by_name = {heading: key for key, heading in reversed(offer_names.items())}
        by_id = {f"o{i}": offer for i, offer in enumerate(offers)}
        late_days = {f"o{i}": day for i, day in (late or {}).items()}
        for line in shopping:
            offer_id = str(line.get("offer") or "")
            if (named := line.get("offer_name")) and offer_names.get(offer_id) != named:
                # Priced before: the offers' order may have changed since, so its
                # number can be another offer now. Not read this time: as it was.
                if not offers:
                    continue
                offer_id = by_name.get(named, "")
                line["offer"] = offer_id or None
            elif (offer := by_id.get(offer_id)) is not None and not offer_fits(line, offer):
                offer_id, line["offer"] = "", None  # the AI named another thing's offer
            if offer_id and free_words({**line, "product": None}, settings):
                # "Spaghetti (glutenfri)" is never the week's ordinary spaghetti (law 4).
                offer_id, line["offer"] = "", None
            line["offer_name"] = offer_names.get(offer_id)
            # A thursday offer is bought (and priced) on its first day.
            day = late_days.get(offer_id) if settings["shop_late_week"] else None
            line["buy_from"] = day.isoformat() if day else None

        # Which of REMA's products the offers the dishes are built on are for.
        used = {str(line.get("offer") or "") for line in shopping} & by_id.keys()
        try:
            looked_up = await self.client.async_get_offer_products([by_id[o] for o in used])
        except RemaError as err:
            _LOGGER.debug("Could not look up the offers' products: %s", err)
        else:
            by_id |= {
                key: offer for key in used for offer in looked_up if offer.id == by_id[key].id
            }

        semaphore = asyncio.Semaphore(SEARCH_CONCURRENCY)

        async def match(line: dict[str, Any]) -> None:
            offer = by_id.get(str(line.get("offer") or ""))
            async with semaphore:
                await self._async_match_on_day(line, at, offer)

        await asyncio.gather(*(match(line) for line in shopping))

    @staticmethod
    def _clean_days(raw_days: list[Any], dates: list[date]) -> list[dict[str, Any]]:
        by_date = {
            str(day.get("date")): day
            for day in raw_days
            if isinstance(day, dict) and day.get("date")
        }
        ordered = [d for d in raw_days if isinstance(d, dict)]
        days = []
        for idx, current in enumerate(dates):
            day = by_date.get(current.isoformat()) or (ordered[idx] if idx < len(ordered) else {})
            days.append(
                {
                    "date": current.isoformat(),
                    "weekday": WEEKDAYS_DA[current.weekday()],
                    "dish": str(day.get("dish") or NO_DISH)[:300],
                    "type": str(day.get("type") or "normal")[:20],
                    "favorite_id": day.get("favorite_id") or None,
                    "uses_leftovers_from": day.get("uses_leftovers_from") or None,
                    "makes_leftovers": bool(day.get("makes_leftovers")),
                    "servings": int(_num(day.get("servings"), 4) or 4),
                    "active_minutes": int(_num(day.get("active_minutes"), 0) or 0),
                    "total_minutes": int(_num(day.get("total_minutes"), 0) or 0),
                    "ingredients": [
                        {
                            "name": str(i.get("name") or "")[:200],
                            "amount": str(i.get("amount") or "")[:60],
                        }
                        for i in day.get("ingredients") or []
                        if isinstance(i, dict) and i.get("name")
                    ],
                    "steps": [
                        {
                            "text": str(st.get("text") if isinstance(st, dict) else st)[:1000],
                            "minutes": int(_num(st.get("minutes"), 0) or 0)
                            if isinstance(st, dict)
                            else 0,
                        }
                        for st in day.get("steps") or []
                        if st
                    ],
                    "tip": str(day.get("tip") or "")[:500],
                    "mealie": str(day["mealie"])[:200] if day.get("mealie") else None,
                    "recipe_id": str(day["recipe_id"])[:40] if day.get("recipe_id") else None,
                    # The shopping list's items for this dish (from the overview).
                    "uses": [
                        str(name).strip()[:200]
                        for name in (day.get("uses") or [])[:30]
                        if isinstance(name, str) and name.strip()
                    ]
                    if isinstance(day.get("uses"), list)
                    else [],
                }
            )
        return days

    @staticmethod
    def _clean_line(item: Any) -> dict[str, Any] | None:
        if not isinstance(item, dict) or not item.get("name"):
            return None
        raw = str(item["name"]).strip()[:200]
        if is_tap_water(raw):
            return None
        name = ingredient_name(raw)
        if not name:
            return None
        line = {
            "name": name,
            "amount": _num(item.get("amount")),
            "unit": str(item.get("unit") or "").strip().lower()[:10] or None,
            "search": ingredient_name(str(item.get("search") or name))[:80] or name[:80],
            "category": str(item.get("category") or "Andet")[:40],
            "offer": item.get("offer") or None,
            "must_have": False,
            "product_id": None,
        }
        if query := stock_cubes(name):
            line.update(
                name=query[:1].upper() + query[1:],
                search=query,
                amount=1,
                unit="pk",
                stock_cubes=True,
            )
        if diet := diet_words(raw):
            line["diet"] = diet
        spec = spec_for(raw, str(line["search"]), str(line["category"]), item.get("key"))
        if not apply_spec(line, spec):
            return None
        if spec.entry is not None and spec.entry is catalogue_entry(item.get("key")):
            # The AI's catalogue key, kept for matching the line again; and whether
            # only the AI says so (the search term is the key's from now on).
            line["catalog"] = spec.entry.key
            if spec.guessed:
                line["guessed"] = True
        return line

    # ------------------------------------------------------------- what is in the products

    async def async_read_labels(
        self, products: Iterable[Mapping[str, Any]], most: int = AT_ONCE
    ) -> None:
        """Read what the shop itself writes is in some products, for a family that can't
        have something: now as many as may be, the rest by and by. Where it can't be read
        the names are gone by."""
        if has_rules(self.store.settings):
            known = self.store.declarations
            known.fill(self.client, await known.async_read(self.client, products, most))

    async def async_read_plan(self, plan: dict[str, Any]) -> None:
        """Read what is in the products on a plan's list."""
        lines = plan.get("shopping") or []
        await self.async_read_labels(
            [line["product"] for line in lines if line.get("product") and not line.get("buy_at")]
        )

    async def async_look_again(self) -> None:
        """What the family can't have was changed: look the plans to come through by the
        products' own texts too (by their names it was done as the settings were saved)."""
        today = dt_util.now().date().isoformat()
        for plan in [*self.store.plans, *self.store.freezer_plans]:
            if str(plan.get("end_date") or "") >= today:
                await self.async_read_plan(plan)
        await self.store.async_save()
        self._notify()

    # ------------------------------------------------------------- sending

    async def async_quick_add(self, text: str) -> dict[str, Any]:
        """Add something typed by a person: a matching REMA product, else free text."""
        amount, name = parse_quick_add(text)
        if not name:
            raise _invalid("empty_quick_add")
        line: dict[str, Any] = {
            "name": name,
            "search": name,
            "amount": amount,
            "unit": "pk",
            "category": None,
            "offer": None,
            "must_have": False,
            "product_id": None,
            "prefer": "relevance",
        }
        await self._async_match(line)
        # "Havremælk" is not cow's milk: the words themselves, then. What they asked for by
        # name is theirs to ask for, but it is said what is in it. The product is judged by
        # what the shop writes is in it, as on any other way to a list (safety.async_clear).
        await async_clear(self, [line], strict=False)
        settings = self.store.settings
        looked = look(line, settings, self.store.declarations.texts)
        product = None if is_unsafe(line) else line.get("product")
        note = line.get("note")
        if looked.has or looked.may:
            said = look({"name": name}, settings) if product is None else looked
            told = [f"Har {', '.join(said.has)} i"] if said.has else []
            told += [f"Læs på pakken: kan indeholde {', '.join(said.may)}"] if said.may else []
            if looked.has and not said.has and line.get("product"):
                told = [
                    f"{line['product']['name']} har {', '.join(looked.has)} i, så kun ordet er skrevet på listen"
                ]
            note = ". ".join(told) or note
        if product:
            await self._add_items([{"product_id": product["id"], "amount": line["packages"]}])
            added = (
                f"{line['packages']} × {product['name']}"
                if line["packages"] > 1
                else product["name"]
            )
            if product.get("underline"):
                added += f" ({product['underline'].split('/')[0].strip()})"
        else:
            # Never without the word the family can't do without: "Spaghetti (glutenfri)".
            name = sent_name({"name": name, "added": True}, settings)
            await self._add_items([{"name": name, "amount": amount}])
            added = f"{amount} × {name}" if amount > 1 else name
        if looked.has:
            # Typed on a to-do list or in a field: no screen of Middagsro shows it.
            await self.async_warn(f"{added} er sat på listen", f"{note}.")
        return {
            "text": text,
            "added": added,
            "product_id": product["id"] if product else None,
            "free_text": product is None,
            "note": note,
        }

    async def async_send(
        self,
        plan_id: str | None = None,
        part: str = "main",
        line_id: str | None = None,
        strict: bool = True,
        line_ids: list[str] | None = None,
    ) -> dict[str, Any]:
        """Put a plan's shopping list on the primary REMA list.

        part: "main" (bought on the shopping day), "late" (the items for later
        in the week, e.g. thursday offers) or "all". line_id: just that line.
        line_ids: just those (what is on the shop's list, shoplist.py).
        strict: with the setting "review", refuse while uncertain lines wait
        to be looked at (a send nobody is watching goes without them instead).

        One send at a time. Each line is marked sent the moment its item is on
        the REMA list, so if REMA fails halfway, the next send only sends the rest.
        """
        async with self._send_lock:
            return await self._async_send(plan_id, part, line_id, strict, line_ids)

    async def _async_send(
        self,
        plan_id: str | None,
        part: str,
        line_id: str | None = None,
        strict: bool = True,
        line_ids: list[str] | None = None,
    ) -> dict[str, Any]:
        plan = self.store.get_plan(plan_id) if plan_id else self.store.latest_plan
        if plan is None:
            raise _invalid("no_plan" if not plan_id else "plan_not_found")
        if waiting := waiting_dishes(plan):
            # A new dish is bought for only once the family has said yes to it.
            raise _invalid("new_dishes_waiting", dishes=", ".join(waiting))
        if plan.get("kind") == "freezer":
            plan["portions_locked"] = True
            await self.store.async_save()
        await self.async_follow([plan])  # a household saved before a power cut
        if not await self.async_settle_sending(plan):
            raise _failed("list_unread", shop=self.shop)  # what got there last time is unknown
        if not await self.async_settle_etilbud(plan):
            raise _failed("list_unread", shop="eTilbudsavis")  # the same, there
        lines = [
            line
            for line in plan["shopping"]
            if (
                line.get("id") == line_id
                if line_id
                else line.get("id") in line_ids
                if line_ids is not None
                else part == "all" or bool(line.get("buy_from")) == (part == "late")
            )
            and not line.get("buy_at")  # bought in another shop
            and not line.get("sent")  # already in the REMA app
            and not line.get("bought")  # ticked off in Middagsro itself
            and not in_etilbud(line)  # the family's list this week is eTilbudsavis
        ]
        if line_id and not lines:
            raise _invalid("line_not_found")
        lines = [line for line in lines if not line.get("skipped") or line_id]
        if not line_id and line_ids is None:
            # The lines the family should look at first: by their setting, the
            # send waits for that, or goes without them.
            unsure = [line for line in lines if needs_review(line)]
            mode = self.store.settings["uncertain_items"]
            if unsure and mode == "review" and strict:
                count = f"{len(unsure)} vare" if len(unsure) == 1 else f"{len(unsure)} varer"
                raise _invalid("review_needed", count=count)
            if unsure and mode in ("review", "skip"):
                lines = [line for line in lines if line not in unsure]
        # What the family can't have is never sent, whatever their setting is.
        await self.async_read_plan(plan)
        lines = await async_clear(self, lines, plan=plan, strict=strict)
        cart = getattr(self.client, "cart", None)
        if cart is not None and plan.get("bilka_rematch"):
            for line in lines:
                if line.get("bilka_price_store") == cart.store_id:
                    continue
                product = line.get("product") or {}
                # A product explicitly chosen in the current store is already valid.
                if not product or not self.bilka.known([product["id"]]):
                    for key in ("product_id", "offer", "offer_name", "price_source"):
                        line.pop(key, None)
                    await self._async_match(line)
                line["bilka_price_store"] = cart.store_id
            await self.store.async_save()
        # The offers' products and prices as REMA has them now (once they run).
        try:
            await self._async_refresh_lines(plan, lines)
        except RemaError as err:
            _LOGGER.debug("Could not look at the offers again before sending: %s", err)
        await asyncio.gather(*(self._async_resolve_avis_item(line) for line in lines))
        # The products may be other ones now.
        lines = await async_clear(self, lines, plan=plan, strict=False)
        plan["total"] = plan_total(plan["shopping"])
        missing: list[dict[str, Any]] = []
        if cart is not None:
            missing = [
                {
                    "id": line["id"],
                    "name": line["name"],
                    "amount": line.get("amount"),
                    "unit": line.get("unit"),
                }
                for line in lines
                if not line.get("product")
            ]
            # A skipped ingredient stays unsent and editable in Middagsro.
            lines = [line for line in lines if line.get("product")]
            plan["missing_products"] = missing
        pairs: list[tuple[dict[str, Any], dict[str, Any]]] = []
        for line in lines:
            line.pop("on_list", None)
            line.setdefault("id", uuid.uuid4().hex[:8])
            item = list_entry(line)
            if getattr(self.client, "cart", None) is not None:
                item["transfer_id"] = ":".join(
                    str(part)
                    for part in (
                        plan["id"], line["id"], plan.get("transfer_revision", 0), line.get("resent")
                    )
                    if part is not None
                )  # fmt: skip
            elif item.get("product_id"):
                # If the shop no longer sells it: with the word the family can't do without.
                item["text"] = sent_name(line, self.store.settings, bare=True)
            pairs.append((line, item))
        if self.store.settings["must_haves_once"] and not line_id:
            pairs = await self._async_skip_listed(pairs)
        stamp = dt_util.now().isoformat()
        sent: list[str] = []
        try:
            await self._async_put_on(pairs, stamp, sent)
        except (RemaError, HomeAssistantError, asyncio.CancelledError):
            if sent:  # what got there stays sent; the rest is sent next time
                plan["last_sent"] = {"at": stamp, "ids": sent}
            await self.store.async_save()
            self._notify()
            raise
        # Sent: the lines leave the family's list in the panel (the basket is empty),
        # and the next send only has what was added since. They can be put back.
        if lines:
            for line in lines:
                line["sent"] = stamp
                line.pop("sending", None)
            plan["last_sent"] = {"at": stamp, "ids": [line["id"] for line in lines]}
        if line_id or (line_ids is not None and waits_in_basket(plan)):
            # Some of it now: the rest of the list is sent as before.
            await self.store.async_save()
            self._notify()
            return plan
        for key in {"main": ("send_at",), "late": ("late_send_at",)}.get(
            part, ("send_at", "late_send_at")
        ):
            plan.pop(key, None)  # sent: nothing left to send automatically
            self._cancel_send(plan["id"], key)
        if missing:
            plan["status"] = "draft"
            await self.store.async_save()
        else:
            await self.store.async_mark_sent(plan["id"], part)
        self._notify()
        return plan

    async def async_follow(self, plans: list[dict[str, Any]] | None = None) -> None:
        """Plans marked to follow a new household (``follow``, saved with the settings,
        storage.py) follow it now: when it is saved, at the start, and before a send."""
        marked = [plan for plan in plans or self.store.plans if plan.get("follow")]
        for plan in marked:
            gone = await needs.async_sync(self, plan)
            await self.async_unlist(gone, plan)
        if marked:
            await self.store.async_save()

    async def async_unlist(
        self, lines: list[dict[str, Any]], plan: dict[str, Any] | None = None
    ) -> None:
        """Take lines that were sent, and have left the plan (or are left out), off the
        shop's list again (the amount sent is taken off; a line bought already is left).
        What the shop doesn't take off now is back on ``plan``, and tried again after
        the next change (needs.py)."""
        for line in lines:
            # On the list in eTilbudsavis, which follows by itself; or on one Middagsro
            # doesn't follow any more (etilbud.py): never on the shop's own.
            there = line.pop("etilbud", None) or line.pop("etilbud_left", None)
            if there and not line.get("buy_at"):
                line.pop("sent", None)
        sent = [
            line
            for line in lines
            if (line.get("sent") or line.get("sending"))
            and not line.get("buy_at")
            and not line.get("must_have")
        ]
        if not sent:
            return
        if plan is None:
            plan = next(
                (p for p in self.store.plans if any(x in p["shopping"] for x in sent)), None
            )
        if plan is None:
            return
        await needs.async_name_sent(self, sent)  # sent by 3.1, and not named at the start
        await self.async_settle_sending(plan, sent)
        await needs.take_back(self, plan, sent)

    async def async_name_sent(self) -> None:
        """At the start: the names that lines sent before 3.2 were written with, so every
        way of taking one off finds it on the shop's list (needs.py)."""
        if await needs.async_name_sent(self, needs.every_line(self.store.plans)):
            await self.store.async_save()

    # ------------------------------------------------------------- the shop's list

    async def async_settle_etilbud(self, plan: dict[str, Any]) -> bool:
        """Lines that were on their way to eTilbudsavis when the answer was lost: on it, if
        the list there has them; else in the basket, for any list. False when the list
        couldn't be read (they wait). Without eTilbudsavis they are in the basket."""
        from .etilbud import EtilbudError, etilbud_list  # noqa: PLC0415

        if not any(on_way_to_etilbud(line) for line in plan["shopping"]):
            return True
        shared = etilbud_list(self.hass)
        if shared.ready:
            try:
                await shared.async_refresh(force=True)
            except EtilbudError as err:
                _LOGGER.debug("Could not read eTilbudsavis to see what got there: %s", err)
                return False
            return not any(on_way_to_etilbud(line) for line in plan["shopping"])
        for line in plan["shopping"]:
            if on_way_to_etilbud(line):
                del line["etilbud"]
        await self.store.async_save()
        return True

    async def async_settle_sending(
        self, plan: dict[str, Any], lines: list[dict[str, Any]] | None = None
    ) -> bool:
        """Lines that were on their way to the shop when it stopped answering, or the power
        went: sent, if the list has them now (``sending`` holds how many it should have).
        False when the list couldn't be read."""
        waiting = [x for x in (plan["shopping"] if lines is None else lines) if x.get("sending")]
        if not waiting:
            return True
        try:
            shopping_list = await self.client.async_get_primary_list()
        except (RemaError, HomeAssistantError) as err:
            _LOGGER.debug("Could not read the list to see what got there: %s", err)
            return False
        for line in waiting:
            note = line.pop("sending")
            if shopping_list.held(list_entry(line)) >= int(note.get("want") or 0):
                line["sent"] = note.get("at") or dt_util.now().isoformat()
                line.pop("put_again", None)
        await self.store.async_save()
        return True

    async def _async_put_on(
        self, pairs: list[tuple[dict[str, Any], dict[str, Any]]], stamp: str, sent: list[str]
    ) -> None:
        """Put lines' items on the shop's list. Before the first is written, each line is
        noted (``sending``, with how many the list should have then) and saved, so a lost
        answer or a power cut is looked up on the list instead of sent twice."""
        if not pairs:
            return
        by_item = {id(item): line for line, item in pairs}

        async def noted(items: list[dict[str, Any]]) -> None:
            for item in items:
                line = by_item[id(item)]
                line["sending"] = {"at": stamp, "want": item["want"]}
                if not item.get("product_id"):
                    line["sent_as"] = item["name"]  # found by it until it is off the list
            await self.store.async_save()

        def on_added(item: dict[str, Any]) -> None:
            line = by_item[id(item)]
            line["sent"] = stamp
            line.pop("sending", None)
            line.pop("put_again", None)
            sent.append(line["id"])
            if line.get("product") and not item.get("product_id"):
                # The shop no longer takes the product: it was put on by its name.
                line.update(product=None, product_id=None, cost=None, note=NOT_SOLD)
                line["sent_as"] = item["name"]

        await self._add_items([item for _, item in pairs], on_added, noted)
        for line, _item in pairs:  # all there
            line["sent"] = line.get("sent") or stamp
            line.pop("sending", None)
            line.pop("put_again", None)

    async def async_retry_lists(self) -> None:
        """What a shop didn't take, or didn't answer about, is tried again now and then,
        also when nobody changes the plan (needs.py: unlisting, stuck, put_again, sending,
        taking). The shop is asked first, without the lock (lock.py, rule 2): while it
        doesn't answer, nobody waits for it. After a day the family is told, and it is
        let go (``LIST_TRIES``)."""
        await self.async_name_sent()  # the start couldn't read the list
        plans = [plan for plan in self.store.plans if waits_for_shop(plan)]
        if not plans:
            return
        answers = True
        if self._take_items is not None:
            try:
                await self.client.async_get_primary_list()
            except (RemaError, HomeAssistantError) as err:
                _LOGGER.debug("The list is tried again later: %s", err)
                answers = False
        for plan in plans:
            given_up: list[str] = []
            async with self._send_lock:
                if self.store.get_plan(plan["id"]) is not plan:
                    continue
                # Counted first: a try that fails in any way still counts.
                tries = int(plan.get("list_tries", 0) or 0) + 1
                plan["list_tries"] = tries
                try:
                    await self.async_settle_etilbud(plan)  # eTilbudsavis: answers by itself
                except Exception:
                    _LOGGER.exception("eTilbudsavis is looked at again later")
                if answers:
                    try:
                        if plan.get("follow"):
                            await self.async_follow([plan])  # a power cut came between
                        else:
                            await needs.async_sync(self, plan)
                    except (RemaError, HomeAssistantError) as err:
                        _LOGGER.debug("The list is tried again later: %s", err)
                    except Exception:
                        _LOGGER.exception("The list is tried again later")
                if not waits_for_shop(plan):
                    plan.pop("list_tries", None)
                elif tries >= LIST_TRIES:
                    plan.pop("list_tries", None)
                    given_up = needs.give_up_waiting(plan)
                await self.store.async_save()
                self._notify()
            if given_up:
                await self._async_tell(
                    f"Tjek listen i {self.shop}",
                    f"{self.shop} har ikke svaret i et døgn, så Middagsro har opgivet at rette "
                    f"listen der. Se efter: {', '.join(given_up[:8])}.",
                )

    async def async_put_again(self, plan: dict[str, Any], lines: list[dict[str, Any]]) -> None:
        """Put lines on the shop's list again (a name with a new amount). What doesn't get
        there is tried again after the next change."""
        if not await self.async_settle_sending(plan, lines):
            for line in lines:
                line["put_again"] = True
            return
        lines = [line for line in lines if not line.get("sending")]
        for line in lines:
            line.pop("sent", None)
        try:
            await self._async_put_on(
                [(line, list_entry(line)) for line in lines], dt_util.now().isoformat(), []
            )
        except (RemaError, HomeAssistantError) as err:
            _LOGGER.warning("Could not put %s back on the list: %s", lines[0]["name"], err)
            for line in lines:
                if not line.get("sent"):
                    line["put_again"] = True  # unless it is found there (sending)

    async def _async_skip_listed(
        self, pairs: list[tuple[dict[str, Any], dict[str, Any]]]
    ) -> list[tuple[dict[str, Any], dict[str, Any]]]:
        """Leave out the must-haves that are on the REMA list already (and not bought).

        They count as sent, so they leave the basket here; line["on_list"] says why.
        """
        if not any(line.get("must_have") for line, _ in pairs):
            return pairs
        try:
            shopping_list = await self.client.async_get_primary_list()
        except RemaError as err:
            _LOGGER.debug("The REMA list was not read, every item is sent: %s", err)
            return pairs
        keep = []
        for line, item in pairs:
            existing = (
                shopping_list.find(product_id=item.get("product_id"), name=item.get("name"))
                if line.get("must_have")
                else None
            )
            if existing is not None and not existing.bought:
                line["on_list"] = True
            else:
                keep.append((line, item))
        return keep

    async def _async_resolve_avis_item(self, line: dict[str, Any]) -> None:
        """An avis item REMA didn't have when the plan was made: REMA's product now.

        From 02:00 on an offer's first day REMA has its products (unless it is
        a partivare, only sold in the shops); then the line gets the real
        product, at REMA's price. Otherwise it stays free text.
        """
        item = line.get("avis_item")
        if line.get("product") or not item or not item.get("product_ids"):
            return
        try:
            products = await self.client.async_get_products(list(item["product_ids"]))
        except RemaError as err:
            _LOGGER.debug("Could not look up %s: %s", item["name"], err)
            return
        candidates: list[Product] = []
        for text in (line["search"], line["name"], item["name"]):
            candidates, _penalty = self._candidates(line, products, text, limit=len(products))
            if candidates:
                break
        if not candidates:
            return

        def cost(product: Product) -> float:
            return packages_needed(line.get("amount"), line.get("unit"), product) * (
                product.price or 0
            )

        chosen = min(candidates, key=cost)
        self._apply(line, chosen, packages_needed(line.get("amount"), line.get("unit"), chosen))
        line["note"] = None
        line.pop("price_source", None)  # REMA's own price now

    async def async_refresh_offers(self, plan_id: str, part: str = "all") -> dict[str, Any]:
        """Match a plan's offer items again, now REMA has the offers' products and prices.

        A plan is made from the avis days before it starts; REMA gets the
        offers' products and prices at 02:00 on their first day (a new product
        like the 600 g salmon fillet only appears then). Items whose offer has
        not started yet are left as they are.
        """
        plan = self.store.get_plan(plan_id)
        if plan is None:
            raise _invalid("plan_not_found")
        lines = [
            line
            for line in plan["shopping"]
            if part == "all" or bool(line.get("buy_from")) == (part == "late")
        ]
        await self._async_refresh_lines(plan, lines)
        if needs.is_followed(plan):  # an older plan waits until the family changes it
            await needs.async_sync(self, plan)
        await self.store.async_save()
        self._notify()
        return plan

    async def async_rematch_all(self, plan_id: str) -> dict[str, Any]:
        """Find every unsent item of a plan again; the list still follows the dinners."""
        plan = await super().async_rematch_all(plan_id)
        if needs.is_followed(plan):
            await needs.async_sync(self, plan)
            await self.store.async_save()
            self._notify()
        return plan

    async def async_rematch_missing(self, plan_id: str) -> dict[str, Any]:
        """Retry only unresolved, unsent recipe lines; preserve transfer identities."""
        async with self._send_lock:
            plan = self.store.get_plan(plan_id)
            if plan is None:
                raise _invalid("plan_not_found")
            again = []
            for line in plan["shopping"]:
                if not is_lost(line):
                    if any(
                        line.get(key)
                        for key in ("product", "avis_item", "sent", "bought", "done", "added",
                                    "must_have", "buy_at", "skipped")
                    ):  # fmt: skip
                        continue
                    line["name"] = ingredient_name(line["name"])
                    line["search"] = ingredient_name(line["search"])
                again.append(line)
            await self._async_find_again(plan, again)
            await needs.async_sync(self, plan)
            missing = {
                line["id"]
                for line in plan["shopping"]
                if not line.get("product") and not line.get("sent")
            }
            if "missing_products" in plan:
                plan["missing_products"] = [
                    item for item in plan["missing_products"] if item["id"] in missing
                ]
            await self.store.async_save()
            self._notify()
            return plan

    async def _async_refresh_lines(self, plan: dict[str, Any], lines: list[dict[str, Any]]) -> None:
        now = dt_util.utcnow()
        due = [
            line
            for line in lines
            if line.get("offer_name")
            and not line.get("must_have")
            and not line.get("added")
            and not line.get("product_id")
            and not line.get("buy_at")
            and not line.get("sent")  # what is on the shop's list already stays as it is
            and prices_from(date.fromisoformat(line.get("buy_from") or plan["start_date"])) <= now
        ]
        catalog_id = (plan.get("catalog") or {}).get("id")
        if not due or not catalog_id:
            return
        offers = await self.client.async_get_offers(catalog_id)
        by_heading = {
            offer.heading: offer
            for offer in await self.client.async_get_offer_products(
                [o for o in offers if o.heading in {line["offer_name"] for line in due}]
            )
        }
        semaphore = asyncio.Semaphore(SEARCH_CONCURRENCY)

        async def refresh(line: dict[str, Any]) -> None:
            offer = by_heading.get(line["offer_name"])
            if offer is None:
                return  # not in the avis any more: leave it
            async with semaphore:
                await self._async_match(line, None, offer)
                await self._async_settle_offer(line, None, offer)

        await asyncio.gather(*(refresh(line) for line in due))
        plan["total"] = plan_total(plan["shopping"])
        plan["refreshed_at"] = now.isoformat()

    @callback
    def _schedule_refreshes(self, plan: dict[str, Any]) -> None:
        """Look at the plan's offers again at 02:00 on the shopping day (and thursday)."""
        now = dt_util.utcnow()
        main_at = prices_from(date.fromisoformat(plan["start_date"]))
        if main_at > now:
            plan["refresh_at"] = main_at.isoformat()
            self._schedule_send(plan, "refresh_at")
        late = sorted(line["buy_from"] for line in plan["shopping"] if line.get("buy_from"))
        if late and prices_from(date.fromisoformat(late[0])) > now:
            plan["late_refresh_at"] = prices_from(date.fromisoformat(late[0])).isoformat()
            self._schedule_send(plan, "late_refresh_at")

    async def async_tell_interrupted(self) -> None:
        """After a restart in the middle of making a plan: say so, instead of nothing."""
        if self.store.making is None:
            return
        self._set_status("error", INTERRUPTED)
        await self.store.async_making(None)

    @callback
    def async_restore_sends(self) -> None:
        """Schedule the automatic sends and refreshes that were waiting (after a restart)."""
        for plan in self.store.plans:
            if plan.get("send_at") and plan.get("status") != "sent":
                self._schedule_send(plan, "send_at")
            if plan.get("late_send_at") and not plan.get("late_sent_at"):
                self._schedule_send(plan, "late_send_at")
            for key in ("refresh_at", "late_refresh_at"):
                if plan.get(key):
                    self._schedule_send(plan, key)

    async def _async_send_when_ready(self, plan: dict[str, Any]) -> None:
        """Send a plan automatically once REMA has its products and prices.

        The avis is out days before it starts, but REMA's products and prices
        for it (and new products on offer) come at 02:00 on the shopping day;
        thursday's offers at 02:00 that thursday.
        """
        if waiting := waiting_dishes(plan):
            _LOGGER.info("Not sent: new dishes wait for approval (%s)", ", ".join(waiting))
            return
        now = dt_util.utcnow()
        main_at = prices_from(date.fromisoformat(plan["start_date"]))
        if main_at <= now:
            await self.async_send(plan["id"], "main", strict=False)
        else:
            plan["send_at"] = main_at.isoformat()
            self._schedule_send(plan, "send_at")
        late = sorted(line["buy_from"] for line in plan["shopping"] if line.get("buy_from"))
        if late:
            plan["late_send_at"] = prices_from(date.fromisoformat(late[0])).isoformat()
            self._schedule_send(plan, "late_send_at")
        await self.store.async_save()
        self._notify()

    @callback
    def _schedule_send(self, plan: dict[str, Any], key: str) -> None:
        when = parse_time(plan.get(key))
        if when is None:
            return
        self._cancel_send(plan["id"], key)
        if date.fromisoformat(plan["end_date"]) < dt_util.now().date():
            plan.pop(key, None)  # the week is over; nothing to buy any more
            return
        part = "late" if key.startswith("late_") else "main"
        plan_id = plan["id"]
        work = self._async_refresh_due if key.endswith("refresh_at") else self._async_send_due

        @callback
        def _due(_now: datetime) -> None:
            self._sends.pop((plan_id, key), None)
            self.hass.async_create_task(work(plan_id, part), name=f"{DOMAIN} {key}")

        # A time that has passed (HA was off at 02:00) fires right away.
        self._sends[(plan_id, key)] = async_track_point_in_utc_time(
            self.hass, _due, max(when, dt_util.utcnow())
        )

    @callback
    def _cancel_send(self, plan_id: str, key: str) -> None:
        if unsub := self._sends.pop((plan_id, key), None):
            unsub()

    async def _async_refresh_due(self, plan_id: str, part: str) -> None:
        async with self._send_lock:
            await self._async_refresh_due_now(plan_id, part)

    async def _async_refresh_due_now(self, plan_id: str, part: str) -> None:
        plan = self.store.get_plan(plan_id)
        if plan is None:
            return
        plan.pop("late_refresh_at" if part == "late" else "refresh_at", None)
        if plan.get("late_send_at" if part == "late" else "send_at"):
            await self.store.async_save()
            return  # sent automatically now, which looks at the offers again first
        try:
            await self.async_refresh_offers(plan_id, part)
        except (HomeAssistantError, RemaError) as err:
            _LOGGER.warning("Could not look at the meal plan's offers again: %s", err)
            await self.store.async_save()

    async def _async_send_due(self, plan_id: str, part: str) -> None:
        """An automatic send whose time has come. One the shop doesn't take is tried again
        every hour of the shopping day, and the family is told; the day after it is dropped,
        so nothing is put on the list when the shopping is done."""
        async with self._send_lock:
            await self._async_send_due_now(plan_id, part)

    async def _async_send_due_now(self, plan_id: str, part: str) -> None:
        plan = self.store.get_plan(plan_id)
        if plan is None:
            return
        key = "late_send_at" if part == "late" else "send_at"
        if self._send_day(plan, part) < dt_util.now().date():
            plan.pop(key, None)
            plan.pop("send_tries", None)
            await self.store.async_save()
            await self._async_tell(
                f"Madplanen blev ikke sendt til {self.shop}",
                "Indkøbsdagen er gået. Send selv listen fra Middagsro, hvis I mangler varerne.",
            )
            self._notify()
            return
        was_sent = {id(line) for line in plan["shopping"] if line.get("sent")}
        try:
            await self.async_send(plan_id, part, strict=False)
        except (HomeAssistantError, RemaError) as err:
            _LOGGER.warning("Could not send the meal plan to REMA automatically: %s", err)
            first = not plan.get("send_tries")
            plan["send_tries"] = int(plan.get("send_tries") or 0) + 1
            plan[key] = (dt_util.utcnow() + SEND_AGAIN).isoformat()
            self._schedule_send(plan, key)
            await self.store.async_save()
            self._notify()
            if first:
                await self._async_tell(
                    f"Madplanen er ikke sendt til {self.shop} endnu",
                    f"{await async_danish(self.hass, err) or 'Butikken svarede ikke'}. "
                    "Middagsro prøver igen hver time i dag.",
                )
        else:
            plan.pop("send_tries", None)
            await self._async_tell_held(plan, part)
            await self._async_tell_has(
                [line for line in plan["shopping"] if line.get("sent") and id(line) not in was_sent]
            )

    async def _async_tell_has(self, sent: list[dict[str, Any]]) -> None:
        """What an automatic send put on the list that has one of the family's allergies in
        it (their own choice: told, not stopped) is said: nobody was there to see it go."""
        allergic = {
            WHAT.get(key, key.removeprefix("own:")) for key in allergy_keys(self.store.settings)
        }
        named = [
            f"{line['name']} ({', '.join(has)})"
            for line in sent
            if (has := [what for what in line.get("has") or [] if what in allergic])
        ]
        if named:
            more = f" og {len(named) - 3} mere" if len(named) > 3 else ""
            await self.async_warn(
                f"Sendt til {self.shop}: har noget, I ikke tåler",
                f"{', '.join(named[:3])}{more} er jeres eget valg og er sendt med. "
                "Tjek varen under Indkøb i Middagsro, hvis det ikke var meningen.",
            )

    async def _async_tell_held(self, plan: dict[str, Any], part: str) -> None:
        """What an automatic send left out because it waits for the family's yes is said:
        nobody was there to see it stay behind."""
        waiting = [
            line
            for line in plan["shopping"]
            if is_unsafe(line)
            and not line.get("sent")
            and not line.get("skipped")
            and (part == "all" or bool(line.get("buy_from")) == (part == "late"))
        ]
        if not waiting:
            return
        names = [f"{line['name']} ({', '.join(line['unsafe'])})" for line in waiting]
        more = f" og {len(names) - 3} mere" if len(names) > 3 else ""
        await self.async_warn(
            f"Ikke sendt til {self.shop}: venter på jeres ja",
            f"{', '.join(names[:3])}{more} passer ikke til jeres allergier eller fravalg. "
            "Skift varen, eller sig ja til den under Indkøb i Middagsro.",
        )

    @staticmethod
    def _send_day(plan: dict[str, Any], part: str) -> date:
        """The day a plan's list is bought on."""
        if part == "late":
            days = sorted(line["buy_from"] for line in plan["shopping"] if line.get("buy_from"))
            if days:
                return date.fromisoformat(days[0])
        return date.fromisoformat(plan["start_date"])

    async def async_warn(self, title: str, message: str) -> None:
        """Something the family can't have, where nobody may be looking (an automation, a
        to-do list, the automatic send): said in Home Assistant's notifications, in the log,
        and on the phone where they chose to be told."""
        _LOGGER.warning("%s: %s", title, message)
        key = hashlib.sha1(f"{title}|{message}".encode()).hexdigest()[:10]
        persistent_notification.async_create(
            self.hass, message, title, notification_id=f"{DOMAIN}_food_{key}"
        )
        if self.store.settings.get("watch_notify") != "persistent_notification":
            await self._async_tell(title, message)

    async def _async_tell(self, title: str, message: str) -> None:
        """Tell the family on the phone, where they chose to be told things (phone.py)."""
        target = str(self.store.settings.get("watch_notify") or "")
        if not target:
            return
        try:
            await async_tell(self, "plan", target, title, message, {"url": "/middagsro"})
        except (HomeAssistantError, ValueError) as err:
            _LOGGER.warning("Could not tell about the send: %s", err)

    # ------------------------------------------------------------- automatic

    @callback
    def async_check_auto_generate(self, upcoming: Catalog | None) -> None:
        """Make next week's plan when the new avis is out (if switched on)."""
        settings = self.store.settings
        if not settings["auto_generate"] or upcoming is None or self.generating:
            return
        start = self.default_start()
        if start == dt_util.now().date():
            start += timedelta(days=7)
        if not (
            upcoming.valid_from
            and upcoming.valid_to
            and upcoming.valid_from.date() <= start <= upcoming.valid_to.date()
        ):
            return
        key = start.isoformat()
        if self.store.plan_for_start(start) or key in self._auto_attempted:
            return
        self._auto_attempted.add(key)
        _LOGGER.info("New tilbudsavis found, making the meal plan for %s", key)
        try:
            self.async_start_generation(start, send=settings["auto_send"])
        except HomeAssistantError as err:
            _LOGGER.warning("Could not make the meal plan for %s automatically: %s", key, err)

    @callback
    def async_cancel(self) -> None:
        """Stop a running generation and the waiting sends (on unload)."""
        if self._task and not self._task.done():
            self._task.cancel()
        for unsub in self._sends.values():
            unsub()
        self._sends.clear()


_QUICK_COUNT = re.compile(
    r"^\s*(\d{1,2})\s*"
    r"(?:x|×|\*|stk\.?|styk(?:ker)?|pk\.?|pakk(?:e|er)|pos(?:e|er)|dås(?:e|er)|flask(?:e|er)|bakk(?:e|er))?"
    r"\s+(?!(?:g|gr|kg|gram|l|ml|dl|cl|liter)\b)(.+?)\s*$",
    re.IGNORECASE,
)
# Siri and Assist often write small numbers as words.
_NUMBER_WORDS = {
    "en": 1, "et": 1, "to": 2, "tre": 3, "fire": 4, "fem": 5, "seks": 6,
    "syv": 7, "otte": 8, "ni": 9, "ti": 10, "elleve": 11, "tolv": 12,
}  # fmt: skip
_NUMBER_WORD = re.compile(rf"^\s*({'|'.join(_NUMBER_WORDS)})(?=\s)", re.IGNORECASE)


def parse_quick_add(text: str) -> tuple[int, str]:
    """'3 x æg', '3x æg', '3 stk æg', '3 æg' and 'tre æg' -> (3, 'æg').

    '500 g mel' stays as text.
    """
    # Shortcuts can wrap the text in quotes or <...>.
    text = (text or "").strip().strip("<>\"'“”„«»").strip()
    text = _NUMBER_WORD.sub(lambda m: str(_NUMBER_WORDS[m.group(1).lower()]), text)
    if match := _QUICK_COUNT.match(text):
        return max(1, int(match.group(1))), match.group(2)
    if glued := re.match(r"^\s*(\d+)\s*[x×*](\S.*)$", text):  # '3xæg'
        return max(1, int(glued.group(1))), glued.group(2).strip()
    return 1, text


def match_chain_offers(
    shopping: list[dict[str, Any]], chain_offers: list[tuple[str, str, dict[str, Any]]]
) -> None:
    """The family's other shops: an item whose own kind is on offer there, for less than
    it costs here, is bought there. At most two other shops, those that save the most."""
    from .candidates import heading_kinds  # noqa: PLC0415

    found: list[tuple[float, str, str, dict[str, Any]]] = []
    for line in shopping:
        if line.get("must_have") or line.get("added") or line.get("product_id") or line.get("diet"):
            continue
        here = float(line["cost"]) if line.get("cost") else None
        best: tuple[float, str, str] | None = None
        for key, dealer_id, offer in chain_offers:
            price, heading = offer.get("price"), str(offer.get("heading") or "")
            if not isinstance(price, (int, float)) or line.get("key") not in heading_kinds(heading):
                continue
            size = package_size(str(offer.get("quantity") or ""))
            need = to_base(float(line["amount"]), line.get("unit")) if line.get("amount") else None
            packs = (
                max(1, math.ceil(need[1] / size[1] - 0.05))
                if size and need and size[0] == need[0] and size[1]
                else int(line.get("packages") or 1)
            )
            cost = round(float(price) * packs, 2)
            if (here is None or cost < here * 0.95) and (best is None or cost < best[0]):
                best = (cost, key, dealer_id)
        if best is not None:
            found.append(((here or best[0]) - best[0], best[1], best[2], line))
    saved: dict[str, float] = {}
    for saving, _key, dealer_id, _line in found:
        saved[dealer_id] = saved.get(dealer_id, 0.0) + saving
    shops = sorted(saved, key=lambda d: -saved[d])[:2]
    for _saving, key, dealer_id, line in found:
        if dealer_id in shops:
            line["offer"] = key


def apply_chain_offers(
    shopping: list[dict[str, Any]], chain_offers: list[tuple[str, str, dict[str, Any]]]
) -> None:
    """A line built on another chain's offer goes on that shop's list, at the offer's price.

    The REMA product found for it (if any) stays, so it can be moved back.
    """
    by_key = {key: (dealer_id, offer) for key, dealer_id, offer in chain_offers}
    for line in shopping:
        entry = by_key.get(str(line.get("offer") or ""))
        if entry is None:
            continue
        dealer_id, offer = entry
        price = offer.get("price")
        price = float(price) if isinstance(price, (int, float)) else None
        packages = int(line.get("packages") or 1)
        line.update(
            buy_at=dealer_id,
            chain_price=price,
            chain_heading=str(offer.get("heading") or "")[:200],
            chain_planned=True,  # chosen by the plan, not moved there by the family
            bought=False,
            offer_name=str(offer.get("heading") or "")[:200],
            packages=packages,
        )
        if price is not None:
            line["cost"] = round(price * packages, 2)


def mealie_dish(raw: dict[str, Any], slug: str) -> dict[str, Any] | None:
    """One of Mealie's recipes in the collection's shape ("2 dl fløde" is an amount and a
    name); None without ingredients or steps."""
    if not raw.get("ingredients") or not raw.get("name"):
        return None
    servings = _num(raw.get("servings"), 4) or 4
    return {
        "name": str(raw["name"]),
        "type": "normal",
        "servings": int(servings),
        "active_minutes": int(raw.get("active_minutes") or 0),
        "total_minutes": int(raw.get("total_minutes") or 0),
        "ingredients": [split_ingredient(str(text)) for text in raw["ingredients"]],
        "steps": [{"text": str(text), "minutes": 0} for text in raw.get("steps") or []],
        "tip": str(raw.get("description") or ""),
        "source": "mealie",
        "mealie": slug,
    }


def plan_summary(plan: dict[str, Any]) -> dict[str, Any]:
    """The fields of a plan needed for lists."""
    return {
        key: plan.get(key)
        for key in ("id", "title", "start_date", "end_date", "week", "status", "total", "budget")
    } | {"dishes": [day["dish"] for day in plan.get("days", [])]}


def _local_day(moment: datetime) -> date:
    """The local day of a moment (an avis from 22:00 UTC starts the next day here)."""
    return dt_util.as_local(moment).date()


def plan_dates(start: date, days: int, skip: set[date] | None = None) -> list[date]:
    """The days of a plan that get a dinner."""
    return [d for d in (start + timedelta(days=i) for i in range(days)) if d not in (skip or set())]


def parse_date(value: str | None) -> date | None:
    """Parse an ISO date from the panel."""
    if not value:
        return None
    try:
        return datetime.fromisoformat(value).date()
    except ValueError as err:
        raise _invalid("invalid_date", value=value) from err
