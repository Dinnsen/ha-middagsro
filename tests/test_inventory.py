"""Real quantities, conservative subtraction and durable consumption receipts."""

from __future__ import annotations

import copy
import json
from unittest.mock import AsyncMock, patch

import pytest

from custom_components.middagsro import mealplan as mp, needs
from custom_components.middagsro.inventory import FreezerInventory, inventory, prompt_items

from .test_mealplan import SETTINGS, SKIP, START, FakeAI, ai_answer


def item(name="Hakket oksekød", amount=800, unit="g", identity="beef"):
    return {"id": identity, "name": name, "amount": amount, "unit": unit}


def line(name="Hakket oksekød", amount=1000, unit="g", **extra):
    return {"id": "line", "name": name, "search": name, "amount": amount, "unit": unit, **extra}


def week(*dinners, **extra):
    """A plan of these dinners' ingredients: [(name, amount), ...] each."""
    return {
        "id": "week",
        "shopping": [],
        "days": [
            {
                "date": f"2026-11-0{n}",
                "dish": f"Ret {n}",
                "type": "normal",
                "uses": [],
                "ingredients": [{"name": name, "amount": amount} for name, amount in items],
            }
            for n, items in enumerate(dinners, 1)
        ],
        **extra,
    }


def stocked(plan, stock):
    """The plan's list, when the family has this and uses it."""
    plan.update(use_freezer=True, inventory_snapshot=copy.deepcopy(stock))
    needs.arrange(plan, {})
    return plan


def older(stock, **amounts):
    """A plan from before each dish confirmed its own use: what it took, in all."""
    return {"id": "week", "freezer_used": [{**i, "amount": amounts[i["name"][0]]} for i in stock]}


def bought(plan):
    return {x["name"]: (x["amount"], x["unit"]) for x in plan["shopping"]}


def test_partial_full_and_no_double_subtraction():
    stock = [item(), item("Løg", 3, "stk", "onion")]
    plan = stocked(week([("Hakket oksekød", "1000 g"), ("Løg", "2 stk")]), stock)
    assert bought(plan) == {"Hakket oksekød": (200, "g")}
    assert [i["amount"] for i in plan["freezer_used"]] == [800, 2]
    assert plan["days"][0]["ingredients"][0]["amount"] == "1000 g"
    # The same again after any change: the stock is taken once, and bought for what is left.
    needs.arrange(plan, {})
    assert bought(plan) == {"Hakket oksekød": (200, "g")}
    plan["days"][0]["ingredients"][0]["amount"] = "700 g"
    needs.arrange(plan, {})
    assert bought(plan) == {}
    assert [i["amount"] for i in plan["freezer_used"]] == [700, 2]


def test_no_guessing_variety_form_units():
    dinner = [
        ("Hakket svinekød", "1000 g"), ("Oksekød i tern", "1000 g"), ("Tørret oregano", "10 g"),
        ("Hakket kalkun", "2 stk"),
    ]  # fmt: skip
    plan = stocked(week(dinner), [item(), item("Frisk oregano", 100, "g", "herb")])
    assert len(plan["shopping"]) == 4
    assert plan["freezer_used"] == []


def test_mixed_needs_and_two_dinners_only_spend_stock_once():
    plan = week(
        [("Hakket oksekød", "300 g"), ("Hakket oksekød", "1 pk")], [("Hakket oksekød", "600 g")]
    )
    stocked(plan, [item(amount=700)])
    assert plan["shopping"][0]["need"] == {"g": 200, "pack": 1}
    assert plan["freezer_used"][0]["amount"] == 700


def test_what_is_in_the_freezer_is_not_bought_again():
    beef = line(product={"id": 1, "underline": "400 G", "price": 30}, packages=3)
    plan = week([("Hakket oksekød", "1000 g")], shopping=[beef])
    plan["days"][0]["uses"] = ["Hakket oksekød"]
    stocked(plan, [item()])
    assert (beef["packages"], beef["cost"]) == (1, 30)


def test_an_older_plan_knows_what_it_took():
    """A plan from before the stock was kept on it has what was taken."""
    plan = week([("Hakket oksekød", "500 g")], use_freezer=True, freezer_used=[item(amount=500)])
    needs.arrange(plan, {})
    assert plan["shopping"] == []


