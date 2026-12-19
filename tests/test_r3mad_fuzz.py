"""A recipe's amount as a site may write it: never an error, never a cart of packages, and
what can't be read is said ("kan ikke læses")."""

from __future__ import annotations

import math
import random

from custom_components.middagsro.amounts import MAX_PACKAGES, packages_of, parse_amount
from custom_components.middagsro.gate import settle
from custom_components.middagsro.mealplan import recipe_line
from custom_components.middagsro.recipe_lines import read_ingredients

PIECES = [
    *"0123456789", "/", "1/0", "0/0", " ", ",", ".", "½", "¼", "¾", "⅓", "-", "x", "e", "^",
    "nan", "inf", "dl", "g", "kg", "l", "ml", "spsk", "tsk", "stk", "ca.", "cirka", "1.000.000",
    "99999999999999999999999999999", "portioner", "dåse", "bdt", "knsp", "(", ")", "–", "—", "\t",
]  # fmt: skip
THINGS = ["mælk", "hvedemel", "laurbærblade", "tarteletter", "smør", "ramennudler", "løg", ""]


def _random(rng: random.Random) -> str:
    return "".join(rng.choice(PIECES) for _ in range(rng.randint(1, 8)))


def test_ten_thousand_amounts() -> None:
    rng = random.Random("r3mad-fuzz")
    for _ in range(10_000):
        text = _random(rng)
        parsed = parse_amount(text)
        if parsed is not None:
            assert math.isfinite(parsed[0]) and 0 < parsed[0] <= 50_000, (text, parsed)
        item = {"name": rng.choice(THINGS) or "mel", "amount": text}
        line = recipe_line(item, rng.choice([0.5, 1.0, 2.0, 3.5]))
        if line is None:
            continue
        assert math.isfinite(float(line["amount"])), (text, line)
        count, _sure = packages_of({"g": float(line["amount"])}, "500 GR.", line["name"])
        assert 1 <= count <= MAX_PACKAGES, (text, count)


def test_two_thousand_lines_as_written() -> None:
    """Whole lines, read as a site's page is read."""
    rng = random.Random("r3mad-lines")
    for _ in range(2_000):
        text = f"{_random(rng)} {rng.choice(THINGS)}"
        for item in read_ingredients([text]):
            recipe_line(item)


def test_what_cant_be_read_is_said() -> None:
    line = recipe_line(read_ingredients(["1/0 dl mælk"])[0])
    assert line is not None and line["amount_unread"]
    line["product"] = {"id": 1, "name": "LETMÆLK", "underline": "1 LTR."}
    settle(line)
    assert line["confidence"] == "medium"
    assert "kan ikke læses" in line["note"]
