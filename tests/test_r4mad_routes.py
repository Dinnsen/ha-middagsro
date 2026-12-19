"""r4mad: system faults: a route that plans or puts food on a list past the allergy check,
or whose check reaches nobody."""

from __future__ import annotations

from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.middagsro import safety
from custom_components.middagsro.planedit import async_swap_dish
from custom_components.middagsro.recipes import async_save_recipe
from homeassistant.core import HomeAssistant

from .conftest import make_product
from .test_etilbud import Website, lidl, site

__all__ = ["lidl", "site"]

SATAY = {
    "name": "Kyllingespyd med satay",
    "type": "normal",
    "servings": 4,
    "active_minutes": 25,
    "total_minutes": 35,
    "ingredients": [
        {"name": "kyllingebryst", "amount": "600 g"},
        {"name": "kokosmælk", "amount": "1 dåse"},
        {"name": "rød karrypasta", "amount": "1 spsk"},
        {"name": "lime", "amount": "1"},
        {"name": "ris", "amount": "300 g"},
    ],
    "steps": [
        {"text": "Skær kyllingen i strimler og sæt dem på spyd."},
        {"text": "Rør 4 spsk peanutbutter i kokosmælken med karrypastaen og lad det simre."},
        {"text": "Drys med hakkede peanuts og server med ris og lime."},
    ],
}


async def test_a_dinner_chosen_from_the_collection_is_marked_by_its_recipe(
    lidl: MockConfigEntry, site: Website
) -> None:
    """Peanut allergy. The collection's satay (peanut butter in the steps, as many site
    recipes write it) is put on Monday. safety.recipe_conflicts says it has peanuts (the
    recipe screen shows it, the week's candidates leave it out) - but the dinner on the
    plan is not marked: no "Vil I have den alligevel?", the dinner just stands there."""
    planner = lidl.runtime_data.planner
    await planner.store.async_set_settings({**planner.store.settings, "allergies": ["peanuts"]})
    recipe = await async_save_recipe(planner.store, dict(SATAY))
    settings = planner.store.settings
    assert safety.recipe_conflicts(recipe, settings)  # the recipe's own judge sees it
    plan = planner.store.get_plan("p")
    day = plan["days"][2]["date"]
    option = {
        "dish": recipe["name"],
        "type": "normal",
        "active_minutes": 25,
        "total_minutes": 35,
        "recipe_id": recipe["id"],
    }
    await async_swap_dish(planner, "p", day, option)
    monday = next(d for d in plan["days"] if d["date"] == day)
    assert monday["dish"] == SATAY["name"]
    assert monday.get("unsafe"), {k: monday.get(k) for k in ("dish", "unsafe", "may")}


NUTS = "Basilikum 40%, solsikkeolie, <b>cashewnødder</b> 8%, parmesan, salt."


async def test_an_automation_adds_a_product_and_nobody_is_told(
    hass: HomeAssistant, init_integration: MockConfigEntry, mock_client: MagicMock
) -> None:
    """Nut allergy. An automation runs middagsro.add_items with REMA's product 7 (PESTO
    GENOVESE: cashew in REMA's own text). By the "told, not stopped" decision it goes on the
    list - but the note is thrown away (services.py add_items ignores what async_clear_items
    returns): no phone message, no notification, nothing in the log. The check reaches nobody."""
    planner = init_integration.runtime_data.planner
    await planner.store.async_set_settings({**planner.store.settings, "allergies": ["nuts"]})
    mock_client.async_get_products.return_value = [make_product(7, "PESTO GENOVESE", 20.0)]
    mock_client.async_get_declarations.return_value = {7: NUTS}
    told: list[Any] = []
    with (
        patch.object(planner, "_async_tell", AsyncMock(side_effect=lambda *a, **k: told.append(a))),
        patch(
            "homeassistant.components.persistent_notification.async_create",
            side_effect=lambda *a, **k: told.append(a),
        ),
    ):
        await hass.services.async_call(
            "middagsro", "add_items", {"items": [{"product_id": 7, "amount": 1}]}, blocking=True
        )
    added = [c.kwargs.get("product_id") for c in mock_client.async_add_to_list.call_args_list]
    assert 7 not in added or told, (added, told)


