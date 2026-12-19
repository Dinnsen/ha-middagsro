"""What makes two dinners the same dish, and whether a plan keeps the family's rules.

The AI is asked to keep the rules, but it is not trusted to: a plan is checked
here afterwards, by the same measure a family uses ("laks again?" is about the
main dish, not the side), and the AI is asked again about what it got wrong.
"""

from __future__ import annotations

from datetime import date
from functools import lru_cache
import re
from typing import Any

from .allergens import HAS, judge
from .safety import FOOD_LABELS, diet_words, has_food, is_own_word, own_of, rules_of
from .words import _NEUTRAL_WORDS, _stem, _tokens

# "Ovnbagt laks med ...": what comes before these is the dish, after them the sides.
_SIDES = re.compile(r"\s(?:med|m\.|og|i|på|til|a la|à la|–|-)\s|,|\(", re.IGNORECASE)
_LEFTOVERS = re.compile(r"^\s*rest(?:er|erne)?\s+(?:af|fra)\s+", re.IGNORECASE)
_IS_LEFTOVERS = re.compile(r"^\s*rest(?:er|erne|edag)?\b", re.IGNORECASE)
# How it is made says nothing about what it is.
_HOW = {
    "ovnbagt", "ovnbagte", "bagt", "bagte", "stegt", "stegte", "kogt", "kogte", "grillet",
    "grillede", "hjemmelavet", "hjemmelavede", "sprød", "sprøde", "nem", "nemme", "nemt",
    "hurtig", "hurtige", "hurtigt", "klassisk", "klassiske", "lækker", "lækre", "cremet",
    "cremede", "italiensk", "italienske", "mexicansk", "mexicanske", "asiatisk", "asiatiske",
    "indisk", "indiske", "græsk", "græske", "thai", "varm", "varme", "kold", "kolde", "lun",
    "lune", "fyldt", "fyldte", "frisk", "friske", "stor", "store", "lille", "små", "mini",
    "pandestegt", "pandestegte", "langtidsstegt", "braiseret", "dampet", "dampede", "sund",
    "sunde", "børnevenlig", "børnevenlige", "familiens", "mormors", "farmors", "dag", "eller",
    "samt", "evt", "fx",
    # For whom, not what: "Glutenfri karbonader" and "Glutenfri lasagne" are two dishes.
    "glutenfri", "glutenfrie", "laktosefri", "laktosefrie", "mælkefri", "æggefri", "vegansk",
    "veganske", "vegetarisk", "vegetariske", "plantebaseret", "plantebaserede",
}  # fmt: skip
# A compound that ends in one of these is that kind of dish (minipizza is pizza):
# only kinds that define the dish, not "suppe" or "gryde" (tomatsuppe is not græskarsuppe).
_KINDS = (
    "pizza", "lasagne", "burger", "tacos", "wraps", "wrap", "frikadeller", "frikadelle",
    "risotto", "bolognese", "carbonara", "kebab", "pølser", "pølse", "omelet", "sandwich",
    "toast", "pandekager", "bøffer", "bøf",
)  # fmt: skip
# What a dinner is built on, not what it is: "pasta med kødsovs" is not "pasta carbonara".
_GENERIC = {"pasta", "ris", "nudl", "kartoffel", "kartofl", "bulgur", "couscous", "brød", "salat",
            "supp", "gryd", "wok", "tært", "grød", "pandekag", "bowl", "wrap"}  # fmt: skip
_NO_DISH = ("ikke hjemme", "spiser ude", "fri aften", "ude at spise", "ingen aftensmad")


