"""A recipe's lines as a site writes them, read as a cook would.

"1 lakseside (ca. 600 g)" is 600 g of salmon, "2 håndfulde spinat (frisk og skyllet)"
two handfuls of fresh spinach, "Til servering" is a heading and not a thing to buy.
Every ingredient becomes {name, amount, note}: what to buy, how much of it, and what
to do with it. What the page does not say is not made up: ``servings_said`` tells that
the number of people is a guess, ``time_about`` that the time is worked out.
"""

from __future__ import annotations

import math
import re
from typing import Any

from .ingredients import spec_for
from .lexicon import parts
from .recipe_page import one_line
from .safety import has_food
from .words import _tokens, is_tap_water

# ------------------------------------------------------------------ amounts

_FRACTION = "½¼¾⅓⅔⅛"
_NUMBER = rf"(?:\d+\s+\d\s*/\s*\d+|\d+\s*/\s*\d+|\d+\s*[{_FRACTION}]|[{_FRACTION}]|\d+(?:[.,]\d+)?)"
# How a unit is written -> how it is written here. Those kept as they are stand for themselves.
_UNITS = {
    "gram": "g", "gr": "g", "g": "g", "kg": "kg", "kilo": "kg", "mg": "mg",
    "l": "l", "liter": "l", "ltr": "l", "dl": "dl", "deciliter": "dl", "cl": "cl", "ml": "ml",
    "spsk": "spsk", "spiseske": "spsk", "spiseskeer": "spsk", "spiseskefuld": "spsk",
    "spiseskefulde": "spsk", "tsk": "tsk", "teske": "tsk", "teskeer": "tsk", "teskefuld": "tsk",
    "teskefulde": "tsk", "knsp": "knsp", "knivspids": "knsp", "nip": "nip", "drys": "drys",
    "stænk": "stænk", "klat": "klat", "kop": "kop", "kopper": "kopper", "cm": "cm",
    "stk": "stk", "styk": "stk", "stykker": "stk", "stks": "stk",
    "fed": "fed", "dåse": "dåse", "dåser": "dåser", "ds": "dåse",
    "glas": "glas", "gl": "glas", "can": "dåse", "cans": "dåser", "tin": "dåse", "tins": "dåser", "jar": "glas",
    "tbsp": "spsk", "tablespoon": "spsk", "tablespoons": "spsk", "tsp": "tsk", "teaspoon": "tsk", "teaspoons": "tsk",
    "cup": "kop", "cups": "kopper", "clove": "fed", "cloves": "fed", "pk": "pk", "pakke": "pk", "pakker": "pk", "pkt": "pk", "karton": "pk",
    "kartoner": "pk", "brik": "pk", "brikker": "pk", "tube": "pk", "brev": "pk", "breve": "pk",
    "pose": "pose", "poser": "poser", "ps": "pose", "net": "pose",
    "bakke": "bakke", "bakker": "bakker", "bk": "bakke", "flaske": "flaske", "flasker": "flasker",
    "bæger": "bæger", "bægre": "bæger", "rulle": "rulle", "ruller": "ruller",
    "bundt": "bundt", "bundter": "bundt", "bdt": "bundt", "potte": "bundt", "potter": "bundt",
    "håndfuld": "håndfuld", "håndfulde": "håndfulde", "håndf": "håndfuld",
    "skive": "skive", "skiver": "skiver", "plade": "plade", "plader": "plader",
    "stilk": "stilk", "stilke": "stilke", "stængel": "stængel", "stængler": "stængler",
    "kvist": "kvist", "kviste": "kviste", "blad": "blad", "blade": "blade",
    "stang": "stang", "stænger": "stænger", "ark": "ark", "terning": "terning",
    "terninger": "terninger", "portion": "portion", "portioner": "portion", "hoved": "stk", "hoveder": "stk", "knold": "stk", "knolde": "stk",
}  # fmt: skip
_POUNDS = {"pund": 500, "pd": 500, "lb": 454, "lbs": 454, "pound": 454, "pounds": 454, "oz": 28}
_SPOONS = {"spsk", "tsk", "knsp", "nip", "drys", "stænk", "klat", "cm", "fed"}
_PACKS = {
    "dåse", "dåser", "glas", "pk", "pose", "poser", "bakke", "bakker", "flaske", "flasker",
    "bæger",
}  # fmt: skip
_WORD_NUMBERS = {
    "en": "1", "et": "1", "én": "1", "ét": "1", "to": "2", "tre": "3", "fire": "4", "fem": "5",
    "seks": "6", "otte": "8", "ti": "10", "halv": "½", "halvt": "½", "halvanden": "1½",
}  # fmt: skip
_SIZES = (
    r"(?:meget\s+|helt\s+)?(?:stor|stort|store|lille|små|mellemstor|mellemstort|mellemstore|mindre|"
    r"større|god|godt|gode|solid|solidt|stykke|tyk|tykke|tynd|tynde|friske?|frisk|hele?|helt|rigelig)"
)
_AMOUNT = re.compile(
    rf"^(?P<about>(?:ca\.?|cirka|omkring|mindst)\s*)?(?P<number>{_NUMBER})"
    rf"(?:\s*(?:-|–|—|til|eller)\s*(?P<high>{_NUMBER}))?",
    re.IGNORECASE,
)
_TIMES = re.compile(
    rf"^\s*[x×*]\s*(?P<each>{_NUMBER})\s*(?P<unit>kg|gram|gr|g|ml|cl|dl|l)\b\.?", re.IGNORECASE
)
_UNIT = re.compile(r"^\s*(?P<unit>[a-zæøå]+)\b\.?(?=\s|$|\()", re.IGNORECASE)
_SIZE_THEN_UNIT = re.compile(rf"^\s*(?P<size>{_SIZES})\s+(?P<unit>[a-zæøå]+)\b\.?", re.IGNORECASE)
_SIZE_FIRST = re.compile(
    r"^(?:(?:meget|helt)\s+)?(?P<size>stor|stort|store|lille|mellemstor|mellemstort|mellemstore|"
    r"mindre|større|små)\s+(?=\S)",
    re.IGNORECASE,
)
_WEIGHT = re.compile(
    rf"(?P<per>\b(?:à|á|a|af|hver|pr\.?)\b)?\s*(?:ca\.?|cirka|omkring)?\s*(?P<number>{_NUMBER})"
    rf"(?:\s*(?:-|–|til)\s*{_NUMBER})?\s*(?P<unit>kg|kilo|gram|gr|g|ml|cl|dl|l|liter)\b\.?"
    r"(?P<after>\s*(?:pr\.?|hver|stykket|per)\b)?",
    re.IGNORECASE,
)
# "4 laksefileter à 125 g", "1 kalkunbryst på ca. 800 g", "1 spsk. Paprika 7 gram".
_WEIGHT_LAST = re.compile(
    rf"[\s,]+(?:(?:à|á|a|af|på)\s+)?(?:ca\.?\s*)?(?P<weight>{_NUMBER}\s*(?:kg|g|gr|gram|ml|dl))\.?"
    r"(?:\s*(?:pr\.?\s*stk|hver|stykket|i alt))?\.?$",
    re.IGNORECASE,
)
# What is left of a weight's bracket: "svarende til ca. 800 g", "150 g pr. stk. i alt".
_ABOUT = re.compile(r"\b(?:svarende til|i alt|pr|per|stk|stykket|hver|på|ca|cirka)\b\.?", re.I)
_DRAINED = re.compile(r"\b(?:drænet|drænede|afdryppe\w*|uden lage)\b", re.IGNORECASE)
_LIQUID = re.compile(
    r"(?:mælk|fløde|vin|vand|saft|juice|olie|eddike|bouillon|fond|sauce|sovs|yoghurt|skyr|øl|"
    r"creme fraiche|cremefraiche|soja|sirup|honning|drik)\b",
    re.IGNORECASE,
)
_NO_AMOUNT = re.compile(
    r"^(?:(?:efter (?:smag|behov|ønske)|lidt|evt\.?|eventuelt|gerne|valgfrit?|nogle?|"
    r"noget|rigeligt(?: med)?|masser af|en smule|friskkværnet(?= (?:salt|havsalt)))\s+)+",
    re.IGNORECASE,
)


