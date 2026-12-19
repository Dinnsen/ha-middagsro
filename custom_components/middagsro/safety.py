"""What the family can't have never goes to a shop without their yes.

Every line of a plan's shopping list is looked at, by its own words and by the
product it became, each time the plans are saved (``mark_plan``): whatever put the
product there - the AI, a recipe, an offer, a choice from before or another shop.
What food has in it is told by allergens.py, in three steps:

* it has it: the line gets ``unsafe`` (why, in words). It is then always looked at first
  (matching.needs_review) and no send takes it (``stop_unsafe``), until the family has
  said yes to just that product for just those reasons (``approve``, ``take_back``).
* it may have it: ``may`` ("læs på pakken: kan indeholde mælk"). Bought as ever.
* nothing known. The texts say that this is no promise.

What is on a shop's list already, and what the family put there themselves, isn't stopped;
it gets ``has`` instead ("har mælk i"), so nobody is left to find out. The dinners of the
plans are marked the same way (``day["unsafe"]``), also for what is in the house and for a
plan made before the allergy was known.

The shop's own ingredient text, where it gives one, goes before the name; the names are
read where there is none. The family's own words are read by ``read_own``, and they are
shown what came of them.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
import logging
import re
from typing import TYPE_CHECKING, Any, Protocol

from .allergens import (
    HAS,
    MAY,
    NAME_OF,
    clean,
    denies,
    judge,
    judge_declaration,
    label_parts,
    tokens,
)
from .api import TJEK_DEALER_ID
from .letters import fold
from .lexicon import FORM_OF, HOME, PLAIN, THING_OF, _one_letter, parts
from .words import _tokens

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping

FOOD_LABELS = {
    "gluten": "allergi over for gluten", "lactose": "laktoseintolerans", "milk": "mælkeallergi",
    "egg": "ægallergi", "nuts": "nøddeallergi", "peanuts": "jordnøddeallergi", "soy": "sojaallergi",
    "sesame": "sesamallergi", "celery": "selleriallergi", "mustard": "sennepsallergi",
    "fish": "fiskeallergi", "shellfish": "skaldyrsallergi", "molluscs": "allergi over for bløddyr",
    "lupin": "lupinallergi", "sulphites": "sulfitallergi", "meat": "ikke kød", "pork": "ikke svinekød", "beef": "ikke oksekød",
    "animal_products": "vegansk mad", "spicy": "ikke stærk mad",
}  # fmt: skip
# What it is that is in it, as it is said to the family: "kan indeholde mælk".
WHAT = {
    "gluten": "gluten", "lactose": "laktose", "milk": "mælk", "egg": "æg", "nuts": "nødder",
    "peanuts": "jordnødder", "soy": "soja", "sesame": "sesam", "celery": "selleri",
    "mustard": "sennep", "fish": "fisk", "shellfish": "skaldyr", "molluscs": "bløddyr",
    "lupin": "lupin", "sulphites": "sulfit", "meat": "kød", "pork": "svinekød",
    "beef": "oksekød", "animal_products": "noget fra dyr", "spicy": "noget stærkt",
}  # fmt: skip

_LOGGER = logging.getLogger(__name__)
_FREE_VERSION = {"gluten": "glutenfri", "lactose": "laktosefri"}
_LABELS = frozenset(FOOD_LABELS.values())
# Words of doing that are food too: "smør formen", "sæt den på is".
_DOING = {"smør", "smøres", "smørt", "is", "and"}
AVOID_RULES = ("meat", "pork", "beef", "animal_products", "spicy")
MAX_APPROVED = 500
REMA_SHOP = TJEK_DEALER_ID  # the shop every yes was given in before they were kept by shop


@lru_cache(maxsize=32768)
def has_food(text: str, rule: str) -> str | None:
    """The word in a text that breaks a rule ("mælk"), or None."""
    level, word = judge(text, rule)
    return word if level == HAS else None


# ------------------------------------------------------------------ the family's own words


@dataclass(frozen=True, slots=True)
class Own:
    """What was made of the family's own words about what they can't have."""

    foods: tuple[str, ...] = ()  # food that is known: "kiwi"
    rules: tuple[str, ...] = ()  # one of the choices above, in their own words: "hvede"
    words: tuple[str, ...] = ()  # words not known as food: looked for as they are written
    unread: tuple[str, ...] = ()  # what nothing was made of
    slips: tuple[tuple[str, str], ...] = ()  # (written, read as): ("kyling", "kylling")


# One kind of food is more than its name: who can't have "svampe" can't have champignon.
KINDS: dict[str, str] = {
    "svamp": "champignon portobello shiitake østershat kantarel karljohan trøffel svampemix enoki",
    "løg": "rødløg forårsløg skalotteløg perleløg løgring bananskalotteløg",
    "kål": "hvidkål rødkål grønkål blomkål broccoli rosenkål spidskål savoykål kinakål pakchoi blomkålsris palmekål",
    "tomat": "cherrytomat ketchup passata tomatpuré tomatpure tomatsauce pizzasauce pastasauce soltørret gazpacho shakshuka marinara arrabbiata bolognese",
    "bønne": "kidneybønne butterbønne hestebønne sojabønne fladbønne edamame haricots",
    "bælgfrugt": "bønne kidneybønne butterbønne hestebønne sojabønne fladbønne linse kikært ært hummus falafel tofu edamame",
    "citrusfrugt": "citron lime appelsin mandarin klementin grapefrugt blodappelsin limesaft citronsaft appelsinjuice",
    "bær": "jordbær hindbær blåbær brombær solbær tranebær ribs kirsebær",
    "stenfrugt": "fersken nektarin abrikos blomme kirsebær",
    "kartoffel": "pommesfrites kartoffelbåd chips kartoffelmel kartoffelmos rösti gnocchi",
    "kylling": "høne nuggets",
    "ært": "sukkerært",
    "frugt": "æble pære banan appelsin",
    "indmad": "lever nyre hjerte leverpostej",
    "lever": "leverpostej",
    "ost": "mozzarella parmesan feta cheddar brie ricotta mascarpone flødeost hytteost halloumi skimmelost gouda salatost camembert emmentaler pecorino",
    "pasta": "spaghetti penne lasagneplade tagliatelle makaroni gnocchi ravioli tortellini fettuccine",
    # Food named by the dish or product it nearly always is, not by itself (r3mad: Lidl,
    # Netto and Bilka have no texts, so the name is all there is): "kikærter" is hummus.
    "kikært": "hummus falafel kikærtemel",
    "avocado": "guacamole",
    "hvidløg": "aioli tzatziki toum pesto gremolata skordalia",
    "agurk": "tzatziki raita cornichon asie gazpacho",
    "basilikum": "pesto",
    "kaffe": "tiramisu espresso cappuccino mokka macchiato",
    "chili": "jalapeño jalapeno sriracha sambal harissa tabasco chipotle gochujang",
    "chokolade": "kakao brownie nutella chocolat",
    "kakao": "chokolade brownie nutella chocolat",
    "oliven": "tapenade",
    "aubergine": "babaganoush moussaka melanzane ratatouille",
    "squash": "zucchini courgette ratatouille",
    "linse": "dahl dal",
    "koriander": "cilantro",
    "ingefær": "gari",
    "honning": "mjød",
    "peberfrugt": "snackpeber spidspeber ajvar paprika pimiento pimientos padron padrón piquillo muhammara peperonata",
    "kokos": "bounty raffaello lamington pinacolada piñacolada",
    "mandel": "marcipan mandelmel frangipane amaretti makron",
    "hasselnød": "nougat nutella gianduja",
    "majs": "babymajs majskolbe popcorn majsstivelse polenta nachos cornflakes tortillachips",
    "ris": "risotto risengrød rismel risnudel sushi risalamande paella arancini",
    "æble": "æblejuice æblemost cider",
}
KINDS = {kind: fold(more) for kind, more in KINDS.items()}  # read as the names are: "røsti"
_SAME = {
    "hør": "hørfrø",     "paprika": "peberfrugt", "svampe": "svamp", "citrus": "citrusfrugt", "citrusfrugter": "citrusfrugt",
    "bælgfrugter": "bælgfrugt", "bælgplanter": "bælgfrugt", "stenfrugter": "stenfrugt",
}  # fmt: skip
# What a sentence about an allergy has in it besides the food.
_ABOUT = frozenset(
    ["allergisk", "allergi", "allergier", "allergiker", "over", "for", "mod", "af", "på", "i", "til", "og", "er", "har", "får", "med", "uden", "ikke", "ingen", "aldrig", "må", "kan", "tåler", "taaler", "tåle", "lide", "spiser", "spise", "bryder", "sig", "om", "vil", "undgå", "undgår", "undgås", "helst", "gerne", "vi", "jeg", "han", "hun", "hende", "ham", "den", "det", "de", "dem", "os", "min", "mit", "mine", "vores", "barn", "børn", "børnene", "dreng", "drengen", "pige", "pigen", "søn", "sønnen", "datter", "datteren", "mand", "manden", "kone", "konen", "mor", "far", "lille", "store", "yngste", "ældste", "mellemste", "mindste", "kun", "bare", "meget", "lidt", "helt", "alt", "alle", "al", "slags", "form", "former", "type", "typer", "mad", "maden", "retter", "ret", "ting", "noget", "nogen", "som", "der", "så", "men", "eller", "samt", "også", "heller", "især", "specielt", "rå", "råt", "friske", "frisk", "kogt", "kogte", "stegt", "stegte", "bagt", "små", "stort", "grov", "grove", "fx", "eks", "f.eks", "evt", "ca", "dog", "mange", "mest", "stor", "svær", "kraftig", "livstruende", "alvorlig", "mild", "intolerant", "intolerans", "overfølsom", "over-for", "spor", "gram", "år", "årig", "vedkommende", "alene", "hele", "halve", "pga", "grund", "herunder", "inkl", "inklusive", "indeholder", "produkter", "produkt", "varer"]
)  # fmt: skip
_FINE_WITH = re.compile(
    r"\b(?:må (?:godt|gerne)|kan godt|tåler (?:godt|fint)|undtagen|bortset fra|men ikke|er ok\b)"
)
_PEPPER = re.compile(r"\b(?:rød|grøn|gul|sød|orange)e? peber\b")
_STRONG = re.compile(r"^(?:stærke?|stærkt|krydret|krydrede)$")


def _thing(word: str) -> tuple[str, ...]:
    """The parts of a word that is food, as lexicon.py has them; () when it isn't known."""
    if word in _SAME:
        return (_SAME[word],)
    if word in KINDS:
        return (word,)
    if word in _ABOUT or word in FORM_OF or word in PLAIN or word in HOME:
        return ()
    found = parts(word)
    return found if found and (found[-1] in THING_OF or found[0] in THING_OF) else ()