@lru_cache(maxsize=8192)
def dish_key(name: str, kinds: bool = True) -> frozenset[str]:
    """The words that say which dish it is: "Ovnbagt laks med pasta" -> {laks}.

    The sides ("med ...") don't count, nor how it is made. A kind of dish is
    added for compounds ("minipizza" is a pizza), so variants are the same dish;
    not when ``kinds`` is off. An evening out is no dish at all (empty).
    """
    if any(phrase in (name or "").lower() for phrase in _NO_DISH):
        return frozenset()
    whole = _LEFTOVERS.sub("", name or "")
    parts = _SIDES.split(whole, maxsplit=1)
    words = [
        w for w in _tokens(parts[0]) if len(w) > 1 and w not in _NEUTRAL_WORDS and w not in _HOW
    ]
    if not words:
        words = [w for w in _tokens(whole) if len(w) > 2 and w not in _NEUTRAL_WORDS]
    if words and all(_generic(w) for w in words) and len(parts) > 1:
        # "Pasta med kylling": the pasta says little, the chicken is the dish.
        rest = [
            w for w in _tokens(parts[1]) if len(w) > 2 and w not in _NEUTRAL_WORDS and w not in _HOW
        ]
        words += rest[:1]
    key: set[str] = set()
    for word in words:
        key.add(_stem(word))
        for kind in _KINDS if kinds else ():
            if word != kind and word.endswith(kind) and len(word) > len(kind) + 2:
                key.add(_stem(kind))
    return frozenset(key)


# A compound that starts with the main word and ends in one of these is that main
# word ("laksefilet" is laks, "kyllingebryst" is kylling).
_PARTS = ("filet", "fileter", "bryst", "lår", "kød", "steg", "fars", "stykker", "inderfilet")


def _same_word(x: str, y: str, strict: bool) -> bool:
    if x == y:
        return True
    if len(x) <= 3 or len(y) <= 3:
        return False
    if x.endswith(y) or (not strict and y.endswith(x)):
        return True
    for long, short in ((x, y), (y, x)) if not strict else ((x, y),):
        if long.startswith(short) and long[len(short) :].lstrip("es") in _PARTS:
            return True
    return False


def _generic(word: str) -> bool:
    stem = _stem(word)
    return any(stem == g or stem.startswith(g) for g in _GENERIC)


# Mains a family has most weeks: chicken with potatoes one week and chicken with
# rice the next are two dinners. With one of these in common, the sides must be too.
_STAPLES = ("kylling", "kalkun", "svinekød", "oksekød", "hakket", "hakkekød", "flæsk")


def _staple(word: str) -> bool:
    return any(_same_word(word, staple, False) for staple in _STAPLES)


def _sides(name: str) -> set[str]:
    """The sides of a dinner that say something (not pasta, potatoes or rice, nor
    the main again: "Ris med kylling" has none)."""
    parts = _SIDES.split(_LEFTOVERS.sub("", name or ""), maxsplit=1)
    if len(parts) < 2:
        return set()
    return {
        _stem(w)
        for w in _tokens(parts[1])
        if len(w) > 2
        and w not in _NEUTRAL_WORDS
        and w not in _HOW
        and not _generic(w)
        and not _staple(w)
    }


def same_dish(a: str, b: str, strict: bool = False) -> bool:
    """Are two dinners the same dish ("Laks med pasta" and "Ovnbagt laks med ris")?

    Strict: no kinds of dish, and ``a`` must be ``b`` or a kind of it: frikadeller
    are not the fiskefrikadeller the family dislikes, but fiskefrikadeller are
    frikadeller. For the dishes they dislike and for putting their recipe on a day.
    """
    key_a, key_b = dish_key(a, not strict), dish_key(b, not strict)
    if not key_a or not key_b:
        return False
    shared = {x for x in key_a for y in key_b if _same_word(x, y, strict)}
    if not shared:
        return False
    # Only the pasta in common, and each has its own main: different dinners.
    if all(_generic(x) for x in shared):
        return not (key_a - shared and key_b - shared)
    if not strict and all(_staple(x) for x in shared):
        # "Stegt kyllingebryst med pandestegte kartofler og gnavegrønt" is not
        # "Dansk kylling med ovnbagte kartofler og gulerødder".
        sides_a, sides_b = _sides(a), _sides(b)
        return any(_same_word(x, y, False) for x in sides_a for y in sides_b) or not (
            sides_a and sides_b
        )
    return True


def matches_any(name: str, names: list[str], strict: bool = False) -> str | None:
    """The first of the names that is the same dish, if any."""
    return next((other for other in names if same_dish(name, other, strict)), None)


def disliked_as(name: str, disliked: list[str]) -> str | None:
    """The dish the family doesn't like that this is, if any. Not liking "Glutenfri
    karbonader" says nothing about the ordinary ones."""
    mine = set(diet_words(name))
    return next(
        (
            bad
            for bad in disliked
            if same_dish(name, bad, strict=True) and set(diet_words(bad)) <= mine
        ),
        None,
    )


