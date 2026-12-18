"""Tests for the other webshops' baskets (compare and transfer) and item images."""

from __future__ import annotations

from dataclasses import replace
import json
from pathlib import Path
import re
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.typing import WebSocketGenerator

from custom_components.middagsro import baskets
from custom_components.middagsro.api import Product, RemaError
from custom_components.middagsro.bilka import BILKA_ID
from custom_components.middagsro.nemlig import NEMLIG_ID
from custom_components.middagsro.storage import clean_settings
from homeassistant.core import HomeAssistant

from .conftest import make_plan


def _product(pid: int, name: str, price: float | None, image: str | None = None) -> Product:
    return Product(
        id=pid,
        name=name,
        underline="1 stk",
        department=None,
        category=None,
        price=price,
        normal_price=price,
        compare_unit=None,
        compare_unit_price=None,
        is_advertised=False,
        is_campaign=False,
        price_valid_to=None,
        upcoming_price=None,
        upcoming_from=None,
        upcoming_is_advertised=False,
        is_organic=False,
        labels=[],
        image=image,
    )


class FakeCart:
    """A webshop basket: amounts set absolutely, confirmed by one read."""

    pickup_name = "Bilka Kolding"

    def __init__(self, have: dict[int, int] | None = None, lose: int | None = None) -> None:
        self.have = dict(have or {})
        self.lose = lose
        self.set: list[tuple[int, int]] = []

    async def async_list(self) -> Any:
        return SimpleNamespace(
            items=[SimpleNamespace(id=k, amount=v) for k, v in self.have.items()]
        )

    def amount(self, product_id: int, shopping_list: Any = None) -> int:
        return self.have.get(product_id, 0)

    async def async_set_amount(self, product_id: int, amount: int, *, verify: bool = True) -> None:
        self.set.append((product_id, amount))
        if product_id != self.lose:
            self.have[product_id] = amount

    async def async_confirm(self, targets: dict[int, int]) -> set[int]:
        return {pid for pid, amount in targets.items() if self.have.get(pid) == amount}


def _entry(entry_id: str, store: str, client: Any) -> Any:
    family = SimpleNamespace(
        settings=clean_settings({}),
        choice_for=lambda key, shop: None,
        rejected_products=lambda key, shop: set(),
    )
    planner = SimpleNamespace(hass=None, store=family, bilka=None)
    return SimpleNamespace(
        entry_id=entry_id,
        data={"store": store},
        runtime_data=SimpleNamespace(client=client, planner=planner),
    )


def _webshop(results: dict[str, list[Product]], cart: Any = None, prices: bool = True) -> Any:
    async def search(query: str, limit: int = 24) -> list[Product]:
        if query == "boom":
            raise RemaError("nede")
        return results.get(query.lower(), [])

    return SimpleNamespace(
        dealer_id=NEMLIG_ID,
        has_prices=prices,
        cart=cart,
        async_search_products=AsyncMock(side_effect=search),
        async_get_products=AsyncMock(return_value=[]),
    )


def _hass(*entries: Any) -> Any:
    hass = MagicMock()
    hass.config_entries.async_loaded_entries.return_value = list(entries)
    return hass


PLAN = {
    "id": "p1",
    "shopping": [
        {"id": "l1", "name": "Mælk", "search": "mælk", "packages": 2, "cost": 25.9},
        {"id": "l2", "name": "Rugbrød", "cost": 20.0},
        {"id": "l3", "name": "Pizza", "cost": 30.0, "skipped": True},
        {"id": "l4", "name": "Tilbud", "cost": 10.0, "buy_at": "netto"},
        {"id": "l5", "name": "Fejl", "search": "boom"},
        {"id": "l6", "name": "", "search": ""},
    ],
}


