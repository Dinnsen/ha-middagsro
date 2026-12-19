"""Amounts and packages: base units, package sizes and how many to buy."""

from __future__ import annotations

import logging
import math
import re
from typing import Any

from .api import Product
from .ingredients import (
    BAKING,
    CANNED,
    CEREAL,
    CHEESE,
    COUNT_WORDS,
    DAIRY,
    FROZEN,
    FRUIT,
    HERB,
    NUTS,
    OIL,
    PASTA,
    SAUCE,
    SPICE,
    STOCK,
    VEG,
    Spec,
    spec_for,
)
from .lexicon import parts
from .words import _tokens

_LOGGER = logging.getLogger(__name__)


_SIZE_MULTI = re.compile(
    r"(\d+)\s*[xX]\s*(\d+(?:[.,]\d+)?)\s*(KG|GR|G|LTR|LITER|L|ML|CL|DL)\b", re.IGNORECASE
)


_SIZE = re.compile(r"(\d+(?:[.,]\d+)?)\s*(KG|GR|G|LTR|LITER|L|ML|CL|DL|STK)\b", re.IGNORECASE)


_UNIT_BASE = {
    "kg": ("g", 1000),
    "gr": ("g", 1),
    "g": ("g", 1),
    "ltr": ("ml", 1000),
    "liter": ("ml", 1000),
    "l": ("ml", 1000),
    "dl": ("ml", 100),
    "cl": ("ml", 10),
    "ml": ("ml", 1),
    "stk": ("stk", 1),
    "stk.": ("stk", 1),
    "pcs": ("stk", 1),
    "pk": ("pack", 1),
    "pakke": ("pack", 1),
    "pakker": ("pack", 1),
    "dåse": ("pack", 1),
    "dåser": ("pack", 1),
    "pose": ("pack", 1),
    "poser": ("pack", 1),
    "bakke": ("pack", 1),
    "bakker": ("pack", 1),
    "flaske": ("pack", 1),
    "flasker": ("pack", 1),
    "glas": ("pack", 1),
}


def to_base(amount: float, unit: str | None) -> tuple[str, float] | None:
    """Convert an amount to grams, millilitres or pieces."""
    if not unit:
        return None
    base = _UNIT_BASE.get(unit.strip().lower().rstrip("."))
    if not base:
        return None
    return base[0], amount * base[1]


def package_size(underline: str | None) -> tuple[str, float] | None:
    """Read the package size from REMA's underline, e.g. '500 GR. / REMA 1000'."""
    if not underline:
        return None
    text = underline.split("/")[0]
    if match := _SIZE_MULTI.search(text):
        count = int(match.group(1))
        size = to_base(float(match.group(2).replace(",", ".")), match.group(3))
        return (size[0], size[1] * count) if size else None
    if match := _SIZE.search(text):
        return to_base(float(match.group(1).replace(",", ".")), match.group(2))
    return None


# ------------------------------------------------------------------ what a thing weighs

