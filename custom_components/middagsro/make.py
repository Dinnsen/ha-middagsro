"""Making a meal plan: from the family's rules to a checked plan with its shopping.

The steps, in order:

1. ``_async_frame``: the days, what each is, the avis and the family's wishes.
2. ``_async_dishes``: the recipes that may be used (candidates.py), and the dishes the
   family chose themselves, on their days.
3. ``_async_choose``: the AI chooses among them. No answer, half an answer or a bad one
   is no hindrance: week.py fills the days by the family's rules, and the plan says so.
4. ``_async_build``: the days get their recipes, and the list is made from what the days
   need (needs.py). Nothing on the list comes from the AI.
5. ``_async_settle``: the finished plan is checked. A dish with something the family can't
   have is taken out and another one is chosen; a plan over the budget is made cheaper.

A dish no recipe covers is only made up by the AI when the family asked for it (a wish,
a fixed day, a favourite without a recipe) or when there are too few recipes for the week.
It gets its whole recipe first, is marked "AI-opskrift", and waits for the family's yes.
"""

from __future__ import annotations

import copy
from dataclasses import dataclass, field, replace
from datetime import date, timedelta
import logging
from typing import TYPE_CHECKING, Any
import uuid

from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import issue_registry as ir
from homeassistant.util import dt as dt_util

from . import candidates as cd, needs
from .api import Catalog, Offer, RemaError
from .budget import plan_budget
from .const import DOMAIN
from .dishes import (
    DAY_TEXTS,
    TEXT_TYPE,
    check_plan,
    disliked_as,
    fits_wish,
    fixed_kind,
    fixed_rest_dates,
    food_conflicts,
    household_portions,
    is_cooked,
    matches_any,
    plan_day_kinds,
    same_dish,
    veg_dates,
)
from .errors import _failed, _invalid
from .inventory import inventory
from .lunches import async_lunches, fallback_ideas, lunch_prompt, must_have_lines, safe_ideas
from .matching import plan_total
from .mealplan import (
    ISSUE_NO_AI_TASK,
    NO_DISH,
    NO_OFFERS,
    WEEKDAYS_DA,
    apply_chain_offers,
    find_day_recipe,
    is_sent,
    late_offers,
    list_problems,
    match_chain_offers,
    no_leftover_weekdays,
    plan_dates,
    plan_title,
    plan_week,
    recipe_factor,
    written_day,
)
from .messages import async_danish
from .recipes import disliked_names, favorite_recipe, mark_planned, recipe_to_day
from .safety import look
from .storage import ensure_line_ids
from .taste import cold, starches
from .week import (
    Answer,
    Dish,
    Slot,
    Solver,
    Week,
    is_always,
    is_read,
    packages_cost,
    rest_days,
    rule_extras,
)
from .wishes import (
    QUICK,
    Want,
    at_table,
    extra_portions,
    fit,
    is_food,
    named_dish,
    read_note,
    wish_reheats,
)
from .words import pantry_words

if TYPE_CHECKING:
    from collections.abc import Mapping

    from .mealplan import MealPlanner

_LOGGER = logging.getLogger(__name__)

REPAIRS = 12  # times a dish may be taken out of a finished plan for another
BETTER = 6  # times it is chosen again when an offer turned out to be for nothing the shop has
CHEAPER = 2  # times a plan over the budget is tried cheaper
FEW_PER_DAY = 2  # fewer dishes than this for each day to cook: the AI may suggest some


@dataclass(slots=True)
class Frame:
    """What a plan is made within."""

    start: date
    dates: list[date]  # the days with a dinner, leftovers too
    settings: dict[str, Any]
    kinds: dict[str, dict[str, str]]
    rye: list[date]
    skipped: list[date]
    catalog: Catalog | None
    offers: list[Offer]
    late: dict[int, date]
    chain_offers: list[tuple[str, str, dict[str, Any]]]
    recent: list[str]
    note: str
    stock: list[dict[str, Any]]
    lunch: dict[str, Any] | None
    surprise: bool
    base: dict[str, Any] | None
    wants: list[Want] = field(default_factory=list)
    asked: list[Want] = field(default_factory=list)  # the note's own: each is told
    seen: dict[str, Any] | None = None  # the base as it was when the update began
    extra: dict[date, float] = field(default_factory=dict)  # guests' portions
    people: dict[date, int] = field(default_factory=dict)  # at the table, when not all
    away: list[date] = field(default_factory=list)  # no dinner: the family wrote so
    no_rest: set[date] = field(default_factory=set)  # no leftovers that day: they wrote so


@dataclass(slots=True)
class Made:
    """How a plan was made, for the family and for finding faults."""

    by: str = "ai"  # "ai" or "rules"
    why: str | None = None  # why the AI didn't choose
    raw: str = ""
    prompt: int = 0
    asked: int = 0  # dishes the AI chose that could be used
    changed: int = 0  # ... and were changed by the rules


async def async_make(
    planner: MealPlanner,
    start: date,
    skip: set[date] | None = None,
    *,
    surprise: bool = False,
    picks: dict[str, dict[str, Any]] | None = None,
    base_id: str | None = None,
    day_kinds: dict[str, Any] | None = None,
    use_freezer: bool = False,
) -> dict[str, Any]:
    """Make, price and store a plan. Returns the plan.

    picks: dishes the family chose for a day themselves; the plan is made around them.
    base_id: update this plan to the settings now instead (it is replaced): its dishes
    stay where the settings allow it.
    """
    base = planner.store.get_plan(base_id) if base_id else None
    planner._search_cache = {}
    try:
        frame = await _async_frame(
            planner, start, skip or set(), surprise, base, day_kinds, use_freezer
        )
        maker = _Maker(planner, frame)
        plan = await maker.async_make(picks or {})
    finally:
        planner._search_cache = None
    await _async_store(planner, frame, plan)
    return plan


