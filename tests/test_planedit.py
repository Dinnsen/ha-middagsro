"""Tests for changing a meal plan: swapping a dish, basic items and added products."""

from __future__ import annotations

import asyncio
import copy
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.typing import WebSocketGenerator

from custom_components.middagsro import mealplan as mp, needs, planedit as pe, words
from custom_components.middagsro.api import RemaError
from custom_components.middagsro.recipes import async_save_recipe
import homeassistant.components.ai_task as ai_task_component  # noqa: F401 - patched in the tests
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError

from .conftest import make_plan, make_product

RECIPE = {
    "ingredients": [{"name": "kyllingebryst", "amount": "600 g"}],
    "steps": [{"text": "Steg kyllingen.", "minutes": 10}],
    "tip": "",
    "active_minutes": 20,
    "total_minutes": 30,
}
OPTIONS = {
    "options": [
        {"id": "ny", "dish": "Kyllingewok", "why": "Kylling på tilbud"},
        {"id": "ny", "dish": "  "},
        "ikke en dict",
        {"id": "ny", "dish": "Linsegryde"},
        {"id": "ny", "dish": "Frikadeller"},
        {"id": "ny", "dish": "Lasagne"},
    ]
}  # fmt: skip


class FakeAI:
    """Answers the AI tasks for swapping and recipes."""

    def __init__(self, **answers: Any) -> None:
        self.answers = answers
        self.prompts: dict[str, list[str]] = {}

    async def __call__(self, hass: HomeAssistant, **kwargs: Any) -> SimpleNamespace:
        await asyncio.sleep(0)
        task = kwargs["task_name"]
        self.prompts.setdefault(task, []).append(kwargs["instructions"])
        key = "options" if task == "REMA 1000 andre retter" else "recipe"
        return SimpleNamespace(data=self.answers.get(key, RECIPE))


def plan_with_uses() -> dict[str, Any]:
    """A plan from 0.7.0, where every dish says which items it uses."""
    plan = make_plan("p", start="2026-10-18")
    sunday, monday, tuesday = plan["days"]
    sunday["uses"] = ["Hakket oksekød", "Spaghetti"]
    monday["uses"] = []
    tuesday["uses"] = ["Persille"]
    plan["shopping"].append(
        {"name": "LETMÆLK", "amount": 1, "unit": "pk", "search": "letmælk", "category": "Faste varer",
         "must_have": True, "product": None, "packages": 1, "cost": 10.0}
    )  # fmt: skip
    return plan


@pytest.fixture
def storage_contents() -> dict[str, Any]:
    """A plan whose dishes say which items they use."""
    return {"plans": [plan_with_uses()]}


async def test_swap_options(
    hass: HomeAssistant, init_integration: MockConfigEntry, mock_client: MagicMock, ai_task: str
) -> None:
    """Three other dishes (the AI's own, as the family has no recipes); for a leftovers day,
    if asked, for the day it is from."""
    planner = init_integration.runtime_data.planner
    ai = FakeAI(options=OPTIONS)
    with patch("homeassistant.components.ai_task.async_generate_data", new=ai):
        result = await pe.async_swap_options(planner, "p", "2026-10-19", leftovers="source")
    assert result["date"] == "2026-10-18"  # monday is sunday's leftovers
    assert result["dish"] == "Spaghetti bolognese"
    # The kyllingewok is already on the week (tuesday): not a suggestion.
    assert [o["dish"] for o in result["options"]] == ["Linsegryde", "Frikadeller", "Lasagne"]
    assert {o["source"] for o in result["options"]} == {"ai"}
    prompt = ai.prompts["REMA 1000 andre retter"][0]
    assert "i stedet for Spaghetti bolognese" in prompt
    assert "Kyllingewok med broccoli" in prompt  # not the week's other dishes

    # No suggestions: an error.
    with (
        patch("homeassistant.components.ai_task.async_generate_data", new=FakeAI(options={})),
        pytest.raises(HomeAssistantError) as err,
    ):
        await pe.async_swap_options(planner, "p", "2026-10-18")
    assert err.value.translation_key == "swap_failed"
    for plan_id, day, key in (
        ("x", "2026-10-18", "plan_not_found"),
        ("p", "2026-01-01", "day_not_found"),
    ):
        with pytest.raises(ServiceValidationError) as invalid:
            await pe.async_swap_options(planner, plan_id, day)
        assert invalid.value.translation_key == key


