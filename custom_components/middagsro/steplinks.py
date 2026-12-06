"""Which ingredients each recipe step uses, so the panel can show the recipe as a table.

A step may have:
    uses   the numbers (from 0) of the ingredients the step works on,
    short  a short label for the table cell ("brun", "bag 200 °C").

Both are optional. Recipes without them are shown as a list, as before.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

MAX_SHORT = 80

# Asked for wherever the AI writes a recipe.
PROMPT_RULE = (
    "Til hvert trin: uses er numrene (fra 0, i ingredienslistens rækkefølge) på de "
    "ingredienser, trinnet arbejder med – også dem, der allerede er blandet i et tidligere "
    "trin. Et trin, der ikke rører ingredienserne (tænd ovnen, smør formen), har uses: []. "
    "short er trinnet så kort som muligt: et udsagnsord og det vigtigste tal "
    '(fx "hak", "brun 5 min", "bag 200 °C, 30 min"). short må aldrig udelade noget, man '
    'skal vide for at gøre trinnet (fx "rør med stegesky", ikke bare "rør"). '
    "Kokken kan have fedtede fingre og kan ikke trykke på skærmen for at se mere: short må "
    "ikke udelade en ingrediens, en mængde, en temperatur eller en teknik, trinnet kræver."
)


def index_map(kept: Sequence[bool]) -> list[int | None]:
    """For each raw ingredient: its number after cleaning, or None if it was dropped."""
    out: list[int | None] = []
    count = 0
    for keep in kept:
        out.append(count if keep else None)
        count += keep
    return out


def clean_uses(value: Any, index: Sequence[int | None]) -> list[int]:
    """The kept ingredients a step points at, once each, in ingredient order."""
    if not isinstance(value, list):
        return []
    found = {
        new
        for raw in value
        if isinstance(raw, int)
        and not isinstance(raw, bool)
        and 0 <= raw < len(index)
        and (new := index[raw]) is not None
    }
    return sorted(found)


def clean_short(value: Any) -> str:
    """One line, at most MAX_SHORT characters."""
    if not isinstance(value, str):
        return ""
    return " ".join(value.split())[:MAX_SHORT]


def link_fields(step: Any, index: Sequence[int | None]) -> dict[str, Any]:
    """The step's uses and short label, only when they have content."""
    if not isinstance(step, dict):
        return {}
    out: dict[str, Any] = {}
    if uses := clean_uses(step.get("uses"), index):
        out["uses"] = uses
    if short := clean_short(step.get("short")):
        out["short"] = short
    return out
