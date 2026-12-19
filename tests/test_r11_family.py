"""r11: the family join after r10 (7f3eedb: _safe_union, _async_on_disk, PlanFile.older).
Made-up data only. Proof tests: they fail on 7f3eedb; guards pass."""

from __future__ import annotations

import contextlib
import copy
from typing import Any
from unittest.mock import patch

from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.middagsro import safety
from custom_components.middagsro.const import DOMAIN
from custom_components.middagsro.storage import RemaPlanStore
from custom_components.middagsro.store_selection import selection
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant

from .test_store_selection import second_entry

__all__ = ["second_entry"]


class PowerCut(BaseException):
    """The power goes: nothing after this point reaches the disk."""


async def _stop(hass: HomeAssistant, *entries: MockConfigEntry) -> None:
    for entry in entries:
        await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()


async def _start(hass: HomeAssistant, mock_client: Any, *entries: MockConfigEntry) -> None:
    hass.data.pop(f"{DOMAIN}_store_selection", None)
    await selection(hass).async_load()
    with patch("custom_components.middagsro.BilkaStoreClient", return_value=mock_client):
        for entry in entries:
            await hass.config_entries.async_setup(entry.entry_id)
            await hass.async_block_till_done()


def _written_by_321(hass_storage: dict[str, Any], entry: MockConfigEntry, **family: Any) -> None:
    """As r10: after a run of 3.2.1 a shop's file is minor 1, without family_at."""
    stored = hass_storage[f"{DOMAIN}.{entry.entry_id}.mealplans"]
    stored["minor_version"] = 1
    data = stored["data"]
    data["settings"] = {**data["settings"], **family}
    data.pop("family_at", None)
    data.pop("held", None)


async def _power_cut_at_the_joins_first_write(
    hass: HomeAssistant, hass_storage: dict[str, Any], mock_client: Any, *entries: MockConfigEntry
) -> dict[str, Any]:
    """The first start on the beta; the power goes when the join writes the joined family
    (its first async_set_settings). What is on the disk then is what the next start sees."""

    async def cut(self: Any, *args: Any, **kwargs: Any) -> Any:
        raise PowerCut

    with patch.object(RemaPlanStore, "async_set_settings", cut), contextlib.suppress(PowerCut):
        await _start(hass, mock_client, *entries)
    disk = copy.deepcopy(hass_storage)
    # Home Assistant is gone; it boots again with what is on the disk.
    for entry in entries:
        if entry.state is ConfigEntryState.SETUP_IN_PROGRESS:
            entry._async_set_state(hass, ConfigEntryState.NOT_LOADED, None)
    return disk


async def test_step_back_power_cut_after_the_migration_write_loses_the_allergy(
    hass: HomeAssistant,
    hass_storage: dict[str, Any],
    init_integration: MockConfigEntry,
    second_entry: MockConfigEntry,
    mock_client: Any,
) -> None:
    """Beta -> 3.2.1 (nuts ticked on REMA, the chosen shop; every file rewritten as minor 1)
    -> beta. At the start, REMA's PlanFile load (storage.py:691) is "migrated" by Home
    Assistant's Store, which SAVES the file at once as minor 2 (helpers/storage.py:460)
    with the data unchanged: no family_at, and the only mark that an older Middagsro wrote
    it (PlanFile.older, storage.py:607) lives in memory. The join's _async_on_disk does the
    same to Bilka's file (store_selection.py:149-152). The power goes before the join's
    first write (async_set_settings, store_selection.py:207). Next start: no file is minor 1,
    nothing is "old"; the selection's copy from before the step back (time T, no nuts)
    is the newest (:183-186) and is written over both shops. Both plan without nuts.

    Smallest fix: keep the mark on the disk, not in memory: PlanFile._async_migrate_func
    returns {**old_data, "family_old": True} for minor < 2 (the migration save then writes
    it), RemaPlanStore.async_load and _async_on_disk read ``data.get("family_old") or
    file.older``; the shop's own save after the join drops it."""
    rema, bilka = init_integration, second_entry
    store = rema.runtime_data.store
    await store.async_set_settings({**store.settings, "avoid_other": "koriander"})
    assert selection(hass).data.get("family_at")
    for entry in (rema, bilka):
        await entry.runtime_data.store.async_save()
    await _stop(hass, rema, bilka)
    _written_by_321(hass_storage, rema, allergies=["nuts"])
    _written_by_321(hass_storage, bilka, allergies=[])

    await _power_cut_at_the_joins_first_write(hass, hass_storage, mock_client, rema, bilka)
    assert hass_storage[f"{DOMAIN}.{rema.entry_id}.mealplans"]["minor_version"] == 2
    assert (
        "nuts"
        in hass_storage[f"{DOMAIN}.{rema.entry_id}.mealplans"]["data"]["settings"]["allergies"]
    )
    await _stop(hass, rema, bilka)

    await _start(hass, mock_client, rema, bilka)
    assert "nuts" in safety.allergy_keys(rema.runtime_data.store.settings)
    assert "nuts" in safety.allergy_keys(bilka.runtime_data.store.settings)


