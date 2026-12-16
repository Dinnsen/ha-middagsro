"""What the family can't have never goes to a shop without their yes.

Every line of a plan's shopping list is looked at, by its own words and by the
product it became, each time the plans are saved (``mark_plan``): whatever put the
product there - the AI, a recipe, an offer, a choice from before or another shop.
A line that breaks an allergy or something the family avoids, or that lost a diet
word on the way ("glutenfri rasp" became ordinary RASP), gets ``unsafe``: why, in
words. It is then always looked at first (matching.needs_review) and no send takes
it (``stop_unsafe``), until the family has said yes to just that (``approve``).

The words are judged where they stand: "frisk mozzarella" is milk though "frisk" has
"ris" in it, and "kyllingebryst med bacon" has pork though it is chicken. The shops
don't say what is in a product, so this reads names; what a name doesn't say (nuts in
a pesto called something else) can't be seen here, and the panel says so.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any

from .words import _tokens

if TYPE_CHECKING:
    from collections.abc import Iterable

# What is looked at apart: "fløde (eller kokosmælk)" is cream too.
_PARTS = re.compile(r"[,/()+&;]|\b(?:eller|og|med|samt|evt|m)\b\.?|\bo\.?lign\b", re.IGNORECASE)
_NOT_EGGS = ("pålæg", "indlæg", "tillæg", "oplæg", "anlæg", "forlæg")

# A rule's words, and those that say the thing is something else when they are in the
# same word ("kokosmælk") or just before it ("vegansk ost").
Words = tuple[tuple[str, ...], tuple[str, ...]]

_PLANTS = (
    "kokos",
    "havre",
    "mandel",
    "soja",
    "soya",
    "ris",
    "ærte",
    "cashew",
    "plante",
    "vegansk",
    "veganske",
    "vegan",
)
_NO_MILK = ("mælkefri", "mørk", "jordnød", "peanut", "nødde", "kakao")
_DAIRY = (
    "mælk", "fløde", "smør", "ost", "yoghurt", "yogurt", "skyr", "creme fraiche", "cremefraiche", "fraiche",
    "kvark", "hytteost", "parmesan", "parmigiano", "grana", "mozzarella", "feta", "is", "ymer", "kærnemælk",
    "chokolade", "ricotta", "mascarpone", "brie", "camembert", "cheddar", "halloumi", "gouda", "flødeis", "vaniljeis", "softice", "havarti", "danbo",
    "emmentaler", "gorgonzola", "burrata", "pecorino", "manchego", "tykmælk", "a38",
)  # fmt: skip

FOOD_WORDS: dict[str, Words] = {
    "gluten": (
        ("mel", "hvede", "pasta", "spaghetti", "penne", "fusilli", "fettuccine", "tagliatelle", "makaroni", "lasagne",
         "lasagneplader", "ravioli", "tortellini", "tortelloni", "gnocchi", "nudler", "brød", "boller", "bolle", "baguette",
         "flutes", "bulgur", "couscous", "perlecouscous", "rasp", "panko", "tortilla", "tortillas", "wrap", "wraps",
         "pita", "pitabrød", "naan", "kiks", "øl", "byg", "rug", "spelt", "seitan", "sojasauce", "sojasovs", "durum",
         "semulje", "croutoner", "tærtedej", "butterdej", "pizzadej", "pizzabund", "filodej"),
        ("glutenfri", "ris", "glas", "boghvede", "majs", "kikærte", "kikærter", "mandel", "kartoffel", "tamari",
         "sojabønne", "kokos", "linse", "bønne", "tapioka", "quinoa"),
    ),
    "lactose": ((*_DAIRY, "valle"), (*_PLANTS, *_NO_MILK, "laktosefri")),
    "milk": ((*_DAIRY, "valle", "kasein"), (*_PLANTS, *_NO_MILK)),
    "egg": (("æg", "mayonnaise", "mayo", "remoulade", "bearnaise", "hollandaise", "aioli", "marengs"),
            ("æggefri", "vegansk", "vegan")),
    "nuts": (
        ("nødder", "nødde", "nød", "mandel", "mandler", "hasselnød", "valnød", "cashew", "cashewnødder", "pistacie", "pekan",
         "paranød", "macadamia", "marcipan", "nougat", "pesto", "nutella", "nøddesmør", "praline"),
        ("muskat", "kokos", "jordnød", "peanut"),
    ),
    "peanuts": (("peanut", "peanuts", "jordnød", "jordnødder", "satay"), ()),
    "soy": (("soja", "soya", "tofu", "edamame", "miso", "tempeh", "teriyaki", "hoisin"), ()),
    "sesame": (("sesam", "tahin", "tahini", "hummus"), ()),
    "celery": (("selleri", "bladselleri", "knoldselleri"), ()),
    "mustard": (("sennep", "dijon"), ()),
    "sulphites": (("vin", "hvidvin", "rødvin", "portvin", "madeira", "sherry", "rosiner", "tørrede abrikoser", "tørrede figner", "tørrede svesker", "tørret frugt", "tørrede tranebær"), ()),
    "fish": (
        ("fisk", "laks", "torsk", "tun", "sej", "mørksej", "rødspætte", "makrel", "sild", "sildefileter", "fiskesauce",
         "ansjos", "ansjoser", "sardin", "sardiner", "kuller", "kulmule", "helleflynder", "hoki", "ørred", "pangasius",
         "stenbider", "worcestershire", "fiskefrikadeller", "surimi"),
        (),
    ),
    "shellfish": (("rejer", "reje", "krebs", "hummer", "krabbe", "jomfruhummer", "scampi", "skaldyr"), ()),
    "molluscs": (("muslinger", "musling", "østers", "blæksprutte", "calamari", "snegle"), ()),
    "lupin": (("lupin",), ()),
    "beef": (
        ("okse", "bøf", "oksekød", "hakkebøf", "hakkebøffer", "entrecote", "ribeye", "cuvette", "culotte",
         "roastbeef", "kalv", "kalve", "steak", "pastrami"),
        ("svine", "kyllinge", "kalkun", "vegansk", "plante", "fiske"),
    ),
    "pork": (
        ("svin", "svine", "gris", "grise", "bacon", "skinke", "flæsk", "medister", "spareribs", "nakke", "pølse",
         "pølser", "kotelet", "koteletter", "mørbrad", "pepperoni", "salami", "chorizo", "pancetta", "prosciutto",
         "serrano", "parmaskinke", "hamburgerryg", "kamsteg", "leverpostej", "nduja"),
        ("okse", "kylling", "kyllinge", "kalkun", "lamme", "kalve", "vegansk", "plante", "vegetar", "vegetariske"),
    ),
    "spicy": (("chili", "jalapeño", "jalapeno", "sriracha", "cayenne", "sambal", "harissa", "stærk", "stærke"),
              ("sød", "sweet", "mild", "milde")),
}  # fmt: skip
_POULTRY = (
    "kød", "kylling", "kalkun", "lam", "lamme", "fars", "and", "andebryst", "andelår", "hønse", "høne", "frikadeller", "kebab",
    "kødboller", "postej", "vildt",
)  # fmt: skip
_NO_MEAT = (
    "fisk",
    "fiske",
    "lakse",
    "vegetar",
    "vegetarisk",
    "vegetariske",
    "vegansk",
    "veganske",
    "plante",
    "plantebaseret",
    "kødfri",
    "soja",
)
FOOD_WORDS["meat"] = (
    tuple(dict.fromkeys((*_POULTRY, *FOOD_WORDS["beef"][0], *FOOD_WORDS["pork"][0]))),
    _NO_MEAT,
)
FOOD_WORDS["animal_products"] = (
    tuple(
        dict.fromkeys(
            (
                *FOOD_WORDS["meat"][0],
                *FOOD_WORDS["fish"][0],
                *FOOD_WORDS["shellfish"][0],
                *FOOD_WORDS["molluscs"][0],
                *FOOD_WORDS["egg"][0],
                *FOOD_WORDS["milk"][0],
                "honning",
                "gelatine",
                "husblas",
            )
        )
    ),
    (*_PLANTS, *_NO_MEAT, "mælkefri", "æggefri", "mørk"),
)

FOOD_LABELS = {
    "gluten": "allergi over for gluten", "lactose": "laktoseintolerans", "milk": "mælkeallergi",
    "egg": "ægallergi", "nuts": "nøddeallergi", "peanuts": "jordnøddeallergi", "soy": "sojaallergi",
    "sesame": "sesamallergi", "celery": "selleriallergi", "mustard": "sennepsallergi",
    "fish": "fiskeallergi", "shellfish": "skaldyrsallergi", "molluscs": "allergi over for bløddyr",
    "lupin": "lupinallergi", "sulphites": "sulfitallergi", "meat": "ikke kød", "pork": "ikke svinekød", "beef": "ikke oksekød",
    "animal_products": "vegansk mad", "spicy": "ikke stærk mad",
}  # fmt: skip

# Words that only count when they stand alone: "is" is not in "ris" or "grise".
_WHOLE = {
    "is",
    "and",
    "øl",
    "vin",
    "rug",
    "byg",
    "sej",
    "tun",
    "mel",
    "lam",
    "nød",
    "ost",
    "æg",
    "hoki",
    "a38",
}
# ... and these as the end of a word too: skummetmælk has "mælk", flødeost "ost".
_ENDS = {"mel", "ost", "nød", "øl", "vin"}
_NOT_ENDS = {
    "øl": ("køl",),
    "mel": ("karamel", "kamel", "tummel"),
    "vin": ("svin",),
    "ost": ("kost", "toast", "rost", "råkost"),
}
# ... and the start of a longer one ("tunsalat", "rugbrød"), but for these.
_STARTS: dict[str, tuple[str, ...]] = {
    "tun": ("tung", "tune"),
    "rug": (),
    "byg": ("bygn",),
    "mel": ("melon", "melis", "mell", "meld"),
    "ost": (),
}
# Bread and the like is nearly always made with wheat too, whatever it is named after.
_WHEAT_TOO = {
    "brød", "bolle", "boller", "baguette", "flutes", "kiks", "pizzabund", "pizzadej", "tortilla", "tortillas",
    "wrap", "wraps",
}  # fmt: skip
# A paste, not pasta.
_PASTE = re.compile(r"\b(?:tomat|karry|curry|chili|miso)[ -]?pasta\b")
# "Uden" turns it round: "pesto uden nødder", "fri for mælk".
_WITHOUT = re.compile(
    r"\b(?:uden|fri for|ingen)\s+(?:tilsat\s+)?[\wæøå]+(?:\s*(?:,|og|eller)\s*[\wæøå]+)?",
    re.IGNORECASE,
)


def _says(token: str, word: str) -> bool:
    """Is a food word in a token: itself, the start or the end of a compound?"""
    if token == word:
        return True
    if word == "æg":
        return token.startswith(("ægge", "æggen")) or (
            token.endswith("æg") and token not in _NOT_EGGS
        )
    if word in _WHOLE:
        if word in _STARTS and token.startswith(word):
            return not token.startswith(_STARTS[word])
        return (
            word in _ENDS
            and len(token) > len(word) + 1
            and token.endswith(word)
            and not token.endswith(_NOT_ENDS.get(word, ()))
        )
    return len(word) > 2 and (token.startswith(word) or token.endswith(word))


def _excused(token: str, before: str, unless: Iterable[str]) -> bool:
    """Does the word itself, or the one just before, say it is something else?"""
    for word in unless:
        if token.startswith(word) and token != word:
            return True
        if before == word or (len(word) > 3 and before.startswith(word)):
            return True
    return False


def has_food(text: str, rule: str) -> str | None:
    """The word in a text that breaks a rule ("mælk"), or None."""
    words, unless = FOOD_WORDS[rule]
    # "Pesto uden nødder" says it itself, when what it is without is the rule's thing.
    for without in _WITHOUT.findall(text.lower()):
        if any(_says(t, w) for t in _tokens(without)[1:] for w in words if w not in _WHOLE):
            return None
    low = _PASTE.sub(" ", _WITHOUT.sub(" ", text.lower()))
    free = tuple(u for u in unless if u.endswith("fri"))
    for part in _PARTS.split(low):
        tokens = _tokens(part)
        if any(t.startswith(free) for t in tokens) if free else False:
            continue
        for word in words:
            if (
                " " in word
                and word in part
                and not any(t.startswith(tuple(unless)) for t in tokens)
            ):
                return word
        for index, token in enumerate(tokens):
            before = tokens[index - 1] if index else ""
            for word in words:
                if _says(token, word) and not _excused(
                    token, before, free if word in _WHEAT_TOO else unless
                ):
                    return word
    return None


_FREE_VERSION = {"gluten": "glutenfri", "lactose": "laktosefri"}
AVOID_RULES = ("meat", "pork", "beef", "animal_products", "spicy")
MAX_APPROVED = 500


def own_words(text: str) -> list[str]:
    """The single things in the family's own words ("kiwi, jordbær"): not sentences."""
    found = []
    for part in re.split(r"[,;\n/]|\bog\b", str(text or "").lower()):
        words = re.findall(r"[a-zæøåé]+", part)
        if len(words) == 1 and len(words[0]) > 2:
            found.append(words[0])
    return found


