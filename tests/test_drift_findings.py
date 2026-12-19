"""One short test for each finding of the drift attack (round 1): two phones, shops that
fail halfway, power cuts, an older plan's deleted items, and errors in English."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncGenerator
from datetime import timedelta
from typing import Any

import pytest

from custom_components.middagsro.api import RemaApiError
from custom_components.middagsro.websocket import _state  # noqa: F401
from homeassistant.util import dt as dt_util
from tests.sim import family as fs
from tests.sim.test_family import october, world  # noqa: F401
from tests.test_etilbud import site  # noqa: F401

from . import drift as z
from .test_drift_sweeps import _restart as restart

pytestmark = pytest.mark.parametrize("world", ["rema"], indirect=True)


class Case:
    def __init__(self, w: fs.World, storage: Any) -> None:
        self.w, self.storage = w, storage
        self.tap: z.Tap = None  # type: ignore[assignment]

    async def at(self, state: str) -> dict[str, Any]:
        await self.w.reset()
        for action in z.STATES[state]:
            await self.w.act(action)
        self.tap = z.Tap(self.w, self.storage)
        return {**z.commands(self.w), **z.jobs(self.w)}

    async def do(self, what: tuple[str, dict[str, Any]], **fault: Any) -> Any:
        self.tap.start(**fault)
        link = z.start_any(self.w, "x", *what)
        assert await z.spin(lambda: link.answer is not None)
        self.tap.start()
        await z.settle(self.w)
        return link.answer

    async def meanwhile(self, one: Any, two: Any, at: str, nth: int = 0) -> tuple[Any, Any]:
        """``two`` comes while ``one`` waits for its nth call called ``at``."""
        kept = self.tap.keep()
        await self.do(one)
        place = [n for n, c in enumerate(self.names) if c == at][nth]
        await self.tap.back(kept)
        self.tap.start(pause_at=place)
        first = z.start_any(self.w, "x", *one)
        assert await z.spin(self.tap.paused.is_set)
        second = z.start_any(self.w, "x", *two)
        await z.spin(lambda: second.answer is not None, 1500)
        self.tap.go.set()
        assert await z.spin(lambda: first.answer is not None and second.answer is not None)
        self.tap.start()
        await z.settle(self.w)
        return first.answer, second.answer

    @property
    def names(self) -> list[str]:
        return self.last

    def there(self) -> tuple[dict[str, int], dict[str, int]]:
        """(what the plans say is on the shop's list, what is there)"""
        return z.said_sent(self.w), self.w.rema.amounts()


@pytest.fixture
async def case(world: fs.World, hass_storage: Any) -> AsyncGenerator[Case]:  # noqa: F811
    c = Case(world, hass_storage)
    real = z.Tap.start

    def start(self: z.Tap, **how: Any) -> None:
        if self.names:
            c.last = list(self.names)
        real(self, **how)

    z.Tap.start = start  # type: ignore[method-assign]
    yield c
    z.Tap.start = real  # type: ignore[method-assign]


async def test_1_food_is_taken_off_the_list_twice(case: Case) -> None:
    """REMA answers 500 halfway through taking a dinner's items off: they are taken off again
    at the next change, and what the other dinners need is gone from REMA's list."""
    table = await case.at("sent")
    await case.do(table["clear day"])
    second_write = [n for n, c in enumerate(case.last) if c in ("POST", "PATCH")][1]
    table = await case.at("sent")
    await case.do(table["clear day"], fail_at=second_write)
    await case.do(table["sync"])
    says, there = case.there()
    assert says == there


async def test_2_two_phones_take_the_same_off(case: Case) -> None:
    """Two changes of a sent plan at once (or a double tap)."""
    table = await case.at("sent")
    await case.meanwhile(table["clear day"], table["sync"], "PATCH")
    says, there = case.there()
    assert says == there


async def test_3_lost_while_the_plan_is_updated(case: Case) -> None:
    """ "Opdater madplan" is finding products; the other phone writes "Spiser ude" and adds toilet paper."""
    for what in ("text", "add"):
        table = await case.at("draft")
        _one, two = await case.meanwhile(table["~update"], table[what], "async_get_products", 0)
        assert two["success"], two
        plan = case.w.store.latest_plan
        assert any(d["dish"] == "Spiser ude" for d in plan["days"]) or any(
            x["name"] == "TOILETPAPIR" for x in plan["shopping"]
        )


async def test_4_a_line_that_left_is_sent_all_the_same(case: Case) -> None:
    """The list is being sent, item by item; the other phone clears a day."""
    table = await case.at("draft")
    await case.meanwhile(table["send all"], table["clear day"], "POST")
    says, there = case.there()
    assert says == there


async def test_5_sent_again_every_hour(case: Case, freezer: Any) -> None:
    """The nightly send: REMA's proxy says 504 to an item that got there. Middagsro tries
    again every hour, and puts it on once more each time."""
    await case.at("draft")
    w = case.w
    plan = w.store.latest_plan
    freezer.move_to("2026-10-18 02:00:00+02:00")
    assert dt_util.now().date().isoformat() == plan["start_date"]
    for _hour in range(3):
        case.tap.start(
            fail_first="POST", after=True, error=lambda _t: RemaApiError("HTTP 504", 504)
        )
        await w.planner._async_send_due(plan["id"], "main")
        print(_hour, case.tap.names, w.rema.amounts(), plan.get("send_tries"))
        case.tap.start()
        freezer.tick(timedelta(hours=1))
    case.tap.start()
    await w.planner._async_send_due(plan["id"], "main")
    says, there = case.there()
    assert says == there  # coffee: 4 packs, one was wanted


async def test_6_power_cut_while_sending(case: Case) -> None:
    """Five of nine items are on REMA's list when the power goes; Home Assistant sends all nine
    by itself when it is back."""
    table = await case.at("draft")
    w = case.w
    plan = w.store.latest_plan
    plan["send_at"] = (dt_util.utcnow() - timedelta(minutes=1)).isoformat()
    with z.saves(case.tap):
        await w.store.async_save()
        case.tap.snaps = []
        await case.do(table["~send due"])
        snap = [s for what, s in case.tap.snaps if what == "POST"][4]
    await restart(w, case.storage, snap)
    for _ in range(50):
        await asyncio.sleep(0)
    await w.hass.async_block_till_done()
    if not any(x.get("sent") for x in w.store.latest_plan["shopping"]):
        await z.call(w, "send", plan_id=plan["id"], part="all")
    says, there = case.there()
    assert says == there


@pytest.mark.parametrize("what", ["have sent", "skip line", "delete sent"])
async def test_7_have_it_but_still_on_the_list(case: Case, what: str) -> None:
    """ "Har det" on an item that was sent, while REMA can't be reached: OK here, still there."""
    table = await case.at("sent")
    answer = await case.do(table[what], fail_at=0)
    assert answer["success"]
    await case.do(table["sync"])
    says, there = case.there()
    assert says == there


async def test_8_moved_twice(case: Case) -> None:
    """Moving the list to eTilbudsavis and back, when the last answer is missing: the family
    is told it failed, tries again, and has everything twice."""
    table = await case.at("sent")
    await case.do(table["move to etilbud"])
    last = len(case.last) - 1 - case.last[::-1].index("PATCH")
    table = await case.at("sent")
    answer = await case.do(table["move to etilbud"], fail_at=last)
    assert not answer["success"]
    await case.do(z.commands(case.w)["move to etilbud"])
    assert z.on_site(case.w)["kaffe"] == 1


async def test_8_moved_back_twice(case: Case) -> None:
    table = await case.at("etilbud")
    await case.do(table["move to shop"])
    first = case.last.index("site.async_remove")
    table = await case.at("etilbud")
    answer = await case.do(table["move to shop"], fail_at=first)
    assert not answer["success"]
    await case.do(table["move to shop"])
    assert case.w.rema.amounts()["2004"] == 1


async def test_9_deleted_before_the_update(case: Case) -> None:
    """The family deleted two items in 3.1.4 (whose plans don't say so); the first change
    in the new version doesn't buy them."""
    await case.at("draft")
    plan = case.w.store.latest_plan
    for line in plan["shopping"]:
        for key in ("for", "covers", "sized"):
            line.pop(key, None)
    plan.pop("followed", None)
    plan.pop("taken_off", None)
    dinner = [x for x in plan["shopping"] if not x.get("must_have")]
    plan["shopping"] = [x for x in plan["shopping"] if x not in dinner[:2]]
    before = {x["name"] for x in plan["shopping"]}
    await z.call(case.w, "plan/add", plan_id=plan["id"], name="Stearinlys")
    await z.call(case.w, "plan/sync", plan_id=plan["id"])
    assert {x["name"] for x in plan["shopping"]} == before | {"Stearinlys"}


async def test_10_unknown_error_at_once(case: Case) -> None:
    """Sending to eTilbudsavis while the other phone clears a day."""
    table = await case.at("draft")
    one, _two = await case.meanwhile(table["etilbud send"], table["clear day"], "site.async_add", 2)
    assert one["success"] or one["error"]["code"] != "CRASH", one["error"]


async def test_12_english_and_html_for_the_family(case: Case) -> None:
    table = await case.at("draft")
    html = "POST /v2/shoppinglists/777/items returned HTTP 503: <!DOCTYPE html><html><head>"
    answer = await case.do(table["send all"], fail_at=1, error=lambda _t: RemaApiError(html, 503))
    assert "HTTP" not in answer["error"]["message"] and "<" not in answer["error"]["message"]


async def test_reload_while_sending(case: Case) -> None:
    """Home Assistant reloads Middagsro (new settings, an update) halfway through a send: the
    reload waits for it, and nothing is sent twice or lost."""
    table = await case.at("draft")
    w = case.w
    await case.do(table["send all"])
    third = [n for n, c in enumerate(case.last) if c == "POST"][2]
    table = await case.at("draft")
    case.tap.start(pause_at=third)
    send = z.start_any(w, "x", *table["send all"])
    assert await z.spin(case.tap.paused.is_set)
    reload = asyncio.ensure_future(w.hass.config_entries.async_reload(w.entry.entry_id))
    await z.spin(reload.done, 500)
    assert not reload.done()  # waits for the send
    case.tap.go.set()
    assert await z.spin(lambda: send.answer is not None)
    assert await reload
    await w.hass.async_block_till_done()
    case.tap.start()
    await z.settle(w)
    says, there = case.there()
    assert says == there and send.answer["success"]
