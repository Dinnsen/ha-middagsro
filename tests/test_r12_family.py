"""r12: the shared family after r11 (8e76dea: family_old kept on disk until a join takes it
in; _Reader). Made-up data only. Proof tests fail on 8e76dea; guards pass."""

from __future__ import annotations

from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.middagsro import safety
from custom_components.middagsro.api import RemaError
from custom_components.middagsro.const import DOMAIN
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant

from .test_r11_family import _start, _stop, _written_by_321
from .test_store_selection import second_entry

__all__ = ["second_entry"]


def _choose(hass_storage: dict[str, Any], entry: MockConfigEntry) -> None:
    """3.2.1's selection: the chosen shop only (it never writes family/family_at)."""
    hass_storage.setdefault(
        f"{DOMAIN}.store_selection", {"version": 1, "minor_version": 1, "key": "x", "data": {}}
    )["data"] = {"entry_id": entry.entry_id}


async def _start_rema_bilka_down(hass: HomeAssistant, mock_client: Any, rema: Any, bilka: Any):
    """REMA starts; Bilka's login fails (robot check, network) before its store loads:
    ConfigEntryNotReady, retried later. Bilka's file is not touched."""
    down = MagicMock()
    down.async_login = AsyncMock(side_effect=RemaError("robot check"))
    await _start(hass, mock_client, rema)
    with patch("custom_components.middagsro.BilkaStoreClient", return_value=down):
        await hass.config_entries.async_setup(bilka.entry_id)
        await hass.async_block_till_done()
    assert rema.state is ConfigEntryState.LOADED
    assert bilka.state is ConfigEntryState.SETUP_RETRY


async def _upgrade_with_chosen_bilka_down(
    hass: HomeAssistant, hass_storage: dict[str, Any], mock_client: Any, rema: Any, bilka: Any
) -> None:
    """3.2.1 -> beta, Bilka chosen, one family (nuts, 100 %); Bilka can't log in."""
    for entry in (rema, bilka):
        await entry.runtime_data.store.async_save()
    await _stop(hass, rema, bilka)
    for entry in (rema, bilka):
        _written_by_321(hass_storage, entry, allergies=["nuts"], portion_percent=100)
    _choose(hass_storage, bilka)
    await _start_rema_bilka_down(hass, mock_client, rema, bilka)
    assert "nuts" in safety.allergy_keys(rema.runtime_data.store.settings)
    # On the beta, in the only shop set up: 150 %, and nuts was ticked by mistake.
    store = rema.runtime_data.store
    await store.async_set_settings({**store.settings, "portion_percent": 150, "allergies": []})
    assert store.settings["portion_percent"] == 150


async def test_shop_down_at_upgrade_its_old_mark_undoes_every_later_edit(
    hass: HomeAssistant,
    hass_storage: dict[str, Any],
    init_integration: MockConfigEntry,
    second_entry: MockConfigEntry,
    mock_client: Any,
) -> None:
    """Bilka (chosen) can't log in at the first start on the beta: its file, written by
    3.2.1, keeps family_old (storage.py:609) because only its own save clears it
    (storage.py:924) and _Reader never writes (store_selection.py:153-155). So at EVERY
    later join (each start, 4 per start) Bilka's 3.2.1 family counts as newer than any
    time kept (store_selection.py:199-203) and, being the chosen shop, is the base
    (:201): the family's edits on the beta (portion 150 %, a removed allergy) go back to
    3.2.1's at every restart, without a word. Beyond the documented allergy union: the
    portion is not an allergy.

    Smallest fix: an old mark counts only against what was kept before it. When a join
    takes it in, write the time in the selection (e.g. ``old_taken: {entry: at}``) and,
    for a shop whose mark was taken, read its disk family as (that time, family), not as
    old; or clear the mark by writing that shop's file from the join (only the two keys,
    family_old False and family_at)."""
    rema, bilka = init_integration, second_entry
    await _upgrade_with_chosen_bilka_down(hass, hass_storage, mock_client, rema, bilka)
    await _stop(hass, rema, bilka)

    await _start_rema_bilka_down(hass, mock_client, rema, bilka)
    settings = rema.runtime_data.store.settings
    try:
        assert settings["portion_percent"] == 150, settings["portion_percent"]
        assert "nuts" not in safety.allergy_keys(settings)
    finally:
        await _stop(hass, rema, bilka)


async def test_shop_down_at_upgrade_its_mark_never_clears_writes_at_every_start(
    hass: HomeAssistant,
    hass_storage: dict[str, Any],
    init_integration: MockConfigEntry,
    second_entry: MockConfigEntry,
    mock_client: Any,
) -> None:
    """Same start, nothing edited: every start rewrites REMA's file and the selection
    (each join takes a new time, newer_than), as long as Bilka can't log in (or is
    disabled: async_entries lists it, its file stays)."""
    rema, bilka = init_integration, second_entry
    await _upgrade_with_chosen_bilka_down(hass, hass_storage, mock_client, rema, bilka)
    await _stop(hass, rema, bilka)
    await _start_rema_bilka_down(hass, mock_client, rema, bilka)
    await _stop(hass, rema, bilka)

    writes: list[str] = []
    from homeassistant.helpers import storage  # noqa: PLC0415

    save = storage.Store.async_save

    async def counting(self: Any, data: Any) -> None:
        if self.key.endswith(".mealplans") or self.key.endswith("store_selection"):
            writes.append(self.key)
        await save(self, data)

    try:
        with patch.object(storage.Store, "async_save", counting):
            await _start_rema_bilka_down(hass, mock_client, rema, bilka)
        assert not writes, writes
    finally:
        await _stop(hass, rema, bilka)


async def test_shop_back_after_the_upgrade_brings_its_old_family_back(
    hass: HomeAssistant,
    hass_storage: dict[str, Any],
    init_integration: MockConfigEntry,
    second_entry: MockConfigEntry,
    mock_client: Any,
) -> None:
    """Bilka's login works again (its retry, or the next start): its load join sees its own
    3.2.1 file as old and as the chosen shop's (store_selection.py:201), so REMA's newer
    edits on the beta (portion 150 %) are replaced by the 3.2.1 family in both shops."""
    rema, bilka = init_integration, second_entry
    await _upgrade_with_chosen_bilka_down(hass, hass_storage, mock_client, rema, bilka)
    await _stop(hass, rema, bilka)

    await _start(hass, mock_client, rema, bilka)
    for entry in (rema, bilka):
        assert entry.runtime_data.store.settings["portion_percent"] == 150, entry.title
