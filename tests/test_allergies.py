"""Nothing the family can't have reaches a shop without their yes (safety.py).

Many of the cases are from an attack on 3.1.4b1: products REMA's search really gave.
"""

from __future__ import annotations

from dataclasses import replace
from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.typing import WebSocketGenerator

from custom_components.middagsro import allergens, safety, shoplist
from custom_components.middagsro.candidates import offer_kinds, offer_swap
from custom_components.middagsro.dishes import check_plan, food_conflicts
from custom_components.middagsro.mealplan import recipe_line
from custom_components.middagsro.storage import ALLERGY_OPTIONS, AVOID_OPTIONS
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError

from .conftest import make_plan, make_product
from .test_candidates import offer
from .test_etilbud import Website, lidl, lines, log_in, site

__all__ = ["lidl", "site"]


def test_every_choice_has_words() -> None:
    """Each allergy and thing to avoid that can be chosen is looked for."""
    for rule in (*ALLERGY_OPTIONS, *AVOID_OPTIONS):
        assert rule in allergens.RULES
        assert safety.FOOD_LABELS[rule]
        assert safety.WHAT[rule]


CAUGHT = {
    "milk": "Frisk mozzarella|Friskrevet parmesan|Piskefløde (eller kokosmælk)|Ricotta|Skummetmælk|"
    "Laktosefri mælk|Flødeost|Creme fraiche 18%|Smør til stegning|Brie|Vaniljeis|Risengrød med mælk",
    "egg": "Skrabeæg|Æggeblommer|Æggenudler|Æg|Mayonnaise|Pasta med æg",
    "nuts": "Cashewnødder eller peanuts|Mandel- og kokosmel|Valnødder|Grøn pesto|Saltede mandler",
    "peanuts": "JORDNØDDER SALTEDE|Cashewnødder eller peanuts|Peanutbutter|Jordnøddesmør",
    "gluten": "Kartoffelbrød|Boghvedebrød|TOMAT FOCCACIABRØD|Majstortillas|Pasta med tomat|Pasta|Hvedemel|Rugbrød|Byggryn|Æggenudler|Glutenfri pasta eller spaghetti|Couscous",
    "lactose": "Letmælk|Piskefløde|Feta",
    "fish": "Tun i vand|Tunsalat|Laksefilet|Sardiner i olie|Kulmule|Mørksej",
    "shellfish": "Grønlandske rejer|Rejesalat",
    "pork": "Kyllingebryst med bacon|Hakket gris og okse|Parmaskinke|Pancetta|Pølser|Serranoskinke",
    "beef": "Hakket okse- og svinekød|Ribeye|Cuvette|Hakket oksekød",
    "animal_products": "Frisk laks|Honning|Skrabeæg|Kyllingebryst|Flødeost",
    "meat": "Andebryst|Hakket oksekød|Kyllingelår",
    "sulphites": "Hvidvin|Tørrede abrikoser",
    "spicy": "Rød chili|Sambal oelek",
}
FINE = {
    "milk": "TOMAT PURÉ, 475 GR. / BEAUVAIS|Kokosmælk|Havrefløde|Vegansk ost|Soja yoghurt|Jordnøddesmør|Mælkefri margarine|Mørk "
    "chokolade|Ris|Grise i tern|Radiser|Majs|Plantebaseret fløde",
    "egg": "Pålæg|Æggefri mayonnaise|Vegansk mayonnaise",
    "nuts": "Muskatnød|Kokosmel|Pesto uden nødder|Jordnødder",
    "gluten": "Tomatpasta|TOMAT PASTA|Rød karrypasta|Glutenfrit brød|Risnudler|Glutenfri pasta|Majsmel|Boghvedemel|Ris|Kartoffelmel|Melon|Karamel|Køl",
    "lactose": "Laktosefri mælk|Kokosmælk",
    "fish": "Oksetunge|Kylling",
    "pork": "Kalkunbacon|Oksepølser|Kyllingepølser|Kalkun bacon|Hakket oksekød",
    "beef": "Svinesteak|Plantebøf",
    "animal_products": "Vegansk fars|Kokosmælk|Ris|Tofu|Kartofler|Gulerødder|Løg",
    "meat": "Vegetarpølser|Fiskefrikadeller|Plantefars|Løg",
    "spicy": "Sweet chili sauce|Rød peberfrugt|Mild chili",
}


@pytest.mark.parametrize("rule", CAUGHT)
def test_words_that_break_a_rule(rule: str) -> None:
    missed = [name for name in CAUGHT[rule].split("|") if not safety.has_food(name, rule)]
    assert missed == []


