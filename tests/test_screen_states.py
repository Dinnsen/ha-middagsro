"""What the screens show follows the plan: the items found, what to look for at home,
the people at the table, and the way back after a change."""

from __future__ import annotations

import copy
from datetime import date
from typing import Any
from unittest.mock import MagicMock

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.typing import WebSocketGenerator

from custom_components.middagsro import planedit as pe
from custom_components.middagsro.dishes import feast, plan_day_kinds
from custom_components.middagsro.mealplan import recipe_factor
from custom_components.middagsro.messages import plain_danish
from custom_components.middagsro.recipes import recipe_from_day
from custom_components.middagsro.storage import DEFAULT_SETTINGS
from homeassistant.core import HomeAssistant

from .conftest import make_plan
from .test_week45 import _search


@pytest.mark.parametrize("command", ["async_rematch_all", "async_rematch_missing"])
async def test_found_again_after_the_shop_was_down(
    hass: HomeAssistant, init_integration: MockConfigEntry, mock_client: MagicMock, command: str
) -> None:
    """A recipe's linked item that failed while REMA was down is looked for again."""
    mock_client.async_search_products.side_effect = _search
    planner, store = init_integration.runtime_data.planner, init_integration.runtime_data.store
    pepper = (await _search("peber"))[0]

    async def products(ids: Any, at: Any = None) -> Any:
        return [p for p in await _search("peber") if p.id in ids]

    mock_client.async_get_products.side_effect = products
    plan = make_plan("w", start="2026-11-01")
    plan["days"] = []
    plan["shopping"] = [
        {"id": "x", "name": "Peber", "amount": 1, "unit": "stk", "search": pepper.name,
         "category": "Frugt & grønt", "recipe": True, "product_id": pepper.id, "product": None,
         "packages": 1, "cost": None, "confidence": "low", "note": "Søgning fejlede: ..."},
    ]  # fmt: skip
    await store.async_add_plan(plan)
    result = await getattr(planner, command)("w")
    assert result["shopping"][0]["product"], result["shopping"][0]["note"]


async def test_check_home_and_summary_follow_the_days(
    hass: HomeAssistant, init_integration: MockConfigEntry, mock_client: MagicMock
) -> None:
    """Nothing to check at home for a day that is skipped, and the count of dishes follows."""
    planner, store = init_integration.runtime_data.planner, init_integration.runtime_data.store
    plan = make_plan("w", start="2026-11-01")
    first = plan["days"][0]
    plan["check_home"] = [{"name": "ris", "days": [first["weekday"]]}]
    plan["summary"] = "3 retter"
    await store.async_add_plan(plan)
    result = await pe.async_clear_day(planner, "w", first["date"], skip=True)
    assert result["check_home"] == []
    assert result["summary"] != "3 retter"


# ------------------------------------------------------------------ the people at the table


def _amount(plan: dict[str, Any], iso: str, name: str) -> str:
    day = next(d for d in plan["days"] if d["date"] == iso)
    return str(next(i["amount"] for i in day["ingredients"] if i["name"] == name))


def _week(store: Any) -> dict[str, Any]:
    """Chili on sunday, eaten again on monday, for a household of four adults."""
    store.settings["household"] = [{"role": "adult", "age": 40}] * 4
    plan = make_plan("w", start="2026-11-01")
    plan["days"] = [
        {
            "date": "2026-11-01", "weekday": "søndag", "dish": "Chili", "type": "normal",
            "uses_leftovers_from": None, "makes_leftovers": True, "servings": 4, "tip": "",
            "ingredients": [{"name": "hakket oksekød", "amount": "800 g"}, {"name": "ris", "amount": "600 g", "basic": True}],
            "steps": [{"text": "Kog.", "minutes": 30}], "recipe_id": None, "uses": [],
        },
        {
            "date": "2026-11-02", "weekday": "mandag", "dish": "Rester af chili", "type": "rester",
            "uses_leftovers_from": "2026-11-01", "makes_leftovers": False, "servings": 4, "tip": "",
            "ingredients": [], "steps": [], "recipe_id": None, "uses": [],
        },
    ]  # fmt: skip
    plan["shopping"], plan["check_home"] = [], []
    plan["summary"] = "1 ret, 1 dag med rester."
    return plan


