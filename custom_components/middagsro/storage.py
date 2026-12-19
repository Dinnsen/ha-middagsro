"""Stored settings, favourite dishes and meal plans."""

from __future__ import annotations

from collections.abc import Callable
import copy
from datetime import date, datetime, timedelta
import glob
import logging
import re
from typing import Any
import uuid

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .chains import SHOPS
from .const import DOMAIN, SITE_IDS
from .declarations import Declarations
from .dishes import DAY_TEXTS, dish_key, fixed_kind, matches_any
from .disk import TellingStore
from .safety import REMA_SHOP, is_bare_key, mark_plan, note_new_rules, stamp_old

_LOGGER = logging.getLogger(__name__)

STORE_VERSION = 1
# 2: the family's time is kept (family_at). An older Middagsro still reads and writes it.
STORE_MINOR = 2
# One-time notes in the panel about what is new after an update.
NOTICES = ("store_choice",)
MAX_PLANS = 52
MAX_ANSWERS = 12  # the AI's last answers, kept to find faults by
MAX_NOTE = 1000

ORGANIC_MODES = ("only", "prefer", "none")
EGG_LEVELS = ("caged", "free_range", "organic")  # skrabeæg < frilandsæg < økologiske æg
FAVORITE_FREQUENCIES = ("weekly", "biweekly", "monthly", "on_offer", "inspiration")
AVOID_OPTIONS = ("meat", "pork", "beef", "fish", "shellfish", "animal_products", "spicy")
ALLERGY_OPTIONS = (
    "gluten",
    "lactose",
    "milk",
    "egg",
    "nuts",
    "peanuts",
    "soy",
    "sesame",
    "celery",
    "mustard",
    "fish",
    "shellfish",
    "molluscs",
    "lupin",
    "sulphites",
)

DEFAULT_SETTINGS: dict[str, Any] = {
    "ai_task_entity": None,
    "start_weekday": 6,  # 0 = monday ... 6 = sunday (the avis starts on sunday)
    "days": 7,
    "budget": 500,
    # The family's food budget a month (budget.py); 0 = not kept. With it, a plan's
    # budget is what is left of its week, and the economy page follows the spending.
    "monthly_budget": 0,
    # Entered as an amount a week ("week") or a month ("month"). A weekly amount is
    # the same every day (weekly / 7), and monthly_budget is then its month on average.
    "budget_period": "month",
    # Build a plan on the week's ready recipes, priced with the avis (candidates.py);
    # off: the AI makes up the plan and its list, as before.
    "recipe_planner": True,
    "weekly_budget": 0,
    "budget_notify": False,  # tell when 80 % of the week is used (to watch_notify's target)
    "budget_since": None,  # the day the monthly budget was first set (kept by the store)
    # Book the account's digital receipts into the food budget automatically, so
    # the family can drop a manual "register purchase" shortcut. Only receipts from
    # whole receipt history is booked (None); set a day to book only from then on.
    "book_receipts": False,
    "book_receipts_since": None,
    "organic": "prefer",
    "organic_max_extra_pct": 20,
    "avoid": [],
    "avoid_other": "",
    "allergies": [],
    "allergies_other": "",
    # Who can't have nuts isn't given peanuts either, until the family says they are fine.
    "peanuts_ok": False,
    "household": [
        {"role": "adult", "age": 40, "sex": "male"},
        {"role": "adult", "age": 40, "sex": "female"},
        {"role": "child", "age": 8, "sex": "female"},
        {"role": "child", "age": 5, "sex": "male"},
    ],
    "portion_percent": 100,
    # Weekly items: {name, product_id, amount (packages per week), group, mode, use, unit}.
    # mode "packs": amount packages a week; "week": use (in unit) a week, minus what is
    # left; "lunch": use per packed lunch (madpakke), times the week's packed lunches.
    "must_haves": [],
    # Packed lunches (madpakker): how many a school day, on which weekdays ("0".."6"),
    # and a calendar whose events are days off (holidays) without packed lunches.
    "lunch_count": 0,
    "lunch_weekdays": ["0", "1", "2", "3", "4"],
    "lunch_calendar": "",
    "lunch_ideas": False,  # the AI suggests packed lunches from the week's offers
    # Don't send a must-have that is on the REMA list already (and not bought).
    "must_haves_once": False,
    "min_vegetarian": 0,
    "max_vegetarian": 1,
    "leftover_days": 2,
    "recipe_sites": [],  # sites.SITES ids the family searches and plans from
    "recipe_sites_in_plan": False,  # offer their recipes to the AI when planning
    "ha_todo_entity": "",  # another shop than REMA: sent items also go on this to-do list
    "quick_todo_entity": "",  # the quick "+ REMA-listen" buttons: this to-do list instead
    # Holidays and special days decorating the street (Hverdagsro's and EV Planner's days):
    # {day: {on, before, after, date}} with only what differs from the defaults, and the birthdays.
    "holidays": {},
    "holiday_people": [],
    "no_leftover_weekdays": [],  # "0".."6" (monday..sunday): never leftovers those days
    "fixed_days": [],
    "max_cook_minutes_weekday": 30,
    "no_repeat_weeks": 3,
    "pantry": "salt, peber, olie, smør, mel, sukker, eddike",
    "wishes": "Sund, varieret og børnevenlig mad, som er let at lave og hurtig at rydde op efter.",
    "egg_min": "caged",
    "milk_organic": False,
    "produce_organic": False,
    "auto_generate": False,
    "auto_send": False,
    "shop_late_week": False,  # also shop thursday-saturday, for offers that start thursday
    "disliked_dishes": [],
    # Things the AI must remember for every plan ("altid frisk broccoli til laks").
    "rules": [],
    # Nutrition per adult's dinner, aimed for as closely as possible.
    "nutrition_enabled": False,
    "protein_pct": 30,
    "carb_pct": 45,
    "fat_pct": 25,
    "kcal_min": 600,
    "kcal_max": 800,
    # Mealie (when its integration is set up): the family's recipes first, and its calendar.
    "mealie_recipes": False,
    "mealie_calendar": False,
    # Other chains whose offers are shown (Tjek dealer ids, see chains.py).
    "chains": [],
    # Build the plan on the other chains' offers too (their items go on each shop's list).
    "plan_all_chains": False,
    # A shopping line whose product is not certain: "review" (shown for a check before
    # the list is sent), "send" (sent as the best guess, marked) or "skip" (left out).
    "uncertain_items": "review",
    # Tell when something on the watch list is on offer: "" (off), "persistent_notification"
    # (in Home Assistant) or a notify service ("notify.mobile_app_telefon").
    "watch_notify": "",
    # The message centre: per kind (watch, budget) on, through the quiet hours, icon and colour; and the quiet hours.
    "messages": {},
    "quiet": {"on": False, "from": "22:00", "to": "07:00", "after": "digest"},
}


_HHMM = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
_HEX = re.compile(r"^#[0-9A-Fa-f]{6}$")
_MDI = re.compile(r"^mdi:[a-z0-9-]{1,40}$")