def is_own_word(text: str, word: str) -> bool:
    stem = word.removesuffix("er").removesuffix("e")
    return any(
        t == word or t.startswith(word) or (len(stem) > 3 and t.startswith(stem))
        for t in _tokens(text.lower())
    )


# ------------------------------------------------------------------ diet words

_DIETS = {
    "glutenfri": ("glutenfri", "gluten fri"),
    "laktosefri": ("laktosefri", "laktose fri", "lactofree", "lactosefri", "mælkefri"),
    "mælkefri": ("mælkefri",),
    "æggefri": ("æggefri", "vegansk", "vegan"),
    "nøddefri": ("nøddefri",),
    "vegansk": ("vegansk", "vegan", "plante"),
    "plantebaseret": ("plante", "vegansk", "vegan"),
    "vegetarisk": ("vegetar", "vegansk", "vegan", "plante"),
}
# What has no gluten, milk ... by what it is made of, though it doesn't say "fri".
_FREE_BY_KIND = {
    "glutenfri": ("ris", "majs", "boghvede", "kikært", "linse", "quinoa", "tapioka", "kartoffel"),
    "laktosefri": ("kokos", "havre", "soja", "soya", "mandel"),
    "mælkefri": ("kokos", "havre", "soja", "soya", "mandel", "vegansk", "plante"),
    "plantebaseret": ("kokos", "havre", "soja", "soya", "mandel", "ærte"),
    "vegansk": ("kokos", "havre", "soja", "soya", "mandel", "ærte", "tofu"),
}
# "Kokosyoghurt" is not yoghurt, "kalkunbacon" not bacon: what it is made of must hold.
_MADE_OF = re.compile(
    r"\b(kokos|havre|soja|soya|mandel|ris|ærte|cashew)[ -]?(?:mælk|yoghurt|yogurt|fløde|drik|creme|is)\b"
    r"|\b(kalkun|okse|kyllinge|lamme|vegetar|veganske?)[ -]?(?:bacon|skinke|pølser?|chorizo|pepperoni|salami)\b",
    re.IGNORECASE,
)


