"""fix-r4mad: what the r4mad proofs didn't pin down themselves (tests/test_r4mad_*.py)."""

from __future__ import annotations

from typing import Any

from custom_components.middagsro import safety
from custom_components.middagsro.storage import RemaPlanStore
from homeassistant.core import HomeAssistant

from .conftest import make_plan, store_data

BILKA = "93f13"  # a made-up id on Tjek for another shop


async def test_an_old_yes_counts_only_in_the_shop_it_was_given_in(
    hass: HomeAssistant, hass_storage: dict[str, Any]
) -> None:
    """S4: a yes kept by the bare number (before 3.2) is read as one given in the store's
    own shop: a REMA store's yes is REMA's, a Bilka store's is Bilka's - and a line's own
    yes moves with it."""
    plan = make_plan("p")
    plan["shopping"].append(
        {"id": "x", "name": "Bacon", "product": {"id": 146674, "name": "BACON"},
         "unsafe_ok": {"for": "146674", "why": ["ikke svinekød"]}}
    )  # fmt: skip
    data = {"plans": [plan], "approved": {"146674": ["ikke svinekød"], "name:pesto": ["x"]}}
    store_data(hass_storage, "rema", **data)
    store_data(hass_storage, "bilka", **data)
    rema = RemaPlanStore(hass, "rema")
    bilka = RemaPlanStore(hass, "bilka", BILKA)
    await rema.async_load()
    await bilka.async_load()
    assert rema.approved == {"11dec|146674": ["ikke svinekød"], "name:pesto": ["x"]}
    assert bilka.approved == {f"{BILKA}|146674": ["ikke svinekød"], "name:pesto": ["x"]}
    line = next(x for x in bilka.plans[0]["shopping"] if x["id"] == "x")
    assert line["unsafe_ok"]["for"] == f"{BILKA}|146674"
    # The REMA yes is no yes to the Bilka number, and the other way round.
    settings = {"allergies": [], "avoid": ["pork"]}
    ham = {"name": "Pålæg", "product": {"id": 146674, "name": "HAMBURGERRYG"}}
    safety.mark_line(ham, settings, rema.approved, shop=BILKA)
    assert ham["unsafe"] == ["ikke svinekød"]
    safety.mark_line(ham, settings, rema.approved, shop=safety.REMA_SHOP)
    assert not ham.get("unsafe")


def test_the_screen_names_the_product_of_its_own_shop() -> None:
    """S4: the panel shows one shop's plan and names the product; the yes is kept by shop."""
    line: dict[str, Any] = {"name": "Bacon", "product": {"id": 7, "name": "BACON"}}
    line["unsafe"] = ["ikke svinekød"]
    assert safety.as_shown(line, {"for": "7", "why": ["ikke svinekød"]}, BILKA)
    assert safety.as_shown(line, {"for": f"{BILKA}|7", "why": ["ikke svinekød"]}, BILKA)
    assert not safety.as_shown(line, {"for": "11dec|7", "why": ["ikke svinekød"]}, BILKA)
    assert not safety.as_shown(line, {"for": "", "why": ["ikke svinekød"]}, BILKA)
    approved: dict[str, list[str]] = {}
    safety.approve(line, approved, BILKA)
    assert approved == {f"{BILKA.lower()}|7": ["ikke svinekød"]}
