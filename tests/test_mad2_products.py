"""mad2, round 2: fresh recipe lines (tests/mad2/lines.txt) that became "high" and are
clearly wrong, on the recorded REMA shelf. Each fails on c02532b."""

from __future__ import annotations

from typing import Any

from custom_components.middagsro.mealplan import recipe_line
from custom_components.middagsro.recipe_lines import read_ingredients

from .shelf import matcher


async def _line(text: str) -> dict[str, Any]:
    line = recipe_line(read_ingredients([text])[0])
    assert line is not None
    await matcher()._async_match(line)
    return line


async def test_one_vanilla_pod_is_not_twenty_packs() -> None:
    """Risalamande, 24/12: "1 stang vanilje" -> VANILJESTÆNGER 5 GR x 20, sure."""
    line = await _line("1 stang vanilje")
    assert not (line["confidence"] == "high" and (line.get("packages") or 1) > 1), line


async def test_one_duck_is_one_duck() -> None:
    """Juleaften: "1 and på ca. 3 kg" -> HEL AND 2400 GR x 2, sure: two ducks."""
    line = await _line("1 and på ca. 3 kg")
    assert line.get("packages") == 1 or line["confidence"] != "high", line


async def test_one_chicken_is_one_chicken() -> None:
    """ "1 hel kylling på 1,6 kg" -> HEL KYLLING 1350 GR x 2, sure: two chickens."""
    line = await _line("1 hel kylling på 1,6 kg")
    assert line.get("packages") == 1 or line["confidence"] != "high", line


async def test_a_whole_cod_is_not_twelve_packs_of_fillets() -> None:
    """Nytårstorsk, 31/12: "1 hel torsk på ca. 2,5 kg" -> TORSKEFILETER 225 GR x 12, sure:
    a whole fish (to boil with head and bones) is not 2.7 kg of fillet."""
    line = await _line("1 hel torsk på ca. 2,5 kg")
    name = (line.get("product") or {}).get("name", "")
    assert not (line["confidence"] == "high" and "FILET" in name), (name, line.get("packages"))


async def test_the_ducks_own_juices_are_not_bought_as_vegetable_stock() -> None:
    """ "3 dl fond fra anden" (what the duck gives in the oven) -> GRØNTSAGSBOUILLON, sure.
    fix-mad2: it is not bought at all, like "sky fra stegen"."""
    assert recipe_line(read_ingredients(["3 dl fond fra anden"])[0]) is None
    line = await _line("3 dl andefond")
    name = (line.get("product") or {}).get("name", "")
    assert not (line["confidence"] == "high" and "GRØNTSAG" in name), name