# What one piece weighs, where the catalogue doesn't say or a dish means another piece:
# by a word of the name first (a "hjertesalat" is no iceberg), then by the thing's key.
_PIECE_WORDS = {
    "hakkebøf": 100, "hakkebøffer": 100, "bøf": 150, "bøffer": 150, "jordskok": 60, "jordskokker": 60,
    "flute": 250, "flutes": 250, "baguette": 250, "baguettes": 250, "baguetter": 250, "hotdogbrød": 30, "pølsebrød": 30, "hjertesalat": 150,
    "radiser": 10, "radise": 10, "kohlrabi": 300, "persillerod": 100, "persillerødder": 100,
    "fersken": 130, "ferskner": 130, "nektarin": 130, "nektariner": 130, "kiwi": 80, "figen": 50,
    "figner": 50, "blomme": 60, "blommer": 60, "melon": 1500, "vandmelon": 3000, "pomelo": 900,
    "grapefrugt": 300, "squash": 300, "hokkaido": 1200, "græskar": 1500, "knoldselleri": 700,
    "schnitzel": 130, "schnitzler": 130, "fiskefrikadeller": 60, "frikadeller": 60, "falafel": 25,
    "røsti": 60, "croissant": 60, "croissanter": 60, "toastbrød": 30, "bolle": 60, "boller": 60,
    "gyoza": 20, "gyozas": 20, "dumpling": 25, "dumplings": 25, "forårsrulle": 60, "forårsruller": 60,
    "wonton": 15, "wontons": 15, "dimsum": 25, "vaniljestang": 2.5, "vaniljestænger": 2.5,
    "laurbærblad": 0.2, "laurbærblade": 0.2, "tartelet": 20, "tarteletter": 20, "tarteletskal": 20,
    "tarteletskaller": 20, "limeblad": 0.3, "limeblade": 0.3, "kaffirlimeblade": 0.3, "nellike": 0.1,
    "nelliker": 0.1, "kardemommekapsler": 0.2, "stjerneanis": 1, "kanelstang": 3, "kanelstænger": 3,
}  # fmt: skip
_PIECE_KEYS = {
    "svinekoteletter": 100, "nakkekoteletter": 130, "torsk": 100, "fiskefilet": 100, "laks": 100,
    "entrecote": 200, "oksemørbrad": 1200, "svinemørbrad": 500, "and": 300, "baguette": 250,
    "tærtedej": 275, "pizzadej": 400, "naanbrød": 130, "tacoskaller": 11, "lasagneplader": 18, "mozzarella": 125, "kyllingevinger": 80,
    "rugbrød": 50, "rejer": 10, "pommes frites": 8, "chorizo": 100, "bacon": 20, "parmesan": 200,
    "majs": 250, "oliven": 4, "soltørrede tomater": 8, "artiskok": 30, "dadler": 8, "spinat": 200,
    "persille": 40, "grønne bønner": 6, "ananas": 1200, "filodej": 25, "butterdej": 85, "pitabrød": 47, "tortilla": 46,
}  # fmt: skip
# What a centimetre of a root weighs.
_PER_CM = {"ingefær": 5, "gurkemeje": 3}
# What a slice weighs; any other thing is cut in eight to a package.
_SLICE = {
    "serranoskinke": 15, "parmaskinke": 15, "skinke": 15, "bacon": 20, "brød": 40, "rugbrød": 50,
    "ost": 20, "cheddar": 20, "salami": 8, "chorizo": 5, "mozzarella": 15, "toastbrød": 30,
}  # fmt: skip
# How many grams a millilitre of it is ("3 dl ris"), by the thing, else by its kind.
_DENSITY = {
    "ris": 0.85, "risotto ris": 0.85, "pasta": 0.4, "couscous": 0.75, "bulgur": 0.8, "quinoa": 0.75,
    "linser": 0.8, "hvedemel": 0.6, "rugmel": 0.6, "maizena": 0.6, "sukker": 0.85, "rasp": 0.4,
    "havregryn": 0.4, "kakao": 0.5, "honning": 1.4, "ahornsirup": 1.3, "tomatpuré": 1.1,
    "spinat": 0.15, "salat": 0.15, "kokosmel": 0.4, "sesamfrø": 0.6, "mandler": 0.6, "rosiner": 0.6,
    "majs": 0.65, "ærter": 0.6, "frosne ærter": 0.6, "parmesan": 0.4, "champignon": 0.3,
    "peanutbutter": 1.1, "smør": 0.95, "løg": 0.6, "hytteost": 1.0, "flødeost": 1.0,
}  # fmt: skip
_DENSITY_OF_KIND = (
    (frozenset({HERB}), 0.2), (frozenset({CHEESE}), 0.4), (frozenset({SPICE}), 0.5),
    (frozenset({BAKING}), 0.6), (frozenset({CEREAL}), 0.4), (frozenset({PASTA}), 0.8),
    (frozenset({NUTS}), 0.6), (frozenset({VEG, FRUIT, FROZEN}), 0.55), (frozenset({OIL}), 0.92),
    (frozenset({DAIRY, SAUCE, CANNED}), 1.0),
)  # fmt: skip
# The usual can, for "2 dåser" where the shop's is a mini can or a pack of three.
_USUAL_PACK = {
    "kokosmælk": 400, "hakkede tomater": 400, "flåede tomater": 400, "kidneybønner": 400,
    "kikærter": 400, "sorte bønner": 400, "hvide bønner": 400, "bacon": 200,
    "creme fraiche": 200, "hytteost": 250,
}  # fmt: skip
# What one portion of a side takes, for a recipe that names it without an amount ("Kartofler").
_PORTION = {
    "kartofler": 250, "bagekartofler": 250, "ris": 75, "pasta": 100, "spaghetti": 100, "nudler": 75,
    "bulgur": 70, "couscous": 70, "quinoa": 70, "perlebyg": 70, "pommes frites": 200,
}  # fmt: skip


