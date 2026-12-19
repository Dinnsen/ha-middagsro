"""Round 2, drift2: the one lock per planner (lock.py)."""

from __future__ import annotations

import asyncio
from datetime import timedelta
from typing import Any

import pytest

from custom_components.middagsro import etilbud as et
from custom_components.middagsro.lock import PlanLock
from homeassistant.core import callback
from homeassistant.helpers.event import async_call_later
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import async_fire_time_changed
from tests.sim.test_family import october, world  # noqa: F401
from tests.test_drift_findings import Case, case  # noqa: F401
from tests.test_etilbud import site  # noqa: F401

from . import drift as z


async def test_l1_a_timer_set_while_held_gets_in_and_stays_in(hass: Any) -> None:
    """Something scheduled while a command holds the lock (HA timers copy the context:
    the eTilbudsavis debouncer, async_call_later) passes the lock "as the same command"
    if it fires before that command ends, and is still inside when the next command
    gets the lock: two at once."""
    lock = PlanLock()
    inside: list[str] = []
    both: list[list[str]] = []
    go = asyncio.Event()

    async def job() -> None:
        async with lock:
            inside.append("job")
            await go.wait()
            both.append(list(inside))
            inside.remove("job")

    async def first() -> None:
        async with lock:
            @callback
            def fire(_now: Any) -> None:
                hass.async_create_task(job())

            async_call_later(hass, 1, fire)
            async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=2))
            for _ in range(20):
                await asyncio.sleep(0)

    async def second() -> None:
        async with lock:
            inside.append("second")
            go.set()
            for _ in range(20):
                await asyncio.sleep(0)
            inside.remove("second")

    await first()
    await second()
    await hass.async_block_till_done()
    assert both == [["job"]], f"inside together: {both}"


@pytest.mark.parametrize("world", ["lidl"], indirect=True)
async def test_l2_etilbud_follow_up_passes_the_lock(case: Case) -> None:
    """The real path: a command notifies (a line was taken off eTilbudsavis) and then waits
    more than 2 s for a shop. The debounced eTilbudsavis follow-up starts in that command's
    context, so it skips the planner's lock, and it is still reading and writing the plans
    when the next command holds the lock."""
    await case.at("etilbud")
    case.tap.start()
    w = case.w
    planner = w.planner
    shared = et.etilbud_list(w.hass)
    assert shared.ready
    shared._behind = lambda: True  # type: ignore[method-assign]  # e.g. an orphan
    log: list[str] = []
    real_sync = shared._async_sync

    async def sync() -> None:
        log.append("follow-up in")
        for _ in range(3000):  # reading eTilbudsavis takes a while
            if "next command in" in log:
                break
            await asyncio.sleep(0)
        await real_sync()
        log.append("follow-up out")

    # What the debouncer waited for before the command: done (2 s of quiet before it).
    for seconds in (3, 6):  # its run, then its cooldown
        async_fire_time_changed(w.hass, dt_util.utcnow() + timedelta(seconds=seconds))
        await w.hass.async_block_till_done()
    shared._async_sync = sync  # type: ignore[method-assign]
    slow_shop = asyncio.Event()

    async def command() -> None:
        async with planner._send_lock:
            planner._notify()
            async_fire_time_changed(w.hass, dt_util.utcnow() + timedelta(seconds=9))
            await slow_shop.wait()

    one = asyncio.ensure_future(command())
    for _ in range(100):
        await asyncio.sleep(0)
    slow_shop.set()
    await one

    async def other() -> None:
        async with planner._send_lock:
            log.append("next command in")
            for _ in range(50):
                await asyncio.sleep(0)
            log.append("next command out")

    await other()
    for _ in range(1000):
        await asyncio.sleep(0)
    await w.hass.async_block_till_done()
    print("LOG", log)
    assert "follow-up in" in log, log
    assert log.index("follow-up out") < log.index("next command in"), log


@pytest.mark.parametrize("world", ["rema"], indirect=True)
async def test_l3_every_tap_waits_for_etilbud(case: Case) -> None:
    """A REMA family that also has eTilbudsavis: its 5-minute poll holds every planner's
    lock while it waits for eTilbudsavis (up to 20 s a call). Writing "Spiser ude" on a
    day, which has nothing to do with eTilbudsavis, waits for it."""
    table = await case.at("draft")
    w = case.w
    case.tap.start(pause_at=0)
    poll = z.start_any(w, "~poll", *z.jobs(w)["~poll"])
    assert await z.spin(case.tap.paused.is_set)
    assert case.tap.names[-1] == "site.async_items"  # eTilbudsavis is slow to answer
    text = z.start_any(w, "x", *table["text"])
    answered = await z.spin(lambda: text.answer is not None, 3000)
    case.tap.go.set()
    assert await z.spin(lambda: poll.answer is not None and text.answer is not None)
    assert answered, "the day's text waited for eTilbudsavis"


@pytest.mark.parametrize("world", ["rema"], indirect=True)
async def test_l4_every_tap_waits_for_the_ai(case: Case) -> None:
    """One phone reads a cookbook photo ("Scan opskrift": the AI may take minutes, up to
    AI_TIMEOUT = 300 s) or writes a day's recipe again. It changes no plan, but it holds the
    plan lock: the other phone's "Spiser ude", and the nightly send, wait for the AI."""
    from unittest.mock import patch  # noqa: PLC0415

    from custom_components.middagsro import websocket as ws  # noqa: PLC0415

    table = await case.at("draft")
    w = case.w
    case.tap.start()
    ai = asyncio.Event()

    async def slow_scan(_planner: Any, _photos: list[str]) -> dict[str, Any]:
        await ai.wait()
        return {"name": "Kogebogens boller"}

    with patch.object(ws, "async_scan", slow_scan):
        scan = z.start_any(w, "x", "recipes/scan", {"photos": ["x"]})
        for _ in range(50):
            await asyncio.sleep(0)
        text = z.start_any(w, "x", *table["text"])
        answered = await z.spin(lambda: text.answer is not None, 3000)
        ai.set()
        assert await z.spin(lambda: scan.answer is not None and text.answer is not None)
    assert answered, "the day's text waited for the AI"
