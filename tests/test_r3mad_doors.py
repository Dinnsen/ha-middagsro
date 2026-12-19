"""Every way to a real list goes through one door (safety.async_clear).

Found by reading the code, not by a list someone keeps: each call that writes to a shop's
list, a webshop's basket or eTilbudsavis must be in a function (or inside one) that goes
through the door, or be plumbing that only routes reach, with the reason written here. A
new route without the door fails this test."""

from __future__ import annotations

import ast
from pathlib import Path

PACKAGE = Path(__file__).parent.parent / "custom_components" / "middagsro"

# What writes to a real list (by the name of what is called).
SINKS = {
    "async_add_items", "_add_items", "async_add_to_list", "async_add_once", "async_create_item",
    "async_set_amount", "async_add", "_async_add", "_async_put", "async_transfer", "async_bring",
    "_async_put_on",
}  # fmt: skip
# The door, and the ways through it (each must call async_clear itself: checked below).
DOORS = {"async_clear", "async_clear_items", "async_not_for_us", "async_check_basket"}
# Writes that go through the door themselves (checked below), unless told it was done.
GUARDED = {"async_transfer": "judged"}
# Plumbing: where the writes are made for the routes, and why it needs no door of its own.
PLUMBING = {
    "api:RemaClient.async_add_to_list": "the client's own write",
    "store_client:BilkaStoreClient.async_create_item": "the client's own write",
    "store_client:BilkaStoreClient.async_update_item": "a new amount of what is there",
    "store_client:BilkaStoreClient.async_delete_items": "takes off (amount 0)",
    "store_client:BilkaStoreClient.async_add_once": "the client's own write",
    "coordinator:RemaShoppingListCoordinator._async_add_one": "the list's write for routes",
    "coordinator:RemaShoppingListCoordinator.async_add_items": "the list's write for routes",
    "coordinator:RemaShoppingListCoordinator.async_put_back": "undo: what was just taken off",
    "mealplan:MealPlanner._async_put_on": "writes what _async_send cleared",
    "mealplan:MealPlanner.async_put_again": "what was sent, again with a new amount (needs.py)",
    "etilbud:EtilbudList._async_put": "eTilbudsavis' write for async_put",
    "etilbud:EtilbudList._async_add": "eTilbudsavis' write for the routes",
    "etilbud:EtilbudList.async_put_back": "undo: what was just taken off",
    "etilbud:EtilbudList.async_bring": "moves what is on a shop's own list already",
    "shoplist:_async_to_shared": "moves what is on a shop's own list already (async_bring)",
}
NOT_LISTS = ("inventory(", "self._async_guard")  # the freezer's inventory; a wrapper


def _calls(node: ast.AST) -> list[ast.Call]:
    return [n for n in ast.walk(node) if isinstance(n, ast.Call)]


ALIASES: dict[str, str] = {}  # imported under another name: "async_baskets_transfer"


def _name(call: ast.Call) -> str:
    func = call.func
    if isinstance(func, ast.Attribute):
        return func.attr
    return ALIASES.get(func.id, func.id) if isinstance(func, ast.Name) else ""


def _sites() -> tuple[list[tuple[str, str, list[ast.AST]]], dict[str, ast.AST]]:
    """Every call of a sink: (where, what, the functions around it), and every function."""
    sites: list[tuple[str, str, list[ast.AST]]] = []
    functions: dict[str, ast.AST] = {}
    for path in sorted(PACKAGE.glob("*.py")):
        module = path.stem
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom):
                ALIASES.update({a.asname: a.name for a in node.names if a.asname})

        def visit(
            node: ast.AST, names: list[str], around: list[ast.AST], module: str = module
        ) -> None:
            for child in ast.iter_child_nodes(node):
                if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                    inner = [*names, child.name]
                    funcs = [*around, child] if not isinstance(child, ast.ClassDef) else around
                    if not isinstance(child, ast.ClassDef):
                        functions[f"{module}:{'.'.join(inner)}"] = child
                    visit(child, inner, funcs, module)
                    continue
                if isinstance(child, ast.Call) and around:
                    what = _name(child)
                    text = ast.unparse(child.func)
                    plain = what == "async_add" and not isinstance(child.func, ast.Attribute)
                    judged = any(k.arg == GUARDED.get(what) for k in child.keywords)
                    if what in GUARDED and not judged:
                        pass
                    elif what in SINKS and not plain and not text.startswith(NOT_LISTS):
                        where = f"{module}:{'.'.join(_owner(names, around))}"
                        sites.append((where, text, list(around)))
                visit(child, names, around, module)

        visit(tree, [], [])
    return sites, functions