def portion(name: str, portions: float) -> dict[str, float] | None:
    """What a side named without an amount takes for so many portions; None if not a side."""
    grams = _PORTION.get(spec_for(name).key)
    return {"g": round(grams * portions)} if grams and portions > 0 else None


# How many a bunch or a bag holds, when its size isn't written ("1 BDT.", "1 POSE").
_IN_A_BUNCH = {"forårsløg": 8, "radiser": 12, "radise": 12, "hjertesalat": 2, "asparges": 20,
               "gulerødder": 8, "citrongræs": 3}  # fmt: skip


def piece_weight(name: str, piece_g: int | None = None) -> float | None:
    """What one of a thing weighs, in grams; None when it isn't known."""
    words = _tokens(name)
    if found := next((_PIECE_WORDS[w] for w in reversed(words) if w in _PIECE_WORDS), None):
        small = {"mini", "små"} & set(words) and found >= 200
        return 75 if small else found
    if not name:
        return piece_g
    if any(w.startswith("mini") and w.endswith(("baguette", "baguettes")) for w in words):
        return 75
    spec = spec_for(name)
    return _PIECE_KEYS.get(spec.key) or spec.piece_g or piece_g


def _density(name: str) -> float | None:
    if not name:
        return 1.0
    spec = spec_for(name)
    if found := _DENSITY.get(spec.key):
        return found
    if spec.entry is None:
        return None
    return next((d for kinds, d in _DENSITY_OF_KIND if spec.kinds & kinds), None)


# ------------------------------------------------------------------ a recipe's amount

SPOON = "spoon"  # ml by the spoonful: never more than a package says by itself
USUAL = "usual"  # a usual can or pack of it, as a recipe means it ("1 dåse kokosmælk")
_MEASURES = {
    **dict.fromkeys(("spsk", "spk", "spiseske", "spiseskeer", "tbsp"), (SPOON, 15.0)),
    **dict.fromkeys(("tsk", "tskf", "teske", "teskeer", "tsp"), (SPOON, 5.0)),
    **dict.fromkeys(("kop", "kopper"), ("ml", 250.0)),
    "gram": ("g", 1.0),
    "kilo": ("g", 1000.0),
    "kilogram": ("g", 1000.0),
    "mg": ("g", 0.001),
    "pund": ("g", 500.0),
    "par": ("stk", 2.0),
}
_PINCH = {"nip", "knsp", "knivspids", "drys", "drys.", "skvæt", "stænk", "klat", "smule"}
_PIECES = {
    "", "stk", "styk", "stks", "styks", "x", "hoved", "hoveder", "knold", "knolde", "kugle", "kugler",
    "store", "stor", "stort", "små", "lille", "mellemstore", "mellemstor", "hele", "hel", "helt",
    "plade", "plader", "ark", "stykke", "stykker", "filet", "fileter", "bøf", "bøffer", "medium", "mellem",
}  # fmt: skip
_PACKS = {
    "pk", "pakke", "pakker", "pakning", "pose", "poser", "ps", "bakke", "bakker", "bk", "dåse", "dåser", "ds",
    "glas", "flaske", "flasker", "fl", "bæger", "bægre", "rulle", "ruller", "potte", "potter", "karton",
    "kartoner", "krt", "net", "tube", "tuber", "brik", "brikker", "boks", "bundt", "bundter", "bdt", "bt",
}  # fmt: skip
_NUMBER_OF_WORD = {"en": "1", "et": "1", "to": "2", "tre": "3", "fire": "4", "fem": "5", "seks": "6",
                   "halv": "1/2", "halvt": "1/2", "halve": "1/2"}  # fmt: skip
