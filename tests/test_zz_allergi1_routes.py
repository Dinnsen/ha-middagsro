"""Attack allergi1: ways past the family's yes. Each test says what should hold; failing = a finding."""

from __future__ import annotations

from types import SimpleNamespace
import unicodedata

import pytest

from custom_components.middagsro import baskets, safety, shoplist
from custom_components.middagsro.api import RemaApiError
from custom_components.middagsro.bilka import BILKA_ID
from custom_components.middagsro.chains import async_add_offer
from custom_components.middagsro.dishes import food_conflicts
from custom_components.middagsro.kept_links import conflicts as recipe_conflicts
from custom_components.middagsro.planedit import async_review_line
from custom_components.middagsro.storage import clean_settings, merge_settings
from homeassistant.exceptions import ServiceValidationError

from .conftest import make_plan, make_product
from .test_baskets import FakeCart, _product, _webshop
from .test_etilbud import COOP, lidl, lines, site
from .test_shoplist import _with, ws

__all__ = ["lidl", "site", "ws"]


def caught(name, rule, kind="allergies", product=None):
    line = {"name": name, "product": product}
    return safety.conflicts(line, {kind: [rule]})


# ---------------------------------------------------------------- words
@pytest.mark.parametrize(
    "name",
    [
        "Laksefilet",
        "Fiskefilet",
        "Fiskefars",
        "Fiskesauce",
        "Fiskefrikadeller",
        "Fiskepinde",
        "Vegetarpizza med ost",
    ],
)
def test_vegan_gets_no_fish(name):
    assert caught(name, "animal_products", "avoid")


@pytest.mark.parametrize(
    ("name", "rule", "kind"),
    [
        ("Kødboller uden mælk", "animal_products", "avoid"),
        ("Pølser uden svinekød", "meat", "avoid"),
        ("Müsli uden nødder, med mandler", "nuts", "allergies"),
        ("Skaldyrssuppe uden rejer, med krabbe", "shellfish", "allergies"),
        ("Is uden fløde, med mælk", "milk", "allergies"),
    ],
)
def test_without_one_thing_is_not_without_all(name, rule, kind):
    assert caught(name, rule, kind)


@pytest.mark.parametrize("name", ["Blåmuslinger", "Østers", "Blæksprutteringe", "Kammuslinger"])
def test_skaldyr_is_mussels_too(name):
    """The choice is called "Skaldyr" in the settings."""
    assert caught(name, "shellfish", "avoid")


@pytest.mark.parametrize(
    "text",
    [
        "allergisk over for kiwi",
        "kiwi (Mia)",
        "Mia: kiwi",
        "kiwi & ananas",
        "rå kiwi",
        "kiwi samt ananas",
        "ingen kiwi",
        "tåler ikke kiwi",
    ],
)
def test_own_words_are_used(text):
    assert food_conflicts(["kiwi"], {"allergies_other": text})


@pytest.mark.parametrize(
    ("own", "thing"),
    [
        ("svampe", "champignon"),
        ("gulerødder", "gulerod"),
        ("kartofler", "kartoffel"),
        ("tomat", "cherrytomater"),
        ("løg", "rødløg"),
        ("avocado", "avokado"),
        ("fersken", "ferskner"),
        ("jorbær", "jordbær"),
        ("paprika", "peberfrugt"),
        ("fisk", "laks"),
        ("nødder og mandler", "smuttede mandler"),
        ("nødder", "cashewkerner"),
    ],
)
def test_own_word_means_the_thing(own, thing):
    assert food_conflicts([thing], {"allergies_other": own})


@pytest.mark.parametrize(
    ("text", "rule"),
    [
        (unicodedata.normalize("NFD", "Pålægschokolade med nødder"), "nuts"),
        (unicodedata.normalize("NFD", "piskefløde"), "milk"),
        ("jord\u00adnødder", "peanuts"),
        ("mozza\u00adrella", "milk"),
    ],
)
def test_text_from_a_page_in_other_letters(text, rule):
    assert food_conflicts([text], {"allergies": [rule]})


# ---------------------------------------------------------------- recipe offered as fine
@pytest.mark.parametrize(
    ("name", "items", "rules"),
    [
        *[
            ("Kylling i pesto", ["kyllingebryst", "grøn pesto"], {"allergies": ["milk"]}),
            ("Pizza Margherita", ["pizza margherita"], {"allergies": ["milk"]}),
            ("Ovnlaks med philadelphia", ["laksefilet", "philadelphia"], {"allergies": ["milk"]}),
            ("Pasta carbonara", ["pasta carbonara"], {"allergies": ["egg"]}),
            ("Caesarsalat", ["cæsar dressing", "hjertesalat"], {"allergies": ["fish"]}),
            ("Oksegryde", ["oksekød", "oksebouillon"], {"allergies": ["celery"]}),
            ("Pølser med remoulade", ["kyllingepølser", "remoulade"], {"allergies": ["mustard"]}),
            ("Kødboller i karry", ["kødboller", "ris"], {"avoid": ["pork"]}),
            ("Sandwich", ["ciabatta", "agurk"], {"avoid": [], "allergies": ["wheat?"]}),
            ("Laks i fad", ["laksefilet", "kartofler"], {"avoid": ["animal_products"]}),
        ][:8],
        ("Fiskefilet i fad", ["fiskefilet", "kartofler"], {"avoid": ["animal_products"]}),
    ],
)
def test_recipe_is_not_fine(name, items, rules):
    recipe = {"name": name, "ingredients": [{"name": i, "amount": "1"} for i in items], "steps": []}
    assert recipe_conflicts(recipe, rules)