async def test_swap_needs_ai(hass: HomeAssistant, init_integration: MockConfigEntry) -> None:
    """Without an AI Task entity only dishes with a recipe can be put on a day."""
    planner = init_integration.runtime_data.planner
    with pytest.raises(HomeAssistantError) as none:
        await pe.async_swap_options(planner, "p", "2026-10-18")
    assert none.value.translation_key == "swap_failed"
    with pytest.raises(ServiceValidationError) as err:
        await pe.async_swap_dish(planner, "p", "2026-10-18", {"dish": "Lasagne"})
    assert err.value.translation_key == "no_ai_task"
    recipe = await async_save_recipe(planner.store, {**RECIPE, "name": "Kylling i fad"})
    result = await pe.async_swap_options(planner, "p", "2026-10-18")
    assert [o["dish"] for o in result["options"]] == ["Kylling i fad"]
    plan = await pe.async_swap_dish(planner, "p", "2026-10-18", result["options"][0])
    assert plan["days"][0]["recipe_id"] == recipe["id"] and plan["days"][0]["ingredients"]


async def test_swap_dish(
    hass: HomeAssistant, init_integration: MockConfigEntry, mock_client: MagicMock, ai_task: str
) -> None:
    """The new dish's recipe is written, and its items take the place of the old one's."""
    planner = init_integration.runtime_data.planner
    ai = FakeAI()
    with patch("homeassistant.components.ai_task.async_generate_data", new=ai):
        plan = await pe.async_swap_dish(
            planner,
            "p",
            "2026-10-19",
            {"dish": "Kyllingewok", "type": "normal", "total_minutes": 25},
            leftovers="source",
        )
    names = {line["name"]: line for line in plan["shopping"]}
    # Hakket oksekød and spaghetti were only for the old dish; persille is shared.
    assert set(names) == {"Persille", "LETMÆLK", "Kyllingebryst"}
    assert names["Persille"]["amount"] == 1  # tuesday's: the new recipe uses none
    assert names["Kyllingebryst"]["product"]["id"] == 30002
    sunday, monday, _ = plan["days"]
    assert (sunday["dish"], sunday["uses"], sunday["total_minutes"]) == (
        "Kyllingewok",
        ["Kyllingebryst"],
        30,  # the recipe's times win over the suggestion's
    )
    assert sunday["active_minutes"] == 20
    # Written for four, 2.9 portions for two dinners: 600 g is 870 g.
    assert sunday["ingredients"] == [{"name": "kyllingebryst", "amount": "870 g"}]
    assert monday["dish"] == "Rester af kyllingewok"
    assert monday["steps"][0]["text"] == "Varm resten af Kyllingewok op, og server den."
    assert plan["total"] == pytest.approx(2 * 45 + 10)  # 870 g is two packages
    assert sunday["ai_recipe"] and "new_dish" not in sunday  # they asked for it: no yes needed
    assert list(ai.prompts) == ["REMA 1000 opskrift 2026-10-18"]  # nothing else is asked

    with pytest.raises(ServiceValidationError) as err:
        await pe.async_swap_dish(planner, "p", "2026-10-18", {"dish": " "})
    assert err.value.translation_key == "swap_failed"


async def test_swap_dish_in_an_older_plan(
    hass: HomeAssistant, init_integration: MockConfigEntry, mock_client: MagicMock, ai_task: str
) -> None:
    """A plan from before the dishes had their items. A recipe that can't be written changes
    nothing; one that can takes the old dish's place."""
    store = init_integration.runtime_data.store
    planner = init_integration.runtime_data.planner
    old = make_plan("old", start="2026-10-18")
    old["catalog"] = None
    await store.async_add_plan(old)
    before = copy.deepcopy(old["days"])
    with (
        patch(
            "homeassistant.components.ai_task.async_generate_data",
            new=FakeAI(recipe={"ingredients": [], "steps": []}),
        ),
        pytest.raises(HomeAssistantError) as err,
    ):
        await pe.async_swap_dish(planner, "old", "2026-10-20", {"dish": "Fiskefrikadeller"})
    assert err.value.translation_key == "swap_failed"
    assert old["days"] == before
    with patch("homeassistant.components.ai_task.async_generate_data", new=FakeAI()):
        plan = await pe.async_swap_dish(planner, "old", "2026-10-20", {"dish": "Kyllingewok"})
    assert plan["days"][2]["dish"] == "Kyllingewok"
    assert "Kyllingebryst" in [line["name"] for line in plan["shopping"]]