async def test_storage_conversion_confirmation_and_restart(hass):
    stock = inventory(hass)
    await stock.async_edit(None, "Hakket oksekød", 0.8, "kg")
    row = stock.items[0]
    assert row["amount"] == 800 and row["unit"] == "g"
    plan = older(stock.items, H=600)
    assert stock.items[0]["amount"] == 800
    await stock.async_consume(plan)
    assert stock.items[0]["amount"] == 200
    restored = FreezerInventory(hass)
    await restored.async_load()
    await restored.async_consume(plan)
    assert restored.items[0]["amount"] == 200
    await restored.async_edit(row["id"], "Hakket oksekød", 1, "kg")
    assert restored.items[0]["amount"] == 1000
    await restored.async_delete(row["id"])
    assert restored.items == []


@pytest.mark.parametrize(
    "name,amount,unit",
    [
        ("", 10, "g"),
        ("vand", 10, "g"),
        ("Kød", -1, "g"),
        ("Kød", float("nan"), "g"),
        ("Kød", float("inf"), "g"),
        ("Kød", 100001, "g"),
        ("Kød", 2, "pk"),
    ],
)
async def test_invalid_input(hass, name, amount, unit):
    with pytest.raises(ValueError):
        await inventory(hass).async_edit(None, name, amount, unit)
    assert inventory(hass).items == []


async def test_not_enough_or_changed_stock_does_not_partially_consume(hass):
    stock = inventory(hass)
    await stock.async_edit(None, "Hakket oksekød", 800, "g")
    await stock.async_edit(None, "Løg", 2, "stk")
    plan = older(stock.items, H=700, L=2)
    onion = stock.items[1]
    await stock.async_delete(onion["id"])
    with pytest.raises(ValueError, match="ændret"):
        await stock.async_consume(plan)
    assert stock.items[0]["amount"] == 800
    assert stock.data["consumed"] == []


async def test_failed_save_does_not_deduct_in_memory(hass):
    stock = inventory(hass)
    await stock.async_edit(None, "Hakket oksekød", 800, "g")
    plan = older(stock.items, H=800)
    with (
        patch.object(stock.store, "async_save", AsyncMock(side_effect=OSError("disk"))),
        pytest.raises(OSError),
    ):
        await stock.async_consume(plan)
    assert stock.items[0]["amount"] == 800
    assert not stock.data["consumed"]


async def test_websocket_edit_and_consume(hass, init_integration, hass_ws_client):
    client = await hass_ws_client(hass)
    await client.send_json(
        {"id": 1, "type": "middagsro/inventory/edit", "name": "Løg", "amount": 2, "unit": "stk"}
    )
    assert (await client.receive_json())["success"]
    await client.send_json({"id": 2, "type": "middagsro/state"})
    state = (await client.receive_json())["result"]
    assert state["freezer_inventory"][0]["amount"] == 2
    plan = {**older(inventory(hass).items, L=1), "id": "test", "shopping": []}
    init_integration.runtime_data.store.plans.insert(0, plan)
    await client.send_json({"id": 3, "type": "middagsro/inventory/consume", "plan_id": "test"})
    assert (await client.receive_json())["success"]
    assert inventory(hass).items[0]["amount"] == 1
    await client.send_json(
        {"id": 4, "type": "middagsro/inventory/delete", "item_id": inventory(hass).items[0]["id"]}
    )
    assert (await client.receive_json())["success"]
    assert not inventory(hass).items


async def test_generation_prompt_and_real_package_reduction(hass, init_integration, ai_task):
    planner = init_integration.runtime_data.planner
    stock = inventory(hass)
    await stock.async_edit(None, "Spaghetti", 1600, "g")
    planner.store.settings.update(SETTINGS)
    ai = FakeAI(json.dumps(ai_answer(mp.plan_dates(START, 7, {SKIP}))))
    with patch("homeassistant.components.ai_task.async_generate_data", ai):
        plan = await planner.async_generate(START, {SKIP}, use_freezer=True)
    pasta = next(row for row in plan["shopping"] if row["name"] == "Spaghetti")
    # 400 g for four is 290 g for the 2.9 portions here, and 580 g when it is made double:
    # two of the four dinners of 1740 g in all, and 1600 g of it is at home.
    assert pasta["amount"] == 140
    assert pasta["packages"] == 1
    assert plan["freezer_used"][0]["amount"] == 1600
    assert stock.items[0]["amount"] == 1600
    assert sorted(d["ingredients"][0]["amount"] for d in plan["days"] if d.get("ingredients")) == [
        "290 g", "290 g", "580 g", "580 g",
    ]  # fmt: skip
    await needs.async_sync(planner, plan)
    assert pasta["packages"] == 1
    await planner.async_rematch_all(plan["id"])
    assert pasta["packages"] == 1


