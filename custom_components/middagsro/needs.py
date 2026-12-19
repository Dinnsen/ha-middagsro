"""The shopping list is what the days' dinners need: one place that keeps it so.

A day's ingredients say what the dinner needs, for the household and for every day that
eats of it. After any change to a plan, ``async_sync`` makes its list again from that:

    needs of every cooked day
    - what is in the pantry (a plan made with "brug det, vi har")
    - what is sent, ticked off or bought: it is counted, not changed
    - what the family said themselves (a number they set, "Har det", a line they deleted):
      it stands for the dinners it was said about
    = one open line for each thing, as much as is missing

A line knows which ingredients it is for (``line["for"]``: [date, number in the day's
ingredients], -1 when a dish only names it), never by loose words: what an ingredient is
comes from the catalogue's key, and two names that say two different things are two lines
(løg and purløg, fresh tomatoes and a tin, red and green pesto). The AI's amount counts
only for a line whose dinners have no amount that can be read. What can't be counted is
marked for the family's check.

Nothing here knows how a plan is changed: a command changes the days (or a line) and
calls ``async_sync``.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable
import copy
from dataclasses import dataclass, field
from datetime import date
from functools import lru_cache
import logging
import math
import re
from typing import TYPE_CHECKING, Any
import uuid

from homeassistant.exceptions import HomeAssistantError
from homeassistant.util import dt as dt_util

from .amounts import (
    SPOON,
    USUAL,
    base_need,
    measure,
    package_size,
    packages_of,
    portion,
    share,
    to_base,
    weigh,
)
from .api import Offer, RemaError
from .dishes import extra_eaters, food_conflicts, household_portions, is_cooked
from .gate import said
from .ingredients import FISH, HERB, MEAT, POULTRY, VEG, Spec, spec_for, variety_conflict
from .inventory import allocate_dishes, ingredient_key
from .linking import kind_of
from .matching import distinguishing_words, line_spec, named_apart, plan_total
from .recipes import scale_amount, split_ingredient
from .safety import diet_words, free_name, free_words
from .storage import ensure_line_ids
from .words import _tokens, _uses_item, ingredient_name, is_tap_water, pantry_words

if TYPE_CHECKING:
    from .mealplan import MealPlanner
    from .storage import RemaPlanStore

_LOGGER = logging.getLogger(__name__)

NAMED = -1  # in ``for``: the dish names the thing, but no ingredient of it says how much
TOP_UP = "Ud over det, I allerede har på listen"
LESS = "Sat ned på listen: retterne bruger mindre nu"
_UNSURE = "Mængden kan ikke regnes om til pakker – tjek antallet"
_MAX_HOLDS = 500
_COUNTED = re.compile(r"\d+ ret(?:ter)?\b")  # a summary that counts the week (not an AI's words)
_OWN = ("must_have", "added", "pantry", "chain_only", "at_home")  # not from a dinner: never touched


# ------------------------------------------------------------------ what is the same thing

_spec = lru_cache(maxsize=4096)(spec_for)
_PERCENT = re.compile(r"(\d+(?:[.,]\d+)?)(?:\s*-\s*(\d+(?:[.,]\d+)?))?\s*%")
# Things with one key that are not each other when only one of them says which it is.
_ALWAYS_APART = {"brød", "boller", "skinke", "salat", "baguette"}
_SAME_PREFIX = {"fuldkorns", "øko", "mini", "baby", "frilands", "skrabe", "dansk"}


def _fat(name: str) -> tuple[float, float] | None:
    if (found := _PERCENT.search(name)) is None:
        return None
    low = float(found[1].replace(",", "."))
    return low, float((found[2] or found[1]).replace(",", "."))


def _prefix(name: str, spec: Spec) -> set[str]:
    """What the thing's own word starts with: "serrano" in "serranoskinke"."""
    heads = {t for text in (spec.key, *(spec.entry.aliases if spec.entry else ())) for t in _tokens(text)}  # fmt: skip
    heads = {h for h in _tokens(spec.key) if len(h) > 2} or heads
    found = set()
    for word in _tokens(name):
        for head in heads:
            if word.endswith(head) and len(word) > len(head) + 1:
                found.add(word[: -len(head)].rstrip("e"))
    return found - _SAME_PREFIX


@lru_cache(maxsize=8192)
def apart(one: str, other: str) -> bool:
    """Do two names of the same kind of thing say they are bought separately?"""
    a, b = _spec(one), _spec(other)
    if ingredient_name(one).lower() == ingredient_name(other).lower():
        return False
    fats = _fat(one), _fat(other)
    first, second = _prefix(one, a), _prefix(other, b)
    return bool(
        named_apart(one, other)
        or variety_conflict(one, other)
        or variety_conflict(other, one)
        # 38 % is not 18 %, glutenfri not the ordinary, frozen broccoli no head of it.
        or (fats[0] and fats[1] and (fats[0][1] < fats[1][0] or fats[1][1] < fats[0][0]))
        or set(diet_words(one)) != set(diet_words(other))
        or ("any" not in (a.form, b.form) and a.form != b.form)
        or ("kolbe" in one.lower()) != ("kolbe" in other.lower())
        or (first != second if a.key in _ALWAYS_APART else first and second and not first & second)
    )


def in_pantry(name: str, pantry: Iterable[str]) -> bool:
    """Does the family always have it? "Olie" is the rapsolie, but "peber" no rød peber and
    "løg" no purløg."""
    for item in pantry:
        if not _uses_item(item, name):
            continue
        a, b = _spec(item), _spec(name)
        other = a.entry and b.entry and a.key != b.key
        if other and (not a.kinds & b.kinds or a.kinds & {VEG, HERB}):
            continue
        return True
    return False


# ------------------------------------------------------------------ leftovers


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


def _written(day: dict[str, Any]) -> list[str]:
    return [str(i.get("amount") or "") for i in day.get("ingredients") or []]


def dinners(day: dict[str, Any]) -> float:
    """How many of the household's dinners a day's amounts are for: one, one more for each
    day of leftovers, and what the guests eat.

    Kept on the day with the amounts it is about; a recipe written since is for two
    when the day makes leftovers, as recipes are written.
    """
    known = day.get("cooked_for") or {}
    if known.get("amounts") == _written(day):
        return float(known.get("meals") or known["dinners"])
    return 2 if day.get("makes_leftovers") else 1


def follow_leftovers(
    plan: dict[str, Any], portions: float | None = None, settings: dict[str, Any] | None = None
) -> None:
    """Every dinner is cooked for the days that eat it, and for those at the table on those
    days: its amounts follow, up and down.

    ``portions``: what the household eats now, kept with a recipe written since last time.
    A day the family said how many eat (``people``) is cooked for them, by the household as
    it is now (``settings``); another day for the household its amounts were written for."""
    eaters: dict[str, list[dict[str, Any]]] = {}
    for day in plan["days"]:
        if day.get("uses_leftovers_from") or day.get("type") == "rester":
            source = cooked_day(plan, day)["date"]
            if source != day["date"]:
                eaters.setdefault(source, []).append(day)
    for day in plan["days"]:
        if not is_cooked(day):
            continue
        known = day.get("cooked_for") or {}
        if known.get("amounts") != _written(day):
            known = {}  # written since: for the household as it is now
        base = known.get("portions") or portions
        also = [_more(eater, settings, portions, base) for eater in eaters.get(day["date"], [])]
        if day.get("extra_meal"):
            also = [*also, 0.0]  # the family asked for one meal more (a lunch)
        own = _more(day, settings, portions, base)
        want, meals = 1 + len(also), 1 + own + sum(1 + more for more in also)
        have = 2 if day.get("makes_leftovers") else 1
        day["makes_leftovers"] = want > 1
        if not known:
            known = {"dinners": have, "meals": have + own}
        then = float(known.get("meals") or known["dinners"])
        first = known.get("first") or {
            "dinners": known["dinners"],
            "meals": then,
            "amounts": _written(day),
            "servings": day.get("servings"),
        }
        was = float(first.get("meals") or first["dinners"])
        if abs(then - meals) > 0.01:
            # From the amounts as written, so nothing is rounded twice.
            factor = meals / was
            day["ingredients"] = [
                {**item, "amount": _rescaled(item, text, factor)}
                for item, text in zip(day.get("ingredients") or [], first["amounts"], strict=True)
            ]
            if day.get("recipe_id") and first["servings"]:
                day["servings"] = max(1, round(first["servings"] * factor))
        day["cooked_for"] = {
            "dinners": want,
            "meals": round(meals, 3),
            "amounts": _written(day),
        }
        if abs(was - meals) > 0.01:
            day["cooked_for"]["first"] = first
        if eats := known.get("portions") or portions:
            day["cooked_for"]["portions"] = eats