async def test_a_leftovers_day_gets_a_dish_of_its_own(
    hass: HomeAssistant, init_integration: MockConfigEntry, mock_client: MagicMock, ai_task: str
) -> None:
    """Changing monday (sunday's leftovers) changes monday only: sunday cooks one portion."""
    planner = init_integration.runtime_data.planner
    ai = FakeAI(options=OPTIONS)
    with patch("homeassistant.components.ai_task.async_generate_data", new=ai):
        result = await pe.async_swap_options(planner, "p", "2026-10-19", vegetarian=True)
    assert (result["date"], result["dish"]) == ("2026-10-19", "Rester af spaghetti bolognese")
    prompt = ai.prompts["REMA 1000 andre retter"][0]
    assert "en anden ret mandag 2026-10-19" in prompt and "i stedet for" not in prompt
    assert "Kun vegetarretter" in prompt
    assert "Spaghetti bolognese" in prompt  # not sunday's dish again

    lentils = {**RECIPE, "ingredients": [{"name": "røde linser", "amount": "250 g"}]}
    ai = FakeAI(recipe=lentils)
    with patch("homeassistant.components.ai_task.async_generate_data", new=ai):
        plan = await pe.async_swap_dish(planner, "p", "2026-10-19", {"dish": "Linsegryde"})
    sunday, monday, _tuesday = plan["days"]
    assert (sunday["dish"], sunday["makes_leftovers"]) == ("Spaghetti bolognese", False)
    assert (monday["dish"], monday["type"], monday["uses_leftovers_from"]) == (
        "Linsegryde",
        "normal",
        None,
    )
    assert monday["uses"] == ["Røde linser"]
    names = [line["name"] for line in plan["shopping"]]
    assert "Hakket oksekød" in names and "Røde linser" in names  # sunday's items stay


async def test_make_a_day_leftovers(
    hass: HomeAssistant, init_integration: MockConfigEntry, mock_client: MagicMock, ai_task: str
) -> None:
    """Tuesday becomes the leftovers of sunday: its own items go, sunday cooks for two days."""
    planner = init_integration.runtime_data.planner
    store = init_integration.runtime_data.store
    plan = store.get_plan("p")
    assert plan is not None
    # Sunday cooks once, monday is a dish of its own.
    plan["days"][1].update(dish="Omelet", type="normal", uses_leftovers_from=None, uses=[])
    plan["days"][0]["makes_leftovers"] = False
    ai = FakeAI(recipe={**RECIPE, "ingredients": []})
    with patch("homeassistant.components.ai_task.async_generate_data", new=ai):
        plan = await pe.async_set_leftovers(planner, "p", "2026-10-20", "2026-10-18")
    sunday, _monday, tuesday = plan["days"]
    assert (tuesday["type"], tuesday["uses_leftovers_from"], tuesday["dish"]) == (
        "rester",
        "2026-10-18",
        "Rester af spaghetti bolognese",
    )
    assert tuesday["steps"][0]["text"].startswith("Varm resten af Spaghetti bolognese")
    assert sunday["makes_leftovers"] is True
    # Sunday's recipe is for two dinners, without asking the AI to write it again.
    assert [i["amount"] for i in sunday["ingredients"]] == ["1000 g", "2 pk"]
    assert not ai.prompts
    # Persille was only tuesday's: off the list.
    assert "Persille" not in [line["name"] for line in plan["shopping"]]
    # The same again changes nothing; the nearest day before is the default.
    assert await pe.async_set_leftovers(planner, "p", "2026-10-20", "2026-10-18") is plan
    with patch("homeassistant.components.ai_task.async_generate_data", new=ai):
        plan = await pe.async_set_leftovers(planner, "p", "2026-10-20")
    assert plan["days"][2]["uses_leftovers_from"] == "2026-10-19"
    assert plan["days"][1]["makes_leftovers"] is True
    assert sunday["makes_leftovers"] is False  # no day eats sunday's leftovers now
    assert [i["amount"] for i in sunday["ingredients"]] == ["500 g", "1 pk"]
    for day, source in (
        ("2026-10-18", None),
        ("2026-10-20", "2026-10-21"),
        ("2026-10-20", "2026-10-20"),
    ):
        with pytest.raises(ServiceValidationError) as err:
            await pe.async_set_leftovers(planner, "p", day, source)
        assert err.value.translation_key == "leftovers_no_source"


