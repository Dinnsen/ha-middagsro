"""r5mad S1: a must-have chosen before an allergy, where the allergy was told before 3.2
(no ``new_rules`` on it: fix-r4mad's decision "only told"). The automatic send."""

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
        {"id": "bar1", "name": "Müslibarer", "amount": 1, "unit": "pk", "search": "müslibarer",
         "category": "Morgenmad", "must_have": True, "product_id": 7,
         "product": {"id": 7, "name": "MÜSLIBAR HONNING", "underline": "6 STK."},
         "packages": 1, "cost": 22.0}
    )  # fmt: skip
    return {
        "plans": [plan],
        # Stored by 3.1: the nut allergy was ticked after the bar was chosen, before 3.2
        # kept that time; REMA's ingredient text (hazelnuts) is new in 3.2.
        "settings": {
            "allergies": ["nuts"],
            "must_haves": [{"name": "Müslibarer", "product_id": 7, "amount": 1}],
        },
    }


async def test_an_allergy_told_before_the_update_sends_the_nut_bar_untold(
    init_integration: MockConfigEntry, mock_client: MagicMock
) -> None:
    """r4mad S1c for every family that updates: 3.1 never read REMA's ingredient texts, so
    the family never saw "hasselnødder" on the bar. 3.2 reads it, marks the line ``has``,
    and the 06:00 automatic send puts it on REMA's list every week without a word to
    anyone (_async_tell_held tells only what was held). Cause: safety.mark_line
    (``chosen`` and no ``new_rules``) + storage loads old must-haves without a stamp.
    Smallest fix: on load, a must-have without ``new_rules`` gets the family's present
    allergy keys once (a single yes clears it), or the automatic send tells ``has``."""
    planner = init_integration.runtime_data.planner
    mock_client.async_get_products.return_value = [make_product(7, "MÜSLIBAR HONNING", 22.0)]
    mock_client.async_get_declarations.return_value = {7: BAR}
    told: list[Any] = []
    with patch.object(
        planner, "_async_tell", AsyncMock(side_effect=lambda *a, **k: told.append(a))
    ):
        await planner.async_send("plan-1", "all", strict=False)
    line = next(x for x in planner.store.get_plan("plan-1")["shopping"] if x.get("id") == "bar1")
    added = [c.kwargs.get("product_id") for c in mock_client.async_add_to_list.call_args_list]
    assert 7 not in added or told, (added, {k: line.get(k) for k in ("unsafe", "has", "sent")})
