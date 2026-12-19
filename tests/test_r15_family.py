"""r15: the family lock (f868dcc). Made-up data only. Proof tests: they fail on f868dcc."""

from __future__ import annotations

import asyncio
from typing import Any

from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.middagsro import safety
from custom_components.middagsro.store_selection import selection
from homeassistant.core import HomeAssistant

from .test_store_selection import second_entry

__all__ = ["second_entry"]


async def test_two_phones_save_on_two_shops_one_allergy_is_lost(
    hass: HomeAssistant,
    init_integration: MockConfigEntry,
    second_entry: MockConfigEntry,
    hass_ws_client: Any,
) -> None:
    """Phone B on Bilka's page ticks gluten; phone A on REMA's page, at the same moment,
    changes only the portion size (both with ``base``, so "what another phone saved
    meanwhile stays", websocket.py:819-820).

    ws_settings builds ``merge_settings(store.settings, base, new)`` (websocket.py:825-829)
    BEFORE async_set_settings takes the family lock (storage.py:1039). B holds the lock
    while it writes and shares gluten into REMA (store_selection.async_share_family). A's
    merged dict, built from REMA's settings without gluten, then replaces them
    (storage.py:1053) with a newer family_at, and is shared to Bilka: gluten is gone in
    both shops. (On 8be67f9, without the lock, it fails too: B's share sends Bilka's
    settings as A's share left them. The lock alone does not make the two saves one.)

    Smallest fix: merge under the lock: pass (base, new) into async_set_settings (or a
    callable) and build the merged dict from self.settings after the lock is taken."""
    rema, bilka = init_integration, second_entry
    rema_store, bilka_store = rema.runtime_data.store, bilka.runtime_data.store
    assert "gluten" not in safety.allergy_keys(rema_store.settings)
    assert "gluten" not in safety.allergy_keys(bilka_store.settings)
    base_a, base_b = dict(rema_store.settings), dict(bilka_store.settings)

    entered, go = asyncio.Event(), asyncio.Event()
    real_save = bilka_store._store.async_save
    calls = 0

    async def slow_bilka_write(data: Any) -> None:
        nonlocal calls
        calls += 1
        if calls == 1:  # B's own write: the disk is slow for a moment
            entered.set()
            await go.wait()
        await real_save(data)

    bilka_store._store.async_save = slow_bilka_write  # type: ignore[method-assign]
    phone_a, phone_b = await hass_ws_client(hass), await hass_ws_client(hass)
    try:
        await phone_b.send_json(
            {
                "id": 1,
                "type": "middagsro/settings",
                "entry_id": bilka.entry_id,
                "base": base_b,
                "settings": {**base_b, "allergies": [*base_b.get("allergies", []), "gluten"]},
            }
        )
        async with asyncio.timeout(5):
            await entered.wait()
        await phone_a.send_json(
            {
                "id": 1,
                "type": "middagsro/settings",
                "entry_id": rema.entry_id,
                "base": base_a,
                "settings": {**base_a, "portion_percent": 125},
            }
        )
        for _ in range(20):
            await asyncio.sleep(0)
        go.set()
        async with asyncio.timeout(10):
            msg_b = await phone_b.receive_json()
            msg_a = await phone_a.receive_json()
        assert msg_b["success"], msg_b
        assert msg_a["success"], msg_a
        await hass.async_block_till_done()
    finally:
        bilka_store._store.async_save = real_save  # type: ignore[method-assign]

    assert rema_store.settings["portion_percent"] == 125
    family = selection(hass).data.get("family") or {}
    assert "gluten" in safety.allergy_keys(bilka_store.settings), bilka_store.settings["allergies"]
    assert "gluten" in safety.allergy_keys(rema_store.settings), rema_store.settings["allergies"]
    assert "gluten" in (family.get("allergies") or []), family


async def test_guard_one_phone_ticks_gluten_on_bilka_both_shops_have_it(
    hass: HomeAssistant,
    init_integration: MockConfigEntry,
    second_entry: MockConfigEntry,
    hass_ws_client: Any,
) -> None:
    """Guard: the same save alone reaches both shops (passes)."""
    rema, bilka = init_integration, second_entry
    base = dict(bilka.runtime_data.store.settings)
    phone = await hass_ws_client(hass)
    await phone.send_json(
        {
            "id": 1,
            "type": "middagsro/settings",
            "entry_id": bilka.entry_id,
            "base": base,
            "settings": {**base, "allergies": [*base.get("allergies", []), "gluten"]},
        }
    )
    assert (await phone.receive_json())["success"]
    for entry in (rema, bilka):
        assert "gluten" in safety.allergy_keys(entry.runtime_data.store.settings)