def _rule_of(word: str) -> str:
    """The rule a word is the name of ("hvede" is gluten), or nothing."""
    for known in (word, word.removesuffix("ne"), word.removesuffix("er"), word.removesuffix("r")):
        if known != "chili" and (rules := NAME_OF.get(known, frozenset()) - {"bird", "honey"}):
            # "Mælk" is milk and lactose both: the stricter one says it all.
            return next((r for r in ("milk", "meat") if r in rules), min(rules))
    return ""


def _slip(word: str) -> str:
    """The one food a word is with a letter wrong ("kyling"), or nothing."""
    if len(word) < 5:
        return ""
    known = {
        THING_OF.get(other, other): other
        for other in (*THING_OF, *NAME_OF)
        if abs(len(other) - len(word)) < 2 and other[0] == word[0] and _one_letter(word, other)
    }
    return next(iter(known.values())) if len(known) == 1 else ""


@lru_cache(maxsize=256)
def read_own(text: str) -> Own:
    """What the family wrote they can't have, read as food: "Mia er allergisk over for
    kiwi (også saft) og nødder" is kiwi, and the rule for nuts."""
    foods: list[str] = []
    rules: list[str] = []
    words: list[str] = []
    unread: list[str] = []
    slips: list[tuple[str, str]] = []
    low = _PEPPER.sub("peberfrugt", clean(text))
    for piece in re.split(r"[,;\n/&+]|(?<=\w)\.\s|\b(?:og|samt|eller)\b", low):
        part = " ".join(piece.split())
        if fine := _FINE_WITH.search(part):
            unread.append(part[fine.start() :].strip(" .!"))
            part = part[: fine.start()]
        left, found = [], False
        for word in re.findall(r"[a-zæøå]+", part):
            if _STRONG.match(word):
                rules.append("spicy")
            elif rule := _rule_of(word):
                rules.append(rule)
            elif word in _ABOUT:
                continue
            elif _thing(word):
                foods.append(word)
            elif (right := _slip(word)) and (_rule_of(right) or _thing(right)):
                slips.append((word, right))
                if rule := _rule_of(right):
                    rules.append(rule)
                else:
                    foods.append(right)
            else:
                left += [word] * (len(word) > 2)
                continue
            found = True
        if not found:
            words += left
            if part.strip(" ?!.") and not left and not fine:
                unread.append(part.strip(" .!"))
            elif part and not part.strip(" ?!."):
                unread.append(part)
    each = (foods, rules, words, unread, slips)
    return Own(*(tuple(dict.fromkeys(one)) for one in each))  # type: ignore[arg-type]