@pytest.mark.parametrize("rule", FINE)
def test_words_that_do_not(rule: str) -> None:
    wrong = {name: safety.has_food(name, rule) for name in FINE[rule].split("|")}
    assert {name: word for name, word in wrong.items() if word} == {}


def test_own_words() -> None:
    """ "Kiwi, jordbær" are looked for; a sentence is only for the AI."""
    assert safety.own_words("kiwi, jordbær og ananas; ikke for stærk mad") == [
        "kiwi",
        "jordbær",
        "ananas",
    ]
    settings = {"allergies_other": "kiwi", "avoid_other": "svampe, lever"}
    assert food_conflicts(["Kiwier", "Svampe", "Leverpostej", "Æble"], settings) == [
        ("Kiwier", "ikke kiwi"),
        ("Svampe", "ikke svampe"),
        ("Leverpostej", "ikke lever"),
    ]


# a line, the product it became, the settings, and why it must be asked about
LINES = [
    ("Glutenfri rasp", ("RASP", "500 GR. / REMA1000", []), {}, ["skal være glutenfri"]),
    ("Glutenfri rasp", ("RASP AF RISMEL", "250 GR.", []), {}, []),
    ("Pasta (gerne glutenfri)", ("PASTA SKRUER", "500 GR.", []), {}, ["skal være glutenfri"]),
    ("Pasta", ("PASTA SKRUER", "500 GR.", []), {"allergies": ["gluten"]}, ["allergi over for gluten"]),
    ("Pasta", ("MAJSPASTA FUSILLI", "500 GR.", ["Gluten fri"]), {"allergies": ["gluten"]}, []),
    ("Mælk", ("LETMÆLK 1,5%", "1 LTR. / ARLA, LACTOFREE", []), {"allergies": ["lactose"]}, []),
    ("Mælk", ("LETMÆLK 1,5%", "1 LTR. / ARLA", []), {"allergies": ["lactose"]}, ["laktoseintolerans"]),
    ("Mælk", ("HAVREDRIK", "1 LTR. / OATLY", []), {"allergies": ["milk"]}, []),
    ("Kokosyoghurt", ("NATUREL YOGHURT", "1 KG. / KLØVER", []), {}, ["skal være kokos"]),
    ("Kokosmælk", ("KOKOSMÆLK", "400 ML.", []), {"allergies": ["milk"]}, []),
    ("Kalkunbacon", ("BACON I SKIVER", "150 GR.", []), {"avoid": ["pork"]}, ["ikke svinekød", "skal være kalkun"]),
    ("Grøn pesto", ("PESTO ALLA GENOVESE", "190 GR.", []), {"allergies": ["nuts"]}, ["nøddeallergi"]),
    ("Fyldt pasta", ("FYLDT PASTA", "200 GR. / MED RICOTTA", []), {"allergies": ["milk"]}, ["mælkeallergi"]),
    ("Vegansk ost", ("ML SKIVEOST 45+", "300 GR.", []), {}, ["skal være vegansk"]),
    ("Kartofler", ("ØKO. KARTOFLER", "1 KG.", []), {"allergies": ["milk", "gluten", "egg"]}, []),
    ("Peanuts", None, {"allergies": ["peanuts"]}, ["jordnøddeallergi"]),
]  # fmt: skip


@pytest.mark.parametrize(("name", "product", "settings", "why"), LINES)
def test_a_line_and_its_product(
    name: str, product: tuple[str, str, list[str]] | None, settings: dict[str, Any], why: list[str]
) -> None:
    line = recipe_line({"name": name, "amount": ""})
    assert line is not None
    if product:
        line["product"] = dict(zip(("name", "underline", "labels"), product, strict=True))
    assert safety.conflicts(line, settings) == why
    # The same item bought in another shop, by its name there.
    if product and not product[2]:
        line.update(product=None, buy_at="x", chain_heading=f"{product[0]} ({product[1]})")
        assert safety.conflicts(line, settings) == why


