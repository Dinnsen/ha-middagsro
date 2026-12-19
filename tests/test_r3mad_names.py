"""r3mad: products judged by their names (Bilka, Nemlig, and REMA before its text is read):
cuts and dishes known by other names, and butter pastry."""

from __future__ import annotations

import pytest

from custom_components.middagsro import safety

from .sim.recipes import site_recipe

CASES = [
    ("beef", "picanha", "PICANHA", "Ca. 1,2 kg"),
    ("beef", "bavette", "BAVETTE", "Ca. 500 g"),
    ("beef", "brisket", "BRISKET", "Røget 1 kg"),
    ("beef", "oxtail", "OXTAIL", "Halestykker 1 kg"),
    ("beef", "bulgogi", "BULGOGI", "Marineret 400 g"),
    ("pork", "carnitas", "CARNITAS", "400 g"),
    ("pork", "tonkatsu", "TONKATSU", "Paneret 2 stk"),
    ("milk", "croissanter", "CROISSANTER", "4 stk"),
    ("milk", "pain au chocolat", "PAIN AU CHOCOLAT", "4 stk"),
    ("milk", "wienerbrød", "WIENERBRØD", "Spandauer 4 stk"),
]


def _settings(rule: str) -> dict:
    if rule in ("beef", "pork"):
        return {"allergies": [], "avoid": [rule]}
    return {"allergies": [rule], "avoid": []}


@pytest.mark.parametrize(("rule", "name", "product", "underline"), CASES)
def test_known_by_another_name(rule: str, name: str, product: str, underline: str) -> None:
    """Bought for a family who can't have it: asked first, never sent silently."""
    line = {"name": name, "product": {"id": 1, "name": product, "underline": underline}}
    safety.mark_line(line, _settings(rule))
    assert line.get("unsafe"), line


def test_a_picanha_dinner_for_a_family_without_beef() -> None:
    recipe = site_recipe(
        "Picanha med chimichurri | 60 | 1 kg picanha; 1 glas chimichurri; 800 g kartofler", 1
    )
    assert safety.recipe_conflicts(recipe, {"allergies": [], "avoid": ["beef"]})
