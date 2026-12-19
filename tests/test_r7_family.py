"""r7: the family's allergy is lost when the first-installed shop comes back after a start
where it could not load (shop down, login expired)."""

from __future__ import annotations

from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.middagsro import safety
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant

from .test_store_selection import second_entry

__all__ = ["second_entry"]

NUTS = {"allergies": ["nuts"]}


async def test_a_shop_coming_back_late_wipes_the_allergy_ticked_while_it_was_away(
    hass: HomeAssistant,
    init_integration: MockConfigEntry,
    second_entry: MockConfigEntry,
    mock_client: object,
) -> None:
    """REMA installed first, Bilka later; the family never switched (no chosen shop in
    store_selection). One morning REMA doesn't load (its server down: retried later). The
    panel shows Bilka (websocket._entry: the first *loaded* entry). The family ticks a nut
    allergy there: shared only with loaded shops (store_selection._stores). REMA loads
    again: async_join_family takes REMA as "the chosen" (first installed,
    store_selection.py:101) and *gives* its old family - no allergy - to Bilka. The nut
    allergy is gone from every shop; plans and sends run without it.

    Fix: a shop that joins never gives its family away unless it is the shop the family
    saw (keep the last shop whose settings were saved, ``selection.data["family_from"]``),
    or join takes the newest saved family (a stamp on every settings save)."""
    rema, bilka = init_integration, second_entry
    assert await hass.config_entries.async_unload(rema.entry_id)
    await hass.async_block_till_done()
    assert rema.state is ConfigEntryState.NOT_LOADED
    store = bilka.runtime_data.store
    await store.async_set_settings({**store.settings, **NUTS})  # the panel's settings page
    assert "nuts" in safety.allergy_keys(store.settings)
    assert await hass.config_entries.async_setup(rema.entry_id)  # mock_client patches it
    await hass.async_block_till_done()
    assert "nuts" in safety.allergy_keys(bilka.runtime_data.store.settings), (
        bilka.runtime_data.store.settings.get("allergies")
    )
    assert "nuts" in safety.allergy_keys(rema.runtime_data.store.settings)
