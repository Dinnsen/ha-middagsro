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


# ------------------------------------------------------------------ S2: one name, every route

import ast  # noqa: E402
from pathlib import Path  # noqa: E402
from types import SimpleNamespace  # noqa: E402

from custom_components.middagsro.etilbud import line_item  # noqa: E402
from custom_components.middagsro.mealplan import list_entry  # noqa: E402
from custom_components.middagsro.shoplist import _by_name  # noqa: E402

PACKAGE = Path(__file__).parent.parent / "custom_components" / "middagsro"
# What builds a name of a line by hand: free_name/bare_name, or "chain_heading or ...".
# Only safety.sent_name may (it is the one name sent anywhere); the rest says why it is no
# name written on a list. A new way to build one fails here, and so does a stale entry.
BY_HAND = {
    "safety:bare_name": "sent_name's own part",
    "safety:sent_name": "the one name",
    "safety:_product_text": "what is bought, for judging (not written anywhere)",
    "safety:product_key": "what a yes is kept by",
    "needs:needs_at_home": "what the panel asks about the pantry (not written on a list)",
    "needs:chain_size": "the package size another shop's heading says",
    "etilbud:_heading": "the offer looked for on eTilbudsavis (the offer is then the name)",
    "shoplist:_wanted": "what is searched for in another shop (its product is judged there)",
    "shoplist:_async_to_shared": "takes items off a webshop's own basket by what it called them",
}


def _by_hand() -> set[str]:
    found: set[str] = set()
    for path in sorted(PACKAGE.glob("*.py")):
        tree = ast.parse(path.read_text("utf-8"))

        def visit(node: ast.AST, where: str, module: str = path.stem) -> None:
            for child in ast.iter_child_nodes(node):
                inner = where
                if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    inner = child.name
                if isinstance(child, ast.Call) and getattr(child.func, "id", "") in (
                    "free_name",
                    "bare_name",
                ):
                    found.add(f"{module}:{where}")
                if isinstance(child, ast.BoolOp) and isinstance(child.op, ast.Or):
                    first = child.values[0]
                    if "chain_heading" in ast.unparse(first):
                        found.add(f"{module}:{where}")
                visit(child, inner)

        visit(tree, "")
    return found


def test_one_function_builds_the_name_sent_anywhere() -> None:
    """S2: every route that writes a line by name (REMA's app, another shop, eTilbudsavis,
    a webshop's text, quick add, list/add, the add_items action) asks safety.sent_name."""
    assert _by_hand() == set(BY_HAND), _by_hand() ^ set(BY_HAND)


GLUTEN = {"allergies": ["gluten"], "avoid": []}


def _pasta(**more: Any) -> dict[str, Any]:
    line = {"id": "s", "name": "Spaghetti", "packages": 1, "etilbud": {"id": "e"}, **more}
    safety.mark_line(line, GLUTEN)
    return line


def test_every_route_by_name_keeps_the_free_from_word() -> None:
    """S2: the routes, one by one, for a family that can't have gluten."""
    planner = SimpleNamespace(store=SimpleNamespace(settings=GLUTEN))
    plain = _pasta()
    moved = _pasta(buy_at=BILKA)  # another shop, nothing picked there
    refused = _pasta(buy_at=BILKA, chain_heading="SPAGHETTI 500 G")
    rema = _pasta(product={"id": 9, "name": "SPAGHETTI"})  # REMA's product, sent by name
    written = {
        "REMA's app by name": list_entry(plain)["name"],
        "eTilbudsavis, own shop": line_item(plain, None, None, GLUTEN)["name"],
        "eTilbudsavis, another shop": line_item(moved, BILKA, None, GLUTEN)["name"],
        "eTilbudsavis, a product here": line_item(rema, None, None, GLUTEN)["name"],
        "another shop's list": _by_name(planner, moved, {}),  # type: ignore[arg-type]
        "another shop refused it": _by_name(planner, refused, {"s": "x"}),  # type: ignore[arg-type]
        "REMA no longer sells it": safety.sent_name(rema, GLUTEN, bare=True),
    }
    assert all("(glutenfri)" in name for name in written.values()), written
    # What the family picked in that shop is called as the shop calls it.
    assert _by_name(planner, refused, {}) == "SPAGHETTI 500 G"  # type: ignore[arg-type]
