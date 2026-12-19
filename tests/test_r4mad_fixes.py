"""fix-r4mad: what the r4mad proofs didn't pin down themselves (tests/test_r4mad_*.py)."""

from __future__ import annotations

from datetime import date
from typing import Any

import pytest

from custom_components.middagsro import safety
from custom_components.middagsro.storage import RemaPlanStore
from homeassistant.core import HomeAssistant

from .conftest import make_plan, make_product, store_data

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


# ------------------------------------------------------------------ S1: a choice before an allergy

from unittest.mock import AsyncMock, MagicMock, patch  # noqa: E402

from pytest_homeassistant_custom_component.common import MockConfigEntry  # noqa: E402

from custom_components.middagsro.planedit import async_review_line  # noqa: E402

BAR_TEXT = "Havregryn 40%, honning, <b>hasselnødder</b> 12%, glukosesirup, salt."
MUST = {"name": "Müslibarer", "product_id": 7, "amount": 1}


def _bar(**more: Any) -> dict[str, Any]:
    return {"id": "bar", "name": "Müslibarer", "must_have": True, "product_id": 7,
            "product": {"id": 7, "name": "MÜSLIBAR HONNING"}, "packages": 1, **more}  # fmt: skip


def test_a_choice_waits_only_for_an_allergy_told_after_it() -> None:
    """S1: told after it was chosen: it waits. Chosen after it was told, or the allergy
    taken off again, or a taste (lactose, what they avoid): told, not stopped."""
    texts = {"7": BAR_TEXT}
    before: dict[str, Any] = {"allergies": [], "avoid": [], "must_haves": [dict(MUST)]}
    after: dict[str, Any] = {**before, "allergies": ["nuts"], "must_haves": [dict(MUST)]}
    safety.note_new_rules(before, after, [])
    assert after["must_haves"][0]["new_rules"] == ["nuts", "peanuts"]
    line = _bar()
    safety.mark_line(line, after, {}, texts)
    assert line["unsafe"] == ["nøddeallergi"]
    # Chosen now, with the allergy known: their choice, told.
    other = {**MUST, "product_id": 8}
    fresh: dict[str, Any] = {**after, "must_haves": [dict(after["must_haves"][0]), other]}
    safety.note_new_rules(after, fresh, [])
    assert "new_rules" not in fresh["must_haves"][1]
    assert fresh["must_haves"][0]["new_rules"] == ["nuts", "peanuts"]  # still the same choice
    line = _bar(product_id=8, product={"id": 8, "name": "MÜSLIBAR NØDDER"})
    safety.mark_line(line, fresh, {}, {"8": BAR_TEXT})
    assert not line.get("unsafe") and line["has"] == ["nødder"]
    # Taken off again: nothing waits.
    off: dict[str, Any] = {**before, "must_haves": [dict(after["must_haves"][0])]}
    safety.note_new_rules(after, off, [])
    assert "new_rules" not in off["must_haves"][0]
    # Lactose and avoid are about taste: a choice stands by them.
    taste: dict[str, Any] = {**before, "allergies": ["lactose"], "avoid": ["pork"]}
    taste["must_haves"] = [dict(MUST)]
    safety.note_new_rules(before, taste, [])
    assert "new_rules" not in taste["must_haves"][0]


def test_a_product_put_on_a_plan_before_the_allergy_waits_too() -> None:
    """S1: a product the family put on a plan's list themselves (not sent yet)."""
    plan = {"shopping": [{"id": "a", "name": "PEANUTBUTTER", "added": True}]}
    sent = {"id": "b", "name": "Nougat", "added": True, "sent": "2026-10-14"}
    plan["shopping"].append(sent)
    before: dict[str, Any] = {"allergies": [], "avoid": []}
    after: dict[str, Any] = {"allergies": ["peanuts"], "avoid": []}
    safety.note_new_rules(before, after, [plan])
    assert plan["shopping"][0]["new_rules"] == ["peanuts"] and "new_rules" not in sent
    safety.mark_plan(plan, after)
    assert plan["shopping"][0]["unsafe"] == ["jordnøddeallergi"]


@pytest.fixture
def storage_contents() -> dict[str, Any]:
    plan = make_plan("plan-1", start="2026-10-18")
    plan["shopping"].append({**_bar(), "amount": 1, "unit": "pk", "search": "müslibarer",
                             "category": "Morgenmad", "cost": 22.0})  # fmt: skip
    return {"plans": [plan], "settings": {"must_haves": [dict(MUST)]}}