_BRACKET = re.compile(
    r"\(\s*(à|a|ca\.?)?\s*(\d+(?:[.,]\d+)?)\s*(g|gr|gram|kg|ml|cl|dl|l)\b", re.IGNORECASE
)


def measure(name: str, text: str, underline: str | None = None) -> dict[str, float] | None:
    """What a recipe asks for of an ingredient, in grams, millilitres, pieces, packages or
    spoonfuls: "3 dl" -> {"ml": 300}, "2 skiver" serrano -> {"g": 30}.

    {} when there is nothing to count ("lidt", "efter smag", a stock cube): some of it is
    enough. None for an amount that can't be read ("3 mål"). ``underline``: the size of
    the product the recipe is linked to, so "1 pk" of it is as much as that holds.
    """
    raw = str(text or "").strip().lower()
    if not raw:
        return {}
    spec = spec_for(name)
    if spec.kinds == frozenset({STOCK}):
        return {}  # "5 dl bouillon" is a cube or two
    first, _, rest = raw.partition(" ")
    if first in _NUMBER_OF_WORD:
        raw = f"{_NUMBER_OF_WORD[first]} {rest}"
    parsed = parse_amount(raw)
    if parsed is None:
        return {}
    number, unit = parsed
    if number <= 0 or unit in _PINCH:
        return {}
    if unit in _MEASURES:
        base, each = _MEASURES[unit]
        return {base: number * each}
    return _counted(spec, name, raw, number, unit, underline)


def _counted(
    spec: Spec, name: str, raw: str, number: float, unit: str, underline: str | None
) -> dict[str, float] | None:
    """An amount by weight, in packages ("2 dåser"), pieces or parts of a package."""
    base = to_base(number, unit)
    if base is not None and base[0] in ("g", "ml"):
        return {base[0]: base[1]}
    if unit in _PACKS:
        cup = unit in ("bæger", "bægre")  # a cup, whatever tub the recipe was linked to
        if (inside := _BRACKET.search(raw)) and (number == 1 or inside.group(1) in ("à", "a")):
            size = to_base(float(inside.group(2).replace(",", ".")), inside.group(3))
        else:
            size = None if cup else package_size(underline)
        usual = spec.key in _USUAL_PACK and (
            cup or unit in ("dåse", "dåser", "ds", "pakke", "pakker")
        )
        return {size[0]: number * size[1]} if size else {USUAL if usual else "pack": number}
    if unit in _PIECES:
        return {"stk": number}
    if unit == "cm" and (grams := _PER_CM.get(spec.key)):
        return {"g": number * grams}  # "3 cm ingefær"
    return _by_the_part(spec, name, number, unit) if unit in COUNT_WORDS else None


def _by_the_part(spec: Spec, name: str, number: float, unit: str) -> dict[str, float]:
    """ "3 fed hvidløg", "5 skiver serranoskinke", "2 kviste timian": parts of a package."""
    if unit in ("skive", "skiver"):
        weight = next((_SLICE[w] for w in _tokens(name) if w in _SLICE), _SLICE.get(spec.key))
        if weight:
            return {"g": number * weight}
    part = number / COUNT_WORDS[unit]
    return {"stk": part} if unit == "fed" else {"pack": part}


def weigh(parts: dict[str, float], name: str, piece_g: int | None = None) -> float | None:
    """An amount in grams, whatever it is written in; None when a part can't be weighed."""
    total = 0.0
    for part, quantity in parts.items():
        each: float | None
        if part == "g":
            each = 1.0
        elif part in ("ml", SPOON):
            each = _density(name)
        elif part == "stk":
            each = piece_weight(name, piece_g)
        else:
            each = _USUAL_PACK.get(spec_for(name).key) if name else None
        if each is None:
            return None
        total += quantity * each
    return total


# ------------------------------------------------------------------ how many packages


