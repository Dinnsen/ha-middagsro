"""Round 2, drift2: a line on the family's own shop's list, and the other shops."""

from __future__ import annotations

import pytest

from homeassistant.components import websocket_api
from tests.sim.test_family import october, world  # noqa: F401
from tests.test_drift_findings import Case, case  # noqa: F401
from tests.test_etilbud import site  # noqa: F401

from . import drift as z


@pytest.mark.parametrize("world", ["lidl"], indirect=True)
async def test_s1_put_back_is_gone(case: Case) -> None:  # noqa: F811
    """ "Læg tilbage" (restore sent) put an item on eTilbudsavis from no line, and in the
    basket twice. The panel lost its button in 3.1.2b1: the command is gone too."""
    table = await case.at("sent")
    assert "restore sent" not in table
    handlers = case.w.hass.data[websocket_api.DOMAIN]
    assert "middagsro/send" in handlers
    assert "middagsro/send/restore" not in handlers
    assert not hasattr(case.w.planner, "async_restore_sent")


def _move(case: Case) -> tuple[str, dict[str, object]]:  # noqa: F811
    """A sent line of the latest plan, to Lidl ("Køb i Lidl")."""
    plan = case.w.store.latest_plan
    line = next(x for x in plan["shopping"] if x.get("sent") and not x.get("must_have"))
    return "chains/move", {
        "plan_id": plan["id"],
        "line_id": line["id"],
        "dealer_id": case.w.away,
        "price": 8.0,
        "heading": line["name"],
    }


@pytest.mark.parametrize("world", ["bilka", "nemlig", "rema"], indirect=True)
async def test_s3_a_sent_line_moved_to_another_chain(case: Case) -> None:  # noqa: F811
    """A line that is in the basket (or on REMA's list) is moved to Lidl: it leaves the
    basket, or it would be bought in both shops."""
    await case.at("sent")
    move = _move(case)
    answer = await case.do(move)
    assert answer["success"], answer
    line = next(x for x in case.w.store.latest_plan["shopping"] if x["id"] == move[1]["line_id"])
    assert line["buy_at"] == case.w.away
    assert not line.get("sent")
    case.w.dirty, case.w.dirty_rows = set(), False
    says, there = case.there()
    assert says == there
    case.w.check_shops()


@pytest.mark.parametrize("world", ["bilka", "rema"], indirect=True)
async def test_s3_not_moved_while_the_shop_is_down(case: Case) -> None:  # noqa: F811
    """The shop doesn't answer: the line can't leave its list, so it isn't moved, and the
    family is told why."""
    await case.at("sent")
    move = _move(case)
    answer = await case.do(move, fail_at=0, until_end=True)
    assert not answer["success"]
    assert "ikke flyttet" in answer["error"]["message"]
    line = next(x for x in case.w.store.latest_plan["shopping"] if x["id"] == move[1]["line_id"])
    assert line.get("sent")
    assert not line.get("buy_at")
    await case.do(z.commands(case.w)["sync"])
    case.w.dirty, case.w.dirty_rows = set(), False
    says, there = case.there()
    assert says == there
    case.w.check_shops()
