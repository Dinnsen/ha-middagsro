"""r8: the family as last saved (selection.data["family"], 00c1af0) against the shops' own
saves. Made-up data only."""

from __future__ import annotations

import contextlib
from typing import Any
from unittest.mock import patch

from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.middagsro import safety
from custom_components.middagsro.store_selection import selection
from homeassistant.core import HomeAssistant

from .test_store_selection import second_entry

__all__ = ["second_entry"]


async def _restart(hass: HomeAssistant, *entries: MockConfigEntry) -> None:
    """Home Assistant stops and starts: every shop and the selection read from disk."""
    for entry in entries:
        assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    await selection(hass).async_load()
    for entry in entries:
        assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


async def test_power_cut_between_the_shop_save_and_the_family_save_loses_the_allergy(
    hass: HomeAssistant,
    hass_storage: dict[str, Any],
    init_integration: MockConfigEntry,
    second_entry: MockConfigEntry,
    mock_client: object,
) -> None:
    """The family once changed something (the household size): selection.data["family"]
    is written. Later they tick nuts on Bilka. async_set_settings writes Bilka's store
    (storage.py:1021), then async_share_family writes the selection (store_selection.py:85,
    _async_remember :93-97). The power goes between the two writes (or the second write
    fails: disk full). At the start, async_join_family (store_selection.py:105-110) takes the
    *older* saved family over Bilka's own newer one: the nut allergy is gone in every shop,
    without a word.

    Smallest fix: write the selection's family first (before the shop's own save), or stamp
    the family with a time in both the shop's store and the selection and let the newest
    win at join."""
    rema, bilka = init_integration, second_entry
    store = bilka.runtime_data.store
    await store.async_set_settings({**store.settings, "avoid_other": "koriander"})
    assert selection(hass).data.get("family", {}).get("avoid_other") == "koriander"

    async def cut(*_: Any, **__: Any) -> None:
        return None  # never reached the disk

    with patch.object(selection(hass).store, "async_save", side_effect=cut):
        await store.async_set_settings({**store.settings, "allergies": ["nuts"]})
    assert "nuts" in safety.allergy_keys(store.settings)
    await _restart(hass, rema, bilka)
    have = bilka.runtime_data.store.settings.get("allergies")
    assert "nuts" in safety.allergy_keys(bilka.runtime_data.store.settings), have
    assert "nuts" in safety.allergy_keys(rema.runtime_data.store.settings)


async def test_a_failed_family_save_leaves_the_other_shop_without_the_allergy(
    hass: HomeAssistant,
    hass_storage: dict[str, Any],
    init_integration: MockConfigEntry,
    second_entry: MockConfigEntry,
    mock_client: object,
) -> None:
    """Same, without a restart: the selection's write raises (disk full, read-only), so
    async_share_family stops before the loop over the other shops (store_selection.py:86).
    Bilka has nuts; REMA, one tap away in the panel, plans and sends without them."""
    rema, bilka = init_integration, second_entry
    store = bilka.runtime_data.store

    async def full(*_: Any, **__: Any) -> None:
        raise OSError(28, "No space left on device")

    with (
        patch.object(selection(hass).store, "async_save", side_effect=full),
        contextlib.suppress(OSError),
    ):
        await store.async_set_settings({**store.settings, "allergies": ["nuts"]})
    assert "nuts" in safety.allergy_keys(store.settings)
    assert "nuts" in safety.allergy_keys(rema.runtime_data.store.settings), (
        rema.runtime_data.store.settings.get("allergies")
    )


async def test_the_family_saved_beside_the_shops_survives_a_shop_removed_and_added(
    hass: HomeAssistant,
    hass_storage: dict[str, Any],
    init_integration: MockConfigEntry,
    second_entry: MockConfigEntry,
    mock_client: object,
) -> None:
    """Guard: nuts ticked on Bilka; Bilka removed; REMA restarted: REMA keeps nuts."""
    rema, bilka = init_integration, second_entry
    store = bilka.runtime_data.store
    await store.async_set_settings({**store.settings, "allergies": ["nuts"]})
    assert await hass.config_entries.async_remove(bilka.entry_id)
    await hass.async_block_till_done()
    await _restart(hass, rema)
    assert "nuts" in safety.allergy_keys(rema.runtime_data.store.settings)


async def test_guard_without_the_cut_the_restart_keeps_the_allergy(
    hass: HomeAssistant,
    hass_storage: dict[str, Any],
    init_integration: MockConfigEntry,
    second_entry: MockConfigEntry,
    mock_client: object,
) -> None:
    """Control for the cut above: both writes reach the disk, nuts survive the start."""
    rema, bilka = init_integration, second_entry
    store = bilka.runtime_data.store
    await store.async_set_settings({**store.settings, "avoid_other": "koriander"})
    await store.async_set_settings({**store.settings, "allergies": ["nuts"]})
    await _restart(hass, rema, bilka)
    assert "nuts" in safety.allergy_keys(bilka.runtime_data.store.settings)
    assert "nuts" in safety.allergy_keys(rema.runtime_data.store.settings)


async def test_settings_saved_while_another_shop_is_still_starting_never_reach_it(
    hass: HomeAssistant,
    hass_storage: dict[str, Any],
    init_integration: MockConfigEntry,
    mock_client: Any,
) -> None:
    """A start: REMA is up, the panel is open on it. Bilka is still starting: its store has
    loaded and joined the family (storage.py:765-767), but its first refresh (network,
    __init__.py:143) isn't done, so it is not a *loaded* entry yet. The family ticks nuts on
    REMA now: async_share_family reaches only loaded shops (store_selection.py:71-76), and
    Bilka finishes setting up with the family as it was. Bilka plans and sends without the
    nut allergy until the next start.

    Smallest fix: a shop that finishes setting up compares itself with
    selection.data["family"] once more (at the end of async_setup_entry), or _stores takes
    every entry with a store, loaded or not."""
    from custom_components.middagsro.bilka import BILKA_ID  # noqa: PLC0415
    from custom_components.middagsro.const import DOMAIN  # noqa: PLC0415
    from custom_components.middagsro.storage import RemaPlanStore  # noqa: PLC0415

    rema = init_integration
    store = rema.runtime_data.store
    await store.async_set_settings({**store.settings, "avoid_other": "koriander"})
    bilka = MockConfigEntry(
        domain=DOMAIN, title="Bilka", unique_id="bilka-r8", data={"store": BILKA_ID}
    )
    bilka.add_to_hass(hass)
    load = RemaPlanStore.async_load

    async def slow_start(self: Any) -> None:
        await load(self)
        if self.entry_id == bilka.entry_id:  # the family taps Gem on REMA meanwhile
            await store.async_set_settings({**store.settings, "allergies": ["nuts"]})

    with (
        patch("custom_components.middagsro.BilkaStoreClient", return_value=mock_client),
        patch.object(RemaPlanStore, "async_load", slow_start),
    ):
        assert await hass.config_entries.async_setup(bilka.entry_id)
        await hass.async_block_till_done()
    assert "nuts" in safety.allergy_keys(store.settings)
    assert "nuts" in safety.allergy_keys(bilka.runtime_data.store.settings), (
        bilka.runtime_data.store.settings.get("allergies")
    )