async def test_people_on_one_day(
    hass: HomeAssistant, init_integration: MockConfigEntry, mock_client: MagicMock
) -> None:
    """ "8 på søndag": the dinner's amounts and the list follow, for that day only, and back."""
    mock_client.async_search_products.side_effect = _search
    planner, store = init_integration.runtime_data.planner, init_integration.runtime_data.store
    await store.async_add_plan(_week(store))
    await pe.async_sync_plan(planner, "w")
    assert _amount(store.get_plan("w"), "2026-11-01", "hakket oksekød") == "800 g"

    plan = await pe.async_set_people(planner, "w", "2026-11-01", 8)  # 4 more, one of two days
    assert _amount(plan, "2026-11-01", "hakket oksekød") == "1200 g"
    beef = next(line for line in plan["shopping"] if line["name"] == "Hakket oksekød")
    assert beef["amount"] == 1200
    plan = await pe.async_set_people(planner, "w", "2026-11-02", 6)  # and two more for the rest
    assert _amount(plan, "2026-11-01", "hakket oksekød") == "1400 g"
    plan = await pe.async_set_people(planner, "w", "2026-11-01", 2)  # two are away
    assert _amount(plan, "2026-11-01", "hakket oksekød") == "800 g"
    # The guests belong to the day: another dish that day is for them too.
    assert recipe_from_day(plan["days"][0], store.settings)["ingredients"][0]["amount"] == "400 g"
    for iso in ("2026-11-01", "2026-11-02"):
        plan = await pe.async_set_people(planner, "w", iso, 4)
    assert _amount(plan, "2026-11-01", "hakket oksekød") == "800 g"
    assert not any("people" in day or "guests" in day for day in plan["days"])


def test_a_big_recipe_for_few() -> None:
    """Two of seven at home: the recipe is for them and the leftovers day, not cut short."""
    home = {"household": [{"role": "adult", "age": 40}] * 7}
    day = {"makes_leftovers": True, "guests": -5.0}
    assert recipe_factor(home, {"servings": 4}, day) == (14 - 5) / 4


async def test_at_home_or_on_the_list(
    hass: HomeAssistant, init_integration: MockConfigEntry, mock_client: MagicMock
) -> None:
    """ "Mangler" puts the rice on the list, as much as the dinner takes; "Har" asks no more.
    A dish that leaves takes it along."""
    mock_client.async_search_products.side_effect = _search
    planner, store = init_integration.runtime_data.planner, init_integration.runtime_data.store
    await store.async_add_plan(_week(store))
    plan = await pe.async_sync_plan(planner, "w")
    assert [row["name"] for row in plan["check_home"]] == ["ris"]
    plan = await pe.async_say_home(planner, "w", "ris", False)
    rice = next(line for line in plan["shopping"] if line.get("at_home"))
    assert (rice["name"], rice["amount"], rice["unit"]) == ("Ris", 600, "g")
    assert plan["check_home"] == []
    plan = await pe.async_set_day_text(planner, "w", "2026-11-01", "Spiser ude")
    assert not plan["shopping"]


async def test_flour_at_home_for_a_gluten_allergy(
    hass: HomeAssistant, init_integration: MockConfigEntry, mock_client: MagicMock
) -> None:
    """Flour among the family's own basics is looked for as gluten-free flour, never said
    as plain flour; "Mangler" buys it, and the line stays while a dish uses flour."""
    mock_client.async_search_products.side_effect = _search
    planner, store = init_integration.runtime_data.planner, init_integration.runtime_data.store
    store.settings["pantry"] = "salt, peber, mel"
    plan = _week(store)
    store.settings["allergies"] = ["gluten"]
    plan["days"][0]["ingredients"].append({"name": "mel", "amount": "1 dl"})
    await store.async_add_plan(plan)
    plan = await pe.async_sync_plan(planner, "w")
    assert [row["name"] for row in plan["check_home"]] == ["ris", "mel (glutenfri)"]
    plan = await pe.async_say_home(planner, "w", "mel (glutenfri)", False)
    plan = await pe.async_sync_plan(planner, "w")
    flour = next(line for line in plan["shopping"] if line.get("at_home"))
    assert flour["name"] == "Mel (glutenfri)", flour
    assert [row["name"] for row in plan["check_home"]] == ["ris"]
    store.settings["allergies"] = []
    plan = await pe.async_sync_plan(planner, "w")
    assert [row["name"] for row in plan["check_home"]] == ["ris"]  # their own flour