def _counted(amount: str) -> str:
    """ "4" -> "4 stk", beside the weight that is bought."""
    return f"{amount} stk" if re.fullmatch(rf"[\d{_FRACTION},.-]+", amount) else amount


def _value(text: str) -> float:
    """ "1 ½" -> 1.5, "1/2" -> 0.5, "2,5" -> 2.5."""
    total = 0.0
    for part in re.findall(rf"\d+\s*/\s*\d+|[{_FRACTION}]|\d+(?:[.,]\d+)?", text):
        if "/" in part:
            top, bottom = part.split("/")
            total += float(top) / float(bottom) if float(bottom) else 0.0
        elif part in _FRACTION:
            total += {"½": 0.5, "¼": 0.25, "¾": 0.75, "⅓": 1 / 3, "⅔": 2 / 3, "⅛": 0.125}[part]
        else:
            total += float(part.replace(",", "."))
    return total


def _shown(number: float) -> str:
    if number >= 10:
        return str(round(number))
    return f"{number:.2f}".rstrip("0").rstrip(".").replace(".", ",")


def _tidy_number(text: str) -> str:
    """ "1 1/2" and "1½" -> "1½"; other numbers as written."""
    text = " ".join(text.split())
    for written, sign in (("1/2", "½"), ("1/4", "¼"), ("3/4", "¾"), ("1/3", "⅓"), ("2/3", "⅔")):
        text = re.sub(rf"(?<!\d){written}(?!\d)", sign, re.sub(r"\s*/\s*", "/", text))
    return re.sub(rf"(\d)\s+([{_FRACTION}])", r"\1\2", text)


# ------------------------------------------------------------------ names