def _rescaled(item: dict[str, Any], text: str, factor: float) -> str:
    """An amount for more (or fewer) at the table: from the recipe's own amount while the
    amount is still the recipe's, so "4 stk" for 4 is 8 for 8, not 9 from a rounded 5."""
    own = item.get("from_recipe")
    if isinstance(own, list) and len(own) == 2 and scale_amount(str(own[0]), own[1]) == text:
        return scale_amount(str(own[0]), float(own[1]) * factor)
    return scale_amount(text, factor)


def _more(
    day: dict[str, Any],
    settings: dict[str, Any] | None,
    portions: float | None,
    then: float | None,
) -> float:
    """What a day eats more than one dinner as written (fewer: below 0), in such dinners:
    those the family said eat, by the household now (``portions``), against the household
    the amounts were written for (``then``)."""
    if settings is None or not day.get("people") or not portions or not then:
        return 0.0
    home = household_portions(settings)
    return (1 + extra_eaters(day, settings) / home) * portions / then - 1


# ------------------------------------------------------------------ what the dinners need


@dataclass
class _Part:
    """One ingredient of one dinner."""

    day: dict[str, Any]
    index: int
    name: str
    ingredient: dict[str, Any] | None
    amount: dict[str, float] | None  # in base units; {}: some of it; None: not known
    home: bool = False  # the family always has it
    stocked: bool = False  # all of it is in the pantry's stock
    refused: bool = False  # an AI's recipe put it in, though the family can't have it

    @property
    def dish(self) -> str:
        return str(self.day.get("dish") or "").lower()

    @property
    def ref(self) -> list[Any]:
        return [self.day["date"], self.index]


@dataclass
class _Thing:
    """Something to buy, with everything that needs it and the lines that are it."""

    parts: list[_Part] = field(default_factory=list)
    exact: int | None = None
    lines: list[dict[str, Any]] = field(default_factory=list)

    @property
    def names(self) -> list[str]:
        return list(dict.fromkeys(p.name for p in self.parts))

    def takes(self, part: _Part) -> bool:
        """Is an ingredient this thing too?"""
        mine = self.parts[0]
        if _clean(part.name) != _clean(mine.name) and _spec(part.name).key != _spec(mine.name).key:
            return False
        if any(apart(name, part.name) for name in self.names):
            return False
        return not any(_other_product(p.ingredient, part.ingredient) for p in self.parts)


def _clean(name: str) -> str:
    return ingredient_name(name).lower()


def _exact(ingredient: dict[str, Any] | None) -> int | None:
    """The product a recipe's ingredient always is, if the family said so."""
    if not ingredient or not ingredient.get("exact"):
        return None
    return (ingredient.get("product") or {}).get("id")


def _other_product(one: dict[str, Any] | None, other: dict[str, Any] | None) -> bool:
    """Are two ingredients of the same name linked to two kinds of thing (cheddar, mozzarella)?"""
    a, b = ((i or {}).get("product") or {} for i in (one, other))
    if not a.get("id") or not b.get("id") or a["id"] == b["id"]:
        return False
    first, second = _spec(str(a.get("name") or "")), _spec(str(b.get("name") or ""))
    return bool(first.entry and second.entry and first.key != second.key)


def _parts(plan: dict[str, Any], settings: dict[str, Any], fresh: Collection[str]) -> list[_Part]:
    """Every ingredient of every cooked day. ``fresh``: the days with a new dish, whose
    items the AI guessed before the recipe was there: what the recipe leaves out, goes."""
    pantry = pantry_words(str(settings.get("pantry") or ""))
    by_name = {str(line["name"]).lower(): line for line in reversed(plan["shopping"])}
    parts: list[_Part] = []
    for day in plan["days"]:
        if not is_cooked(day):
            continue
        own = bool(day.get("recipe_id") or day.get("mealie"))
        mine: list[_Part] = []
        home_words = []
        for index, item in enumerate(day.get("ingredients") or []):
            name, text = str(item.get("name") or "").strip(), str(item.get("amount") or "")
            if not text and name[:1].isdigit():  # "600 g kyllingebryst", as Mealie writes it
                split = split_ingredient(name)
                name, text = split["name"], split["amount"]
            name = said({**item, "name": name, "amount": text})  # "løg", "rødt": rødt løg
            spec = _spec(name) if name else None
            if spec is None or spec.skip or is_tap_water(name):
                continue
            product = item.get("product") or {}
            home = bool(item.get("basic")) or in_pantry(name, pantry)
            if home:
                home_words += [t.lower() for t in (name, str(product.get("name") or "")) if t]
            amount = measure(name, text, product.get("underline"))
            if not text.strip() and not home:
                # "Kartofler" with no number, beside another dish's 2 kg: a portion each.
                amount = portion(name, household_portions(settings) * dinners(day)) or amount
            mine.append(
                _Part(
                    day, index, name, item,
                    amount,
                    home=home,
                    refused=not own and bool(food_conflicts([name], settings)),
                )
            )  # fmt: skip
        if not mine or day["date"] not in fresh:
            for name in day.get("uses") or []:
                line = by_name.get(str(name).lower())
                known = line is not None and "for" in line
                if known and [day["date"], NAMED] not in (line or {})["for"] and mine:
                    continue  # it is there for an ingredient
                named = _Part(day, NAMED, str(name), None, None)
                thing = _Thing([named])
                if any(
                    thing.takes(p) or (line is not None and _is_line(line, [p.name])) for p in mine
                ) or any(text in named.name.lower() for text in home_words):
                    continue
                if _spec(named.name).skip or in_pantry(named.name, pantry):
                    continue
                mine.append(named)
        parts += mine
    return parts


def _things(parts: list[_Part]) -> list[_Thing]:
    """The ingredients, those that are one thing to buy together."""
    things: list[_Thing] = []
    # What is always exactly one product first: the others may be that too.
    for part in sorted(parts, key=lambda p: _exact(p.ingredient) is None):
        exact = _exact(part.ingredient)
        found = next(
            (t for t in things if (exact is None or t.exact == exact) and t.takes(part)), None
        )
        if found is None:
            found = _Thing(exact=exact)
            things.append(found)
        found.parts.append(part)
    place = {id(part): n for n, part in enumerate(parts)}
    for thing in things:
        thing.parts.sort(key=lambda p: place[id(p)])
    return sorted(things, key=lambda t: place[id(t.parts[0])])


# ------------------------------------------------------------------ which line is it


def _is_line(line: dict[str, Any], names: list[str]) -> bool:
    """Is a shopping line the thing these names are?"""
    own = str(line["name"])
    if any(_clean(name) == _clean(own) for name in names):
        return True
    keys = {str(line.get("key") or ""), _spec(own).key} - {""}
    return any(_spec(name).key in keys for name in names) and not any(
        apart(own, name) for name in names
    )


def _gone(line: dict[str, Any]) -> bool:
    """Has a line left the house's hands: sent, in a basket, ticked off or bought?"""
    return any(line.get(key) for key in ("sent", "bought", "done", "cart"))


def _said(line: dict[str, Any]) -> bool:
    """Did the family say how it is with a line: a number of their own, or not to buy it?"""
    return bool(line.get("packages_set") or line.get("skipped"))


def _from_dinner(line: dict[str, Any]) -> bool:
    return not any(line.get(key) for key in _OWN)


def _tie(plan: dict[str, Any], things: list[_Thing]) -> list[dict[str, Any]]:
    """Give every line to the thing it is. Returns the lines that are none of them."""
    loose = []
    for line in plan["shopping"]:
        if not _from_dinner(line):
            continue
        before = {d for d, _index in line.get("for") or []}
        found = [t for t in things if _is_line(line, t.names) and _may_be(line, t)]
        if not found:
            if not line.get("loose"):
                loose.append(line)
            continue
        line.pop("loose", None)
        name = _clean(str(line["name"]))
        best = min(
            found,
            key=lambda t: (
                t.parts[0].home,
                all(_clean(n) != name for n in t.names),
                not before & {p.day["date"] for p in t.parts},
            ),
        )
        best.lines.append(line)
    return loose


def _may_be(line: dict[str, Any], thing: _Thing) -> bool:
    """A thing that is always one product is only a line with that product, unless the
    family or the recipe itself put another on it (the shop stopped selling it)."""
    if thing.exact is None or line.get("recipe") or line.get("reviewed") or _gone(line):
        return True
    return thing.exact in (line.get("product_id"), (line.get("product") or {}).get("id"))