def _messages(raw: Any) -> dict[str, dict[str, Any]]:
    """The message centre's choices per kind, cleaned."""
    out: dict[str, dict[str, Any]] = {}
    for kind, own in (raw if isinstance(raw, dict) else {}).items():
        if kind not in ("watch", "budget") or not isinstance(own, dict):
            continue
        clean: dict[str, Any] = {key: bool(own[key]) for key in ("on", "through") if key in own}
        if isinstance(own.get("icon"), str) and _MDI.match(own["icon"]):
            clean["icon"] = own["icon"]
        if isinstance(own.get("color"), str) and _HEX.match(own["color"]):
            clean["color"] = own["color"]
        out[kind] = clean
    return out


def _quiet(raw: Any) -> dict[str, Any]:
    """The quiet hours, cleaned."""
    own = raw if isinstance(raw, dict) else {}
    out = {"on": bool(own.get("on", False)), "from": "22:00", "to": "07:00", "after": "digest"}
    for key in ("from", "to"):
        if isinstance(own.get(key), str) and _HHMM.match(own[key][:5]):
            out[key] = own[key][:5]
    if own.get("after") in ("digest", "drop"):
        out["after"] = own["after"]
    return out


def _clamp(value: Any, low: int, high: int, default: int) -> int:
    try:
        return max(low, min(high, int(value)))
    except (TypeError, ValueError):
        return default


HOLIDAYS = (
    "jul", "nytaar", "fastelavn", "paaske", "halloween", "fodselsdag",
    "grundlov", "sankthans", "valentin", "aarsdag", "bryllup",
)  # fmt: skip


def _holiday_date(value: Any) -> str:
    """A day of the year as "MM-DD", or a date as "YYYY-MM-DD"; "" when it is neither."""
    text = str(value or "").strip()
    if not re.fullmatch(r"(\d{4}-)?\d{2}-\d{2}", text):
        return ""
    try:
        date.fromisoformat(text if len(text) == 10 else f"2000-{text}")
    except ValueError:
        return ""
    return text


def _clean_holidays(
    raw: Any, people: Any
) -> tuple[dict[str, dict[str, Any]], list[dict[str, str]]]:
    """Each known day's switch, days before and after (0-40) and own date; birthdays with a name."""
    days: dict[str, dict[str, Any]] = {}
    for key, conf in (raw if isinstance(raw, dict) else {}).items():
        if key not in HOLIDAYS or not isinstance(conf, dict):
            continue
        clean: dict[str, Any] = {}
        if "on" in conf:
            clean["on"] = bool(conf["on"])
        for field in ("before", "after"):
            if field in conf:
                clean[field] = _clamp(conf[field], 0, 40, 0)
        if key in ("aarsdag", "bryllup") and (when := _holiday_date(conf.get("date"))):
            clean["date"] = when
        if clean:
            days[key] = clean
    birthdays = [
        {"name": str(p.get("name") or "").strip()[:40], "date": _holiday_date(p.get("date"))}
        for p in (people if isinstance(people, list) else [])
        if isinstance(p, dict)
    ]
    return days, [p for p in birthdays if p["name"] and p["date"]][:30]


MUST_HAVE_GROUPS = ("", "morgenmad", "madpakker", "husholdning")
MUST_HAVE_MODES = ("packs", "week", "lunch")
MUST_HAVE_UNITS = ("g", "kg", "ml", "l", "stk", "pk")


def _amount(value: Any, high: float) -> float:
    """A positive amount (comma or point), at most high; 0 when it isn't one."""
    try:
        number = float(str(value).replace(",", "."))
    except (TypeError, ValueError):
        return 0.0
    return round(number, 3) if 0 < number <= high else 0.0


def clean_must_have(item: dict[str, Any]) -> dict[str, Any]:
    """One weekly item, with its group and how much of it is used."""
    mode = item.get("mode") if item.get("mode") in MUST_HAVE_MODES else "packs"
    use = _amount(item.get("use"), 100000)
    if mode != "packs" and not use:
        mode = "packs"  # a use without an amount: as many packages as before
    # Allergies told after it was chosen (safety.note_new_rules): it waits for a yes.
    later = [str(key)[:100] for key in item.get("new_rules") or [] if isinstance(key, str)]
    return {
        **({"new_rules": later[:30]} if later else {}),
        "name": str(item.get("name") or "").strip()[:200],
        "product_id": int(item["product_id"]) if item.get("product_id") else None,
        "amount": _clamp(item.get("amount"), 1, 99, 1),
        "group": item.get("group") if item.get("group") in MUST_HAVE_GROUPS else "",
        "mode": mode,
        "use": use,
        "unit": item.get("unit") if item.get("unit") in MUST_HAVE_UNITS else "stk",
    }