async def _async_frame(
    planner: MealPlanner,
    start: date,
    skip: set[date],
    surprise: bool,
    base: dict[str, Any] | None,
    day_kinds: dict[str, Any] | None,
    use_freezer: bool,
) -> Frame:
    """The days and the rules of a plan."""
    store = planner.store
    settings = store.settings
    window = [start + timedelta(days=i) for i in range(settings["days"])]
    if day_kinds is None and base is not None:
        day_kinds = base.get("day_kinds")
    # What each day is: the fixed days, or what the family chose for this week.
    kinds = plan_day_kinds(settings, window, day_kinds)
    # An update keeps the wishes the plan was made with.
    note = str(base.get("note") or "").strip() if base else store.note.strip()
    wants = read_note(note, window, [str(r.get("name") or "") for r in store.recipes])
    noted = len(wants)  # the note's, each told on the plan; the standing rules have their rows
    for rule in settings.get("rules") or []:
        wants += [
            w
            for w in read_note(rule, window)
            if w.day is not None or w.kind in ("not", "norest", "most")
        ]
    # "Vi er ikke hjemme fredag": no dinner; "rester torsdag": that day eats leftovers.
    away = [d for d in window for w in wants if w.kind == "away" and w.day == d]
    for day in away:
        if kinds[day.isoformat()]["kind"] in ("ai", "pick", "veg", "rest"):
            kinds[day.isoformat()] = {"kind": "skip", "text": ""}
    for want in wants:
        if (
            want.kind == "rest"
            and want.day in window
            and want.day != window[0]
            and kinds[want.day.isoformat()]["kind"] in ("ai", "pick")
        ):
            kinds[want.day.isoformat()] = {"kind": "rest", "text": DAY_TEXTS["rest"]}
    rye = [d for d in window if kinds[d.isoformat()]["kind"] == "rye" and d not in skip]
    skip = {*skip, *rye, *(d for d in window if kinds[d.isoformat()]["kind"] == "skip")}
    dates = plan_dates(start, settings["days"], skip)
    # The avis must cover the shopping day (this refuses a start no avis covers yet),
    # not every day a dinner is eaten: the whole period is planned and priced with
    # the offers known on the shopping day (#72).
    planner.avis_end(start)
    if not dates:
        raise _invalid("all_days_skipped")
    # Fewer days to cook: no more leftover or vegetarian days than there is room for.
    banned = no_leftover_weekdays(settings)
    settings = {
        **settings,
        "fixed_days": [
            {"date": iso, "weekday": date.fromisoformat(iso).weekday(), **kind}
            for iso, kind in kinds.items()
            if kind["kind"] in ("rest", "fixed", "veg")
        ],
        "leftover_days": min(
            settings["leftover_days"],
            (len(dates) - 1) // 2,
            sum(1 for d in dates[1:] if d.weekday() not in banned),
        ),
        "min_vegetarian": min(settings["min_vegetarian"], len(dates)),
        "max_vegetarian": min(settings["max_vegetarian"], len(dates)),
    }
    if any(w.kind == "norest" and w.day is None for w in wants):
        settings["leftover_days"] = 0  # "ingen rester i denne uge"
    # A wish for a day that gets no dinner can't be kept: it is about a day off the plan.
    wants = [
        replace(w, kind="off") if w.day is not None and w.day not in dates and w.kind not in ("away", "off") else w
        for w in wants
    ]  # fmt: skip
    asked = wants[:noted]
    # With a monthly food budget, the plan may cost what is left of its week.
    if (left := plan_budget(store, dates[0])) is not None:
        settings["budget"] = left
    planner._progress("Henter ugens tilbud …")
    catalog, offers = await planner._async_offers(start)
    stock = use_freezer or bool((base or {}).get("use_freezer"))
    household = len(settings["household"])
    people = at_table(wants, dates, household)
    return Frame(
        start=start,
        dates=dates,
        settings=settings,
        kinds=kinds,
        rye=rye,
        skipped=sorted(d for d in skip if d in window),
        catalog=catalog,
        offers=offers,
        late=late_offers(offers, dates[0]),
        chain_offers=await planner._async_chain_offers(dates)
        if settings["plan_all_chains"]
        else [],
        recent=store.recent_dishes(start, settings["no_repeat_weeks"]),
        note=note,
        stock=inventory(planner.hass).items if stock else [],
        # The period's packed lunches (school days without the calendar's days off).
        lunch=await async_lunches(planner.hass, settings, window),
        surprise=surprise,
        base=base,
        seen=copy.deepcopy(base),
        wants=wants,
        asked=asked,
        extra=extra_portions(people, household, household_portions(settings)),
        people=people,
        away=away,
        no_rest={w.day for w in wants if w.kind == "norest" and w.day is not None},
    )


