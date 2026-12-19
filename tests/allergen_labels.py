"""What food has in it, by people's own labels: the tests' judge, never the app's words.

``tests/corpus/allergens_shelf.tsv`` is the recorded shelf, labelled from the names before
any code was run, and ``NAMES`` what an ingredient's name tells a careful parent.
"""

from __future__ import annotations

import pathlib
import re
from typing import Any

from .shelf import SHELF

CORPUS = pathlib.Path(__file__).parent / "corpus"
SURE: dict[str, set[int]] = {}
MAYBE: dict[str, set[int]] = {}
for _line in (CORPUS / "allergens_shelf.tsv").read_text(encoding="utf-8").splitlines():
    if not _line.startswith("#"):
        _rule, _sure, _maybe = _line.split("\t")
        SURE[_rule] = {int(i) for i in _sure.split()}
        MAYBE[_rule] = {int(i) for i in _maybe.split()}
NO_FOOD = SURE.pop("-")
del MAYBE["-"]
# The products the labels are about; the shelf has grown since, and the rest go by name.
LABELLED = {
    int(number)
    for line in (CORPUS / "allergens_shelf_ids.txt").read_text(encoding="utf-8").splitlines()
    if not line.startswith("#")
    for number in line.split()
}

# What (nearly) always has it, by name. Written by hand for the ingredients the tests have.
_WHEAT = (
    r"rigatoni|linguine|ciabatta|croutoner|udon|teriyaki|suppehorn|fiskefrikadelle|fiskepinde|nuggets"
    r"|pizza(?!sauce)|tartelet|spaghetti|lasagne|mornay|havregryn|(?<!ris)nudler|hoisin|naan|ristede løg"
    r"|burgerboller|brioche|^kødboller|brun sauce|panko|gyoza|sojasauce|^rasp|bulgur|^pasta(?!sauce)"
    r"|(?<!risg)(?<!tomat)(?<!karry)pasta\b|brød|boller|tortilla|tærtedej|couscous|hvedemel|penne"
)
NAMES: dict[str, str] = {
    "gluten": _WHEAT,
    "milk": r"pesto|cæsar|cremefine|margherita|fløde|mornay|philadelphia|tikka|port salut|parmesan|feta"
    r"|mælk(?!.*kokos)|\bost\b|revet ost|yoghurt|fraiche|mozzarella|smør|skyr|mascarpone|padano",
    "egg": r"remoulade|\bæg\b|skrabeæg|frilandsæg|mayonnaise|omelet|bearnaise|cæsar|carbonara|brioche",
    "nuts": r"pesto|mandler|mandel|valnød|hasselnød|cashew|pistacie",
    "peanuts": r"peanut|jordnød",
    "soy": r"teriyaki|hoisin|goma|edamame|soja|tofu",
    "sesame": r"goma|hummus|sesam|tahin",
    "celery": r"suppeurter|hønsekødssuppe|bouillon|selleri",
    "mustard": r"remoulade|sennep|cæsar",
    "fish": r"laks|torsk|fisk|sild|rødspæt|\btun\b|cæsar|makrel|(?<!t)ørred",
    "shellfish": r"reje|musling|krebs|hummer|østerssauce",
    "molluscs": r"østerssauce|musling",
    "sulphites": r"hvidvin|rødvin",
    "pork": r"salsiccia|bacon|pulled pork|^kødboller|skinke|hotdog|pølse|svin|gris|flæsk|medister|chorizo|hamburgerryg",
    "beef": r"okse|højreb|rib eye|kalv|bøf",
    "spicy": r"chili(?!.*sød)|karrypasta|sambal",
}
NAMES["meat"] = (
    f"{NAMES['pork']}|{NAMES['beef']}|kylling|hønse|høns\\b|kalkun|\\band(?!en)|lamme|gyoza|kebab"
)
NAMES["animal_products"] = "|".join(
    [NAMES[rule] for rule in ("meat", "milk", "egg", "fish", "shellfish")] + ["honning"]
)
_PLANTS = r"kokos|havre|soja|peanut|jordnød|plante|vegan"
EXCUSED: dict[str, str] = {
    "milk": rf"{_PLANTS}|risengrød|mælkefri",
    "gluten": r"glutenfri|gluten fri|ris|majs|kartoffel|tomatpasta",
    "egg": r"pålæg|æggefri",
    "animal_products": rf"{_PLANTS}|bønnefyld|tofu",
    "meat": r"vegetar|plante|kødfri",
    "beef": r"bøftomat",
    "pork": r"okse|kylling|kalkun|vegetar|lam|pølsebrød",
}
_BY_LABEL = {(p.name, p.underline): p.id for p in SHELF.values()}


def name_has(name: str, rule: str) -> bool:
    """Does a careful parent know it by the name?"""
    low = name.lower()
    excused = EXCUSED.get(rule)
    return bool(re.search(NAMES[rule], low)) and not (excused and re.search(excused, low))


def product_has(product: dict[str, Any], rule: str) -> bool:
    """Is it labelled so on the shelf (in whichever shop the sim sells it)? By its name
    when it isn't on the recorded shelf."""
    number = _BY_LABEL.get((product.get("name"), product.get("underline")))
    if number is not None and number in LABELLED:
        return number in SURE[rule]
    labels = " ".join(product.get("labels") or [])
    return name_has(f"{product.get('name')} {labels}", rule)