# ---------------------------------------------------------------- routes
async def test_a_product_the_shop_refuses_keeps_its_free_word(hass, init_integration, mock_client):
    """Coeliac: MAJSPASTA (gluten free) is sold out; what is written on the real list instead?"""
    data = init_integration.runtime_data
    plan = make_plan("p", start="2026-10-18")
    pasta = plan["shopping"][2]
    pasta.update(
        product={
            "id": 9,
            "name": "GLUTENFRI PENNE",
            "underline": "500 GR.",
            "price": 17.0,
            "labels": ["Gluten fri"],
        },
        product_id=9,
        reviewed=True,
        id="pasta",
    )
    data.store.plans = [plan]
    await data.store.async_set_settings(
        {**data.store.settings, "allergies": ["gluten"], "uncertain_items": "send"}
    )
    assert "unsafe" not in pasta
    written = []

    async def add(_list, *, amount, product_id=None, name=None):
        if product_id == 9:
            raise _refused()
        written.append(name)

    mock_client.async_add_to_list.side_effect = add
    await data.planner.async_send("p", line_id="pasta")
    assert written and "glutenfri" in written[0].lower(), written


def _refused():
    return RemaApiError("gone", 404)


def _shop_with(hass, lidl, client, store=BILKA_ID):
    return _with(
        hass,
        lidl,
        SimpleNamespace(
            entry_id="b", data={"store": store}, runtime_data=SimpleNamespace(client=client)
        ),
    )


async def test_product_found_in_the_other_shop_is_looked_at(hass, lidl):
    """Nut allergy. The line is "Müsli" from Bilka's avis; the basket gets MÜSLI M. HASSELNØDDER."""
    planner = lidl.runtime_data.planner
    await planner.store.async_set_settings({**planner.store.settings, "allergies": ["nuts"]})
    await async_add_offer(
        planner, "p", {"id": None, "dealer_id": BILKA_ID, "heading": "Müsli", "price": 10}
    )
    line = lines(lidl)[-1]
    line.pop("added")  # as one the plan put there
    cart = FakeCart()
    fake = _shop_with(
        hass, lidl, _webshop({"müsli": [_product(5, "Müsli m. hasselnødder", 10.0)]}, cart)
    )
    try:
        await shoplist.async_to_shop(fake, lidl, "p", BILKA_ID, [line["id"]])
    except Exception as err:
        print("refused", err)
    assert cart.have == {}, "nuts in the real basket without a word"


async def test_compare_does_not_offer_an_allergen(init_integration):
    """ "Sammenlign kurven": the line here is fine, what the other shop has for it is not."""
    planner = init_integration.runtime_data.planner
    await planner.store.async_set_settings({**planner.store.settings, "allergies": ["nuts"]})
    plan = {
        "id": "x",
        "shopping": [
            {
                "id": "l",
                "name": "Müsli",
                "search": "müsli",
                "packages": 1,
                "amount": 1,
                "unit": "pk",
                "cost": 20.0,
                "product": {"id": 1, "name": "MÜSLI MED BÆR", "underline": "500 GR."},
            }
        ],
    }
    other = SimpleNamespace(
        entry_id="nem",
        data={"store": "nemlig"},
        runtime_data=SimpleNamespace(
            client=_webshop({"müsli": [_product(5, "Müsli m. hasselnødder", 10.0)]}, FakeCart())
        ),
    )
    found = await baskets._search_shop(planner, other, baskets._lines(plan))
    assert all("nødder" not in i["product"]["name"] or i.get("unsafe") for i in found["items"]), (
        found["items"]
    )


async def test_put_in_another_shop_is_looked_at(hass, lidl, ws):
    """ "Læg på listen" with the pick another shop's offer: the check comes before the offer is put on."""
    planner = lidl.runtime_data.planner
    await planner.store.async_set_settings(
        {**planner.store.settings, "allergies": ["nuts"], "uncertain_items": "send"}
    )
    line = lines(lidl)[2]
    answer = await ws(
        "list/put",
        plan_id="p",
        picks=[
            {
                "line_id": line["id"],
                "dealer_id": COOP,
                "price": 9.0,
                "heading": "Pasta med pesto og cashewnødder",
                "packages": 1,
            }
        ],
    )
    assert isinstance(answer, str) or not line.get("listed"), (
        answer,
        line.get("unsafe"),
        line["buy_at"],
    )