def diet_words(text: str) -> list[str]:
    """What a name asks for that an ordinary product is not ("glutenfri", "kokos")."""
    low = " ".join(str(text or "").lower().split())
    found = [diet for diet in _DIETS if re.search(rf"\b{diet}t?e?\b", low)]
    for made in _MADE_OF.finditer(low):
        found.append((made[1] or made[2]).lower())
    return list(dict.fromkeys(found))


def _has_diet(diet: str, product: str) -> bool:
    if diet in _DIETS:
        return any(w in product for w in _DIETS[diet]) or any(
            t.startswith(_FREE_BY_KIND.get(diet, ("\0",))) for t in _tokens(product)
        )
    same = {"soya": "soja", "kyllinge": "kylling", "veganske": "vegansk"}.get(diet, diet)
    return same in product.replace("soya", "soja")


# ------------------------------------------------------------------ a line of the list


def _product_text(line: dict[str, Any]) -> str:
    """What is bought for a line, as the shop writes it (empty: only a name)."""
    if line.get("buy_at"):
        return str(line.get("chain_heading") or "")
    product = line.get("product") or line.get("avis_item") or {}
    return ", ".join(
        str(text)
        for text in (product.get("name"), product.get("underline"), *(product.get("labels") or []))
        if text
    )


def says_free(allergy: str, *texts: str | None) -> bool:
    """Does a product say it is made without gluten or lactose (name, text, labels)?"""
    words = _DIETS.get(_FREE_VERSION.get(allergy, ""), ())
    low = " ".join(text for text in texts if text).lower()
    return any(word in low for word in words)