async def test_leftovers_day_skipped_or_written(
    hass: HomeAssistant, init_integration: MockConfigEntry, mock_client: MagicMock
) -> None:
    """A leftovers day that is skipped or written lets go of its food day; taken back, it holds on."""
    planner = init_integration.runtime_data.planner
    plan = await pe.async_clear_day(planner, "p", "2026-10-19", skip=True)
    assert plan["days"][0]["makes_leftovers"] is False
    plan = await pe.async_restore_day(planner, "p", "2026-10-19")
    sunday, monday, _ = plan["days"]
    assert (monday["uses_leftovers_from"], sunday["makes_leftovers"]) == ("2026-10-18", True)
    plan = await pe.async_set_day_text(planner, "p", "2026-10-19", "Spiser ude")
    sunday, monday, _ = plan["days"]
    assert (monday["dish"], monday["uses_leftovers_from"]) == ("Spiser ude", None)
    assert sunday["makes_leftovers"] is False
    # Skipped as leftovers, then the food day goes: taken back as a day to fill.
    plan["days"][1].update(type="rester", uses_leftovers_from="2026-10-18", dish="Rester")
    plan["days"][0]["makes_leftovers"] = True
    await pe.async_clear_day(planner, "p", "2026-10-19", skip=True)
    await pe.async_clear_day(planner, "p", "2026-10-18")
    plan = await pe.async_restore_day(planner, "p", "2026-10-19")
    assert (plan["days"][1]["type"], plan["days"][1]["dish"]) == ("tom", "")


async def test_sync_shopping_follows_the_plan(
    hass: HomeAssistant, init_integration: MockConfigEntry, mock_client: MagicMock
) -> None:
    """Lines no dinner uses leave the list; an item a dish names by another name
    is its line; a forgotten item is added; basic items and the family's own stay."""
    planner = init_integration.runtime_data.planner
    store = init_integration.runtime_data.store
    plan = store.get_plan("p")
    assert plan is not None
    sunday, _monday, tuesday = plan["days"]
    sunday["uses"] = ["HAKKET OKSEKØD 500 GR", "Spaghetti", "Basilikum", "SALT M/ JOD"]
    sunday["ingredients"] = [
        {"name": "hakket oksekød", "amount": "500 g"},
        {"name": "salt", "amount": "", "basic": True, "product": {"id": 1, "name": "SALT M/ JOD"}},
    ]
    tuesday["uses"] = []  # persille is no longer used
    tuesday["ingredients"] = [{"name": "hakket oksekød", "amount": "300 g"}]
    plan["shopping"].append({"name": "Gammel vare", "amount": 1, "unit": "pk", "search": "x",
                             "category": "Andet", "sent": "2026-10-18T10:00"})  # fmt: skip
    plan["followed"] = True  # made by 3.2 (an older plan's missing items count as deleted)
    removed = await needs.async_sync(planner, plan)
    names = [line["name"] for line in plan["shopping"]]
    assert [line["name"] for line in removed] == ["Persille"]
    assert "Basilikum" in names  # named by the dish, now on the list
    assert "SALT M/ JOD" not in names  # the family has it
    assert {"LETMÆLK", "Gammel vare"} <= set(names)  # the family's own, and sent
    assert sunday["uses"] == ["Hakket oksekød", "Spaghetti", "Basilikum"]
    plan = await pe.async_sync_plan(planner, "p")
    assert plan["total"] == mp.plan_total(plan["shopping"])
    with pytest.raises(ServiceValidationError):
        await pe.async_sync_plan(planner, "nope")
    # An older plan whose dishes don't say what they use: left alone.
    old = make_plan("old2", start="2026-10-25")
    assert await needs.async_sync(planner, old) == []


