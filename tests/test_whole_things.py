"""Whole animals and fish, vanilla pods, and what a dinner gives itself (fix-mad2)."""

from __future__ import annotations

from typing import Any

import pytest

from custom_components.middagsro.amounts import packages_of, whole
from custom_components.middagsro.mealplan import recipe_line
from custom_components.middagsro.recipe_lines import read_ingredients

from .shelf import matcher


async def _line(text: str) -> dict[str, Any]:
    line = recipe_line(read_ingredients([text])[0])
    assert line is not None
    await matcher()._async_match(line)
    return line


@pytest.mark.parametrize(
    ("text", "packages"),
    [
        ("2 hele kyllinger à 1,5 kg", 2),
        ("2 vaniljestænger", 1),
        ("600 g andebryst", 4),  # parts are bought by weight
        ("800 g torsk", 4),  # fillets too
    ],
)
async def test_counted_as_they_are_sold(text: str, packages: int) -> None:
    line = await _line(text)
    assert line["packages"] == packages, line


def test_whole() -> None:
    assert whole("and")
    assert whole("hel kylling")
    assert whole("kylling", "HEL KYLLING 1350 GR.")
    assert not whole("andebryst")
    assert not whole("kyllingebryst")
    assert not whole("torskefilet")


def test_a_whole_bird_much_too_small_is_two() -> None:
    """3 kg of duck from 1.4 kg ducks is two ducks: only a little lighter is one."""
    assert packages_of({"g": 3000}, "1400 GR.", "and")[0] == 2
    assert packages_of({"g": 3000}, "2400 GR.", "and")[0] == 1
    assert packages_of({"g": 3000}, "2400 GR.", "andebryst")[0] == 2


@pytest.mark.parametrize(
    "text",
    [
        "sky fra stegen",
        "2 dl fond fra stegen",
        "andefedt fra anden",
        "1 dl pastavand",
        "kogevand fra kartoflerne",
    ],
)
def test_what_the_dinner_gives_itself_is_not_bought(text: str) -> None:
    assert recipe_line(read_ingredients([text])[0]) is None
