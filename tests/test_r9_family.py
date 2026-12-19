"""r9: the family shared between shops (8a69509: family_at, newest wins). Made-up data only."""

from __future__ import annotations

from typing import Any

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


async def _start(hass: HomeAssistant, *entries: MockConfigEntry) -> None:
    await selection(hass).async_load()
    for entry in entries:
        assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


def _older_version_saves(
    hass_storage: dict[str, Any], entry: MockConfigEntry, **family: Any
) -> None:
    """3.2.1 / 3.1.6 (the stable releases, tags v3.2.1, v3.1.6) save the shop's store with
    their own keys: no ``family_at`` (git show v3.2.1:custom_components/middagsro/storage.py),
    and they never touch the selection's ``family``/``family_at`` (their store_selection
    writes it only as ``{**manager.data, ...}`` at a shop switch: kept as it was)."""
    stored = hass_storage[f"{DOMAIN}.{entry.entry_id}.mealplans"]
    stored["minor_version"] = 1  # an older Middagsro writes its own (Store minor_version 1)
    data = stored["data"]
    data["settings"] = {**data["settings"], **family}
    data.pop("family_at", None)
    data.pop("held", None)


async def test_back_from_the_stable_release_the_new_allergy_is_lost(
    hass: HomeAssistant,
    hass_storage: dict[str, Any],
    init_integration: MockConfigEntry,
) -> None:
    """One shop is enough. On the beta the family once changed something about themselves
    (here: koriander under avoid): REMA's store and the selection get family_at T
    (storage.py:1033-1037, store_selection.py:110-120). They go back to the stable release
    in HACS (3.2.1) and tick nuts there; 3.2.1 writes REMA's store without family_at and
    leaves the selection file alone. Back on the beta, async_join_family
    (store_selection.py:130-139) sees REMA ("", nuts) and the selection's copy (T, no nuts):
    the copy is "newest" and is written over REMA (:152-154). Nuts are gone without a word;
    REMA plans and sends with nuts.

    Smallest fix: a store written by an older version (no family_at, but set_up / a family
    that differs from the copy beside the shops) must win over the copy, e.g. bump the
    mealplans store's minor version in 3.2 so a store last written by 3.1/3.2.1 is known
    as newer than any family_at, or keep family_at inside ``settings`` (which every
    version writes back as it got it) and treat a store whose family differs from the
    copy but whose stamp is missing as the newest."""
    rema = init_integration
    store = rema.runtime_data.store
    await store.async_set_settings({**store.settings, "avoid_other": "koriander"})
    assert selection(hass).data.get("family_at")
    await _stop(hass, rema)

    _older_version_saves(hass_storage, rema, allergies=["nuts"])

    await _start(hass, rema)
    settings = rema.runtime_data.store.settings
    assert "nuts" in safety.allergy_keys(settings), settings.get("allergies")


async def test_two_shops_back_from_the_stable_release_the_new_allergy_is_lost(
    hass: HomeAssistant,
    hass_storage: dict[str, Any],
    init_integration: MockConfigEntry,
    second_entry: MockConfigEntry,
) -> None:
    """Same with REMA and Bilka: on 3.2.1 (no sharing there) the family ticks nuts on the
    shop the panel shows (REMA). Back on the beta Bilka's family_at and the selection's
    beat REMA's missing one: both shops lose nuts."""
    rema, bilka = init_integration, second_entry
    store = rema.runtime_data.store
    await store.async_set_settings({**store.settings, "avoid_other": "koriander"})
    await _stop(hass, rema, bilka)

    _older_version_saves(hass_storage, rema, allergies=["nuts"])

    await _start(hass, rema, bilka)
    assert "nuts" in safety.allergy_keys(rema.runtime_data.store.settings)
    assert "nuts" in safety.allergy_keys(bilka.runtime_data.store.settings)