def test_cooked_day_and_total() -> None:
    """Leftovers belong to the day they are from; totals follow the list."""
    plan = make_plan("p", start="2026-10-18")
    sunday, monday, tuesday = plan["days"]
    assert pe.cooked_day(plan, monday) is sunday
    assert pe.cooked_day(plan, tuesday) is tuesday
    loose = {"date": "2026-10-21", "type": "rester", "uses_leftovers_from": None}
    assert pe.cooked_day(plan, loose) is tuesday
    lonely = {"date": "2026-10-01", "type": "rester"}
    assert pe.cooked_day(plan, lonely) is lonely
    plan["budget"] = 30
    pe.update_total(plan)
    assert (plan["total"], plan["over_budget"]) == (40, True)


async def test_offers_for_a_plan(
    hass: HomeAssistant, init_integration: MockConfigEntry, mock_client: MagicMock
) -> None:
    """The plan's avis, or nothing."""
    planner = init_integration.runtime_data.planner
    assert await needs.async_plan_offers(planner, {"catalog": None}) == []
    mock_client.async_get_offers.side_effect = RemaError("down")
    assert await needs.async_plan_offers(planner, {"catalog": {"id": "cat-42"}}) == []


def test_pantry_words_and_uses() -> None:
    """The basic items, and which recipe ingredients are them."""
    assert pe.pantry_words("Salt, peber; olie og smør\nmel, salt") == [
        "salt", "peber", "olie", "smør", "mel"
    ]  # fmt: skip
    assert words._uses_item("olie", "rapsolie")
    assert words._uses_item("mel", "Hvedemel")
    assert words._uses_item("olie", "Salt, peber og olie")
    assert not words._uses_item("mel", "mælk")
    assert not words._uses_item("smør", "smørbar")
    assert not words._uses_item("", "smør")
    assert pe._sum_amounts(["25 g", "0,1 kg"]) == (125, "g")
    assert pe._sum_amounts(["2 dl", "1 l"]) == (1200, "ml")
    assert pe._sum_amounts(["25 g", "2 spsk"]) is None
    assert pe._sum_amounts(["25 g", "1 dl"]) is None
    assert pe._sum_amounts([]) is None


async def test_pantry_items(
    hass: HomeAssistant, init_integration: MockConfigEntry, mock_client: MagicMock
) -> None:
    """The basic items the recipes use, put on the list by the family's rules."""
    store = init_integration.runtime_data.store
    planner = init_integration.runtime_data.planner
    await store.async_set_settings({"pantry": "salt, peber, smør og mel, eddike"})
    plan = store.get_plan("p")
    assert plan is not None
    plan["days"][0]["ingredients"] = [
        {"name": "smør", "amount": "25 g"},
        {"name": "hvedemel", "amount": "2 spsk"},
        {"name": "Salt og peber", "amount": ""},
    ]
    plan["days"][2]["ingredients"] = [{"name": "Smør", "amount": "50 g"}]
    needs = pe.pantry_needs(plan, store.settings["pantry"])
    assert [(n["name"], n["amount"], n["unit"]) for n in needs] == [
        ("salt", None, None), ("peber", None, None), ("smør", 75, "g"), ("mel", None, None)
    ]  # fmt: skip

    butter = make_product(1, "SMØR", 22.0, underline="250 GR. / LURPAK")
    flour = make_product(2, "HVEDEMEL", 11.0, underline="2 KG.")

    async def search(query: str, limit: int = 24, at: Any = None) -> list[Any]:
        return {"smør": [butter], "hvedemel": [flour]}.get(query, [])

    mock_client.async_search_products.side_effect = search
    line = await pe.async_add_pantry_item(planner, "p", "smør")
    assert (line["product"]["name"], line["amount"], line["unit"]) == ("SMØR", 75, "g")
    assert (line["category"], line["pantry"], line["added"]) == ("Basisvarer", "smør", True)
    flour_line = await pe.async_add_pantry_item(planner, "p", "Mel")
    assert flour_line["search"] == "hvedemel"  # the recipe's own word
    assert flour_line["product"]["name"] == "HVEDEMEL"
    salt = await pe.async_add_pantry_item(planner, "p", "salt")
    assert salt["product"] is None  # free text
    needs = pe.pantry_needs(plan, store.settings["pantry"])
    assert [n["on_list"] for n in needs] == [True, False, True, True]
    assert plan["total"] == pytest.approx(40 + 10 + 22 + 11)

    for plan_id, item, key in (("x", "smør", "plan_not_found"), ("p", "eddike", "line_not_found")):
        with pytest.raises(ServiceValidationError) as err:
            await pe.async_add_pantry_item(planner, plan_id, item)
        assert err.value.translation_key == key