async def test_never_sent_without_a_yes(
    hass: HomeAssistant,
    init_integration: MockConfigEntry,
    mock_client: MagicMock,
    hass_ws_client: WebSocketGenerator,
) -> None:
    """An allergy set after the plan was made stops the item in every way to the shop."""
    planner = init_integration.runtime_data.planner
    store = planner.store
    plan = make_plan("p", start="2026-10-18")
    plan["shopping"][0].update(name="Peanuts", search="peanuts", reviewed=True, product=None)
    store.plans = [plan]
    line = plan["shopping"][0]
    await store.async_set_settings({**store.settings, "uncertain_items": "send"})
    assert "unsafe" not in line
    await store.async_set_settings({**store.settings, "allergies": ["peanuts"]})
    assert line["unsafe"] == ["jordnøddeallergi"]
    for how in ({}, {"line_id": line["id"]}, {"line_ids": [line["id"]]}, {"part": "all"}):
        with pytest.raises(HomeAssistantError, match="Peanuts"):
            await planner.async_send("p", **how)
    with pytest.raises(HomeAssistantError, match="Peanuts"):
        await shoplist.async_list(init_integration, "p", [{"line_id": line["id"]}])
    # A send nobody watches goes without it.
    await planner.async_send("p", part="all", strict=False)
    assert not line.get("sent")
    # The family says yes to just that: then it goes.
    client = await hass_ws_client(hass)
    await client.send_json(
        {
            "id": 1,
            "type": "middagsro/plan/review",
            "plan_id": "p",
            "line_id": line["id"],
            "action": "keep",
            "shown": {"for": "name:peanuts", "why": ["jordnøddeallergi"]},
        }
    )
    assert (await client.receive_json())["success"]
    assert line["unsafe_ok"] == {"for": "name:peanuts", "why": ["jordnøddeallergi"]}
    assert store.approved == {}  # an allergen is asked about again next time
    await planner.async_send("p", part="all")
    assert line["sent"]
    assert "unsafe" not in line


async def test_not_to_etilbudsavis_either(
    hass: HomeAssistant, lidl: MockConfigEntry, site: Website
) -> None:
    planner = lidl.runtime_data.planner
    shared = await log_in(hass)
    lines(lidl)[0].update(listed="2026-10-12")
    await planner.store.async_set_settings({**planner.store.settings, "avoid": ["beef"]})
    with pytest.raises(HomeAssistantError, match="ikke oksekød"):
        await shared.async_send(planner, "p")
    assert site.rows[7] == []


async def test_quick_add_keeps_the_diet(
    init_integration: MockConfigEntry, mock_client: MagicMock
) -> None:
    """ "Havremælk" is written on the list; cow's milk is not put there instead."""
    milk = make_product(1, "LETMÆLK 1,5%", 12.0, underline="1 LTR. / ARLA", department="Mejeri")
    planner = init_integration.runtime_data.planner

    async def search(*_args: Any, **_kwargs: Any) -> list[Any]:
        return [milk]

    with patch.object(planner.client, "async_search_products", side_effect=search):
        assert (await planner.async_quick_add("havremælk"))["product_id"] is None
        assert (await planner.async_quick_add("letmælk"))["product_id"] == 1


async def test_a_yes_is_for_that_product(init_integration: MockConfigEntry) -> None:
    """Another product on the line is asked about again; a yes about lactose or taste is
    remembered for the product, so the same cheese isn't asked about every week."""
    store = init_integration.runtime_data.store
    settings = {"allergies": ["lactose", "nuts"], "avoid": []}
    line: dict[str, Any] = {"name": "Parmesan", "product": {"id": 5, "name": "PARMESAN REVET"}}
    plan = {"shopping": [line]}
    safety.mark_plan(plan, settings, store.approved)
    assert line["unsafe"] == ["laktoseintolerans"]
    safety.approve(line, store.approved)
    safety.mark_plan(plan, settings, store.approved)
    assert not safety.is_unsafe(line)
    line["product"] = {"id": 6, "name": "GRANA PADANO"}
    safety.mark_plan(plan, settings, store.approved)
    assert line["unsafe"] == ["laktoseintolerans"]
    other = {"name": "Parmesan til pasta", "product": {"id": 5, "name": "PARMESAN REVET"}}
    safety.mark_plan({"shopping": [other]}, settings, store.approved)
    assert not safety.is_unsafe(other)
    await store.async_save()
    assert store.approved == {"11dec|5": ["laktoseintolerans"]}  # r4mad S4: by shop and product


def test_a_name_says_free_from() -> None:
    """Without a product (Lidl, Netto) the name itself asks for the free-from version."""
    settings = {"allergies": ["gluten", "lactose"], "avoid": []}
    for name, text in (
        ("Spaghetti", "Spaghetti (glutenfri)"),
        ("Glutenfri pasta", "Glutenfri pasta"),
        ("Kartofler", "Kartofler"),
        ("Piskefløde", "Piskefløde (laktosefri)"),
        ("Lasagne med ost", "Lasagne med ost (glutenfri, laktosefri)"),
    ):
        line: dict[str, Any] = {"name": name, "product": None}
        safety.mark_plan({"shopping": [line]}, settings)
        assert safety.free_name(line) == text
        assert not safety.is_unsafe(line)