# ------------------------------------------------------------------ Fortryd


async def test_every_change_can_be_taken_back(
    hass: HomeAssistant,
    init_integration: MockConfigEntry,
    mock_client: MagicMock,
    hass_ws_client: WebSocketGenerator,
) -> None:
    """A deleted dish is back with its leftovers day and its items; what was changed since
    can't be taken back from here."""
    mock_client.async_search_products.side_effect = _search
    planner, store = init_integration.runtime_data.planner, init_integration.runtime_data.store
    await store.async_add_plan(_week(store))
    before = await pe.async_sync_plan(planner, "w")
    days, lines = copy.deepcopy(before["days"]), copy.deepcopy(before["shopping"])
    client = await hass_ws_client(hass)

    async def call(number: int, kind: str, **more: Any) -> dict[str, Any]:
        await client.send_json({"id": number, "type": f"middagsro/{kind}", **more})
        return dict(await client.receive_json())

    for number, (kind, more) in enumerate(
        [
            ("day/clear", {"date": "2026-11-01"}),
            ("day/clear", {"date": "2026-11-01", "skip": True}),
            ("day/text", {"date": "2026-11-02", "text": "Spiser ude"}),
            ("day/people", {"date": "2026-11-01", "people": 9}),
            ("plan/home", {"name": "ris", "have": False}),
            ("plan/line", {"line_id": lines[0]["id"], "delete": True}),
            ("plan/review", {"line_id": lines[0]["id"], "action": "skip"}),
        ]
    ):
        assert (await call(number * 4 + 1, kind, plan_id="w", **more))["success"], kind
        undo = (await call(number * 4 + 2, "state"))["result"]["undo"]
        assert undo["plan_id"] == "w"
        assert (await call(number * 4 + 3, "plan/undo", **undo))["success"], kind
        now = store.get_plan("w")
        assert now["days"] == days, kind
        assert now["shopping"] == lines, kind
        assert not store.choices, kind  # "Forkert vare" is forgotten again too
        assert not (await call(number * 4 + 4, "plan/undo", **undo))["success"]

    await call(50, "day/clear", plan_id="w", date="2026-11-01")
    old = (await call(51, "state"))["result"]["undo"]
    await pe.async_set_day_text(planner, "w", "2026-11-02", "Skolefest")  # from another phone
    answer = await call(52, "plan/undo", **old)
    assert answer["error"]["message"].startswith("Planen er ændret siden")


# ------------------------------------------------------------------ the calendar


def test_a_holiday_is_no_rye_bread_day() -> None:
    """Christmas eve is the family's own dinner, and no weekday habit holds at Easter."""
    settings = {"fixed_days": [{"weekday": 3, "kind": "rye"}, {"weekday": 4, "kind": "veg"}]}

    def kind(day: date, chosen: dict[str, Any] | None = None) -> str:
        return plan_day_kinds(settings, [day], chosen)[day.isoformat()]["kind"]

    assert feast(date(2026, 12, 24)) == "Juleaften"
    assert [kind(date(2026, 12, d)) for d in (17, 24, 25, 26, 31)] == [
        "rye",
        "skip",
        "skip",
        "ai",
        "skip",
    ]
    assert kind(date(2026, 12, 24), {"2026-12-24": {"kind": "ai"}}) == "ai"
    assert feast(date(2027, 3, 25)) == "Skærtorsdag"
    assert (kind(date(2027, 3, 25)), kind(date(2027, 3, 26))) == ("ai", "veg")
    assert DEFAULT_SETTINGS["fixed_days"] == []  # nobody gets a rye bread day they didn't write


def test_technical_errors_in_danish() -> None:
    """What a shop answers in English is said in words the family can use."""
    assert plain_danish("Could not reach REMA 1000: Cannot connect to host") == (
        "REMA 1000 svarer ikke lige nu. Prøv igen om lidt"
    )
    assert plain_danish("Nemlig.com login expired").startswith("Nemlig.com vil have et nyt login")
    danish = "Varen kom ikke på listen i eTilbudsavis. Prøv igen."
    assert plain_danish(danish) == danish
