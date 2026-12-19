"""r14: the shared family after r13 (8be67f9: _async_take_in, no fingerprints).
Made-up data only. Proof tests: they fail on 8be67f9."""

from __future__ import annotations

import asyncio
from datetime import timedelta
from typing import Any
from unittest.mock import patch

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed

from custom_components.middagsro import safety, store_selection
from custom_components.middagsro.store_selection import selection
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from .test_r11_family import _start, _stop
from .test_r12_family import _start_rema_bilka_down
from .test_r13_family import _as_321_writes_it
from .test_store_selection import second_entry

__all__ = ["second_entry"]


async def test_edit_while_a_join_reads_a_down_shops_file_is_undone(
    hass: HomeAssistant,
    hass_storage: dict[str, Any],
    init_integration: MockConfigEntry,
    second_entry: MockConfigEntry,
    mock_client: Any,
) -> None:
    """Bilka can't log in (SETUP_RETRY), so every REMA join reads Bilka's file
    (store_selection.py:209-213, an executor read). async_join_family builds ``seen`` for
    the shops set up and takes ``saved = selection(hass).data`` BEFORE that await
    (:197-207). The family ticks nuts on REMA in between (async_set_settings -> T2,
    _async_remember REPLACES selection.data, :110). The join goes on with what it read
    before: newest = T1 without nuts (:214-217), written over REMA (:236-240, family_at T1)
    and remembered (:248). REMA plans and sends without nuts; the selection says T1, so no
    later join brings nuts back.

    Smallest fix: read the disk shops first, then build ``seen`` and ``saved``
    synchronously after the last await; and before writing, check that
    selection(hass).data["family_at"] (and each shop's family_at) is still what was read,
    else join again (or hold selection.lock in both the join and async_share_family)."""
    rema, bilka = init_integration, second_entry
    for entry in (rema, bilka):
        await entry.runtime_data.store.async_save()
    await _stop(hass, rema, bilka)
    await _start_rema_bilka_down(hass, mock_client, rema, bilka)
    store = rema.runtime_data.store
    assert "nuts" not in safety.allergy_keys(store.settings)

    real = store_selection._async_on_disk
    entered, go = asyncio.Event(), asyncio.Event()

    async def slow_read(hass_: HomeAssistant, entry_id: str) -> Any:
        entered.set()
        await go.wait()  # the down shop's file is read in the executor
        return await real(hass_, entry_id)

    with patch.object(store_selection, "_async_on_disk", slow_read):
        # The join 1 s after REMA's setup (__init__.py:319-325).
        async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=2))
        for _ in range(50):
            if entered.is_set():
                break
            await asyncio.sleep(0)
        assert entered.is_set()
        # (r14 fix: the save waits for the join that holds the family's lock.)
        save = hass.async_create_task(
            store.async_set_settings({**store.settings, "allergies": ["nuts"]})
        )
        await asyncio.sleep(0)
        go.set()
        await save
        assert "nuts" in safety.allergy_keys(store.settings)
        await hass.async_block_till_done()

    try:
        assert "nuts" in safety.allergy_keys(store.settings), store.settings["allergies"]
        assert "nuts" in (selection(hass).data.get("family") or {}).get("allergies", [])
    finally:
        await _stop(hass, rema, bilka)


@pytest.mark.xfail(
    strict=True,
    reason="By design (harm 5): a file from an older Middagsro can't say how new it is, so"
    " an allergy the beta knew is kept and asked about once; untick it again on the beta.",
)
async def test_allergy_removed_on_321_comes_back_one_shop(
    hass: HomeAssistant,
    hass_storage: dict[str, Any],
    init_integration: MockConfigEntry,
    mock_client: Any,
) -> None:
    """Union side effect (harm 5). One shop. On the beta nuts and 'svampe' (avoid_other) are
    set (selection: T, nuts). Step back to 3.2.1: the family unticks nuts and clears the
    text. Forward: REMA's file is old, it is the chosen shop, so the base, but the union
    always adds the newest timed family (store_selection.py:224-225), the selection's
    from BEFORE the step back: nuts and 'svampe' come back. Every dish already chosen waits
    for a yes again (note_new_rules), with no word why.

    Smallest fix: keep the union, but tell it: a notice naming what was added from another
    shop / the earlier version (or: with only the chosen shop old and no other shop,
    leave the newest out)."""
    rema = init_integration
    store = rema.runtime_data.store
    await store.async_set_settings(
        {**store.settings, "allergies": ["nuts"], "avoid_other": "svampe"}
    )
    assert selection(hass).data.get("family_at")
    await _stop(hass, rema)
    _as_321_writes_it(hass_storage, rema, allergies=[], avoid_other="")

    await _start(hass, mock_client, rema)
    try:
        settings = rema.runtime_data.store.settings
        assert "nuts" not in safety.allergy_keys(settings), settings["allergies"]
        assert not settings["avoid_other"], settings["avoid_other"]
    finally:
        await _stop(hass, rema)


async def test_guard_disabled_old_shop_taken_in_once_then_no_writes(
    hass: HomeAssistant,
    hass_storage: dict[str, Any],
    init_integration: MockConfigEntry,
    second_entry: MockConfigEntry,
    mock_client: Any,
) -> None:
    """Guard: Bilka turned off under 3.2.1 (its file minor 1, gluten). The first start on
    the beta takes it in once (union in REMA, Bilka's file written as this version's); a
    second start writes nothing."""
    from homeassistant.config_entries import ConfigEntryDisabler  # noqa: PLC0415
    from homeassistant.helpers import storage  # noqa: PLC0415

    rema, bilka = init_integration, second_entry
    for entry in (rema, bilka):
        await entry.runtime_data.store.async_save()
    await hass.config_entries.async_set_disabled_by(bilka.entry_id, ConfigEntryDisabler.USER)
    await _stop(hass, rema)
    _as_321_writes_it(hass_storage, rema, allergies=["nuts"])
    _as_321_writes_it(hass_storage, bilka, allergies=["gluten"])
    await _start(hass, mock_client, rema)
    assert {"nuts", "gluten"} <= set(safety.allergy_keys(rema.runtime_data.store.settings))
    await _stop(hass, rema)
    writes: list[str] = []
    save = storage.Store.async_save

    async def counting(self: Any, data: Any) -> None:
        if self.key.endswith(".mealplans") or self.key.endswith("store_selection"):
            writes.append(self.key)
        await save(self, data)

    with patch.object(storage.Store, "async_save", counting):
        await _start(hass, mock_client, rema)
        async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=2))
        await hass.async_block_till_done()
    assert not writes, writes
    await _stop(hass, rema)