# Which one to buy, said in a bracket or after a comma: it belongs in the name.
_WHICH = {
    "frisk": "frisk", "friske": "friske", "tørret": "tørret", "tørrede": "tørrede",
    "frost": "frossen", "frossen": "frossen", "frosne": "frosne", "frosset": "frossen",
    "røget": "røget", "røgede": "røgede", "varmrøget": "varmrøget", "koldrøget": "koldrøget",
    "usaltet": "usaltet", "usaltede": "usaltede", "saltede": "saltede", "stødt": "stødt",
    "stødte": "stødte", "glutenfri": "glutenfri", "laktosefri": "laktosefri", "vegansk": "vegansk",
    "veganske": "veganske", "øko": "økologisk", "økologisk": "økologisk", "økologiske": "økologiske",
    "fuldkorn": "fuldkorns-", "edelsuss": "edelsød", "edelsød": "edelsød",
}  # fmt: skip
# Herbs, spices, vegetables ... where "frisk" or "tørret" picks another shelf.
_AFTER = {"edelsød"}
_PREP = (
    r"hakkede?|hakket|revet|revne|snittede?|snittet|strimlede?|strimlet|skårne|skåret|skivede?|"
    r"skiveskårne|skiveskåret|pillede?|pillet|halverede?|halveret|kvarte|knuste?|knust|pressede?|"
    r"presset|skrællede?|skrællet|optøede?|optøet|skyllede?|skyllet|rensede?|renset|smeltet|"
    r"blødgjort|blødt?|stuetempereret|stuetempererede|kogte?|kogt|udstenede?|udstenet|flåede?|afdryppede?|"
    r"afdryppet|sigtede?|sigtet|pisket|piskede|ristede?|ristet|plukkede?|plukket|skrubbede?|"
    r"afpudset|afpudsede|udblødte?|grofthakkede?|grofthakket|finthakkede?|finthakket|groftrevet|"
    r"groftrevne|fintrevet|fintrevne|finsnittede?|finsnittet|fintsnittede?|fintsnittet|"
    r"fintstrimlede?|fintstrimlet|friskrevet|friskrevne|friskhakkede?|friskhakket|delte?|"
    r"findelte?|finthakkede|lunken|lunkent|kold|koldt|kolde|iskold|iskoldt"
)
_PREPARED = re.compile(
    rf"^(?:(?:(?:fint|groft|grof|fin|meget|let|nyligt?)\s+)?(?:{_PREP})(?:\s+og\s+(?:{_PREP}))?"
    r"(?:,\s*|\s+)(?=\S))+",
    re.IGNORECASE,
)
# ... but these are sold hakket, revet, knust, flået or ristet: the word says which one to buy.
_SOLD_SO = re.compile(
    r"kød\b|\b(?:kylling|kalkun|kalv|lam|okse|svin|tomat(?:er)?|ost|parmesan|mozzarella|cheddar|"
    r"emmentaler|grana|løg\b.*\bristede|mandler|hasselnødder|nødder|peanuts|rødbeder|rejer|"
    r"skinke|kebab|hørfrø|ægge?hvider?|æggeblommer?)\b",
    re.IGNORECASE,
)
# Meat and cheese cut up is another product; a vegetable cut up is the cook's work.
_CUT_SOLD = re.compile(
    r"kød\b|\b(?:bacon|skinke|kylling\w*|kalkun\w*|okse\w*|svine\w*|grise\w*|lamme?\w*|kalve\w*|"
    r"pancetta|chorizo|ost|feta|salatost|ananas|fersken|brød|toastbrød)\b",
    re.IGNORECASE,
)
_CUT = re.compile(
    r"\s+(?:skåret\s+|delt\s+|snittet\s+)?i\s+(?:(?:små|tynde|grove|store|skrå|mindre|mundrette|"
    r"fine|tykke|lange|ca\.?|\d+(?:\s*[x-]\s*\d+)?\s*cm)\s+)*"
    r"(?:tern|skiver|strimler|stykker|ringe|både|halve|kvarte|bider|buketter|stave|stænger)\b.*$",
    re.IGNORECASE,
)
_USE = re.compile(
    r"\s+(?:(?:lidt\s+)?ekstra\s+)?(?:til|for)\s+(?:at\s+)?(?:pynt|stegning\w*|servering\w*|pensling\w*|"
    r"smøring\w*|drys\w*|topping\w*|kogning\w*|panden|formen|dampning|friturestegning|garnering|"
    r"toppen|dressing\w*|sauce\w*|sovs\w*|marinade\w*|kyllingen|kødet|fisken|jævning\w*|bunden|"
    r"dejen|farsen|fyldet|salaten|vending|panering\w*)\b.*$",
    re.IGNORECASE,
)
_TASTE = re.compile(
    r"\s+(?:efter (?:smag|behov|ønske)(?: og (?:smag|behov|ønske))?|uden stok|med stilke|"
    r"med skræl|uden skræl|uden kerner|med top|uden top|ved stuetemperatur|fra køl|fra dagen før|"
    r"\(?valgfrit?\)?)\s*$",
    re.IGNORECASE,
)
# "Saften af 1 citron", "skal og saft fra ½ appelsin": the fruit is bought.
_PART = r"(?:fintrevet\s+)?(?:saft(?:en)?|skal(?:len)?|kernerne)"
_PART_OF = re.compile(
    rf"^(?P<part>(?:friskpresset\s+)?{_PART}(?:\s+og\s+{_PART})?)\s+(?:af|fra)\s+(?P<rest>.+)$",
    re.IGNORECASE,
)
# "Kartoffelmel rørt ud i lidt vand", "nudler til 4 personer": how, not what.
_HOW = re.compile(
    r"\s+(?:(?:opløst|udrørt|rørt|udblødt|blandet op|kogt)\s+(?:ud\s+)?(?:i|med|op)\b|"
    r"til\s+\d+\s+pers|af (?:god|bedste) kvalitet).*$",
    re.IGNORECASE,
)
# "1 rød og 1 gul peberfrugt", "1 tsk karry + 1 tsk paprika": each with its own amount.
_AND_MORE = re.compile(
    rf"\s*(?:\+|(?<!\d),|,(?=\s)|\bog\b)\s*(?={_NUMBER}\s*[a-zæøå])", re.IGNORECASE
)  # not "1,4 kg"
_ONLY_HOW = re.compile(
    r"(?:rød|rødt|røde|gul|gult|gule|grøn|grønt|grønne|stor|stort|store|lille|små|hel|helt|halv|"
    r"frisk|friske|tørret)$",
    re.IGNORECASE,
)
_CLOVES = re.compile(r"^(?P<rest>.*?)\bhvidløgsfed\b", re.IGNORECASE)
# Words of a comma's tail that make it another thing to buy, and not what to do with it.
_HEADING_WORDS = {
    "dej", "fyld", "sovs", "sauce", "dressing", "marinade", "pynt", "tilbehør", "topping", "fars",
    "farsen", "garniture", "lage", "krydderblanding", "ingredienser",
    "rub", "glasur", "bund", "bunden", "garnering", "servering", "derudover", "desuden",
}  # fmt: skip
_HEADING_START = re.compile(
    r"^(?:til|for)\s+(?:\w+\s*){1,3}$|^(?:tilbehør|pynt|topping|servering)\b", re.IGNORECASE
)
_BULLET = re.compile(r"^[\s▢□☐•·*✓–—-]+(?=\S)")


def _lower_first(text: str) -> str:
    """ "Hakkede tomater" -> "hakkede tomater"; a name in capitals stays."""
    return text[:1].lower() + text[1:] if len(text) > 1 and text[1].islower() else text


