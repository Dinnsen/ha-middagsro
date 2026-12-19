"""r3mad: the family's own words ("allergisk over for kikærter") and food whose name doesn't
say it: a dish and a product that are mostly that food."""

from __future__ import annotations

import pytest

from custom_components.middagsro import safety

from .sim.recipes import site_recipe

CASES = [
    ("kikærter", "HUMMUS"),
    ("kikærter", "FALAFEL"),
    ("avocado", "GUACAMOLE"),
    ("hvidløg", "AIOLI"),
    ("agurk", "TZATZIKI"),
    ("basilikum", "PESTO GENOVESE"),
    ("kaffe", "TIRAMISU"),
]


@pytest.mark.parametrize(("own", "product"), CASES)
def test_a_product_that_is_mostly_it(own: str, product: str) -> None:
    """Lidl, Netto, Bilka have no ingredient texts: the name is all there is."""
    line = {"name": product.lower(), "product": {"id": 1, "name": product}}
    safety.mark_line(
        line, {"allergies": [], "avoid": [], "allergies_other": f"Ida tåler ikke {own}"}
    )
    assert line.get("unsafe"), line


def test_a_dinner_of_it_is_asked_about() -> None:
    """'Falafel med hummus og pita' for a child allergic to chickpeas: not planned silently."""
    recipe = site_recipe(
        "Falafel med hummus og pita | 30 | 1 pakke falafel; 1 bæger hummus; 8 pitabrød; 1 rødkål", 1
    )
    found = safety.recipe_conflicts(
        recipe, {"allergies": [], "avoid": [], "allergies_other": "kikærter"}
    )
    assert found