async def test_a_yes_lets_the_must_have_go_from_then_on(
    init_integration: MockConfigEntry, mock_client: MagicMock
) -> None:
    """S1: until a yes - then the must-have is theirs again, also on the next plans; a yes
    taken back makes it wait again."""
    planner = init_integration.runtime_data.planner
    mock_client.async_get_declarations.return_value = {7: BAR_TEXT}
    await planner.store.async_set_settings({**planner.store.settings, "allergies": ["nuts"]})
    plan = planner.store.get_plan("plan-1")
    await planner.async_read_plan(plan)
    await planner.store.async_save()
    line = next(x for x in plan["shopping"] if x["id"] == "bar")
    assert line["unsafe"] == ["nøddeallergi"]
    shown = {"for": "7", "why": ["nøddeallergi"]}
    await async_review_line(planner, "plan-1", "bar", "keep", shown=shown)
    # The yes was to the nuts it waited for; peanuts, which it hasn't, still hold (r5mad).
    assert planner.store.settings["must_haves"][0]["new_rules"] == ["peanuts"]
    next_week = _bar(id="bar2")
    safety.mark_line(next_week, planner.store.settings, {}, {"7": BAR_TEXT})
    assert not next_week.get("unsafe") and next_week["has"] == ["nødder"]
    await async_review_line(planner, "plan-1", "bar", "unkeep")
    assert sorted(planner.store.settings["must_haves"][0]["new_rules"]) == ["nuts", "peanuts"]
    assert line["unsafe"] == ["nøddeallergi"]


async def test_the_automatic_send_says_what_it_left_out(
    init_integration: MockConfigEntry, mock_client: MagicMock
) -> None:
    """S1: the 06:00 send goes without what waits for a yes, and says so (log,
    notification, phone)."""
    planner = init_integration.runtime_data.planner
    mock_client.async_get_declarations.return_value = {7: BAR_TEXT}
    mock_client.async_get_products.return_value = [make_product(7, "MÜSLIBAR HONNING", 22.0)]
    await planner.store.async_set_settings({**planner.store.settings, "allergies": ["nuts"]})
    told: list[Any] = []
    with (
        patch.object(planner, "_async_tell", AsyncMock(side_effect=lambda *a: told.append(a))),
        patch.object(planner, "_send_day", return_value=date(2026, 10, 18)),
    ):
        await planner._async_send_due_now("plan-1", "main")
    added = [c.kwargs.get("product_id") for c in mock_client.async_add_to_list.call_args_list]
    assert 7 not in added
    assert told and "Müslibarer (nøddeallergi)" in told[0][1], told


async def test_an_automation_gets_the_note_back(
    hass: HomeAssistant, init_integration: MockConfigEntry, mock_client: MagicMock
) -> None:
    """S1: middagsro.add_items answers what it was told (and still tells it)."""
    planner = init_integration.runtime_data.planner
    await planner.store.async_set_settings({**planner.store.settings, "allergies": ["nuts"]})
    mock_client.async_get_products.return_value = [make_product(7, "MÜSLIBAR HONNING", 22.0)]
    mock_client.async_get_declarations.return_value = {7: BAR_TEXT}
    with patch.object(planner, "async_warn", AsyncMock()) as warn:
        answer = await hass.services.async_call(
            "middagsro", "add_items", {"items": [{"product_id": 7, "amount": 1}]},
            blocking=True, return_response=True,
        )  # fmt: skip
    assert answer == {"note": "MÜSLIBAR HONNING har nødder i"}
    assert warn.await_args.args[1] == "MÜSLIBAR HONNING har nødder i."


async def test_quick_add_on_a_to_do_list_is_told(
    init_integration: MockConfigEntry, mock_client: MagicMock
) -> None:
    """S1: typed on the to-do list or the text field: no screen of Middagsro shows it."""
    planner = init_integration.runtime_data.planner
    await planner.store.async_set_settings({**planner.store.settings, "allergies": ["peanuts"]})
    with patch.object(planner, "async_warn", AsyncMock()) as warn:
        said = await planner.async_quick_add("peanutbutter")
    assert said["note"] and warn.await_count == 1, said
    assert "jordnødder" in warn.await_args.args[1]


# ------------------------------------------------------------------ the 9 names, and their kin

