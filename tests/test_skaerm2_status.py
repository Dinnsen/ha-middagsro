"""One "Skift" must never leave the plan "being made"; AI errors are said in Danish."""

from __future__ import annotations

import asyncio
import contextlib
from datetime import date
from unittest.mock import AsyncMock, patch

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.middagsro import candidates as cd
from custom_components.middagsro.errors import _failed
from custom_components.middagsro.websocket import _async_danish
from homeassistant.core import HomeAssistant

from .test_make import products, storage_contents  # noqa: F401 - their week
from .test_mealplan import FakeAI, _generate


async def test_skift_does_not_leave_the_plan_generating(
    hass: HomeAssistant, init_integration: MockConfigEntry, ai_task: str
) -> None:
    """A family with a recipe site in the plan taps "Skift" on a day: afterwards the panel
    must not say "Finder opskrifter på jeres madsider …" and lock "Lav ny madplan" as "Laves …"."""
    planner = init_integration.runtime_data.planner
    await _generate(planner, FakeAI({"days": [{"date": "2026-10-18", "id": "r1"}]}))
    plan = planner.store.latest_plan
    assert plan is not None
    assert planner.status["state"] != "generating"
    settings = planner.store.settings
    settings.update(recipe_sites=["valdemarsro"], recipe_sites_in_plan=True)
    ask = AsyncMock(return_value={"options": []})
    with (
        patch.object(planner, "_async_ask_ai", ask),
        patch(
            "custom_components.middagsro.mealplan.async_site_recipes", AsyncMock(return_value=[])
        ),
    ):
        await cd.async_swap_options(planner, plan, plan["days"][0])
    assert not planner.generating
    assert planner.status["state"] != "generating", planner.status


async def test_ai_busy_on_an_own_dish_is_said_in_danish(
    hass: HomeAssistant, init_integration: MockConfigEntry, ai_task: str
) -> None:
    """ "Skriv selv en ret" while the AI is busy: the red line said
    "Retten kunne ikke skiftes: The AI at Assistent is too busy right now. Try again in a moment"."""
    planner = init_integration.runtime_data.planner
    await hass.config.async_update(language="da")
    day = {"date": "2026-10-18", "dish": "Mormors frikadeller", "type": "normal"}
    busy = AsyncMock(side_effect=_failed("ai_busy", provider="Assistent"))
    with patch.object(planner, "_async_ask_ai", busy):
        assert await planner._async_write_recipe(day, {"days": [day]}) is None
    shown = await _async_danish(hass, _failed("swap_failed", error=day["recipe_error"]))
    assert "too busy" not in shown, shown


@pytest.mark.parametrize("trouble", [RuntimeError("down"), asyncio.CancelledError()])
async def test_a_swap_that_fails_on_the_sites_leaves_the_status(
    hass: HomeAssistant, init_integration: MockConfigEntry, ai_task: str, trouble: BaseException
) -> None:
    """Skift with a recipe site that breaks (or is cancelled) mid-read: the status the
    panel shows is what it was before the tap, never "being made"."""
    planner = init_integration.runtime_data.planner
    await _generate(planner, FakeAI({"days": [{"date": "2026-10-18", "id": "r1"}]}))
    plan = planner.store.latest_plan
    assert plan is not None
    before = dict(planner.status)
    planner.store.settings.update(recipe_sites=["valdemarsro"], recipe_sites_in_plan=True)
    with (
        patch.object(planner, "_async_ask_ai", AsyncMock(return_value={"options": []})),
        patch(
            "custom_components.middagsro.mealplan.async_site_recipes",
            AsyncMock(side_effect=trouble),
        ),
        contextlib.suppress(BaseException),
    ):
        await cd.async_swap_options(planner, plan, plan["days"][0])
    assert planner.status == before


async def test_a_plan_cancelled_mid_way_is_not_being_made(
    hass: HomeAssistant, init_integration: MockConfigEntry, ai_task: str
) -> None:
    """Home Assistant stops the plan task at any await: the panel must not keep saying
    "Laves …" (the marker stays, so the next start says it was interrupted)."""
    planner = init_integration.runtime_data.planner
    gate = asyncio.Event()

    async def hang(*_a: object, **_k: object) -> None:
        await gate.wait()

    with patch.object(planner, "async_generate", hang):
        planner.async_start_generation(date(2026, 10, 18))
        await asyncio.sleep(0)
        assert planner.status["state"] == "generating"
        planner.async_cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await planner._task
    assert planner.status["state"] != "generating"
    assert not planner.generating