def own_words(text: str) -> list[str]:
    """The things in the family's own words that are looked for by name."""
    own = read_own(str(text or ""))
    return [*own.foods, *own.words]


_ONLY_NAMED = frozenset({"olie", "krydderi", "eddike"})
_SEASONING = ("krydderi", "olie", "smag")
# What begins like a food and is another: "peberfrugt" is no peber.
_NO_KIN = ("peberfrugt", "pebermynte", "peberrod", "blommetomat", "citrongræs", "citronmelisse",
           "citrontimian", "mandelkartof", "kålrabi")  # fmt: skip


@lru_cache(maxsize=16384)
def is_own_word(text: str, word: str) -> bool:
    """Is a thing (or one of its kind) in a name: "champignon" is svampe?"""
    thing = _thing(word)
    names = [parts(t) for t in tokens(text)]
    # "Olivenolie" is no olive, coffee no bean, and the spice for chicken no chicken.
    said = set(parts(text))
    for name in names:
        if len(name) > 1 and (name[-1] in _ONLY_NAMED or name[0] == "kaffe"):
            said -= set(name)
    if thing and thing != ("sodavand",):  # "cola" is not every soda
        kinds = {thing[0], *KINDS.get(thing[0], "").split()}
        kinds |= {more for kind in tuple(kinds) for more in KINDS.get(kind, "").split()}
        # A dish's name as it is written too: "brownie", "nachos" are no words of lexicon.py.
        if len(thing) == 1 and kinds & (said | {fold(t) for t in tokens(text)}):
            return True
        if len(thing) > 1 and set(thing) <= said:
            return True
    # A word not known as food, or a longer one nobody knows that begins with it.
    start = word if len(word) > 4 else "\0"
    stem = thing[0] if len(thing) == 1 and len(thing[0]) > 4 else start
    return any(
        t == word
        or (
            t.startswith((start, stem)) and not t.startswith(_NO_KIN) and not t.endswith(_SEASONING)
        )
        for t in tokens(text)
    )


def own_of(settings: Mapping[str, Any]) -> tuple[Own, Own]:
    """The family's own words, read: (what they can't have, what they avoid)."""
    return (
        read_own(str(settings.get("allergies_other") or "")),
        read_own(str(settings.get("avoid_other") or "")),
    )


def peanuts_too(settings: Mapping[str, Any]) -> bool:
    """Are peanuts looked for with the nuts? They are no nuts, but most who can't have
    the one are told to keep off the other: yes, until the family says they are fine."""
    ticked = settings.get("allergies") or []
    return "nuts" in ticked and "peanuts" not in ticked and not settings.get("peanuts_ok")


def rules_of(settings: Mapping[str, Any]) -> list[str]:
    """Every rule of the family: allergies first, then what they avoid, with those that
    are in their own words."""
    allergic, avoided = own_of(settings)
    found = [
        *(settings.get("allergies") or []),
        *(["peanuts"] if peanuts_too(settings) else []),
        *allergic.rules,
        *(settings.get("avoid") or []),
        *avoided.rules,
    ]
    return [rule for rule in dict.fromkeys(found) if rule in FOOD_LABELS]


