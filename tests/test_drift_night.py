"""One change at a time (lock.py), each shop row's own answer, Danish errors, a full disk,
administrators' commands and the turn of the year."""

from __future__ import annotations

import asyncio
from datetime import date, timedelta
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.middagsro import mealplan as mp
from custom_components.middagsro.api import (
    RemaApiError,
    RemaAuthError,
    RemaConnectionError,
    RemaNoListError,
    ShoppingList,
    ShoppingListItem,
)
from custom_components.middagsro.lock import PlanLock
from custom_components.middagsro.messages import shop_danish
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.storage import Store
from homeassistant.util.file import WriteError

# ------------------------------------------------------------------ the lock


async def test_one_command_at_a_time() -> None:
    """Another command waits; the same command (and what it starts) goes straight on."""
    lock = PlanLock()
    order: list[str] = []

    go = asyncio.Event()

    async def other() -> None:
        await go.wait()
        async with lock:
            order.append("other")

    waiting = asyncio.ensure_future(other())  # another command, started on its own
    async with lock:
        go.set()
        async with lock:  # the same command, deeper down
            order.append("inner")
        helper = asyncio.ensure_future(_take(lock, order))  # started by the command
        await helper
        await asyncio.sleep(0)
        assert not waiting.done()
        order.append("outer")
    await waiting
    assert order == ["inner", "helper", "outer", "other"]
    assert not lock.locked()


async def _take(lock: PlanLock, order: list[str]) -> None:
    async with lock:
        order.append("helper")


async def test_a_task_left_behind_waits() -> None:
    """A task the command started, still running after it, waits like any other."""
    lock = PlanLock()
    go = asyncio.Event()
    took: list[bool] = []

    async def later() -> None:
        await go.wait()
        async with lock:
            took.append(lock.held_here())

    async with lock:
        behind = asyncio.ensure_future(later())
    async with lock:
        go.set()
        await asyncio.sleep(0)
        await asyncio.sleep(0)
        assert not took  # the second command holds it now
    await behind
    assert took == [True]


# ------------------------------------------------------------------ each row's answer


def _list(*rows: tuple[int, int | None, str, int, bool]) -> ShoppingList:
    return ShoppingList(
        id=1,
        name="Indkøb",
        items=[
            ShoppingListItem(
                id=i, name=n, bought=b, amount=a, product_id=p, underline=None, price=None,
                is_on_discount=False,
            )
            for i, p, n, a, b in rows
        ],
    )  # fmt: skip


async def test_rows_say_what_happened(
    hass: HomeAssistant, init_integration: MockConfigEntry
) -> None:
    """A write that fails halfway: the rows done before say so, the rest say nothing; each
    row is noted (``until``) before the first write, and a new try looks before it writes."""
    coordinator = init_integration.runtime_data.shopping_list
    client = coordinator.client
    client.async_get_primary_list = AsyncMock(
        return_value=_list((1, 10, "MÆLK", 3, False), (2, 20, "SMØR", 1, False))
    )
    client.async_update_item = AsyncMock()
    client.async_delete_items = AsyncMock(side_effect=RemaApiError("HTTP 503", 503))
    noted: list[Any] = []

    async def note(items: list[dict[str, Any]]) -> None:
        noted.append([dict(i) for i in items])

    items = [{"product_id": 10, "amount": 1}, {"product_id": 20, "amount": 1}]
    with pytest.raises(RemaApiError):
        await coordinator.async_take_items(items, note)
    assert [i.get("state") for i in items] == ["off", None]
    assert [i["until"] for i in noted[0]] == [2, 0]
    # Again, after the answer was lost (the list has 2 already): nothing written.
    client.async_get_primary_list = AsyncMock(return_value=_list((1, 10, "MÆLK", 2, False)))
    client.async_update_item.reset_mock()
    again = [{"product_id": 10, "amount": 1, "until": 2}, {"product_id": 20, "until": 0}]
    await coordinator.async_take_items(again)
    assert [i["state"] for i in again] == ["off", "off"]
    client.async_update_item.assert_not_called()


async def test_wanted_totals_before_the_first_write(
    hass: HomeAssistant, init_integration: MockConfigEntry
) -> None:
    """``want``: how many of it the list should have once each item is there."""
    coordinator = init_integration.runtime_data.shopping_list
    client = coordinator.client
    client.async_get_primary_list = AsyncMock(return_value=_list((1, 10, "MÆLK", 2, False)))
    client.async_add_to_list = AsyncMock()
    seen: list[list[int]] = []

    async def note(items: list[dict[str, Any]]) -> None:
        seen.append([i["want"] for i in items])
        assert not client.async_add_to_list.called

    items = [{"product_id": 10, "amount": 1}, {"name": "Persille", "amount": 2}]
    await coordinator.async_add_items(items, None, note)
    assert seen == [[3, 2]]


# ------------------------------------------------------------------ Danish for the family