def day_lines(plan: dict[str, Any], day: dict[str, Any]) -> set[str]:
    """The ids of the lines a day's dinner uses."""
    lines = [line for line in plan.get("shopping") or [] if line.get("id") and _from_dinner(line)]
    tied = [line for line in lines if "for" in line]
    if tied:
        return {line["id"] for line in tied if any(d == day["date"] for d, _n in line["for"])}
    names = {str(name).lower() for name in day.get("uses") or []}
    if "uses" in day:
        return {line["id"] for line in lines if line["name"].lower() in names}
    used = [str(i["name"]) for i in day.get("ingredients") or [] if i.get("name")]
    return {line["id"] for line in lines if any(_is_line(line, [name]) for name in used)}


def line_of(plan: dict[str, Any], day: dict[str, Any], index: int) -> dict[str, Any] | None:
    """The line that buys one of a day's ingredients."""
    return next(
        (line for line in plan["shopping"] if [day["date"], index] in (line.get("for") or [])), None
    )


# ------------------------------------------------------------------ adding and subtracting


def _sum(amounts: Iterable[dict[str, float] | None]) -> dict[str, float]:
    total: dict[str, float] = {}
    for amount in amounts:
        for part, quantity in (amount or {}).items():
            total[part] = total.get(part, 0) + quantity
    return total


def _times(amount: dict[str, float], factor: float) -> dict[str, float]:
    return {part: quantity * factor for part, quantity in amount.items()}


def _compared(
    amounts: list[dict[str, float]], name: str, piece_g: int | None
) -> list[float] | None:
    """Amounts as numbers of the same kind: their own unit, or grams; None when they can't be."""
    units = {part for amount in amounts for part, quantity in amount.items() if quantity > 0}
    if len(units) <= 1:
        unit = next(iter(units), "g")
        return [amount.get(unit, 0.0) for amount in amounts]
    weighed = [weigh(amount, name, piece_g) for amount in amounts]
    return None if None in weighed else [w or 0.0 for w in weighed]


def _line_size(line: dict[str, Any]) -> str | None:
    """What one package of a line holds, as an underline ("500 GR.")."""
    if line.get("buy_at"):
        size = _chain_holds(line)
        return f"{size[1]:g} {size[0]}".replace("pack", "pk") if size else None
    item = line.get("product") or line.get("avis_item") or {}
    return item.get("underline")


def chain_size(line: dict[str, Any]) -> tuple[str, float] | None:
    """The package size another shop's heading says ("Kartofler (5 KG / SALLING)")."""
    heading = str(line.get("chain_heading") or "")
    return package_size(heading[heading.rfind("(") + 1 :].rstrip(")")) if "(" in heading else None


def _chain_holds(line: dict[str, Any]) -> tuple[str, float] | None:
    """What one of another shop's packages holds: what its heading says, else as much as the
    packages here it was put there for."""
    if size := chain_size(line):
        return size
    of = f"{line['buy_at']} {line.get('chain_heading')}"
    known = line.get("chain_holds") or {}
    if known.get("of") == of:
        return known["unit"], known["amount"]
    here = package_size((line.get("product") or line.get("avis_item") or {}).get("underline"))
    there = int(line.get("packages") or 1)
    if here:
        size = here[0], here[1] * int(line.get("home_packages") or there) / there
    elif line.get("amount") and line.get("unit") not in (None, "", "pk"):
        base = to_base(float(line["amount"]), line["unit"])
        # The family's "3" of a line that is only a name is three of what it says.
        many = 1 if line.get("packages_set") else there
        size = (base[0], base[1] / many) if base else None
    if size is None:
        return None
    line["chain_holds"] = {"of": of, "unit": size[0], "amount": size[1]}
    return size


def _holds(line: dict[str, Any], need: dict[str, float]) -> dict[str, float]:
    """What is bought with a line."""
    count = int(line.get("packages") or 1)
    # With no product and no size, what is bought in another shop is what the line says.
    told = line.get("product") or line.get("packages_set") or chain_size(line)
    if line.get("product") or line.get("avis_item") or (line.get("buy_at") and told):
        size = package_size(_line_size(line))
        if size:
            return {size[0]: size[1] * count}
        return {"stk" if set(need) == {"stk"} else "pack": count}
    amount = base_need(line)
    if set(amount) <= {"pack", USUAL}:
        return {USUAL if USUAL in need else "pack": count}
    return _times(amount, count if line.get("packages_set") else 1)


# ------------------------------------------------------------------ writing a line

_UNITS = {"g": "g", "ml": "ml", "stk": "stk", "pack": "pk"}


def _write_amount(line: dict[str, Any], need: dict[str, float], piece_g: int | None) -> None:
    """A line's amount is what is needed of it, so whoever counts its packages later
    (another product, the 02:00 prices) gets the same number."""
    line.pop("need", None)
    real = {part: q for part, q in need.items() if q > 0 and part not in (SPOON, USUAL)}
    if need.get(USUAL):
        real["pack"] = real.get("pack", 0) + need[USUAL]
    if not real:
        line["amount"], line["unit"] = 1, "pk"
        if need.get(SPOON):
            line["need"] = {SPOON: round(need[SPOON], 2)}
        return
    unit = next(u for u in ("g", "ml", "stk", "pack") if u in real)
    amount = real[unit]
    if unit in ("g", "ml"):
        amount = math.ceil(amount / 10 - 0.001) * 10 if amount > 10 else round(amount, 1)
        amount = int(amount) if float(amount).is_integer() else amount  # "5 g", not "5.0 g"
    else:
        amount = math.ceil(amount - 0.001)
    line["amount"], line["unit"] = amount, _UNITS[unit]
    if (
        len(need) > 1
        or USUAL in need
        or (unit in ("stk", "pack") and abs(amount - real[unit]) > 0.001)
    ):
        line["need"] = {part: round(quantity, 3) for part, quantity in need.items()}


def _write_packages(line: dict[str, Any], packages: int) -> None:
    """How many of a line are bought, and what that costs."""
    if line.get("buy_at"):
        if line.get("home_packages"):
            line["home_packages"] = _home_count(line)
        price = line.get("chain_price")
        if price is None and not line.get("home_packages"):
            price = (line.get("product") or {}).get("price")
    else:
        price = (line.get("product") or line.get("avis_item") or {}).get("price")
    line["packages"] = packages
    if price is not None:
        line["cost"] = round(float(price) * packages, 2)


def _home_count(line: dict[str, Any]) -> int:
    product = line.get("product") or {}
    if not product:
        return int(line["home_packages"])
    return packages_of(
        base_need(line), product.get("underline"), str(line["name"]), line_spec(line).piece_g
    )[0]


def _count(line: dict[str, Any]) -> tuple[int, bool]:
    """How many packages a line's amount is, and whether that could be counted."""
    need = base_need(line)
    if line.get("product") or line.get("avis_item") or line.get("buy_at"):
        count, sure = packages_of(
            need, _line_size(line), str(line["name"]), line_spec(line).piece_g
        )
        told = {} if sure or line.get("buy_at") else line.get("told_holds") or {}
        if need and all(told.get(unit) for unit in need):
            return max(1, math.ceil(sum(q / told[u] for u, q in need.items()) - 0.05)), True
        return count, sure
    # Only a name: "Kartofler (800 g)" once, "Hakkede tomater" three times.
    packs = need.get("pack", 0) + need.get(USUAL, 0)
    if set(need) <= {"pack", USUAL, SPOON}:
        return max(1, math.ceil(packs - 0.001)), True
    if packs:  # 300 g and two tins, of a size nobody knows
        return math.ceil(packs) + 1, False
    return 1, True


def learn_holds(store: RemaPlanStore, plan: dict[str, Any]) -> None:
    """A package nobody could count ("4 plader filodej" of a 250 g box) holds what the family
    said it was enough for: next time isn't asked."""
    for line in plan["shopping"]:
        if not (number := (line.get("product") or {}).get("id")):
            continue
        key = str(number)
        if line.get("reviewed") and line.get("count_unsure") and not line.get("buy_at"):
            each = {
                unit: round(quantity / int(line.get("packages") or 1), 3)
                for unit, quantity in base_need(line).items()
                if quantity > 0 and unit != USUAL
            }
            store.holds[key] = {**store.holds.pop(key, {}), **each}
            while len(store.holds) > _MAX_HOLDS:
                del store.holds[next(iter(store.holds))]
        if known := store.holds.get(key):
            line["told_holds"] = known
        else:
            line.pop("told_holds", None)