def contents(text: str, settings: Mapping[str, Any]) -> dict[str, Any]:
    """A product's ingredient text for the panel: in pieces, what of the family's is in it,
    what may be, and what isn't named. Empty when the shop has none."""
    if not text:
        return {"parts": []}
    rules = rules_of(settings)
    own = [word for said in own_of(settings) for word in (*said.foods, *said.words)]
    out: dict[str, Any] = {"parts": label_parts(text, rules, own), "has": [], "may": [], "no": []}
    for rule in rules:
        if (said := judge_declaration(text, rule)) is not None:
            out["has" if said[0] == HAS else "may" if said[0] == MAY else "no"].append(WHAT[rule])
    for word in own:
        out["has" if is_own_word(text, word) else "no"].append(word)
    return out


def has_rules(settings: Mapping[str, Any]) -> bool:
    """Is there anything the family can't have?"""
    return bool(rules_of(settings)) or any(own.foods or own.words for own in own_of(settings))


def told(settings: Mapping[str, Any], texts: bool = False) -> dict[str, Any]:
    """What the panel says: all that is checked for (``checks``), whether a product's own
    ingredient text has been read (``texts``), and under the two fields of the settings what
    is looked for and what was not understood."""
    out: dict[str, Any] = {
        "peanuts_too": peanuts_too(settings),
        "texts": texts,
        "checks": list(
            dict.fromkeys(
                [
                    *(WHAT[rule] for rule in rules_of(settings)),
                    *(w for own in own_of(settings) for w in (*own.foods, *own.words)),
                ]
            )
        ),
    }
    for key, own in zip(("allergies_other", "avoid_other"), own_of(settings), strict=True):
        out[key] = {
            "looks_for": [
                *({"name": WHAT[rule], "more": "som krydset ovenfor"} for rule in own.rules),
                *({"name": food, "more": _more(food)} for food in own.foods),
            ],
            "words": list(own.words),
            "unread": list(own.unread),
            "slips": [{"wrote": wrote, "read": read} for wrote, read in own.slips],
        }
    return out


def _more(food: str) -> str:
    kinds = KINDS.get((_thing(food) or ("",))[0], "").split()[:4]
    return f"også {', '.join(kinds)} m.m." if kinds else ""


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


def _product_text(line: Mapping[str, Any]) -> str:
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


def free_words(line: Mapping[str, Any], settings: Mapping[str, Any]) -> list[str]:
    """What a line that is only a name must say on the list: "glutenfri". Also one moved to
    another shop by its name alone."""
    name = str(line.get("name") or "")
    if _product_text(line) or ((line.get("must_have") or line.get("added")) and " til " in name):
        return []  # "Kage til Anna": they know who it is for
    rules = rules_of(settings)
    return [word for rule, word in _FREE_VERSION.items() if rule in rules and has_food(name, rule)]


def free_name(line: Mapping[str, Any]) -> str:
    """A line's name as it is written on a list."""
    words = [w for w in line.get("free") or [] if w not in str(line["name"]).lower()]
    return f"{line['name']} ({', '.join(words)})" if words else str(line["name"])


def bare_name(line: Mapping[str, Any], settings: Mapping[str, Any]) -> str:
    """What is written for a line whose product the shop no longer takes: "Spaghetti
    (glutenfri)", never just "Spaghetti" to one who can't have it."""
    bare = {key: line.get(key) for key in ("name", "added", "must_have")}
    bare["name"] = bare["name"] or ""
    return free_name({**bare, "free": free_words(bare, settings)})


def sent_name(
    line: Mapping[str, Any], settings: Mapping[str, Any] | None = None, *, bare: bool = False
) -> str:
    """The one name a line is written with wherever it goes as words: REMA's app, another
    shop's list, eTilbudsavis, a to-do list (tests/test_r4mad_fixes.py reads every route).

    What the family picked in that shop is called as the shop calls it (another shop's
    heading); anything else is their own name with the word they can't do without
    ("Spaghetti (glutenfri)"), whatever product it had here. ``bare``: what was picked there
    is not bought (the shop refused it). Without ``settings``: the words the line was
    marked with."""
    heading = str(line.get("chain_heading") or "").strip() if line.get("buy_at") else ""
    if heading and not bare:
        return heading
    return free_name(line) if settings is None else bare_name(line, settings)


@dataclass(frozen=True, slots=True)
class Looked:
    """What was found about a line: why it must be asked about, what is in it, and what
    may be."""

    why: tuple[str, ...] = ()  # the reasons, as they are said ("mælkeallergi")
    has: tuple[str, ...] = ()  # what is in it ("mælk")
    may: tuple[str, ...] = ()  # what may be in it: read the package


def look(
    line: Mapping[str, Any],
    settings: Mapping[str, Any],
    declared: Mapping[str, str] | None = None,
    *,
    product_only: bool = False,
) -> Looked:
    """Look at a line by its name and by its product. ``declared``: the shop's own
    ingredient texts by product id. ``product_only``: the family wrote the name themselves,
    so only what the product has besides is news to them."""
    name = str(line.get("name") or "")
    product = _product_text(line)
    item = {} if line.get("buy_at") else line.get("product") or {}
    shelf = str(item.get("department") or "")
    text = (declared or {}).get(str(item.get("id") or "")) or ""
    why: list[str] = []
    has: list[str] = []
    may: list[str] = []
    for rule in rules_of(settings):
        level, _word = judge(name, rule)
        if not product:
            if level == HAS and rule not in _FREE_VERSION:
                # Gluten and lactose have a free-from version of most things.
                why.append(FOOD_LABELS[rule])
                has.append(WHAT[rule])
            elif level == MAY:
                may.append(WHAT[rule])
            continue
        asked, level = level, judge(product, rule, product=True, shelf=shelf)[0]
        said = judge_declaration(text, rule) if text else None
        if said is not None:
            # Its ingredients go before what its name is taken to mean: a pizza without
            # cheese is one. Only what it is itself ("LETMÆLK") stands.
            itself = judge(product, rule, product=True, own=True)[0] == HAS
            level = HAS if itself else said[0]
        elif level != HAS and asked and not denies(product, rule):
            # The line says milk and the product doesn't: it isn't said to be without.
            itself = judge(name, rule, own=True)[0] == HAS
            level = HAS if itself else level or MAY
        if product_only and asked == HAS:
            if level == HAS:  # what they named themselves: told, never stopped
                has.append(WHAT[rule])
            continue
        if level == HAS:
            why.append(FOOD_LABELS[rule])
            has.append(WHAT[rule])
        elif level == MAY:
            may.append(WHAT[rule])
    for own in own_of(settings):
        for word in (*own.foods, *own.words):
            named = is_own_word(name, word)
            if (named and not product_only) or (product and is_own_word(product, word) and not (named and product_only)) or (
                text and is_own_word(text, word)
            ):  # fmt: skip
                why.append(word)
                has.append(word)
    if product and not product_only:
        wanted = dict.fromkeys([*(line.get("diet") or []), *diet_words(name)])
        why += [f"skal være {d}" for d in wanted if not _has_diet(d, product.lower())]
    return Looked(*(tuple(dict.fromkeys(each)) for each in (why, has, may)))


