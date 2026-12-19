"""Feast days are dates; a sentence about one day is about that day (fix-mad2)."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

import pytest

from custom_components.middagsro.make import told
from custom_components.middagsro.week import Dish
from custom_components.middagsro.wishes import at_table, is_food, read_note

XMAS = [date(2026, 12, 20) + timedelta(days=n) for n in range(7)]
EARLY = [date(2026, 12, 6) + timedelta(days=n) for n in range(7)]


@pytest.mark.parametrize(
    ("note", "day"),
    [
        ("Lillejuleaften er vi 6", date(2026, 12, 23)),
        ("Juleaften er vi 6", date(2026, 12, 24)),
        ("1. juledag er vi 6", date(2026, 12, 25)),
        ("Juledag er vi 6", date(2026, 12, 25)),
        ("2. juledag er vi 6", date(2026, 12, 26)),
        ("Anden juledag er vi 6", date(2026, 12, 26)),
    ],
)
def test_a_feast_is_its_date(note: str, day: date) -> None:
    assert at_table(read_note(note, XMAS), XMAS, 2) == {day: 6}


def test_a_feast_in_another_week_is_no_guest_this_week() -> None:
    """In the week of 6/12, "Juleaften er vi 8, and" is about a day that isn't on the plan:
    nobody extra eats, and the duck isn't wanted this week."""
    wants = read_note("Juleaften er vi 8, and og flæskesteg", EARLY)
    assert at_table(wants, EARLY, 2) == {}
    assert {w.kind for w in wants} == {"off"}


def test_the_food_of_a_feast_sentence_is_for_the_feast() -> None:
    wants = read_note("Juleaften er vi 8, and og flæskesteg", XMAS)
    assert {w.day for w in wants if w.kind == "dish"} == {date(2026, 12, 24)}


def test_food_named_on_its_own_stays_free() -> None:
    """ "Lørdag pizza, og vi vil gerne have fisk": the fish is any day."""
    wants = read_note("Lørdag pizza, og vi vil gerne have fisk", XMAS)
    fish = next(w for w in wants if w.words == ("fisk",))
    assert fish.day is None


def test_a_week_wide_number_still_counts_every_day() -> None:
    assert len(at_table(read_note("Vi er 5 hele ugen", XMAS), XMAS, 2)) == 7


def test_time_in_words() -> None:
    wants = read_note("Højst et kvarter mandag", XMAS)
    assert [(w.kind, w.number, w.day) for w in wants] == [("quick", 15, date(2026, 12, 21))]
    assert wants[0].text == "Højst et kvarter mandag"  # as they wrote it


def test_one_white_fish_is_not_another() -> None:
    assert is_food("sej", "sejfilet")
    assert not is_food("kuller", "rødspættefilet")


def _plan(days: list[date], cooked: dict[date, str]) -> dict[str, Any]:
    return {
        "days": [
            {"date": d.isoformat(), "dish": cooked.get(d), "people": 2 if d in cooked else None}
            for d in days
        ]
    }


def test_guests_on_a_day_without_dinner_are_said_not_counted() -> None:
    wants = read_note("Juleaften er vi 8", XMAS)
    lines = told(wants, {}, _plan(XMAS, {}), by_ai=False)
    assert any("ingen aftensmad" in line["requirement"] and not line["ok"] for line in lines)


def test_a_wish_against_the_familys_own_rule_says_so() -> None:
    """Vegetarians who wish for salmon are told why, not that no recipe was found."""
    soup = Dish("1", "Tomatsuppe", {"ingredients": [{"name": "tomater"}]})
    day = XMAS[1]
    wants = read_note("Gerne noget med laks", XMAS)
    lines = told(
        wants,
        {day: soup},
        _plan(XMAS, {day: "Tomatsuppe"}),
        by_ai=False,
        settings={"allergies": [], "avoid": ["meat", "fish", "shellfish"]},
    )
    assert any("ikke spiser" in line["requirement"] for line in lines), lines
