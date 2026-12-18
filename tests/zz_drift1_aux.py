"""drift1 helpers (temporary)."""

from __future__ import annotations

import copy
from typing import Any

from custom_components.middagsro import etilbud as et
from custom_components.middagsro.inventory import inventory
from tests.sim import family as fs


async def restart(world: fs.World, hass_storage: Any, snap: Any) -> None:
    storage, (items, rows) = copy.deepcopy(snap)
    hass = world.hass
    hass_storage.clear()
    hass_storage.update(storage)
    world.rema.items = items
    world.site.rows.clear()
    world.site.rows.update(rows)
    shared = et.etilbud_list(hass)
    shared.data = copy.deepcopy((storage.get("middagsro.etilbud") or {}).get("data") or shared.data)
    shared.items = []
    hass.data.pop(fs._EMPTIED, None)
    await inventory(hass).async_load()
    assert await hass.config_entries.async_reload(world.entry.entry_id)
    await hass.async_block_till_done()


async def open_store(world: fs.World, hass_storage: Any, old: dict[str, Any]) -> None:  # noqa: F811
    hass, entry = world.hass, world.entry
    for key in [k for k in hass_storage if entry.entry_id in k]:
        del hass_storage[key]
    for key, value in copy.deepcopy(old["storage"]).items():
        hass_storage[key.replace("ENTRY", entry.entry_id)] = value
    items = [fs.ShoppingListItem(**{k: v for k, v in i.items() if k != "raw"}) for i in old["items"]]
    if not isinstance(world.rema, fs.LocalList):
        world.rema.items = items
        world.rema.next = max([i.id for i in items if i.id < 2000], default=0) + 1
    world.site.rows.clear()
    world.site.rows.update({7: [], 8: []} | {int(k): v for k, v in copy.deepcopy(old["rows"]).items()})
    shared = et.etilbud_list(hass)
    token = shared.data.get("token")
    shared.data = {**(old["storage"].get("middagsro.etilbud", {}).get("data") or {}), "token": token,
                   "list_id": 7, "list_name": "Familien", "email": "familie@example.com"}  # fmt: skip
    shared.items = []
    inventory(hass).data = copy.deepcopy((old["storage"].get("middagsro.freezer_inventory") or {}).get("data") or {"items": [], "consumed": []})
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    if isinstance(world.rema, fs.LocalList):
        world.rema.client = entry.runtime_data.client
    from unittest.mock import AsyncMock  # noqa: PLC0415

    world.planner.chains.async_offers = AsyncMock(return_value=[])