def recipe_conflicts(
    recipe: Mapping[str, Any],
    settings: Mapping[str, Any],
    declared: Mapping[str, str] | None = None,
) -> list[tuple[str, str]]:
    """What in a recipe the family can't have: (what, why). In its ingredients with the
    other choice and the notes ("piskefløde (eller kokosmælk)") and in the products they are
    linked to - by the shop's ingredient text where there is one. A dish's name and, for an
    allergy, the steps and the tip are read for the food itself only: "server med ristede
    peanuts" isn't always among the ingredients, but "bag pizzaen" says nothing new.

    Gluten and lactose have a free-from version of most things, so they are no conflict."""
    rules = [rule for rule in rules_of(settings) if rule not in _FREE_VERSION]
    own = list(dict.fromkeys(w for said in own_of(settings) for w in (*said.foods, *said.words)))
    if not rules and not own:
        return []
    lean = {**settings, "allergies": rules, "avoid": [], "peanuts_ok": True}
    found: dict[tuple[str, str], None] = {}

    def read(text: str, itself: bool) -> None:
        for rule in rules:
            if judge(text, rule, own=itself)[0] == HAS:
                found[(text, FOOD_LABELS[rule])] = None
        for word in own:
            if is_own_word(text, word):
                found[(text, f"ikke {word}")] = None

    read(str(recipe.get("name") or ""), True)
    for item in recipe.get("ingredients") or []:
        if not isinstance(item, dict):
            continue
        name, product = str(item.get("name") or ""), item.get("product") or {}
        if product.get("id") and str(product["id"]) in (declared or {}):
            for why in look({"name": name, "product": product}, lean, declared).why:
                if not why.startswith("skal være"):
                    found[(name, why if why in _LABELS else f"ikke {why}")] = None
        else:
            read(name, False)
            if product.get("name"):
                label = ", ".join(str(product[k]) for k in ("name", "underline") if product.get(k))
                read(label, False)
        for note in str(item.get("note") or "").split(";"):
            read(note.strip(), False)
    allergic = set(settings.get("allergies") or []) | set(own_of(settings)[0].rules)
    allergic |= {"peanuts"} if peanuts_too(settings) else set()
    if not allergic and not own_of(settings)[0].foods:
        return list(found)
    said = {why for _what, why in found}
    steps = [str(s.get("text") or "") for s in recipe.get("steps") or [] if isinstance(s, dict)]
    words = {w for text in (*steps, str(recipe.get("tip") or "")) for w in tokens(text)}
    for word in sorted(words - _DOING):
        for rule in rules:
            label = FOOD_LABELS[rule]
            if rule in allergic and label not in said and judge(word, rule, own=True)[0] == HAS:
                found[(word, label)] = None
                said.add(label)
        for food in own_of(settings)[0].foods:
            if f"ikke {food}" not in said and is_own_word(word, food):
                found[(word, f"ikke {food}")] = None
                said.add(f"ikke {food}")
    return list(found)


def conflicts(
    line: Mapping[str, Any],
    settings: Mapping[str, Any],
    declared: Mapping[str, str] | None = None,
) -> list[str]:
    """Why a line can't be bought without the family's yes, in words."""
    return list(look(line, settings, declared).why)


def product_key(line: Mapping[str, Any], shop: str = REMA_SHOP) -> str:
    """What is bought for a line, in which shop: "<shop>|<product>" (product numbers are
    the shop's own: Bilka's 146674 is not REMA's), another shop's item ("<shop>:<heading>"),
    or just the name ("name:..."). ``shop``: the shop's id on Tjek."""
    if line.get("buy_at"):
        return f"{line['buy_at']}:{str(line.get('chain_heading') or '').lower()}"
    product = line.get("product") or line.get("avis_item") or {}
    if thing := product.get("id") or product.get("name"):
        return f"{shop}|{thing}".lower()
    return f"name:{line.get('name')}".lower()


def is_bare_key(key: str) -> bool:
    """A yes kept before it was kept by shop (3.2): a product's number or name alone."""
    return "|" not in key and ":" not in key


def shop_of(planner: Any) -> str:
    """A planner's shop, as the yes is kept by: its id on Tjek ("?" when unknown: a yes
    from a known shop is never one to it)."""
    return str(getattr(getattr(planner, "store", None), "dealer", "") or "?")


