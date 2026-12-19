"""Round 2, drift2: the shops without a REMA list (Lidl's list kept here, Bilka's basket)."""

from __future__ import annotations

import pytest

from tests.sim.test_family import october, world  # noqa: F401
from tests.test_drift_findings import Case, case  # noqa: F401
from tests.test_etilbud import site  # noqa: F401

from . import drift as z


@pytest.mark.parametrize("world", ["lidl", "bilka"], indirect=True)
async def test_s1_restore_and_move_at_once(case: Case) -> None:
    """ "Læg tilbage" (restore sent) on one phone, "Flyt til eTilbudsavis" on the other, at the
    same moment: an item is on eTilbudsavis from no line (bought twice). Left open by the
    night's work; still there."""
    table = await case.at("sent")
    with z.saves(case.tap):
        await case.meanwhile(table["restore sent"], table["move to etilbud"], "save", 0)
    z.settle  # noqa: B018
    case.w.dirty, case.w.dirty_rows = set(), False
    case.w.check_shops()


@pytest.mark.parametrize("world", ["bilka", "nemlig"], indirect=True)
async def test_s2_put_back_then_sent_again(case: Case) -> None:
    """ "Læg tilbage" on a plan sent to the basket (it is still full), then "Send": the
    basket must have each item once."""
    table = await case.at("sent")
    before = case.w.rema.amounts()
    answer = await case.do(table["restore sent"])
    assert answer["success"], answer
    answer = await case.do(table["send all"])
    assert answer["success"], answer
    case.w.dirty, case.w.dirty_rows = set(), False
    assert case.w.rema.amounts() == before
    case.w.check_shops()


@pytest.mark.parametrize("world", ["bilka", "nemlig", "rema"], indirect=True)
async def test_s3_a_sent_line_moved_to_another_chain(case: Case) -> None:
    """A line that is in the basket (or on REMA's list) is moved to Lidl ("Køb i Lidl"):
    it must leave the basket, or it is bought in both shops."""
    await case.at("sent")
    w = case.w
    plan = w.store.latest_plan
    line = next(x for x in plan["shopping"] if x.get("sent") and not x.get("must_have"))
    before = case.there()[1]
    answer = await case.do(("chains/move", {"plan_id": plan["id"], "line_id": line["id"],
                            "dealer_id": w.away, "price": 8.0, "heading": line["name"]}))  # fmt: skip
    print(answer)
    w.dirty, w.dirty_rows = set(), False
    says, there = case.there()
    print(before, there)
    assert says == there
    w.check_shops()