async def test_compare_searches_the_other_webshops() -> None:
    """Each webshop gets the lines bought at REMA, priced with the account's prices."""
    rema = _entry("rema", "rema", MagicMock())
    cart = FakeCart()
    nemlig = _entry(
        "nem",
        NEMLIG_ID,
        _webshop(
            {
                "mælk": [_product(1, "Uden pris", None), _product(2, "Letmælk", 11.0, "m.png")],
                "rugbrød": [_product(3, "Rugbrød", 18.5)],
            },
            cart,
        ),
    )
    bilka_local = _entry("bil", BILKA_ID, _webshop({}, None))
    no_prices = _entry("old", NEMLIG_ID, _webshop({}, None, prices=False))
    netto = _entry("net", "netto", _webshop({}))
    result = await baskets.async_compare(
        _hass(rema, nemlig, bilka_local, no_prices, netto), rema, PLAN
    )
    assert result["own"] == {
        "entry_id": "rema",
        "store": "rema",
        "name": "REMA 1000",
        "count": 4,
        "total": 45.9,
        "priced": 2,
    }
    assert [s["entry_id"] for s in result["shops"]] == ["nem", "bil"]
    shop = result["shops"][0]
    assert shop["name"] == "Nemlig.com" and shop["basket"] and shop["pickup"] == "Bilka Kolding"
    assert shop["total"] == 40.5  # 2 x 11 + 18.5
    assert shop["items"][0]["product"] == {
        "id": 2,
        "name": "Letmælk",
        "underline": "1 stk",
        "price": 11.0,
        "image": "m.png",
    }
    assert shop["missing"] == ["Fejl", ""] and shop["missing_cost"] == 0
    assert result["shops"][1]["basket"] is False and result["shops"][1]["total"] == 0


async def test_a_shop_that_cannot_be_searched() -> None:
    """Every search failed: an error, not a basket for 0 kr."""
    rema = _entry("rema", "rema", MagicMock())
    down = _webshop({}, FakeCart())
    down.async_search_products = AsyncMock(side_effect=RemaError("nede"))
    result = await baskets.async_compare(_hass(rema, _entry("nem", NEMLIG_ID, down)), rema, PLAN)
    shop = result["shops"][0]
    assert (shop["error"], shop["failed"], shop["items"]) == (True, 3, [])
    some = _webshop({"mælk": [_product(2, "Letmælk", 11.0)]}, FakeCart())
    result = await baskets.async_compare(_hass(rema, _entry("nem", NEMLIG_ID, some)), rema, PLAN)
    assert (result["shops"][0]["error"], result["shops"][0]["failed"]) == (False, 1)


def _corpus(corpus: dict[str, Any], searches: str, more: str) -> Any:
    """A shop that answers as it really did, followed by its look-alikes: everything else
    it has shown us that shares a word with the search."""

    def product(row: list[Any]) -> Product:
        pid, name, underline, price, department, category, organic = row
        return replace(
            _product(pid, name, price),
            underline=underline,
            department=department,
            category=category,
            is_organic=bool(organic),
        )

    answers = {query.lower(): rows for query, rows in corpus[searches].items()}
    pool: dict[tuple[str, str], list[Any]] = {}
    for query, rows in (*answers.items(), ("", corpus[more])):
        if query != "laksefilet":  # only found by that very word
            for row in rows:
                pool.setdefault((row[1], row[2]), row)

    async def search(query: str, limit: int = 24) -> list[Product]:
        first = answers.get(query.lower(), [])
        shown = {(row[1], row[2]) for row in first}
        words = [w[:5] for w in re.findall(r"[a-zæøå]{3,}", query.lower())]
        rest = [
            (sum(w in row[1].lower() for w in words), row)
            for key, row in pool.items()
            if key not in shown
        ]
        rest = sorted((r for r in rest if r[0]), key=lambda r: -r[0])
        return [product(row) for row in [*first, *(row for _, row in rest)][:limit]]

    shop = _webshop({})
    shop.async_search_products = AsyncMock(side_effect=search)
    return shop


