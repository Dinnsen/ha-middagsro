"""Round 3, r3drift: an item that leaves the list in eTilbudsavis says where it is now
(etilbud.leave). One the family deleted there (the bin, "Tøm listen") is theirs: a later
change to its line never takes the family's own item off the shop's list (REMA's app,
Nemlig's basket, the Lidl list here). And 3.1.4, after a downgrade, reads it the same way.

Small by default; ``DRIFT_FULL=1`` runs every shop and every way."""

from __future__ import annotations

import os
from typing import Any

import pytest

from custom_components.middagsro.etilbud import FAMILY, NOWHERE, SHOP, leave
from custom_components.middagsro.storage import read_back, written
from tests.sim import family as fs
from tests.sim.test_family import october, world  # noqa: F401
from tests.test_drift_findings import Case, case  # noqa: F401
from tests.test_etilbud import site  # noqa: F401

FULL = os.environ.get("DRIFT_FULL") == "1"
# Bilka: "list/add" needs a product, and the made-up week has lines without one.
SHOPS = ["rema", "lidl", "nemlig"] if FULL else ["rema"]
THEN = ["delete", "have", "clear day"] if FULL else ["delete", "have"]


def _own(line: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    """The family puts the same thing on the shop's list themselves."""
    item = {"product_id": line["product_id"]} if line.get("product_id") else {"name": line["name"]}
    return ("list/add", item)


def _then(plan: dict[str, Any], line: dict[str, Any], then: str) -> tuple[str, dict[str, Any]]:
    pid = plan["id"]
    return {
        "delete": ("plan/line", {"plan_id": pid, "line_id": line["id"], "delete": True}),
        "have": ("plan/review", {"plan_id": pid, "line_id": line["id"], "action": "have"}),
        "clear day": ("day/clear", {"plan_id": pid, "date": line["for"][0][0]}),
    }[then]


def _line(c: Case) -> dict[str, Any]:
    plan = c.w.store.latest_plan
    return next(
        x for x in plan["shopping"] if x.get("etilbud") and x.get("for") and not x.get("must_have")
    )


@pytest.mark.parametrize("world", SHOPS, indirect=True)
@pytest.mark.parametrize("then", THEN)
async def test_deleted_in_etilbudsavis_then_line_goes(case: Case, then: str) -> None:  # noqa: F811
    """The week went to eTilbudsavis; the family deletes one item there (the bin), then
    the line leaves the plan. Their own item of the same thing on the shop's list stays."""
    w = case.w
    await case.at("etilbud")
    plan = w.store.latest_plan
    line = _line(case)
    assert (await case.do(_own(line)))["success"]
    mine = dict(w.rema.amounts())
    assert mine, "the family's own item is on the shop's list"
    answer = await case.do(("etilbud/item", {"client_id": line["etilbud"]["id"], "delete": True}))
    assert answer["success"], answer
    assert line.get("sent") and line.get("etilbud_left") and not line.get("etilbud")
    answer = await case.do(_then(plan, line, then))
    assert answer["success"], answer
    assert w.rema.amounts() == mine, f"the family's own {line['name']} was taken off"


ALL = ["rema", "lidl", "bilka", "nemlig"] if FULL else ["rema", "nemlig"]


@pytest.mark.parametrize("world", ALL, indirect=True)
async def test_deleted_in_etilbudsavis_then_judge(case: Case) -> None:  # noqa: F811
    """Right after the bin, the plan doesn't say the item is on the shop's own list."""
    w = case.w
    table = await case.at("etilbud")
    answer = await case.do(table["etilbud delete"])
    assert answer["success"], answer
    w.dirty, w.dirty_rows = set(), False
    try:
        w.check_shops()
    except fs.Broken as err:
        raise AssertionError(f"{err.code}: {err.detail}") from None


@pytest.mark.parametrize("world", ["rema", "nemlig"] if FULL else ["rema"], indirect=True)
@pytest.mark.parametrize("empty", [{}, {"bought_only": True}])
async def test_emptied_in_etilbudsavis_then_line_goes(case: Case, empty: dict[str, Any]) -> None:  # noqa: F811
    """The same through "Tøm listen" (all, or what is ticked) on the eTilbudsavis list."""
    w = case.w
    await case.at("etilbud")
    plan = w.store.latest_plan
    line = _line(case)
    if empty:
        tick = ("etilbud/tick", {"client_id": line["etilbud"]["id"], "ticked": True})
        assert (await case.do(tick))["success"]
    answer = await case.do(("list/empty", empty))
    assert answer["success"], answer
    assert line.get("sent") and line.get("etilbud_left") and not line.get("etilbud")
    assert (await case.do(_own(line)))["success"]
    mine = dict(w.rema.amounts())
    answer = await case.do(_then(plan, line, "delete"))
    assert answer["success"], answer
    assert w.rema.amounts() == mine, f"the family's own {line['name']} was taken off"


def test_leave_says_where_the_item_is() -> None:
    """Each way out of eTilbudsavis leaves the line in one of three shapes."""
    sent = {"name": "Mælk", "sent": "x", "etilbud": {"id": "a", "on": True}}
    shop, nowhere, family = dict(sent), dict(sent), dict(sent)
    leave(shop, SHOP)
    leave(nowhere, NOWHERE)
    leave(family, FAMILY)
    assert shop == {"name": "Mælk", "sent": "x"}  # on the shop's list: taken off with the line
    assert nowhere == {"name": "Mælk"}  # sent again when it is wanted again
    assert family == {"name": "Mælk", "sent": "x", "etilbud_left": True}  # never taken off
    leave(family, SHOP)  # moved to the shop's list later: Middagsro's again
    assert family == {"name": "Mælk", "sent": "x"}
    other = {"name": "Ost", "buy_at": "lidl", "etilbud": {"id": "b", "on": True}}
    leave(other, FAMILY)
    assert other == {"name": "Ost", "buy_at": "lidl"}  # another shop's: as before


def test_written_for_314() -> None:
    """On disk, the family's line carries an empty eTilbudsavis mark (3.1.4 then never takes
    it off REMA's list); read back, it is as it was."""
    family = {"id": "1", "name": "Mælk", "sent": "x", "etilbud_left": True}
    other = {"id": "2", "name": "Ost", "sent": "x"}
    plan = {"id": "p", "shopping": [family, other]}
    assert written({"id": "q", "shopping": [other]})["shopping"][0] is other
    disk = written(plan)
    assert disk["shopping"][0] == {**family, "etilbud": {"id": ""}}
    assert disk["shopping"][1] is other and "etilbud" not in family
    read_back(disk)
    assert disk == plan