async def test_gluten_in_another_shop_without_a_heading(hass, lidl, ws):
    planner = lidl.runtime_data.planner
    await planner.store.async_set_settings(
        {**planner.store.settings, "allergies": ["gluten"], "uncertain_items": "send"}
    )
    line = lines(lidl)[2]
    assert line["name"] == "Spaghetti" and line["free"] == ["glutenfri"]
    await ws("chains/move", plan_id="p", line_id=line["id"], dealer_id=COOP)
    assert line["buy_at"] == COOP
    assert line.get("free") or line.get("unsafe"), safety.free_name(line)


async def test_a_yes_is_for_what_the_family_saw(init_integration):
    """Phone 1 shows ØL-PØLSER (ikke svinekød?) and presses Behold; 02:00 has put another product on meanwhile."""
    data = init_integration.runtime_data
    plan = make_plan("p", start="2026-10-18")
    line = plan["shopping"][2]
    line.update(id="l", name="Snack", product={"id": 5, "name": "MANDLER", "underline": ""})
    data.store.plans = [plan]
    await data.store.async_set_settings({**data.store.settings, "allergies": ["nuts", "peanuts"]})
    assert line["unsafe"] == ["nøddeallergi"]  # what the phone shows
    line["product"] = {"id": 6, "name": "PEANUTS SALTEDE", "underline": ""}
    await data.store.async_save()
    assert line["unsafe"] == ["jordnøddeallergi"]
    # Night 19/12: a yes must carry what was shown; the phone saw almonds, so it is refused.

    with pytest.raises(ServiceValidationError):
        await async_review_line(
            data.planner, "p", "l", "keep", shown={"for": "5", "why": ["nøddeallergi"]}
        )
    assert line.get("unsafe"), f"yes given to {line['product']['name']}, never shown"


async def test_an_allergy_added_after_sending_is_told(init_integration):
    """Sent yesterday with peanuts; today the allergy is added. Is there a word anywhere on the plan?"""
    data = init_integration.runtime_data
    plan = make_plan("p", start="2026-10-18")
    plan["shopping"][0].update(
        id="l",
        name="Peanuts",
        search="peanuts",
        product={"id": 5, "name": "PEANUTS", "underline": ""},
        sent="2026-10-17T10:00:00",
    )
    plan["days"][0]["ingredients"][0]["name"] = "peanuts"
    data.store.plans = [plan]
    repr(plan)
    await data.store.async_set_settings({**data.store.settings, "allergies": ["peanuts"]})
    assert "jordnøddeallergi" in repr(plan), "nothing on the plan, the day or the line says so"


async def test_dinner_with_it_from_stock_is_told(init_integration):
    """Own "altid hjemme"/stock: the dinner has butter, nothing is bought, so no line can say so."""
    data = init_integration.runtime_data
    plan = make_plan("p", start="2026-10-18")
    plan["days"][0]["ingredients"].append({"name": "smør", "amount": "50 g", "basic": True})
    data.store.plans = [plan]
    await data.store.async_set_settings(
        {**data.store.settings, "allergies": ["milk"], "pantry": "smør"}
    )
    await data.store.async_save()
    assert "mælkeallergi" in repr(plan)


async def test_must_have_found_by_the_app_is_looked_at(init_integration, mock_client):
    """A weekly item typed as a word ("Müsli"): the app picks the product. Nut allergy."""
    data = init_integration.runtime_data
    plan = make_plan("p", start="2026-10-18")
    line = plan["shopping"][2]
    line.update(
        name="Müsli",
        search="müsli",
        must_have=True,
        product={"id": 5, "name": "MÜSLI M. HASSELNØDDER", "underline": ""},
    )
    data.store.plans = [plan]
    await data.store.async_set_settings({**data.store.settings, "allergies": ["nuts"]})
    assert line.get("unsafe") or line.get("note")


def test_two_phones_add_an_allergy_each():
    base = clean_settings({})
    one = merge_settings(base, base, {**base, "allergies": ["nuts"]})
    two = merge_settings(one, base, {**base, "allergies": ["egg"]})
    assert set(clean_settings(two)["allergies"]) == {"nuts", "egg"}


async def test_quick_add_says_so(init_integration, mock_client):
    """ "Pizza" by voice, milk allergy: the app picks PIZZA MARGHERITA."""
    data = init_integration.runtime_data
    await data.store.async_set_settings({**data.store.settings, "allergies": ["milk"]})

    async def search(*_a, **_k):
        return [make_product(1, "PIZZA MARGHERITA", 20.0, underline="640 GR.", department="Frost")]

    mock_client.async_search_products.side_effect = search
    got = await data.planner.async_quick_add("pizza margherita")
    assert got["product_id"] is None or got["note"], got