async def test_upgrade_power_cut_after_the_migration_write_loses_the_other_shops_allergy(
    hass: HomeAssistant,
    hass_storage: dict[str, Any],
    init_integration: MockConfigEntry,
    second_entry: MockConfigEntry,
    mock_client: Any,
) -> None:
    """The owner's own upgrade 3.2.1 -> 3.3.0b1, one family per shop: REMA (chosen) nuts,
    Bilka gluten (3.2.1 edits any shop by entry_id: websocket.py:131 at v3.2.1). Without a
    power cut the join gives both shops nuts and gluten (the documented union). With the
    power cut at the join's first write, both files are already minor 2 (the migration
    save); next start nothing is old, no time anywhere, so the chosen shop's family alone
    (store_selection.py:189-190): Bilka loses gluten without a word."""
    rema, bilka = init_integration, second_entry
    for entry in (rema, bilka):
        await entry.runtime_data.store.async_save()
    await _stop(hass, rema, bilka)
    _written_by_321(hass_storage, rema, allergies=["nuts"])
    _written_by_321(hass_storage, bilka, allergies=["gluten"])
    sel = hass_storage.setdefault(
        f"{DOMAIN}.store_selection", {"version": 1, "minor_version": 1, "key": "x", "data": {}}
    )
    sel["data"] = {"entry_id": rema.entry_id}  # 3.2.1 never writes family/family_at

    await _power_cut_at_the_joins_first_write(hass, hass_storage, mock_client, rema, bilka)
    await _stop(hass, rema, bilka)

    await _start(hass, mock_client, rema, bilka)
    for entry in (rema, bilka):
        keys = safety.allergy_keys(entry.runtime_data.store.settings)
        assert {"nuts", "gluten"} <= set(keys), (entry.title, keys)


async def test_guard_upgrade_without_power_cut_keeps_every_allergy_and_settles(
    hass: HomeAssistant,
    hass_storage: dict[str, Any],
    init_integration: MockConfigEntry,
    second_entry: MockConfigEntry,
    mock_client: Any,
) -> None:
    """Guard: the same upgrade without a power cut keeps nuts and gluten in both shops,
    and an ordinary second start writes no shop's file and not the selection (no wear,
    no loop)."""
    rema, bilka = init_integration, second_entry
    for entry in (rema, bilka):
        await entry.runtime_data.store.async_save()
    await _stop(hass, rema, bilka)
    _written_by_321(hass_storage, rema, allergies=["nuts"], allergies_other="sesam")
    _written_by_321(hass_storage, bilka, allergies=["gluten"], allergies_other="selleri")
    hass_storage.setdefault(
        f"{DOMAIN}.store_selection", {"version": 1, "minor_version": 1, "key": "x", "data": {}}
    )["data"] = {"entry_id": rema.entry_id}
    await _start(hass, mock_client, rema, bilka)
    for entry in (rema, bilka):
        settings = entry.runtime_data.store.settings
        assert {"nuts", "gluten"} <= set(safety.allergy_keys(settings))
        assert settings["allergies_other"] == "sesam; selleri", settings["allergies_other"]
    await _stop(hass, rema, bilka)

    writes: list[str] = []
    from homeassistant.helpers import storage  # noqa: PLC0415

    save = storage.Store.async_save

    async def counting(self: Any, data: Any) -> None:
        if self.key.endswith(".mealplans") or self.key.endswith("store_selection"):
            writes.append(self.key)
        await save(self, data)

    with patch.object(storage.Store, "async_save", counting):
        await _start(hass, mock_client, rema, bilka)
    assert not writes, writes


async def test_guard_upgrade_both_shops_start_together(
    hass: HomeAssistant,
    hass_storage: dict[str, Any],
    init_integration: MockConfigEntry,
    second_entry: MockConfigEntry,
    mock_client: Any,
) -> None:
    """Home Assistant sets up a domain's entries together (gather): the first start on the
    beta from 3.2.1 with both shops loading at once."""
    import asyncio  # noqa: PLC0415

    rema, bilka = init_integration, second_entry
    for entry in (rema, bilka):
        await entry.runtime_data.store.async_save()
    await _stop(hass, rema, bilka)
    _written_by_321(hass_storage, rema, allergies=["nuts"], allergies_other="sesam")
    _written_by_321(hass_storage, bilka, allergies=["gluten"], allergies_other="selleri")
    hass_storage.setdefault(
        f"{DOMAIN}.store_selection", {"version": 1, "minor_version": 1, "key": "x", "data": {}}
    )["data"] = {"entry_id": rema.entry_id}
    hass.data.pop(f"{DOMAIN}_store_selection", None)
    await selection(hass).async_load()
    with patch("custom_components.middagsro.BilkaStoreClient", return_value=mock_client):
        await asyncio.gather(*(hass.config_entries.async_setup(e.entry_id) for e in (rema, bilka)))
        await hass.async_block_till_done()
    for entry in (rema, bilka):
        settings = entry.runtime_data.store.settings
        assert {"nuts", "gluten"} <= set(safety.allergy_keys(settings))
        assert settings["allergies_other"] == "sesam; selleri", settings["allergies_other"]
        disk = hass_storage[f"{DOMAIN}.{entry.entry_id}.mealplans"]["data"]
        assert disk.get("family_at") == entry.runtime_data.store.family_at
        assert {"nuts", "gluten"} <= set(disk["settings"]["allergies"]), disk["settings"]