class _Maker:
    """One plan on its way."""

    def __init__(self, planner: MealPlanner, frame: Frame) -> None:
        self.planner = planner
        self.store = planner.store
        self.frame = frame
        self.settings = frame.settings
        self.dishes: list[Dish] = []
        self.locked: dict[date, Dish] = {}  # the family's own choices
        self.rests: dict[date, date] = {}
        self.answer = Answer()
        self.out: set[int] = set()  # dishes that can't be bought for this family
        self.made = Made()
        self.notes: list[str] = []  # what the family must be told
        self.known: list[str] = []  # for a surprise: the dishes they have had
        self.budget = float(frame.settings["budget"] if planner.prices else 0)

    # ------------------------------------------------------------- the steps

    async def async_make(self, picks: dict[str, dict[str, Any]]) -> dict[str, Any]:
        await self._async_dishes(picks)
        await self._async_choose()
        chosen = await self._async_solve()
        filled = sum(dish is not None for dish in chosen.values())
        if not filled or (self.made.by == "rules" and filled * 2 < len(chosen)):
            # Hardly any recipes and no AI: no plan is better than an empty one.
            raise _failed("no_dinners", reason=self.made.why or "AI'en foreslog ingen retter")
        plan = await self._async_settle(chosen)
        if self.frame.base is not None and sum(
            d["dish"] == NO_DISH for d in plan["days"]
        ) > 1 + sum(d["dish"] == NO_DISH for d in self.frame.base["days"]):
            raise _invalid(
                "ai_no_dinners", count=str(sum(d["dish"] == NO_DISH for d in plan["days"]))
            )
        return plan

    async def _async_dishes(self, picks: dict[str, dict[str, Any]]) -> None:
        """The recipes that may be used, and the dishes that are chosen already."""
        frame, store, planner = self.frame, self.store, self.planner
        planner._progress("Finder ugens retter ud fra avisen …")
        iso = {d.isoformat(): d for d in frame.dates}
        due, _optional = store.favorites_due(frame.start, frame.recent)
        if frame.surprise:
            due = []
            self.known = [str(d["dish"]) for p in store.plans for d in p["days"] if is_cooked(d)]
        # A dish they named may come again; a kind ("suppe mandag") is no reason to.
        asked = [" ".join(w.words) for w in frame.wants if w.kind == "dish" and named_dish(w)]
        asked += [f["text"] for f in due]
        base_days = [d for d in (frame.base or {}).get("days", []) if is_cooked(d)]
        # The plan being updated, and drafts for the same days, are no repeats.
        web = await planner._async_web(
            self.settings, frame.start, frame.offers, wished=[a for a in asked[:3] if len(a) > 3]
        )
        offers = frame.offers + chain_as_offers(frame.chain_offers)
        self.dishes, left_out = await cd.async_pool(
            planner,
            frame.start,
            (frame.catalog, offers),
            settings=self.settings,
            recent=frame.recent,
            asked=[*asked, *(d["dish"] for d in base_days)],
            web=web,
            stock=frame.stock,
            known=self.known,
        )
        _LOGGER.debug("%d dishes to choose from; left out: %s", len(self.dishes), dict(left_out))
        for day, pick in picks.items():
            if day in iso and pick.get("dish"):
                self.locked[iso[day]] = await self._async_picked(pick)
        for fixed in self.settings["fixed_days"]:
            when = iso.get(str(fixed["date"]))
            if when is not None and fixed_kind(fixed) == "fixed" and when not in self.locked:
                self.locked[when] = self._named(fixed["text"], fixed=True)
        self._due(due)
        self._keep_base(base_days, iso)

    async def _async_picked(self, pick: dict[str, Any]) -> Dish:
        """A dish the family chose for a day, with its recipe."""
        try:
            recipe = await cd.async_take(self.planner, pick)
        except (HomeAssistantError, RemaError, ValueError) as err:
            _LOGGER.warning("Could not read the recipe for %s: %s", pick["dish"], err)
            self.notes.append(f"Opskriften på {pick['dish']} kunne ikke hentes")
            recipe = None
        if recipe is None:
            return self._named(str(pick["dish"]))
        return self._dish(recipe, "mealie" if recipe.get("mealie") else "collection")

    def _dish(self, recipe: dict[str, Any], source: str, key: str = "own") -> Dish:
        """A recipe the family chose, with nothing left out by their rules."""
        entry = {
            "source": source,
            "recipe": recipe,
            "gaps": 0,
            "price": cd.price_recipe(
                recipe["ingredients"], {}, {}, pantry_words(self.settings["pantry"])
            ),
        }
        factor = recipe_factor(self.settings, recipe, {})
        return cd.as_dish(key, entry, self.settings, factor, self.store.declarations.texts)

    def _named(self, text: str, fixed: bool = False) -> Dish:
        """A dish the family only named: their own recipe for it, the one it had on an
        earlier plan, or one that is to be written."""
        name = " ".join(str(text).split())[:300]
        own = favorite_recipe(self.store, name)
        if own is not None and own.get("ingredients"):
            return replace_name(self._dish(own, "collection"), name if fixed else own["name"])
        if not fixed and (
            found := next((d for d in self.dishes if same_dish(d.name, name, strict=True)), None)
        ):
            return found
        if (earlier := find_day_recipe(self.store, name)) is not None:
            return self._dish(earlier, "plan")
        return Dish("ai", name, {"name": name, "ingredients": [], "steps": []}, "ai")

    def _due(self, due: list[dict[str, Any]]) -> None:
        """Tie the family's favourites to their recipes; those that are due must be on."""
        for fav in self.store.favorites:
            for dish in self.dishes:
                if fav["id"] in (dish.recipe.get("fav_id"), dish.recipe.get("id")):
                    dish.favorite_id = fav["id"]
        if self.frame.surprise:
            return
        for fav in due:
            match = next((d for d in self.dishes if d.favorite_id == fav["id"]), None) or next(
                (d for d in self.dishes if same_dish(d.name, fav["text"], strict=True)), None
            )
            if match is None:
                if disliked_as(fav["text"], disliked_names(self.store)):
                    continue
                match = self._named(fav["text"])
                if match.source == "ai" and (
                    not self.planner.ai_available()
                    or food_conflicts([fav["text"]], self.settings, title=True)
                ):
                    self.notes.append(
                        f"Favoritten {fav['text']} har ingen opskrift, så den er ikke med. "
                        "Skriv opskriften under Opskrifter"
                    )
                    continue
                match.id = f"f{len(self.dishes)}"
                self.dishes.append(match)
            match.due, match.favorite_id = True, fav["id"]

    def _keep_base(self, days: list[dict[str, Any]], iso: dict[str, date]) -> None:
        """An update starts from the plan the family has: its dishes are the first choice."""
        for day in days:
            when = iso.get(day["date"])
            if when is None or when in self.locked:
                continue
            dish = next(
                (
                    d
                    for d in self.dishes
                    if day.get("recipe_id") and d.recipe.get("id") == day["recipe_id"]
                ),
                None,
            ) or next((d for d in self.dishes if d.name == day["dish"]), None)
            if dish is None and not day.get("recipe_id"):
                recipe = find_day_recipe(self.store, day["dish"], plans=[self.frame.base or {}])
                if recipe is None or food_conflicts(
                    [str(i["name"]) for i in recipe["ingredients"]], self.settings
                ):
                    continue
                dish = self._dish(recipe, "plan", f"b{len(self.dishes)}")
                if day.get("new_dish"):
                    dish.source = "ai"
                self.dishes.append(dish)
            if dish is not None and dish.id not in self.answer.picks.values():
                self.answer.picks[when] = dish.id

    # ------------------------------------------------------------- the AI

    def _week(self, rests: dict[date, date]) -> Week:
        """The days that get a dinner, with their rules."""
        s = self.settings
        vegs = set(veg_dates(s, self.frame.dates))
        sources = set(rests.values())
        limit = int(s["max_cook_minutes_weekday"] or 0)
        return Week(
            [
                Slot(
                    day,
                    self.locked.get(day),
                    veg=day in vegs,
                    keeps=day in sources,
                    weekday_limit=limit if day.weekday() < 5 else 0,
                )
                for day in self.frame.dates
                if day not in rests and not self._loose_rest(day)
            ],
            min_veg=s["min_vegetarian"],
            max_veg=s["max_vegetarian"],
            budget=self.budget,
            wants=self.frame.wants,
            surprise=self.frame.surprise,
            update=self.frame.base is not None,
            seed=self.frame.start.isoformat(),
            rests=dict(rests),
            before=self._before(),
            fish=not ({"fish", "shellfish"} & {*s["allergies"], *s["avoid"]}),
        )

    def _before(self) -> list[tuple[date, tuple[str, ...], str | None]]:
        """The last days' dinners before the plan, as their starch and flavour."""
        first = self.frame.dates[0]
        out: dict[date, tuple[tuple[str, ...], str | None]] = {}
        for plan in self.store.plans:
            if self.frame.base is not None and plan.get("id") == self.frame.base.get("id"):
                continue
            for day in plan.get("days") or []:
                when = date.fromisoformat(str(day["date"]))
                if not first - timedelta(days=3) <= when < first:
                    continue
                if not is_cooked(day) and not day.get("uses_leftovers_from"):
                    continue
                source = next(
                    (d for d in plan["days"] if d["date"] == day.get("uses_leftovers_from")), day
                )
                names = [str(i.get("name") or "") for i in source.get("ingredients") or []]
                out[when] = (starches(str(source["dish"]), names), None)
        return [(day, *out[day]) for day in sorted(out)]

    def _loose_rest(self, day: date) -> bool:
        """The family's leftovers day with nothing cooked before it ("Rester fra ugen")."""
        return day == self.frame.dates[0] and day in fixed_rest_dates(self.settings, [day])

    def _rest(self, asked: set[date] | None = None) -> dict[date, date]:
        # Guests are served a dinner, not what is left of one made for the family.
        guests = {day for day, more in self.frame.extra.items() if more > 0}
        own = set(fixed_rest_dates(self.settings, self.frame.dates)) - guests
        taken = {*self.locked, *veg_dates(self.settings, self.frame.dates), *guests}
        taken |= {
            w.day
            for w in self.frame.wants
            if w.kind in ("dish", "quick", "new", "extra") and w.day is not None
        }
        if self._loose_rest(self.frame.dates[0]):
            taken.add(self.frame.dates[0])
        return rest_days(
            [d for d in self.frame.dates if not self._loose_rest(d)],
            max(self.settings["leftover_days"], len(own)),
            fixed=own,
            taken=taken,
            banned=no_leftover_weekdays(self.settings),
            asked=asked,
            off=self.frame.no_rest,
            poor=self._poor(),
        )

    def _poor(self) -> set[date]:
        """The days whose dinner is poor the day after: a dish of their own that is, or a
        wish for fish, a wok or a salad."""
        days = {day for day, dish in self.locked.items() if not dish.reheats}
        for want in self.frame.wants:
            if want.kind == "dish" and want.day is not None and not wish_reheats(want):
                days.add(want.day)
        return days

    def _unmet(self) -> dict[date | None, str]:
        """The dishes the family named in the note that none of the recipes is. A kind of
        dinner ("fisk"), a remark or a standing rule gives the AI no day to invent one."""
        note = self.frame.note
        return {
            want.day: want.text
            for want in self.frame.wants
            if want.kind == "dish"
            and named_dish(want)
            and want.text in note
            and want.day not in self.locked
            and not any(fit(d, want) == 1 for d in self.dishes)
        }

    def _different(self) -> int:
        """How many days the recipes can fill without a repeat."""
        names: list[str] = []
        for dish in self.dishes:
            if dish.again is None and not any(same_dish(dish.name, name) for name in names):
                names.append(dish.name)
            if len(names) >= len(self.frame.dates):
                break
        return len(names)

    async def _async_choose(self) -> None:
        """Ask the AI for the open days; what can't be used of its answer is left out."""
        planner, frame = self.planner, self.frame
        eaten = {d["date"] for d in (frame.base or {}).get("days", []) if d.get("type") == "rester"}
        self.rests = self._rest({d for d in frame.dates if d.isoformat() in eaten})
        week = self._week(self.rests)
        todo = [slot.day for slot in week.slots if slot.dish is None]
        if frame.base is not None:
            self.made.by, self.made.why = "update", None
            return  # the dishes the family has, and the rules for the days that must change
        if not todo:
            self.made.by = "family"
            return
        if not planner.ai_available():
            self.made.by, self.made.why = "rules", "Der er ikke valgt en AI"
            return
        ir.async_delete_issue(planner.hass, DOMAIN, ISSUE_NO_AI_TASK)
        unmet = self._unmet()
        # Too few recipes to fill the days: the AI may suggest a dish for as many as are missing.
        few = max(0, len(todo) - self._different())
        own_rests = set(fixed_rest_dates(self.settings, frame.dates))
        open_rests = len(set(self.rests) - own_rests)
        shown = cd.shortlist(Solver(week, self.dishes), self.dishes)
        # With leftover days to place, every day is the AI's to choose but the fixed ones.
        ask = (
            self._week({d: s for d, s in self.rests.items() if d in own_rests})
            if open_rests
            else week
        )
        prompt = cd.pick_prompt(
            settings=self.settings,
            week=ask,
            shown=shown,
            days=frame.dates,
            rests=self.rests
            if not open_rests
            else {d: self.rests[d] for d in self.rests if d in own_rests},
            open_rests=open_rests,
            new=unmet,
            note=frame.note,
            stock=frame.stock,
            lunch=lunch_prompt(self.settings, frame.lunch),
            missing=few,
        )
        self.made.prompt = len(prompt)
        planner._progress("AI'en vælger ugens retter …")
        try:
            raw = await cd.async_ask_week(planner, prompt, shown, bool(unmet or few))
        except Exception as err:
            _LOGGER.warning("The AI chose no dishes (%s); the family's rules choose", err)
            self.made.by = "rules"
            self.made.why = await async_danish(planner.hass, err) or "AI'en svarede ikke"
            self.made.raw = planner.ai_raw
            return
        self.made.raw = planner.ai_raw
        days = [slot.day for slot in ask.slots if slot.dish is None]
        allowed = days if few or None in unmet else [d for d in unmet if d is not None]
        self.answer = cd.read_answer(raw, shown, days, allowed)
        self.made.asked = len(self.answer.picks) + len(self.answer.new)
        if not self.made.asked:
            self.made.by, self.made.why = "rules", "AI'ens svar kunne ikke bruges"
        self.rests = self._rest(self.answer.rests)
        disliked = disliked_names(self.store)
        for day, name in self.answer.new.items():
            wish = unmet.get(day) or unmet.get(None)
            wished = bool(wish and fits_wish(name, wish))
            if (
                day in self.rests
                or (few <= 0 and not wished)
                or any(same_dish(name, d.name) for d in self.locked.values())
                or food_conflicts([name], self.settings, title=True)
                or disliked_as(name, disliked)
                or (matches_any(name, [*frame.recent, *self.known]) and not wished)
            ):
                continue
            few -= not wished
            self.locked[day] = Dish(
                "ai", name, {"name": name, "ingredients": [], "steps": []}, "ai"
            )

    # ------------------------------------------------------------- the days

    async def _async_solve(self, without: set[int] | None = None) -> dict[date, Dish | None]:
        """A dish for each day that is cooked; the AI's new ones with their recipes."""
        out = without or set()
        while True:
            week = self._week(self.rests)
            if not week.slots:
                return {}
            solver = Solver(week, [d for d in self.dishes if id(d) not in out], self.answer)
            chosen = await self.planner.hass.async_add_executor_job(solver.solve)
            result = {slot.day: dish for slot, dish in zip(week.slots, chosen, strict=True)}
            failed = [
                (day, dish)
                for day, dish in result.items()
                if dish is not None
                and dish.source == "ai"
                and not dish.recipe.get("ingredients")
                and not await self._async_write(day, dish)
            ]
            if not failed:
                return result
            for day, dish in failed:
                if self._is_fixed(day):
                    return result  # the family's own words stand, without a recipe
                self.notes.append(
                    f"{WEEKDAYS_DA[day.weekday()].capitalize()}: {dish.name} er ikke med, for der "
                    "er ingen opskrift på den"
                )
                self.locked.pop(day, None)
                out.add(id(dish))

    def _is_fixed(self, day: date) -> bool:
        return self.frame.kinds[day.isoformat()]["kind"] == "fixed"

    async def _async_write(self, day: date, dish: Dish) -> bool:
        """Have the AI write the recipe of a dish nobody has one for; is it fit for use?"""
        if dish.recipe.get("failed") or not self.planner.ai_available():
            return False
        self.planner._progress(f"Skriver opskriften på {dish.name} …")
        probe = self._day(day, dish)
        recipe = await self.planner._async_write_recipe(
            probe,
            {"shopping": [], "note": self.frame.note, "fixed_days": self.settings["fixed_days"]},
        )
        if recipe is None:
            dish.recipe["failed"] = True
            return False
        dish.recipe = {**recipe, "name": dish.name}
        dish.__post_init__()
        return True

    def _day(self, day: date, dish: Dish | None) -> dict[str, Any]:
        """A plan's day before its recipe is on it."""
        out: dict[str, Any] = {
            "date": day.isoformat(),
            "weekday": WEEKDAYS_DA[day.weekday()],
            "dish": dish.name if dish else NO_DISH,
            "type": "normal",
            "favorite_id": dish.favorite_id if dish else None,
            "uses_leftovers_from": None,
            "makes_leftovers": False,
            "servings": max(1, round(household_portions(self.settings))),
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
        if dish is None:
            out["type"] = "tom"
            out["dish"] = NO_DISH
        elif self._is_fixed(day):
            out["type"] = "fast"
        elif dish.vegetarian:
            out["type"] = "vegetar"
        if day in self.frame.extra:
            out["guests"] = self.frame.extra[day]
            out["people"] = self.frame.people[day]
        why = self.answer.why.get(day)
        if why and dish is not None and self.answer.picks.get(day) == dish.id:
            out["why"] = why
        return out

    def _days(self, chosen: dict[date, Dish | None]) -> list[dict[str, Any]]:
        """Every day of the plan, with what it needs for this household."""
        sources = set(self.rests.values())
        before = (self.frame.base or {}).get("days") or []
        written = {str(d.get("dish")) for d in before if d.get("ai_recipe")}
        days: dict[date, dict[str, Any]] = {}
        extra = {w.day for w in self.frame.wants if w.kind == "extra"}
        for day, dish in chosen.items():
            out = self._day(day, dish)
            out["makes_leftovers"] = (day in sources or day in extra) and dish is not None
            if day in extra and dish is not None:
                out["extra_meal"] = True  # "lav ekstra mandag": one meal more, kept by needs
            if dish is not None and dish.recipe.get("ingredients"):
                recipe = cd.for_family(dish.recipe, self.settings, self.store.declarations.texts)
                recipe["ingredients"] = [
                    *recipe["ingredients"],
                    *rule_extras(self.settings.get("rules") or [], dish.name, recipe),
                ]
                recipe_to_day(
                    {**recipe, "active_minutes": dish.active, "total_minutes": dish.total},
                    out,
                    recipe_factor(self.settings, recipe, out),
                )
                out["mealie"] = dish.recipe.get("mealie")
                if needs_a_side(dish):
                    side = "Opskriften nævner intet tilbehør: server fx med ris, kartofler eller brød (det er ikke på listen)."
                    out["tip"] = f"{out.get('tip') or ''} {side}".strip()
            elif dish is not None:
                out["recipe_error"] = "Der er ingen opskrift på retten endnu"
            if dish is not None and dish.name in written:
                out["ai_recipe"] = True  # the AI's still, also in an updated plan
            if dish is not None and dish.source == "ai":
                out["ai_recipe"] = True
                if not self._is_fixed(day):
                    out["new_dish"] = True  # waits for the family's yes
            days[day] = out
        for day in self.frame.dates:
            if day in days:
                continue
            source = days.get(self.rests.get(day, day))
            out = self._day(day, None)
            if source is None:
                out.update(type="rester", dish=DAY_TEXTS["rest"] + " fra ugen")
            elif source["dish"] != NO_DISH:
                dish_name = source["dish"]
                served = cold(
                    dish_name, (chosen.get(self.rests.get(day, day)) or Dish("", "", {})).form
                )
                out.update(
                    type="rester",
                    dish=f"Rester af {dish_name[:1].lower()}{dish_name[1:]}",
                    uses_leftovers_from=source["date"],
                    active_minutes=5,
                    total_minutes=5 if served else 15,
                    steps=[
                        {"text": f"Server resten af {dish_name}.", "minutes": 5}
                        if served
                        else {
                            "text": f"Varm resten af {dish_name} op, og server den.",
                            "minutes": 10,
                        }
                    ],
                )
            days[day] = out
        return [days[day] for day in self.frame.dates]

    # ------------------------------------------------------------- the list

    async def _async_build(self, chosen: dict[date, Dish | None]) -> dict[str, Any]:
        """A whole plan from the dishes: its days and what they need from the shop."""
        planner, frame, s = self.planner, self.frame, self.settings
        planner._progress(
            f"Finder varer og priser i {planner.shop} …"
            if planner.prices
            else "Laver indkøbslisten med ugens tilbud …",
        )
        dates = frame.dates
        plan: dict[str, Any] = {
            "id": uuid.uuid4().hex[:12],
            "created": dt_util.now().isoformat(),
            "start_date": dates[0].isoformat(),
            "end_date": dates[-1].isoformat(),
            "week": plan_week(dates),
            "status": "draft",
            "sent_at": None,
            "title": plan_title(dates),
            "summary": "",
            "days": self._days(chosen),
            "shopping": must_have_lines(s["must_haves"], frame.lunch),
            "portion_percent": s.get("portion_percent", 100),
            "checklist": [],
            "deviations": "",
            "lunch": frame.lunch,
            "lunch_ideas": [],
            "total": 0.0,
            "budget": s["budget"],
            "catalog": {"id": frame.catalog.id, "label": frame.catalog.label}
            if frame.catalog
            else None,
            "ai_entity": planner._ai_entity(),
            "skipped": [d.isoformat() for d in frame.skipped if d not in frame.rye],
            # Only what was chosen for this week: an update follows the settings' fixed days.
            "day_kinds": {
                iso: kind
                for iso, kind in frame.kinds.items()
                if kind != plan_day_kinds(self.store.settings, [date.fromisoformat(iso)])[iso]
            },
            "fixed_days": s["fixed_days"],
            "note": frame.note,
            "surprise": frame.surprise,
        }
        if frame.rye:
            # Rye bread: no dinner is made, and nothing is bought for it.
            plan["days"] = sorted(
                [*plan["days"], *(written_day(d, DAY_TEXTS["rye"]) for d in frame.rye)],
                key=lambda d: str(d["date"]),
            )
        if frame.base is not None:
            _keep_family(plan, frame.base)
        await planner._async_price_lines(
            plan["shopping"], frame.offers, planner.price_time(frame.start), frame.late
        )  # what they buy every week, and have added themselves
        if frame.stock:
            plan["use_freezer"], plan["inventory_snapshot"] = True, frame.stock
        await needs.async_sync(planner, plan, new_days=[day["date"] for day in plan["days"]])
        if frame.chain_offers:
            match_chain_offers(plan["shopping"], frame.chain_offers)
            apply_chain_offers(plan["shopping"], frame.chain_offers)
        ensure_line_ids(plan)
        mark_have(plan, frame.wants)
        await planner.async_read_plan(plan)
        self.store.mark(plan)
        plan["total"] = plan_total(plan["shopping"])
        return plan

    def _bad(self, plan: dict[str, Any], chosen: dict[date, Dish | None]) -> set[int]:
        """The dishes that put something the family can't have on the list. Their own
        choices stay: those wait for their yes."""
        unsafe = [line for line in plan["shopping"] if line.get("unsafe")]
        if not unsafe:
            return set()
        bad: set[int] = set()
        days = {day["date"]: day for day in plan["days"]}
        for line in unsafe:
            for when, dish in chosen.items():
                if dish is None or (when in self.locked and dish.source != "ai"):
                    continue
                if line["name"] in (days[when.isoformat()].get("uses") or []):
                    bad.add(id(dish))
        return bad

    async def _async_settle(self, chosen: dict[date, Dish | None]) -> dict[str, Any]:
        """Build the plan and check it; take out what can't be there, and choose again."""
        out = self.out
        plan = await self._async_build(chosen)
        for _ in range(REPAIRS):
            if not (bad := self._bad(plan, chosen)):
                break
            out |= bad
            for day in [d for d, dish in self.locked.items() if id(dish) in bad]:
                del self.locked[day]
            _LOGGER.info("%d dishes can't be bought for this family; choosing others", len(bad))
            chosen = await self._async_solve(out)
            plan = await self._async_build(chosen)
        if bad := self._bad(plan, chosen):  # none left that can be bought: the day is open
            chosen = {d: None if dish and id(dish) in bad else dish for d, dish in chosen.items()}
            plan = await self._async_build(chosen)
        retry = False
        for _ in range(BETTER):
            # An offer the shop has nothing for is no reason to choose a dish.
            missed = [
                dish
                for day, dish in chosen.items()
                if dish is not None and dish.main_offer and not _on_offer(plan, day, dish)
            ]
            things = {_main_product(dish) for dish in missed}
            for dish in self.dishes:
                if _main_product(dish) in things:  # nor for the next dish with it
                    dish.main_offer = False
            if not (missed or retry):
                break
            other = await self._async_solve(out)
            if other == chosen:
                break
            again = await self._async_build(other)
            if retry := bool(bad := self._bad(again, other)):
                out |= bad  # not that one either: the next best
                continue
            chosen, plan = other, again
        for _ in range(CHEAPER):
            over = plan["total"] - self.budget
            if not self.budget or over <= 0:
                break
            # The estimate was too low: ask for as much less.
            self.budget = max(1.0, packages_cost(d for d in chosen.values() if d) - over * 1.1)
            cheaper = await self._async_solve(out)
            if cheaper == chosen:
                break
            tried = await self._async_build(cheaper)
            if tried["total"] >= plan["total"] or self._bad(tried, cheaper):
                break
            chosen, plan = cheaper, tried
            self.budget = float(self.settings["budget"])
        await self._async_finish(plan, chosen)
        return plan

    async def _async_finish(self, plan: dict[str, Any], chosen: dict[date, Dish | None]) -> None:
        """The last steps: the recipes kept, unsure products, and what the family is told."""
        planner, frame, s = self.planner, self.frame, self.settings
        days = {day["date"]: day for day in plan["days"]}
        saved: dict[int, dict[str, Any]] = {}
        for when, dish in chosen.items():
            if dish is None or dish.source not in ("rema", "web", "collection"):
                continue
            if id(dish) not in saved:
                saved[id(dish)] = await planner._async_keep(dish.recipe)
            days[when.isoformat()]["recipe_id"] = saved[id(dish)].get("id")
        await planner._async_ai_choices(plan)
        await planner._async_next_shops(plan)
        self.store.mark(plan)
        plan["total"] = plan_total(plan["shopping"])
        plan["over_budget"] = bool(s["budget"]) and plan["total"] > s["budget"]
        plan["lunch_ideas"] = (
            (safe_ideas(self.answer.ideas, s) or fallback_ideas(plan, frame.lunch, s))
            if frame.lunch and s.get("lunch_ideas")
            else []
        )
        self._tell(plan, chosen)

    def _tell(self, plan: dict[str, Any], chosen: dict[date, Dish | None]) -> None:
        """What the plan does not keep, how it was made, and what to look for at home."""
        s, frame, made = self.settings, self.frame, self.made
        picked = {d.id for d in chosen.values() if d is not None}
        made.changed = sum(key not in picked for key in self.answer.picks.values())
        problems = check_plan(
            plan,
            s,
            recent=frame.recent,
            due_ids={str(d.favorite_id) for d in chosen.values() if d is not None and d.due},
            note=frame.note,
            disliked=disliked_names(self.store),
        )
        problems += list_problems(plan, s, frame.offers)
        wishes = told(frame.asked, chosen, plan, by_ai=made.by == "ai", settings=s)
        if empty := [day["weekday"] for day in plan["days"] if day["type"] == "tom"]:
            problems.append(
                f"{', '.join(empty)}: ingen af opskrifterne passer til "
                f"{'dagen' if len(empty) == 1 else 'dagene'}. Vælg selv en ret"
            )
        fit = [
            d for d in self.dishes if d.source != "ai" and d.again is None and id(d) not in self.out
        ]
        few = len(fit) < FEW_PER_DAY * max(1, len(chosen))
        again: list[str] = []
        if few:
            # Said once, in the plan's own box (made.few): so few recipes that some come
            # again. Not a wish that doesn't hold, nor one red line for each repeat.
            again = [
                p for p in problems if "har fået for nylig" in p or "inden for de seneste uger" in p
            ]
            problems = [p for p in problems if p not in again]
        if frame.catalog is not None and not frame.offers:
            problems.append(NO_OFFERS)
        problems += self.notes
        plan["checklist"] = [
            *wishes,
            *self._rules(plan, made.by == "rules", chosen),
            *({"requirement": p, "ok": False} for p in dict.fromkeys(problems)),
        ]
        plan["made"] = {
            "by": made.by,
            "why": made.why,
            "model": self.planner.ai_model() if made.by == "ai" else None,
            "dishes": len(self.dishes),
            "asked": made.asked,
            "changed": made.changed,
            # For "Find flere": how many recipes fit, when too few did.
            "few": len(fit) if few else None,
            "again": len(again),  # of them, dinners they had lately
        }
        plan["summary"] = needs.summary(plan)
        plan["check_home"] = needs.needs_at_home(plan, s)
        # What each item was when the plan was made, so wrong products can be counted.
        plan["first"] = {
            str(line["name"]): [
                int((line.get("product") or {}).get("id") or 0),
                str((line.get("product") or {}).get("name") or ""),
                str(line.get("confidence") or ""),
            ]
            for line in plan["shopping"]
            if not (line.get("must_have") or line.get("added"))
        }
        self.store.log_answer(plan, made.raw, made.prompt)
        if problems:
            _LOGGER.info("The plan breaks %d rule(s): %s", len(problems), "; ".join(problems))

    def _rules(
        self, plan: dict[str, Any], alone: bool, chosen: dict[date, Dish | None]
    ) -> list[dict[str, Any]]:
        """The family's standing rules, and whether the plan keeps them: checked where the
        rules can read them, the AI's word for the rest."""
        rows = []
        for number, rule in enumerate(self.settings.get("rules") or [], 1):
            if is_always(rule):
                rows.append({"requirement": str(rule), "ok": True})  # on the dish (rule_extras)
            elif is_read(rule, self.frame.dates):
                wants = [
                    w
                    for w in read_note(rule, self.frame.dates)
                    if w.kind in ("dish", "not", "use", "quick", "most")
                ]
                checked = told(wants, chosen, plan, by_ai=not alone)
                ok = all(c["ok"] for c in checked) if checked else number not in self.answer.broken
                rows.append({"requirement": str(rule), "ok": ok})
            elif alone:
                rows.append(
                    {"requirement": f"{rule} (tjek selv: planen er lavet uden AI)", "ok": False}
                )
            else:
                rows.append({"requirement": str(rule), "ok": number not in self.answer.broken})
        return rows


# ------------------------------------------------------------------ small helpers


def replace_name(dish: Dish, name: str) -> Dish:
    """The same dish under the family's own words for it."""
    return replace(dish, name=name)


def chain_as_offers(chain_offers: list[tuple[str, str, dict[str, Any]]]) -> list[Offer]:
    """The other shops' offers as the avis's, to see what a dish has on offer."""
    return [
        Offer(
            id=key,
            heading=str(entry.get("heading") or ""),
            description=str(entry.get("description") or "") or None,
            price=float(entry["price"]) if isinstance(entry.get("price"), (int, float)) else None,
            pre_price=None,
            quantity=str(entry.get("quantity") or "") or None,
            valid_from=None,
            valid_to=None,
        )
        for key, _dealer, entry in chain_offers
    ]


def needs_a_side(dish: Dish) -> bool:
    """A stew or a roast whose recipe has no rice, potatoes or bread: the family is told,
    so a chili isn't eaten on its own."""
    return (
        dish.starch is None
        and dish.form not in ("suppe", "salat", "wok", "pasta", "pizza", "brød", "æg", "ris")
        and (dish.form in ("gryde", "steg", "fars") or dish.protein is not None)
        and not cold(dish.name, dish.form)
    )


def _weekday(day: date) -> str:
    return WEEKDAYS_DA[day.weekday()]


def told(
    wants: list[Want],
    chosen: dict[date, Dish | None],
    plan: dict[str, Any],
    *,
    by_ai: bool,
    settings: Mapping[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """A line for each thing the family wrote: kept (ok) or not, and why. Nothing they
    wrote is lost without a word; what only the AI could read is said once. ``settings``:
    the family's rules, the real reason when a wish is food they don't eat."""
    out: dict[str, dict[str, Any]] = {}
    days = {date.fromisoformat(str(d["date"])): d for d in plan["days"]}
    cooked = [(day, dish) for day, dish in sorted(chosen.items()) if dish is not None]

    def say(text: str, ok: bool) -> None:
        out.setdefault(text, {"requirement": text, "ok": ok})

    for want in wants:
        quoted = f'"{want.text}"'
        here = [(day, dish) for day, dish in cooked if want.on(day)]
        if want.kind == "dish":
            hits = sorted(
                ((fit(dish, want), day, dish) for day, dish in here), key=lambda h: (-h[0], h[1])
            )
            need = max(1, int(want.number or 1))
            whole = [h for h in hits if h[0] == 1][:need]
            if len(whole) >= need:
                say(
                    f"Ønsket {quoted}: "
                    + ", ".join(f"{_weekday(d)} {x.name}" for _f, d, x in whole),
                    True,
                )
            elif hits and hits[0][0] > 0:
                _f, day, dish = hits[0]
                say(f"Ønsket {quoted} er kun delvist med: {_weekday(day)} {dish.name}", False)
            elif (
                want.day in days and chosen.get(want.day) is None and not days[want.day].get("dish")
            ):
                say(f"Ønsket {quoted} kunne ikke opfyldes: der er ingen aftensmad den dag", False)
            elif settings and (
                why := [w for word in want.words for w in look({"name": word}, settings).why]
            ):
                say(
                    f"Ønsket {quoted} kunne ikke opfyldes: det er {' og '.join(dict.fromkeys(why))}, "
                    "som er på jeres liste over det, I ikke spiser",
                    False,
                )
            else:
                say(f"Ønsket {quoted} kunne ikke opfyldes med de opskrifter, der er", False)
        elif want.kind == "not":
            if broken := [(d, x) for d, x in here if fit(x, want)]:
                say(
                    f"Ønsket {quoted} er ikke holdt: "
                    + ", ".join(f"{_weekday(d)} {x.name}" for d, x in broken),
                    False,
                )
            else:
                say(f"Ønsket {quoted} er holdt", True)
        elif want.kind == "most":
            many = [(d, x) for d, x in here if fit(x, want) >= 1]
            limit = int(want.number or 1)
            say(
                f"Ønsket {quoted} er "
                + (
                    "holdt"
                    if len(many) <= limit
                    else "ikke holdt: " + ", ".join(f"{_weekday(d)} {x.name}" for d, x in many)
                ),
                len(many) <= limit,
            )
        elif want.kind == "use":
            if used := [(d, x) for d, x in here if fit(x, want)]:
                day, dish = used[0]
                say(f"{quoted}: bruges {_weekday(day)} i {dish.name}", True)
            else:
                say(f"{quoted}: ingen af retterne bruger det", False)
        elif want.kind == "quick":
            limit = int(want.number or QUICK)
            slow = [(d, x) for d, x in here if not x.minutes or x.minutes > limit]
            if not here:
                say(f"Ønsket {quoted} kunne ikke opfyldes: der er ingen ret den dag", False)
            elif slow:
                say(f"Ønsket {quoted} er ikke holdt: " + ", ".join(
                    f"{_weekday(d)} {x.name} ({f'{x.minutes} min.' if x.minutes else 'tiden står ikke i opskriften'})"
                    for d, x in slow), False)  # fmt: skip
            else:
                say(f"Ønsket {quoted}: højst {max(x.minutes for _d, x in here)} min.", True)
        elif want.kind == "new":
            old = [(d, x) for d, x in here if x.planned or x.source == "plan"]
            if len(old) == len(here):
                say(f"Ønsket {quoted} kunne ikke opfyldes: alle retterne har I fået før", False)
            else:
                say(
                    f"Ønsket {quoted}: "
                    + ", ".join(f"{_weekday(d)} {x.name}" for d, x in here if (d, x) not in old)[
                        :200
                    ],
                    True,
                )
        elif want.kind == "extra" and want.day in days:
            more = bool(days[want.day].get("makes_leftovers"))
            say(
                f"Ønsket {quoted} "
                + ("er holdt" if more else "kunne ikke holdes: der er ingen ret den dag"),
                more,
            )
        elif want.kind == "away" and want.day is not None:
            say(f"{_weekday(want.day).capitalize()}: ingen aftensmad ({want.text})", True)
        elif want.kind == "rest" and want.day is not None:
            ok = days.get(want.day, {}).get("type") == "rester"
            say(
                f"Ønsket {quoted} "
                + ("er holdt" if ok else "kunne ikke holdes: der er ingen ret dagen før"),
                ok,
            )
        elif want.kind == "norest":
            rests = [d for d, day in days.items() if day.get("type") == "rester" and want.on(d)]
            say(
                f"Ønsket {quoted} "
                + (
                    "er holdt"
                    if not rests
                    else "er ikke holdt: " + ", ".join(_weekday(d) for d in rests)
                ),
                not rests,
            )
        elif want.kind in ("people", "guests") and want.day is not None and want.day in days:
            people = days[want.day].get("people")
            if chosen.get(want.day) is None and not days[want.day].get("dish"):
                say(
                    f"{_weekday(want.day).capitalize()}: der er ingen aftensmad i planen, "
                    f"så {quoted} er ikke regnet med",
                    False,
                )
            else:
                say(
                    f"{_weekday(want.day).capitalize()}: mad til {people} ({want.text})",
                    bool(people),
                )
        elif want.kind in ("slow", "cheap"):
            say(f"Læst: {quoted}", True)
        elif want.kind == "off":
            say(f"Ønsket {quoted} handler om en dag, der ikke er med i planen", False)
        elif want.kind == "remark":
            if by_ai:
                say(f"{quoted} er givet videre til AI'en", True)
            else:
                say(f"{quoted} kunne ikke læses, for planen er lavet uden AI. Tjek selv", False)
    return list(out.values())


def _main_product(dish: Dish) -> tuple[str | None, Any]:
    """What a dish's main item is bought as."""
    main: dict[str, Any] = next(
        (i for i in dish.recipe["ingredients"] if i.get("name") == dish.main), {}
    )
    return dish.thing, (main.get("product") or {}).get("id") or dish.main


def _on_offer(plan: dict[str, Any], day: date, dish: Dish) -> bool:
    """Is a dinner's main item really bought on offer?"""
    when = next(d for d in plan["days"] if d["date"] == day.isoformat())
    place = next(
        (i for i, item in enumerate(when["ingredients"]) if item.get("name") == dish.main), None
    )
    tied = [x for x in plan["shopping"] if [day.isoformat(), place] in (x.get("for") or [])]
    for line in tied or plan["shopping"]:
        if not tied and (
            line.get("must_have")
            or line["name"] not in (when.get("uses") or [])
            or cd.kind_of(str(line["name"])) != dish.thing
        ):
            continue
        product = line.get("product") or {}
        if (
            product.get("is_advertised")
            or line.get("buy_at")
            or (line.get("offer_name") and not line.get("offer_missed"))
        ):
            return True
    return False


def mark_have(plan: dict[str, Any], wants: list[Want]) -> None:
    """What the family wrote that they have ("brug fløden") is not bought: the same
    question as which dish uses it (``wishes.is_food``), so piskefløde is their cream."""
    words = [word for want in wants if want.kind == "use" for word in want.words]
    for line in plan["shopping"]:
        if line.get("must_have") or line.get("added"):
            continue
        if any(is_food(word, str(line["name"])) for word in words):
            line.update(skipped=True, have=True, reviewed=True, note="I har skrevet, at I har det")


def _keep_family(plan: dict[str, Any], base: dict[str, Any]) -> None:
    """An update keeps the days the family wrote themselves, the skipped days that can be
    taken back, and what they put on the list."""
    written = [copy.deepcopy(d) for d in base["days"] if d.get("type") == TEXT_TYPE]
    dates = {d["date"] for d in written}
    plan["days"] = sorted(
        [*(d for d in plan["days"] if d["date"] not in dates), *written],
        key=lambda d: str(d["date"]),
    )
    plan["skipped"] = [d for d in plan["skipped"] if d not in dates]
    aside = base.get("skipped_days") or {}
    plan["skipped_days"] = {k: v for k, v in aside.items() if k in plan["skipped"]}
    plan["shopping"] += [line for line in base["shopping"] if line.get("added")]


def _keep_changes(
    plan: dict[str, Any], seen: dict[str, Any], now: dict[str, Any]
) -> tuple[list[str], bool]:
    """What the family changed on the plan while the update was made (another phone):
    those days, and what they added or deleted, are kept. Returns (the days changed,
    whether anything was)."""
    then_days = {d["date"]: d for d in seen.get("days") or []}
    now_days = {d["date"]: d for d in now.get("days") or []}
    then_skip, now_skip = set(seen.get("skipped") or []), set(now.get("skipped") or [])
    changed = sorted(
        when
        for when in {*then_days, *now_days, *then_skip, *now_skip}
        if then_days.get(when) != now_days.get(when) or (when in then_skip) != (when in now_skip)
    )
    if changed:
        days = {d["date"]: d for d in plan["days"]}
        for when in changed:
            days.pop(when, None)
            if when in now_days:
                days[when] = copy.deepcopy(now_days[when])
        plan["days"] = [days[when] for when in sorted(days)]
        skipped = [d for d in plan.get("skipped") or [] if d not in changed]
        plan["skipped"] = sorted([*skipped, *(d for d in changed if d in now_skip)])
        aside = now.get("skipped_days") or {}
        plan["skipped_days"] = {
            **{k: v for k, v in (plan.get("skipped_days") or {}).items() if k not in changed},
            **{k: v for k, v in aside.items() if k in changed and k in now_skip},
        }
    then_added = {x.get("id") for x in seen.get("shopping") or [] if x.get("added")}
    now_added = {x.get("id"): x for x in now.get("shopping") or [] if x.get("added")}
    gone = then_added - set(now_added)
    have = {x.get("id") for x in plan["shopping"]}
    plan["shopping"] = [
        *(x for x in plan["shopping"] if not (x.get("added") and x.get("id") in gone)),
        *(copy.deepcopy(x) for key, x in now_added.items() if key not in then_added | have),
    ]
    return changed, bool(changed or gone or set(now_added) - then_added - have)


async def _async_store(planner: MealPlanner, frame: Frame, plan: dict[str, Any]) -> None:
    """Keep the plan, in the old one's place when it is an update."""
    store, base = planner.store, frame.base
    mark_planned(store, plan)
    if base is not None:
        # Unless it was sent meanwhile (from another phone): then everything would be
        # bought twice.
        async with planner._send_lock:
            now = store.get_plan(base["id"])
            if now is None:
                raise _invalid("plan_not_found")  # deleted from the other phone meanwhile
            if is_sent(now):
                raise _invalid("plan_already_sent")
            days, touched = _keep_changes(plan, frame.seen or base, now)
            if touched:
                await needs.async_sync(planner, plan, new_days=days)
                plan["total"] = plan_total(plan["shopping"])
            plan["updated_from"] = base["id"]
            await store.async_add_plan(plan, instead_of=base["id"])
    else:
        await store.async_add_plan(plan)
    planner._schedule_refreshes(plan)
    await planner.async_mealie_sync(plan)
    if frame.note and store.note.strip() == frame.note:
        # The wishes are for this plan only (unless changed meanwhile).
        await store.async_set_note("")
    planner._notify()