async def test_guard_the_same_dinner_with_peanuts_listed_is_marked(
    lidl: MockConfigEntry, site: Website
) -> None:
    """Guard (passes): with the peanuts among the ingredients, the same route marks the day.
    So it is only what the dish's name and steps say that the plan's dinners never read."""
    planner = lidl.runtime_data.planner
    await planner.store.async_set_settings({**planner.store.settings, "allergies": ["peanuts"]})
    listed = {
        **SATAY,
        "ingredients": [*SATAY["ingredients"], {"name": "peanuts", "amount": "50 g"}],
    }
    recipe = await async_save_recipe(planner.store, listed)
    plan = planner.store.get_plan("p")
    day = plan["days"][2]["date"]
    option = {"dish": recipe["name"], "type": "normal", "active_minutes": 25,
              "total_minutes": 35, "recipe_id": recipe["id"]}  # fmt: skip
    await async_swap_dish(planner, "p", day, option)
    assert next(d for d in plan["days"] if d["date"] == day).get("unsafe")


from types import SimpleNamespace  # noqa: E402

from custom_components.middagsro import shoplist  # noqa: E402
from custom_components.middagsro.chains import REMA_ID, async_move_line  # noqa: E402

from .test_baskets import _webshop  # noqa: E402
from .test_etilbud import lines  # noqa: E402
from .test_shoplist import _with  # noqa: E402


async def test_to_remas_app_by_name_keeps_glutenfri(
    hass: HomeAssistant, lidl: MockConfigEntry, site: Website
) -> None:
    """A Lidl family with a gluten allergy also has REMA in Middagsro. "Spaghetti" (the
    plan's list says "Spaghetti (glutenfri)") is moved to REMA and sent to REMA's app.
    REMA's search has nothing sure for it, so it goes by name - as plain "Spaghetti"
    (shoplist._by_name: chain_heading or name; only a refused product keeps the word)."""
    planner = lidl.runtime_data.planner
    await planner.store.async_set_settings({**planner.store.settings, "allergies": ["gluten"]})
    pasta = lines(lidl)[2]
    await planner.store.async_save()
    assert pasta.get("free") == ["glutenfri"], pasta
    await async_move_line(planner, "p", pasta["id"], REMA_ID)
    assert pasta.get("free") == ["glutenfri"], pasta  # still shown with the word
    add = AsyncMock()
    rema = SimpleNamespace(
        entry_id="r",
        data={"store": "rema"},
        runtime_data=SimpleNamespace(
            client=_webshop({}), shopping_list=SimpleNamespace(async_add_items=add)
        ),
    )
    await shoplist.async_to_shop(_with(hass, lidl, rema), lidl, "p", REMA_ID, [pasta["id"]])
    written = [item.get("name") for item in add.call_args.args[0]]
    assert all("glutenfri" in str(n) for n in written), written


from custom_components.middagsro.baskets import async_not_for_us  # noqa: E402


async def test_a_yes_at_rema_is_not_a_yes_to_bilkas_product_of_that_number(
    init_integration: MockConfigEntry,
) -> None:
    """The family avoids pork, and once said yes to REMA's product 146674 (remembered from
    plan to plan: store.approved, keyed by the bare number). Bilka's product 146674 is
    another thing (numbers are 5-6 digits in both shops). Moved to Bilka's basket, Bilka's
    HAMBURGERRYG passes on REMA's yes: safety.product_key has no shop in it, and
    async_clear(shop=...) marks with the family's own store.approved."""
    planner = init_integration.runtime_data.planner
    await planner.store.async_set_settings({**planner.store.settings, "avoid": ["pork"]})
    planner.store.approved["146674"] = ["ikke svinekød"]  # REMA's 146674, said yes to once
    bilka_planner = SimpleNamespace(client=AsyncMock(), store=SimpleNamespace(approved={}))
    bilka = SimpleNamespace(runtime_data=SimpleNamespace(planner=bilka_planner))
    found = {"product": {"id": 146674, "name": "HAMBURGERRYG I SKIVER"}}
    why = await async_not_for_us(planner, {"name": "Pålæg"}, found, bilka)  # type: ignore[arg-type]
    assert why, "Bilka's ham passed on a yes given to another shop's product"