def is_heading(line: str, capitals: bool = True) -> bool:
    """Is a line among the ingredients a heading ("Sovs:", "Til servering", "Syltede agurker")?

    ``capitals``: do the site's ingredients start with capital letters themselves? If
    not, a line without an amount that does is a heading ("Frikadeller")."""
    text = line.strip()
    if not text or re.match(rf"^(?:ca\.?\s*)?[\d{_FRACTION}]", text):
        return False
    if text.endswith(":"):
        return True
    words = _tokens(text)
    if not words:
        return True  # "---"
    if _HEADING_START.match(text) or (len(words) == 1 and words[0] in _HEADING_WORDS):
        return True
    return not capitals and text[:1].isupper() and len(words) <= 5 and not is_seasoning(text)


def is_seasoning(text: str) -> bool:
    """Salt, pepper, oil: what a recipe names without an amount."""
    return bool(
        set(_tokens(text)) & {"salt", "peber", "havsalt", "flagesalt", "olie", "olivenolie", "smør"}
    )


def _amount(text: str) -> tuple[str, str, list[str]]:
    """The amount a line starts with: (amount, the rest of the line, notes)."""
    notes: list[str] = []
    first, _, after = text.partition(" ")
    if first.lower() in _WORD_NUMBERS and after:
        word, rest = _WORD_NUMBERS[first.lower()], after
        second, _, more = after.partition(" ")
        if second.lower() in ("halv", "halvt", "halve") and more:
            word, rest = "½", more
        elif second.lower() == "par" and more:
            word, rest = "2", more
        counted = re.match(r"[a-zæøå]+", rest.lower())
        size = _SIZE_THEN_UNIT.match(rest)
        known = (counted and counted.group() in _UNITS) or (size and size["unit"].lower() in _UNITS)
        if known or word != "1" or first.lower() in ("én", "ét", "to", "tre", "fire"):
            text = f"{word} {rest}"
    match = _AMOUNT.match(text)
    if match is None:
        return "", text, notes
    number = _tidy_number(match["number"])
    rest = text[match.end() :]
    if match["high"] and "eller" not in text[: match.end()].lower():
        number = f"{number}-{_tidy_number(match['high'])}"
    elif match["high"]:
        notes.append(text[: match.end()].strip())
    if re.match(r"^\s*%", rest):
        return "", text, notes  # "50 % rugmel"
    if times := _TIMES.match(rest):  # "2 x 400 g"
        total = _value(match["number"]) * _value(times["each"])
        notes.append(text[: match.end() + times.end()].strip())
        return f"{_shown(total)} {_UNITS[times['unit'].lower()]}", rest[times.end() :], notes
    if (sized := _SIZE_THEN_UNIT.match(rest)) and sized["unit"].lower() in _UNITS:
        if sized["size"].lower() not in ("frisk", "friske"):
            notes.append(sized["size"].lower())
            rest = rest[sized.start("unit") :]
        else:
            rest = f"{rest[sized.start('unit') : sized.end()]} {sized['size']}{rest[sized.end() :]}"
    unit = ""
    found = _UNIT.match(rest)
    if found and found["unit"].lower() in _UNITS:
        # "1 blad selleri" but "2 blade", "1 glas": the word alone is the thing itself.
        if rest[found.end() :].strip():
            unit, rest = found["unit"].lower(), rest[found.end() :]
    elif found and (grams := _POUNDS.get(found["unit"].lower())):
        return f"{_shown(_value(match['number']) * grams)} g", rest[found.end() :], notes
    shown = _UNITS.get(unit, "")
    if shown == "stk" and unit not in ("stk", "styk", "stks", "stykker"):
        shown = ""
    return f"{number} {shown}".strip(), rest, notes


def _weigh(amount: str, name: str, text: str) -> str | None:
    """The weight a bracket gives ("ca. 600 g", "à 125 g"), when it says the amount better."""
    weight = _WEIGHT.search(text)
    if weight is None or _DRAINED.search(text) or re.search(r"\d\s*%", weight.group()):
        return None
    unit = _UNITS[weight["unit"].lower()]
    number, _, counted = amount.partition(" ")
    if counted in _SPOONS or counted in ("g", "kg", "ml", "cl", "l"):
        return None
    if counted in ("dl", "kop", "kopper") and (unit not in ("g", "kg") or _LIQUID.search(name)):
        return None
    if re.match(r"^\s*(?:fra|af)\s", text):
        return None  # "(fra en dåse på 400 g)" says what is left of it
    each = _value(weight["number"])
    count = _value(number.split("-")[0]) if number else 1.0
    if (weight["per"] or weight["after"] or counted in _PACKS) and count:
        # "4 laksefileter (à 125 g)", "2 dåser (400 g)": each of them.
        return f"{_shown(each * count)} {unit}"
    return f"{_shown(each)} {unit}"


