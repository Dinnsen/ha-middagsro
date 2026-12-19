"""r7: a product the family put on the list themselves in 3.1, sent before the update, then
a new allergy: once the line is off the list again (moved back home, taken off and put
on again) it goes with the next send without the family's yes."""

from __future__ import annotations

import contextlib
from typing import Any

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from homeassistant.core import HomeAssistant

from .conftest import make_plan

NUTS = {"allergies": ["nuts"]}
SPREAD = {"id": "spread", "name": "Nøddepålæg", "amount": 1, "unit": "pk", "search": "nutella",
          "category": "Tilføjet", "added": True, "must_have": False, "product_id": 4711,
          "product": {"id": 4711, "name": "NUTELLA 400 G"}, "packages": 1, "cost": 32.0,
          "sent": True}  # fmt: skip


def _plan(knew: bool) -> dict[str, Any]:
    plan = make_plan("u", start="2026-10-18")
    line = dict(SPREAD) | ({"knew": []} if knew else {})
    plan["shopping"].append(line)
    return plan


@pytest.fixture(params=["3.1", "3.2"])
def storage_contents(request: pytest.FixtureRequest) -> dict[str, Any]:
    """3.1: no ``held``, no ``knew`` on the line. 3.2: both."""
    old = request.param == "3.1"
    return {"plans": [_plan(not old)], **({} if old else {"held": True})}


async def test_a_31_sent_product_off_the_list_after_a_new_allergy_waits_for_yes(
    hass: HomeAssistant, init_integration: MockConfigEntry
) -> None:
    """3.1: NUTELLA put on and sent. Update to 3.2. Nut allergy ticked. The line comes off
    the shop's list (any route that pops ``sent``: buy_in home, taken off in the app
    and sent again, eTilbudsavis left). It must wait for a yes: it was chosen before
    the allergy. It doesn't: safety._know (safety.py:944-945) takes a line with no
    ``knew`` as chosen knowing every allergy there is *now* (stamp_old and stamp_lines skip
    sent lines, so ``new_rules`` is empty)."""
    store = init_integration.runtime_data.store
    plan = store.get_plan("u")
    line = next(x for x in plan["shopping"] if x["id"] == "spread")
    await store.async_set_settings({**store.settings, **NUTS})
    assert line.get("has") or line.get("unsafe"), line  # guard: told while on the list
    line.pop("sent")  # off the list again (shoplist.py:493, needs.py:1551/1649, etilbud.py:342)
    store.mark(plan)
    assert line.get("unsafe"), {k: line.get(k) for k in ("unsafe", "has", "knew", "new_rules")}


async def test_a_31_sent_product_fjern_fortryd_then_send(
    hass: HomeAssistant, init_integration: MockConfigEntry, mock_client: Any
) -> None:
    """The same through the panel: 3.1 sent NUTELLA; update; nut allergy ticked; "Fjern"
    (off the REMA list too), then "Fortryd": the jar is back on the plan, only told, and the
    next "Send" puts it on the REMA list. (r6mad F5's route, for a line sent before the
    update: undo.py:52 marks the snapshot, but mark_line skips _know on a sent line, so
    the restored copy has no ``knew``.)"""
    from custom_components.middagsro import planedit as pe, undo  # noqa: PLC0415

    planner = init_integration.runtime_data.planner
    store = planner.store
    await store.async_set_settings({**store.settings, **NUTS})
    async with undo.undoable(planner, "u"):
        await pe.async_remove_line(planner, "u", "spread")
    token = planner.last_change.token  # type: ignore[union-attr]
    plan, _ = await undo.async_undo(planner, "u", token)
    line = next(item for item in plan["shopping"] if item.get("id") == "spread")
    assert not line.get("sent"), line
    mock_client.reset_mock()
    with contextlib.suppress(Exception):
        await planner.async_send("u", "all")
    put = [str(c) for c in mock_client.mock_calls if "add" in str(c)]
    assert not any("4711" in c for c in put), put
