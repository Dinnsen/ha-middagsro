"""Juleaften and nytårsaften: the evening's own dishes are offered, never forced or made up."""

from __future__ import annotations

from datetime import date
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.middagsro import candidates as cd
from homeassistant.core import HomeAssistant

from .test_make import RECIPES, products, recipe  # noqa: F401 - their shop
from .test_mealplan import SETTINGS, FakeAI, _generate


@pytest.fixture
def storage_contents() -> dict[str, Any]:
    settings = {**SETTINGS, "allergies": [], "must_haves": [], "max_vegetarian": 3, "budget": 0}
    roast = recipe(8, "Flæskesteg med rødkål", "1500 g svinekam", "1 stk rødkål", total_minutes=150)
    return {"settings": settings, "recipes": [*(dict(r) for r in RECIPES), roast]}


async def _options(planner: Any, on: str) -> list[dict[str, Any]]:
    await _generate(planner, FakeAI({"days": [{"date": "2026-10-18", "id": "r1"}]}))
    plan = planner.store.latest_plan
    day = {**plan["days"][0], "date": on, "dish": "Kødsovs"}
    with patch.object(planner, "_async_ask_ai", AsyncMock(side_effect=RuntimeError("no AI"))):
        return await cd.async_swap_options(planner, plan, day)


async def test_juleaften_offers_its_roast(
    hass: HomeAssistant, init_integration: MockConfigEntry, ai_task: str
) -> None:
    """Tilføj middag on 24/12 offered frikadeller and soup; the family's flæskesteg (150 min,
    a weekday) never came. Now it comes first, marked, and the others stay to choose."""
    options = await _options(init_integration.runtime_data.planner, "2026-12-24")
    assert options[0]["dish"] == "Flæskesteg med rødkål"
    assert options[0]["feast"] == "Juleaften"
    assert len(options) > 1 and not any(o.get("feast") for o in options[1:])


async def test_a_plain_day_and_a_holiday_turned_off_get_no_roast(
    hass: HomeAssistant, init_integration: MockConfigEntry, ai_task: str
) -> None:
    """The roast is no suggestion on an ordinary thursday, nor when jul is turned off."""
    planner = init_integration.runtime_data.planner
    planner.store.settings["holidays"] = {"jul": {"on": False}}
    options = await _options(planner, "2026-12-24")
    assert not any(o.get("feast") for o in options)
    assert cd.feast_of(date(2026, 12, 17), {}) is None
    assert cd.feast_of(date(2026, 12, 31), {})[0] == "Nytårsaften"  # type: ignore[index]