def sizes(underline: str | None) -> dict[str, float]:
    """Every size a product's underline says: "4 STK. / 300 GR." -> {"stk": 4, "g": 300}."""
    found: dict[str, float] = {}
    if first := package_size(underline):
        found[first[0]] = first[1]
        for amount, unit in _SIZE.findall(underline or ""):
            if base := to_base(float(amount.replace(",", ".")), unit):
                found.setdefault(*base)
    return found


def share(
    parts: dict[str, float], underline: str | None, name: str = "", piece_g: int | None = None
) -> tuple[float, float, bool]:
    """How many of a product an amount is (2.4 bags), how far that may be rounded down, and
    whether all of it could be counted."""
    size = sizes(underline)
    main = package_size(underline)
    count = slack = 0.0
    sure = True
    for part, quantity in parts.items():
        if quantity <= 0:
            continue
        if part in ("pack", USUAL):
            usual = _USUAL_PACK.get(spec_for(name).key) if part == USUAL else None
            if usual and main and main[0] in ("g", "ml") and main[1] < usual * 0.6:
                # Mini cans: as many as a usual can is, give or take.
                count += quantity * usual * 0.8 / main[1]
            elif usual and main and main[0] in ("g", "ml") and main[1] > usual * 1.8:
                count += quantity * usual / main[1]  # three in a pack
            else:
                count += quantity
            continue
        if part in size and size[part] > 0:  # both in grams, both in pieces
            # A whole duck "på ca. 3 kg" is one duck of 2.4 kg: animals aren't cut to weight.
            loose = _WHOLE_SLACK if part == "g" and whole(name, underline) else 0.05
            count, slack = count + quantity / size[part], max(slack, loose)
            continue
        if part == "stk" and not size:
            count += quantity / _in_a_bunch(name, underline)
            continue
        found = _other_unit(part, quantity, size, underline, name, piece_g)
        if found is None:
            sure = sure and part == SPOON
            count += _guess(part, quantity, size) if name else 0
        else:
            count, slack = count + found[0], max(slack, found[1])
    return count, slack, sure


_WHOLE_KEYS = frozenset({"and", "gås", "hel kylling", "perlehøne", "kalkun", "hel kalkun"})
_WHOLE_SLACK = 0.35  # how much lighter than the recipe's weight a whole one may be


def whole(name: str, underline: str | None = None) -> bool:
    """Is a thing a whole animal or fish, bought as one whatever it weighs?"""
    words = set(_tokens(f"{name} {underline or ''}"))
    if set(parts(name)) & {
        "bryst",
        "lår",
        "filet",
        "vinge",
        "inderfilet",
        "kød",
        "overlår",
        "underlår",
    }:
        return False
    return bool(words & {"hel", "hele", "helt"}) or spec_for(name).key in _WHOLE_KEYS


def _in_a_bunch(name: str, underline: str | None) -> float:
    words = set(_tokens(underline or ""))
    if not words & {"bdt", "bundt", "pose", "ps", "bakke", "bk", "net"}:
        return 1  # loose: sold per piece
    held = next((_IN_A_BUNCH[w] for w in _tokens(name) if w in _IN_A_BUNCH), None)
    return held or _IN_A_BUNCH.get(spec_for(name).key, 1)


def _other_unit(
    part: str, quantity: float, size: dict[str, float], underline: str | None, name: str,
    piece_g: int | None,
) -> tuple[float, float] | None:  # fmt: skip
    """An amount in another unit than the package's, by what the thing weighs."""
    piece = piece_weight(name, piece_g)
    if part == "stk":
        if not size.get("g") or not piece:
            return None
        loose = "vej selv" in str(underline).lower().replace('"', "")  # by weight, then
        per = size["g"] / piece if loose else pieces_per_package(("g", size["g"]), piece)
        return (quantity / per, 0.05) if per else None
    density = _density(name)
    grams = quantity if part == "g" else quantity * density if density else None
    found: tuple[float, float] | None = None
    if grams is None:
        found = None
    elif size.get("g"):
        found = grams / size["g"], 0.05
    elif size.get("ml"):
        found = (grams / density / size["ml"], 0.05) if density else None
    elif piece:
        # 500 g broccoli is one head of 400 g: it weighs about what the catalogue says.
        found = grams / piece / (size.get("stk") or 1), 0.3
    return found


