"""Every open panel hears of a change made on another phone."""

from __future__ import annotations

from datetime import timedelta

from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed
from pytest_homeassistant_custom_component.typing import WebSocketGenerator

from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util


async def test_the_other_phone_is_told(
    hass: HomeAssistant, init_integration: MockConfigEntry, hass_ws_client: WebSocketGenerator
) -> None:
    """Phone A deletes the plan; phone B's open panel is told at once (only that something
    changed: it reads its own state then), not 60 s later when it comes back."""
    phone_a, phone_b = await hass_ws_client(hass), await hass_ws_client(hass)
    await phone_b.send_json({"id": 1, "type": "middagsro/subscribe", "changed_only": True})
    assert (await phone_b.receive_json())["success"]
    assert (await phone_b.receive_json())["event"] == {"changed": True}

    await phone_a.send_json({"id": 1, "type": "middagsro/plan/delete", "plan_id": "plan-1"})
    assert (await phone_a.receive_json())["success"]
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=1))
    assert (await phone_b.receive_json())["event"] == {"changed": True}