def in_text(name: str, text: str) -> bool:
    """Does a note ("onsdag: laks") name this dish?"""
    if not text:
        return False
    words = {_stem(w) for w in _tokens(text) if len(w) > 2}
    return any(
        k in words or any(len(k) > 3 and (w.endswith(k) or k.endswith(w)) for w in words)
        for k in dish_key(name)
    )


# ------------------------------------------------------------------ wishes for a day

_WEEKDAYS = ("mandag", "tirsdag", "onsdag", "torsdag", "fredag", "lørdag", "søndag")


def fits_wish(dish: str, wish: str) -> bool:
    """Is the dinner the dish the family asked for?"""
    return same_dish(dish, wish) or in_text(dish, wish) or in_text(wish, dish)


# ------------------------------------------------------------------ portions


def household_portions(settings: dict[str, Any]) -> float:
    """How many adult portions a dinner is: children eat less (a 1-year-old a quarter)."""
    total = 0.0
    for member in settings.get("household") or []:
        age = int(member.get("age") or 30)
        if member.get("role") == "child" and age < 12:
            total += 0.3 if age <= 5 else 0.6
        else:
            total += 1.0
    return round(total, 1) or 2.0


def extra_eaters(day: dict[str, Any], settings: dict[str, Any]) -> float:
    """How many adult portions more than the household eat on a day (fewer: below 0), from
    how many the family said eat (``people``) and the household as it is now. A guest is an
    adult; when fewer eat, nobody knows who, so it is the family's own average."""
    people = day.get("people")
    if not people:
        return 0.0
    size, home = len(settings.get("household") or []) or 2, household_portions(settings)
    return float(people - size) if people > size else round(home * (people / size - 1), 2)


# ------------------------------------------------------------------ what the family can't eat

# Gluten and lactose have a free-from version of most things (REMA's GLUTENFRI
# and LAKTOSEFRI products are preferred when the list is priced), so pasta or
# milk in a dish is not a conflict for them; a milk-protein allergy is.
_FREE_FROM_HANDLED = {"gluten", "lactose"}


def food_conflicts(
    names: list[str], settings: dict[str, Any], *, title: bool = False
) -> list[tuple[str, str]]:
    """The ingredients the family can't have, with the rule each breaks:
    ("fløde", "mælkeallergi"). Allergies first, then what they avoid.

    ``title``: the names are dishes or a recipe's steps, not things to buy. "Frikadeller"
    or "pizza" doesn't say what it is made of - its ingredients do - so only the food itself
    counts there ("kylling med cashewnødder")."""
    rules = [rule for rule in rules_of(settings) if rule not in _FREE_FROM_HANDLED]
    own = dict.fromkeys(w for said in own_of(settings) for w in (*said.foods, *said.words))
    found: dict[tuple[str, str], None] = {}
    for name in names:
        for rule in rules:
            if judge(name, rule, own=title)[0] == HAS:
                found[(name, FOOD_LABELS[rule])] = None
        for word in own:
            if is_own_word(name, word):
                found[(name, f"ikke {word}")] = None
    return list(found)


# ------------------------------------------------------------------ checking a plan


def _is_read(plan: dict[str, Any], day: dict[str, Any], name: str) -> bool:
    """Is a thing bought as a product whose ingredient text is fine (safety.mark_line)?"""
    refs = [
        [day["date"], n]
        for n, i in enumerate(day.get("ingredients") or [])
        if i.get("name") == name
    ]
    return any(
        line.get("read") and not line.get("unsafe") and not line.get("has")
        for line in plan.get("shopping") or []
        if str(line.get("name") or "").lower() == name.lower()
        or any(list(ref) in refs for ref in line.get("for") or [])
    )


# A day the family wrote themselves ("Spiser ude", "Skolefest"): no dinner is made.
TEXT_TYPE = "egen"


def is_cooked(day: dict[str, Any]) -> bool:
    """A day a dinner is made on (not leftovers, not emptied, not a day written by hand)."""
    return (
        not day.get("uses_leftovers_from")
        and day.get("type") not in ("rester", "tom", TEXT_TYPE)
        and bool(day.get("dish"))
    )


_REST_WORD = re.compile(r"\brest(?:er|erne|e|edag|emad|e-?dag|e-?aften)?\b", re.IGNORECASE)