async def test_like_is_compared_with_like() -> None:
    """The shops' own answers for a real week: fillets for fillets, not the first hit."""
    corpus = json.loads((Path(__file__).parent / "corpus" / "nemlig_basket.json").read_text())
    rema = _entry("rema", "rema", MagicMock())
    nemlig = _entry("nem", NEMLIG_ID, _corpus(corpus, "searches", "nemlig_more"))
    bilka = _entry("bil", BILKA_ID, _corpus(corpus, "bilka", "bilka_more"))
    result = await baskets.async_compare(
        _hass(rema, nemlig, bilka), rema, {"id": "p", "shopping": corpus["lines"]}
    )
    shop, other = result["shops"]
    found = {
        item["name"]: (item["product"]["name"], item["packages"], item["cost"])
        for item in shop["items"]
    }
    # Not the cheaper smoked salmon, which the shop's search puts first - nor the dearer
    # piece of salmon: the cheapest of what it surely is, however far down the search.
    assert found["Laks"] == ("Laksefilet m. skind", 1, 90.56)
    # Spice, not the fresh curry paste; minced beef of the same fat, not 14-18%.
    assert found["Karry"] == ("Karry (madras)", 1, 5.91)
    assert found["Hakket oksekød"] == ("Hakket oksekød 8-12%", 1, 96.19)
    # Organic here, so organic there - and the other way round; one can at a time, not twelve.
    assert found["Hakkede tomater"] == ("Hakkede tomater øko.", 4, 67.2)
    assert found["LETMÆLK 1,5% (1 LTR.)"] == ("Letmælk 1,5% øko.", 1, 13.95)
    assert found["Mælk"] == ("Letmælk 1,5%", 2, 21.9)
    # Two tubes of 200 g here are three of 140 g there.
    assert found["Tomatpuré"] == ("Tomatpuré", 3, 18.3)
    # 600 g of sausages by their weight, not by the number in the pack.
    assert found["Pølser"][1] == 2
    # Grated as here, not the fresh ball; "4,0%" is "4%".
    assert found["Revet mozzarella"] == ("Mozzarella ost 15% (revet)", 2, 28.72)
    assert found["Hytteost"] == ("Hytteost 4% øko.", 1, 10.95)
    # Every lemon there is organic: still a lemon, not the lemon biscuits.
    assert found["Citron"] == ("Citron øko.", 1, 5.0)
    assert [found[n][0] for n in ("Hvidløg", "Gulerødder (store)", "Persille", "Purløg")] == [
        "Hvidløg øko.",
        "Gulerødder",
        "Persille krus",
        "Purløg",
    ]
    assert found["Madlavningsfløde"][2] == 27.9
    assert found["Piskefløde eller mælk"][2] == 12.95
    assert found["Fettuccine spinat pasta"][0] == "Fettuccine øko. (frisk)"
    assert found["Lasagneplader"] == ("Lasagneplader", 1, 9.95)  # dry, as here
    # No tortelloni for the fettuccine, but the one its small print says is with spinach.
    assert [i["name"] for i in shop["items"] if i["unsure"]] == []
    assert shop["missing"] == [] and shop["missing_cost"] == 0 and not shop["error"]

    found = {item["name"]: item["product"]["name"] for item in other["items"]}
    assert found == {
        "Laks": "Laksestykke",
        "Fettuccine spinat pasta": "Fettuccine m. spinat og 20% æg",
        "Pesto": "Basilikumspesto",
        "Hakket oksekød": "Hakket oksekød 8-12% fedt",  # not the cheaper "okse- og grisekød"
        "Tomatpuré": "Tomatpuré",
        "Karry": "Karry",
        "Pølser": "Grillpølser 70% kød",
        "Hytteost": "Hytteost naturel 4% fedt øko",  # not the cheaper 0,4 % one
        "Hvidløg": "Hvidløg øko",
        "Persille": "Persille",
    }
    assert "Citron" in other["missing"] and other["missing_cost"] > 5


async def test_a_dish_with_it_is_not_it() -> None:
    """Only fish cakes with salmon, smoked salmon and a pesto pasta: both are missing."""
    rema = _entry("rema", "rema", MagicMock())
    corpus = json.loads((Path(__file__).parent / "corpus" / "nemlig_basket.json").read_text())
    lines = [line for line in corpus["lines"] if line["name"] in ("Laks", "Pesto")]
    cakes = replace(
        _product(1, "Fiskefrikadeller m. laks", 19.95),
        underline="2 STK. / 130 G",
        department="Køl",
        category="Fiskefrikadeller",
    )
    smoked = replace(
        _product(2, "Koldrøget laks", 42.25),
        underline="100 G",
        department="Køl",
        category="Røget fisk og fiskevarer",
    )
    pasta = replace(
        _product(3, "Pasta m. grøn pesto", 26.84),
        underline="275 G",
        department="Køl",
        category="Måltidssalater",
    )
    shop = _webshop({"laks": [cakes, smoked], "pesto": [pasta], "grøn pesto": [pasta]})
    result = await baskets.async_compare(
        _hass(rema, _entry("nem", NEMLIG_ID, shop)), rema, {"id": "p", "shopping": lines}
    )
    assert result["shops"][0]["missing"] == ["Laks", "Pesto"]


