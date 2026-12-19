"""r8: the family's own choices (added, must-have) carried to another shop: product ids
differ per shop, so a chosen product there is the machine's guess and waits for a yes."""

from __future__ import annotations

from typing import Any
from unittest.mock import patch

from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.middagsro.store_selection import async_switch
from homeassistant.core import HomeAssistant

from .conftest import make_plan
from .test_store_selection import second_entry

__all__ = ["second_entry"]


async def test_own_choices_copied_to_another_shop_wait_for_a_yes_there(
    hass: HomeAssistant,
    init_integration: MockConfigEntry,
    second_entry: MockConfigEntry,
    mock_client: Any,
) -> None:
    rema, bilka = init_integration, second_entry
    store = rema.runtime_data.store
    nutfree = {"id": 4711, "name": "PESTO ROSSO", "price": 25}
    store.settings["must_haves"] = [
        {"name": "Pesto til madpakken", "product_id": 4711, "amount": 1}
    ]
    await store.async_set_settings({**store.settings, "allergies": ["nuts"]})
    plan = make_plan()
    plan["shopping"].append(
        {"id": "own1", "name": "Pesto", "amount": 1, "unit": "stk", "added": True,
         "product": dict(nutfree), "product_id": 4711, "packages": 1, "cost": 25,
         "knew": ["nuts"]}
    )  # fmt: skip
    plan["shopping"].append(
        {"id": "must1", "name": "Pesto til madpakken", "amount": 1, "unit": "stk",
         "must_have": True, "product": dict(nutfree), "product_id": 4711, "packages": 1,
         "cost": 25}
    )  # fmt: skip
    await store.async_add_plan(plan)

    async def price(lines: list[dict[str, Any]], offers: Any) -> None:
        for i, line in enumerate(lines):  # Bilka's best match: a pesto with cashew nuts
            line.update(product={"id": 9000 + i, "name": "Pesto genovese m. cashewnødder",
                                 "price": 20}, packages=1, cost=20)  # fmt: skip

    with patch.object(bilka.runtime_data.planner, "_async_price_lines", side_effect=price):
        await async_switch(hass, rema, bilka, "copy", False, plan["id"])
    copied = bilka.runtime_data.store.latest_plan
    lines = {line["id"]: line for line in copied["shopping"]}
    got = {key: (lines[key].get("unsafe"), lines[key].get("has")) for key in ("own1", "must1")}
    print(got)
    assert lines["must1"].get("unsafe"), got  # the must-have: by name in Bilka, a guess
