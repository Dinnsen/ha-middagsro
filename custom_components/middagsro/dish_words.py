"""What to look for on the recipe sites, for a week's offers and season.

An avis sells "Hakket oksekød 8-12 %"; a recipe is called "Lasagne". So the main items on
offer become the dishes they are made into, which change from week to week, and the
pages that are no dinner (categories, starters, baking) are told from their addresses.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import date
import re
from typing import Any

from .dishes import food_conflicts

MAINS_LOOKED_FOR = 5  # of the week's main offers
QUERIES = 8  # searches for a plan, the season's among them

# What is on offer -> the dishes it is made into, as the sites name them. The first
# that fits a heading counts.
_MAINS: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    ("hakket oksekød", r"(?:hakket|hk\.?) (?:\w+ )?(?:okse|kalv)", (
        "lasagne", "kødsovs", "bolognese", "chili con carne", "hakkebøffer", "burger", "tacos",
        "moussaka", "bøf løg", "pasta hakket")),
    ("hakket svinekød", r"(?:hakket|hk\.?) (?:\w+ )?(?:svin|gris)", (
        "frikadeller", "krebinetter", "boller karry", "karbonader", "kødboller", "farsbrød")),
    ("hakket kylling", r"(?:hakket|hk\.?) (?:kylling|kalkun)", (
        "kyllingefrikadeller", "kyllingeboller", "kyllingefars", "kyllingedeller")),
    ("hel kylling", r"hel(?:e)? kylling|kylling,? hel", ("hel kylling", "kylling ovn", "kylling rodfrugter")),
    ("kyllingelår", r"kyllinge(?:lår|overlår|underlår)", ("kyllingelår", "coq au vin", "kylling fad")),
    ("kylling", r"kylling", (
        "kylling karry", "kylling pasta", "kylling fad", "kylling wok", "kylling ris",
        "kylling pesto", "kylling suppe", "kylling parmesan")),
    ("kalkun", r"kalkun", ("kalkun", "kalkunbryst", "kalkun karry")),
    ("laks", r"laks", ("laks ovn", "laks pasta", "laks spinat", "laks kartofler", "laks ris", "laks sauce")),
    ("torsk", r"torsk|kuller|sej\b|mørksej", ("torsk", "torsk ovn", "fisk fad", "bagt torsk")),
    ("fiskefilet", r"rødspætte|fiskefilet|skrubbe|pangasius", ("rødspætte", "fiskefilet", "stegt rødspætte")),
    ("rejer", r"\brejer\b|tigerrejer", ("rejer pasta", "rejer wok", "rejer karry", "risotto rejer")),
    ("svinemørbrad", r"mørbrad", ("mørbradgryde", "mørbrad", "mørbradbøffer", "svinemørbrad")),
    ("koteletter", r"kotelet", ("koteletter fad", "koteletter", "kotelet")),
    ("flæskesteg", r"flæskesteg|stegeflæsk|ribbensteg|flæsk i skiver", ("flæskesteg", "stegt flæsk", "flæsk")),
    ("nakkesteg", r"nakkesteg|nakkefilet|pulled", ("nakkesteg", "pulled pork", "svinekød karry")),
    ("hamburgerryg", r"hamburgerryg", ("hamburgerryg",)),
    ("medister", r"medister", ("medister", "medisterpølse")),
    ("pølser", r"\bpølser\b", ("pølseret", "pølsegryde", "pølser")),
    ("bacon", r"bacon", ("æggekage", "carbonara", "tærte bacon", "pasta bacon")),
    ("oksekød", r"okse|bøffer|entrecote|culotte|gryderet", (
        "gullasch", "stroganoff", "oksegryde", "boeuf bourguignon", "oksekød wok", "gryderet")),
    ("lammekød", r"\blam|lamme", ("lammekølle", "lam gryde", "lam")),
    ("kikærter", r"kikærter|linser|bønner", ("kikærter", "linsesuppe", "linser", "bønner chili")),
    ("svampe", r"champignon|svampe", ("svamperisotto", "champignonsuppe", "svampe pasta")),
    ("grøntsager", r"blomkål|broccoli|porrer|squash|aubergine|spinat|græskar|hokkaido", (
        "blomkålssuppe", "porretærte", "spinatlasagne", "grøntsagslasagne", "græskarsuppe", "squash pasta")),
)  # fmt: skip
_MAINS_RE = tuple((name, re.compile(rule, re.IGNORECASE), dishes) for name, rule, dishes in _MAINS)
# Offers made of it: no main item for a dinner.
_READY_MADE = re.compile(
    r"pålæg|spegepøls|postej|pizza|suppe\b|sandwich|snack|chips|hund|kat\b|salat\b|røget|gravad|færdigret|"
    r"nuggets|paneret|panerede|rullepølse|skiveskåret|bouillon|mælk|yoghurt|juice",
    re.IGNORECASE,
)
_SEASON = {
    1: ("simremad", "suppe", "gryderet"), 2: ("suppe", "gryderet", "karry"),
    3: ("porretærte", "suppe", "tærte"), 4: ("lammekølle", "asparges", "tærte"),
    5: ("asparges", "salat kylling", "nye kartofler"), 6: ("grill", "salat pasta", "nye kartofler"),
    7: ("grill", "salat kylling", "squash"), 8: ("squash", "tomatsuppe", "salat pasta"),
    9: ("svampe", "græskarsuppe", "tærte"), 10: ("græskar", "gryderet", "suppe"),
    11: ("simremad", "suppe", "rodfrugter"), 12: ("gryderet", "grønlangkål", "suppe"),
}  # fmt: skip
_VEGETARIAN = ("vegetar lasagne", "vegetarisk", "vegetar chili", "vegetar suppe", "vegetar tærte")

# One-word addresses that are a category and no dish: madensverden.dk/laks/ lists recipes,
# madensverden.dk/frikadeller/ is one.
_CATEGORY = {
    "kylling", "kyllingebryst", "kyllingelaar", "kalkun", "laks", "torsk", "fisk", "rejer",
    "skaldyr", "oksekoed", "svinekoed", "grisekoed", "lam", "lammekoed", "vildt", "and", "koed",
    "bacon", "pasta", "ris", "kartofler", "suppe", "supper", "salat", "salater", "gryderetter",
    "gryderet", "simremad", "aftensmad", "hverdagsmad", "hovedretter", "vegetar", "vegetarisk",
    "vegansk", "graeskar", "squash", "spinat", "aeg", "karry", "grill", "grillmad", "tilbehoer",
    "forretter", "desserter", "kager", "broed", "boller", "jul", "paaske", "fars", "medister",
    "moerbrad", "hakketoksekoed", "svampe", "asparges", "linser", "bonner", "boenner", "kikaerter",
    "opskrifter", "wok", "taerter", "pizza", "burger", "burgere", "sandwich", "tapas",
}  # fmt: skip
# Words that say a page is no dinner, wherever they stand in its address.
_NEVER = re.compile(
    r"(?:^|-)(?:opskrifter|retter|ideer|saadan|hvordan|opbevaring|hundemad|babymad|babymos|gravad|"
    r"gravet|sashimi|ceviche|carpaccio|tatar|madpakke\w*|morgenmad|brunch|forret|forretter|"
    r"tilbehoer|dessert|desserter|snack|snacks|tapas|cocktail|drink|drinks|smoothie|"
    r"sandwich|sandwiches)(?:-|$)"
)
# Things that are no dinner themselves: "pesto", "dip til chips", but not "pasta med pesto".
_NO_DINNER = re.compile(
    r"(?:kager?|lagkage|muffins?|cupcakes?|cookies?|is|sorbet|parfait|juice|saft|snaps|likoer|"
    r"gloegg|marmelade|syltetoej|dip|dressing|mayonnaise|mayo|pesto|hummus|tapenade|relish|chutney|"
    r"krydderi|krydderiblanding|sushi|rilettes?|rillettes|terrine|pate|mousse|canapeer|chips|paalaeg|"
    r"postej|rugbroed|rugbroedsmad|smoerrebroed|broed|boller|bolle|groed|granola|puree|bouillon|"
    r"fond|raakost|coleslaw|mos|kartoffelmos|saucen?|sovsen?)$"
)
_STILL_DINNER = re.compile(
    r"(?:aegge|fiske|kartoffel)kager?$|(?:koed|fiske|laksefiske|kyllinge)boller$|"
    r"^(?:kylling|laks|torsk|fisk|okse|svine|grise|moerbrad|kalkun|rejer|pasta|spaghetti)\w*-"
)
_SIDE_WORDS = re.compile(r"-(?:med|i|til|og|paa|af|uden|ala)-")


def main_offers(headings: Iterable[str]) -> list[str]:
    """The main items on offer, in the avis's order ("hakket oksekød", "laks")."""
    found: list[str] = []
    for heading in headings:
        if _READY_MADE.search(heading):
            continue
        name = next((n for n, rule, _ in _MAINS_RE if rule.search(heading)), None)
        if name and name not in found:
            found.append(name)
    order = [name for name, _, _ in _MAINS_RE]
    # Meat and fish first: there are vegetables on offer every week.
    late = {"bacon", "svampe", "grøntsager", "kikærter", "pølser"}
    return sorted(
        found, key=lambda n: (n in late, found.index(n) if n not in late else order.index(n))
    )


