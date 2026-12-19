"""r5mad S3: dinners judged by name, steps and tip (safety._mark_days, as store.mark runs it
on every save). Cases written before the first run (tests/r5mad/dinners.txt, hashed in
/home/claude/bp/r5mad-hashes.txt); steps.txt is the follow-up probe of what steps name."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from custom_components.middagsro import safety

HERE = Path(__file__).parent / "r5mad"
DATE = "2026-12-20"


def _cases(name: str) -> list[tuple[str, ...]]:
    rows = (HERE / name).read_text("utf-8").splitlines()
    return [tuple((r.split("|") + [""])[:7]) for r in rows if r and not r.startswith("#")]


def _day(rule: str, dish: str, steps: str, tip: str, ings: str, own: str) -> Any:
    settings = {"allergies": [rule] if rule else [], "avoid": [], "allergies_other": own}
    plan = {
        "shopping": [],
        "days": [{"date": DATE, "dish": dish, "tip": tip,
                  "steps": [{"text": t} for t in steps.split(";") if t],
                  "ingredients": [{"name": n} for n in ings.split(";") if n]}],
    }  # fmt: skip
    safety.mark_plan(plan, settings, today="2026-12-01")
    return plan["days"][0].get("unsafe")


@pytest.mark.parametrize(("rule", "want", "dish", "steps", "tip", "ings", "own"), _cases("dinners.txt"))
def test_r5mad_dinner(rule: str, want: str, dish: str, steps: str, tip: str, ings: str, own: str) -> None:
    """has: the family must see "passer ikke" on the day; free: no needless question."""
    assert bool(_day(rule, dish, steps, tip, ings, own)) == (want == "has")


@pytest.mark.parametrize(("rule", "want", "dish", "steps", "tip", "ings", "own"), _cases("steps.txt"))
def test_r5mad_steps_name_a_food_made_of_it(
    rule: str, want: str, dish: str, steps: str, tip: str, ings: str, own: str
) -> None:
    """Steps read "for the food itself only" (judge(own=True)) miss what a step adds that
    is made of the allergen: "Server med aioli" (egg), "Smag til med østerssauce"
    (molluscs), "Steg i en klat smør" (milk; "smør" is in _DOING)."""
    assert bool(_day(rule, dish, steps, tip, ings, own)) == (want == "has")


def _plan(ing: str, product: dict[str, Any], steps: list[str]) -> dict[str, Any]:
    return {
        "shopping": [{"id": "l1", "name": ing, "for": [[DATE, 0]], "product": product,
                      "packages": 1}],
        "days": [{"date": DATE, "dish": "Pasta med kylling", "tip": "",
                  "steps": [{"text": t} for t in steps],
                  "ingredients": [{"name": ing}, {"name": "pasta"}, {"name": "kylling"}]}],
    }  # fmt: skip


def test_a_free_product_for_one_ingredient_hides_the_allergen_in_the_steps() -> None:
    """Milk allergy. The cream is bought as an oat cream (REMA's text: no milk), and the
    steps say "drys med revet parmesan" (parmesan is not among the ingredients). The day
    is not marked: _mark_days drops every dish-level find whose *reason* an ingredient's
    name gives (``named``, safety.py:887-897) - "fløde" gives "mælkeallergi", so the
    parmesan in the steps is never told. Fix: drop only the find for that ingredient's
    own word, not the whole reason."""
    settings = {"allergies": ["milk"], "avoid": []}
    oat = {"id": 5, "name": "HAVREFLØDE 15%"}
    plan = _plan("madlavningsfløde", oat, ["Vend pastaen med fløden",
                                           "Drys med revet parmesan og server"])
    safety.mark_plan(plan, settings, declared={"5": "Vand, havre 10%, rapsolie, salt."},
                     today="2026-12-01")  # fmt: skip
    assert not plan["shopping"][0].get("unsafe")  # the oat cream itself is fine
    assert plan["days"][0].get("unsafe"), plan["days"][0]


def test_guard_without_the_cream_the_parmesan_in_the_steps_is_told() -> None:
    """Guard (passes): the same steps without the cream ingredient mark the day."""
    settings = {"allergies": ["milk"], "avoid": []}
    plan = _plan("kyllingebryst", {"id": 6, "name": "KYLLINGEBRYST"},
                 ["Drys med revet parmesan og server"])  # fmt: skip
    safety.mark_plan(plan, settings, declared={"6": "Kylling 100%."}, today="2026-12-01")
    assert plan["days"][0].get("unsafe")
