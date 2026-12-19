"""Round 2, drift2: what broke after the night's fixes (taking, unlisting, eTilbudsavis left)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from custom_components.middagsro.mealplan import LIST_TRIES
from custom_components.middagsro.shoplist import list_origins, lists
from tests.sim import family as fs
from tests.sim.test_family import october, world  # noqa: F401
from tests.test_drift_findings import Case, case  # noqa: F401
from tests.test_etilbud import site  # noqa: F401

from . import drift as z

PANEL = Path("custom_components/middagsro/frontend/middagsro-panel.js")

pytestmark = pytest.mark.parametrize("world", ["rema"], indirect=True)


def _undo(case: Case) -> dict[str, Any]:  # noqa: F811
    change = case.w.planner.last_change
    assert change is not None
    return {"plan_id": change.plan_id, "token": change.token}


async def test_u1_undo_while_the_shop_was_down(case: Case) -> None:  # noqa: F811
    """A day is cleared on a sent plan while REMA doesn't answer (its items wait to be taken
    off). "Fortryd": the day is back. The family's list must still be what the plans say."""
    table = await case.at("sent")
    answer = await case.do(table["clear day"], fail_at=0, until_end=True)
    assert answer["success"]
    plan = case.w.store.latest_plan
    assert plan.get("unlisting")
    answer = await case.do(("plan/undo", _undo(case)))
    assert answer["success"], answer
    await case.do(table["sync"])
    await case.do(table["send all"])
    says, there = case.there()
    assert says == there


async def test_u2_undo_while_the_answer_was_lost(case: Case) -> None:  # noqa: F811
    """The same, but REMA lowered the potatoes and only the answer was lost. After "Fortryd"
    the plan says two bags are on REMA's list; there is one, and nothing puts the other back
    (the line keeps ``taking`` for ever)."""
    table = await case.at("sent")
    await case.do(table["clear day"])
    first = next(n for n, c in enumerate(case.last) if c in ("PATCH", "POST"))
    table = await case.at("sent")
    answer = await case.do(table["clear day"], fail_at=first, after=True, until_end=True)
    answer = await case.do(("plan/undo", _undo(case)))
    assert answer["success"], answer
    await case.do(table["sync"])
    await case.do(table["send all"])
    says, there = case.there()
    assert says == there


async def test_u3_a_note_that_never_goes(case: Case) -> None:  # noqa: F811
    """After u2, the potatoes' ``taking`` note stays: the plan is synced again every 20
    minutes for ever (and saved, and pushed to every phone), and nothing changes."""
    table = await case.at("sent")
    await case.do(table["clear day"])
    first = next(n for n, c in enumerate(case.last) if c in ("PATCH", "POST"))
    table = await case.at("sent")
    await case.do(table["clear day"], fail_at=first, after=True, until_end=True)
    await case.do(("plan/undo", _undo(case)))
    for _ in range(3):
        await case.w.planner.async_retry_lists()
    plan = case.w.store.latest_plan
    assert not [x["name"] for x in plan["shopping"] if x.get("taking") is not None]


async def shops_wrong(world: fs.World) -> str:  # noqa: F811
    """What the sim's judge says of the shops' lists ("" when fine)."""
    world.dirty, world.dirty_rows = set(), False
    try:
        world.check_shops()
    except fs.Broken as err:
        return f"{err.code}:{err.detail}"
    return ""


async def test_n1_deleted_but_still_on_the_list_is_shown(case: Case) -> None:  # noqa: F811
    """A sent item is deleted while REMA doesn't answer: the answer is OK, the line is gone
    from the plan, and its item waits in ``plan["unlisting"]`` (still on REMA's list, tried
    again every 20 minutes). The panel says so, on the item and above the lists."""
    table = await case.at("sent")
    answer = await case.do(table["delete sent"], fail_at=0, until_end=True)
    assert answer["success"]
    plan = case.w.store.latest_plan
    waiting = [x["name"] for x in plan.get("unlisting") or []]
    assert waiting
    assert not any(x["name"] in waiting for x in plan["shopping"])
    told = lists(case.w.planner)
    assert [x["name"] for x in told["unlisting"]] == waiting
    items = case.w.rema.items
    came = list_origins(case.w.planner, items)
    assert any(c.get("leaving") and c["name"] in waiting for c in came.values())
    panel = await case.w.hass.async_add_executor_job(PANEL.read_text)
    assert "lists?.unlisting" in panel
    assert "came?.leaving" in panel