async def test_a_doubtful_match_is_marked() -> None:
    """Nothing organic there: the ordinary one, marked to be looked at."""
    rema = _entry("rema", "rema", MagicMock())
    milk = replace(_product(1, "Letmælk", 10.0), underline="1 L", category="Mælk")
    line = {
        "id": "m", "name": "Letmælk", "search": "letmælk", "packages": 1, "cost": 14.0,
        "product": {"id": 9, "name": "LETMÆLK", "underline": "1 LTR. / ARLA", "is_organic": True},
    }  # fmt: skip
    shop = _entry("nem", NEMLIG_ID, _webshop({"letmælk": [milk]}))
    plan = {"id": "p", "shopping": [line]}
    result = (await baskets.async_compare(_hass(rema, shop), rema, plan))["shops"][0]
    assert [(i["product"]["id"], i["unsure"]) for i in result["items"]] == [(1, True)]


def test_cost_counts_the_offer_limit() -> None:
    """Over an offer's limit per order the shop charges the price without the offer."""
    product = _product(1, "Smør", 15.0)
    product.normal_price, product.max_per_order = 25.0, 2
    assert baskets.cost(product, 2) == 30.0
    assert baskets.cost(product, 3) == 55.0
    product.max_per_order = None
    assert baskets.cost(product, 3) == 45.0
    assert baskets.money(0.125) == 0.13 and baskets.money(2.675) == 2.68


async def test_compare_carries_the_shops_own_fees() -> None:
    """With a login the shop's basket gives the fees; a failed read leaves the estimate."""
    rema = _entry("rema", "rema", MagicMock())
    terms = {"mode": "home", "delivery": 29.0, "minimum": 300.0}
    shop = _webshop({"mælk": [_product(2, "Letmælk", 11.0)]}, FakeCart())
    shop.async_terms = AsyncMock(return_value=terms)
    nemlig = _entry("nem", NEMLIG_ID, shop)
    broken = _webshop({}, FakeCart())
    broken.async_terms = AsyncMock(side_effect=RemaError("nede"))
    bilka = _entry("bil", BILKA_ID, broken)
    result = await baskets.async_compare(_hass(rema, nemlig, bilka), rema, PLAN)
    assert result["shops"][0]["terms"] == terms
    assert result["shops"][0]["items"][0]["max_per_order"] is None
    assert result["shops"][1]["terms"] is None
    no_cart = _webshop({}, None)
    no_cart.async_terms = AsyncMock()
    result = await baskets.async_compare(_hass(rema, _entry("x", NEMLIG_ID, no_cart)), rema, PLAN)
    assert result["shops"][0]["terms"] is None
    no_cart.async_terms.assert_not_awaited()


async def test_transfer_sets_at_least_the_amount() -> None:
    """Only what the basket lacks is set, so pressing twice adds nothing."""
    rema = _entry("rema", "rema", MagicMock())
    cart = FakeCart(have={5: 3}, lose=7)
    nemlig = _entry("nem", NEMLIG_ID, _webshop({}, cart))
    hass = _hass(rema, nemlig)
    result = await baskets.async_transfer(
        hass,
        rema,
        "nem",
        [
            {"product_id": 5, "packages": 2},
            {"product_id": 6, "packages": 1},
            {"product_id": 6, "packages": 1},
            {"product_id": 7},
            {"product_id": 0},
        ],
    )
    assert result == {"store": "Nemlig.com", "added": 1, "already": 1, "failed": [7]}
    assert cart.set == [(6, 2), (7, 1)]
    again = await baskets.async_transfer(hass, rema, "nem", [{"product_id": 6, "packages": 2}])
    assert again["added"] == 0 and again["already"] == 1
    nothing = await baskets.async_transfer(hass, rema, "nem", [])
    assert nothing == {"store": "Nemlig.com", "added": 0, "already": 0, "failed": []}


