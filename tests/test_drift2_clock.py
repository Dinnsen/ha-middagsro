"""Round 2, drift2: the clock (new year, week 53, summer time)."""

from __future__ import annotations

from datetime import date

import pytest

from custom_components.middagsro.dish_words import search_words

SETTINGS = {"avoid": [], "avoid_other": "", "allergies": [], "allergies_other": "",
            "min_vegetarian": 0}  # fmt: skip


@pytest.mark.parametrize(
    ("last", "first", "heading"),
    [
        (date(2026, 12, 28), date(2027, 1, 4), "Torsk"),  # week 53 -> week 1
    ],
)
def test_c1_the_same_dish_looked_for_over_new_year(last: date, first: date, heading: str) -> None:
    """The dish looked for with a week's main offer turns with the ISO week number, which
    starts again at 1: over new year the family gets the same suggestion two weeks running."""
    one = search_words([heading], SETTINGS, last)[:2]
    two = search_words([heading], SETTINGS, first)[:2]
    assert one != two, one
