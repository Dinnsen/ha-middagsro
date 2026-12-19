"""Shops that fail once, two commands at the same time, and the power going, for REMA 1000,
Lidl (a list kept here, and eTilbudsavis), Bilka and Nemlig (a webshop's basket).

Afterwards the shops' lists must be as if nothing went wrong: nothing LOST, nothing TWICE.
Small by default (a few commands and moments); ``DRIFT_FULL=1`` runs every command at every
call in every state (several minutes for each shop; FAMILY_SHOPS picks the shops).
"""

from __future__ import annotations

import copy
import os
from typing import Any
from unittest.mock import AsyncMock

import pytest

from custom_components.middagsro import etilbud as et
from custom_components.middagsro.api import RemaApiError
from custom_components.middagsro.inventory import inventory
from tests.sim import family as fs
from tests.sim.test_family import october, world  # noqa: F401
from tests.test_etilbud import site  # noqa: F401

from . import drift as z

FULL = os.environ.get("DRIFT_FULL") == "1"
ONLY = set(filter(None, os.environ.get("DRIFT_ONLY", "").split(",")))  # with FULL: just these
# Not judged: the family's own item put straight on the shop's list (a tap that is told it
# failed is tapped again), emptying (what couldn't be taken off is told in the answer), and
# deleting the plan (what was sent stays on the shop's list on purpose).
NOT_JUDGED = {"list add", "empty", "empty bought", "delete plan"}
WRITES = (*z.WRITES, *z.SITE_WRITES, "async_set_amount", "POST", "PATCH")

FAULTS = {
    "draft": ["send all"],
    "sent": ["clear day", "delete sent", "have sent", "packs"],
    "etilbud": ["clear day", "move to shop"],
}
PAIRS = {"draft": [("send all", "clear day"), ("~update", "text")], "sent": [("clear day", "sync")]}
POWER = {"draft": ["~send due"], "sent": ["clear day", "move to etilbud"]}


async def _wrong(w: fs.World) -> str:
    w.dirty, w.dirty_rows = set(), False
    try:
        w.check_shops()
    except fs.Broken as err:
        return f"{err.code}:{err.detail}"
    return ""


def _shops(facts: dict[str, Any]) -> dict[str, int]:
    return {**facts["shop"], **{f"s {k}": v for k, v in facts["site"].items()}}


def _diff(have: dict[str, int], want: dict[str, int]) -> dict[str, tuple[int, int]]:
    return {
        k: (have.get(k, 0), want.get(k, 0))
        for k in {*have, *want}
        if have.get(k, 0) != want.get(k, 0)
    }


async def _at(w: fs.World, storage: Any, state: str) -> z.Tap:
    await w.reset()
    for action in z.STATES[state]:
        await w.act(action)
    return z.Tap(w, storage)


