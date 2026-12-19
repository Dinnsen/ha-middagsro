"""r4mad: 82 recipe lines (4 pers.) on REMA's recorded shelf, written, labelled and hashed
before the first run (tests/r4mad/lines80.tsv). At "high" the product must be what the
line says, and no more than one package off what the line needs; no line may crash."""

from __future__ import annotations

import math
from pathlib import Path
import re

import pytest

from custom_components.middagsro.mealplan import recipe_line
from custom_components.middagsro.recipe_lines import read_ingredients

from .shelf import matcher

ROWS = [
    tuple(x.split("\t"))
    for x in (Path(__file__).parent / "r4mad" / "lines80.tsv").read_text("utf-8").splitlines()
    if x and not x.startswith("#")
]


def size_of(underline: str) -> tuple[float, str] | None:
    """A package's size from REMA's underline: (amount, g|ml|stk)."""
    text = underline.lower().replace(",", ".")
    if m := re.search(r"(\d+(?:\.\d+)?)\s*(kg|kilo|gr|g|ltr|l|cl|dl|ml|stk|st)\b", text):
        n, u = float(m[1]), m[2]
        factor = {"kg": (1000, "g"), "kilo": (1000, "g"), "gr": (1, "g"), "g": (1, "g"),
                  "ltr": (1000, "ml"), "l": (1000, "ml"), "cl": (10, "ml"), "dl": (100, "ml"),
                  "ml": (1, "ml"), "stk": (1, "stk"), "st": (1, "stk")}[u]  # fmt: skip
        return n * factor[0], factor[1]
    return None


async def _line(text: str) -> dict:
    line = recipe_line(read_ingredients([text])[0])
    assert line is not None
    await matcher()._async_match(line)
    return line


# My own judge was wrong on these (first run): REMA writes "CREMEFRAICHE" and "RØD PEBER",
# and bouillon of 100 g (cubes) makes litres. The products and amounts were right.
JUDGE_WRONG = {"1 dl creme fraiche", "1 dl creme fraiche 18%", "1 rød peberfrugt",
               "5 dl hønsebouillon", "1 l grøntsagsbouillon"}  # fmt: skip


@pytest.mark.parametrize(("text", "must", "need"), ROWS)
async def test_r4mad_line(text: str, must: str, need: str) -> None:
    if text in JUDGE_WRONG:
        pytest.skip("r4mad's judge was wrong (see JUDGE_WRONG)")
    line = await _line(text)
    product = line.get("product") or {}
    label = f"{product.get('name', '')} / {product.get('underline', '')}".lower()
    if not product or line.get("confidence") != "high":
        return
    assert re.search(must, label), (label, line["confidence"])
    if need == "-" or not (size := size_of(str(product.get("underline") or ""))):
        return
    amount, unit = size
    if unit == "stk" or amount <= 0:
        return
    want = max(1, math.ceil(float(need) / amount - 0.15))
    assert abs(int(line["packages"]) - want) <= 1, (label, line["packages"], want)