async def test_transfer_needs_a_basket() -> None:
    """A webshop without a login (or not installed) has no basket."""
    rema = _entry("rema", "rema", MagicMock())
    local = _entry("bil", BILKA_ID, _webshop({}, None))
    with pytest.raises(ValueError, match="ingen kurv"):
        await baskets.async_transfer(_hass(rema, local), rema, "bil", [{"product_id": 1}])
    with pytest.raises(ValueError, match="ingen kurv"):
        await baskets.async_transfer(_hass(rema), rema, "nope", [{"product_id": 1}])


@pytest.fixture
def storage_contents() -> dict[str, Any]:
    """One stored plan."""
    return {"plans": [make_plan()]}


async def _ws(client: Any, msg_id: int, **msg: Any) -> dict[str, Any]:
    await client.send_json({"id": msg_id, **msg})
    result: dict[str, Any] = await client.receive_json()
    return result


async def test_websocket_compare_transfer_and_images(
    hass: HomeAssistant,
    init_integration: MockConfigEntry,
    hass_ws_client: WebSocketGenerator,
    mock_client: MagicMock,
) -> None:
    """The panel's commands: compare (no other webshop here), transfer, images."""
    client = await hass_ws_client(hass)
    msg = await _ws(client, 1, type="middagsro/baskets/compare", plan_id="plan-1")
    assert msg["success"]
    assert msg["result"]["shops"] == [] and msg["result"]["own"]["name"] == "REMA 1000"

    msg = await _ws(client, 2, type="middagsro/baskets/compare", plan_id="gone")
    assert not msg["success"]

    msg = await _ws(
        client,
        3,
        type="middagsro/baskets/transfer",
        target_entry_id="nope",
        items=[{"product_id": 1, "packages": 2}],
    )
    assert not msg["success"]
    assert "kurv" in msg["error"]["message"]

    mock_client.async_search_products.reset_mock(side_effect=True)
    mock_client.async_search_products.side_effect = [
        [_product(1, "BROCCOLI", 10.0, "b.png")],
        RemaError("nede"),
        [_product(2, "Uden billede", 5.0)],
    ]
    msg = await _ws(
        client,
        4,
        type="middagsro/items/images",
        names=["BROCCOLI", "FEJL", "INGEN", "BROCCOLI", " "],
    )
    assert msg["result"] == {"BROCCOLI": "b.png", "FEJL": None, "INGEN": None}
    # Kept: asked again, only the failed one is searched again.
    mock_client.async_search_products.side_effect = [[_product(3, "FEJL", 1.0, "f.png")]]
    msg = await _ws(client, 5, type="middagsro/items/images", names=["BROCCOLI", "FEJL"])
    assert msg["result"] == {"BROCCOLI": "b.png", "FEJL": "f.png"}
    # With products: the matched product, so a receipt line can go straight on the list.
    msg = await _ws(
        client, 6, type="middagsro/items/images", names=["BROCCOLI", "INGEN"], products=True
    )
    assert msg["result"] == {
        "BROCCOLI": {"id": 1, "name": "BROCCOLI", "image": "b.png", "price": 10.0},
        "INGEN": {"id": 2, "name": "Uden billede", "image": None, "price": 5.0},
    }
    # By product id: items put on the list in REMA's own app come without a picture.
    mock_client.async_get_products.reset_mock(side_effect=True)
    mock_client.async_get_products.side_effect = [
        [_product(7, "MADSNOR", 10.0, "m.png"), _product(8, "LAURBÆRBLADE", 5.75)],
        RemaError("nede"),
    ]
    msg = await _ws(client, 7, type="middagsro/items/images", ids=[7, 8, 9, 7])
    assert msg["result"] == {"7": "m.png", "8": None, "9": None}
    # Kept: only the unknown one is asked again, and a failure answers nothing.
    msg = await _ws(client, 8, type="middagsro/items/images", ids=[7, 9])
    assert msg["result"] == {"7": "m.png", "9": None}
    assert mock_client.async_get_products.call_args.args[0] == [9]