def read_line(text: str) -> list[dict[str, str]]:
    """An ingredient's line: [{name, amount, note}] (two things without an amount,
    "ris og naanbrød", are two). Empty when there is nothing on it."""
    text = _BULLET.sub("", one_line(text, 300)).replace("⁄", "/").strip(" .;")
    if not re.search(r"\w", text):
        return []
    if label := re.match(r"^[a-zæøå ]{3,30}:\s+(?=\S)", text, re.IGNORECASE):
        text = text[label.end() :]  # "Krydderier: 1 tsk karry, 1 tsk paprika"
    if several := _several(text):
        return [item for one in several for item in read_line(one)]
    notes: list[str] = []
    if part := _PART_OF.match(text):
        notes.append(part["part"])
        text = part["rest"]
    if (vague := _NO_AMOUNT.match(text)) and text[vague.end() :]:
        notes.append(vague.group().strip())
        text = text[vague.end() :]
    amount, name, more = _amount(text)
    notes += more
    name = name.strip()
    if part := _PART_OF.match(name):  # "1 tsk skal af citron"
        notes += [part["part"], amount]
        amount, name, more = _amount(part["rest"])
        notes += more
        name = name.strip()
    name = re.sub(r"^(?:af|med)\s+", "", name, flags=re.IGNORECASE)
    name, plus, extra = name.partition(" + ")
    if plus:
        notes.append(f"+ {extra.strip()}")
    head, comma, rest = name.partition(", ")
    if comma and _WEIGHT_LAST.search(head):  # "1 kylling på ca. 1,4 kg, parteret"
        name = head
        notes.append(rest.strip())
    # "1 spsk. Paprika 7 gram": a conversion after the name.
    if (tail := _WEIGHT_LAST.search(name)) and tail.start():
        if not amount:
            amount = tail["weight"]
        elif better := _weigh(amount, name[: tail.start()], tail.group()):
            notes.append(_counted(amount))
            amount = better
        else:
            notes.append(tail["weight"])
        name = name[: tail.start()]
    amount, which, more = _brackets(amount, name)
    notes += more
    name = re.sub(r"\s*\([^()]*\)?", " ", name).replace(")", " ")
    name = re.sub(r"\bdåsetomat(?:er)?\b", "hakkede tomater", name, flags=re.IGNORECASE)
    name = " ".join(name.split()).strip(" ,;.")
    if not name:
        return []
    if not amount and "," in name and (several := _two(name, strict=True)):
        return [_item(n, "", "; ".join(notes)) for n in several]
    name, found, said = _choices(name)
    which += found
    notes += said
    if size := _SIZE_FIRST.match(name):
        small = size["size"].lower() == "små" and re.search(r"kartof|majs|gulerød", name.lower())
        if not small:
            notes.append(size["size"].lower())
            name = name[size.end() :]
    name, said = _unprepared(name)
    notes += said
    if said and re.fullmatch(r"[\d½¼¾.,-]+", amount) and _UNIT.match(name):
        amount, name, _more = _amount(f"{amount} {name}")  # "3 knuste fed hvidløg"
        name = name.strip()
    if cloves := _CLOVES.match(name):
        amount = f"{amount} fed" if re.fullmatch(r"[\d½¼¾.,-]+", amount) else amount
        name = f"{cloves['rest']}hvidløg".strip()
    front = [w for w in which if "%" not in w and w not in _AFTER and w not in _tokens(name)]
    back = [w for w in which if ("%" in w or w in _AFTER) and w not in name]
    if front and front[0].endswith("-"):
        name = f"{front[0][:-1]}{name}" if "fuldkorn" not in name.lower() else name
        front = []
    if front and front[0] == "frossen" and name.endswith("r"):
        front = ["frosne"]
    if peel := re.match(r"^(citron|lime|appelsin)skal(?:ler)?$", name, re.IGNORECASE):
        notes.append(name)  # the fruit is bought for its peel
        name = peel[1]
    name = _lower_first(" ".join([*front[:1], _lower_first(name.strip(" ,;:-–")), *back[:1]]))
    if not amount and " " in name and (both := _two(name)):
        return [_item(n, "", "; ".join(notes)) for n in both]
    name = re.sub(r"\b(\w+) \1\b", r"\1", name)  # "dåsetomater, hakkede"
    if name in ("kanel", "vanilje") and re.search(r"stang|stænger", amount):
        amount, name = amount.split()[0], f"{name}stænger"  # not the ground one
    elif name == "sennep" and "dijon" in " ".join(notes).lower():
        name = "dijonsennep"
    name, notes = _bracket_names(name, notes)
    said_once = dict.fromkeys(n.strip(" ,;.") for n in notes if n)
    note = "; ".join(n for n in said_once if n and n.lower() != name.lower())
    return [_item(name, amount, note)]


# A word too broad to buy by, when a bracket says which one: "hakket fisk (fiskefars)".
_BROAD_NAMES = frozenset({"fisk", "kød", "ost", "fars", "kylling", "svin", "okse"})


def _bracket_names(name: str, notes: list[str]) -> tuple[str, list[str]]:
    """The thing a bracket names, when the name itself is only its kind: "fisk"
    (fiskefars) is fiskefars, "kød" (oksekød) is oksekød."""
    if name.lower() not in _BROAD_NAMES:
        return name, notes
    for note in notes:
        word = note.strip(" ,;.").lower()
        if (
            re.fullmatch(r"[a-zæøå]+", word)
            and len(found := parts(word)) > 1
            and (parts(name)[-1] in found)
        ):
            return word, [n for n in notes if n is not note]
    return name, notes


def _item(name: str, amount: str, note: str) -> dict[str, str]:
    item = {"name": name[:200], "amount": amount[:60]}
    return {**item, "note": note[:200]} if note else item


def _several(text: str) -> list[str] | None:
    """The things of a line that gives each its amount; None when it is only one."""
    if "(" in text or not re.match(rf"^{_NUMBER}\s", text):
        return None
    parts = [p.strip() for p in _AND_MORE.split(text)]
    if len(parts) < 2 or len(parts) > 5 or not all(re.match(_NUMBER, p) for p in parts):
        return None
    words = [re.findall(r"[a-zæøå]{2,}", p.lower()) for p in parts]
    if any(all(w in _UNITS for w in found) for found in words):
        return None  # "Hakkede tomater, 400 g"
    if _ONLY_HOW.search(parts[0]):  # "1 rød og 1 gul peberfrugt"
        parts[0] += f" {parts[-1].split()[-1]}"
    return parts


def _brackets(amount: str, name: str) -> tuple[str, list[str], list[str]]:
    """What a name's brackets say: (the amount, better said; which one to buy; notes)."""
    which: list[str] = []
    notes: list[str] = []
    plain = re.sub(r"\([^()]*\)?", "", name)
    for bracket in re.findall(r"\(([^()]*)\)?", name)[:5]:
        said = bracket
        if better := _weigh(amount, plain, bracket):
            notes.append(_counted(amount))
            amount = better
            said = _ABOUT.sub(" ", _WEIGHT.sub(" ", bracket))
            if not re.search(r"\w", said):
                continue
        elif not amount and (
            pieces := re.fullmatch(r"(?:ca\.?\s*)?(\d+)\s*stk\.?", bracket.strip())
        ):
            amount = f"{pieces[1]} stk"
            continue
        found = _which(said)
        which += found
        if len(_tokens(said)) > len(found) or not found:
            notes.append(said.strip(" ,;"))
    return amount, which, notes


