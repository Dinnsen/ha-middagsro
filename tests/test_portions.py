"""Larger portions change food quantities, never the family's identity."""

from __future__ import annotations

from datetime import date
from unittest.mock import AsyncMock, patch

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.middagsro import mealplan as mp
from custom_components.middagsro.dishes import household_portions
from custom_components.middagsro.recipes import clean_recipe
from custom_components.middagsro.storage import clean_settings

HOUSEHOLD = [{"role": "adult"}, {"role": "adult"}, {"role": "child", "age": 2}]


@pytest.mark.parametrize(
    "value,expected",
    [(100, 100), (125, 125), (150, 150), (200, 200), (130, 100), ("150", 150), ("bad", 100)],
)
def test_portion_setting(value: object, expected: int) -> None:
    assert clean_settings({"portion_percent": value})["portion_percent"] == expected


def test_household_and_leftovers() -> None:
    settings = clean_settings({"household": HOUSEHOLD, "portion_percent": 150})
    assert household_portions(settings) == 2.3
    assert mp.recipe_factor(settings, {"servings": 4}, {}) == pytest.approx(2.3 * 1.5 / 4)
    assert mp.recipe_factor(settings, {"servings": 4}, {"makes_leftovers": True}) == pytest.approx(
        2.3 * 1.5 * 2 / 4
    )


async def test_portions_scale_food_once_not_fixed_items(
    init_integration: MockConfigEntry, ai_task: str
) -> None:
    """One and a half portions: the dinner's items, once; never the weekly milk."""
    planner = init_integration.runtime_data.planner
    planner.store.settings = clean_settings(
        {
            "household": HOUSEHOLD,
            "portion_percent": 150,
            "must_haves": [{"name": "Mælk", "amount": 2}],
            "days": 1,
            "fixed_days": [],
        }
    )
    rice = {
        "name": "Risret med bønner",
        "servings": 4,
        "ingredients": [
            {"name": "ris", "amount": "200 g"},
            {"name": "hvide bønner", "amount": "2 dåser"},
            {"name": "æg", "amount": "2 stk"},
        ],
        "steps": [{"text": "Kog risene.", "minutes": 20}],
    }
    planner.store.recipes = [clean_recipe({**rice, "favorite": True})]
    with patch.object(planner, "_async_price_lines", AsyncMock()):
        plan = await planner.async_generate(date(2026, 10, 18))
    # 2.3 portions times 1.5 of a recipe for four: 0.8625 of everything.
    day = plan["days"][0]
    assert [i["amount"] for i in day["ingredients"]] == ["173 g", "2 dåser", "2 stk"]
    assert day["servings"] == 3
    amounts = {line["name"]: line["amount"] for line in plan["shopping"]}
    assert amounts == {"Mælk": 2, "Ris": 180, "Hvide bønner": 2, "Æg": 2}
    assert plan["portion_percent"] == 150
    assert planner.store.recipes[0]["ingredients"][0]["amount"] == "200 g"
    prompt = mp.build_recipe_prompt(
        settings=clean_settings({"portion_percent": 200}), day=day, plan=plan
    )
    assert "præcis 4 voksenportioner" in prompt and "150 %" not in prompt


def test_weekly_scaling_is_limited() -> None:
    """A misread serving count can't multiply a weekly plan's shopping (freezer plans
    scale on their own)."""
    big = clean_settings({"household": [{"role": "adult"}] * 12})
    assert mp.recipe_factor(big, {"servings": 2}, {}) == 4.0
    # "1 tærte" is not one serving: unknown, read as a normal recipe's four.
    assert mp.recipe_factor(big, {"servings": 1}, {}) == 3.0
    double = clean_settings({"household": [{"role": "adult"}] * 12, "portion_percent": 200})
    assert mp.recipe_factor(double, {"servings": 2}, {}) == 8.0
    assert mp.recipe_factor(double, {"servings": 4}, {}) == pytest.approx(6.0)
