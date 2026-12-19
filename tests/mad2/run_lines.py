"""Run recipe lines through the matcher on the offline REMA shelf.

python -m tests.mad2.run_lines [file]  (default tests/mad2/lines.txt; "# Dinner" lines group).
"""

from __future__ import annotations

import asyncio
import json
import pathlib
import sys
from typing import Any

from custom_components.middagsro.linking import is_bought
from custom_components.middagsro.matching import needs_review
from custom_components.middagsro.mealplan import recipe_line
from custom_components.middagsro.recipe_lines import read_ingredients
from custom_components.middagsro.storage import DEFAULT_SETTINGS
from custom_components.middagsro.words import pantry_words
from tests.shelf import matcher


async def run(rows: list[str]) -> list[dict[str, Any]]:
    """Each line's state: pantry, none, or the matcher's confidence and product."""
    planner = matcher()
    pantry = pantry_words(DEFAULT_SETTINGS["pantry"])
    out: list[dict[str, Any]] = []
    dinner = ""
    for row in rows:
        if row.startswith("# ") and not row.startswith(("# mad2", "# Judged", "# fix-mad2")):
            dinner = row[2:]
            continue
        if not row or row.startswith("#"):
            continue
        text, _tab, label = row.partition("\t")
        for item in read_ingredients([text]):
            rec: dict[str, Any] = {
                "dinner": dinner,
                "label": label,
                "text": text,
                "name": item.get("name"),
                "amount": item.get("amount"),
            }
            out.append(rec)
            if not is_bought(item, pantry):
                rec["state"] = "pantry"
                continue
            line = recipe_line(item)
            if line is None:
                rec["state"] = "none"
                continue
            await planner._async_match(line)
            product = line.get("product") or {}
            rec.update(
                state=line["confidence"],
                review=bool(product and needs_review(line)),
                product=f"{product.get('name', '')} / {product.get('underline', '')}"
                if product
                else "",
                packages=line.get("packages"),
                why=line.get("why") or line.get("note"),
            )
    return out


def main() -> None:
    """Print the lines' states as JSON."""
    path = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else "tests/mad2/lines.txt")
    rows = path.read_text(encoding="utf-8").splitlines()
    json.dump(asyncio.run(run(rows)), sys.stdout, ensure_ascii=False, indent=0)


if __name__ == "__main__":
    main()