def clean_settings(raw: dict[str, Any]) -> dict[str, Any]:
    """Merge user input with defaults and keep values in sane ranges."""
    settings = copy.deepcopy(DEFAULT_SETTINGS)
    for key in settings:
        if key in raw:
            settings[key] = raw[key]
    settings["start_weekday"] = _clamp(settings["start_weekday"], 0, 6, 6)
    settings["days"] = _clamp(settings["days"], 1, 14, 7)
    settings["budget"] = _clamp(settings["budget"], 0, 100000, 500)
    settings["monthly_budget"] = _clamp(settings["monthly_budget"], 0, 1000000, 0)
    if settings["budget_period"] not in ("month", "week"):
        settings["budget_period"] = "month"
    settings["weekly_budget"] = _clamp(settings["weekly_budget"], 0, 250000, 0)
    if settings["budget_period"] == "week":
        settings["monthly_budget"] = round(settings["weekly_budget"] * 365 / 12 / 7)
    settings["budget_notify"] = bool(settings["budget_notify"])
    settings["recipe_planner"] = bool(settings["recipe_planner"])
    try:
        settings["budget_since"] = (
            date.fromisoformat(str(settings["budget_since"])[:10]).isoformat()
            if settings["budget_since"]
            else None
        )
    except ValueError:
        settings["budget_since"] = None
    settings["book_receipts"] = bool(settings["book_receipts"])
    try:
        settings["book_receipts_since"] = (
            date.fromisoformat(str(settings["book_receipts_since"])[:10]).isoformat()
            if settings["book_receipts_since"]
            else None
        )
    except ValueError:
        settings["book_receipts_since"] = None
    settings["organic_max_extra_pct"] = _clamp(settings["organic_max_extra_pct"], 0, 500, 20)
    settings["min_vegetarian"] = _clamp(settings["min_vegetarian"], 0, 14, 0)
    settings["max_vegetarian"] = _clamp(settings["max_vegetarian"], 0, 14, 1)
    settings["leftover_days"] = _clamp(settings["leftover_days"], 0, 7, 2)
    settings["portion_percent"] = _clamp(settings["portion_percent"], 100, 200, 100)
    if settings["portion_percent"] not in (100, 125, 150, 200):
        settings["portion_percent"] = 100
    weekdays: set[str] = set()
    for value in (
        settings["no_leftover_weekdays"]
        if isinstance(settings["no_leftover_weekdays"], list)
        else []
    ):
        try:
            if 0 <= int(value) <= 6:
                weekdays.add(str(int(value)))
        except (TypeError, ValueError):
            continue
    settings["no_leftover_weekdays"] = sorted(weekdays)
    sites = settings["recipe_sites"] if isinstance(settings["recipe_sites"], list) else []
    settings["recipe_sites"] = [s for s in dict.fromkeys(map(str, sites)) if s in SITE_IDS]
    settings["recipe_sites_in_plan"] = bool(settings["recipe_sites_in_plan"])
    todo = str(settings.get("ha_todo_entity") or "").strip()
    settings["ha_todo_entity"] = todo if re.fullmatch(r"todo\.[a-z0-9_]+", todo) else ""
    quick = str(settings.get("quick_todo_entity") or "").strip()
    settings["quick_todo_entity"] = quick if re.fullmatch(r"todo\.[a-z0-9_]+", quick) else ""
    settings["max_cook_minutes_weekday"] = _clamp(settings["max_cook_minutes_weekday"], 5, 300, 30)
    settings["no_repeat_weeks"] = _clamp(settings["no_repeat_weeks"], 0, 52, 3)
    if settings["organic"] not in ORGANIC_MODES:
        settings["organic"] = "prefer"
    settings["avoid"] = [a for a in settings["avoid"] or [] if a in AVOID_OPTIONS]
    settings["allergies"] = [a for a in settings["allergies"] or [] if a in ALLERGY_OPTIONS]
    settings["peanuts_ok"] = bool(settings["peanuts_ok"])
    for key in ("avoid_other", "allergies_other", "pantry", "wishes"):
        settings[key] = str(settings[key] or "")[:2000]
    if settings["pantry"] == "salt, peber, olie, smør, mel, sukker, eddike, bouillon":
        settings["pantry"] = DEFAULT_SETTINGS["pantry"]
    settings["ai_task_entity"] = settings["ai_task_entity"] or None
    notify = str(settings["watch_notify"] or "").strip()[:120]
    settings["watch_notify"] = (
        notify if notify == "persistent_notification" or notify.startswith("notify.") else ""
    )
    settings["messages"] = _messages(settings["messages"])
    settings["quiet"] = _quiet(settings["quiet"])
    settings["auto_generate"] = bool(settings["auto_generate"])
    settings["auto_send"] = bool(settings["auto_send"])
    settings["must_haves_once"] = bool(settings["must_haves_once"])
    settings["shop_late_week"] = bool(settings["shop_late_week"])
    if settings["egg_min"] not in EGG_LEVELS:
        settings["egg_min"] = "caged"
    settings["milk_organic"] = bool(settings["milk_organic"])
    settings["produce_organic"] = bool(settings["produce_organic"])
    settings["household"] = [
        {
            "role": "child" if member.get("role") == "child" else "adult",
            "age": _clamp(member.get("age"), 0, 120, 30),
            "sex": member.get("sex") if member.get("sex") in ("male", "female") else "other",
        }
        for member in settings["household"] or []
        if isinstance(member, dict)
    ][:20]
    settings["must_haves"] = [
        clean_must_have(item)
        for item in settings["must_haves"] or []
        if isinstance(item, dict) and str(item.get("name") or "").strip()
    ][:50]
    settings["lunch_count"] = _clamp(settings["lunch_count"], 0, 20, 0)
    lunch_days = settings["lunch_weekdays"] if isinstance(settings["lunch_weekdays"], list) else []
    settings["lunch_weekdays"] = sorted({str(d) for d in lunch_days if str(d) in set("0123456")})
    calendar = str(settings["lunch_calendar"] or "").strip()
    settings["lunch_calendar"] = calendar if re.fullmatch(r"calendar\.[a-z0-9_]+", calendar) else ""
    settings["lunch_ideas"] = bool(settings["lunch_ideas"])
    for key in ("disliked_dishes", "rules"):
        settings[key] = [
            text for text in (str(item or "").strip()[:300] for item in settings[key] or []) if text
        ][:50]
    settings["nutrition_enabled"] = bool(settings["nutrition_enabled"])
    settings["mealie_recipes"] = bool(settings["mealie_recipes"])
    settings["mealie_calendar"] = bool(settings["mealie_calendar"])
    settings["plan_all_chains"] = bool(settings["plan_all_chains"])
    if settings["uncertain_items"] not in ("review", "send", "skip"):
        settings["uncertain_items"] = "review"
    settings["chains"] = list(
        dict.fromkeys(c for c in settings["chains"] or [] if isinstance(c, str) and c in SHOPS)
    )
    for key, default in (("protein_pct", 30), ("carb_pct", 45), ("fat_pct", 25)):
        settings[key] = _clamp(settings[key], 0, 100, default)
    settings["holidays"], settings["holiday_people"] = _clean_holidays(
        settings["holidays"], settings["holiday_people"]
    )
    settings["kcal_min"] = _clamp(settings["kcal_min"], 100, 3000, 600)
    settings["kcal_max"] = max(settings["kcal_min"], _clamp(settings["kcal_max"], 100, 3000, 800))
    fixed_days = []
    for item in settings["fixed_days"] or []:
        if not isinstance(item, dict):
            continue
        kind = fixed_kind(item)
        text = str(item.get("text") or "").strip()[:300] if kind == "fixed" else DAY_TEXTS[kind]
        if kind == "fixed" and not text:
            continue  # a fixed dish without a name
        fixed_days.append(
            {"weekday": _clamp(item.get("weekday"), 0, 6, 0), "kind": kind, "text": text}
        )
    settings["fixed_days"] = fixed_days[:14]
    return settings


class StoreLostError(HomeAssistantError):
    """The family's settings can't be read, and planning without their allergies is worse
    than not planning."""


def _whole_day(day: Any) -> bool:
    """Is a stored day one the app can show?"""
    if not isinstance(day, dict) or not isinstance(day.get("dish"), str):
        return False
    try:
        date.fromisoformat(str(day.get("date")))
    except ValueError:
        return False
    return all(
        isinstance(day.get(key) or [], list) for key in ("ingredients", "steps", "uses")
    ) and all(isinstance(item, dict) and item.get("name") for item in day.get("ingredients") or [])


def mend_plan(plan: Any) -> tuple[dict[str, Any] | None, list[Any]]:
    """A stored plan without its broken parts, and those parts; no plan when it has no
    dates or days left."""
    if not isinstance(plan, dict) or not plan.get("id"):
        return None, [plan]
    broken: list[Any] = []
    try:
        for key in ("start_date", "end_date"):
            date.fromisoformat(str(plan.get(key)))
    except ValueError:
        return None, [plan]
    if not isinstance(plan.get("days"), list):
        return None, [plan]
    out = dict(plan)
    out["days"] = [d for d in plan["days"] if _whole_day(d)]
    broken += [d for d in plan["days"] if not _whole_day(d)]
    lines = plan.get("shopping") if isinstance(plan.get("shopping"), list) else []
    good = [
        line
        for line in lines or []
        if isinstance(line, dict) and isinstance(line.get("name"), str) and line["name"]
    ]
    broken += [line for line in lines or [] if line not in good]
    out["shopping"] = good
    if not out["days"]:
        return None, [plan]
    return out, broken


