"""Round 2, drift2: the one lock per planner (lock.py)."""

from __future__ import annotations

import asyncio
from datetime import timedelta
from typing import Any

import pytest
from pytest_homeassistant_custom_component.common import async_fire_time_changed

from custom_components.middagsro import etilbud as et
from custom_components.middagsro.lock import PlanLock
from homeassistant.core import callback
from homeassistant.helpers.event import async_call_later
from homeassistant.util import dt as dt_util
from tests.sim.test_family import october, world  # noqa: F401
from tests.test_drift_findings import Case, case  # noqa: F401
from tests.test_etilbud import site  # noqa: F401

from . import drift as z


async def test_l1_a_timer_set_while_held_waits_its_turn(hass: Any) -> None:
    """Something scheduled while a command holds the lock (HA timers and tasks copy the
    command's context: the eTilbudsavis debouncer, async_call_later) is no part of that
    command: it waits like anyone else, and is never inside with another command."""
    lock = PlanLock()
    inside: list[str] = []
    seen: list[list[str]] = []

    async def stay(name: str) -> None:
        inside.append(name)
        for _ in range(20):
            await asyncio.sleep(0)
        seen.append(list(inside))
        inside.remove(name)

    async def job() -> None:
        async with lock:
            await stay("job")

    async def first() -> None:
        async with lock:

            @callback
            def fire(_now: Any) -> None:
                hass.async_create_task(job())

            async_call_later(hass, 1, fire)
            async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=2))
            for _ in range(20):
                await asyncio.sleep(0)
            assert inside == []  # the job waits for this command

    async def second() -> None:
        async with lock:
            await stay("second")

    await first()
    await second()
    await hass.async_block_till_done()
    assert sorted(seen) == [["job"], ["second"]]
    assert not lock.locked()


async def test_l1_what_the_holder_awaits_goes_straight_through() -> None:
    """The tasks a command gathers (also a gather in a gather) are the command: they don't
    wait for its lock."""
    lock = PlanLock()

    async def inner() -> bool:
        async with lock:
            return lock.held_here()

    async with lock:
        found = await asyncio.wait_for(asyncio.gather(inner(), asyncio.gather(inner())), 1)
    assert found == [True, [True]]
    assert not lock.locked()
    assert not lock.held_here()


@pytest.mark.parametrize("world", ["lidl"], indirect=True)
async def test_l2_etilbud_follow_up_takes_its_own_turn(case: Case) -> None:  # noqa: F811
    """The real path: a command notifies (a line was taken off eTilbudsavis) and then waits
    more than 2 s for a shop. The debounced eTilbudsavis follow-up starts in that command's
    context; it reads eTilbudsavis without the planner's lock, and changes the plans only
    with the lock, never while another command holds it."""
    await case.at("etilbud")
    case.tap.start()
    w = case.w
    planner = w.planner
    shared = et.etilbud_list(w.hass)
    assert shared.ready
    shared._behind = lambda: True  # type: ignore[method-assign]  # e.g. an orphan
    log: list[str] = []
    real_apply = shared._async_apply

    async def apply(remote: dict[str, dict[str, Any]]) -> None:
        log.append("follow-up in")
        for _ in range(50):
            await asyncio.sleep(0)
        await real_apply(remote)
        log.append("follow-up out")

    # What the debouncer waited for before the command: done (2 s of quiet before it).
    for seconds in (3, 6):  # its run, then its cooldown
        async_fire_time_changed(w.hass, dt_util.utcnow() + timedelta(seconds=seconds))
        await w.hass.async_block_till_done()
    shared._async_apply = apply  # type: ignore[method-assign]
    slow_shop = asyncio.Event()

    async def command() -> None:
        async with planner._send_lock:
            planner._notify()
            async_fire_time_changed(w.hass, dt_util.utcnow() + timedelta(seconds=9))
            for _ in range(2000):  # as long as eTilbudsavis takes to answer, and more
                if log:
                    break
                await asyncio.sleep(0)
            assert "follow-up in" not in log  # it waits for this command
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
    assert "follow-up out" in log, log
    apart = log.index("follow-up out") < log.index("next command in") or log.index(
        "follow-up in"
    ) > log.index("next command out")
    assert apart, log


@pytest.mark.parametrize("world", ["rema"], indirect=True)
async def test_l3_every_tap_waits_for_etilbud(case: Case) -> None:  # noqa: F811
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
async def test_l4_every_tap_waits_for_the_ai(case: Case) -> None:  # noqa: F811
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


@pytest.mark.parametrize("world", ["rema"], indirect=True)
async def test_l5_every_tap_waits_for_the_retry(case: Case) -> None:  # noqa: F811
    """Something waits for REMA (a deleted item it didn't take off). The 20-minute retry
    asks REMA first, without the lock: while REMA is slow to answer, a tap doesn't wait."""
    table = await case.at("sent")
    answer = await case.do(table["delete sent"], fail_at=0, until_end=True)
    assert answer["success"]
    w = case.w
    case.tap.start(pause_at=0)
    retry = asyncio.ensure_future(w.planner.async_retry_lists())
    assert await z.spin(case.tap.paused.is_set)
    text = z.start_any(w, "x", *table["text"])
    answered = await z.spin(lambda: text.answer is not None, 3000)
    case.tap.go.set()
    await retry
    assert answered, "the day's text waited for REMA"
    assert "unlisting" not in w.store.latest_plan  # REMA answered: taken off