def _which(text: str) -> list[str]:
    """What a bracket or a comma's tail says about which one to buy."""
    if re.search(r"\b(?:eller|kan|erstat\w*|uden|ikke)\b", text, re.IGNORECASE):
        return []
    found = [_WHICH[w] for w in re.findall(r"[a-zæøå]+", text.lower()) if w in _WHICH][:1]
    if percent := re.search(r"\d+(?:[.,]\d+)?(?:\s*-\s*\d+(?:[.,]\d+)?)?\s*%", text):
        found.append(re.sub(r"\s", "", percent.group()))
    return found


_COOKED_FIRST = re.compile(
    r"(?:kold|koldt|kolde|afkølede?|afkølet|store?|stort|små|friske?|frisk|modne?|moden|skrællede|rensede|kogte?)",
    re.IGNORECASE,
)


def _comma(name: str) -> tuple[str, str, str]:
    """Before and after the first comma that is not in a number ("letmælk 1,5 %")."""
    if comma := re.search(r",(?!\d)|(?<!\d),", name):
        return name[: comma.start()], ",", name[comma.end() :]
    return name, "", ""


def _choices(name: str) -> tuple[str, list[str], list[str]]:
    """The thing before "eller" and before the comma: (name, which one, notes)."""
    notes: list[str] = []
    which: list[str] = []
    head, _, other = re.sub(r",\s*(?=eller\b)", " ", name).partition(" eller ")
    # "svine- eller kalvekød" is one thing with two names; the first alone says nothing.
    if other and not head.endswith("-") and not other.strip().startswith("-"):
        notes.append(f"eller {other.strip()}")
        # "1 stor eller 2 små løg": the thing stands after both.
        name = f"{head} {other.split()[-1]}" if _ONLY_HOW.fullmatch(head.strip()) else head
    head, comma, tail = _comma(name)
    if comma and _COOKED_FIRST.fullmatch(head.strip()):  # "kolde, kogte kartofler"
        notes.append(head.strip())
        name, (head, comma, tail) = tail.strip(), _comma(tail.strip())
    if comma and tail.strip():
        done = re.match(
            r"^\s*(?:fint |groft )?(hakkede?|hakket|flåede|revet|skiveskåret)\b", tail, re.I
        )
        if done and _SOLD_SO.search(head):  # "oksekød, hakket": it is sold so
            name = f"{done[1].lower()} {_lower_first(head.strip())}"
        elif re.search(r"kød$", head.strip(), re.I) and (cut := re.search(
            r"\bi\s+(?:\w+\s+){0,2}(?:tern|strimler)\b", tail, re.I
        )):  # fmt: skip
            name = f"{head.strip()} {cut.group()}"  # oksekød i tern is not a steak
        else:
            name = head
            notes.append(tail.strip())
        which += _which(tail)
        if which and len(_tokens(tail)) <= 1 and notes and notes[-1] == tail.strip():
            notes.pop()
    elif " - " in name or " – " in name:
        name, tail = re.split(r"\s[-–]\s", name, maxsplit=1)
        notes.append(tail.strip())
        which += _which(tail)
    return name.strip(" ,;"), which, notes


def _unprepared(name: str) -> tuple[str, list[str]]:
    """The thing as it is bought: what is done to it at home becomes a note."""
    notes: list[str] = []
    for pattern in (_HOW, _USE, _TASTE, _USE):
        if (tail := pattern.search(name)) and tail.start() > 1:
            notes.append(tail.group().strip())
            name = name[: tail.start()]
    if (
        (tail := _CUT.search(name))
        and tail.start() > 1
        and not _CUT_SOLD.search(name[: tail.start()])
    ):
        notes.append(tail.group().strip())
        name = name[: tail.start()]
    if prepared := _PREPARED.match(name):
        rest = name[prepared.end() :]
        words = prepared.group().lower()
        sold = (
            _SOLD_SO.search(rest)
            and re.search(r"hakke|rev(?:et|ne)|knust|flåe|ristede|pille|kogt", words)
            and "soltørrede" not in rest.lower()
        ) or (re.match(r"^(?:løg|hasselnødder|mandler)\b", rest) and "ristede" in words)
        if sold:
            # "groft hakkede tomater" are sold as hakkede tomater.
            name = re.sub(r"^(?:(?:fint|groft|grof|fin)\s*)(?=hakke|rev)", "", name, flags=re.I)
        else:
            notes.append(prepared.group().strip(" ,"))
            name = rest
    return name, notes


def _two(name: str, strict: bool = False) -> list[str] | None:
    """Two or more things on one line without an amount: "ris og naanbrød"; ``strict``
    when we must know every one of them ("salt, peber", not "ris, kogte")."""
    parts = [p.strip() for p in re.split(r",|\s+og\s+|\s*&\s*", name) if p.strip()]
    if len(parts) < 2 or len(parts) > 4:
        return None
    if spec_for(name).entry is not None and spec_for(name).key == name.lower():
        return None
    known = [p for p in parts if spec_for(p).entry is not None or is_seasoning(p)]
    if len(known) < (len(parts) if strict else 1) or any(
        len(p.split()) > 2 or p.endswith("-") for p in parts
    ):
        return None
    return [_unprepared(_lower_first(p))[0] for p in parts]


def read_ingredients(lines: list[str]) -> list[dict[str, str]]:
    """The ingredients of a page, without its headings."""
    texts = [t for t in (_BULLET.sub("", one_line(line, 300)) for line in lines) if t]
    names = [
        m["rest"]
        for t in texts
        if (m := re.match(rf"^[\d{_FRACTION}][^a-zæøå]*(?:[a-zæøå.]+\s+)?(?P<rest>\S.*)$", t, re.I))
    ]
    capitals = sum(n[:1].isupper() for n in names) * 2 >= max(1, len(names))
    out: list[dict[str, str]] = []
    for text in texts:
        if is_heading(text, capitals):
            continue
        for item in read_line(text):
            if not any(i == item for i in out):
                out.append(item)
    return out