# What a yes is remembered for from plan to plan: it is about comfort or taste. A yes
# to an allergen is for that one line only: a recipe or a product can change.
_REMEMBERED = {FOOD_LABELS["lactose"], *(FOOD_LABELS[rule] for rule in AVOID_RULES)}


def is_unsafe(line: Mapping[str, Any]) -> bool:
    """Does a line wait for the family's yes?"""
    return bool(line.get("unsafe"))


def as_shown(
    line: Mapping[str, Any], shown: Mapping[str, Any] | None, shop: str = REMA_SHOP
) -> bool:
    """Is a line still what the family was looking at when they said yes to it? The same
    product, and every reason it has now. The screen shows a plan of one shop, so it may
    name the product without the shop."""
    if not is_unsafe(line):
        return True
    seen = str((shown or {}).get("for") or "")
    key = product_key(line, shop)
    return (
        bool(seen)
        and seen in (key, key.partition("|")[2])
        and set(line["unsafe"]) <= {*((shown or {}).get("why") or [])}
    )


def approve(line: dict[str, Any], approved: dict[str, list[str]], shop: str = REMA_SHOP) -> None:
    """The family says yes to a line as it is: this product in this shop, for these reasons."""
    why = line.pop("unsafe", None)
    if not why:
        return
    key = product_key(line, shop)
    line["unsafe_ok"] = {"for": key, "why": why}
    if keep := [reason for reason in why if reason in _REMEMBERED]:
        line["unsafe_ok"]["kept"] = keep
        approved[key] = sorted({*(approved.pop(key, None) or []), *keep})
        while len(approved) > MAX_APPROVED:
            del approved[next(iter(approved))]


def take_back(line: dict[str, Any], approved: dict[str, list[str]]) -> None:
    """The yes was a slip: the line waits again, and nothing is remembered from it."""
    yes = line.pop("unsafe_ok", None) or {}
    key = str(yes.get("for") or "")
    left = [why for why in approved.get(key) or [] if why not in (yes.get("kept") or [])]
    if left:
        approved[key] = left
    else:
        approved.pop(key, None)


def _put(line: dict[str, Any], key: str, value: Iterable[str]) -> None:
    if found := list(value):
        line[key] = found
    else:
        line.pop(key, None)


def mark_line(
    line: dict[str, Any],
    settings: Mapping[str, Any],
    approved: Mapping[str, list[str]] | None = None,
    declared: Mapping[str, str] | None = None,
    shop: str = REMA_SHOP,
) -> None:
    """Write on a line what the family must say yes to (``unsafe``), what is in it though
    nothing stops it (``has``), what it may have in it (``may``), and the word it must
    say on a list (``free``). ``shop``: where its product is bought (the yes is kept by it)."""
    _put(line, "free", free_words(line, settings))
    product = {} if line.get("buy_at") else line.get("product") or {}
    if str(product.get("id") or "") in (declared or {}) and has_rules(settings):
        line["read"] = True  # by what the shop writes is in it, not only its name
    else:
        line.pop("read", None)
    own = bool(line.get("added") or line.get("must_have"))
    gone = any(line.get(key) for key in ("sent", "bought", "done"))
    found = look(line, settings, declared, product_only=own)
    why = list(found.why)
    chosen = own and _is_chosen(line, settings)
    # Their own choice is told, not stopped - unless an allergy came after they chose it:
    # then they didn't know, and it waits for their yes like anything else.
    later = new_rules_of(line, settings) if own else []
    held = list(look(line, only_rules(later, settings), declared).why) if later else []
    key = product_key(line, shop)
    yes = line.get("unsafe_ok") or {}
    fine = {*((approved or {}).get(key) or []), *(yes["why"] if yes.get("for") == key else [])}
    asked = dict.fromkeys([*([] if chosen else why), *held])
    left = [] if gone else [reason for reason in asked if reason not in fine]
    _put(line, "unsafe", left)
    _put(line, "has", () if left or line.get("done") else found.has)
    _put(line, "may", () if line.get("done") else found.may)


def allergy_keys(settings: Mapping[str, Any]) -> list[str]:
    """The family's allergies, as a choice made before one of them is told by: the ticked
    ones (with peanuts when they come with the nuts) and their own words ("own:kiwi").
    Lactose and what they avoid are about comfort and taste: a choice stands by them."""
    allergic = own_of(settings)[0]
    ticked = [*(settings.get("allergies") or []), *allergic.rules]
    ticked += ["peanuts"] if peanuts_too(settings) else []
    rules = [rule for rule in dict.fromkeys(ticked) if rule in FOOD_LABELS and rule != "lactose"]
    return [*rules, *(f"own:{word}" for word in dict.fromkeys((*allergic.foods, *allergic.words)))]


def only_rules(keys: Iterable[str], settings: Mapping[str, Any]) -> dict[str, Any]:
    """Settings with just these allergies (``allergy_keys``)."""
    keys = list(keys)
    return {
        **settings,
        "allergies": [key for key in keys if key in FOOD_LABELS],
        "allergies_other": ", ".join(key[4:] for key in keys if key.startswith("own:")),
        "avoid": [],
        "avoid_other": "",
        "peanuts_ok": True,  # told as its own key when it is one
    }