def test_prompt_empty_and_full_amounts():
    assert prompt_items([]) == ""
    text = prompt_items([item()])
    assert "HELE planen" in text and "FULDE mængder" in text


def dinner_plan():
    return {
        "id": "cooking",
        "shopping": [line(amount=800), line("Løg", 2, "stk")],
        "days": [
            {
                "date": "2026-11-01",
                "dish": "Pasta med kødsovs",
                "type": "normal",
                "ingredients": [
                    {"name": "Hakket oksekød", "amount": "400 g"},
                    {"name": "Løg", "amount": "1 stk"},
                ],
            },
            {
                "date": "2026-11-02",
                "dish": "Chili",
                "type": "normal",
                "ingredients": [
                    {"name": "Hakket oksekød", "amount": "400 g"},
                    {"name": "Løg", "amount": "1 stk"},
                ],
            },
            {"date": "2026-11-03", "dish": "Rester", "type": "rester", "ingredients": []},
        ],
    }


async def test_confirm_one_dish_with_individual_raw_materials(hass):
    stock = inventory(hass)
    await stock.async_edit(None, "Hakket oksekød", 800, "g")
    await stock.async_edit(None, "Løg", 2, "stk")
    beef_id, onion_id = [i["id"] for i in stock.items]
    plan = dinner_plan()
    stocked(plan, stock.items)
    assert plan["shopping"] == []
    groups = plan["freezer_groups"]
    assert len(groups) == 2
    assert [i["amount"] for i in groups[0]["items"]] == [400, 1]
    assert stock.items[0]["amount"] == 800
    with pytest.raises(ValueError, match="én ret"):
        await stock.async_consume(plan)
    await stock.async_consume(plan, groups[0]["id"], [beef_id])
    assert [i["amount"] for i in stock.items] == [400, 2]
    # A copy in another shop and a moved dinner have the same durable receipt.
    copied = copy.deepcopy(plan)
    copied["days"][0]["date"] = "2026-11-04"
    await stock.async_consume(copied, groups[0]["id"], [beef_id, onion_id])
    assert [i["amount"] for i in stock.items] == [400, 2]
    await stock.async_consume(plan, groups[1]["id"], [])
    assert [i["amount"] for i in stock.items] == [400, 2]
    assert stock.data["confirmed"][groups[1]["id"]]["items"] == []
    restored = FreezerInventory(hass)
    await restored.async_load()
    await restored.async_consume(plan, groups[0]["id"], [beef_id])
    assert restored.items[0]["amount"] == 400


async def test_changed_recipe_and_invalid_confirmation_do_not_deduct(hass):
    stock = inventory(hass)
    await stock.async_edit(None, "Hakket oksekød", 800, "g")
    beef_id = stock.items[0]["id"]
    plan = dinner_plan()
    stocked(plan, stock.items)
    group = plan["freezer_groups"][0]
    with pytest.raises(ValueError, match="findes ikke"):
        await stock.async_consume(plan, "missing", [beef_id])
    with pytest.raises(ValueError, match="Vælg"):
        await stock.async_consume(plan, group["id"])
    with pytest.raises(ValueError, match="Vælg"):
        await stock.async_consume(plan, group["id"], ["arbitrary"])
    plan["days"][0]["ingredients"][0]["amount"] = "600 g"
    with pytest.raises(ValueError, match="ændret"):
        await stock.async_consume(plan, group["id"], [beef_id])
    assert stock.items[0]["amount"] == 800
    assert not stock.data.get("confirmed")


async def test_per_dish_websocket_and_shared_state(hass, init_integration, hass_ws_client):
    stock = inventory(hass)
    await stock.async_edit(None, "Hakket oksekød", 800, "g")
    plan = dinner_plan()
    stocked(plan, stock.items)
    init_integration.runtime_data.store.plans.insert(0, plan)
    group = plan["freezer_groups"][0]
    client = await hass_ws_client(hass)
    await client.send_json(
        {
            "id": 1,
            "type": "middagsro/inventory/consume",
            "plan_id": plan["id"],
            "group_id": group["id"],
            "item_ids": [stock.items[0]["id"]],
        }
    )
    assert (await client.receive_json())["success"]
    await client.send_json({"id": 2, "type": "middagsro/state"})
    state = (await client.receive_json())["result"]
    assert state["freezer_inventory"][0]["amount"] == 400
    assert group["id"] in state["freezer_confirmed"]