KIN = [
    ("peanuts", "ERDNÜSSE GERÖSTET"), ("peanuts", "PINDAKAAS"), ("peanuts", "SAMBAL KACANG"),
    ("egg", "ÆGGETODDY"), ("egg", "PAVLOVA MED BÆR"), ("egg", "KULICH"), ("egg", "ZABAGLIONE"),
    ("egg", "CREME CARAMEL"), ("egg", "SHAKSHUKA"), ("egg", "CHALLAH"),
    ("fish", "BUCKLING"), ("fish", "ROLLMOPS"), ("fish", "LUTEFISK"), ("fish", "BACALHAU"),
    ("fish", "KATSUOBUSHI"), ("shellfish", "LANGOSTINOS"), ("shellfish", "GAMBERI"),
    ("shellfish", "CREVETTES"), ("shellfish", "KONGEKRABBE"), ("gluten", "RISONI"),
    ("gluten", "PTITIM"), ("gluten", "PELMENI"), ("gluten", "BÖREK"), ("gluten", "LAHMACUN"),
    ("gluten", "PARATHA"), ("gluten", "MATZAH"),
]  # fmt: skip
NOT_KIN = [
    ("egg", "FLANKESTEAK"), ("gluten", "PASTINAK"), ("gluten", "ROTISSERIE KYLLING"),
    ("fish", "SKIPPER LABSKOVS"), ("peanuts", "PANDA LAKRIDS"), ("shellfish", "SAMBA RIS"),
    ("gluten", "MAZDA"),
]  # fmt: skip


@pytest.mark.parametrize(("rule", "name"), KIN)
def test_the_kin_of_a_missed_name(rule: str, name: str) -> None:
    line = {"name": name.lower(), "product": {"id": 1, "name": name}}
    safety.mark_line(line, {"allergies": [rule], "avoid": []})
    assert line.get("unsafe"), line


@pytest.mark.parametrize(("rule", "name"), NOT_KIN)
def test_what_only_looks_like_the_kin(rule: str, name: str) -> None:
    line = {"name": name.lower(), "product": {"id": 1, "name": name}}
    safety.mark_line(line, {"allergies": [rule], "avoid": []})
    assert not line.get("unsafe"), line


@pytest.mark.parametrize(
    ("word", "name"),
    [("kokos", "RAFFAELLO"), ("kokos", "LAMINGTON"), ("peberfrugt", "PIMIENTOS DE PADRÓN"),
     ("peberfrugt", "PIQUILLO PEBRE"), ("peberfrugt", "MUHAMMARA"), ("peberfrugt", "PAPRIKA GUL")],
)  # fmt: skip
def test_the_kin_of_an_own_word(word: str, name: str) -> None:
    line = {"name": "noget", "product": {"id": 1, "name": name}}
    safety.mark_line(line, {"allergies": [], "avoid": [], "allergies_other": word})
    assert line.get("unsafe"), line


def test_peanuts_in_the_steps_count_with_the_nuts() -> None:
    """S3 (found in the browser): nuts ticked look for peanuts too, also in a dish's steps."""
    day = {"date": "2026-12-20", "dish": "Kyllingespyd", "ingredients": [],
           "steps": [{"text": "Rør 4 spsk peanutbutter i kokosmælken."}]}  # fmt: skip
    plan: dict[str, Any] = {"days": [day], "shopping": []}
    safety.mark_plan(plan, {"allergies": ["nuts"], "avoid": []}, today="2026-12-19")
    assert [u["why"] for u in day["unsafe"]] == ["jordnøddeallergi"], day
    safety.mark_plan(plan, {"allergies": ["nuts"], "avoid": [], "peanuts_ok": True})
    assert not day.get("unsafe")


async def test_an_offer_put_on_the_plan_is_told(
    init_integration: MockConfigEntry, mock_client: MagicMock
) -> None:
    """S1: an offer from REMA's avis tapped onto the plan's list says what it has in it."""
    from dataclasses import replace  # noqa: PLC0415

    from custom_components.middagsro import chains as ch  # noqa: PLC0415

    from .test_chains import OFFERS  # noqa: PLC0415

    planner = init_integration.runtime_data.planner
    await planner.store.async_set_settings({**planner.store.settings, "allergies": ["nuts"]})
    mock_client.async_get_products.return_value = [make_product(30001, "PESTO GENOVESE", 20.0)]
    mock_client.async_get_offer_products.side_effect = lambda offers: [
        replace(offers[0], product_ids=(30001,))
    ]
    said = await ch.async_add_rema_offer(planner, ch.offer_dict(OFFERS[0], ch.REMA_ID), "plan-1")
    assert said["note"].startswith("PESTO GENOVESE har nødder i."), said
