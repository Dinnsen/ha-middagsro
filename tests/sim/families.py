"""The families: who they are, what they can't have, and what they ask for."""

from __future__ import annotations

from typing import Any

ADULT = {"role": "adult", "age": 40}


def _child(age: int) -> dict[str, Any]:
    return {"role": "child", "age": age}


FAMILIES: dict[str, dict[str, Any]] = {
    "two": {"household": [ADULT] * 2, "max_vegetarian": 2},
    "four": {
        "household": [ADULT] * 2 + [_child(9), _child(4)],
        "rules": ["Altid frisk broccoli til laks"],
        "egg_min": "organic",
        "note": "fisk tirsdag, brug gulerødderne",
    },
    "nuts and egg": {
        "household": [ADULT] * 2 + [_child(7)],
        "allergies": ["nuts", "peanuts", "egg"],
        "leftover_days": 1,
    },
    "milk": {"household": [ADULT, _child(6)], "allergies": ["milk"], "max_vegetarian": 2},
    "gluten": {"household": [ADULT] * 2, "allergies": ["gluten"], "leftover_days": 1},
    "no pork, big": {
        "household": [ADULT] * 4 + [_child(14)] * 2,
        "avoid": ["pork"],
        "portion_percent": 125,
        "max_vegetarian": 2,
    },
    "fish and shellfish": {
        "household": [ADULT] * 2 + [_child(11)],
        "allergies": ["fish", "shellfish"],
        "fixed_days": [
            {"weekday": 3, "kind": "rye", "text": "Rugbrødsdag"},
            {"weekday": 4, "kind": "veg", "text": "Vegetardag"},
        ],
        "min_vegetarian": 1,
        "max_vegetarian": 2,
    },
    "vegetarian": {
        "household": [ADULT] * 2,
        "avoid": ["meat", "fish", "shellfish"],
        "max_vegetarian": 7,
        "leftover_days": 2,
    },
}