def note_new_rules(
    before: Mapping[str, Any], after: dict[str, Any], plans: Iterable[dict[str, Any]]
) -> None:
    """Allergies were told: what the family chose before (their must-haves, the products
    they put on a plan's list) was chosen without them. It is written on each choice
    (``new_rules``) until they say yes to it; an allergy taken off again is forgotten."""
    old, now = set(allergy_keys(before)), allergy_keys(after)
    new = [key for key in now if key not in old]
    kept = {
        (item.get("product_id"), str(item.get("name") or "").lower()): item.get("new_rules") or []
        for item in before.get("must_haves") or []
        if isinstance(item, dict)
    }
    for item in after.get("must_haves") or []:
        which = (item.get("product_id"), str(item.get("name") or "").lower())
        if which not in kept:
            continue  # chosen now, knowing what they know
        said = [*kept[which], *(item.get("new_rules") or []), *new]
        _put(item, "new_rules", [key for key in dict.fromkeys(said) if key in now])
    for plan in plans:
        for line in plan.get("shopping") or []:
            if isinstance(line, dict) and line.get("added") and not line.get("sent"):
                said = [*(line.get("new_rules") or []), *new]
                _put(line, "new_rules", [key for key in dict.fromkeys(said) if key in now])


def new_rules_of(line: Mapping[str, Any], settings: Mapping[str, Any]) -> list[str]:
    """The allergies told after the family chose a line's product themselves."""
    item = _must_have_of(line, settings) or {}
    said = [*(line.get("new_rules") or []), *(item.get("new_rules") or [])]
    now = allergy_keys(settings)
    return [key for key in dict.fromkeys(said) if key in now]


def heard(line: dict[str, Any], settings: dict[str, Any]) -> list[str]:
    """The family said yes to a choice of theirs: it is chosen knowing every allergy now.
    Returns what was forgotten (``unheard`` puts it back)."""
    said = new_rules_of(line, settings)
    line.pop("new_rules", None)
    if (item := _must_have_of(line, settings)) is not None:
        item.pop("new_rules", None)
    return said


def unheard(line: dict[str, Any], settings: dict[str, Any], said: Iterable[str]) -> None:
    """The yes was a slip: the choice waits again for what it was chosen without."""
    if said := list(said):
        where = _must_have_of(line, settings)
        where = line if where is None else where
        where["new_rules"] = list(dict.fromkeys([*(where.get("new_rules") or []), *said]))


def _must_have_of(line: Mapping[str, Any], settings: Mapping[str, Any]) -> dict[str, Any] | None:
    """The family's must-have a line is: by its product, or by its name (None: not one)."""
    if not line.get("must_have"):
        return None
    ids = {(line.get("product") or {}).get("id"), line.get("product_id")} - {None}
    name = " ".join(str(line.get("name") or "").lower().split())
    for item in settings.get("must_haves") or []:
        if not isinstance(item, dict):
            continue
        if (
            item.get("product_id") in ids
            if item.get("product_id")
            else (" ".join(str(item.get("name") or "").lower().split()) == name)
        ):
            return item
    return None


def _is_chosen(line: Mapping[str, Any], settings: Mapping[str, Any]) -> bool:
    """Is it the product the family chose themselves, or only their own words for it?"""
    product = line.get("product") or {}
    if not product or line.get("reviewed"):
        return True
    if not line.get("must_have"):
        return line.get("product_id") == product.get("id")
    return any(
        item.get("product_id") and item["product_id"] == product.get("id")
        for item in settings.get("must_haves") or []
    )


def _mark_days(
    plan: dict[str, Any],
    settings: Mapping[str, Any],
    declared: Mapping[str, str] | None,
    today: str,
    shop: str = REMA_SHOP,
) -> None:
    """Write on the dinners to come what doesn't suit the family: by what is bought for
    them, and by their ingredients for what is in the house or isn't on the list."""
    lines: dict[tuple[str, int], dict[str, Any]] = {}
    for line in plan.get("shopping") or []:
        if isinstance(line, dict):
            for ref in line.get("for") or []:
                if isinstance(ref, (list, tuple)) and len(ref) == 2:
                    lines.setdefault((str(ref[0]), ref[1]), line)
    for day in plan.get("days") or []:
        if not isinstance(day, dict):
            continue
        day.pop("unsafe", None)
        day.pop("may", None)
        if str(day.get("date") or "") < today:
            continue
        found: dict[str, list[str]] = {}
        maybe: dict[str, list[str]] = {}
        for index, item in enumerate(day.get("ingredients") or []):
            if not isinstance(item, dict) or not item.get("name"):
                continue
            line = lines.get((str(day.get("date")), index))
            bought = line is not None and bool(_product_text(line)) and not line.get("have")
            thing = {**(line or {}), "name": item["name"]} if bought else {"name": item["name"]}
            yes = (line or {}).get("unsafe_ok") or {}
            fine = (
                yes.get("why") or []
                if line is not None and yes.get("for") == product_key(line, shop)
                else []
            )
            looked = look(thing, settings, declared)
            for why in looked.why:
                if why not in fine and not why.startswith("skal være"):
                    found.setdefault(why, []).append(str(item["name"]))
            for what in looked.may:
                maybe.setdefault(what, []).append(str(item["name"]))
        # The dish itself, as the recipe screen reads it: its name, steps and tip
        # ("Rør peanutbutter i ..." isn't always among the ingredients). What an ingredient
        # is named for is judged by what is bought for it: "pesto" may be a nut-free one.
        named = {
            why
            for item in day.get("ingredients") or []
            if isinstance(item, dict)
            for why in look({"name": str(item.get("name") or "")}, settings).why
        }
        said = {"name": day.get("dish"), "steps": day.get("steps"), "tip": day.get("tip")}
        for what, label in recipe_conflicts(said, settings):
            why = label if label in _LABELS else label.removeprefix("ikke ")
            if why not in named and what not in found.setdefault(why, []):
                found[why].append(what)
        if maybe:
            day["may"] = [
                {"what": what, "items": list(dict.fromkeys(items))[:4]}
                for what, items in maybe.items()
            ]
        yes = day.get("unsafe_ok") or {}
        kept = yes.get("why") or [] if yes.get("dish") == day.get("dish") else []
        names = {label: WHAT[rule] for rule, label in FOOD_LABELS.items()}
        if left := {why: items for why, items in found.items() if why not in kept}:
            day["unsafe"] = [
                {"why": why, "what": names.get(why, why), "items": list(dict.fromkeys(items))[:4]}
                for why, items in left.items()
            ]