def is_rest_text(text: str) -> bool:
    """A fixed day that is leftovers ("Rester", "Restedag", "rester fra ugen"),
    not a day at a restaurant."""
    return bool(_REST_WORD.search(str(text or "")))


# What a fixed day is: leftovers, rye bread (nothing made, nothing bought), a
# vegetarian dinner, no dinner at home, or a dish the family names ("Pizza").
DAY_KINDS = ("rest", "rye", "veg", "skip", "fixed")
DAY_TEXTS = {"rest": "Rester", "rye": "Rugbrødsdag", "veg": "Vegetardag", "skip": ""}
_RYE_WORD = re.compile(r"\brugbrød", re.IGNORECASE)


def fixed_kind(fixed: dict[str, Any]) -> str:
    """The kind of a fixed day; one saved before there were kinds, by its words."""
    kind = fixed.get("kind")
    if kind in DAY_KINDS:
        return str(kind)
    text = str(fixed.get("text") or "")
    if is_rest_text(text):
        return "rest"
    return "rye" if _RYE_WORD.search(text) else "fixed"


def fixed_on(fixed: dict[str, Any], day: date) -> bool:
    """Is a fixed day this date: its own date (one week's choice), or its weekday?"""
    if fixed.get("date"):
        return str(fixed["date"]) == day.isoformat()
    return fixed.get("weekday") == day.weekday()


def fixed_rest_dates(settings: dict[str, Any], dates: list[date]) -> list[date]:
    """The plan's days that are a fixed leftovers day (they count as leftover days)."""
    rests = [f for f in settings.get("fixed_days") or [] if fixed_kind(f) == "rest"]
    return [d for d in dates if any(fixed_on(f, d) for f in rests)]