def _judge(line: dict[str, Any], sure: bool) -> None:
    """A line whose number couldn't be counted waits for the family's look at it."""
    was = line.pop("count_unsure", None)
    if was and line.get("note") == _UNSURE:
        line["note"] = was.get("note")
        if line.get("confidence") == "medium":
            line["confidence"] = was.get("confidence")
    if sure or line.get("reviewed"):
        return
    line["count_unsure"] = {"note": line.get("note"), "confidence": line.get("confidence")}
    if line.get("confidence") != "low":
        line["confidence"] = "medium"
    line["note"] = _UNSURE


# ------------------------------------------------------------------ what the family said


def _left_of(part: _Part, said: list[dict[str, Any]]) -> float:
    """How much of a dinner's need the family has not spoken about: none of it, unless it is
    cooked for more days now than then."""
    then = max((s["covers"].get(part.dish, 0) for s in said), default=0)
    if not then:
        return 1.0
    now = dinners(part.day)
    return max(0.0, (now - then) / now)


def take_off(plan: dict[str, Any], line: dict[str, Any]) -> None:
    """The family deleted a line: it stays off for the dinners it was for. What else is
    bought of the thing (some of it sent, another line) stays as it is."""
    if not _from_dinner(line):
        return
    days = {d["date"]: d for d in plan["days"]}
    dates = {d for d, _n in line.get("for") or []}
    dishes = {str(days[d].get("dish") or "").lower() for d in dates if d in days}
    gone = [
        x
        for x in plan["shopping"]
        if x is not line and _gone(x) and dates & {d for d, _n in x.get("for") or []}
        and _is_line(x, [line["name"]])
    ]  # fmt: skip
    off = plan.setdefault("taken_off", [])
    off.append(
        {
            "name": line["name"],
            "key": line.get("key"),
            "dishes": sorted(dishes),
            "beside": _sum(_holds(x, base_need(line)) for x in gone),
        }
    )
    for other in plan["shopping"]:
        if (
            other is not line
            and _from_dinner(other)
            and not _gone(other)
            and not _said(other)
            and dates & {d for d, _n in other.get("for") or []}
            and _is_line(other, [line["name"]])
        ):
            other["packages_set"] = int(other.get("packages") or 1)


def _taken_off(plan: dict[str, Any], thing: _Thing) -> list[dict[str, Any]]:
    return [
        {"covers": dict.fromkeys(entry["dishes"], math.inf), "beside": entry.get("beside") or {}}
        for entry in plan.get("taken_off") or []
        if _is_line({"name": entry["name"], "key": entry.get("key")}, thing.names)
    ]


def _forget_new(plan: dict[str, Any], fresh: Collection[str]) -> None:
    """A dish just chosen is not one the family has said anything about yet."""
    new = {str(d.get("dish") or "").lower() for d in plan["days"] if d["date"] in fresh}
    aside = [a.get("day") or {} for a in (plan.get("skipped_days") or {}).values()]
    known = {str(d.get("dish") or "").lower() for d in [*plan["days"], *aside]} - new
    for entry in plan.get("taken_off") or []:
        entry["dishes"] = [d for d in entry["dishes"] if d in known]
    if "taken_off" in plan:
        plan["taken_off"] = [entry for entry in plan["taken_off"] if entry["dishes"]]
    for line in plan["shopping"]:
        if line.get("covers"):
            line["covers"] = {d: n for d, n in line["covers"].items() if d not in new}


# ------------------------------------------------------------------ the pantry's stock


def _use_stock(plan: dict[str, Any], parts: list[_Part]) -> None:
    """Take what the family has from what the dinners need (it is not taken from the stock
    before they say a dish is made). Only the same words and unit are the same thing."""
    if not plan.get("use_freezer"):
        return
    if "inventory_snapshot" not in plan:  # a plan from before the stock was kept on it
        plan["inventory_snapshot"] = copy.deepcopy(plan.get("freezer_used") or [])
    left = copy.deepcopy(plan["inventory_snapshot"])
    weekly = [x for x in plan["shopping"] if x.get("must_have") and x.get("use_mode")]
    used: dict[str, float] = {}
    for line in weekly:  # reserved the first time, and kept so
        for item in left:
            took = (line.get("stock_taken") or {}).get(item["id"], 0)
            item["amount"] -= took
            used[item["id"]] = used.get(item["id"], 0) + took
    for part in parts:
        if part.home or part.index == NAMED or not part.amount:
            continue
        key = ingredient_key(part.name)
        for item in left:
            took = min(item["amount"], part.amount.get(item["unit"], 0))
            if took <= 0 or ingredient_key(item["name"]) != key:
                continue
            part.amount = {**part.amount, item["unit"]: part.amount[item["unit"]] - took}
            part.stocked = part.amount[item["unit"]] < 0.001 and len(part.amount) == 1
            item["amount"] -= took
            used[item["id"]] = used.get(item["id"], 0) + took
    for line in weekly:
        if "stock_taken" not in line and not _gone(line) and not line.get("skipped"):
            line["stock_taken"] = _from_stock(line, left)
            for item_id, took in line["stock_taken"].items():
                used[item_id] = used.get(item_id, 0) + took
    plan["freezer_used"] = [
        {**item, "amount": round(used[item["id"]], 3)}
        for item in plan["inventory_snapshot"]
        if used.get(item["id"], 0) > 0
    ]
    allocate_dishes(plan)


def _from_stock(line: dict[str, Any], left: list[dict[str, Any]]) -> dict[str, float]:
    """Take what the family has of a weekly item the week uses; all of it: left out."""
    need, taken = base_need(line), {}
    for item in left:
        took = min(item["amount"], need.get(item["unit"], 0))
        if took > 0 and ingredient_key(item["name"]) == ingredient_key(str(line["name"])):
            need[item["unit"]] -= took
            item["amount"] -= took
            taken[item["id"]] = took
    if taken:
        if any(q > 0 for q in need.values()):
            _write_amount(line, need, line_spec(line).piece_g)
            _write_packages(line, _count(line)[0])
        else:
            line.update(skipped=True, have=True, reviewed=True)
    return taken


# ------------------------------------------------------------------ the list


@dataclass
class _Change:
    """What a new look at the needs leads to."""

    match: list[tuple[dict[str, Any], _Part]] = field(default_factory=list)  # lines to find
    left: list[dict[str, Any]] = field(default_factory=list)  # lines that left the list
    lower: list[tuple[dict[str, Any], int, dict[str, float]]] = field(default_factory=list)


def _trips(thing: _Thing) -> list[tuple[str | None, list[_Part], list[dict[str, Any]]]]:
    """A thing bought on two days: what starts on offer on thursday is for the dinners from
    then on, and the dinners before are bought for on the shopping day."""
    days = sorted({str(x["buy_from"])[:10] for x in thing.lines if x.get("buy_from")})
    if not days:
        return [(None, thing.parts, thing.lines)]
    late = days[0]
    if all(p.day["date"] >= late for p in thing.parts):
        return [(late, thing.parts, thing.lines)]
    return [
        (
            None,
            [p for p in thing.parts if p.day["date"] < late],
            [x for x in thing.lines if not x.get("buy_from")],
        ),
        (
            late,
            [p for p in thing.parts if p.day["date"] >= late],
            [x for x in thing.lines if x.get("buy_from")],
        ),
    ]


def arrange(plan: dict[str, Any], settings: dict[str, Any], fresh: Collection[str] = ()) -> _Change:
    """Make the list what the dinners need, with what is known of the products now.

    The same twice in a row: nothing is looked up, and no shop is told.
    """
    ensure_line_ids(plan)
    _forget_new(plan, fresh)
    parts = _parts(plan, settings, fresh)
    _use_stock(plan, parts)
    for line in plan["shopping"]:
        if line.get("packages_set"):
            _keep_number(line)
    home = [p for p in parts if p.home]
    things = _things([p for p in parts if not p.home])
    loose = _tie(plan, things)
    change = _Change()
    # A dinner that says nothing of what it takes: what nobody asks for may be for it.
    blind = any(
        is_cooked(d) and ("uses" not in d or not (d["uses"] or d.get("ingredients")))
        for d in plan["days"]
    )
    for line in loose:
        refs = [p.ref for p in home if _is_line(line, [p.name])]
        if line.get("stuck"):
            line["for"] = refs  # still on the shop's list, which can't be reached now
        elif "for" not in line and (blind or line.get("sent")):
            line["loose"] = True  # kept: nobody knows what it was for
        elif _gone(line) and not (line.get("sent") and not line.get("bought") and not refs):
            line["for"] = refs
        elif not (refs and _said(line)):
            change.left.append(line)
    for thing in things:
        carried: dict[str, float] = {}
        for late, mine, lines in _trips(thing):
            carried = _settle(plan, thing, mine, lines, late, carried, fresh, change)
    gone = {id(line) for line in change.left}
    plan["shopping"] = [line for line in plan["shopping"] if id(line) not in gone]
    _name_uses(plan)
    return change


