"""What a dinner tastes of and is served with, so a week doesn't taste the same every day.

A family notices potatoes four days in a row, two dinners of coconut and curry, and stews all
week, whatever the meat is. Told from a dish's name and ingredients, by words only.
"""

from __future__ import annotations

from collections.abc import Iterable
from functools import lru_cache
import re

# What fills: the first that fits an ingredient.
_STARCH: tuple[tuple[str, re.Pattern[str]], ...] = tuple(
    (name, re.compile(words))
    for name, words in (
        ("nudler", r"nudler|nudel|ramen"),
        ("ris", r"\bris\b|risotto|basmati|jasminris|arborio|\w+ris\b(?<!paris)"),
        ("pasta", r"pasta(?!sauce|sovs)|spaghetti|penne|fusilli|farfalle|tagliatelle|fettuccine|linguine|lasagne|makaroni|gnocchi|ravioli|tortellini|orzo"),
        ("kartofler", r"kartof"),
        ("brød", r"tortilla|pitabrød|naan|fladbrød|burgerbolle|hotdogbrød|pizzadej|pizzabund|brød\b|baguette|tacoskal|boller\b(?<!kødboller)(?<!fiskeboller)"),
        ("korn", r"bulgur|couscous|quinoa|perlebyg|perlespelt|hvedekerner"),
        ("tærte", r"tærtedej|tærtebund|butterdej|filodej"),
    )
)  # fmt: skip
_NO_STARCH = re.compile(
    r"mel\b|kartoffelmel|risnudel.{0,3}suppe|karrypasta|currypaste|curry ?pasta|tomat ?pasta|chili ?pasta|\bmisopasta|ris ?eddike|riseddike|ris ?papir|rispapir|brødkrumme|rasp\b|majspasta\b(?= sauce)"
)
_IN_NAME = re.compile(
    r"pasta|spaghetti|lasagne|risotto|nudl|nudel|kartof|\bris\b|burger(?!ryg)|taco|wrap|pizza|tærte|quiche|pita|sandwich|mos\b|gnocchi"
)
_FLAVOURS: tuple[tuple[str, re.Pattern[str]], ...] = tuple(
    (name, re.compile(words))
    for name, words in (
        ("kokos og karry", r"kokos|karry|curry|korma|masala|tandoori|indisk|\bdahl?\b"),
        ("asiatisk", r"wok|nudl|nudel|soja|soya|teriyaki|hoisin|sesam|ramen|gyoza|thai|pad |stegte ris|asiatisk|østerssauce"),
        ("mexicansk", r"taco|tortilla|burrito|fajita|quesadilla|chili con|chili sin|enchilada|mexi|guacamole"),
        ("tomat", r"bolognese|kødsovs|lasagne|pizza|tomatsuppe|tomatsovs|tomatsauce|minestrone|arrabbiata|hakkede tomater|flåede tomater"),
        ("græsk", r"tzatziki|feta|halloumi|souvlaki|gyros|moussaka|libanes|falafel|hummus|pitabrød"),
        ("flødesovs", r"à la creme|a la creme|stroganoff|mørbradgryde|flødesovs|flødesauce|carbonara|risotto|fløde\b"),
        ("dansk", r"frikadelle|karbonade|krebinet|medister|hakkebøf|flæsk|steg\b|forloren hare|persille ?sovs|hamburgerryg|pølse|biksemad|gullasch|gryde|kotelet"),
    )
)  # fmt: skip
_REHEATS = re.compile(
    r"lasagne|gryde(?!steg)|gullasch|goulash|gulasch|suppe|chili (?:con|sin)|bolognese|kødsovs|karry|curry|korma|masala|boller i|kødboller"
    r"|frikadelle|forloren hare|farsbrød|stroganoff|stuvning|mørbradgryde|moussaka|shepherd|tærte|quiche|tandoori|à la creme|a la creme|i fad|gratin|fyldte peber|ragout"
    r"|sauce|sovs|cremet|bolognese"
)
_NO_REHEAT = re.compile(
    r"salat(?! )|salat$|wok|taco|wrap|burger(?!ryg)|pita|sandwich|toast|tortilla|fladbrød|nudler|nudel|risotto|carbonara|omelet|æggekage|pizza"
    r"|paneret|schnitzel|stegt flæsk|bøf\b|entrecote|steak|spyd|hel and|andesteg|andebryst|flæskesteg|hel kylling|kyllingelår|hasselback|pandekage"
    r"|kyllingebryst|helstegt|bagte? kartof|medister|marineret|grillet|grillede|stegt fisk|fiskefilet|rejer"
    r"|salat\b(?! til)|pølser\b|karbonade|hakkebøf"
)
# Dinners that take the afternoon, whatever the page says the cook's own work is.
_SLOW = re.compile(
    r"flæskesteg|ribbensteg|andesteg|hel and\b|\bgås|gåsesteg|grydesteg|nakkesteg|oksesteg|kalvesteg|culotte|roastbeef|brisket|pulled|langtids"
    r"|braiser|osso ?buco|bourguignon|hel kylling|lammekølle|simreret|oksehaler|okseskank|kalveskank|spareribs|boeuf|forloren hare|farsbrød"
)
_FRESH = re.compile(
    r"spinat|rucola|\bsalat|hjertesalat|iceberg|romaine|agurk|cherrytomat|avocado|basilikum|persille|dild|koriander|mynte|purløg|asparges|champignon|svampe"
)
_KEEPS = re.compile(
    r"kartof|gulerod|gulerød|\bløg|hvidkål|rødkål|knoldselleri|pastinak|rødbede|græskar|hokkaido|porre"
)
# Sold in more than a dinner uses, and gone in a week when it is opened.
_OPENED = re.compile(
    r"fløde\b|creme fraiche|yoghurt|skyr|hvidkål|rødkål|spidskål|kinakål|knoldselleri|persille|koriander|basilikum|dild|timian|mynte|purløg|spinat|kokosmælk|bladselleri|mascarpone|ricotta|flødeost"
)