async def test_r2_reload_gives_up_waiting_for_a_slow_send(case: Case) -> None:  # noqa: F811
    """REMA is slow (each call may take up to 30 s); a reload (an update, new settings)
    waits 30 s for the send and then goes on. The old send finishes on the unloaded
    Middagsro and saves its own plans over the new one's, or the new one forgets what got
    there: after the next send, REMA's list must still match the plans."""
    import asyncio  # noqa: PLC0415
    from datetime import timedelta  # noqa: PLC0415

    from pytest_homeassistant_custom_component.common import async_fire_time_changed  # noqa: PLC0415

    from homeassistant.util import dt as dt_util  # noqa: PLC0415

    table = await case.at("draft")
    w = case.w
    await case.do(table["send all"])
    third = [n for n, c in enumerate(case.last) if c == "POST"][2]
    table = await case.at("draft")
    case.tap.start(pause_at=third)
    send = z.start_any(w, "x", *table["send all"])
    assert await z.spin(case.tap.paused.is_set)
    reload = asyncio.ensure_future(w.hass.config_entries.async_reload(w.entry.entry_id))
    await z.spin(reload.done, 300)
    async_fire_time_changed(w.hass, dt_util.utcnow() + timedelta(seconds=31))
    await z.spin(reload.done, 3000)
    gave_up = reload.done()
    case.tap.go.set()
    assert await z.spin(lambda: send.answer is not None)
    await reload
    await w.hass.async_block_till_done()
    case.tap.start()
    await z.settle(w)
    plan = w.entry.runtime_data.store.latest_plan
    await z.call(w, "send", plan_id=plan["id"], part="all")
    await z.settle(w)
    says, there = case.there()
    assert says == there, f"reload gave up waiting: {gave_up}"


@pytest.mark.parametrize("leave", ["etilbud/logout", "etilbud/remove"])
async def test_e1_after_etilbud_logout_a_delete_takes_from_rema(case: Case, leave: str) -> None:  # noqa: F811
    """A REMA family sent the week to eTilbudsavis. Later they log out of eTilbudsavis
    (Indstillinger), or choose or remove the list there. The lines stay sent, but there:
    deleting one of them never takes that product off REMA's list, where the family put
    their own."""
    await case.at("etilbud")
    w = case.w
    plan = w.store.latest_plan
    line = next(
        x for x in plan["shopping"]
        if x.get("sent") and x.get("etilbud") and x.get("product_id") and not x.get("must_have")
    )  # fmt: skip
    pid = line["product_id"]
    answer = await case.do(("list/add", {"product_id": pid}))
    assert answer["success"], answer
    mine = w.rema.amounts().get(str(pid))
    assert mine
    answer = await case.do((leave, {}))
    assert answer["success"], answer
    answer = await case.do(
        ("plan/line", {"plan_id": plan["id"], "line_id": line["id"], "delete": True})
    )
    assert answer["success"], answer
    assert w.rema.amounts().get(str(pid)) == mine, f"{line['name']}: the family's own is gone"


async def test_n2_a_day_without_an_answer_is_let_go_and_told(case: Case) -> None:  # noqa: F811
    """REMA doesn't answer for a day (72 tries, 20 minutes apart): what waits for it is let
    go, the family is told what to look at, and nothing is tried again."""
    table = await case.at("sent")
    answer = await case.do(table["delete sent"], fail_at=0, until_end=True)
    assert answer["success"]
    plan = case.w.store.latest_plan
    waiting = [x["name"] for x in plan["unlisting"]]
    case.tap.start(fail_at=0, until_end=True)
    for _ in range(LIST_TRIES - 1):
        await case.w.planner.async_retry_lists()
    assert plan["unlisting"]
    assert plan["list_tries"] == LIST_TRIES - 1
    await case.w.planner.async_retry_lists()
    case.tap.start()
    assert "unlisting" not in plan
    assert "list_tries" not in plan
    assert plan["list_gave_up"]["names"] == waiting
    assert lists(case.w.planner)["gave_up"] == waiting
    calls = len(case.tap.names)
    await case.w.planner.async_retry_lists()
    assert len(case.tap.names) == calls  # let go: not tried again