def mark_plan(
    plan: dict[str, Any],
    settings: Mapping[str, Any],
    approved: Mapping[str, list[str]] | None = None,
    declared: Mapping[str, str] | None = None,
    today: str = "",
    shop: str = REMA_SHOP,
) -> None:
    """Look at a whole plan: its lines (``mark_line``) and its dinners from ``today`` on."""
    for line in plan.get("shopping") or []:
        if isinstance(line, dict):
            mark_line(line, settings, approved, declared, shop)
    _mark_days(plan, settings, declared, today, shop)


class _Planner(Protocol):
    """What ``async_clear`` needs of a shop's planner (mealplan.MealPlanner)."""

    client: Any
    store: Any


async def async_clear(
    planner: _Planner,
    lines: list[dict[str, Any]],
    *,
    plan: dict[str, Any] | None = None,
    strict: bool = True,
    shop: _Planner | None = None,
) -> list[dict[str, Any]]:
    """The one door to a real list: every route that puts a product on a shop's list, a
    basket or eTilbudsavis comes through here first (tests/test_r3mad_routes.py counts them).

    The shop's own ingredient texts of the lines' products are read (for a family that can't
    have something), then every line is marked as for a plan (``mark_line``: the texts before
    the names, the family's own words, the yes they gave, the free-from word a name must keep),
    and what waits for a yes is refused (``strict``) or left out. Returns the lines that may go.

    ``plan``: the lines are a plan's, which is marked whole (its dinners too). ``shop``: the
    products are another shop's: its texts are read, by the family's own rules and yes."""
    store = planner.store
    settings = store.settings
    reader = shop or planner
    # A shop without ingredient texts (or a planner made for a test) is judged by names.
    known = getattr(reader.store, "declarations", None)
    if has_rules(settings):
        await _async_named(reader, lines)
        products = [
            line["product"]
            for line in lines
            if isinstance(line.get("product"), dict) and not line.get("buy_at")
        ]
        if known is not None:
            known.fill(reader.client, await known.async_read(reader.client, products))
    if plan is not None and shop is None:
        store.mark(plan)
    else:
        texts = known.texts if known is not None else {}
        for line in lines:
            mark_line(line, settings, getattr(store, "approved", {}), texts, shop_of(reader))
    if strict:
        stop_unsafe(lines)
    return [line for line in lines if not is_unsafe(line)]


async def async_clear_items(planner: _Planner, items: list[dict[str, Any]]) -> str:
    """Items the family put on a list themselves (a tap on a product, a name they typed, an
    automation) through the one door (``async_clear``): a name keeps the word they can't do
    without ("pasta (glutenfri)"); a product they chose is told about, not stopped, as on a
    plan. Returns what to tell them ("PESTO har nødder i")."""
    lines: list[dict[str, Any]] = []
    for item in items:
        line: dict[str, Any] = {"name": str(item.get("name") or ""), "added": True}
        if number := item.get("product_id"):
            line |= {"product": {"id": int(number)}, "product_id": int(number)}
        lines.append(line)
    await async_clear(planner, lines, strict=False)
    for item, line in zip(items, lines, strict=True):
        if not item.get("product_id"):
            item["name"] = sent_name(line, planner.store.settings)
    return ". ".join(filter(None, map(tell, lines)))


def tell(line: Mapping[str, Any]) -> str:
    """What the family is told about a line they put on a list themselves, as it is marked:
    "PESTO har nødder i" (empty: nothing)."""
    what = str((line.get("product") or line.get("avis_item") or {}).get("name") or line["name"])
    told = []
    if line.get("unsafe"):
        told.append(
            f"{what} passer ikke til: {', '.join(line['unsafe'])}. Den sendes ikke, før I siger ja"
        )
    if line.get("has"):
        told.append(f"{what} har {', '.join(line['has'])} i")
    if line.get("may"):
        told.append(f"{what}: læs på pakken, kan indeholde {', '.join(line['may'])}")
    return ". ".join(told)


async def _async_named(planner: _Planner, lines: list[dict[str, Any]]) -> None:
    """A product known only by its number (a tap on a search, an automation) is looked up:
    what it is called is part of what is judged."""
    bare = {
        int(line["product"]["id"]): line
        for line in lines
        if isinstance(line.get("product"), dict)
        and isinstance(line["product"].get("id"), int)
        and not line["product"].get("name")
    }
    if not bare:
        return
    try:
        found = await planner.client.async_get_products(list(bare))
    except Exception as err:  # judged by what is known, never left unjudged
        _LOGGER.debug("The products could not be looked up: %s", err)
        return
    for product in found:
        if (line := bare.get(int(product.id))) is not None:
            line["product"] = {**product.as_dict(), **line["product"], "name": product.name}


def stop_unsafe(lines: Iterable[Mapping[str, Any]]) -> None:
    """Refuse a send with something the family can't have on it."""
    from .errors import _invalid  # noqa: PLC0415

    waiting = [line for line in lines if is_unsafe(line)]
    if waiting:
        names = [f"{line['name']} ({', '.join(line['unsafe'])})" for line in waiting]
        more = f" og {len(names) - 3} mere" if len(names) > 3 else ""
        raise _invalid("unsafe_items", items=", ".join(names[:3]) + more)