def _settle(
    plan: dict[str, Any],
    thing: _Thing,
    parts: list[_Part],
    lines: list[dict[str, Any]],
    late: str | None,
    carried: dict[str, float],
    fresh: Collection[str],
    change: _Change,
) -> dict[str, float]:
    """One thing on one shopping trip: one open line with what is missing of it. Returns
    what is bought beyond the need, for the next trip."""
    if not parts:
        for tied in lines:
            if not _gone(tied) or (tied.get("sent") and not tied.get("bought")):
                change.left.append(tied)
            else:
                tied["for"] = []
        return {}
    name = parts[0].name
    refs = [p.ref for p in parts]
    for tied in lines:
        tied["for"] = refs
    piece_g = _spec(name).piece_g
    fixed = [x for x in lines if _gone(x) or _said(x)]
    open_ = [x for x in lines if x not in fixed]
    need = _sum(p.amount for p in parts)
    for tied in fixed:
        if _said(tied) and "covers" not in tied:
            tied["covers"] = {p.dish: dinners(p.day) for p in parts if p.day["date"] not in fresh}
            # What was sent or bought then is not what they spoke about.
            tied["beside"] = _sum(_holds(x, need) for x in fixed if x is not tied and _gone(x))
    said = [
        {"covers": x["covers"], "beside": x.get("beside") or {}, "line": x}
        for x in fixed
        if _said(x)
    ] + _taken_off(plan, thing)
    open_parts = [p for p in parts if _left_of(p, said) > 0 and not p.stocked]
    beyond = _sum(_times(p.amount or {}, _left_of(p, said)) for p in parts)
    beside = [
        (s["beside"], _sum(_holds(x, need) for x in fixed if _gone(x) and x is not s.get("line")))
        for s in said
        if s["beside"]
    ]
    unread = [p for p in open_parts if p.amount is None]
    held = [*(_holds(x, need) for x in fixed), *([carried] if carried else [])]
    missing, spare, known = _missing(need, held, beyond, beside, name, piece_g)
    if not known:
        # A tin against grams, of a size nobody knows: by what each line was counted for.
        missing = _beyond_units(need, [base_need(x) for x in fixed], beyond)

    line = _pick(open_, late)
    if not any(need.values()):
        # Some of it is enough, or no dinner says how much.
        missing = {}
        wanted = bool(open_parts) and not fixed
    else:
        wanted = any(q > 0 for q in missing.values())
    if wanted and line is None:
        line = _new_line(thing, open_parts or parts, fixed, late, change)
        if line is not None:
            plan["shopping"].append(line)
            line["for"] = refs
    change.left += [x for x in open_ if x is not line]
    if line is not None:
        if not missing and not line.get("recipe"):
            if line.get("guess"):  # no dinner says how much: the AI's own number
                line["amount"], line["unit"] = line.pop("guess")
                line.pop("need", None)
        else:
            if "guess" not in line and not line.get("recipe"):
                line["guess"] = [line.get("amount"), line.get("unit")]
            if unread and line.get("guess"):
                missing = _more_of(missing, line["guess"], name, piece_g)
            _write_amount(line, missing, piece_g)
        if fixed and wanted and known and missing and _nothing(line, missing, piece_g):
            wanted = False
        if not wanted:
            if line in plan["shopping"]:
                change.left.append(line)
        else:
            count, sure = _count(line)
            _write_packages(line, count)
            line["sized"] = True
            _judge(line, sure and known and not _unsaid(line, open_parts, missing))
            _no_old_words(line, parts)
            _ask_for_product(line, thing, parts, change)
    if known and not wanted:
        _lower(need, fixed, name, piece_g, change, idle=all(p.stocked for p in parts))
    return _times(need, spare)


def _missing(
    need: dict[str, float],
    held: list[dict[str, float]],
    beyond: dict[str, float],
    beside: list[tuple[dict[str, float], dict[str, float]]],
    name: str,
    piece_g: int | None,
) -> tuple[dict[str, float], float, bool]:
    """What is still to buy of a need, when some is bought and the family has spoken about
    some (``beyond``: what they haven't); how much is bought beyond it (a share of the need);
    and whether it could be told. ``beside``: what was sent or bought when they spoke, and
    now: what has come back since is to be bought again."""
    if not any(need.values()):
        return {}, 0.0, True
    compared = _compared(
        [need, beyond, *held, *(b for pair in beside for b in pair)], name, piece_g
    )
    if compared is None:
        return ({}, 0.0, False) if held else (beyond, 0.0, True)
    total, rest, *have = compared
    have, pairs = have[: len(held)], have[len(held) :]
    back = max((then - now for then, now in zip(pairs[::2], pairs[1::2], strict=True)), default=0)
    missing = min(total - sum(have), rest + max(0.0, back))
    spare = max(0.0, (sum(have) - total) / total)
    return (_times(need, missing / total) if missing > 0 else {}), spare, True


def _beyond_units(
    need: dict[str, float], asked: list[dict[str, float]], beyond: dict[str, float]
) -> dict[str, float]:
    """What is needed beyond what was asked for before, each unit for itself."""
    have = _sum(asked)
    rest = {u: min(q - have.get(u, 0), beyond.get(u, 0)) for u, q in need.items()}
    return {unit: q for unit, q in rest.items() if q > need[unit] * 0.05}


def _more_of(
    need: dict[str, float], guess: list[Any], name: str, piece_g: int | None
) -> dict[str, float]:
    """The AI's amount, when a dinner doesn't say its own, and the others need less."""
    base = to_base(float(guess[0]), guess[1]) if guess[0] else None
    other = {base[0]: base[1]} if base else {}
    compared = _compared([need, other], name, piece_g)
    return other if compared and compared[1] > compared[0] else need


def _nothing(line: dict[str, Any], need: dict[str, float], piece_g: int | None) -> bool:
    """Is what is missing so little that a package less does (1,020 g of 1,000)?"""
    if not (line.get("product") or line.get("avis_item") or line.get("buy_at")):
        return False
    count, slack, _sure = share(need, _line_size(line), str(line["name"]), piece_g)
    return count <= slack


def _unsaid(line: dict[str, Any], parts: list[_Part], need: dict[str, float]) -> bool:
    """Is there a recipe that should say how much, and doesn't: an amount nobody can read
    ("3 mål"), or meat without one? A little parsley without an amount is one bunch."""
    if any(p.amount is None and p.index != NAMED for p in parts):
        return True
    spec = _spec(parts[0].name) if parts else None
    # Meat the catalogue knows; a name it doesn't know ("croutoner") is of no kind yet.
    meat = spec is not None and spec.entry is not None and spec.kinds & {MEAT, POULTRY, FISH}
    return bool(line.get("recipe") and meat and not need)


def _keep_number(line: dict[str, Any]) -> None:
    """The family's own number, whoever counted since."""
    if line["packages_set"] is True:  # set before the number itself was kept
        line["packages_set"] = int(line.get("packages") or 1)
    if line.get("buy_at") or _gone(line):
        return
    if int(line.get("packages") or 1) != line["packages_set"]:
        _write_packages(line, line["packages_set"])


def _pick(lines: list[dict[str, Any]], late: str | None) -> dict[str, Any] | None:
    """The line that goes on, when there are more open ones of a thing: what the family
    moved to a shop, looked at or listed first."""
    return min(
        lines,
        key=lambda x: (
            not x.get("buy_at"),
            not x.get("reviewed"),
            not x.get("listed"),
            str(x.get("buy_from") or "")[:10] != (late or ""),
        ),
        default=None,
    )


def _new_line(
    thing: _Thing,
    parts: list[_Part],
    fixed: list[dict[str, Any]],
    late: str | None,
    change: _Change,
) -> dict[str, Any] | None:
    """A line for what is missing: more of what is bought already, or a new thing to find."""
    from .mealplan import recipe_line  # noqa: PLC0415 - mealplan imports this module

    same = next(
        (x for x in fixed if x.get("product") and (_gone(x) or x.get("have") or not x.get("skipped"))),
        None,
    )  # fmt: skip
    if same is not None:
        keep = ("name", "search", "category", "key", "catalog", "product", "product_id", "recipe",
                "offer", "offer_name", "diet", "stock_cubes", "confidence", "reviewed",
                "remembered", "linked", "price_source")  # fmt: skip
        return {
            "id": uuid.uuid4().hex[:8],
            "must_have": False,
            **{key: copy.deepcopy(same[key]) for key in keep if key in same},
            "buy_from": late,
            "note": TOP_UP,
            "sized": True,
        }
    able = [p for p in parts if not p.refused]
    if not able:
        return None
    # The ingredient that says most about which one it is.
    part = max(
        able,
        key=lambda p: (
            _exact(p.ingredient) is not None,
            bool((p.ingredient or {}).get("product")),
            len(distinguishing_words(p.name, _spec(p.name))),
        ),
    )
    line = recipe_line({**(part.ingredient or {}), "name": part.name})
    if line is None:
        return None
    line.update(packages=1, cost=None, product=None)
    if late is not None:
        line["buy_from"] = late
    change.match.append((line, part))
    return line