@pytest.mark.parametrize(
    ("err", "said"),
    [
        (RemaApiError("POST /v2/x returned HTTP 503: <!DOCTYPE html>", 503), "svarer ikke"),
        (RemaApiError('POST /v2/x returned HTTP 422: {"error": 1}', 422), "tog ikke imod"),
        (RemaConnectionError("Could not reach REMA 1000: timeout"), "REMA 1000 svarer ikke"),
        (RemaAuthError("Token refresh gave no access token"), "nyt login"),
        (RemaNoListError("The account has no shopping lists"), "ingen indkøbsliste"),
        (RemaApiError("Vælg en BilkaToGo-vare til alle ingredienser"), "Vælg en BilkaToGo"),
    ],
)
def test_every_shop_error_in_danish(err: Exception, said: str) -> None:
    """No English, no web page, no status for the family; what it was is in the log."""
    text = shop_danish(err)  # type: ignore[arg-type]
    assert said in text
    assert "HTTP" not in text and "<" not in text and "{" not in text


# ------------------------------------------------------------------ a full disk


async def test_a_full_disk_is_told(hass: HomeAssistant, init_integration: MockConfigEntry) -> None:
    """Home Assistant only logs it: Middagsro says it, so nobody thinks it was kept."""
    store = init_integration.runtime_data.store
    with (
        patch.object(Store, "_async_write_data", AsyncMock(side_effect=WriteError("No space"))),
        pytest.raises(HomeAssistantError) as err,
    ):
        await store.async_save()
    assert err.value.translation_key == "not_saved"
    await store.async_save()  # room again


# ------------------------------------------------------------------ who may


async def test_logins_are_for_administrators(
    hass: HomeAssistant,
    init_integration: MockConfigEntry,
    hass_ws_client: Any,
    hass_read_only_access_token: str,
) -> None:
    """Logins, logging out and the shop are an administrator's; the family plans."""
    client = await hass_ws_client(hass, hass_read_only_access_token)
    for n, (kind, extra) in enumerate(
        [
            ("receipt_login/add", {"email": "a@example.com", "password": "x"}),
            ("etilbud/logout", {}),
            ("store/switch", {"target_entry_id": "x", "action": "new"}),
        ],
        1,
    ):
        await client.send_json({"id": n, "type": f"middagsro/{kind}", **extra})
        answer = await client.receive_json()
        assert not answer["success"] and answer["error"]["code"] == "unauthorized", kind
    await client.send_json({"id": 9, "type": "middagsro/state"})
    assert (await client.receive_json())["success"]


# ------------------------------------------------------------------ the turn of the year


@pytest.mark.parametrize(
    ("first", "title"),
    [
        (date(2026, 12, 27), "Madplan uge 53"),  # 2026 has a week 53
        (date(2027, 1, 3), "Madplan uge 1"),
        (date(2027, 12, 26), "Madplan uge 52"),
        (date(2026, 3, 29), "Madplan uge 14"),  # summer time begins that night
    ],
)
def test_week_numbers(first: date, title: str) -> None:
    """Sunday to saturday plans are named after their monday's ISO week."""
    assert mp.plan_title([first + timedelta(days=n) for n in range(7)]) == title


def test_reads_wait_for_nothing() -> None:
    """The panel's reads never wait for a change on its way; logins are guarded."""
    from custom_components.middagsro import websocket as ws  # noqa: PLC0415

    assert {"state", "subscribe", "plan"} <= ws._READS
    assert {"receipt_login/add", "receipt_login/remove", "etilbud/logout"} <= ws._ADMIN
    assert not ({"send", "day/clear", "plan/line", "list/move"} & ws._READS)


async def test_several_accounts(hass: HomeAssistant) -> None:
    """Following the shared list waits for a change in any account; a command that follows
    it itself holds its own account's lock and waits for no other (no deadlock)."""
    from contextlib import AsyncExitStack  # noqa: PLC0415
    from types import SimpleNamespace  # noqa: PLC0415

    from custom_components.middagsro.etilbud import etilbud_list  # noqa: PLC0415

    entries = [
        SimpleNamespace(entry_id=e, runtime_data=SimpleNamespace(planner=SimpleNamespace(
            _send_lock=PlanLock())))
        for e in ("b", "a")
    ]  # fmt: skip
    shared = etilbud_list(hass)
    lock_a, lock_b = (
        entries[1].runtime_data.planner._send_lock,
        entries[0].runtime_data.planner._send_lock,
    )
    with patch.object(hass.config_entries, "async_loaded_entries", return_value=entries):
        go = asyncio.Event()

        async def poll() -> None:
            await go.wait()
            async with AsyncExitStack() as stack:
                await shared._async_lock_plans(stack)
                assert lock_a.held_here() and lock_b.held_here()

        waiting = asyncio.ensure_future(poll())  # the timer's own task
        async with lock_b:
            go.set()
            for _ in range(5):
                await asyncio.sleep(0)
            assert not waiting.done()  # a change in account b is on its way
        await waiting
        async with lock_a, AsyncExitStack() as stack:  # a command in account a
            await asyncio.wait_for(shared._async_lock_plans(stack), 1)
            assert not lock_b.locked()