async def test_guard_bilkas_ham_without_a_yes_is_refused(
    init_integration: MockConfigEntry,
) -> None:
    """Guard (passes): without REMA's yes the same Bilka product is refused."""
    planner = init_integration.runtime_data.planner
    await planner.store.async_set_settings({**planner.store.settings, "avoid": ["pork"]})
    bilka_planner = SimpleNamespace(client=AsyncMock(), store=SimpleNamespace(approved={}))
    bilka = SimpleNamespace(runtime_data=SimpleNamespace(planner=bilka_planner))
    found = {"product": {"id": 146674, "name": "HAMBURGERRYG I SKIVER"}}
    assert await async_not_for_us(planner, {"name": "Pålæg"}, found, bilka)  # type: ignore[arg-type]


from custom_components.middagsro.planedit import async_keep_day  # noqa: E402


async def test_a_yes_from_a_stale_phone_is_not_a_yes_to_the_new_dinner(
    lidl: MockConfigEntry, site: Website
) -> None:
    """Milk allergy. Phone A shows Tuesday's "Lasagne" (mozzarella: mælkeallergi). Meanwhile
    phone B changes Tuesday to "Fiskegratin" (piskefløde, revet ost). Phone A taps "Behold
    alligevel": middagsro/day/keep sends only {date, why}; async_keep_day stores the yes
    for whatever dish the day has now. The gratin nobody said yes to is no longer marked.
    (A line's yes checks what was shown: safety.as_shown. A day's doesn't.)"""
    planner = lidl.runtime_data.planner
    await planner.store.async_set_settings({**planner.store.settings, "allergies": ["milk"]})
    plan = planner.store.get_plan("p")
    day = plan["days"][2]
    day.update(dish="Lasagne", ingredients=[{"name": "mozzarella", "amount": "125 g"}])
    await planner.store.async_save()
    shown = [u["why"] for u in day.get("unsafe") or []]
    assert shown == ["mælkeallergi"], day.get("unsafe")
    # Phone B: another dinner on the day.
    day.update(dish="Fiskegratin", ingredients=[
        {"name": "torsk", "amount": "600 g"}, {"name": "piskefløde", "amount": "2 dl"},
        {"name": "revet ost", "amount": "100 g"}])  # fmt: skip
    await planner.store.async_save()
    # Phone A, still showing the lasagne.
    await async_keep_day(planner, "p", day["date"], shown)
    assert day.get("unsafe"), "the gratin got the yes that was given to the lasagne"


from .test_etilbud import COOP, log_in  # noqa: E402


async def test_etilbudsavis_keeps_glutenfri_for_another_shop(
    lidl: MockConfigEntry, site: Website
) -> None:
    """Gluten allergy, Lidl family. "Spaghetti" is to be bought in 365discount ("Køb i en
    anden butik", no offer picked) and sent to eTilbudsavis. etilbud.line_item: a line with
    buy_at is written as ``chain_heading or own`` - the plain name, without "(glutenfri)"."""
    planner = lidl.runtime_data.planner
    shared = await log_in(planner.hass)
    await planner.store.async_set_settings({**planner.store.settings, "allergies": ["gluten"]})
    pasta = lines(lidl)[2]
    await async_move_line(planner, "p", pasta["id"], COOP)
    assert pasta.get("free") == ["glutenfri"], pasta
    await shared.async_send(planner, "p", [pasta["id"]])
    sent = [r["name"] for rows in site.rows.values() for r in rows]
    spaghetti = [n for n in sent if "spaghetti" in n.lower()]
    assert spaghetti and all("glutenfri" in n.lower() for n in spaghetti), sent