def _no_old_words(line: dict[str, Any], parts: list[_Part]) -> None:
    """A dinner swapped since: the line says nothing no dinner says now ("Æg til pensling"
    for karbonader), when every dinner calls it the same and the family didn't name it."""
    if any(line.get(key) for key in _OWN) or not parts or any(p.ingredient is None for p in parts):
        return
    names = {ingredient_name(p.name) for p in parts}
    if len(names) != 1:
        return
    old = str(line["name"])
    now = set().union(*(distinguishing_words(p.name, _spec(p.name)) for p in parts))
    if set(distinguishing_words(old, _spec(old))) - now:
        name = names.pop()
        line["name"] = name[:1].upper() + name[1:]


def _ask_for_product(
    line: dict[str, Any], thing: _Thing, parts: list[_Part], change: _Change
) -> None:
    """The recipe says which product, and more about which one it is, than the AI did."""
    if line.get("recipe") or any(
        line.get(key) for key in ("product_id", "reviewed", "remembered", "buy_at", "listed")
    ):
        return
    known = set(distinguishing_words(str(line["name"]), _spec(str(line["name"]))))
    fuller = next(
        (
            p for p in parts
            if p.ingredient and " eller " not in p.name.lower()
            and known < set(distinguishing_words(p.name, _spec(p.name)))
        ),
        None,
    )  # fmt: skip
    linked = next((p for p in parts if ((p.ingredient or {}).get("product") or {}).get("id")), None)
    if fuller is not None:
        name = ingredient_name(fuller.name)
        line["name"] = name[:1].upper() + name[1:]
    elif linked is None or line.get("offer_name") or line.get("offer"):
        return
    if linked is not None and linked.ingredient is not None:
        if (line.get("product") or {}).get("id") == linked.ingredient["product"]["id"]:
            return
        line["product_id"] = linked.ingredient["product"]["id"]
    line["recipe"] = True
    change.match.append((line, fuller or linked or parts[0]))


def _lower(
    need: dict[str, float],
    fixed: list[dict[str, Any]],
    name: str,
    piece_g: int | None,
    change: _Change,
    *,
    idle: bool,
) -> None:
    """What is sent, but not bought yet, beyond what the dinners need now is taken off the
    shop's list again. Only what was counted here, and never the family's own number."""
    lowered: dict[int, dict[str, float]] = {}  # what a line holds once it is lowered
    for line in reversed(fixed):
        if not line.get("sent") or line.get("bought") or line.get("done") or _said(line):
            continue
        if not line.get("sized") or line.get("stuck"):
            continue
        others = [
            lowered.get(id(x)) or _holds(x, need)
            for x in fixed
            if x is not line and not any(x is gone for gone in change.left)
        ]
        compared = _compared([need, *others], name, piece_g)
        if compared is None:
            continue
        rest = compared[0] - sum(compared[1:])
        if not any(need.values()):
            if others or idle:
                change.left.append(line)
            continue
        part = _times(need, max(0.0, rest) / compared[0])
        if rest <= 0 or (others and _nothing(line, part, piece_g)):
            change.left.append(line)
            continue
        probe = {**line, "need": None}
        _write_amount(probe, part, piece_g)
        count, sure = _count(probe)
        only_name = not (line.get("product") or line.get("avis_item"))
        less = only_name and count == int(line.get("packages") or 1) and _lighter(probe, line)
        if sure and (count < int(line.get("packages") or 1) or less):
            change.lower.append((line, count, part))
            lowered[id(line)] = _holds({**probe, "packages": count}, need)


def _lighter(now: dict[str, Any], then: dict[str, Any]) -> bool:
    """Is an amount written on a list clearly less than it was ("500 g", not "1000 g")?"""
    a, b = base_need(now), base_need(then)
    return set(a) == set(b) and any(a[unit] < b[unit] * 0.95 for unit in a)


def _name_uses(plan: dict[str, Any]) -> None:
    """A day's ``uses``: the names of the lines its dinner is made of, in the recipe's order."""
    found: dict[str, dict[str, int]] = {}
    for line in plan["shopping"]:
        for when, index in line.get("for") or []:
            names = found.setdefault(when, {})
            place = index if index != NAMED else 999
            names[line["name"]] = min(names.get(line["name"], 999), place)
    for day in plan["days"]:
        if is_cooked(day):
            names = found.get(day["date"], {})
            day["uses"] = sorted(names, key=names.__getitem__)


def is_followed(plan: dict[str, Any]) -> bool:
    """Has the plan's list been made from its dinners before (not one from an older version)?"""
    return any("for" in line for line in plan["shopping"])


def know_lines(plan: dict[str, Any], settings: dict[str, Any], fresh: Collection[str] = ()) -> None:
    """Before a plan is changed: what every line of an older one is for, as it is now.

    A plan from before 3.2 doesn't say what the family deleted from its list: what its
    dinners use and the list doesn't have counts as taken off (``fresh``: the days that
    just got a dish, which count as new), so nothing comes back by itself. Unless one of
    its lines is no dinner's by name."""
    first = (
        not plan.get("followed")
        and not is_followed(plan)
        and any(_from_dinner(line) for line in plan["shopping"])
    )
    plan["followed"] = True
    if not first and all("for" in line or not _from_dinner(line) for line in plan["shopping"]):
        return
    parts = _parts(plan, settings, ())
    things = _things([p for p in parts if not p.home])
    if _tie(plan, things):
        # A line no dinner uses by its name may be one of these by another name: nothing
        # is counted as deleted then (an item bought twice beats one never bought).
        first = False
    for thing in things:
        for line in thing.lines:
            line.setdefault("for", [p.ref for p in thing.parts])
        dishes = sorted({p.dish for p in thing.parts if p.day["date"] not in fresh})
        if first and not thing.lines and dishes and not _taken_off(plan, thing):
            plan.setdefault("taken_off", []).append(
                {"name": thing.names[0], "key": None, "dishes": dishes, "beside": {}}
            )


# ------------------------------------------------------------------ the one sync


async def async_sync(
    planner: MealPlanner, plan: dict[str, Any], *, new_days: Iterable[str] | None = None
) -> list[dict[str, Any]]:
    """Make a plan's shopping list what its dinners need now. Run after every change.

    ``new_days``: the dates that just got another dish. Products are looked up for what is
    new on the list, and what was sent but isn't needed is taken off the shop's list again
    (what is bought there already stays, and is counted). Works on a plan with an empty
    list too. Returns the lines that left. Saving the plan is the caller's.
    """
    if not plan.get("days"):
        plan.pop("follow", None)
        return []
    settings = planner.store.settings
    fresh = set(new_days or ())
    know_lines(plan, settings, fresh)
    await async_name_sent(planner, every_line([plan]))
    await planner.async_settle_sending(plan)
    await _async_settle_taking(planner, plan)
    retry = []
    for line in plan["shopping"]:
        stuck = line.pop("stuck", None) or line.get("taking") is not None
        if stuck and line.get("skipped") and line.get("sent"):
            retry.append(line)  # "Har det" on a sent item, when the shop didn't answer
    await _async_unlist_waiting(planner, plan)
    follow_dinners(plan, settings)
    left: dict[int, dict[str, Any]] = {}
    learn_holds(planner.store, plan)
    for _ in range(4):  # what turns out to be bought in the shop is looked at again
        change = arrange(plan, settings, fresh)
        left |= {id(line): line for line in change.left}
        for _ in range(3):
            if not change.match:
                break
            await _async_find(planner, plan, change.match)
            learn_holds(planner.store, plan)
            change = arrange(plan, settings, fresh)
            left |= {id(line): line for line in change.left}
        for line in plan["shopping"]:
            left.pop(id(line), None)
        gone, retry = [*left.values(), *retry], []
        if not await _async_take_back(planner, plan, gone, change.lower):
            break
    await _async_put_again(planner, plan)
    _drop_at_home(plan)
    _update_total(plan)
    tell_week(plan, settings)
    plan.pop("follow", None)  # it is for the household as it is now (storage.py)
    return list(left.values())


