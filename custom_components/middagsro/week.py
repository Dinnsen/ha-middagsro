"""The week's dinners: what each recipe is, and which goes on which day.

Only rules and arithmetic, so the same week always comes out of the same recipes and
answers: no AI, no shop and no Home Assistant in here. The AI's choice of dishes is one
wish among the family's (``Answer``); where it breaks a rule, or there is none, the
recipes decide. ``solve`` fills every day it can with the best dish that fits:

- never: the same dish twice, or what was left out before (allergies, dislikes, the dishes
  of the last weeks: candidates.py);
- the family's own words first: the dish they asked for on a day, favourites that are due,
  vegetarian days, minutes on weekdays;
- then variety: the same meat at most twice a week, not two of a kind in a row, and the
  main item on offer in at least half of the dinners when the avis has it;
- then money (whole packages, and what is left of one is used again), things to use
  first, the season, and a little chance so two weeks aren't alike.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date
from functools import lru_cache
from itertools import combinations, pairwise
import math
import re
from typing import Any
import zlib

from .amounts import parse_amount, to_base
from .dishes import same_dish
from .ingredients import spec_for
from .linking import kind_of
from .safety import has_food
from .taste import flavour, reheats, starch, starches, takes_long
from .wishes import QUICK, Want, fit, fits_want, named_dish, read_note
from .words import _tokens

# ------------------------------------------------------------------ what a recipe is

_POULTRY = re.compile(r"kylling|kalkun|høne|hønse|unghane|poussin")
_DUCK = re.compile(r"\band(?:e(?!t)\w*)?\b|\bgås|gåse|fasan|vildt|dådyr|krondyr")
_CATTLE = re.compile(r"kvæg")
_LAMB = re.compile(r"\blam(?:me\w*)?\b")
_MEAT = re.compile(r"kødboller|kebab|\bkød\b|\bfars\b|hakkekød")
# Meat and fish as a taste, not the dinner's main item.
_FLAVOUR = re.compile(
    r"bouillon|fond\b|sauce|sovs|krydderi|dressing|suppe\b|terning|ansjos|karrypasta|curry ?paste|postej"
)
_SMALL_MEAT = re.compile(r"bacon|pancetta|chorizo|pepperoni|salami|skinke|prosciutto|serrano")
_VEG_MAIN = re.compile(
    r"bønne|kikært|linse|tofu|falafel|æg\b|ost\b|feta|mozzarella|halloumi|parmesan|mascarpone|ricotta"
    r"|quorn|tempeh|svamp|champignon|spinat|squash|aubergine|græskar|hokkaido|blomkål|broccoli|jordskok"
)
# Always there and nearly always on offer: never what makes a dinner one "on offer".
_EVERYDAY = re.compile(
    r"\bæg\b|kartof|rødkål|\bløg\b|hvidløg|gulerød|gulerod|\bris\b|\bpasta\b|persille|citron"
)

# The kind of dish, by its name; the first that fits.
_FORMS: tuple[tuple[str, re.Pattern[str]], ...] = tuple(
    (form, re.compile(words))
    for form, words in (
        ("suppe", r"suppe|ramen|\bpho\b|minestrone"),
        ("pizza", r"pizza|calzone"),
        ("brød", r"tortilla|wrap|taco|burrito|fajita|quesadilla|\bpita|fladbrød|sandwich|burger(?!ryg)|hotdog|toast|baguette"),
        ("pasta", r"pasta|spaghetti|lasagne|penne|fettuccine|tagliatelle|gnocchi|ravioli|carbonara|bolognese|makaroni|kødsovs|cannelloni"),
        ("wok", r"nudel|nudler|wok|stegte ris|pad thai"),
        ("ris", r"risotto|paella|biryani"),
        ("gryde", r"gryde(?!steg)|gullasch|gulasch|goulash|karry|curry|chili con|chili sin|stroganoff|ragout|korma|masala|stuvning|bourguignon"),
        ("æg", r"tærte|æggekage|omelet|pandekage|quiche|frittata"),
        ("fars", r"frikadelle|krebinet|karbonade|hakkebøf|hakkebøffer|boller|medister|pølse|forloren hare|farsbrød|deller"),
        ("steg", r"steg\b|stegt flæsk|hel kylling|mørbrad|kotelet|entrecote|bryst|hamburgerryg|flæsk|culotte|schnitzel|hel and"),
        ("salat", r"salat\b|\bbowl\b"),
    )
)  # fmt: skip

# No dinner: baking, sweets, snacks, spreads.
_SNACK = re.compile(
    r"muffin|\bbars?\b|snack|kage\b(?<!kartoffelkage)(?<!æggekage)(?<!fiskekage)|småkage|cookie|smoothie|dessert"
    r"|granola|\bgrød\b|hummus$|^hummus(?! med)|\bdip\b|dressing$|pesto$|marmelade|knækbrød|snitte|fritadelle"
    r"|is$(?<!ris)|chutney|relish$|gløgg|kringle|boller$(?<!kødboller)(?<!fiskeboller)"
)
# A side on its own, when there is nothing in it to make it a dinner.
_SIDE = re.compile(
    r"^(?:r[öø]sti|råkost|coleslaw|kartoffelmos|mos\b|brød|salat|bagte?|ristede?|stegte?|sprøde?|syltede?|brunede|kogte"
    r"|grillede?|smørdampede?|hasselback|små|nye|cremet|sommer|grøn)\b",
)

MONTHS: tuple[tuple[re.Pattern[str], frozenset[int]], ...] = (
    (re.compile(r"\bjule|jul\b|risalamande|brunede kartofler|brune kartofler"), frozenset({11, 12})),
    (re.compile(r"\bande(?:steg|bryststeg)|hel and\b|\bgås|mortens"), frozenset({11, 12, 1})),
    (re.compile(r"grønlangkål|grønkål|hvidkålsgryde|gule ærter|jordskok|rodfrugt"), frozenset({9, 10, 11, 12, 1, 2, 3, 4})),
    (re.compile(r"koldskål|grill|jordbær|sommer|kold suppe|gazpacho|nye kartofler"), frozenset({5, 6, 7, 8, 9})),
    (re.compile(r"friske? asparges|påske"), frozenset({3, 4, 5, 6})),
)  # fmt: skip

# What keeps, and is as good the day after; and what isn't.
_GOOD_LEFTOVERS = frozenset({"gryde", "suppe", "pasta", "fars", "ris"})
_POOR_LEFTOVERS = frozenset({"brød", "salat", "wok"})
_ABROAD = re.compile(
    r"thai|kokos|curry|karry|korea|mexi|taco|tortilla|indisk|masala|gyoza|nudler|ramen|peanut|libanes|tzatziki"
    r"|hoisin|teriyaki|marokk|græsk|fladbrød|risotto|gnocchi|chorizo|harissa"
)


def protein_of(text: str) -> str | None:
    """The meat or fish an ingredient (or a dish's name) is: "gris", "okse", "kylling" ..."""
    low = text.lower()
    if _FLAVOUR.search(low):
        return None
    if re.search(r"vegan|veget|plante|kødfri", low):
        return None
    for name, words in (("kylling", _POULTRY), ("and", _DUCK), ("lam", _LAMB), ("okse", _CATTLE)):
        if words.search(low):
            return name
    for name, rules in (
        ("skaldyr", ("shellfish", "molluscs")),
        ("fisk", ("fish",)),
        ("gris", ("pork",)),
        ("okse", ("beef",)),
    ):
        if any(has_food(low, rule) for rule in rules):
            return name
    return "kød" if _MEAT.search(low) else None


def _grams(ingredient: dict[str, Any]) -> float:
    """About what an ingredient weighs, to find the biggest one."""
    parsed = parse_amount(str(ingredient.get("amount") or ""))
    base = to_base(parsed[0], parsed[1] or "stk") if parsed else None
    if base is None:
        return 100.0
    if base[0] in ("g", "ml"):
        return base[1]
    return base[1] * (
        float(spec_for(str(ingredient["name"])).piece_g or 150) if base[0] == "stk" else 350.0
    )


@dataclass(frozen=True, slots=True)
class Traits:
    """What kind of dinner a recipe is."""

    main: str | None  # the ingredient it is built on, as the recipe writes it
    protein: str | None  # "gris", "okse", "kylling", "fisk" ...; None without meat and fish
    form: str | None  # "suppe", "pasta", "gryde" ...
    vegetarian: bool
    dinner: bool


def _in_title(item: str, title: str) -> bool:
    return any(len(w) > 3 and w[:5] in title for w in _tokens(item))


def traits(name: str, ingredients: Iterable[dict[str, Any]]) -> Traits:
    """What kind of dinner it is, by its name and ingredients."""
    items = [(str(i.get("name") or ""), str(i.get("amount") or "")) for i in ingredients]
    return _traits(name, tuple(items))


@lru_cache(maxsize=4096)
def _traits(name: str, items: tuple[tuple[str, str], ...]) -> Traits:
    low = " ".join(name.lower().split())
    head = re.split(r"\bmed\b|,", low)[0].strip()
    titled = protein_of(re.split(r"\b(?:med|og)\b", low)[0]) or protein_of(low)
    best: tuple[float, str, str] | None = None
    veg: tuple[float, str] | None = None
    animal = False
    for item, amount in items:
        text = item.lower()
        if has_food(text, "meat") or has_food(text, "fish") or has_food(text, "shellfish"):
            animal = True
        weight = _grams({"name": item, "amount": amount})
        if protein := protein_of(item):
            if _SMALL_MEAT.search(text):
                weight *= 0.2
            if protein == titled:
                weight *= 3
            if _in_title(text, low):
                weight *= 3
            if best is None or weight > best[0]:
                best = (weight, item, protein)
        elif _VEG_MAIN.search(text) and not _FLAVOUR.search(text):
            if _in_title(text, low):
                weight = weight * 3 + 500
            if veg is None or weight > veg[0]:
                veg = (weight, item)
    form = next((kind for kind, words in _FORMS if words.search(low)), None)
    if form is None and any(
        re.search(r"pasta\b|spaghetti|penne", i.lower()) and not _FLAVOUR.search(i.lower())
        for i, _ in items
    ):
        form = "pasta"
    protein = best[2] if best else (titled if not items else None)
    filling = protein or veg or form in ("suppe", "pizza", "pasta", "wok", "ris", "gryde", "æg")
    side = (
        bool(_SIDE.search(low))
        and protein is None
        and form not in ("suppe", "pizza", "pasta", "wok", "ris", "gryde", "æg")
    )
    return Traits(
        main=best[1] if best else veg[1] if veg else None,
        protein=protein,
        form=form,
        vegetarian=not animal and protein is None,
        dinner=bool(filling) and not side and not _SNACK.search(head),
    )


def everyday(name: str) -> bool:
    """Eggs, potatoes, onions: on offer most weeks, and never why a dinner is chosen."""
    return bool(_EVERYDAY.search(name.lower()))


def in_season(name: str, day: date) -> bool:
    """Is it the time of year for a dish ("flæskesteg" always, "julemedister" in december)?"""
    low = name.lower()
    return all(day.month in months for words, months in MONTHS if words.search(low))


_MINUTES = re.compile(r"(?:(\d+)\s*[-–]\s*)?(\d+)\s*(min|tim)")
_WAITS = re.compile(
    r"\bov\w*|bag(?:es|e|t)?\b|simr|hvile?r?|køl|marin|hæv|træk|kog(?:es|e)?\b|braiser|langtid",
    re.IGNORECASE,
)
PREPARE = 15  # minutes to chop and get going, when a recipe only says how long the pot takes
LONG_MINUTES = 70  # longer than this is for the weekend, or a day the family asks for it


def minutes_of(recipe: dict[str, Any]) -> tuple[int, int]:
    """(active, total) minutes of a recipe: as it says, else counted from its steps ("bag i
    40 minutter"); (0, 0) when it says nothing."""
    total = int(recipe.get("total_minutes") or 0)
    active = int(recipe.get("active_minutes") or 0)
    waits = work = 0
    for step in recipe.get("steps") or []:
        text = str(step.get("text") if isinstance(step, dict) else step)
        here = 0
        for low, high, unit in _MINUTES.findall(text.lower()):
            here = max(here, int(high or low) * (60 if unit == "tim" else 1))
        here = min(here or (int(step.get("minutes") or 0) if isinstance(step, dict) else 0), 1440)
        if _WAITS.search(text) and here > 10:
            waits += here
        else:
            work += here
    if not total:
        total = waits + work + PREPARE if waits or work else 0
    if not active:
        active = min(total, max(PREPARE, work)) if total else 0
    return min(active, total or active), max(total, active)


# ------------------------------------------------------------------ the week


@dataclass(slots=True, eq=False)
class Dish:
    """A recipe that may go on the week's plan."""

    id: str  # what the AI answers with
    name: str
    recipe: dict[str, Any]  # in the collection's shape
    source: str = "collection"  # collection, rema, web, mealie, plan (a day it was on) or ai
    main: str | None = None
    protein: str | None = None
    form: str | None = None
    vegetarian: bool = False
    active: int = 0
    total: int = 0
    on_offer: list[str] = field(default_factory=list)
    main_offer: bool = False
    offer_from: date | None = None  # the main item's offer starts this day (thursday)
    per_person: float | None = None
    # What it buys: (the thing, how much of a package, what a package costs).
    basket: list[tuple[str, float, float]] = field(default_factory=list)
    favorite_id: str | None = None
    due: bool = False
    liked: bool = False
    planned: str | None = None  # when it was last on a plan
    unlinked: int = 0  # items to buy without a known product
    uses: list[str | None] = field(default_factory=list)  # things at home: their last day
    thing: str | None = None  # what the main item is ("hakket oksekød")
    again: int | None = None  # how many dishes ago it was on the table, when that is too few
    risky: int = 0  # items an allergy needs a free-from version of
    starch: str | None = None  # what fills most: "kartofler", "ris", "pasta" ...
    starches: frozenset[str] = frozenset()  # all that fills: naan and rice
    flavour: str | None = None  # what it tastes of: "kokos og karry", "tomat" ...
    reheats: bool = False  # as good the day after
    slow: bool = False  # takes the afternoon, whatever its recipe says

    def __post_init__(self) -> None:
        items = self.recipe.get("ingredients") or []
        kind = traits(self.name, items)
        self.main, self.protein, self.form = kind.main, kind.protein, kind.form
        self.vegetarian = kind.protein is None and (
            kind.vegetarian or self.recipe.get("type") == "vegetar"
        )
        self.thing = kind_of(kind.main) if kind.main else None
        self.active, self.total = minutes_of(self.recipe)
        names = [str(i.get("name") or "") for i in items]
        self.starch = starch(self.name, names)
        self.starches = frozenset(starches(self.name, names))
        self.flavour = flavour(self.name, names)
        self.reheats = reheats(self.name, self.form, self.protein)
        self.slow = takes_long(self.name)

    @property
    def minutes(self) -> int:
        """From start to table, as far as it can be told: a roast is long whatever its
        page says."""
        return max(self.total, 100 if self.slow else 0)

    @property
    def fish(self) -> bool:
        return self.protein in ("fisk", "skaldyr")

    def offer_on(self, day: date) -> bool:
        """Is its main item on offer for a dinner on this day?"""
        return self.main_offer and (self.offer_from is None or self.offer_from <= day)


@dataclass(slots=True)
class Slot:
    """A day with a dinner to make."""

    day: date
    dish: Dish | None = None  # the family's own choice: never changed
    veg: bool = False
    keeps: bool = False  # a double portion: the day after eats the rest
    weekday_limit: int = 0  # active minutes; 0 = no limit


@dataclass(slots=True)
class Answer:
    """What the AI chose, as far as it can be used."""

    picks: dict[date, str] = field(default_factory=dict)  # day -> dish id
    rests: set[date] = field(default_factory=set)
    new: dict[date, str] = field(default_factory=dict)  # day -> a dish no recipe covers
    why: dict[date, str] = field(default_factory=dict)
    ideas: list[str] = field(default_factory=list)
    broken: set[int] = field(default_factory=set)  # standing rules it could not keep
    summary: str = ""


@dataclass(slots=True)
class Week:
    """The days to fill, and the rules they are filled by."""

    slots: list[Slot]
    min_veg: int = 0
    max_veg: int = 14
    budget: float = 0  # for the dinners' own items; 0 = none
    wants: list[Want] = field(default_factory=list)
    surprise: bool = False
    update: bool = False  # the family's own plan put right: only what must change does
    seed: str = ""
    rests: dict[date, date] = field(default_factory=dict)  # leftover day -> the day it is from
    # The dinners of the days before the plan: (day, what filled, flavour), for a week that
    # doesn't begin with a third day of potatoes.
    before: list[tuple[date, tuple[str, ...], str | None]] = field(default_factory=list)
    fish: bool = True  # the family eats fish: a week without any is a dull one


@lru_cache(maxsize=65536)
def _same(one: str, other: str) -> bool:
    return same_dish(one, other)


def _chance(seed: str, name: str) -> float:
    """The same number every time for the same week and dish (0 to 1)."""
    return (zlib.crc32(f"{seed}|{name}".encode()) % 1000) / 1000


def packages_cost(dishes: Iterable[Dish]) -> float:
    """What dinners cost together in whole packages: half a cream for one is the other
    half for the next."""
    need: dict[str, list[float]] = {}
    for dish in dishes:
        for thing, share, price in dish.basket:
            have = need.setdefault(thing, [0.0, price])
            have[0] += share
    return sum(max(1, math.ceil(share - 0.05)) * price for share, price in need.values())


class Solver:
    """Finds the best dinners for a week's open days."""

    # What breaking a rule costs: always more than any price or taste.
    REPEAT, OPEN, WISH, FAVORITE, RULE, VARIETY, OFFER = 60000, 20000, 6000, 3000, 3000, 2200, 1500
    # A dish from the last weeks: instead of no dinner, or of yet a vegetarian day too many.
    AGAIN = 8500
    # Taste: over 75 minutes on a weekday nobody asked for, a week without fish, a third
    # (second) day of the same starch, the same flavour the day after, and a dish that is
    # poor the day after on the day before leftovers.
    LONG, NO_FISH, STARCH3, STARCH2, FLAVOUR, NO_REHEAT = 9000, 2600, 2400, 260, 330, 3000
    CHANCE = 110

    def __init__(self, week: Week, dishes: list[Dish], answer: Answer | None = None) -> None:
        self.week = week
        self.answer = answer or Answer()
        self.slots = week.slots
        self.dishes = dishes
        self.by_id = {dish.id: dish for dish in dishes}
        self.offers_needed = math.ceil(len(week.slots) / 2)
        cooked = [*dishes, *(s.dish for s in week.slots if s.dish)]
        meats = {d.protein for d in cooked if d.protein}
        per_week = min(7, len(week.slots))
        meaty = max(0, per_week - week.max_veg)
        # Twice a week; more only when the family eats so few kinds that it must be.
        self.cap = max(2, math.ceil(meaty / max(1, len(meats))))
        if week.update:
            # The family's own plan put right: taste is no reason to change their dinners.
            self.VARIETY = self.OFFER = 100
            self.LONG = self.NO_FISH = self.STARCH3 = self.NO_REHEAT = 100
        self._static: dict[tuple[int, int], float] = {}
        self._fits: dict[tuple[int, int], float] = {}
        first = self.slots[0].day if self.slots else date.min
        self.block = [(slot.day - first).days // 7 for slot in self.slots]
        # Every day eaten, in order: the slot cooked for it (a leftover day eats its source's).
        place = {slot.day: i for i, slot in enumerate(self.slots)}
        eaten = sorted({*place, *(d for d, s in week.rests.items() if s in place)})
        self.order = [
            (day, place.get(day, place.get(week.rests.get(day, day), -1))) for day in eaten
        ]
        self.fish_weeks = (
            week.fish
            and any(d.fish for d in dishes)
            and not any(w.kind == "not" and w.day is None and "fisk" in w.words for w in week.wants)
        )
        self.cheap = any(w.kind == "cheap" for w in week.wants)
        self.dish_wants = [w for w in week.wants if w.kind == "dish" and w.day is None]
        self.use_wants = [w for w in week.wants if w.kind == "use"]
        self.most_wants = [w for w in week.wants if w.kind == "most"]

    def fits(self, want: Want, dish: Dish) -> float:
        """How well a dish is a wish (cached: it is asked again and again)."""
        key = (id(want), id(dish))
        if key not in self._fits:
            self._fits[key] = fit(dish, want)
        return self._fits[key]

    def static(self, index: int, dish: Dish) -> float:
        """What a dish is worth on a day, whatever the other days are."""
        key = (index, id(dish))
        if key not in self._static:
            self._static[key] = self._worth(self.slots[index], index, dish)
        return self._static[key]

    def long_cost(self, day: date, dish: Dish) -> float:
        """Over 75 minutes on a weekday: only when the family asked for that dish or for
        time on that day; some when they asked for time without a day."""
        # 70, not 75: what a page says is the least it takes, and a weekday has no hour more.
        if day.weekday() > 4 or dish.minutes <= LONG_MINUTES:
            return 0
        cost: float = self.LONG
        for want in self.week.wants:
            if want.kind == "slow" and want.on(day):
                cost = min(cost, 0 if want.day == day else self.LONG / 3)
            elif (
                want.kind == "dish"
                and want.day == day
                and named_dish(want)
                and any(word in dish.name.lower() for word in want.words)
                and self.fits(want, dish) == 1
            ):
                # "Lasagne onsdag" is theirs, whatever it takes; "kylling torsdag" or "bøf
                # fredag" asks for no afternoon in the kitchen (an entrecote with baked potatoes).
                cost = 0
        return cost

    def _worth(self, slot: Slot, index: int, dish: Dish) -> float:
        week, day = self.week, slot.day
        score = self.CHANCE * _chance(week.seed, dish.name)
        if slot.veg and not dish.vegetarian:
            score -= self.RULE * 2
        if slot.weekday_limit:
            if dish.active > slot.weekday_limit:
                score -= self.RULE
            if not dish.total:
                score -= 10
        score -= self.long_cost(day, dish)
        for want in week.wants:
            if not want.on(day):
                continue
            if want.kind == "not" and self.fits(want, dish):
                score -= self.WISH
            elif want.kind == "dish" and want.day == day:
                hit = self.fits(want, dish)
                score += self.WISH * hit if hit else -self.WISH / 2
            elif want.kind == "quick" and (dish.minutes or 40) > (want.number or QUICK):
                score -= self.WISH if want.day == day else self.WISH / 4
            elif want.kind == "new" and (dish.planned or dish.source == "plan"):
                score -= self.WISH / 2 if want.day == day else 400
        if self.answer.picks.get(day) == dish.id:
            score += 500
        elif dish.id in self.answer.picks.values():
            score += 250
        if dish.offer_on(day):
            score += 80
        score += 8 * min(3, len(dish.on_offer))
        if dish.per_person is not None:
            score -= (4.5 if self.cheap else 1.5) * min(dish.per_person, 100)
        if dish.liked and not week.surprise:
            score += 50
        if dish.planned:
            score -= 200 if week.surprise else 25
        if week.surprise and _ABROAD.search(dish.name.lower()):
            score += 80
        score -= 30 * dish.unlinked + 150 * dish.risky
        if dish.again is not None:
            score -= self.AGAIN - 50 * dish.again  # the one longest ago, then
        if not in_season(dish.name, day):
            score -= 600
        for last in dish.uses:  # at home already; before its last day
            score += 150 if not last or day.isoformat() <= last else -50
            if last and day.isoformat() <= last:
                score += max(0, 60 - 12 * index)
        if dish.fish:
            score -= 15 * index  # fresh fish first
        if slot.keeps:
            if not dish.reheats or dish.form in _POOR_LEFTOVERS:
                score -= self.NO_REHEAT  # more than the AI's word for it
            elif dish.form in _GOOD_LEFTOVERS:
                score += 40
        return score

    def taste(self, chosen: list[Dish | None]) -> float:
        """What the week as a whole costs in taste: the same starch day after day, the
        same flavour twice in a row, and weeks without fish."""
        cost = 0.0
        last_day: date | None = None
        shared: frozenset[str] = frozenset()  # what filled every day of the run so far
        last_flavour: str | None = None
        last_index = -2
        run = 0
        for day, starchy, flavoured in self.week.before:
            mine = frozenset(starchy)
            follows = last_day is not None and (day - last_day).days == 1
            run, shared = (
                (run + 1, mine & shared) if follows and mine & shared else (int(bool(mine)), mine)
            )
            last_day, last_flavour = day, flavoured
        for day, index in self.order:
            dish = chosen[index] if index >= 0 else None
            follows = last_day is not None and (day - last_day).days == 1
            if dish is None:
                last_day, shared, last_flavour, run, last_index = day, frozenset(), None, 0, -2
                continue
            if follows and dish.starches & shared:
                run, shared = run + 1, dish.starches & shared
                # The day after, the same dish again is no new potatoes; a third day is.
                if run >= 3:
                    cost += self.STARCH3
                elif index != last_index:
                    cost += self.STARCH2
            else:
                run, shared = int(bool(dish.starches)), dish.starches
            if follows and index != last_index and dish.flavour and dish.flavour == last_flavour:
                cost += self.FLAVOUR
            last_day, last_flavour, last_index = day, dish.flavour, index
        if self.fish_weeks:
            weeks: dict[int, bool] = {}
            for block, dish in zip(self.block, chosen, strict=True):
                weeks[block] = weeks.get(block, False) or bool(dish is not None and dish.fish)
            cost += self.NO_FISH * sum(
                not has for block, has in weeks.items() if self.block.count(block) >= 3
            )
        return cost

    def value(self, chosen: list[Dish | None]) -> float:
        """How good a whole week is."""
        score = 0.0
        offers = 0
        for index, dish in enumerate(chosen):
            if dish is None:
                score -= self.OPEN
                continue
            slot = self.slots[index]
            own = slot.dish is not None
            if not own:
                score += self.static(index, dish)
            for other in chosen[:index]:
                if other is not None and (other is dish or _same(dish.name, other.name)):
                    score -= self.REPEAT
            offers += dish.offer_on(slot.day)
            if any(o is not None and o.main and o.thing == dish.thing for o in chosen[:index]):
                score -= 300  # minced beef again, though another dish
            if dish.due:
                score += self.FAVORITE
        same, veg = self.breaks(chosen)
        score -= self.VARIETY * same + self.RULE * veg
        score += self.OFFER * min(offers, self.offers_needed)
        score -= self.taste(chosen)
        days = [slot.day for slot in self.slots]
        for want in self.dish_wants:
            hits = sorted(
                (
                    self.fits(want, d)
                    for d, day in zip(chosen, days, strict=True)
                    if d is not None and want.on(day)
                ),
                reverse=True,
            )
            times = max(1, int(want.number or 1))
            score += self.WISH * sum(hits[:times])
        for want in self.most_wants:  # "pasta højst én gang"
            many = sum(
                d is not None and want.on(day) and self.fits(want, d) >= 1
                for d, day in zip(chosen, days, strict=True)
            )
            score -= self.WISH * max(0, many - int(want.number or 1))
        for want in self.use_wants:
            score += self.FAVORITE * any(
                d is not None and want.on(day) and self.fits(want, d)
                for d, day in zip(chosen, days, strict=True)
            )
        cost = packages_cost(d for d in chosen if d is not None)
        score -= (1.2 if self.cheap else 0.4) * cost
        if self.week.budget and (over := cost - self.week.budget) > 0:
            # The family's budget comes before offers and the AI, not before their rules.
            score -= 40 * min(over, 60) + 8 * max(0.0, over - 60)
        return score

    def breaks(self, chosen: list[Dish | None]) -> tuple[int, int]:
        """How often a week has too much of the same: the same meat or kind of dish, and
        vegetarian days too few or too many (two too many are four times as bad as one)."""
        first = self.slots[0].day
        meats = Counter(
            ((slot.day - first).days // 7, dish.protein)
            for slot, dish in zip(self.slots, chosen, strict=True)
            if dish is not None and dish.protein
        )
        same = sum(max(0, n - self.cap) for n in meats.values()) + sum(
            one is not None and other is not None and bool(one.form) and one.form == other.form
            for one, other in pairwise(chosen)
        )
        veg = sum(dish is not None and dish.vegetarian for dish in chosen)
        over = max(0, veg - self.week.max_veg)
        # Two too many are four times as bad as one; after that each costs three, so an
        # open day (no dinner) is always worse than one more vegetarian dinner.
        too_many = over**2 if over <= 2 else 4 + 3 * (over - 2)
        return same, max(0, self.week.min_veg - veg) + too_many

    def solve(self) -> list[Dish | None]:
        """A dish for every day, or None where nothing may go."""
        fixed: list[Dish | None] = [slot.dish for slot in self.slots]
        todo = [i for i, dish in enumerate(fixed) if dish is None]
        if not todo or not self.dishes:
            return fixed
        pool = self._shortlist(todo)
        starts = [fixed]
        if self.answer.picks:
            asked = list(fixed)
            for i in todo:
                asked[i] = self.by_id.get(self.answer.picks.get(self.slots[i].day, ""))
            starts.append(asked)
        best: tuple[float, list[Dish | None]] | None = None
        for start in starts:
            found = self._climb(self._greedy(start, todo, pool), todo, pool)
            if best is None or found[0] > best[0] + 1e-6:
                best = found
        assert best is not None
        return best[1]

    def _shortlist(self, todo: list[int]) -> list[Dish]:
        """The dishes worth trying: the best for each day and of each kind, and all that a
        wish, a favourite or the AI points at."""
        asked = set(self.answer.picks.values())
        ranked = sorted(
            self.dishes, key=lambda d: (-max(self.static(i, d) for i in todo), d.name, d.id)
        )
        kinds: Counter[str | None] = Counter()
        keep: list[Dish] = []
        for place, dish in enumerate(ranked):
            kinds[dish.protein] += 1
            if (
                place < 60
                or kinds[dish.protein] <= 12
                or dish.id in asked
                or dish.due
                or any(w.kind in ("dish", "use") and self.fits(w, dish) for w in self.week.wants)
            ):
                keep.append(dish)
        return keep

    def _greedy(
        self, start: list[Dish | None], todo: list[int], pool: list[Dish]
    ) -> list[Dish | None]:
        chosen = list(start)
        for i in todo:
            if chosen[i] is None:
                chosen[i] = max(pool, key=lambda d: self._with(chosen, i, d))
        return chosen

    def _with(self, chosen: list[Dish | None], index: int, dish: Dish | None) -> float:
        return self.value([*chosen[:index], dish, *chosen[index + 1 :]])

    def _climb(
        self, chosen: list[Dish | None], todo: list[int], pool: list[Dish]
    ) -> tuple[float, list[Dish | None]]:
        """Better one day or one exchange at a time, until nothing gets better."""
        best = self.value(chosen)
        for _ in range(40):
            step: tuple[float, list[Dish | None]] | None = None
            for i in todo:
                for dish in (None, *pool):
                    if dish is chosen[i]:
                        continue
                    if (found := self._with(chosen, i, dish)) > (step[0] if step else best) + 1e-6:
                        step = (found, [*chosen[:i], dish, *chosen[i + 1 :]])
            for i, j in combinations(todo, 2):
                swapped = list(chosen)
                swapped[i], swapped[j] = swapped[j], swapped[i]
                if (found := self.value(swapped)) > (step[0] if step else best) + 1e-6:
                    step = (found, swapped)
            if step is None:
                break
            best, chosen = step
        return best, chosen


# ------------------------------------------------------------------ leftover days


def rest_days(
    days: list[date],
    count: int,
    *,
    fixed: set[date],
    taken: set[date],
    banned: set[int],
    asked: set[date] | None = None,
    off: set[date] | None = None,
    poor: set[date] | None = None,
) -> dict[date, date]:
    """Which days eat the day before's double portion: {leftover day: the day it is from}.

    ``fixed``: the family's own leftover days; ``taken``: days with a dish of their own
    or a wish; ``banned``: weekdays without leftovers; ``asked``: the AI's; ``off``: days
    without leftovers this week ("ingen rester fredag"); ``poor``: days whose dish is poor
    the day after (fish wished for wednesday is not heated again thursday). Never the first
    day, never two in a row, and as near ``count`` as the days allow."""
    place = {d: i for i, d in enumerate(days)}
    own = tuple(d for d in days[1:] if d in fixed)
    open_days = [
        d
        for d in days[1:]
        if d not in fixed
        and d not in taken
        and d not in (off or set())
        and d.weekday() not in banned
        and days[place[d] - 1] not in (poor or set())
    ]

    def valid(chosen: tuple[date, ...]) -> bool:
        return all(
            abs(place[a] - place[b]) > 1 for a in chosen for b in (*own, *chosen) if a is not b
        )

    def rank(chosen: tuple[date, ...]) -> tuple[float, ...]:
        every = sorted(place[d] for d in (*own, *chosen))
        gap = min((b - a for a, b in pairwise(every)), default=9)
        return (
            -len(set(chosen) & (asked or set())),
            sum(d.weekday() > 3 for d in chosen),  # friday to sunday are for cooking
            -gap,
            *every,
        )

    chosen: tuple[date, ...] = ()
    for more in range(max(0, count - len(own)), 0, -1):
        if found := [c for c in combinations(open_days, more) if valid(c)]:
            chosen = min(found, key=rank)
            break
    rests = {*own, *chosen}
    out: dict[date, date] = {}
    for day in sorted(rests):
        source = next((d for d in reversed(days[: place[day]]) if d not in rests), None)
        if source is not None:
            out[day] = source
    return out


# ------------------------------------------------------------------ the family's standing rules

_ALWAYS = re.compile(
    r"^\W*(?:vi (?:vil|skal) )?(?:altid|husk altid|der skal altid være)\s+(?P<add>.+?)\s+(?:til|sammen med|når vi får)\s+(?P<to>[\wæøå -]+?)\W*$",
    re.IGNORECASE,
)


def is_always(rule: str) -> bool:
    """Is a standing rule one of "altid broccoli til laks", kept by putting it on the dish?"""
    return bool(_ALWAYS.match(" ".join(str(rule).split())))


def is_read(rule: str, days: list[date]) -> bool:
    """Is a standing rule one that is kept without the AI?"""
    return bool(_ALWAYS.match(" ".join(str(rule).split()))) or bool(
        (wants := read_note(rule, days)) and all(w.kind != "remark" for w in wants)
    )


def rule_extras(rules: Iterable[str], name: str, recipe: dict[str, Any]) -> list[dict[str, Any]]:
    """What the family always has with a dish ("altid frisk broccoli til laks"), when the
    recipe hasn't: as ingredients for the recipe's own number of portions."""
    extras: list[dict[str, Any]] = []
    items = recipe.get("ingredients") or []
    probe = Dish("", name, recipe)
    for rule in rules:
        found = _ALWAYS.match(" ".join(str(rule).split()))
        if not found:
            continue
        to = tuple(w.words for w in read_note(found["to"], []) if w.kind == "dish")
        if not to or not any(fits_want(probe, Want("dish", "", words)) for words in to):
            continue
        for part in re.split(r",|\bog\b", found["add"]):
            extra = " ".join(part.split())
            spec = spec_for(extra)
            if not extra or spec.entry is None:
                continue
            if any(kind_of(str(i.get("name") or "")) == spec.key for i in items):
                continue
            grams = 100 * int(recipe.get("servings") or 4)
            extras.append(
                {"name": extra, "amount": f"{grams} g" if spec.piece_g else "1 pk", "rule": True}
            )
    return extras