PASTA = make_product(1, "PASTA SKRUER", 7.0, underline="500 GR.", department="Kolonial")
FREE = replace(
    make_product(2, "MAJSPASTA FUSILLI", 17.0, underline="500 GR.", department="Kolonial"),
    labels=["Gluten fri"],
)
MILK = make_product(3, "LETMÆLK 1,5%", 12.0, underline="1 LTR. / ARLA", department="Mejeri")
LACTO = make_product(
    4, "LETMÆLK 1,5%", 16.0, underline="1 LTR. / ARLA, LACTOFREE", department="Mejeri"
)
YOGHURT = make_product(5, "NATUREL YOGHURT", 9.95, underline="1 KG.", department="Mejeri")
BACON = make_product(6, "BACON I SKIVER", 13.0, underline="150 GR.", department="Køl")
HAM = make_product(7, "KOGT SKINKE", 13.0, underline="140 GR.", department="Køl")
SHELF = {
    "pasta": [PASTA, FREE],
    "mælk": [MILK, LACTO],
    "yog": [YOGHURT],
    "bacon": [BACON],
    "skinke": [HAM],
}


@pytest.mark.parametrize(
    ("name", "settings", "extra"),
    [
        ("Pasta", {"allergies": ["gluten"]}, {}),
        ("Pasta", {"allergies": ["gluten"]}, {"product_id": 1}),  # the recipe's own
        ("Mælk", {"allergies": ["lactose"], "milk_organic": False}, {}),
        ("Kokosyoghurt", {"allergies": ["milk"]}, {}),
        ("Havreyoghurt", {"avoid": ["animal_products"]}, {}),
        ("Kalkunbacon", {"avoid": ["pork"]}, {}),
        ("Kyllingeskinke", {"avoid": ["pork"]}, {}),
        ("Pasta (gerne glutenfri)", {}, {}),
        ("Mælk (kan være plantebaseret)", {"milk_organic": False}, {}),
    ],
)
async def test_matched_by_whatever_way(
    init_integration: MockConfigEntry,
    mock_client: MagicMock,
    name: str,
    settings: dict[str, Any],
    extra: dict[str, Any],
) -> None:
    """The right free-from product, or the family is asked: never the ordinary one."""

    async def search(query: str, limit: int = 15, at: Any = None) -> list[Any]:
        return next((found for word, found in SHELF.items() if word in query.lower()), [])

    async def products(ids: list[int], at: Any = None) -> list[Any]:
        return [p for found in SHELF.values() for p in found if p.id in ids]

    mock_client.async_search_products.side_effect = search
    mock_client.async_get_products.side_effect = products
    data = init_integration.runtime_data
    await data.store.async_set_settings(settings)
    line = recipe_line({"name": name, "amount": ""})
    assert line is not None
    line.update(extra)
    await data.planner._async_match(line)
    bought = (line.get("product") or {}).get("id")
    safety.mark_plan({"shopping": [line]}, data.store.settings)
    assert bought in (2, 4, None) or safety.is_unsafe(line)


def test_offer_does_not_replace_a_free_from_item() -> None:
    by_kind = offer_kinds([offer("REMA 1000 Pasta", 5.0, "500 g")])
    linked = {"id": 2, "underline": "400 GR.", "name": "GLUTENFRI PASTA"}
    assert offer_swap({"name": "Glutenfri pasta", "product": linked}, 15.0, False, by_kind) is None
    assert offer_swap({"name": "Pasta", "product": linked}, 15.0, False, by_kind) is None
    ordinary = {**linked, "name": "PASTA SKRUER"}
    assert offer_swap({"name": "Pasta", "product": ordinary}, 15.0, False, by_kind) is not None


def test_check_plan_sees_an_item_no_dish_uses() -> None:
    plan = make_plan()
    plan["shopping"][1]["name"] = "Piskefløde"
    for day in plan["days"]:
        day["uses"] = []
    settings = {"leftover_days": 1, "max_vegetarian": 7, "allergies": ["milk"], "avoid": []}
    found = check_plan(plan, settings, recent=[], due_ids=set())
    assert any("Piskefløde" in problem and "mælkeallergi" in problem for problem in found)