# ------------------------------------------------------------------ how many it is for

_PEOPLE = re.compile(
    r"(\d{1,3})(?:\s*(?:-|–|til|eller)\s*\d{1,3})?\s*(?:pers\b|pers\.|person\w*|portion\w*|voksne?\b|"
    r"mennesker|spisende|kuverter|serveringer|servings?|people)",
    re.IGNORECASE,
)
_FOR = re.compile(
    r"^(?:til|for)\s+(?:ca\.?\s*)?(\d{1,2})(?:\s*(?:-|–)\s*\d{1,2})?\s*$", re.IGNORECASE
)
_PEOPLE_AND_CHILDREN = re.compile(
    r"(\d{1,2})\s*voksne?\s*(?:og|\+|,)\s*(\d{1,2})\s*børn", re.IGNORECASE
)
_MEAT = re.compile(
    r"kød|kylling|kalkun|laks|torsk|fisk|rejer|mørbrad|kotelet|bacon|pølse|flæsk|fars|bryst|filet",
    re.IGNORECASE,
)
GRAMS_OF_MEAT = 135  # what a person eats, when a page only says "15 stk."


def read_servings(said: list[str]) -> int | None:
    """How many people a page says it is for: "4 personer", "til 2", "4"; None when it
    counts something else ("15 stk.", "1 tærte") or says nothing."""
    texts = [one_line(t, 100) for t in said if one_line(t, 100)]
    for text in texts:
        if both := _PEOPLE_AND_CHILDREN.search(text):
            return _people(int(both[1]) + int(both[2]))
    for pattern in (_PEOPLE, _FOR):
        for text in texts:
            if found := pattern.search(text):
                return _people(int(found[1]))
    # A bare number is people, unless another text says what is counted.
    if all(re.fullmatch(r"(?:ca\.?\s*)?\d{1,3}(?:\s*[-–]\s*\d{1,3})?", t) for t in texts):
        for text in texts:
            number = int(re.search(r"\d+", text).group())  # type: ignore[union-attr]
            if 1 <= number <= 12:
                return number
    return None


def _people(number: int) -> int | None:
    return number if 1 <= number <= 50 else None


def guess_servings(ingredients: list[dict[str, Any]], unknown: int = 4) -> int:
    """About how many a recipe is for, from its meat or fish; ``unknown`` without any."""
    grams = 0.0
    for item in ingredients:
        if not _MEAT.search(str(item.get("name") or "")) or re.search(
            r"bouillon|fond", item["name"]
        ):
            continue
        if weight := _WEIGHT.match(str(item.get("amount") or "")):
            unit = _UNITS[weight["unit"].lower()]
            grams += _value(weight["number"]) * {"g": 1, "kg": 1000}.get(unit, 0)
    return max(2, min(8, round(grams / GRAMS_OF_MEAT))) if grams >= 200 else unknown


# ------------------------------------------------------------------ how long it takes

_COUNT = r"(?:\d+\s*½|½|\d+(?:[.,]\d+)?|halvanden|en halv|en|et par|to|tre)"
_LENGTH = re.compile(
    rf"(?P<low>\b(?:et kvarter|tre kvarter|en halv time)\b|(?<![\d,.]){_COUNT})"
    rf"(?:\s*(?:-|–|til)\s*(?P<high>{_COUNT}))?"
    r"\s*(?P<unit>minutter|minut|min\b|timers?|time|døgn)?",
    re.IGNORECASE,
)
_NOT_ADDED = re.compile(
    r"\b(?:efter|sidste|første|hver|hvert|undervejs|imens|mens|samtidig|alternativt|eller|inden for|"
    r"hvis|før|op til|de|vend\w*)\s*(?:ca\.?|cirka|de|det|cirka)?\s*$",
    re.IGNORECASE,
)
_MEANWHILE = re.compile(r"\b(?:imens|i mellemtiden|samtidig|mens)\b", re.IGNORECASE)
_ON_THE_SIDE = re.compile(
    r"\b(?:kog|kogt|koges|kogning\w*)\b[^.]*\b(?:ris\w*|kartof\w*|pasta\w*|spaghetti|nudler\w*|bulgur\w*|æg\w*|couscous|"
    r"quinoa)\b|\b(?:ris\w*|kartof\w*|pasta\w*|spaghetti|nudler\w*|bulgur\w*)\b[^.]*\b(?:kog|koges)\b",
    re.IGNORECASE,
)
_WAIT = re.compile(
    r"\b(?:blød|udblød\w*|mariner\w*|træk\w*|hæve\w*|hvile\w*|køleskab\w*|køles?|sætte sig|natten)\b",
    re.IGNORECASE,
)
_OVERNIGHT = re.compile(r"\b(?:natten over|aftenen før|dagen før|et døgn|i blød)\b", re.IGNORECASE)
# "... i 25 min. (20 min. i varmluft)" is one sentence.
_SENTENCES = re.compile(r"(?<=[.!?])\s+(?=[A-ZÆØÅ])")
LONG_WAIT = 120  # minutes: from here it is started earlier, and is not cooking time


def _minutes(count: str, unit: str) -> float:
    text = count.lower().strip()
    whole = {"et kvarter": 15, "tre kvarter": 45, "en halv time": 30}.get(text)
    if whole:
        return whole
    number = {
        "en": 1.0,
        "to": 2.0,
        "tre": 3.0,
        "et par": 2.0,
        "en halv": 0.5,
        "halvanden": 1.5,
    }.get(text) or _value(text)
    unit = unit.lower()
    return number * (1440 if unit.startswith("døgn") else 60 if unit.startswith("time") else 1)


