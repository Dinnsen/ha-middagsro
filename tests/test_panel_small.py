"""Three small things on the panel's screens (3.3.0b2)."""

from __future__ import annotations

from pathlib import Path
import re

from .test_panel_words import run

PANEL = Path(__file__).parents[1] / "custom_components/middagsro/frontend/middagsro-panel.js"


def test_an_allergen_is_not_said_twice() -> None:
    """ "har æg i", not "har æg (æg) i"; what else holds it is still named."""
    cases = [
        {"what": "æg", "items": ["æg"]},
        {"what": "æg", "items": ["Æg ", "mayonnaise"]},
        {"what": "nødder", "items": ["peanutbutter", "peanutbutter"]},
        {"what": "mælk", "items": []},
        {"what": "gluten"},
    ]
    assert run(f"{cases}.map(foodSaid)".replace("'", '"')) == [
        "æg", "æg (mayonnaise)", "nødder (peanutbutter)", "mælk", "gluten",
    ]  # fmt: skip


def test_no_question_mark_for_a_product_without_a_picture() -> None:
    """A product the shop has no picture of is drawn as its kind, never as "?"."""
    text = PANEL.read_text(encoding="utf-8")
    assert '<span class="noimg">?</span>' not in text
    assert "function noImg(" in text


def test_the_plan_title_names_the_week_shown() -> None:
    """The plan page's title and its week buttons use the same chosen week."""
    text = PANEL.read_text(encoding="utf-8")
    title = re.search(r"plan: \(\) => \{.*?\n      \},", text, re.DOTALL)
    assert title and "_v3ShownWeek(plan)" in title[0]
    view = re.search(r"  _planView\(\) \{.*?\n  \},", text, re.DOTALL)
    assert view and "_v3ShownWeek(plan)" in view[0]
