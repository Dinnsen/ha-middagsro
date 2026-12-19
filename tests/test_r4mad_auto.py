"""r4mad: an automatic send of a must-have the family chose before an allergy was told."""

from __future__ import annotations

from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from .conftest import make_plan, make_product

BAR = "Havregryn 40%, honning, <b>hasselnødder</b> 12%, glukosesirup, salt."


@pytest.fixture
def storage_contents() -> dict[str, Any]:
    plan = make_plan("plan-1", start="2026-10-18")
    plan["shopping"].append(
        {
            "id": "bar1",
            "name": "Müslibarer",
            "amount": 1,
            "unit": "pk",
            "search": "müslibarer",
            "category": "Morgenmad",
            "must_have": True,
            "product_id": 7,
            "product": {"id": 7, "name": "MÜSLIBAR HONNING", "underline": "6 STK."},
            "packages": 1,
            "cost": 22.0,
        }
    )
    return {
        "plans": [plan],
        "settings": {"must_haves": [{"name": "Müslibarer", "product_id": 7, "amount": 1}]},
    }


async def test_an_old_must_have_after_a_new_nut_allergy(
    init_integration: MockConfigEntry, mock_client: MagicMock
) -> None:
    """Months ago they chose MÜSLIBAR HONNING as a must-have. Now a child is found to be
    allergic to nuts, and they tick "nødder" in Middagsro. REMA's own text says hazelnuts.
    The 06:00 automatic send (strict=False) puts it on the REMA list every week: their old
    choice is "told, not stopped", but nobody is told - no question, no phone message."""
    planner = init_integration.runtime_data.planner
    await planner.store.async_set_settings({**planner.store.settings, "allergies": ["nuts"]})
    mock_client.async_get_products.return_value = [make_product(7, "MÜSLIBAR HONNING", 22.0)]
    mock_client.async_get_declarations.return_value = {7: BAR}
    told: list[Any] = []
    with patch.object(planner, "_async_tell", AsyncMock(side_effect=lambda *a: told.append(a))):
        await planner.async_send("plan-1", "all", strict=False)
    line = next(x for x in planner.store.get_plan("plan-1")["shopping"] if x.get("id") == "bar1")
    added = [c.kwargs.get("product_id") for c in mock_client.async_add_to_list.call_args_list]
    print("LINE", {k: line.get(k) for k in ("unsafe", "has", "may", "sent", "read")}, added)
    assert 7 not in added or told, (added, {k: line.get(k) for k in ("unsafe", "has", "sent")})
