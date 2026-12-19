"""r3mad: recipe lines on REMA's recorded shelf: the product and how many packages."""

from __future__ import annotations

import pytest

from custom_components.middagsro.mealplan import recipe_line
from custom_components.middagsro.recipe_lines import read_ingredients

from .shelf import matcher


async def _line(text: str) -> dict:
    line = recipe_line(read_ingredients([text])[0])
    assert line is not None
    await matcher()._async_match(line)
    return line


@pytest.mark.parametrize(
    ("text", "most"),
    [
        ("2 laurbærblade", 1),  # LAURBÆRBLADE 10 g: 20 bags (115 kr) were bought
        ("8 tarteletter", 1),  # TARTELETTER 225 g (about ten): 6 bags were bought
    ],
)
async def test_pieces_of_a_light_thing(text: str, most: int) -> None:
    """A thing counted in pieces, in a package sold by weight: not a package per guess."""
    line = await _line(text)
    assert line.get("product")
    assert line["packages"] <= most or line["confidence"] != "high", (
        line["packages"], line["product"]["name"], line["confidence"])  # fmt: skip


async def test_a_spice_is_not_a_sauce() -> None:
    """'2 spsk tikka masala krydderi' is a spice mix; TIKKA MASALA 350 g (Saucer & nem mad)
    is a jar of sauce. Not at "high"."""
    line = await _line("2 spsk tikka masala krydderi")
    product = line.get("product") or {}
    assert product.get("category") != "Saucer & nem mad" or line["confidence"] != "high"


@pytest.mark.parametrize("text", ["1 l mælk", "1 l sødmælk"])
async def test_a_litre_of_milk_is_a_litre_carton(text: str) -> None:
    """REMA sells milk by the litre (on the same search); not four 250 ml cartons or two
    half litres for more money."""
    line = await _line(text)
    assert line["packages"] == 1, (line["packages"], line["product"]["underline"], line["cost"])


async def test_grated_cheese_for_a_lasagne() -> None:
    """'200 g revet ost' (lasagne, tortillas): two 100 g bags of Italian hard cheese (31.90 kr)
    were chosen at "high" over revet mozzarella 200 g (14.36 kr) on the same search."""
    line = await _line("200 g revet ost")
    product = line.get("product") or {}
    assert product.get("name") != "REVET HÅRD OST" or line["confidence"] != "high", (
        line["packages"], line["cost"])  # fmt: skip


async def test_portions_of_noodles() -> None:
    """'4 portioner ramennudler' for four: about 400 g, not four 250 g bags (1 kg)."""
    line = await _line("4 portioner ramennudler")
    assert line["packages"] <= 2, (line["packages"], line["product"]["underline"], line["unit"])
