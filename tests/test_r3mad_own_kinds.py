"""The family's own words, both ways: a product or a dish that is nearly always that food
("kikærter": HUMMUS, falafel), and a dish whose ingredients have it. And what is no such
thing stays free (never a question for nothing)."""

from __future__ import annotations

import pytest

from custom_components.middagsro import safety

from .sim.recipes import site_recipe

# (own words, a product's name that is mostly it)
PRODUCTS = [
    ("kikærter", "HUMMUS NATUREL"), ("kikærter", "FALAFEL"), ("kikærter", "KIKÆRTEMEL"),
    ("avocado", "GUACAMOLE"), ("hvidløg", "AIOLI"), ("hvidløg", "TZATZIKI"),
    ("agurk", "TZATZIKI"), ("agurk", "CORNICHONS"), ("basilikum", "PESTO ROSSO"),
    ("kaffe", "TIRAMISU"), ("kaffe", "ESPRESSO BØNNER"), ("tomater", "GAZPACHO"),
    ("chili", "SRIRACHA"), ("chili", "JALAPEÑOS"), ("chili", "HARISSA"),
    ("chokolade", "PAIN AU CHOCOLAT"), ("chokolade", "BROWNIE"), ("oliven", "TAPENADE"),
    ("aubergine", "BABAGANOUSH"), ("squash", "ZUCCHINI"), ("linser", "DAHL"),
    ("koriander", "CILANTRO"), ("peberfrugt", "AJVAR"), ("mandler", "FRANGIPANE"),
    ("hasselnødder", "NUTELLA"), ("majs", "POLENTA"), ("majs", "NACHOS"), ("ris", "SUSHI"),
    ("æbler", "CIDER"), ("svampe", "CHAMPIGNON"), ("tomat", "KETCHUP"),
]  # fmt: skip
# (own words, a dinner, its ingredients)
DINNERS = [
    ("kikærter", "Shakshuka med kikærter", "6 æg; 1 dåse kikærter; 1 dåse hakkede tomater"),
    ("kikærter", "Pitabrød med falafel", "8 pitabrød; 1 pakke falafel; 1 agurk"),
    ("hvidløg", "Moules frites", "1 kg muslinger; 1 bæger aioli; 1 pose pommes frites"),
    ("basilikum", "Pasta genovese", "500 g pasta; 1 glas pesto; 50 g parmesan"),
    ("kaffe", "Kaffe og kage", "1 tiramisu"),
    ("avocado", "Tacos", "8 tortillas; 1 bæger guacamole; 400 g hakket oksekød"),
    ("aubergine", "Græsk aftensmad", "1 portion moussaka; 1 salat"),
]
# What the words are not: no question for these.
FREE = [
    ("kikærter", "KIKS"), ("avocado", "AVOCADOOLIE"), ("hvidløg", "HVIDKÅL"),
    ("basilikum", "BASMATI RIS"),
    ("chili", "CHILLED VAND"), ("oliven", "OLIVENOLIE"), ("ris", "RISTET LØG"),
    ("majs", "MAJONÆSE"), ("linser", "LINSEBØF"),
]  # fmt: skip


def _marked(own: str, name: str) -> bool:
    line = {"name": name.lower(), "product": {"id": 1, "name": name}}
    safety.mark_line(line, {"allergies": [], "avoid": [], "allergies_other": own})
    return bool(line.get("unsafe"))


@pytest.mark.parametrize(("own", "name"), PRODUCTS)
def test_a_product_that_is_mostly_it(own: str, name: str) -> None:
    assert _marked(own, name)


@pytest.mark.parametrize(("own", "dish", "items"), DINNERS)
def test_a_dinner_with_it(own: str, dish: str, items: str) -> None:
    recipe = site_recipe(f"{dish} | 30 | {items}", 1)
    assert safety.recipe_conflicts(recipe, {"allergies": [], "avoid": [], "allergies_other": own})


@pytest.mark.parametrize(("own", "name"), FREE)
def test_what_it_is_not(own: str, name: str) -> None:
    if (own, name) == ("linser", "LINSEBØF"):
        assert _marked(own, name)  # it is lentils: the kind's start
        return
    assert not _marked(own, name)