@lru_cache(maxsize=8192)
def _starches(name: str, items: tuple[str, ...]) -> tuple[str, ...]:
    found: list[str] = []
    for text in [*items, name if _IN_NAME.search(name.lower()) else ""]:
        low = text.lower()
        if not low or _NO_STARCH.search(low):
            continue
        kind = next((k for k, words in _STARCH if words.search(low)), None)
        if kind is None and text == name:
            kind = (
                "brød" if re.search(r"burger(?!ryg)|taco|wrap|pizza|pita|sandwich", low)
                else "tærte" if re.search(r"tærte|quiche", low)
                else "kartofler" if re.search(r"mos\b", low) else None
            )  # fmt: skip
        if kind and kind not in found:
            found.append(kind)
    return tuple(found)


def starches(name: str, items: Iterable[str]) -> tuple[str, ...]:
    """What fills in a dinner: "kartofler", "ris", "pasta", "nudler", "brød", "korn",
    "tærte"; none for a stew whose recipe doesn't say what it is served with."""
    return _starches(name, tuple(items))


def starch(name: str, items: Iterable[str]) -> str | None:
    """The one that fills most: the one in the dish's name, else the first."""
    found = starches(name, items)
    low = name.lower()
    for kind in found:
        if re.search(dict(_STARCH)[kind], low):
            return kind
    # Bread beside rice or potatoes is eaten to it.
    return next((k for k in found if k != "brød"), found[0] if found else None)


@lru_cache(maxsize=8192)
def _flavour(name: str, items: tuple[str, ...]) -> str | None:
    low = name.lower()
    for kind, words in _FLAVOURS:
        if words.search(low):
            return kind
    rest = " , ".join(items).lower()
    return next((kind for kind, words in _FLAVOURS[:-1] if words.search(rest)), None)


def flavour(name: str, items: Iterable[str]) -> str | None:
    """What a dinner tastes of: by its name first, then by what is in it."""
    return _flavour(name, tuple(items))


def reheats(name: str, form: str | None, protein: str | None) -> bool:
    """Is a dinner as good the day after? Stews, soups, mince, bakes and sauces are; fish,
    salads, anything fried, grilled or rolled in bread is not."""
    low = re.split(r"\bmed\b", name.lower())[0]
    if protein in ("fisk", "skaldyr") or form in ("salat", "wok", "brød") or _NO_REHEAT.search(low):
        return False
    return bool(_REHEATS.search(low)) or form in ("gryde", "suppe", "fars", "pasta", "ris")


def poor_heated(name: str) -> bool:
    """Is a dinner one nobody heats again (pizza, tacos, a steak, a wok)?"""
    return bool(_NO_REHEAT.search(re.split(r"\bmed\b", name.lower())[0]))


def cold(name: str, form: str | None = None) -> bool:
    """Is a dinner eaten cold, so its rest is served and not heated?"""
    return form == "salat" or bool(re.search(r"salat$|salat\b(?! til)|smørrebrød|tapas", re.split(r"\bmed\b", name.lower())[0].strip()))  # fmt: skip


def takes_long(name: str) -> bool:
    """Is it a dinner that takes over an hour, also when its recipe doesn't say?"""
    return bool(_SLOW.search(name.lower()))


def freshness(items: Iterable[str]) -> int:
    """How much of a dinner's greens must be used soon (0 to 3)."""
    return min(3, sum(bool(_FRESH.search(i.lower())) for i in items))


def opened(items: Iterable[str]) -> frozenset[str]:
    """What a dinner opens and rarely uses up: cream, a cabbage, a bunch of herbs."""
    found = set()
    for item in items:
        if hit := _OPENED.search(item.lower()):
            found.add(hit[0].strip())
    return frozenset(found)