def _easter(year: int) -> date:
    """Easter sunday (the anonymous Gregorian computus)."""
    a, (b, c) = year % 19, divmod(year, 100)
    d, e = divmod(b, 4)
    g = (8 * b + 13) // 25
    h = (19 * a + b - d - g + 15) % 30
    i, k = divmod(c, 4)
    m = (32 + 2 * e + 2 * i - h - k) % 7
    month, day = divmod(h + m - 7 * ((a + 11 * h + 22 * m) // 451) + 114, 31)
    return date(year, month, day + 1)


_FEASTS = {
    (12, 24): "Juleaften", (12, 25): "Juledag", (12, 26): "2. juledag", (12, 31): "Nytårsaften",
    (1, 1): "Nytårsdag",
}  # fmt: skip
_EASTER = {-3: "Skærtorsdag", -2: "Langfredag", 0: "Påskedag", 1: "2. påskedag"}
# The family has its own dinner on these: none is planned or bought unless they ask for it.
_OWN_DINNER = ("Juleaften", "Juledag", "Nytårsaften")


def feast(day: date) -> str:
    """The holiday a day is ("Juleaften"), where an ordinary weekday's habits don't hold."""
    named = _FEASTS.get((day.month, day.day))
    return named or _EASTER.get((day - _easter(day.year)).days, "")


def plan_day_kinds(
    settings: dict[str, Any], window: list[date], chosen: dict[str, Any] | None = None
) -> dict[str, dict[str, str]]:
    """What each day of a plan is: the fixed days of the settings, with what the
    family chose for this week instead ("ai", "pick" or a fixed kind).

    A holiday is no rye bread or leftovers day, and Christmas eve is the family's own."""
    out: dict[str, dict[str, str]] = {}
    for day in window:
        iso = day.isoformat()
        fixed = next(
            (f for f in settings.get("fixed_days") or [] if f.get("weekday") == day.weekday()),
            None,
        )
        kind = (
            {"kind": fixed_kind(fixed), "text": str(fixed.get("text") or "")}
            if fixed
            else {"kind": "ai", "text": ""}
        )
        if name := feast(day):
            if name in _OWN_DINNER:
                kind = {"kind": "skip", "text": ""}
            elif kind["kind"] in ("rye", "rest"):
                kind = {"kind": "ai", "text": ""}
        wanted = (chosen or {}).get(iso)
        if isinstance(wanted, dict) and wanted.get("kind") in (*DAY_KINDS, "ai", "pick"):
            name = str(wanted["kind"])
            text = str(wanted.get("text") or "").strip()[:300]
            kind = {"kind": name, "text": text if name == "fixed" else DAY_TEXTS.get(name, "")}
        if kind["kind"] == "fixed" and not kind["text"]:
            kind = {"kind": "ai", "text": ""}
        out[iso] = kind
    return out


def veg_dates(settings: dict[str, Any], dates: list[date]) -> list[date]:
    """The plan's days that must be a vegetarian dinner."""
    vegs = [f for f in settings.get("fixed_days") or [] if fixed_kind(f) == "veg"]
    return [d for d in dates if any(fixed_on(f, d) for f in vegs)]


# Dishes made of meat in pieces that simmer, never of minced meat: "Klassisk dansk
# gullasch" of hakket oksekød became meatballs in paprika sauce.
_NOT_MINCED = ("gullasch", "goulash", "gulasch", "stroganoff", "bourguignon", "oksegryde",
               "kalvegryde", "osso")  # fmt: skip
_MINCED = ("hakket", "hakkede", "hakkekød", "fars")


def count_of(number: int, one: str, more: str) -> str:
    """ "1 ret", "2 retter"."""
    return f"{number} {one if number == 1 else more}"


def on_day(day: dict[str, Any]) -> str:
    """A plan's day as the family reads it: "søndag 25/10"."""
    when = date.fromisoformat(day["date"])
    return f"{_WEEKDAYS[when.weekday()]} {when.day}/{when.month}"


def minced_for_pieces(plan: dict[str, Any], day: dict[str, Any]) -> str | None:
    """The minced meat on a day whose dish is made of meat in pieces, if any."""
    dish = set(_tokens(str(day.get("dish") or "")))
    if not any(word.startswith(kind) for word in dish for kind in _NOT_MINCED):
        return None
    uses = {str(name).lower() for name in day.get("uses") or []}
    for line in plan.get("shopping") or []:
        name = str(line.get("name") or "")
        # Only meat: "hakkede tomater" are in every stew.
        if name.lower() in uses and set(_tokens(name)) & set(_MINCED) and has_food(name, "meat"):
            return name
    return None


def check_plan(
    plan: dict[str, Any],
    settings: dict[str, Any],
    *,
    recent: list[str],
    due_ids: set[str],
    note: str = "",
    disliked: list[str] | None = None,
) -> list[str]:
    """What a plan gets wrong, each as a line the family understands.

    Repeats of the last weeks' dishes count by their main dish; a favourite that is
    due, or a dish the family asked for in the note, may of course repeat.
    """
    problems: list[str] = []
    days = plan.get("days") or []
    cooked = [d for d in days if is_cooked(d)]
    for day in cooked:
        dish = day["dish"]
        if day.get("favorite_id") in due_ids or in_text(dish, note) or day.get("type") == "fast":
            continue  # their own fixed pizza friday is no repeat
        if (earlier := matches_any(dish, recent)) is not None:
            same = dish.strip().lower() == earlier.strip().lower()
            problems.append(
                f'{on_day(day)}: "{dish}" har I fået inden for de seneste uger'
                if same
                else f'{on_day(day)}: "{dish}" ligner "{earlier}", som I har fået for nylig'
            )
    for day in cooked:
        if (minced := minced_for_pieces(plan, day)) is not None:
            problems.append(
                f'{on_day(day)}: "{day["dish"]}" laves af kød i tern, ikke af "{minced}"'
            )
    for day in cooked:
        if (bad := disliked_as(day["dish"], disliked or [])) is not None:
            problems.append(
                f'{on_day(day)}: "{day["dish"]}" er en variant af "{bad}", som I ikke kan lide'
            )
    seen: list[dict[str, Any]] = []
    for day in cooked:
        if (twice := matches_any(day["dish"], [d["dish"] for d in seen])) is not None:
            problems.append(
                f'{on_day(day)}: "{day["dish"]}" er samme ret som "{twice}" tidligere på ugen'
            )
        seen.append(day)
    # A fixed day is the family's own rule: leftovers on thursdays, or a dish.
    rest_days: set[str] = set()
    for fixed in settings.get("fixed_days") or []:
        text = str(fixed.get("text") or "")
        kind = fixed_kind(fixed)
        for day in days:
            if not fixed_on(fixed, date.fromisoformat(day["date"])):
                continue
            if kind == "veg":
                if day.get("type") != "vegetar" and not day.get("uses_leftovers_from"):
                    problems.append(
                        f"{on_day(day)}: skal være en vegetarret (fast "
                        f'vegetardag), ikke "{day["dish"]}"'
                    )
                continue
            if kind not in ("rest", "fixed"):
                continue
            if kind == "rest":
                rest_days.add(day["date"])
                if not (day.get("uses_leftovers_from") or _IS_LEFTOVERS.match(day["dish"])):
                    problems.append(
                        f'{on_day(day)}: skal være rester ({text}), ikke "{day["dish"]}"'
                    )
            elif (
                dish_key(text)
                and day.get("type") != "fast"  # the AI says it is the fixed day
                and not (same_dish(day["dish"], text) or in_text(day["dish"], text))
            ):
                problems.append(
                    f'{on_day(day)}: skal være "{text}" (fast dag), ikke "{day["dish"]}"'
                )
    # A fixed leftovers day is one of the leftover days, not one more.
    leftovers = [
        d
        for d in days
        if d["date"] in rest_days
        or ((d.get("uses_leftovers_from") or d.get("type") == "rester") and d.get("type") != "fast")
    ]
    wanted = max(settings.get("leftover_days") or 0, len(rest_days))
    if len(days) > 1 and len(leftovers) != wanted:
        problems.append(
            f"{count_of(len(leftovers), 'dag', 'dage')} med rester; I har bedt om {wanted}"
        )
    banned = {int(w) for w in settings.get("no_leftover_weekdays") or []}
    for day in leftovers:
        if day["date"] in rest_days:
            continue  # the family's own fixed leftovers day
        if date.fromisoformat(day["date"]).weekday() in banned:
            problems.append(
                f"{on_day(day)}: I vil ikke have rester om "
                f"{_WEEKDAYS[date.fromisoformat(day['date']).weekday()]}en"
            )
    for day in leftovers:
        source = day.get("uses_leftovers_from")
        before = next((d for d in days if d["date"] == source), None)
        if source and (before is None or not before.get("makes_leftovers")):
            problems.append(f"{on_day(day)}: rester af en ret, der ikke laves i dobbelt portion")
    # What the family can't eat: in no dish, and on no line of the list.
    lines_by_name = {
        str(line.get("name") or "").lower(): line for line in plan.get("shopping") or []
    }
    for day in cooked:
        names = [str(i.get("name") or "") for i in day.get("ingredients") or []]
        names += [
            name
            for name in day.get("uses") or []
            if name.lower() in lines_by_name and name not in names
        ]
        for ingredient, rule in food_conflicts(names, settings):
            if _is_read(plan, day, ingredient):
                continue  # what the shop writes is in it goes before its name
            problems.append(
                f'{on_day(day)}: "{day["dish"]}" bruger {ingredient}, men '
                f"familien har {rule} – lav retten uden, eller vælg en anden ret"
            )
    used = {name.lower() for day in cooked for name in day.get("uses") or []}
    # Something on the list that no dish is said to use.
    loose = [
        str(line["name"])
        for low, line in lines_by_name.items()
        if low and low not in used and not line.get("must_have") and not line.get("read")
    ]
    for item, rule in food_conflicts(loose, settings):
        problems.append(f"Indkøbslisten har {item}, men familien har {rule} – tag den af listen")
    vegetarian = sum(1 for d in cooked if d.get("type") == "vegetar")
    low, high = settings.get("min_vegetarian") or 0, settings.get("max_vegetarian") or 0
    if vegetarian < low:
        problems.append(
            f"{count_of(vegetarian, 'vegetarret', 'vegetarretter')}; I har bedt om mindst {low}"
        )
    elif vegetarian > high:
        problems.append(
            f"{count_of(vegetarian, 'vegetarret', 'vegetarretter')}; I har bedt om højst {high}"
        )
    limit = settings.get("max_cook_minutes_weekday") or 0
    for day in cooked:
        when = date.fromisoformat(day["date"])
        if limit and when.weekday() < 5 and (day.get("active_minutes") or 0) > limit:
            problems.append(
                f'{on_day(day)}: "{day["dish"]}" tager {day["active_minutes"]} '
                f"minutters aktiv tilberedning; højst {limit} på hverdage"
            )
    return problems