def _guess(part: str, quantity: float, size: dict[str, float]) -> float:
    """An amount nothing is known to count by: about as many as it looks like."""
    if part == "stk" and size.get("g", 0) >= _A_PIECE:
        return quantity * _A_PIECE / size["g"]
    if part == "stk" and size.get("g"):
        # A bag lighter than a guessed piece holds many: one, and the family is asked
        # (law 7), never twenty bags of bay leaves.
        return 1.0
    return quantity if part == "stk" else 0.0


_A_PIECE = 150  # grams: what a piece nothing is known of is taken to weigh


MAX_PACKAGES = 20


def packages_needed(
    amount: float | None,
    unit: str | None,
    product: Product,
    piece_g: int | None = None,
    need: dict[str, float] | None = None,
    name: str = "",
) -> int:
    """How many packages of a product cover an amount.

    ``piece_g``: what one piece of the thing weighs, so "4 løg" of a 750 g bag is
    one bag, "2 stk" of something sold loose is two, and 600 g of a squash sold
    per piece is two. ``need``: the line's needs in each base unit, when its
    recipes wrote it in more than one ("300 g" and "1 pk"); each is counted in
    packages and they are added up, so nothing a recipe asked for is lost.
    ``name``: the ingredient, to know what its pieces, slices and decilitres weigh.
    """
    parts = dict(need or {})
    if not parts:
        base = to_base(amount, unit) if amount and amount > 0 else None
        parts = {base[0]: base[1]} if base else {}
    return packages_of(parts, product.underline, name, piece_g)[0]


def packages_of(
    parts: dict[str, float], underline: str | None, name: str = "", piece_g: int | None = None
) -> tuple[int, bool]:
    """How many packages an amount takes (one at least), and whether that was counted."""
    # Sizes are rounded: 1.02 kilo of a kilo bag is one bag.
    count, slack, sure = share(parts, underline, name, piece_g)
    wanted = max(1, math.ceil(round(count - slack, 4)))
    return min(MAX_PACKAGES, wanted), sure and wanted <= MAX_PACKAGES


def line_packages(line: dict[str, Any], product: Product, piece_g: int | None = None) -> int:
    """How many packages of a product a shopping line needs (its ``need`` too)."""
    return packages_of(base_need(line), product.underline, str(line.get("name") or ""), piece_g)[0]


def base_need(line: dict[str, Any]) -> dict[str, float]:
    """A line's needs in base units: {"g": 300, "pack": 1}; empty without an amount."""
    if line.get("need"):
        return {str(k): float(v) for k, v in line["need"].items()}
    base = to_base(float(line["amount"]), line.get("unit")) if line.get("amount") else None
    return {base[0]: base[1]} if base else {}


def pieces_per_package(size: tuple[str, float] | None, piece_g: float | None) -> float | None:
    """How many of a thing a package holds, from its weight and what one weighs:
    eight onions in a kilo bag, one chicken in a 1.1 kg chicken (a little lighter
    or heavier than the catalogue's guess is still one), a sixth of a lettuce in
    a 50 g box of shoots. None when either weight is unknown."""
    if not size or size[0] != "g" or size[1] <= 0 or not piece_g:
        return None
    ratio = size[1] / piece_g
    return ratio if ratio < 0.5 else max(1, int(ratio + 0.25))


_FRACTIONS = {"½": 0.5, "¼": 0.25, "¾": 0.75, "⅓": 1 / 3, "⅔": 2 / 3}


_AMOUNT_FORMS = (
    re.compile(r"^(\d+)?\s*([½¼¾⅓⅔])\s*"),  # 1½
    re.compile(r"^(\d+)\s+(\d+)\s*/\s*(\d+)\s*"),  # 1 1/2
    re.compile(r"^(\d+)\s*/\s*(\d+)\s*"),  # 1/2
    re.compile(r"^(\d+(?:[.,]\d+)?)\s*"),  # 2,5
)


