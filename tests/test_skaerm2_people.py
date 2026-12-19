"""More people at the table count from the recipe, not from amounts already rounded."""

from __future__ import annotations

from unittest.mock import MagicMock

from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.middagsro import candidates as cd, planedit as pe
from custom_components.middagsro.mealplan import recipe_factor
from custom_components.middagsro.recipes import recipe_to_day
from homeassistant.core import HomeAssistant

from .conftest import make_plan
from .test_make import products, storage_contents  # noqa: F401 - their week
from .test_mealplan import FakeAI, _generate
from .test_week45 import _search

RECIPE = {
    "servings": 4,
    "ingredients": [
        {"name": "æg", "amount": "2 stk"},
        {"name": "rødspætte", "amount": "4 stk"},
        {"name": "løg", "amount": "1 stk"},
    ],
    "steps": [{"text": "Steg.", "minutes": 20}],
}


def _amounts(day: dict) -> list[str]:
    return [i["amount"] for i in day["ingredients"]]


async def test_eight_at_the_table_from_the_recipe(
    hass: HomeAssistant, init_integration: MockConfigEntry, mock_client: MagicMock
) -> None:
    """Two adults and an 8-year-old; eight at the table on saturday. The recipe (for 4)
    needs 4 eggs, 8 fillets, 2 onions for them; the screen and the list must not say 6, 9, 3."""
    mock_client.async_search_products.side_effect = _search
    planner, store = init_integration.runtime_data.planner, init_integration.runtime_data.store
    store.settings["household"] = [
        {"role": "adult", "age": 40},
        {"role": "adult", "age": 40},
        {"role": "child", "age": 8},
    ]
    plan = make_plan("w", start="2026-11-01")
    day = {
        "date": "2026-11-01", "weekday": "søndag", "dish": "Fisk", "type": "normal",
        "uses_leftovers_from": None, "makes_leftovers": False, "tip": "", "uses": [],
        "recipe_id": "r1",
    }  # fmt: skip
    recipe_to_day(RECIPE, day, recipe_factor(store.settings, RECIPE, day))
    plan["days"] = [day]
    plan["shopping"], plan["check_home"] = [], []
    await store.async_add_plan(plan)
    await pe.async_sync_plan(planner, "w")

    plan = await pe.async_set_people(planner, "w", "2026-11-01", 8)
    saturday = plan["days"][0]
    truth: dict = {"people": saturday["people"], "makes_leftovers": False}
    want: dict = {}
    recipe_to_day(RECIPE, want, recipe_factor(store.settings, RECIPE, truth))
    assert _amounts(saturday) == _amounts(want)


async def test_a_swapped_dish_does_not_keep_the_old_words(
    hass: HomeAssistant, init_integration: MockConfigEntry, mock_client: MagicMock
) -> None:
    """Fish with "æg til pensling" swapped for karbonader with "æg": the list must not say
    "Æg til pensling" for a dinner that brushes nothing."""
    mock_client.async_search_products.side_effect = _search
    planner, store = init_integration.runtime_data.planner, init_integration.runtime_data.store
    plan = make_plan("w", start="2026-11-01")
    day = {
        "date": "2026-11-01", "weekday": "søndag", "dish": "Fisk", "type": "normal",
        "uses_leftovers_from": None, "makes_leftovers": False, "tip": "", "uses": [],
        "recipe_id": None, "servings": 4, "steps": [],
        "ingredients": [{"name": "æg til pensling", "amount": "2 stk"}],
    }  # fmt: skip
    plan["days"] = [day]
    plan["shopping"], plan["check_home"] = [], []
    await store.async_add_plan(plan)
    await pe.async_sync_plan(planner, "w")
    assert [line["name"] for line in store.get_plan("w")["shopping"]] == ["Æg til pensling"]
    stored = store.get_plan("w")
    stored["days"][0].update(dish="Karbonader", ingredients=[{"name": "æg", "amount": "1 stk"}])
    plan = await pe.async_sync_plan(planner, "w")
    assert [line["name"] for line in plan["shopping"]] == ["Æg"]


async def test_a_swap_price_is_said_as_about_when_items_are_shared(
    hass: HomeAssistant, init_integration: MockConfigEntry, ai_task: str
) -> None:
    """The dinner's items are on lines other dinners use too: the step can't be told to the
    krone (whole packages), so the option says "cirka"."""
    planner = init_integration.runtime_data.planner
    await _generate(planner, FakeAI({"days": [{"date": "2026-10-18", "id": "r1"}]}))
    plan = planner.store.latest_plan
    assert plan is not None
    day = plan["days"][0]
    for line in plan["shopping"]:
        line["for"] = [[day["date"], 0], ["2026-10-19", 0]]
    options = await cd.async_swap_options(planner, plan, day)
    assert options and all(o["estimate"] for o in options if o["extra"] is not None)
