"""r16: settings merged under the family lock (2809302). Made-up data only."""

from __future__ import annotations

import asyncio
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.middagsro import safety
from custom_components.middagsro.storage import merge_settings
from custom_components.middagsro.store_selection import async_join_family, selection
from homeassistant.core import HomeAssistant

from .test_store_selection import second_entry

__all__ = ["second_entry"]


def _slow_first_write(store: Any) -> tuple[asyncio.Event, asyncio.Event, Any]:
    entered, go = asyncio.Event(), asyncio.Event()
    real = store._store.async_save
    calls = 0

    async def slow(data: Any) -> None:
        nonlocal calls
        calls += 1
        if calls == 1:
            entered.set()
            await go.wait()
        await real(data)

    store._store.async_save = slow
    return entered, go, real


async def _send(client: Any, entry: MockConfigEntry, base: dict | None, settings: dict) -> None:
    msg: dict[str, Any] = {"id": 1, "type": "middagsro/settings", "entry_id": entry.entry_id}
    msg["settings"] = settings
    if base is not None:
        msg["base"] = base
    await client.send_json(msg)


async def _spin() -> None:
    for _ in range(30):
        await asyncio.sleep(0)


async def test_three_phones_two_shops_every_change_stays(
    hass: HomeAssistant, init_integration, second_entry, hass_ws_client
) -> None:
    """B (Bilka) ticks gluten, slow disk; A (REMA) portions; C (REMA) ticks egg; all stale base."""
    rema, bilka = init_integration, second_entry
    rs, bs = rema.runtime_data.store, bilka.runtime_data.store
    base_r, base_b = dict(rs.settings), dict(bs.settings)
    entered, go, real = _slow_first_write(bs)
    a, b, c = await hass_ws_client(hass), await hass_ws_client(hass), await hass_ws_client(hass)
    try:
        await _send(b, bilka, base_b, {**base_b, "allergies": [*base_b["allergies"], "gluten"]})
        async with asyncio.timeout(5):
            await entered.wait()
        await _send(a, rema, base_r, {**base_r, "portion_percent": 125})
        await _send(c, rema, base_r, {**base_r, "allergies": [*base_r["allergies"], "egg"]})
        await _spin()
        go.set()
        async with asyncio.timeout(20):
            for client in (b, a, c):
                assert (await client.receive_json())["success"]
        await hass.async_block_till_done()
    finally:
        bs._store.async_save = real
    family = selection(hass).data.get("family") or {}
    for s in (rs.settings, bs.settings, family):
        assert {"gluten", "egg"} <= set(s["allergies"]), s["allergies"]
        assert s["portion_percent"] == 125


async def test_two_phones_one_shop_both_stay(
    hass: HomeAssistant, init_integration, second_entry, hass_ws_client
) -> None:
    rema, bilka = init_integration, second_entry
    rs, bs = rema.runtime_data.store, bilka.runtime_data.store
    base = dict(rs.settings)
    entered, go, real = _slow_first_write(rs)
    a, b = await hass_ws_client(hass), await hass_ws_client(hass)
    try:
        await _send(a, rema, base, {**base, "allergies": [*base["allergies"], "nuts"]})
        async with asyncio.timeout(5):
            await entered.wait()
        await _send(b, rema, base, {**base, "portion_percent": 150})
        await _spin()
        go.set()
        async with asyncio.timeout(20):
            assert (await a.receive_json())["success"]
            assert (await b.receive_json())["success"]
    finally:
        rs._store.async_save = real
    for s in (rs.settings, bs.settings):
        assert "nuts" in s["allergies"] and s["portion_percent"] == 150


async def test_join_while_two_shops_save(
    hass: HomeAssistant, init_integration, second_entry, hass_ws_client
) -> None:
    """A join queued between two saves on two shops: nothing lost, no hang."""
    rema, bilka = init_integration, second_entry
    rs, bs = rema.runtime_data.store, bilka.runtime_data.store
    base_r, base_b = dict(rs.settings), dict(bs.settings)
    entered, go, real = _slow_first_write(bs)
    a, b = await hass_ws_client(hass), await hass_ws_client(hass)
    try:
        await _send(b, bilka, base_b, {**base_b, "allergies": [*base_b["allergies"], "gluten"]})
        async with asyncio.timeout(5):
            await entered.wait()
        join = hass.async_create_task(async_join_family(hass, rema.entry_id, rs))
        await _spin()
        await _send(a, rema, base_r, {**base_r, "allergies_other": "kiwi"})
        await _spin()
        go.set()
        async with asyncio.timeout(20):
            assert (await b.receive_json())["success"]
            assert (await a.receive_json())["success"]
            await join
        await hass.async_block_till_done()
    finally:
        bs._store.async_save = real
    for s in (rs.settings, bs.settings, selection(hass).data["family"]):
        assert "gluten" in s["allergies"] and s["allergies_other"] == "kiwi", s
    assert "own:kiwi" in safety.allergy_keys(bs.settings)