def free_words(line: dict[str, Any], settings: dict[str, Any]) -> list[str]:
    """What a line that is only a name must say on the list: "glutenfri"."""
    if _product_text(line) or line.get("buy_at"):
        return []
    name = str(line.get("name") or "")
    return [
        word
        for rule, word in _FREE_VERSION.items()
        if rule in (settings.get("allergies") or []) and has_food(name, rule)
    ]


def free_name(line: dict[str, Any]) -> str:
    """A line's name as it is written on a list."""
    words = [w for w in line.get("free") or [] if w not in str(line["name"]).lower()]
    return f"{line['name']} ({', '.join(words)})" if words else str(line["name"])


def conflicts(line: dict[str, Any], settings: dict[str, Any]) -> list[str]:
    """Why a line can't be bought without the family's yes, in words."""
    name = str(line.get("name") or "")
    product = _product_text(line)
    low = product.lower()
    found: list[str] = []
    for rule in [*(settings.get("allergies") or []), *(settings.get("avoid") or [])]:
        if rule not in FOOD_WORDS:
            continue
        # Gluten and lactose have a free-from version of most things.
        free = _FREE_VERSION.get(rule)
        if free and (not product or any(w in low for w in _DIETS[free])):
            continue
        bad = has_food(product, rule) if product else None
        if not bad and has_food(name, rule):
            # The line says milk and the product doesn't: fine only when the product
            # says it is something else (havredrik).
            unless = FOOD_WORDS[rule][1]
            if not product or not any(t.startswith(tuple(unless)) for t in _tokens(low) if unless):
                bad = name
        if bad:
            found.append(FOOD_LABELS[rule])
    for text in (settings.get("allergies_other"), settings.get("avoid_other")):
        found += [w for w in own_words(str(text or "")) if is_own_word(f"{name} {low}", w)]
    if product:
        wanted = dict.fromkeys([*(line.get("diet") or []), *diet_words(name)])
        found += [f"skal være {d}" for d in wanted if not _has_diet(d, low)]
    return list(dict.fromkeys(found))


