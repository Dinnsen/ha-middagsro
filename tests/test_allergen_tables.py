"""The judge against people's labels, written before it was run on them (allergens.py).

Each table is a ratchet: what was missed and what was stopped needlessly may only get
fewer. A table's first run is in its own header and in the report of the night it came.
"""

from __future__ import annotations

import pathlib

import pytest

from custom_components.middagsro.allergens import HAS, judge

from .allergen_labels import MAYBE, NO_FOOD, SURE
from .shelf import SHELF

CORPUS = pathlib.Path(__file__).parent / "corpus"
CODES = {
    "g": "gluten", "m": "milk", "e": "egg", "n": "nuts", "p": "peanuts", "s": "soy", "z": "sesame",
    "c": "celery", "u": "mustard", "f": "fish", "k": "shellfish", "b": "molluscs", "w": "sulphites",
    "P": "pork", "O": "beef", "h": "spicy",
}  # fmt: skip
MEAT, ANIMAL = "POB", "POBfkbemv"


def _named(path: pathlib.Path) -> tuple[list[str], list[str]]:
    """A names table's (sure ones missed, needless stops), each as "rule: name"."""
    missed, needless = [], []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("#") or not line.strip():
            continue
        parts = line.split("\t")
        kind, (name, has, may) = (
            (parts[0], ([*parts, "", ""])[1:4])
            if parts[0] in ("P", "I")
            else ("P", ([*parts, "", ""])[:3])
        )
        rules = [(rule, code in has, code in may) for code, rule in CODES.items()]
        rules.append(("meat", any(c in has for c in MEAT), any(c in may for c in MEAT + "v")))
        rules.append(
            ("animal_products", any(c in has for c in ANIMAL), any(c in may for c in ANIMAL))
        )
        for rule, sure, maybe in rules:
            level = judge(name, rule, product=kind == "P")[0]
            if sure and level != HAS:
                missed.append(f"{rule}: {name}")
            elif not sure and not maybe and level == HAS:
                needless.append(f"{rule}: {name}")
    return missed, needless


@pytest.mark.parametrize(
    ("table", "most_missed", "most_needless"),
    [
        # Written by the day builder of 17 December; 58 missed and 6 needless on its first run.
        ("allergens_heldout.tsv", 7, 0),
        # 438 names of the night of 19 December; 43 missed and 7 needless on its first run.
        ("allergens_fresh1.tsv", 1, 2),
    ],
)
def test_names_tables(table: str, most_missed: int, most_needless: int) -> None:
    """Things that (nearly) always have it are known by their names, in every shop."""
    missed, needless = _named(CORPUS / table)
    assert len(missed) <= most_missed, missed
    assert len(needless) <= most_needless, needless


def test_recorded_shelf() -> None:
    """The recorded REMA shelf, labelled by the attacker of 17 December by product number:
    305 sure ones missed and 48 needless stops before the word tables were written."""
    labelled = {
        int(number)
        for line in (CORPUS / "allergens_shelf_ids.txt").read_text(encoding="utf-8").splitlines()
        if not line.startswith("#")
        for number in line.split()
    }
    missed, needless = [], []
    for number in sorted(labelled - NO_FOOD):
        product = SHELF[number]
        text = ", ".join(t for t in (product.name, product.underline, *(product.labels or [])) if t)
        for rule, sure in SURE.items():
            level = judge(text, rule, product=True, shelf=product.department or "")[0]
            if number in sure and level != HAS:
                missed.append(f"{rule}: {text}")
            elif number not in sure and number not in MAYBE[rule] and level == HAS:
                needless.append(f"{rule}: {text}")
    assert len(missed) <= 0, missed
    assert len(needless) <= 4, needless