def parse_amount(text: str) -> tuple[float, str] | None:
    """'1½ dl' -> (1.5, 'dl'), '2 x 400 g' -> (800, 'g'), '2-3 stk' -> (2, 'stk'); None without a number."""
    rest = re.sub(r"^(?:ca\.?|cirka)\s*", "", text.strip().lower())
    number: float | None = None
    for form in _AMOUNT_FORMS:
        if not (match := form.match(rest)):
            continue
        groups = match.groups()
        if form is _AMOUNT_FORMS[0]:
            number = float(groups[0] or 0) + _FRACTIONS[groups[1]]
        elif form is _AMOUNT_FORMS[1]:
            number = float(groups[0]) + _divided(groups[1], groups[2])
        elif form is _AMOUNT_FORMS[2]:
            number = _divided(groups[0], groups[1])
        else:
            number = float(groups[0].replace(",", "."))
        rest = rest[match.end() :]
        break
    if number is None:
        return None
    rest = re.sub(r"^-\s*\d+(?:[.,]\d+)?\s*", "", rest)  # "2-3": the smaller
    if times := re.match(r"^x\s*(\d+(?:[.,]\d+)?)\s*", rest):  # "2 x 400 g"
        number *= float(times.group(1).replace(",", "."))
        rest = rest[times.end() :]
    if not math.isfinite(number) or not 0 < number <= MAX_AMOUNT:
        return None  # "1/0 dl", a number nobody cooks with: it can't be read (law 7)
    unit = re.match(r"^([a-zæøå.]*)", rest)
    return number, (unit.group(1) if unit else "").rstrip(".")


MAX_AMOUNT = 50000.0  # 50 kg, 50 l or 50000 pieces: more is a slip of the site


def _divided(top: str, bottom: str) -> float:
    """A fraction of a recipe ("3/4"); nothing for one over nought."""
    under = float(bottom)
    return float(top) / under if under else math.nan


def add_amounts(line: dict[str, Any], other: dict[str, Any], piece_g: int | None = None) -> None:
    """Add another line's amount to a line: grams to grams, pieces to pieces, and
    pieces to grams when the catalogue knows what one weighs. Unlike units: the
    weight stands, or the bigger count."""
    needs = base_need(line)
    for part, quantity in base_need(other).items():
        needs[part] = needs.get(part, 0) + quantity
    if piece_g and {"g", "stk"} <= needs.keys():
        needs["g"] += needs.pop("stk") * piece_g
    # Written in more than one unit: every need is kept for counting packages.
    if len(needs) > 1:
        line["need"] = {part: round(quantity, 2) for part, quantity in needs.items()}
    mine = to_base(float(line["amount"]), line.get("unit")) if line.get("amount") else None
    theirs = to_base(float(other["amount"]), other.get("unit")) if other.get("amount") else None
    if mine is None or theirs is None:
        line["amount"] = max(float(line.get("amount") or 1), float(other.get("amount") or 1))
        return
    units = {"g": "g", "ml": "ml", "stk": "stk", "pack": "pk"}
    if mine[0] == theirs[0]:
        line["amount"], line["unit"] = mine[1] + theirs[1], units[mine[0]]
    elif piece_g and {mine[0], theirs[0]} == {"g", "stk"}:
        grams = (mine[1] if mine[0] == "g" else mine[1] * piece_g) + (
            theirs[1] if theirs[0] == "g" else theirs[1] * piece_g
        )
        line["amount"], line["unit"] = grams, "g"
    elif theirs[0] in ("g", "ml") and mine[0] not in ("g", "ml"):
        line["amount"], line["unit"] = theirs[1], units[theirs[0]]
    elif mine[0] not in ("g", "ml"):
        line["amount"] = max(mine[1], theirs[1])
    if line.get("unit") in ("g", "ml") and float(line["amount"]) > 10:
        line["amount"] = math.ceil(float(line["amount"]) / 10) * 10
    if line.get("unit") in ("stk", "pk"):
        line["amount"] = math.ceil(float(line["amount"]))