def _drop_at_home(plan: dict[str, Any]) -> None:
    """What the family answered "Mangler" to leaves the basket with the dishes that use it."""
    used = {
        kind_of(str(item.get("name") or ""))
        for day in plan["days"]
        if is_cooked(day)
        for item in day.get("ingredients") or []
    }
    plan["shopping"] = [
        line
        for line in plan["shopping"]
        if not line.get("at_home")
        or line["at_home"] in used
        or _gone(line)
        or line.get("listed")
        or line.get("packages_set")
    ]


def follow_dinners(plan: dict[str, Any], settings: dict[str, Any]) -> None:
    """Every dinner's amounts are for those who eat it now (a freezer plan has its own number)."""
    if plan.get("kind") == "freezer":
        follow_leftovers(plan)
        return
    home = household_portions(settings)
    percent = int(plan.get("portion_percent") or 100)
    follow_leftovers(plan, round(home * percent / 100, 3), settings)


# ------------------------------------------------------------------ what the plan says of itself


def needs_at_home(plan: dict[str, Any], settings: dict[str, Any]) -> list[dict[str, Any]]:
    """What the recipes use that is neither bought nor among the family's own basics
    (REMA's recipes leave out onions and spices): to be looked for at home, until the
    family has said how it is (``home_said``) for the dishes that use it. A basic that
    breaks the family's allergy is looked for in its free version ("mel (glutenfri)"),
    also when it is among their own basics: nobody is told to use the ordinary one."""
    pantry = pantry_words(str(settings.get("pantry") or ""))
    said = plan.get("home_said") or {}
    found: dict[str, dict[str, Any]] = {}
    for day in plan["days"]:
        if not is_cooked(day):
            continue
        for item in day.get("ingredients") or []:
            name = str(item.get("name") or "")
            kind = kind_of(name)
            own = any(_uses_item(word, name) for word in pantry)
            if kind is None or not (item.get("basic") or own):
                continue
            free = free_words({"name": name}, settings)
            shown = (
                free_name({"name": ingredient_name(name) or kind, "free": free}) if free else kind
            )
            dish = str(day.get("dish") or "")
            if (own and not free) or dish in (said.get(shown) or said.get(kind) or []):
                continue
            row = found.setdefault(shown, {"name": shown, "amounts": [], "days": [], "dishes": []})
            if free:
                row["kind"] = kind  # what "Mangler" buys and is kept for
            if item.get("amount"):
                row["amounts"].append(str(item["amount"]))
            if day["weekday"] not in row["days"]:
                row["days"].append(day["weekday"])
                row["dishes"].append(day["dish"])
    return list(found.values())


def summary(plan: dict[str, Any]) -> str:
    """One line about the week, from the week."""
    cooked = [d for d in plan["days"] if is_cooked(d)]
    rests = sum(d["type"] == "rester" for d in plan["days"])
    # What is bought on offer: the avis's offer, or a product the shop marks as on offer.
    offers = sum(
        not line.get("skipped")
        and (
            bool((line.get("product") or {}).get("is_advertised"))
            or (bool(line.get("offer_name")) and not line.get("offer_missed"))
        )
        for line in plan["shopping"]
    )
    parts = [f"{len(cooked)} {'ret' if len(cooked) == 1 else 'retter'}"]
    if rests:
        parts.append(f"{rests} {'dag' if rests == 1 else 'dage'} med rester")
    if offers:
        parts.append(f"{offers} {'vare' if offers == 1 else 'varer'} på tilbud")
    return ", ".join(parts) + "."


def tell_week(plan: dict[str, Any], settings: dict[str, Any]) -> None:
    """The plan's own words about the week follow its days (an older plan's summary that the
    AI wrote is left as it is)."""
    if _COUNTED.match(str(plan.get("summary") or "")):
        plan["summary"] = summary(plan)
    if "check_home" in plan:
        plan["check_home"] = needs_at_home(plan, settings)


def _update_total(plan: dict[str, Any]) -> None:
    plan["total"] = plan_total(plan["shopping"])
    budget = plan.get("budget")
    plan["over_budget"] = bool(budget) and plan["total"] > budget


async def async_plan_offers(planner: MealPlanner, plan: dict[str, Any]) -> list[Offer]:
    """The offers of the avis a plan is built on (none if it can't be read)."""
    catalog = plan.get("catalog") or {}
    if not catalog.get("id"):
        return []
    try:
        return await planner.client.async_get_offers(catalog["id"])
    except RemaError as err:
        _LOGGER.debug("Could not load the offers for the plan: %s", err)
        return []


async def _async_find(
    planner: MealPlanner, plan: dict[str, Any], match: list[tuple[dict[str, Any], _Part]]
) -> None:
    """Find and price products for new lines (the week's offer, when the recipe allows it)."""
    from .candidates import async_take_offers  # noqa: PLC0415
    from .mealplan import late_offers  # noqa: PLC0415

    offers = await async_plan_offers(planner, plan)
    first = date.fromisoformat(plan["start_date"])
    at = planner.price_time(first)
    await async_take_offers(
        planner, first, [(line, part.ingredient) for line, part in match if part.ingredient], offers
    )
    days = {id(line): line.get("buy_from") for line, _part in match}
    await planner._async_price_lines(
        [line for line, _part in match], offers, at, late_offers(offers, first)
    )
    for line, _part in match:
        if days[id(line)] and not line.get("buy_from"):
            line["buy_from"] = days[id(line)]  # bought with the rest of it that day


# ------------------------------------------------------------------ the shops' lists


async def _async_take_back(
    planner: MealPlanner,
    plan: dict[str, Any],
    left: list[dict[str, Any]],
    lower: list[tuple[dict[str, Any], int, dict[str, float]]],
) -> bool:
    """Take what was sent and isn't needed off the shop's list. What is bought there, or
    can't be reached, is back on the plan as it was. True when the plan must be looked at again.

    Each row is noted on the plan (``taking``: how many should be left on the list) and
    saved before the shop is written to, so a lost answer or a power cut is looked up on
    the list the next time instead of taken off twice."""
    from .etilbud import etilbud_list  # noqa: PLC0415
    from .mealplan import list_entry  # noqa: PLC0415

    changed = False
    shared = etilbud_list(planner.hass)
    rows: list[tuple[dict[str, Any], int | None, dict[str, float], dict[str, Any]]] = []
    jobs: list[tuple[dict[str, Any], int | None, dict[str, float]]] = [
        *((line, None, {}) for line in left),
        *lower,
    ]
    for line, count, need in jobs:
        if line.get("sending"):
            changed |= _not_off(plan, line)  # not known yet whether it got there
            continue
        if not line.get("sent") or line.get("buy_at") or line.get("etilbud_left"):
            # Off that list too, by itself (etilbud.py); or on a list in eTilbudsavis that
            # Middagsro doesn't follow any more: never on the shop's.
            line.pop("etilbud", None)
            _forget_unlisting(plan, line)
            continue
        if line.get("etilbud"):
            if count is not None:
                line["put_again"] = "etilbud"  # with the new amount, also after a power cut
                await planner.store.async_save()
            there = await shared.async_off(line)
            if there != "stuck":
                _forget_unlisting(plan, line)
            if there == "bought":
                line["bought"] = True
                line.pop("put_again", None)
                changed |= _put_back(plan, line)
            elif there == "stuck":
                changed |= _not_off(plan, line)  # put_again: once it is off
            elif count is not None:
                _lowered(line, count, need)
                if await shared.async_again(planner, plan, line):
                    line.pop("put_again", None)
            continue
        entry = list_entry(line)
        if count is not None and "product_id" in entry:
            entry["amount"] = int(line["packages"]) - count
        if line.get("taking") is not None:
            entry["until"] = line["taking"]
        rows.append((line, count, need, entry))
    if not rows or planner._take_items is None:
        return changed
    away = [line for line, count, _need, _entry in rows if count is None and _off_plan(plan, line)]

    async def noted(_items: list[dict[str, Any]]) -> None:
        for line, count, _need, entry in rows:
            line["taking"] = entry.get("until")
            if count is not None:
                line["taking_to"] = count  # what the line holds once it is lowered
            if count is not None and "product_id" not in entry:
                line["put_again"] = True  # a name: on again with the new amount, after this
        waiting = plan.setdefault("unlisting", [])
        waiting += [line for line in away if not any(line is x for x in waiting)]
        await planner.store.async_save()

    try:
        await planner._take_items([entry for *_row, entry in rows], noted)
    except (RemaError, HomeAssistantError) as err:
        _LOGGER.warning("Could not take the items off the list again: %s", err)
    again = []
    for line, count, need, entry in rows:
        state = entry.get("state")
        if state is None:
            changed |= _not_off(plan, line)  # not taken off: tried again after the next change
            continue
        line.pop("taking", None)
        line.pop("taking_to", None)
        _forget_unlisting(plan, line)
        if state == "bought":
            line["bought"] = True
            changed |= _put_back(plan, line)
        elif count is None:
            line.pop("sent", None)
            line.pop("stuck", None)
            line["resent"] = int(line.get("resent") or 0) + 1  # sent again: a new transfer
        elif state == "gone":
            line["sized"] = False  # the family changed that list itself: left as it is
        else:
            _lowered(line, count, need)
            if "product_id" not in entry:
                again.append(line)  # only a name with its amount: written again with the new
    if again:
        await planner.async_put_again(plan, again)
    return changed