def _owner(names: list[str], around: list[ast.AST]) -> list[str]:
    """Class and outermost function: a closure belongs to the function it is made in."""
    outer = around[0].name  # type: ignore[attr-defined]
    index = names.index(outer)
    return names[: index + 1]


def test_every_way_to_a_list_goes_through_the_door() -> None:
    sites, _ = _sites()
    assert len(sites) > 20  # the reader still finds them
    without = []
    for where, what, around in sites:
        if where in PLUMBING:
            continue
        if not any(_name(c) in DOORS for f in around for c in _calls(f)):
            without.append(f"{where} -> {what}")
    assert not without, "\n".join(without)


def test_the_ways_through_the_door_use_it() -> None:
    _, functions = _sites()
    for door in (DOORS - {"async_clear"}) | set(GUARDED):
        found = [f for key, f in functions.items() if key.endswith(f":{door}")]
        assert found, door
        others = DOORS - {door} if door in GUARDED else {"async_clear"}
        assert any(_name(c) in others for f in found for c in _calls(f)), door


def test_the_plumbing_is_still_there() -> None:
    """A reason for a function that is gone is a hole waiting for a new one of that name."""
    sites, _ = _sites()
    used = {where for where, _what, _around in sites}
    assert not set(PLUMBING) - used, set(PLUMBING) - used


# ------------------------------------------------------------------ through the door, by route

from typing import Any  # noqa: E402
from unittest.mock import MagicMock  # noqa: E402

from pytest_homeassistant_custom_component.common import MockConfigEntry  # noqa: E402

from custom_components.middagsro.chains import async_add_rema_offer  # noqa: E402
from homeassistant.core import HomeAssistant  # noqa: E402

from .conftest import make_product  # noqa: E402

NUTS = "Basilikum 40%, solsikkeolie, <b>cashewnødder</b> 8%, salt."


async def _nuts(planner: Any, mock_client: MagicMock) -> None:
    await planner.store.async_set_settings({**planner.store.settings, "allergies": ["nuts"]})
    mock_client.async_get_products.return_value = [make_product(7, "PESTO GENOVESE", 20.0)]
    mock_client.async_get_declarations.return_value = {7: NUTS}


async def test_a_tap_on_a_product_is_told_what_is_in_it(
    hass: HomeAssistant,
    init_integration: MockConfigEntry,
    mock_client: MagicMock,
    hass_ws_client: Any,
) -> None:
    """List search: the product they tapped is theirs (not stopped), but the shop's own text is
    read and they are told: the name said nothing of cashew."""
    await _nuts(init_integration.runtime_data.planner, mock_client)
    client = await hass_ws_client(hass)
    await client.send_json({"id": 1, "type": "middagsro/list/add", "product_id": 7, "amount": 1})
    msg = await client.receive_json()
    assert msg["success"], msg
    assert "PESTO GENOVESE har nødder i" in msg["result"]["note"], msg
    assert mock_client.async_add_to_list.call_args.kwargs["product_id"] == 7


async def test_a_name_on_the_list_keeps_glutenfri(
    hass: HomeAssistant,
    init_integration: MockConfigEntry,
    mock_client: MagicMock,
    hass_ws_client: Any,
) -> None:
    planner = init_integration.runtime_data.planner
    await planner.store.async_set_settings({**planner.store.settings, "allergies": ["gluten"]})
    client = await hass_ws_client(hass)
    await client.send_json(
        {"id": 1, "type": "middagsro/list/add", "name": "Spaghetti", "amount": 1}
    )
    assert (await client.receive_json())["success"]
    assert mock_client.async_add_to_list.call_args.kwargs["name"] == "Spaghetti (glutenfri)"


async def test_the_service_goes_through_the_door(
    hass: HomeAssistant, init_integration: MockConfigEntry, mock_client: MagicMock
) -> None:
    planner = init_integration.runtime_data.planner
    await planner.store.async_set_settings({**planner.store.settings, "allergies": ["gluten"]})
    await hass.services.async_call(
        "middagsro", "add_items", {"items": [{"name": "rugbrød", "amount": 1}]}, blocking=True
    )
    assert mock_client.async_add_to_list.call_args.kwargs["name"] == "rugbrød (glutenfri)"


async def test_an_offer_from_the_avis_without_a_plan(
    init_integration: MockConfigEntry, mock_client: MagicMock
) -> None:
    planner = init_integration.runtime_data.planner
    await _nuts(planner, mock_client)
    mock_client.async_get_offer_products.return_value = [MagicMock(product_ids=(7,))]
    got = await async_add_rema_offer(planner, {"id": "o1", "heading": "Pesto"}, None)
    assert "har nødder i" in got["note"], got
