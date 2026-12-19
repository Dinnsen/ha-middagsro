"""Needless questions cut by safe means only (fix-mad2): what is sure is sure, the rest asks."""

from __future__ import annotations

import pytest

from custom_components.middagsro.mealplan import recipe_line
from custom_components.middagsro.recipe_lines import read_ingredients

from .shelf import matcher


async def _state(text: str) -> tuple[str, str]:
    line = recipe_line(read_ingredients([text])[0])
    assert line is not None
    await matcher()._async_match(line)
    return line["confidence"], (line.get("product") or {}).get("name", "")


@pytest.mark.parametrize(
    ("text", "product"),
    [
        ("1 kg små nye kartofler", "SMÅ KARTOFLER"),  # out of season, the small ones are new
        ("1 kg små faste kartofler til brune kartofler", "SMÅ KARTOFLER"),
        ("600 g hakket fisk (fiskefars)", "FINTHAKKET FISKEFARS"),  # the bracket says which
    ],
)
async def test_sure_now(text: str, product: str) -> None:
    assert await _state(text) == ("high", product)


@pytest.mark.parametrize(
    "text",
    [
        "1 kg melede kartofler",  # Samsø potatoes are not floury
        "300 g laks i sashimikvalitet",  # raw fish: the family decides
        "1 bundt thaibasilikum",
        "2 dl fløde 18%",  # 13 % is another cream
        "2 dl madlavningsfløde 9%",  # law 3: every percentage fits (dinners_3.tsv says so too)
        "1 dåse pizzatomater",  # pizza tomatoes are no plain chopped ones (dinners_3.tsv)
        "1 hel torsk på ca. 2,5 kg",
        "4 dl kalvefond",
    ],
)
async def test_still_asked(text: str) -> None:
    assert (await _state(text))[0] != "high"


def test_a_bracket_only_names_a_broad_word() -> None:
    """ "Kylling (gerne økologisk)" stays kylling; "ost (parmesan)" isn't read as a kind."""
    assert read_ingredients(["500 g kylling (gerne økologisk)"])[0]["name"].endswith("kylling")
    assert read_ingredients(["100 g kød (oksekød)"])[0]["name"] == "oksekød"
