"""r10: the family shared between shops after r9 (8809181: minor version 2, family_old).
Made-up data only. Proof tests: they fail on aa5b38c."""

from __future__ import annotations

from typing import Any
from unittest.mock import patch

from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.middagsro import safety
from custom_components.middagsro.const import DOMAIN
from custom_components.middagsro.store_selection import selection
from homeassistant.core import HomeAssistant

from .test_store_selection import second_entry

__all__ = ["second_entry"]


async def _stop(hass: HomeAssistant, *entries: MockConfigEntry) -> None:
    for entry in entries:
        assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()


async def _start(hass: HomeAssistant, mock_client: Any, *entries: MockConfigEntry) -> None:
    """Home Assistant starts; the shops are set up one after another in the given order."""
    hass.data.pop(f"{DOMAIN}_store_selection", None)
    await selection(hass).async_load()
    with patch("custom_components.middagsro.BilkaStoreClient", return_value=mock_client):
        for entry in entries:
            await hass.config_entries.async_setup(entry.entry_id)
            await hass.async_block_till_done()


def _written_by_321(hass_storage: dict[str, Any], entry: MockConfigEntry, **family: Any) -> None:
    """3.2.1 loads the beta's file (minor 2), and Home Assistant's Store rewrites it at once
    as minor 1 (helpers/storage.py: a minor mismatch is "migrated" and saved at load), so
    after a run of 3.2.1 every shop's file is minor 1. 3.2.1 keeps no family_at, and its
    family is per shop (it shares nothing; the panel edits the chosen shop)."""
    stored = hass_storage[f"{DOMAIN}.{entry.entry_id}.mealplans"]
    stored["minor_version"] = 1
    data = stored["data"]
    data["settings"] = {**data["settings"], **family}
    data.pop("family_at", None)
    data.pop("held", None)


def _selection_by_321(hass_storage: dict[str, Any], chosen: str, *, beta_before: bool) -> None:
    sel = hass_storage.setdefault(
        f"{DOMAIN}.store_selection", {"version": 1, "minor_version": 1, "key": "x", "data": {}}
    )
    sel["data"]["entry_id"] = chosen
    if not beta_before:  # 3.2.1 never writes family / family_at
        sel["data"].pop("family", None)
        sel["data"].pop("family_at", None)


async def _two_shops_from_321(
    hass: HomeAssistant,
    hass_storage: dict[str, Any],
    rema: MockConfigEntry,
    bilka: MockConfigEntry,
    *,
    beta_before: bool,
) -> None:
    for entry in (rema, bilka):
        await entry.runtime_data.store.async_save()
    await _stop(hass, rema, bilka)
    # The panel shows REMA (the chosen shop); on 3.2.1 the family ticked nuts there.
    # Bilka keeps the family as copied at the last shop switch, without nuts.
    _written_by_321(hass_storage, rema, allergies=["nuts"])
    _written_by_321(hass_storage, bilka, allergies=[])
    _selection_by_321(hass_storage, rema.entry_id, beta_before=beta_before)


async def test_first_start_on_the_beta_chosen_shop_first_loses_its_allergy(
    hass: HomeAssistant,
    hass_storage: dict[str, Any],
    init_integration: MockConfigEntry,
    second_entry: MockConfigEntry,
    mock_client: Any,
) -> None:
    """The owner's upgrade 3.2.1 -> 3.3.0b1, REMA (chosen, nuts) and Bilka (no nuts). REMA
    is set up first: it is old, so its family (nuts) wins and its family_old is cleared
    (store_selection.py:139). Bilka comes next: old = [Bilka] only, the chosen shop is
    no longer "old", so ``entry_id if entry_id in old`` picks Bilka (:136) and its family
    without nuts is written over REMA with a newer time. Both shops plan without nuts."""
    rema, bilka = init_integration, second_entry
    await _two_shops_from_321(hass, hass_storage, rema, bilka, beta_before=False)
    await _start(hass, mock_client, rema, bilka)
    assert "nuts" in safety.allergy_keys(rema.runtime_data.store.settings)
    assert "nuts" in safety.allergy_keys(bilka.runtime_data.store.settings)


async def test_back_to_321_and_forward_again_loses_the_allergy(
    hass: HomeAssistant,
    hass_storage: dict[str, Any],
    init_integration: MockConfigEntry,
    second_entry: MockConfigEntry,
    mock_client: Any,
) -> None:
    """Beta -> 3.2.1 (rewrites every file as minor 1 at load; nuts ticked on REMA, the
    chosen shop) -> beta. Same order as the owner's list: REMA first, then Bilka."""
    rema, bilka = init_integration, second_entry
    store = rema.runtime_data.store
    await store.async_set_settings({**store.settings, "avoid_other": "koriander"})
    assert bilka.runtime_data.store.family_at
    await _two_shops_from_321(hass, hass_storage, rema, bilka, beta_before=True)
    await _start(hass, mock_client, rema, bilka)
    assert "nuts" in safety.allergy_keys(rema.runtime_data.store.settings)
    assert "nuts" in safety.allergy_keys(bilka.runtime_data.store.settings)