def mend_recipe(recipe: Any) -> dict[str, Any] | None:
    """A stored recipe the app can use, or None."""
    if not isinstance(recipe, dict) or not recipe.get("id"):
        return None
    if not isinstance(recipe.get("name"), str) or not recipe["name"].strip():
        return None
    if not all(isinstance(recipe.get(key) or [], list) for key in ("ingredients", "steps")):
        return None
    items = recipe.get("ingredients") or []
    if not all(isinstance(i, dict) and isinstance(i.get("name"), str) for i in items):
        return None
    for key in ("ingredients", "steps"):
        recipe[key] = recipe.get(key) or []
    recipe.setdefault("rating", None)
    recipe.setdefault("favorite", False)
    return recipe


def _left_mark(line: dict[str, Any]) -> bool:
    """A line whose item in eTilbudsavis is the family's own now (etilbud.leave)."""
    return bool(line.get("etilbud_left")) and not line.get("etilbud")


def eaters(settings: dict[str, Any]) -> Any:
    """What decides how much is cooked: who eats, and how much each eats."""
    return [settings.get(key) for key in sorted(settings) if "household" in key or "portion" in key]


def written(plan: dict[str, Any]) -> dict[str, Any]:
    """A plan as it is written to disk. A line whose item is the family's own now carries
    an empty eTilbudsavis mark there: 3.1.x doesn't know ``etilbud_left``, and so never
    takes the line off the shop's list after a downgrade (it reads it as followed in
    eTilbudsavis). ``read_back`` takes the mark off again."""
    lines = plan.get("shopping") or []
    if not any(_left_mark(line) for line in lines):
        return plan
    return {
        **plan,
        "shopping": [
            {**line, "etilbud": {"id": ""}} if _left_mark(line) else line for line in lines
        ],
    }


def read_back(plan: dict[str, Any]) -> None:
    """A plan as it was before ``written``."""
    for line in plan.get("shopping") or []:
        if line.get("etilbud_left") and line.get("etilbud") == {"id": ""}:
            del line["etilbud"]


def ensure_line_ids(plan: dict[str, Any]) -> None:
    """Give every shopping line an id, so the panel can change one."""
    for line in plan.get("shopping") or []:
        if isinstance(line, dict) and not line.get("id"):
            line["id"] = uuid.uuid4().hex[:8]


def plan_period(plan: dict[str, Any]) -> tuple[str, str]:
    """The first and last day a plan decides, as ISO dates.

    Its start date is its first dinner; days skipped before it ("we have food
    sunday to tuesday") are part of it too.
    """
    start = min([plan.get("start_date", ""), *(plan.get("skipped") or [])])
    return start, plan.get("end_date", "")


# The settings a plan is made from: changing one of them offers to update the plan.
PLAN_SETTINGS = (
    "days", "budget", "monthly_budget", "budget_period", "weekly_budget", "recipe_planner", "organic", "organic_max_extra_pct", "avoid",
    "avoid_other", "allergies", "allergies_other", "peanuts_ok", "household", "portion_percent",
    "must_haves", "lunch_count", "lunch_weekdays", "lunch_calendar", "lunch_ideas", "min_vegetarian", "max_vegetarian", "leftover_days", "no_leftover_weekdays",
    "fixed_days", "max_cook_minutes_weekday", "pantry", "wishes", "egg_min", "milk_organic",
    "produce_organic", "nutrition_enabled", "protein_pct", "carb_pct", "fat_pct", "kcal_min",
    "kcal_max", "chains", "plan_all_chains",
)  # fmt: skip


def _settings_or_default(raw: dict[str, Any], broken: list[Any]) -> dict[str, Any]:
    """The stored settings cleaned; one that can't be is left out and the rest are kept."""
    try:
        return clean_settings(raw)
    except (TypeError, ValueError, AttributeError, KeyError):
        good = {}
        for key, value in raw.items():
            try:
                clean_settings({key: value})
            except (TypeError, ValueError, AttributeError, KeyError):
                broken.append({"setting": key, "value": value})
            else:
                good[key] = value
        return clean_settings(good)


def merge_settings(
    now: dict[str, Any], base: dict[str, Any], new: dict[str, Any]
) -> dict[str, Any]:
    """The settings as they are now, with what was changed from ``base`` to ``new``."""
    merged = dict(now)
    for key, value in new.items():
        old: Any = base.get(key)
        here: Any = now.get(key)
        if value == old:
            continue
        if all(
            isinstance(v, list) and all(isinstance(x, str) for x in v) for v in (value, old, here)
        ):
            # Both phones may have ticked something in the same list.
            merged[key] = [
                *(x for x in value if x in here or x not in old),
                *(x for x in here if x not in value and x not in old),
            ]
        elif (
            key in ("allergies_other", "avoid_other")
            and isinstance(value, str)
            and isinstance(here, str)
            and here != (old or "")
        ):
            # Both phones wrote in the same text box: what each said is kept (an allergy
            # written on one phone must not be lost to the other's save).
            def parts(text: Any) -> list[str]:
                return [p.strip() for p in re.split(r"[,;\n]", str(text or "")) if p.strip()]

            was, mine, theirs = parts(old), parts(value), parts(here)
            kept = [
                *(x for x in mine if x in theirs or x not in was),
                *(x for x in theirs if x not in mine and x not in was),
            ]
            merged[key] = ", ".join(dict.fromkeys(kept))
        else:
            merged[key] = value
    return merged


# What each part of the store must be; another shape is left out, with a copy.
_SHAPES: dict[str, type] = {
    **dict.fromkeys(
        ("plans", "freezer_plans", "recipes", "answers", "watch", "own_favorites", "purchases",
         "seen", "favorites"), list,
    ),
    **dict.fromkeys(("choices", "holds", "approved", "watch_sent", "making"), dict),
}  # fmt: skip


def _set_aside(path: str) -> bool:
    """Has Home Assistant set a file aside because it couldn't be read (".corrupt.<time>")?"""
    return bool(glob.glob(f"{glob.escape(path)}.corrupt.*"))


class PlanFile(TellingStore):
    """The plans' file. Written by an older Middagsro (minor version 1), it says so."""

    older = False

    async def _async_migrate_func(
        self, old_major_version: int, old_minor_version: int, old_data: dict[str, Any]
    ) -> dict[str, Any]:
        if old_major_version != STORE_VERSION:
            raise NotImplementedError
        self.older = old_minor_version < STORE_MINOR
        if self.older:  # Home Assistant writes it back as minor 2 at once: kept on disk
            return {**old_data, "family_old": True}
        return old_data