def _points(calls: list[str], writes_only: bool) -> list[int]:
    """The first, middle and last call of each kind (small: the first write of each kind)."""
    seen: dict[str, list[int]] = {}
    for n, name in enumerate(calls):
        seen.setdefault(name, []).append(n)
    if writes_only:
        return sorted(v[0] for k, v in seen.items() if k.removeprefix("site.") in WRITES)
    return sorted({j for v in seen.values() for j in (v[0], v[len(v) // 2], v[-1])})


def _names(table: dict[str, Any], small: list[str]) -> list[str]:
    every = [n for n in table if not ONLY or n in ONLY]
    return [n for n in (every if FULL else small) if n in table and n not in NOT_JUDGED]


@pytest.mark.parametrize("state", list(z.STATES) if FULL else list(FAULTS))
async def test_every_call_fails_once(world: fs.World, hass_storage: Any, state: str) -> None:  # noqa: F811
    """A shop that doesn't answer, answers 504 or loses the answer of what it did; then the
    family tries again, and the next change comes with every shop answering."""
    tap = await _at(world, hass_storage, state)
    kept = tap.keep()
    bad: list[str] = []
    for name in _names(z.commands(world), FAULTS.get(state, [])):
        await tap.back(kept)
        kind, msg = z.commands(world)[name]
        tap.start()
        ok = await z.call(world, kind, **msg)
        calls = list(tap.names)
        await z.settle(world)
        want, base = z.facts(world), await _wrong(world)
        said_first = None if ok["success"] else ok["error"]["message"]
        for n in _points(calls, not FULL):
            write = calls[n].removeprefix("site.") in WRITES
            modes = ["fails", "gone", *(["done", "done+gone"] if write else [])]
            if calls[n] in ("POST", "PATCH"):
                modes.append("done504")
            for mode in modes if FULL else modes[::2]:
                await tap.back(kept)
                tap.start(
                    fail_at=n,
                    after=mode.startswith("done"),
                    until_end=mode.endswith("gone"),
                    error=(lambda _t: RemaApiError("HTTP 504", 504)) if mode == "done504" else None,
                )
                got = await z.call(world, kind, **msg)
                tap.start()
                await z.settle(world)
                said = None if got["success"] else got["error"]["message"]
                if said is not None and said != said_first:
                    await z.call(world, kind, **msg)  # the family tries again
                    await z.settle(world)
                if world.store.latest_plan:
                    await z.call(world, "plan/sync", plan_id=world.store.latest_plan["id"])
                    await z.settle(world)
                where = f"{state} | {name} | {calls[n]}#{n} {mode} | said: {said}"
                if (wrong := await _wrong(world)) and wrong != base:
                    bad.append(f"{where} | {wrong}")
                end = z.facts(world)
                if diff := _diff(_shops(end), _shops(want)):
                    bad.append(f"DIFF | {where} | (has, should) {diff}")
                if end["days"] != want["days"]:
                    bad.append(f"DAYS | {where}")
    assert not bad, "\n".join(bad)


def _flat(facts: dict[str, Any]) -> dict[str, Any]:
    return {
        **{f"shop {k}": v for k, v in facts["shop"].items()},
        **{f"site {k}": v for k, v in facts["site"].items()},
        **{f"line {n}{' (ude)' if s else ''}": 1 for n, _p, s in facts["lines"]},
        **{f"packs {n}": p for n, p, _s in facts["lines"]},
        **{f"day {d}": n for d, n in facts["days"]},
    }


def _shops_of(flat: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in flat.items() if k.startswith(("shop ", "site "))}


@pytest.mark.parametrize("state", list(z.STATES) if FULL else list(PAIRS))
async def test_two_at_once(world: fs.World, hass_storage: Any, state: str) -> None:  # noqa: F811
    """The second command comes while the first waits for a shop (two phones, the nightly
    jobs): what is left is as if one had come after the other."""
    tap = await _at(world, hass_storage, state)
    kept = tap.keep()

    def table() -> dict[str, Any]:
        return {**z.commands(world), **z.jobs(world)}

    fixed = table()  # both orders and both at once: the same two commands, as tapped

    async def one(name: str) -> tuple[Any, list[str]]:
        tap.start()
        link = z.start_any(world, name, *fixed[name])
        assert await z.spin(lambda: link.answer is not None), name
        return link.answer, list(tap.names)

    async def ready() -> None:
        if world.store.latest_plan:
            await z.call(world, "plan/sync", plan_id=world.store.latest_plan["id"])
        await z.settle(world)

    names = [n for n in fixed if n not in NOT_JUDGED and (not ONLY or n in ONLY)]
    pairs = [(a, b) for a in names for b in names] if FULL else PAIRS.get(state, [])
    bad: list[str] = []
    with z.saves(tap):
        for a, b in pairs:
            await tap.back(kept)
            if a not in fixed or b not in fixed:
                continue
            _ans, calls = await one(a)
            serial = []
            for order in ((a, b), (b, a)):
                await tap.back(kept)
                for name in order:
                    await one(name)
                await ready()
                serial.append((_flat(z.facts(world)), await _wrong(world)))
            for n in _points(calls, False) if FULL else _points(calls, False)[:3]:
                await tap.back(kept)
                tap.start(pause_at=n)
                first = z.start_any(world, a, *fixed[a])
                paused = await z.spin(
                    lambda first=first: tap.paused.is_set() or first.answer is not None, 5000
                )
                assert paused, f"{a} hangs before {calls[n]}"
                second = z.start_any(world, b, *fixed[b])
                await z.spin(
                    lambda second=second: second.answer is not None, 1500
                )  # or it waits for the lock
                tap.go.set()
                tap.pause_at = None
                both = await z.spin(
                    lambda first=first, second=second: (
                        first.answer is not None and second.answer is not None
                    )
                )
                assert both, f"{a} and {b} hang at {calls[n]}"
                for link in (first, second):
                    assert link.answer["success"] or link.answer["error"]["code"] != "CRASH", (
                        f"{a} | {b} | {calls[n]}#{n}: {link.answer['error']}"
                    )
                await ready()
                got, wrong = _flat(z.facts(world)), await _wrong(world)
                where = f"{state} | {a} | {b} | {calls[n]}#{n}"
                if wrong and wrong not in (serial[0][1], serial[1][1]):
                    bad.append(f"{where} | {wrong}")
                if {a, b} & {"~update", "~generate"}:
                    # A plan made meanwhile picks its own dishes; the family's change is kept
                    # (make.py). The shops are judged, and the change.
                    mine = [_shops_of(x) for x, _w in serial]
                    if _shops_of(got) not in mine:
                        bad.append(f"DIFF | {where} | {_diff(_shops_of(got), mine[0])}")
                    wrote = (first if a == "text" else second).answer["success"]
                    if (
                        "text" in (a, b)
                        and wrote
                        and "Spiser ude" not in _flat(z.facts(world)).values()
                    ):
                        bad.append(f"LOST | {where} | the day they wrote")
                    continue
                if got not in (serial[0][0], serial[1][0]):
                    away = min((_diff(got, s) for s, _w in serial), key=len)
                    bad.append(f"DIFF | {where} | (has, should) {away}")
    assert not bad, "\n".join(bad)


async def _restart(w: fs.World, hass_storage: Any, snap: Any) -> None:
    storage, (items, rows) = copy.deepcopy(snap)
    hass = w.hass
    hass_storage.clear()
    hass_storage.update(storage)
    w.rema.items = items
    w.site.rows.clear()
    w.site.rows.update(rows)
    shared = et.etilbud_list(hass)
    shared.data = copy.deepcopy((storage.get("middagsro.etilbud") or {}).get("data") or shared.data)
    shared.items = []
    hass.data.pop(fs._EMPTIED, None)
    await inventory(hass).async_load()
    assert await hass.config_entries.async_reload(w.entry.entry_id)
    await hass.async_block_till_done()
    if isinstance(w.rema, fs.LocalList):
        w.rema.client = w.entry.runtime_data.client  # the list kept here: the new one's
    w.planner.chains.async_offers = AsyncMock(return_value=[])  # as the world has it


@pytest.mark.parametrize("state", list(z.STATES) if FULL else list(POWER))
async def test_power_cut(world: fs.World, hass_storage: Any, state: str) -> None:  # noqa: F811
    """The power goes after a write to a shop or to the disk; Home Assistant starts again
    (what was waiting, like the nightly send, goes by itself) and the family does it again."""
    tap = await _at(world, hass_storage, state)
    kept = tap.keep()
    shared = et.etilbud_list(world.hass)
    bad: list[str] = []
    with z.saves(tap):
        names = {**z.commands(world), "~update": (), "~send due": ()}
        for name in [n for n in (names if FULL else POWER.get(state, [])) if n not in NOT_JUDGED]:
            await tap.back(kept)
            await world.store.async_save()
            await shared._store.async_save(shared.data)
            table = {**z.commands(world), **z.jobs(world)}
            if name not in table:
                continue
            kind, msg = table[name]
            tap.snaps = []
            link = z.start_any(world, name, kind, msg)
            assert await z.spin(lambda link=link: link.answer is not None), name
            await world.hass.async_block_till_done()
            snaps, tap.snaps = tap.snaps, None
            await z.settle(world)
            base, want = await _wrong(world), z.facts(world)
            last = len(snaps) - 1
            moments = range(len(snaps)) if FULL else sorted({0, last // 2, last})
            for n in moments:
                what, snap = snaps[n]
                await _restart(world, hass_storage, snap)
                z.Tap.__init__(tap, world, hass_storage)
                await z.settle(world)
                fact = z.facts(world)
                if (fact["shop"], fact["site"], fact["days"]) != (
                    want["shop"],
                    want["site"],
                    want["days"],
                ):
                    again = z.start_any(world, name, kind, msg)
                    assert await z.spin(lambda again=again: again.answer is not None), name
                await z.settle(world)
                if world.store.latest_plan:
                    await z.call(world, "plan/sync", plan_id=world.store.latest_plan["id"])
                    await z.settle(world)
                where = f"{state} | {name} | after {what} ({n + 1} of {len(snaps)})"
                end = z.facts(world)
                if (wrong := await _wrong(world)) and wrong != base:
                    bad.append(f"{where} | {wrong}")
                elif diff := _diff(_shops(end), _shops(want)):
                    bad.append(f"DIFF | {where} | (has, should) {diff}")
    assert not bad, "\n".join(bad)
