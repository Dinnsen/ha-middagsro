"""mad2, round 2: wishes about how many eat, read onto every day of the week.

A 2-person household writes one feast day's guests, and the plan buys for that many all
week (seen in whole December plans: 2 kg pasta and 1.6 kg mince for a weekday). Fails on c02532b.
"""

from __future__ import annotations

from datetime import date, timedelta

import pytest

from custom_components.middagsro.wishes import at_table, is_food, read_note

XMAS = [date(2026, 12, 20) + timedelta(days=n) for n in range(7)]  # sunday 20 - saturday 26
NEWYEAR = [date(2026, 12, 27) + timedelta(days=n) for n in range(7)]  # sunday 27 - saturday 2


@pytest.mark.parametrize(
    ("note", "days", "only"),
    [
        ("Juleaften er vi 8, and og flæskesteg", XMAS, date(2026, 12, 24)),
        ("Nytårsaften er vi 6 og vil have torsk", NEWYEAR, date(2026, 12, 31)),
        ("Mormor fylder 80 lørdag, vi bliver 10", XMAS, date(2026, 12, 26)),
    ],
)
def test_guests_of_one_day_are_not_at_every_dinner(note: str, days: list[date], only: date) -> None:
    eat = at_table(read_note(note, days), days, 2)
    assert set(eat) <= {only}, {str(k): v for k, v in eat.items()}


def test_saithe_is_not_plaice() -> None:
    """ "Gerne torsk eller sej" is ticked off by Stjerneskud (rødspætte): a false ✓."""
    assert not is_food("sej", "rødspættefileter")


@pytest.mark.parametrize(
    ("note", "kind"),
    [
        (
            "Fredag er det tacofredag",
            "dish",
        ),  # only passed on as a remark; Friday got laksefrikadeller
        ("Ingen dag over en halv time på hverdage", "quick"),  # remark; 35-40 min weekdays
    ],
)
def test_plain_wishes_are_read(note: str, kind: str) -> None:
    wants = read_note(note, XMAS)
    assert any(w.kind == kind for w in wants), wants