_DIET = {"gluten": "glutenfri", "milk": "mælkefri", "lactose": "laktosefri", "egg": "uden æg"}


def week_turn(day: date) -> int:
    """Which week it is, counted on and on (Mondays since year 1): what turns from week to
    week keeps turning over new year, when the ISO week starts again at 1 (week 53 -> 1)."""
    return (day.toordinal() - 1) // 7


def search_words(headings: Iterable[str], settings: dict[str, Any], day: date) -> list[str]:
    """What to look for this week: dishes of the main offers the family can have, another
    of each from week to week, vegetarian ones when they want those, and the season."""
    week = week_turn(day)
    dishes = {name: names for name, _, names in _MAINS_RE}
    mains = [n for n in main_offers(headings) if not food_conflicts([n], settings, title=True)]
    first = [dishes[n][week % len(dishes[n])] for n in mains[:MAINS_LOOKED_FOR]]
    second = [dishes[n][(week + 1) % len(dishes[n])] for n in mains[:MAINS_LOOKED_FOR]]
    season = _SEASON[day.month][week % len(_SEASON[day.month])]
    no_meat = {"meat", "animal_products"} & set(settings.get("avoid") or [])
    green = []
    if no_meat or settings.get("min_vegetarian"):
        green = [_VEGETARIAN[week % len(_VEGETARIAN)]]
        if no_meat:
            green = [_VEGETARIAN[(week + i) % len(_VEGETARIAN)] for i in range(len(_VEGETARIAN))]
    # The family's own diet: a coeliac's week is found among the gluten-free dishes.
    diet = [_DIET[rule] for rule in settings.get("allergies") or [] if rule in _DIET]
    words = [*diet[:1], *first, season, *green, *diet[1:], *second]
    if len(mains) < 2:  # no avis, or nothing in it: what every family cooks
        usual = (
            "kylling karry",
            "lasagne",
            "laks ovn",
            "frikadeller",
            "suppe",
            "pasta",
            "gryderet",
        )
        words += [usual[(week + i) % len(usual)] for i in range(len(usual))]
    allowed = [w for w in dict.fromkeys(words) if not food_conflicts([w], settings, title=True)]
    return allowed[:QUERIES]


def spare_words(headings: Iterable[str], settings: dict[str, Any]) -> list[str]:
    """The main offers themselves ("laks"), for when a site has too few of the dishes."""
    plain = {"hakket oksekød": "oksekød", "hakket svinekød": "svinekød", "hakket kylling": "kylling",
             "hel kylling": "kylling", "grøntsager": "grøntsager"}  # fmt: skip
    words = [plain.get(name, name) for name in main_offers(headings)]
    return [w for w in dict.fromkeys(words) if not food_conflicts([w], settings, title=True)][
        :MAINS_LOOKED_FOR
    ]


def is_dinner_address(slug: str) -> bool:
    """Is a page's address a dinner's, as far as it can be told from its words?"""
    slug = slug.strip("/").lower()
    if slug in _CATEGORY or not slug or _NEVER.search(slug):
        return False
    if slug.startswith("boller-i-karry"):
        return True
    thing = _SIDE_WORDS.split(slug)[0]
    return bool(_STILL_DINNER.search(thing)) or not _NO_DINNER.search(thing)
