"""r5mad S5: a yes from an old page. day/keep now carries the dish; day/approve does not."""

from __future__ import annotations

from typing import Any

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.middagsro.planedit import async_approve_day

from .conftest import make_plan


@pytest.fixture
def storage_contents() -> dict[str, Any]:
    plan = make_plan("plan-1", start="2026-12-20")
    plan["days"][2]["new_dish"] = True  # an AI dish nobody has said yes to yet
    return {"plans": [plan]}


async def test_a_yes_to_a_new_dish_from_an_old_page_is_a_yes_to_another_dish(
    init_integration: MockConfigEntry,
) -> None:
    """Phone A shows Tuesday's new dish "Kyllingewok med broccoli" with "Ja til retten".
    Phone B asks for another new dish for Tuesday: "Rejer i hvidløg" (also new). Phone A
    taps "Ja": middagsro/day/approve sends {plan_id, date} only, and
    planedit.async_approve_day (l.472) approves whatever the day has now - the prawn dish
    goes into the collection and the list can be sent, though nobody said yes to it.
    (day/keep got ``dish`` in fix-r4mad; this yes did not.) Fix: send the dish shown,
    refuse "dish_changed" as async_keep_day does."""
    planner = init_integration.runtime_data.planner
    plan = planner.store.get_plan("plan-1")
    day = plan["days"][2]
    shown = day["dish"]  # what phone A shows
    day.update(dish="Rejer i hvidløg", new_dish=True,
               ingredients=[{"name": "rejer", "amount": "400 g"}])  # fmt: skip  # phone B
    await async_approve_day(planner, "plan-1", day["date"])  # phone A's yes, as sent
    assert day["dish"] == shown or day.get("new_dish"), (shown, day["dish"], day.get("new_dish"))
