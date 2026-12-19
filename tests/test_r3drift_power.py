"""Round 3, r3drift: the power goes right after "send" saved the plan (before the basket was
written); Home Assistant starts again and the family taps send again: the basket is as it
should be. After another cut taken back (``Tap.back``) too: the webshop's receipts go back
with it, or a reused operation id is found "done" (the harness defect behind the red
DRIFT_FULL sweep on Bilka and Nemlig). Small by default; ``DRIFT_FULL=1`` every shop."""

# ruff: noqa: F811  (pytest fixtures named as the helpers' arguments)
from __future__ import annotations

import os
from typing import Any

import pytest

from custom_components.middagsro import etilbud as et
from tests.sim import family as fs
from tests.sim.test_family import october, world  # noqa: F401
from tests.test_drift_sweeps import _at, _restart
from tests.test_etilbud import site  # noqa: F401

from . import drift as z

FULL = os.environ.get("DRIFT_FULL") == "1"
pytestmark = pytest.mark.parametrize(
    "world", ["bilka", "nemlig", "rema", "lidl"] if FULL else ["bilka"], indirect=True
)


async def _cut(
    world: fs.World, hass_storage: Any, tap: Any, name: str, moment: int
) -> tuple[dict[str, int], dict[str, int], str]:
    """Run ``name``, cut the power at its nth save/write, start again, tap it again."""
    shared = et.etilbud_list(world.hass)
    await world.store.async_save()
    await shared._store.async_save(shared.data)
    table = {**z.commands(world), **z.jobs(world)}
    kind, msg = table[name]
    tap.snaps = []
    link = z.start_any(world, name, kind, msg)
    assert await z.spin(lambda: link.answer is not None)
    await world.hass.async_block_till_done()
    snaps, tap.snaps = tap.snaps, None
    await z.settle(world)
    want = z.facts(world)["shop"]
    what, snap = snaps[moment]
    await _restart(world, hass_storage, snap)
    z.Tap.__init__(tap, world, hass_storage)
    await z.settle(world)
    again = z.start_any(world, name, kind, msg)
    assert await z.spin(lambda: again.answer is not None)
    await z.settle(world)
    await z.call(world, "plan/sync", plan_id=world.store.latest_plan["id"])
    await z.settle(world)
    return z.facts(world)["shop"], want, what


@pytest.mark.parametrize("first", ["send all", "packs", "delete"] if FULL else ["send all"])
async def test_p2_after_another_cut(world: fs.World, hass_storage: Any, first: str) -> None:
    tap = await _at(world, hass_storage, "draft")
    kept = tap.keep()
    with z.saves(tap):
        await tap.back(kept)
        await _cut(world, hass_storage, tap, first, 0)
        await tap.back(kept)
        have, want, what = await _cut(world, hass_storage, tap, "send line", 0)
    assert have == want, f"after {what}: basket {have}, should be {want}"


@pytest.mark.parametrize("name", ["send line", "~send due"] if FULL else ["send line"])
async def test_p1_power_after_the_first_save_of_a_send(
    world: fs.World,
    hass_storage: Any,
    name: str,
) -> None:
    tap = await _at(world, hass_storage, "draft")
    kept = tap.keep()
    shared = et.etilbud_list(world.hass)
    with z.saves(tap):
        await tap.back(kept)
        await world.store.async_save()
        await shared._store.async_save(shared.data)
        table = {**z.commands(world), **z.jobs(world)}
        kind, msg = table[name]
        line_id = msg.get("line_id")
        tap.snaps = []
        link = z.start_any(world, name, kind, msg)
        assert await z.spin(lambda: link.answer is not None)
        await world.hass.async_block_till_done()
        snaps, tap.snaps = tap.snaps, None
        await z.settle(world)
        want = z.facts(world)["shop"]
        what, snap = snaps[0]
        await _restart(world, hass_storage, snap)
        z.Tap.__init__(tap, world, hass_storage)
        await z.settle(world)
        plan = world.store.latest_plan
        before = {
            x["name"]: (x.get("sent") and "sent", x.get("sending"), x["packages"])
            for x in plan["shopping"]
        }
        again = z.start_any(world, name, kind, msg)
        assert await z.spin(lambda: again.answer is not None)
        await z.settle(world)
        await z.call(world, "plan/sync", plan_id=plan["id"])
        await z.settle(world)
        have = z.facts(world)["shop"]
        lines = {
            x["name"]: (
                x.get("sent") and "sent",
                x.get("sending"),
                x["packages"],
                x.get("product_id"),
            )
            for x in world.store.latest_plan["shopping"]
        }
        assert have == want, (
            f"power after {what}; after the restart: {before}\nanswer again: {again.answer}\n"
            f"basket {have}, should be {want}\nlines {lines} (line {line_id})"
        )