async def test_guard_a_store_from_before_32_beside_a_new_shop_keeps_its_allergy(
    hass: HomeAssistant,
    hass_storage: dict[str, Any],
    init_integration: MockConfigEntry,
    second_entry: MockConfigEntry,
) -> None:
    """Guard: upgrade from 3.1 (no family_at anywhere, nuts on REMA, the chosen shop);
    Bilka is new and empty: REMA's family wins, both have nuts."""
    rema, bilka = init_integration, second_entry
    assert not rema.runtime_data.store.family_at
    await rema.runtime_data.store.async_save()
    await _stop(hass, rema, bilka)
    _older_version_saves(hass_storage, rema, allergies=["nuts"])
    if (bilka_store := hass_storage.get(f"{DOMAIN}.{bilka.entry_id}.mealplans")) is not None:
        bilka_store["data"]["settings"]["allergies"] = []
        bilka_store["data"].pop("family_at", None)
    sel = hass_storage.get(f"{DOMAIN}.store_selection", {}).get("data", {})
    sel.pop("family", None)
    sel.pop("family_at", None)
    await _start(hass, rema, bilka)
    assert "nuts" in safety.allergy_keys(rema.runtime_data.store.settings)
    assert "nuts" in safety.allergy_keys(bilka.runtime_data.store.settings)


async def test_a_send_due_at_the_start_goes_with_the_old_family(
    hass: HomeAssistant,
    hass_storage: dict[str, Any],
    init_integration: MockConfigEntry,
    mock_client: Any,
) -> None:
    """A start after the night: Bilka's 02:00 send is due (HA was off). Bilka's store loads
    and joins (storage.py:771), then its first refresh waits for the network
    (__init__.py:145). Meanwhile the family ticks nuts on REMA: Bilka is not loaded, so
    it gets nothing (store_selection.py:71-78). async_restore_sends (__init__.py:288) fires
    the due send at once (mealplan.py:2598-2601) while async_setup_entry still awaits
    (etilbud load, panel, platforms); the join that would bring nuts comes only after
    (__init__.py:309). The send runs with Bilka's family without nuts.

    Smallest fix: async_join_family before async_restore_sends (and every other start-up
    work that can send), or let _stores include a shop whose store has loaded (keep the
    store in hass.data at load), so a save reaches it while it starts."""
    import asyncio  # noqa: PLC0415
    from unittest.mock import patch  # noqa: PLC0415

    from pytest_homeassistant_custom_component.common import async_fire_time_changed  # noqa: PLC0415

    from custom_components.middagsro.bilka import BILKA_ID  # noqa: PLC0415
    from custom_components.middagsro.mealplan import MealPlanner  # noqa: PLC0415
    from custom_components.middagsro.storage import RemaPlanStore  # noqa: PLC0415
    from homeassistant.util import dt as dt_util  # noqa: PLC0415

    from .conftest import make_plan  # noqa: PLC0415

    rema = init_integration
    store = rema.runtime_data.store
    await store.async_set_settings({**store.settings, "avoid_other": "koriander"})
    bilka = MockConfigEntry(
        domain=DOMAIN, title="Bilka", unique_id="bilka-r9", data={"store": BILKA_ID}
    )
    bilka.add_to_hass(hass)
    load = RemaPlanStore.async_load
    send = MealPlanner.async_send
    seen: list[list[str]] = []

    async def start(self: Any) -> None:
        await load(self)
        if self.entry_id == bilka.entry_id:
            plan = make_plan("night", start=dt_util.now().date().isoformat())
            plan["send_at"] = "2026-10-14T00:05:00+00:00"  # due: HA was off at 02:00
            self.plans.insert(0, plan)
            # the family taps Gem on REMA while Bilka's first refresh waits
            await store.async_set_settings({**store.settings, "allergies": ["nuts"]})

    tell = MealPlanner.async_tell_interrupted

    async def next_await(self: Any) -> None:
        """The next await in async_setup_entry that reaches the disk (etilbud's Store, the
        panel): in Home Assistant the loop runs meanwhile, and the due timer fires (in the
        test the loop's clock is frozen, so it is fired by hand here)."""
        await tell(self)
        async_fire_time_changed(hass, dt_util.utcnow())
        for _ in range(20):
            await asyncio.sleep(0)

    async def sending(self: Any, *args: Any, **kwargs: Any) -> Any:
        if self.store.entry_id == bilka.entry_id:
            seen.append(sorted(safety.allergy_keys(self.store.settings)))
            return None
        return await send(self, *args, **kwargs)

    with (
        patch("custom_components.middagsro.BilkaStoreClient", return_value=mock_client),
        patch.object(RemaPlanStore, "async_load", start),
        patch.object(MealPlanner, "async_send", sending),
        patch.object(MealPlanner, "async_tell_interrupted", next_await),
    ):
        assert await hass.config_entries.async_setup(bilka.entry_id)
        await hass.async_block_till_done()
    assert "nuts" in safety.allergy_keys(store.settings)
    assert seen, "the due send never ran"
    assert all("nuts" in allergies for allergies in seen), seen
