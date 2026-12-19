"""r13: the shared family after r12 (005e502: old_taken, a fingerprint of each old file
taken in). Made-up data only. Proof tests: they fail on 005e502."""

from __future__ import annotations

from typing import Any

from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.middagsro import safety
from custom_components.middagsro.const import DOMAIN
from homeassistant.core import HomeAssistant

from .test_r11_family import _start, _stop, _written_by_321
from .test_r12_family import _choose, _start_rema_bilka_down
from .test_store_selection import second_entry

__all__ = ["second_entry"]


def _as_321_writes_it(hass_storage: dict[str, Any], entry: MockConfigEntry, **family: Any) -> None:
    """As _written_by_321, but as 3.2.1 really writes it: its clean_settings keeps only the
    keys of ITS DEFAULT_SETTINGS (storage.py at v3.2.1), and peanuts_ok is not one of them."""
    _written_by_321(hass_storage, entry, **family)
    hass_storage[f"{DOMAIN}.{entry.entry_id}.mealplans"]["data"]["settings"].pop("peanuts_ok", None)


async def test_shop_back_after_the_upgrade_real_321_file_brings_its_old_family_back(
    hass: HomeAssistant,
    hass_storage: dict[str, Any],
    init_integration: MockConfigEntry,
    second_entry: MockConfigEntry,
    mock_client: Any,
) -> None:
    """r12-3 with a file as 3.2.1 writes it (no peanuts_ok). Bilka (chosen) can't log in
    at the upgrade: REMA's join reads Bilka's file raw (_async_on_disk,
    store_selection.py:172 family_of(data["settings"])) and keeps that raw print in
    old_taken. On the beta the family sets 150 % and unticks nuts on REMA. When Bilka logs
    in again its own join prints its CLEANED settings (clean_settings adds peanuts_ok:
    False, storage.py:278-339): another print (:205), so it is old again, and as the
    chosen shop the base (:216): 100 % and nuts come back in both shops, no word.

    Smallest fix: print the same thing both ways: in _async_on_disk use
    family_of(clean_settings(data["settings"])) (or _print over clean_settings)."""
    rema, bilka = init_integration, second_entry
    for entry in (rema, bilka):
        await entry.runtime_data.store.async_save()
    await _stop(hass, rema, bilka)
    for entry in (rema, bilka):
        _as_321_writes_it(hass_storage, entry, allergies=["nuts"], portion_percent=100)
    _choose(hass_storage, bilka)
    await _start_rema_bilka_down(hass, mock_client, rema, bilka)
    store = rema.runtime_data.store
    await store.async_set_settings({**store.settings, "portion_percent": 150, "allergies": []})
    await _stop(hass, rema, bilka)

    await _start(hass, mock_client, rema, bilka)
    try:
        for entry in (rema, bilka):
            settings = entry.runtime_data.store.settings
            assert settings["portion_percent"] == 150, (entry.title, settings["portion_percent"])
    finally:
        await _stop(hass, rema, bilka)


async def test_step_back_family_put_back_as_it_was_at_the_upgrade_loses_the_allergy(
    hass: HomeAssistant,
    hass_storage: dict[str, Any],
    init_integration: MockConfigEntry,
    second_entry: MockConfigEntry,
    mock_client: Any,
) -> None:
    """3.2.1 -> beta with nuts (REMA chosen): the join keeps REMA's print in old_taken
    (store_selection.py:219). On the beta nuts is unticked (time T). Step back to 3.2.1,
    and there the family ticks nuts again: REMA's family is now exactly as at the upgrade.
    Forward to the beta: REMA's file is old (minor 1), but its print equals old_taken's
    (:204-206), so it counts as said nothing; the newest time is the selection's T
    without nuts (:207-210, :220), written over both shops. Both plan without nuts.

    Smallest fix: a taken mark must not outlive a step back. Keep with old_taken the
    time it was taken and drop it when the file is old again and its family_at is gone
    (an older Middagsro wrote it after), or clear old_taken[entry] once the shop's own
    save has written family_old False (it then can only be old again by an older
    Middagsro's write)."""
    rema, bilka = init_integration, second_entry
    for entry in (rema, bilka):
        await entry.runtime_data.store.async_save()
    await _stop(hass, rema, bilka)
    for entry in (rema, bilka):
        _written_by_321(hass_storage, entry, allergies=["nuts"])
    _choose(hass_storage, rema)
    await _start(hass, mock_client, rema, bilka)
    assert "nuts" in safety.allergy_keys(bilka.runtime_data.store.settings)
    # (r13 fix: no old_taken any more; an old file is written as this version's once.)
    store = rema.runtime_data.store
    await store.async_set_settings({**store.settings, "allergies": []})
    for entry in (rema, bilka):
        await entry.runtime_data.store.async_save()
    await _stop(hass, rema, bilka)

    # 3.2.1: REMA's file with nuts ticked again; Bilka's as the beta left it (3.2.1 edits
    # one shop at a time), both written by 3.2.1.
    _written_by_321(hass_storage, rema, allergies=["nuts"])
    _written_by_321(hass_storage, bilka)
    await _start(hass, mock_client, rema, bilka)
    try:
        for entry in (rema, bilka):
            settings = entry.runtime_data.store.settings
            assert "nuts" in safety.allergy_keys(settings), entry.title
    finally:
        await _stop(hass, rema, bilka)