async def test_cancelled_or_failing_save_frees_the_lock(
    hass: HomeAssistant, init_integration, second_entry
) -> None:
    rs, bs = init_integration.runtime_data.store, second_entry.runtime_data.store
    entered, go, real = _slow_first_write(bs)
    try:
        first = hass.async_create_task(
            bs.async_set_settings(lambda now: {**now, "allergies": ["gluten"]})
        )
        async with asyncio.timeout(5):
            await entered.wait()
        waiting = hass.async_create_task(
            rs.async_set_settings(lambda now: {**now, "portion_percent": 50})
        )
        await _spin()
        waiting.cancel()
        go.set()
        async with asyncio.timeout(10):
            await first
            with pytest.raises(asyncio.CancelledError):
                await waiting

        def boom(now: dict) -> dict:
            raise ValueError("x")

        with pytest.raises(ValueError):
            await rs.async_set_settings(boom)
        assert not selection(hass).family_lock.locked()
        async with asyncio.timeout(10):
            await rs.async_set_settings(lambda now: {**now, "portion_percent": 150})
    finally:
        bs._store.async_save = real
    assert bs.settings["allergies"] == ["gluten"] == rs.settings["allergies"]
    assert bs.settings["portion_percent"] == 150


async def test_callable_without_share_and_dict_callers(
    hass: HomeAssistant, init_integration, second_entry
) -> None:
    rs, bs = init_integration.runtime_data.store, second_entry.runtime_data.store
    out = await rs.async_set_settings(lambda now: {**now, "peanuts_ok": True}, share=False)
    assert out["peanuts_ok"] and not bs.settings["peanuts_ok"]
    out = await rs.async_set_settings({**rs.settings, "allergies": ["fish"]})
    assert bs.settings["allergies"] == ["fish"]


async def test_follow_and_receipts_still_run(
    hass: HomeAssistant, init_integration, hass_ws_client
) -> None:
    entry = init_integration
    planner, store = entry.runtime_data.planner, entry.runtime_data.store
    follow = AsyncMock(wraps=planner.async_follow)
    planner.async_follow = follow
    receipts = entry.runtime_data.receipts
    fake = MagicMock()
    fake.async_request_refresh = AsyncMock()
    entry.runtime_data.receipts = fake
    try:
        base = dict(store.settings)
        client = await hass_ws_client(hass)
        await _send(client, entry, base, {**base, "book_receipts": True, "allergies": ["egg"]})
        async with asyncio.timeout(10):
            msg = await client.receive_json()
        assert msg["success"], msg
        assert msg["result"]["book_receipts"] and msg["result"]["allergies"] == ["egg"]
        follow.assert_awaited_once()
        fake.async_request_refresh.assert_awaited_once()
    finally:
        entry.runtime_data.receipts = receipts
        del planner.async_follow


async def test_two_phones_write_own_allergy_text_at_once(
    hass: HomeAssistant, init_integration, second_entry, hass_ws_client
) -> None:
    """Same field: phone A writes "kiwi", phone B "mango" in the own-allergy text, from the
    same empty base. merge_settings (storage.py:578-579) lets the later one win: "kiwi" is
    no allergy any more anywhere, and phone A was told its save succeeded."""
    rema, bilka = init_integration, second_entry
    rs, bs = rema.runtime_data.store, bilka.runtime_data.store
    base_r, base_b = dict(rs.settings), dict(bs.settings)
    assert base_r["allergies_other"] == "" == base_b["allergies_other"]
    entered, go, real = _slow_first_write(bs)
    a, b = await hass_ws_client(hass), await hass_ws_client(hass)
    try:
        await _send(a, bilka, base_b, {**base_b, "allergies_other": "kiwi"})
        async with asyncio.timeout(5):
            await entered.wait()
        await _send(b, rema, base_r, {**base_r, "allergies_other": "mango"})
        await _spin()
        go.set()
        async with asyncio.timeout(20):
            assert (await a.receive_json())["success"]
            assert (await b.receive_json())["success"]
    finally:
        bs._store.async_save = real
    for s in (rs.settings, bs.settings):
        keys = safety.allergy_keys(s)
        assert "own:mango" in keys and "own:kiwi" in keys, keys


def test_merge_rules_strings_both_stay() -> None:
    """Guard: two phones add a different rule (list of str): both stay."""
    base = {"rules": []}
    now = merge_settings(base, base, {"rules": ["a"]})
    assert merge_settings(now, base, {"rules": ["b"]})["rules"] == ["b", "a"]