class RemaPlanStore:
    """Persist settings, favourites and plan history for one account."""

    def __init__(self, hass: HomeAssistant, entry_id: str, dealer: str = REMA_SHOP) -> None:
        """Initialize the store. ``dealer``: the shop's id on Tjek (a yes is kept by it)."""
        self.dealer = dealer
        self.entry_id = entry_id
        self._store = PlanFile(
            hass, STORE_VERSION, f"{DOMAIN}.{entry_id}.mealplans", minor_version=STORE_MINOR
        )
        # Last written by an older Middagsro (a step back from the beta, or 3.1): how new its
        # family is can't be known, so it counts as the newest (store_selection).
        self.family_old = False
        self._settings: dict[str, Any] = copy.deepcopy(DEFAULT_SETTINGS)
        self.plans: list[dict[str, Any]] = []
        self.freezer_plans: list[dict[str, Any]] = []
        self.note = ""  # the family's wishes for the next plan only
        self.freezer_note = ""  # the family's wishes for freezer plans (their own)
        # When a setting a plan is made from last changed (ISO time), or "".
        self.settings_changed = ""
        # When what the settings say about the family was last changed (store_selection):
        # the newest family wins between shops, whichever loads first.
        self.family_at = ""
        # The family's own product choices: "<shop>|<ingredient key>" -> the product they
        # chose (used before searching) and the products they said no to.
        self.choices: dict[str, dict[str, Any]] = {}
        self.recipes: list[dict[str, Any]] = []  # the recipe collection (recipes.py)
        # Every item has a price (REMA 1000); another shop has only its offers'.
        self.prices = True
        self.shop = ""  # the shop this is the store of ("REMA 1000"), set at setup
        # The watch list (watch.py), the family's own favourite products, and the offers
        # already told about (key -> when it ends), so each is told once.
        self.watch: list[dict[str, Any]] = []
        self.own_favorites: list[dict[str, Any]] = []
        self.watch_sent: dict[str, str] = {}
        # The food budget's purchases (budget.py), and the week last told it was nearly used.
        self.purchases: list[dict[str, Any]] = []
        self.budget_told = ""
        # One-time notes in the panel the family has read (e.g. "store_choice").
        self.seen: list[str] = []
        # Has the family said who they are? If not, the panel asks before the first plan.
        self.set_up = False
        # What the family said yes to though a rule speaks against it (safety.py).
        self.approved: dict[str, list[str]] = {}
        # The shop's own ingredient texts of the products (declarations.py).
        self.declarations = Declarations(hass, entry_id)
        # The plan being made ({"start", "at"}), so a restart in the middle of it can be told.
        self.making: dict[str, str] | None = None
        # The AI's last answers as they came, never shown or sent anywhere: to find faults by.
        self.answers: list[dict[str, Any]] = []
        # A note beside the store that there was one: a store that is gone is then known from
        # a family that has just begun.
        self._noted = False
        self._known: Store[dict[str, Any]] = Store(hass, 1, f"{DOMAIN}.{entry_id}.known")
        self._broken: Store[dict[str, Any]] = Store(hass, 1, f"{DOMAIN}.{entry_id}.broken")
        # What one package of a product is enough for, as the family said (needs.py).
        self.holds: dict[str, dict[str, float]] = {}

    @property
    def settings(self) -> dict[str, Any]:
        """The family's settings."""
        return self._settings

    @settings.setter
    def settings(self, new: dict[str, Any]) -> None:
        """New settings, by whatever way they come (the settings page, a shop switched to
        with the family's allergies): what the family chose before an allergy was told
        waits for their yes (safety.note_new_rules). A new household is followed by the
        plans not over yet (``follow``, saved with the settings; needs.async_sync), also
        after a power cut before they did (MealPlanner.async_follow)."""
        note_new_rules(self._settings, new, [*self.plans, *self.freezer_plans])
        if eaters(new) != eaters(self._settings):
            today = dt_util.now().date().isoformat()
            for plan in self.plans:
                if str(plan.get("end_date") or "") >= today:
                    plan["follow"] = True
        self._settings = new

    async def async_load(self) -> None:
        """Load from disk."""
        stored = await self._store.async_load()
        known = await self._known.async_load()
        aside = False
        if stored is None and not known:
            aside = await self._store.hass.async_add_executor_job(_set_aside, self._store.path)
        if stored is None and (known or aside):
            # Home Assistant set the file aside (it could not be read), or it is gone. Also
            # at the first start after the update, before the ".known" note was written.
            raise StoreLostError("The stored settings, allergies among them, are gone")
        self._noted = bool(known)
        if stored is not None:
            await self._async_note()
        data: dict[str, Any] = stored if isinstance(stored, dict) else {}
        raw = data.get("settings") or {}
        if not isinstance(raw, dict) or any(
            not isinstance(raw.get(key) or [], list) for key in ("allergies", "avoid")
        ):
            # What the family can't have can't be read: never guess that it is nothing.
            raise StoreLostError("The allergies in the stored settings can't be read")
        broken: list[Any] = []
        for key in [k for k, shape in _SHAPES.items() if not isinstance(data.get(k), shape)]:
            if (value := data.pop(key, None)) is not None:
                broken.append({key: value})
        self._settings = _settings_or_default(raw, broken)  # as it was: nothing is told
        for plans, key in ((self.plans, "plans"), (self.freezer_plans, "freezer_plans")):
            plans.clear()
            for plan in data.get(key) or []:
                mended, parts = mend_plan(plan)
                broken += parts
                if mended is not None:
                    plans.append(mended)
        self.note = str(data.get("note") or "")
        self.freezer_note = str(data.get("freezer_note") or "")[:2000]
        self.settings_changed = str(data.get("settings_changed") or "")
        self.family_at = str(data.get("family_at") or "")
        self.family_old = self._store.older or bool(data.get("family_old"))
        self.choices = {
            str(key): value
            for key, value in (data.get("choices") or {}).items()
            if isinstance(value, dict)
        }
        self.recipes = []
        for recipe in data.get("recipes") or []:
            if (kept := mend_recipe(recipe)) is not None:
                self.recipes.append(kept)
            else:
                broken.append(recipe)
        self.making = data.get("making")
        self.answers = [a for a in data.get("answers") or [] if isinstance(a, dict)]
        if broken:
            await self._async_put_aside(broken)
        self.watch = [w for w in data.get("watch") or [] if isinstance(w, dict) and w.get("key")]
        self.own_favorites = [
            p for p in data.get("own_favorites") or [] if isinstance(p, dict) and p.get("id")
        ]
        self.watch_sent = {str(k): str(v) for k, v in (data.get("watch_sent") or {}).items()}
        self.purchases = [
            p
            for p in data.get("purchases") or []
            if isinstance(p, dict) and p.get("id") and p.get("date") and p.get("amount")
        ]
        self.budget_told = str(data.get("budget_told") or "")
        self.holds = {
            str(key): {
                str(unit): float(q)
                for unit, q in each.items()
                if isinstance(q, (int, float)) and 0 < q < 1e6
            }
            for key, each in (data.get("holds") or {}).items()
            if isinstance(each, dict)
        }
        # A yes kept by the product's number alone (before 3.2) was given in this shop; one
        # kept both ways (3.2, then 3.1.4, then 3.2 again) keeps the reasons of both.
        self.approved = {}
        for key, reasons in (data.get("approved") or {}).items():
            if isinstance(reasons, list):
                said = self.approved.setdefault(self._shop_key(str(key)), [])
                said += [str(why) for why in reasons if str(why) not in said]
        await self.declarations.async_load()
        self.seen = [str(n) for n in data.get("seen") or [] if isinstance(n, str)][:50]
        # From before it was kept: a family with a plan, or settings of its own, has.
        self.set_up = bool(data.get("set_up", self.plans or self.settings_changed or raw))
        if stored is not None and not data.get("held"):
            # Choices kept before 3.2 never knew which allergies came after them: each
            # waits once for a yes (safety.stamp_old).
            stamp_old(self._settings, [*self.plans, *self.freezer_plans])
        for plan in [*self.plans, *self.freezer_plans]:
            read_back(plan)
            for day in plan["days"]:
                day.pop("guests", None)  # 3.2's betas: ``people`` said twice (needs.py)
            for line in plan.get("shopping") or []:
                yes = line.get("unsafe_ok") if isinstance(line, dict) else None
                if isinstance(yes, dict) and yes.get("for"):
                    yes["for"] = self._shop_key(str(yes["for"]))
            self.mark(plan)
            ensure_line_ids(plan)
        # The favourite dishes and the dishes they don't like are recipes now.
        self._adopt_favorites(data.get("favorites") or [])
        self._adopt_dislikes()
        # One family for every shop: set up beside others, the chosen shop's family counts.
        from .store_selection import async_join_family  # noqa: PLC0415

        await async_join_family(self._store.hass, self.entry_id, self)

    async def _async_put_aside(self, broken: list[Any]) -> None:
        """Records that can't be used leave the store one by one; a copy is kept beside it."""
        _LOGGER.warning(
            "%d broken records in Middagsro's storage were left out (a copy is in %s)",
            len(broken),
            self._broken.key,
        )
        before = await self._broken.async_load() or {}
        kept = [*(before.get("records") or []), *broken]
        await self._broken.async_save({"records": kept[-200:], "at": dt_util.now().isoformat()})

    def log_answer(self, plan: dict[str, Any], raw: str, prompt: int) -> None:
        """Keep the AI's answer behind a plan (saved with the plan)."""
        self.answers = [
            {
                "plan_id": plan["id"],
                "start": plan["start_date"],
                "at": dt_util.now().isoformat(),
                **(plan.get("made") or {}),
                "prompt": prompt,
                "answer": raw,
            },
            *self.answers,
        ][:MAX_ANSWERS]

    async def async_making(self, start: str | None) -> None:
        """Note that a plan is being made, or (None) that it is done."""
        self.making = {"start": start, "at": dt_util.now().isoformat()} if start else None
        await self.async_save()

    # ------------------------------------------------------------- favourites (recipes)

    @property
    def favorites(self) -> list[dict[str, Any]]:
        """The favourite dishes: the collection's ♥ recipes, oldest first, with how often."""
        return [
            {
                "id": r.get("fav_id") or r["id"],
                "text": r["name"],
                "frequency": r.get("frequency") or "inspiration",
                "last_used": r.get("last_used"),
            }
            for r in reversed(self.recipes)
            if r.get("favorite")
        ]

    @favorites.setter
    def favorites(self, value: list[dict[str, Any]]) -> None:
        """Favourites given as a list (as saved before they were recipes) become recipes."""
        self._adopt_favorites(list(value or []))

    def _adopt_favorites(self, old: list[Any]) -> None:
        """Favourites saved before they were recipes become ♥ recipes (by name if the
        collection has the dish), keeping their id, how often and when last used."""
        from .recipes import clean_recipe, find_by_name  # noqa: PLC0415

        for fav in old:
            if not isinstance(fav, dict) or not str(fav.get("text") or "").strip():
                continue
            text = str(fav["text"]).strip()
            # The collection's recipe by that name, when it has one; else a ♥ name.
            recipe = find_by_name(self, text)
            if recipe is not None and recipe.get("fav_id"):
                continue  # adopted before
            fields = {
                "favorite": True,
                "frequency": fav.get("frequency"),
                "last_used": fav.get("last_used"),
                "fav_id": fav.get("id"),
            }
            if recipe is None:
                self.recipes.insert(
                    0, clean_recipe({"name": text[:300], "source": "favorite", **fields})
                )
            else:
                recipe.update(clean_recipe(fields, recipe))

    def _adopt_dislikes(self) -> None:
        """A dish in the settings' list of dishes they don't like is a 👎 recipe; the
        list is then the 👎 recipes' names (for plans made before this version)."""
        from .recipes import clean_recipe, find_by_name  # noqa: PLC0415

        for name in self.settings.get("disliked_dishes") or []:
            text = str(name or "").strip()
            if not text:
                continue
            recipe = find_by_name(self, text)
            if recipe is None:
                self.recipes.insert(
                    0, clean_recipe({"name": text[:300], "source": "dislike", "rating": "dislike"})
                )
            elif recipe.get("rating") != "dislike":
                recipe.update(clean_recipe({"rating": "dislike", "favorite": False}, recipe))
        self.settings["disliked_dishes"] = [
            r["name"] for r in self.recipes if r.get("rating") == "dislike"
        ][:100]

    async def _async_note(self) -> None:
        if not self._noted:
            self._noted = True
            await self._known.async_save({"since": dt_util.now().isoformat()})

    def _shop_key(self, key: str) -> str:
        """A yes kept by a product alone: one given in this store's shop."""
        return f"{self.dealer}|{key}".lower() if is_bare_key(key) else key

    def mark(self, plan: dict[str, Any]) -> None:
        """Look a plan through for what the family can't have (safety.py)."""
        texts = self.declarations.texts
        mark_plan(plan, self.settings, self.approved, texts, shop=self.dealer, others=self.plans)

    async def async_save(self) -> None:
        """Write to disk."""
        for plan in [*self.plans, *self.freezer_plans]:
            ensure_line_ids(plan)
            self.mark(plan)
        await self._store.async_save(
            {
                "settings": self.settings,
                "favorites": self.favorites,
                "plans": [written(plan) for plan in self.plans],
                "freezer_plans": [written(plan) for plan in self.freezer_plans],
                "note": self.note,
                "freezer_note": self.freezer_note,
                "settings_changed": self.settings_changed,
                "family_at": self.family_at,
                # Until a join has taken it in, a family an older Middagsro wrote stays so.
                "family_old": self.family_old,
                "choices": self.choices,
                "recipes": self.recipes,
                "watch": self.watch,
                "own_favorites": self.own_favorites,
                "watch_sent": self.watch_sent,
                "purchases": self.purchases,
                "budget_told": self.budget_told,
                "seen": self.seen,
                "set_up": self.set_up,
                "approved": self.approved,
                "held": True,  # choices from before an allergy are kept (safety.stamp_old)
                "making": self.making,
                "answers": self.answers,
                "holds": self.holds,
            }
        )
        self._store.check()  # a full disk: the family is told, not "OK"
        await self._async_note()

    # ------------------------------------------------------------- the family's choices

    @staticmethod
    def _choice_key(key: str, shop: str) -> str:
        return f"{shop}|{key.strip().lower()}"

    def choice_for(self, key: str, shop: str) -> dict[str, Any] | None:
        """The product the family chose for an ingredient before, if any."""
        choice = self.choices.get(self._choice_key(key, shop))
        return choice if choice and choice.get("product_id") else None

    def _exact_choice(self, key: str, shop: str) -> dict[str, Any]:
        """What is remembered for an ingredient of just this name, to write in. Choices
        were once kept for the whole kind ("hakket oksekød", whatever the %): one of
        those gives way when the family answers for the name itself (``exact``)."""
        choice = self.choices.get(self._choice_key(key, shop))
        if choice is None or not choice.get("exact"):
            choice = self.choices[self._choice_key(key, shop)] = {"exact": True}
        return choice

    def rejected_products(self, key: str, shop: str) -> set[int]:
        """The products the family said no to for an ingredient. What an old choice for
        the whole kind took the place of was no "no": it may be right for another name."""
        choice = self.choices.get(self._choice_key(key, shop)) or {}
        if not choice.get("exact") and choice.get("product_id"):
            return set()
        return {int(i) for i in choice.get("rejected") or [] if isinstance(i, int)}

    async def async_remember_choice(
        self, key: str, shop: str, product_id: int, name: str, instead_of: int | None = None
    ) -> None:
        """The family chose a product for an ingredient: use it next time, not the
        one it replaced."""
        if not key:
            return
        choice = self._exact_choice(key, shop)
        rejected = [i for i in choice.get("rejected") or [] if i != product_id]
        if instead_of and instead_of != product_id and instead_of not in rejected:
            rejected.append(instead_of)
        choice.update(
            product_id=product_id,
            name=name[:120],
            rejected=rejected[-10:],
            at=dt_util.now().isoformat(),
        )
        if len(self.choices) > 1000:
            oldest = sorted(self.choices, key=lambda k: str(self.choices[k].get("at") or ""))
            for stale in oldest[: len(self.choices) - 1000]:
                del self.choices[stale]
        await self.async_save()

    async def async_reject_product(self, key: str, shop: str, product_id: int) -> None:
        """The family left a line out: that product is not what the ingredient is."""
        if not key:
            return
        choice = self._exact_choice(key, shop)
        rejected = [i for i in choice.get("rejected") or [] if i != product_id]
        rejected.append(product_id)
        choice["rejected"] = rejected[-10:]
        if choice.get("product_id") == product_id:
            choice.pop("product_id", None)
            choice.pop("name", None)
        choice["at"] = dt_util.now().isoformat()
        await self.async_save()

    async def async_unreject_product(self, key: str, shop: str, product_id: int) -> None:
        """A product the family said no to for an ingredient is fine after all."""
        choice = self.choices.get(self._choice_key(key, shop))
        if not choice or product_id not in (choice.get("rejected") or []):
            return
        choice["rejected"] = [i for i in choice["rejected"] if i != product_id]
        if not choice["rejected"] and not choice.get("product_id"):
            del self.choices[self._choice_key(key, shop)]
        await self.async_save()

    async def async_forget_choice(self, key: str, shop: str) -> None:
        """The family no longer wants a product remembered for an ingredient."""
        if self.choices.pop(self._choice_key(key, shop), None) is not None:
            await self.async_save()

    # ------------------------------------------------------------- settings

    async def async_set_settings(
        self,
        raw: dict[str, Any] | Callable[[dict[str, Any]], dict[str, Any]],
        *,
        share: bool = True,
        family_at: str | None = None,
    ) -> dict[str, Any]:
        """Replace the settings.

        The day a monthly food budget is first set is remembered: the budget
        counts from then, so a month begun halfway isn't all left over. What is said about
        the family goes to every shop set up (``share``: store_selection.async_share_family).
        """
        if not share:  # by the family's own change or a join, which hold the lock
            new = raw(self.settings) if callable(raw) else raw
            return await self._async_set_settings(new, share=False, family_at=family_at)
        from .store_selection import selection  # noqa: PLC0415

        async with selection(self._store.hass).family_lock:
            # ``raw`` as a function: made from the settings as they are once it's this
            # save's turn (another phone, or a join, may have saved meanwhile).
            new = raw(self.settings) if callable(raw) else raw
            return await self._async_set_settings(new, share=True, family_at=family_at)

    async def _async_set_settings(
        self, raw: dict[str, Any], *, share: bool, family_at: str | None
    ) -> dict[str, Any]:
        """async_set_settings, under the family's lock when it is shared."""
        before = self.settings.get("monthly_budget")
        since = self.settings.get("budget_since")
        book_since = self.settings.get("book_receipts_since")
        old = {key: self.settings.get(key) for key in PLAN_SETTINGS}
        from .store_selection import family_of  # noqa: PLC0415

        family_before = family_of(self.settings)
        # The setter keeps holds (note_new_rules) and marks the plans that follow.
        self.settings = clean_settings(raw)
        if not self.set_up:  # a new family has nothing to read about what was before
            self.set_up, self.seen = True, [*self.seen, *NOTICES]
        self._adopt_dislikes()
        if old != {key: self.settings.get(key) for key in PLAN_SETTINGS}:
            self.settings_changed = dt_util.now().isoformat()
        if self.settings["monthly_budget"] and not before:
            since = dt_util.now().date().isoformat()
        self.settings["budget_since"] = since if self.settings["monthly_budget"] else None
        # Receipt booking covers the whole history by default: REMA receipts are
        # grocery spend not otherwise booked, so book_receipts_since stays None (= all)
        # unless a start day was set on purpose; turning booking off clears it.
        self.settings["book_receipts_since"] = (
            book_since if self.settings["book_receipts"] else None
        )
        if family_at is not None:  # given by another shop: its family, its time
            self.family_at = family_at
        elif family_of(self.settings) != family_before:
            from .store_selection import newer_than  # noqa: PLC0415

            self.family_at = newer_than(self._store.hass, self.family_at)
        await self.async_save()
        if share:
            from .store_selection import async_share_family  # noqa: PLC0415

            await async_share_family(self._store.hass, self.entry_id, self.settings, self.family_at)
        return self.settings

    async def async_seen(self, notice: str) -> None:
        """A one-time note in the panel has been read."""
        if notice not in self.seen:
            self.seen = [*self.seen, notice][-50:]
            await self.async_save()

    # ------------------------------------------------------------- note

    async def async_set_note(self, text: str) -> str:
        """Set the wishes for the next plan (an empty text removes them)."""
        self.note = str(text or "").strip()[:MAX_NOTE]
        await self.async_save()
        return self.note

    # ------------------------------------------------------------- favourites

    async def async_save_favorite(self, favorite: dict[str, Any]) -> dict[str, Any]:
        """Create or update a favourite dish."""
        text = str(favorite.get("text") or "").strip()[:1000]
        if not text:
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="favorite_text_required"
            )
        from .recipes import clean_recipe, find_by_name  # noqa: PLC0415

        frequency = favorite.get("frequency")
        if frequency not in FAVORITE_FREQUENCIES:
            frequency = "inspiration"
        recipe = self._favorite_recipe(favorite.get("id")) or find_by_name(self, text)
        if recipe is None:
            recipe = clean_recipe(
                {"name": text[:300], "source": "favorite", "favorite": True, "frequency": frequency}
            )
            self.recipes.insert(0, recipe)
        else:
            recipe.update(
                clean_recipe({"name": text[:300], "favorite": True, "frequency": frequency}, recipe)
            )
        await self.async_save()
        return next(f for f in self.favorites if f["id"] == (recipe.get("fav_id") or recipe["id"]))

    def _favorite_recipe(self, fav_id: Any) -> dict[str, Any] | None:
        if not fav_id:
            return None
        return next(
            (r for r in self.recipes if fav_id in (r.get("fav_id"), r["id"]) and r.get("favorite")),
            None,
        )

    async def async_delete_favorite(self, fav_id: str) -> None:
        """Delete a favourite dish."""
        from .recipes import clean_recipe  # noqa: PLC0415

        if (recipe := self._favorite_recipe(fav_id)) is not None:
            recipe.update(clean_recipe({"favorite": False}, recipe))
        await self.async_save()

    def favorites_due(
        self, start: date, recent: list[str] | None = None
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        """Split favourites into (should be on the plan, inspiration/on offer).

        A favourite the family had in the last weeks (``recent`` dishes) is no
        inspiration: it would be a repeat. One that is due goes on anyway.
        """
        gaps = {"weekly": 0, "biweekly": 13, "monthly": 27}
        due: list[dict[str, Any]] = []
        optional: list[dict[str, Any]] = []
        for fav in self.favorites:
            gap = gaps.get(fav.get("frequency", ""))
            last = fav.get("last_used")
            if gap is not None and (not last or (start - date.fromisoformat(last)).days > gap):
                due.append(fav)
            elif matches_any(fav["text"], recent or []) is None:
                optional.append(fav)
        return due, optional

    # ------------------------------------------------------------- plans

    def get_plan(self, plan_id: str) -> dict[str, Any] | None:
        """Return a plan by id."""
        return next((p for p in [*self.plans, *self.freezer_plans] if p["id"] == plan_id), None)

    @property
    def latest_plan(self) -> dict[str, Any] | None:
        """The newest plan."""
        return self.plans[0] if self.plans else None

    def plan_for_start(self, start: date) -> dict[str, Any] | None:
        """Return the newest plan that starts on a date."""
        return next((p for p in self.plans if p.get("start_date") == start.isoformat()), None)

    def dinner(self, day: date) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
        """(plan, day) for a date: the newest plan whose period has it decides.

        A newer plan replaces an older one for its whole period, also on the days it
        skips, so the day is None there (no dinner planned).
        """
        plan = self.plan_covering(day)
        if plan is None:
            return None, None
        iso = day.isoformat()
        return plan, next((d for d in plan.get("days", []) if d.get("date") == iso), None)

    def timeline(self, today: date, start_weekday: int) -> list[dict[str, Any]]:
        """This week's and the coming dinners, one entry per date, as one plan.

        From the family's first weekday of this week to the last planned day
        (at most four weeks). Each date comes from the newest plan covering it.
        """
        last = max((p.get("end_date", "") for p in self.plans), default="")
        if not last or last < today.isoformat():
            return []
        first = today - timedelta(days=(today.weekday() - start_weekday) % 7)
        end = min(date.fromisoformat(last), first + timedelta(days=27))
        out: list[dict[str, Any]] = []
        day = first
        while day <= end:
            plan, dinner = self.dinner(day)
            if plan is not None:
                week_start = day - timedelta(days=(day.weekday() - start_weekday) % 7)
                monday = next(
                    week_start + timedelta(days=i)
                    for i in range(7)
                    if (week_start + timedelta(days=i)).weekday() == 0
                )
                out.append(
                    {
                        "date": day.isoformat(),
                        "plan_id": plan["id"],
                        "skipped": dinner is None,
                        "week": monday.isocalendar().week,
                    }
                )
            day += timedelta(days=1)
        return out

    def plan_covering(self, day: date) -> dict[str, Any] | None:
        """The newest plan whose period includes a day (also if that day is skipped)."""
        iso = day.isoformat()
        return next((p for p in self.plans if plan_period(p)[0] <= iso <= plan_period(p)[1]), None)

    def recent_dishes(self, before: date, weeks: int) -> list[str]:
        """The dinners of the weeks before a date, newest first, each dish once.

        Only what was actually on the table counts: for every date, the newest plan
        covering it (a draft that was replaced never got cooked). Leftover days are
        the same dish as the day before, so they are left out.
        """
        if weeks <= 0:
            return []
        dishes: list[str] = []
        for back in range(1, weeks * 7 + 1):
            iso = (before - timedelta(days=back)).isoformat()
            covering = [p for p in self.plans if plan_period(p)[0] <= iso <= plan_period(p)[1]]
            # A plan whose list was sent is the one the family shopped for.
            plan = next((p for p in covering if p.get("sent_at")), None) or next(
                iter(covering), None
            )
            day = (
                next((d for d in plan.get("days", []) if d.get("date") == iso), None)
                if plan
                else None
            )
            if (
                day is None
                or day.get("uses_leftovers_from")
                or day.get("type") in ("rester", "tom", "egen")
            ):
                continue
            dish = str(day.get("dish") or "").strip()
            if not dish or not dish_key(dish) or dish.lower() in (d.lower() for d in dishes):
                continue
            dishes.append(dish)
        return dishes

    async def async_add_plan(self, plan: dict[str, Any], instead_of: str | None = None) -> None:
        """Store a new plan and mark used favourites; ``instead_of`` leaves at once."""
        if instead_of:
            self.plans = [p for p in self.plans if p["id"] != instead_of]
        plans = self.freezer_plans if plan.get("kind") == "freezer" else self.plans
        plans.insert(0, plan)
        del plans[MAX_PLANS:]
        used = {day.get("favorite_id") for day in plan.get("days", []) if day.get("favorite_id")}
        for recipe in self.recipes:
            if recipe.get("favorite") and (recipe.get("fav_id") or recipe["id"]) in used:
                recipe["last_used"] = plan["start_date"]
        await self.async_save()

    async def async_mark_sent(self, plan_id: str, part: str = "main") -> None:
        """Mark a plan (its main list, its late-week list or all) as sent."""
        if plan := self.get_plan(plan_id):
            now = datetime.now().astimezone().isoformat()
            if part in ("main", "all"):
                plan["status"] = "sent"
                plan["sent_at"] = now
            if part in ("late", "all"):
                plan["late_sent_at"] = now
            await self.async_save()

    async def async_delete_plan(self, plan_id: str) -> None:
        """Delete a plan."""
        self.plans = [p for p in self.plans if p["id"] != plan_id]
        self.freezer_plans = [p for p in self.freezer_plans if p["id"] != plan_id]
        await self.async_save()