def product_key(line: dict[str, Any]) -> str:
    """What is bought for a line: the product, another shop's item, or just the name."""
    if line.get("buy_at"):
        return f"{line['buy_at']}:{str(line.get('chain_heading') or '').lower()}"
    product = line.get("product") or line.get("avis_item") or {}
    return str(product.get("id") or product.get("name") or f"name:{line.get('name')}").lower()


# What a yes is remembered for from plan to plan: it is about comfort or taste. A yes
# to an allergen is for that one line only: a recipe or a product can change.
_REMEMBERED = {FOOD_LABELS["lactose"], *(FOOD_LABELS[rule] for rule in AVOID_RULES)}


def is_unsafe(line: dict[str, Any]) -> bool:
    """Does a line wait for the family's yes?"""
    return bool(line.get("unsafe"))


def approve(line: dict[str, Any], approved: dict[str, list[str]]) -> None:
    """The family says yes to a line as it is: this product, for these reasons."""
    why = line.pop("unsafe", None)
    if not why:
        return
    line["unsafe_ok"] = {"for": product_key(line), "why": why}
    if keep := [reason for reason in why if reason in _REMEMBERED]:
        key = product_key(line)
        approved[key] = sorted({*(approved.pop(key, None) or []), *keep})
        while len(approved) > MAX_APPROVED:
            del approved[next(iter(approved))]


def mark_plan(
    plan: dict[str, Any], settings: dict[str, Any], approved: dict[str, list[str]] | None = None
) -> None:
    """Write on a plan's lines what the family must say yes to first.

    Not on what the family put there themselves, nor on what is bought already. An
    item without a product gets its diet word instead ("Spaghetti (glutenfri)")."""
    for line in plan.get("shopping") or []:
        if not isinstance(line, dict):
            continue
        if any(line.get(key) for key in ("sent", "bought", "done")):
            line.pop("unsafe", None)
            continue
        free = free_words(line, settings)
        if free:
            line["free"] = free
        else:
            line.pop("free", None)
        if line.get("added") or line.get("must_have"):
            line.pop("unsafe", None)
            continue
        key = product_key(line)
        yes = line.get("unsafe_ok") or {}
        fine = {*((approved or {}).get(key) or []), *(yes["why"] if yes.get("for") == key else [])}
        if why := [reason for reason in conflicts(line, settings) if reason not in fine]:
            line["unsafe"] = why
        else:
            line.pop("unsafe", None)


def stop_unsafe(lines: list[dict[str, Any]]) -> None:
    """Refuse a send with something the family can't have on it."""
    from .errors import _invalid  # noqa: PLC0415

    waiting = [line for line in lines if is_unsafe(line)]
    if waiting:
        raise _invalid(
            "unsafe_items",
            items=", ".join(f"{line['name']} ({', '.join(line['unsafe'])})" for line in waiting),
        )