async def test_add_and_remove_products(
    hass: HomeAssistant, init_integration: MockConfigEntry, mock_client: MagicMock
) -> None:
    """A searched product goes on the main list or the later one, and can be removed."""
    store = init_integration.runtime_data.store
    planner = init_integration.runtime_data.planner
    coffee = make_product(90010, "KAFFE", 42.0, underline="400 GR.")
    mock_client.async_get_products.return_value = [coffee]
    line = await pe.async_add_product(planner, "p", 90010, 2)
    assert (line["product"]["id"], line["packages"], line["cost"], line["buy_from"]) == (
        90010, 2, 84, None
    )  # fmt: skip
    plan = store.get_plan("p")
    assert plan is not None
    assert plan["total"] == pytest.approx(40 + 10 + 84)

    with pytest.raises(ServiceValidationError) as err:
        await pe.async_add_product(planner, "p", 90010, part="late")
    assert err.value.translation_key == "no_late_list"
    plan["shopping"][0]["buy_from"] = "2026-10-22"
    late = await pe.async_add_product(planner, "p", 90010, part="late")
    assert late["buy_from"] == "2026-10-22"

    mock_client.async_get_products.return_value = []
    with pytest.raises(ServiceValidationError) as err:
        await pe.async_add_product(planner, "p", 1)
    assert err.value.translation_key == "product_not_found"
    mock_client.async_get_products.side_effect = RemaError("down")
    with pytest.raises(HomeAssistantError):
        await pe.async_add_product(planner, "p", 1)
    with pytest.raises(ServiceValidationError):
        await pe.async_add_product(planner, "x", 1)

    await pe.async_remove_line(planner, "p", line["id"])
    assert line["id"] not in [item.get("id") for item in plan["shopping"]]
    assert plan["total"] == pytest.approx(40 + 10 + 42)
    for plan_id, line_id, key in (("p", "nope", "line_not_found"), ("x", "a", "plan_not_found")):
        with pytest.raises(ServiceValidationError) as err:
            await pe.async_remove_line(planner, plan_id, line_id)
        assert err.value.translation_key == key


async def _ws(client: Any, msg_id: int, **msg: Any) -> dict[str, Any]:
    await client.send_json({"id": msg_id, **msg})
    result: dict[str, Any] = await client.receive_json()
    return result


async def test_websocket_commands(
    hass: HomeAssistant,
    init_integration: MockConfigEntry,
    hass_ws_client: WebSocketGenerator,
    mock_client: MagicMock,
    ai_task: str,
) -> None:
    """The panel's commands for changing a plan."""
    client = await hass_ws_client(hass)
    ai = FakeAI(options=OPTIONS)
    with patch("homeassistant.components.ai_task.async_generate_data", new=ai):
        options = await _ws(
            client, 1, type="middagsro/swap/options", plan_id="p", date="2026-10-20"
        )
        assert options["result"]["options"][0]["dish"] == "Linsegryde"
        swapped = await _ws(client, 2, type="middagsro/swap", plan_id="p", date="2026-10-20",
                            option={"dish": "Kyllingewok"})  # fmt: skip
        assert swapped["result"]["days"][2]["dish"] == "Kyllingewok"

    pantry = await _ws(client, 3, type="middagsro/pantry", plan_id="p")
    assert pantry["result"] == []  # salt, peber … aren't in these recipes
    missing = await _ws(client, 4, type="middagsro/pantry", plan_id="x")
    assert missing["error"]["code"] == "middagsro_error"

    mock_client.async_get_products.return_value = [make_product(90010, "KAFFE", 42.0)]
    added = await _ws(client, 5, type="middagsro/plan/add", plan_id="p", product_id=90010)
    line_id = added["result"]["id"]
    removed = await _ws(client, 6, type="middagsro/plan/remove", plan_id="p", line_id=line_id)
    assert removed["result"] is True
    nothing = await _ws(client, 7, type="middagsro/plan/add", plan_id="p")
    assert not nothing["success"]
    pantry_add = await _ws(client, 8, type="middagsro/plan/add", plan_id="p", pantry="salt")
    assert pantry_add["error"]["code"] == "middagsro_error"  # no recipe uses salt