async def take_back(
    planner: MealPlanner, plan: dict[str, Any], lines: list[dict[str, Any]]
) -> None:
    """Take sent lines that left the plan, or are left out, off the shop's list now."""
    await _async_take_back(planner, plan, lines, [])


def every_line(plans: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """The lines of plans, also those that left them and wait to come off the list."""
    return [line for p in plans for line in [*p["shopping"], *(p.get("unlisting") or [])]]


async def async_name_sent(planner: MealPlanner, lines: Iterable[dict[str, Any]]) -> bool:
    """Lines put on the shop's list by name before Middagsro kept the name they were
    written with (``sent_as``): the name is the one there now, or, when only that is on
    the list, the one without the word of an allergy told after it was sent. Run once at
    the start (``__init__.py``), and again before a line is looked for on the list while
    one is unnamed (the shop didn't answer then). Nothing is written to the list. True
    when a line got its name."""
    from .mealplan import name_label  # noqa: PLC0415

    unsure, named = [], False
    for line in lines:
        if (
            not (line.get("sent") or line.get("sending"))
            or line.get("sent_as")
            or any(
                line.get(key)
                for key in ("etilbud", "etilbud_left", "buy_at", "product", "avis_item")
            )
        ):
            continue
        if name_label(line) == name_label(line, free=False):
            line["sent_as"] = name_label(line)
            named = True
        else:
            unsure.append(line)
    if not unsure or planner._take_items is None:
        return named
    try:
        shopping_list = await planner.client.async_get_primary_list()
    except (RemaError, HomeAssistantError) as err:
        _LOGGER.debug("Could not read the list to see the names on it: %s", err)
        return named
    for line in unsure:
        now, before = name_label(line), name_label(line, free=False)
        gone = shopping_list.find(product_id=None, name=now) is None
        old = gone and shopping_list.find(product_id=None, name=before) is not None
        line["sent_as"] = before if old else now
    return True


async def _async_settle_taking(planner: MealPlanner, plan: dict[str, Any]) -> None:
    """Sent lines whose lowering, or taking off, got no answer (``taking``: how many of the
    item should be left on the list then): the list tells whether it happened. If it did,
    the line holds what was left (``taking_to``), or nothing; if not, it is as it was. The
    note goes either way, so what the dinners need now is sent, or lowered, like anything
    else (also when "Fortryd" or another change brought the need back meanwhile)."""
    from .mealplan import list_entry  # noqa: PLC0415

    noted = [
        line
        for line in plan["shopping"]
        if line.get("taking") is not None
        and line.get("sent")
        and not any(line.get(key) for key in ("cart", "buy_at", "etilbud"))
    ]
    if not noted:
        return
    try:
        shopping_list = await planner.client.async_get_primary_list()
    except (RemaError, HomeAssistantError) as err:
        _LOGGER.debug("Could not read the list to see what was taken off: %s", err)
        return
    for line in noted:
        until = int(line.pop("taking"))
        to = line.pop("taking_to", None)
        entry = list_entry(line)
        found = shopping_list.find(product_id=entry.get("product_id"), name=entry.get("name"))
        if found is not None and found.bought:
            line["bought"] = True
        elif found is not None and found.amount > until:
            continue  # not taken off: still on the list as it was sent
        elif to is None:
            line.pop("sent", None)  # all of it is off the list: sent again as a new transfer
            line["resent"] = int(line.get("resent") or 0) + 1
        elif "product_id" not in entry:
            line.pop("sent", None)  # a name: on again with its new amount (put_again)
        else:
            _write_packages(line, int(to))
            line["note"] = LESS


def give_up_waiting(plan: dict[str, Any]) -> list[str]:
    """The shop hasn't answered for a day: what waits for it is let go, and named for the
    family (``list_gave_up``, shown in the panel). What was on its way there counts as
    sent, so it is never bought twice; what was to be put on again is left unsent, as is
    what was on its way to eTilbudsavis. Following a new household is let go too
    (``follow``). The names told before stay, so nothing the family should look at is
    wiped by a later day with nothing new."""
    from .mealplan import on_way_to_etilbud  # noqa: PLC0415

    names = [str(line["name"]) for line in plan.pop("unlisting", None) or []]
    plan.pop("follow", None)
    stamp = dt_util.now().isoformat()
    for line in plan["shopping"]:
        waited = False
        for key in ("stuck", "put_again", "taking", "taking_to"):
            value = line.pop(key, None)
            waited |= value is not None and value is not False  # ``taking`` 0: all of it
        if note := line.pop("sending", None):
            line["sent"] = line.get("sent") or note.get("at") or stamp
            waited = True
        if on_way_to_etilbud(line):
            del line["etilbud"]  # maybe there: named, and in the basket here
            waited = True
        if waited:
            names.append(str(line["name"]))
    names = list(dict.fromkeys(names))
    if names:
        before = (plan.get("list_gave_up") or {}).get("names") or []
        plan["list_gave_up"] = {"at": stamp, "names": list(dict.fromkeys([*before, *names]))}
    return names


def _off_plan(plan: dict[str, Any], line: dict[str, Any]) -> bool:
    return not any(line is x for x in plan["shopping"])


def _not_off(plan: dict[str, Any], line: dict[str, Any]) -> bool:
    """A sent line the shop didn't take off now. One that is still on the plan stays there,
    as sent; one that left it waits apart (``unlisting``), so it isn't counted for a dinner
    again. Both are tried again after the next change."""
    if not _off_plan(plan, line):
        line["stuck"] = True
        return True
    waiting = plan.setdefault("unlisting", [])
    if not any(line is x for x in waiting):
        waiting.append(line)
    return False


def _forget_unlisting(plan: dict[str, Any], line: dict[str, Any]) -> None:
    if "unlisting" in plan:
        plan["unlisting"] = [x for x in plan["unlisting"] if x is not line]
        if not plan["unlisting"]:
            del plan["unlisting"]


async def _async_put_again(planner: MealPlanner, plan: dict[str, Any]) -> None:
    """Lines that were lowered, and couldn't be put on the list again with the new amount."""
    from .etilbud import etilbud_list  # noqa: PLC0415

    for line in plan["shopping"]:
        if line.get("buy_at"):
            line.pop("put_again", None)  # bought in another shop now: that list has it
    again = [x for x in plan["shopping"] if x.get("put_again") and not x.get("sent")]
    await planner.async_settle_sending(plan, again)
    again = [x for x in again if not x.get("sent") and not x.get("sending")]
    if shop := [x for x in again if x["put_again"] != "etilbud"]:
        for line in shop:
            del line["put_again"]
        await planner.async_put_again(plan, shop)
    for line in again:
        if line.get("put_again") == "etilbud":
            del line["put_again"]
            if not await etilbud_list(planner.hass).async_again(planner, plan, line):
                line["put_again"] = "etilbud"


async def _async_unlist_waiting(planner: MealPlanner, plan: dict[str, Any]) -> None:
    """What left the plan and wasn't taken off the shop's list yet: tried again."""
    waiting = list(plan.get("unlisting") or [])
    if waiting and await planner.async_settle_sending(plan, waiting):
        for line in waiting:
            if not line.get("sent") and not line.get("sending"):
                _forget_unlisting(plan, line)  # it never got there
        await _async_take_back(planner, plan, [x for x in waiting if x.get("sent")], [])


def _lowered(line: dict[str, Any], count: int, need: dict[str, float]) -> None:
    _write_amount(line, need, line_spec(line).piece_g)
    _write_packages(line, count)
    line["note"] = LESS


def _put_back(plan: dict[str, Any], line: dict[str, Any]) -> bool:
    """A line that couldn't be taken off the shop's list is still on the plan. What is
    bought is counted from now on; the rest is tried again after the next change."""
    line["stuck"] = not line.get("bought")
    if not any(line is x for x in plan["shopping"]):
        line["for"] = []
        plan["shopping"].append(line)
    return True