def _lengths(sentence: str) -> list[tuple[float, float]]:
    """The lengths of time a sentence says something takes: [(least, most)] in minutes."""
    plain = re.sub(r"\([^()]*\)", " ", sentence)
    if plain != sentence and (found := _lengths(plain)):
        return found  # "25 min. (20 min. i varmluft)" is not 45
    out = []
    for match in _LENGTH.finditer(sentence):
        low = match["low"]
        unit = match["unit"] or ""
        if not unit and low.lower() not in ("et kvarter", "tre kvarter", "en halv time"):
            continue
        if _NOT_ADDED.search(sentence[: match.start()]):
            continue
        least = _minutes(low, unit)
        most = _minutes(match["high"], unit) if match["high"] else least
        if least and not re.match(r"^\s*(?:før|gammel)", sentence[match.end() :]):
            times = 2 if re.search(r"^\s*(?:på|pr\.?)\s*hver side", sentence[match.end() :]) else 1
            out.append((least * times, max(least, most) * times))
    return out


def step_minutes(text: str) -> int:
    """The longest time a step says something takes: for its timer."""
    found = [most for s in _SENTENCES.split(text[:1000]) for _, most in _lengths(s)]
    return int(min(600, max(found))) if found else 0


def read_times(steps: list[str]) -> tuple[int, int, bool]:
    """What the steps say it takes: (least, most) minutes, and whether it is started
    long before (soaked or marinated). What is done meanwhile is not added; rice or
    potatoes boil while the rest is made."""
    least = most = 0.0
    side = side_most = 0.0
    ahead = False
    for step in steps:
        for sentence in _SENTENCES.split(step[:2000]):
            waits = bool(_WAIT.search(sentence) or _OVERNIGHT.search(sentence))
            if _OVERNIGHT.search(sentence):
                ahead = True
            found = _lengths(sentence)
            if waits and any(low >= LONG_WAIT for low, _ in found):
                ahead = True
                continue
            if _MEANWHILE.search(sentence) or _ON_THE_SIDE.search(sentence):
                side = max([side, *(low for low, _ in found)])
                side_most = max([side_most, *(high for _, high in found)])
                continue
            least += sum(low for low, _ in found)
            most += sum(high for _, high in found)
    return round(max(least, side)), round(max(most, side_most)), ahead


def about_minutes(steps: list[str], ingredients: int) -> int:
    """About how long a dish takes when nobody says: what the steps say, and the work
    with the ingredients, to the next five minutes. 0 when the steps give no times."""
    _least, most, _ahead = read_times(steps)
    if not most:
        return 0
    return math.ceil((most + 5 + min(ingredients, 12)) / 5) * 5


# ------------------------------------------------------------------ the whole recipe

_ORDERS = {
    "server", "servér", "steg", "kog", "bag", "bland", "rør", "pisk", "skær", "hak", "smag", "lad", "tilsæt",
    "vend", "kom", "hæld", "læg", "fordel", "drys", "pynt", "anret", "varm", "brun", "tænd", "sæt", "tag", "form",
    "ælt", "riv", "smelt", "krydr", "nyd", "spis", "skræl", "pres", "krydder", "del", "fjern",
}  # fmt: skip


def read_steps(lines: list[str]) -> list[dict[str, Any]]:
    """The steps, each with its time; a heading among them goes before the next one."""
    out: list[dict[str, Any]] = []
    heading = ""
    for text in (one_line(line, 1000) for line in lines):
        words = re.findall(r"[a-zæøå]+", text.lower())
        if not words:
            continue
        if (text.endswith(":") and len(text) < 60) or (
            len(words) <= 4 and text[-1] not in ".!?" and words[0] not in _ORDERS and not re.search(r"\d", text)
        ):  # fmt: skip
            heading = text.rstrip(":")
            continue
        full = f"{heading}: {text}" if heading else text
        heading = ""
        out.append({"text": full[:1000], "minutes": step_minutes(text)})
    if heading and not out:
        out.append({"text": heading, "minutes": 0})
    return out[:60]


def is_vegetarian(category: str, ingredients: list[dict[str, Any]]) -> bool:
    """Says the page so, and nothing in it is meat or fish."""
    if "veget" not in category and "vegan" not in category and "kødfri" not in category:
        return False
    return not any(
        has_food(str(i.get("name") or ""), rule)
        for i in ingredients
        for rule in ("meat", "fish", "shellfish")
    )


def read_recipe(found: dict[str, Any]) -> dict[str, Any]:
    """A page's recipe (recipe_page.parse) in the collection's words."""
    ingredients = read_ingredients(found["ingredients"])
    steps = read_steps(found["steps"])
    texts = [s["text"] for s in steps]
    out: dict[str, Any] = {
        "name": found["name"],
        "type": "vegetar" if is_vegetarian(found["category"], ingredients) else "normal",
        "total_minutes": found["total_minutes"],
        "active_minutes": found["active_minutes"],
        "ingredients": ingredients,
        "steps": steps,
        "tip": found["tip"],
    }
    servings = read_servings(found["yield"])
    if servings is None:
        out["servings"] = guess_servings(ingredients)
        out["servings_said"] = (
            next((one_line(t, 40) for t in found["yield"] if re.search(r"[a-zæøå]", t, re.I)), "")
            or "ikke oplyst"
        )
    else:
        out["servings"] = servings
    least, _most, ahead = read_times(texts)
    if ahead:
        out["ahead"] = True
    if not out["total_minutes"]:
        out["total_minutes"] = about_minutes(
            texts, sum(not is_tap_water(i["name"]) for i in ingredients)
        )
        out["time_about"] = bool(out["total_minutes"])
    elif least > out["total_minutes"] and not ahead:
        out["total_minutes"] = math.ceil(least / 5) * 5
        out["time_about"] = True
    if not out.get("time_about"):
        out.pop("time_about", None)
    out["active_minutes"] = min(
        out["active_minutes"], out["total_minutes"] or out["active_minutes"]
    )
    return out
