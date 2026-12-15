"""Nemlig.com: login, prices, the offer page as the week's avis, and the basket."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from unittest.mock import AsyncMock, patch

import aiohttp
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.test_util.aiohttp import (
    AiohttpClientMocker,
    AiohttpClientMockResponse,
)
from yarl import URL

from custom_components.middagsro.api import RemaAuthError, RemaConnectionError, ShoppingList
from custom_components.middagsro.bilka import BilkaError
from custom_components.middagsro.const import DOMAIN
from custom_components.middagsro.nemlig import (
    AUTH_COOKIE,
    BFF,
    NEMLIG_ID,
    SEARCH,
    SITE,
    NemligClient,
    NemligError,
    NemligQueueError,
    basket_items,
    basket_terms,
    bff_blocks,
    bff_offer,
    cheapest_slot,
    new_session_kwargs,
    offer_groups,
    to_offer,
    to_product,
    week_of,
)
from custom_components.middagsro.store_client import (
    CONF_STORE,
    NemligStoreClient,
    rema_only,
    store_name,
)
from homeassistant.config_entries import SOURCE_REAUTH, SOURCE_RECONFIGURE, SOURCE_USER
from homeassistant.const import CONF_EMAIL, CONF_PASSWORD
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .conftest import EMAIL, PASSWORD

SETTINGS = {
    "DeliveryZoneId": 44,
    "TimeslotUtc": "2026110514-120-900",
    "CombinedProductsAndSitecoreTimestamp": "wQvG-4Y6-IDRfkXU6",
    "UserId": "2630735",
}
BASE = f"{SITE}/webapi/wQvG-4Y6-IDRfkXU6/2026110514-120-900/44/2630735"
MILK = {
    "Id": "701012",
    "Name": "Letmælk 1,5% øko.",
    "Category": "Køl",
    "Description": "1 l / Arla ØKO",
    "Price": 13.95,
    "UnitPriceCalc": 13.95,
    "UnitPriceLabel": "kr/l",
    "Labels": ["Øko (dansk)", "Discount"],
    "PrimaryImage": "https://nemlig.com/img.jpg",
    "ProductMainGroupName": "Mejeri",
    "ProductSubGroupName": "Letmælk",
    "Availability": {"IsDeliveryAvailable": True},
}
JERSEY = {
    "Id": "5062510",
    "Name": "Letmælk 25% jersey øko.",
    "Description": "1 l / Naturmælk",
    "Price": 17.26,
    "UnitPriceLabel": "kr/l",
    "Labels": [],
    "Campaign": {
        "MinQuantity": 3,
        "CampaignPrice": 48.0,
        "IntervalStart": "2026-11-01T23:00:00Z",
        "IntervalEnd": "2026-11-08T22:59:59Z",
    },
}
PAGE = {
    "Settings": SETTINGS,
    "content": [
        {"TemplateName": "productlistshowallspot", "Heading": "Ugens Priskup",
         "ProductGroupId": "19046154-e839-4d3c-ad7f-9b5e4c9f9a9a"},
        {"TemplateName": "productlistshowallspot", "Heading": "Favoritter på tilbud",
         "ProductGroupId": "2b70a03a-2696-4820-bb8b-39e7502d103c"},
        {"children": [{"TemplateName": "productlistshowallspot", "Heading": "Skarp pris",
                       "ProductGroupId": "106c6141-1fca-4a06-8b02-8c9df6219c5a"}]},
        {"TemplateName": "banner", "ProductGroupId": "not-a-group"},
    ],
}  # fmt: skip


def basket(amount: int = 1) -> dict[str, Any]:
    return {
        "Lines": [
            {"Id": "2301199", "Name": "Agurk", "Quantity": amount, "ItemPrice": 10.0,
             "Description": "1 stk."},
            {"Id": "0", "Name": "Pose", "Quantity": 1},
        ]
    }  # fmt: skip


def login_mocks(aioclient_mock: AiohttpClientMocker, uid: str = "2630735") -> None:
    aioclient_mock.get(f"{SITE}/", text="<html></html>")
    aioclient_mock.get(f"{SITE}/webapi/Token", json={"access_token": "token", "expires_in": 300})
    aioclient_mock.post(f"{SITE}/webapi/login", json={"RedirectUrl": "/", "MergeSuccessful": True})
    aioclient_mock.get(f"{SITE}/webapi/user/GetCurrentUser", json={"DebitorId": uid})


QUEUE = (
    "https://nemlig.queue-it.net/?c=nemlig&e=nemligprod&t=https%3A%2F%2Fwww.nemlig.com%2F"
    "&kupver=cloudflare-4.2.2"
)
BACK = f"{SITE}/?queueittoken=e_nemligprod~q_1~ts_1~rt_safetynet~h_abc"


def client(hass: HomeAssistant) -> NemligClient:
    return NemligClient(async_get_clientsession(hass), EMAIL, PASSWORD)


def test_products_offers_and_basket() -> None:
    product = to_product(MILK)
    assert product is not None
    assert (product.id, product.price, product.underline) == (701012, 13.95, "1 L / ARLA ØKO")
    assert (product.department, product.category, product.compare_unit) == (
        "Mejeri",
        "Letmælk",
        "l",
    )
    # "Discount" alone is Nemlig's everyday mark, not an offer.
    assert product.is_organic and not product.is_campaign and not product.is_advertised
    assert to_product({**MILK, "Availability": {"IsDeliveryAvailable": False}}) is None
    assert to_product({"Id": "x", "Name": "Mælk", "Price": 1}) is None
    assert to_product({"Id": "1", "Name": "Mælk", "Price": "?"}) is None
    start, end = week_of(datetime(2026, 11, 4, 12, tzinfo=UTC))
    assert (start.weekday(), start.hour, end.weekday()) == (0, 0, 6)
    offer = to_offer(JERSEY, start, end)
    assert offer is not None
    assert (offer.price, offer.quantity, offer.product_ids) == (48.0, "3 stk.", (5062510,))
    assert offer.description.startswith("3 for 48.00 kr.")
    assert offer.valid_to == "2026-11-08T22:59:59Z"
    plain = to_offer(MILK, start, end)
    assert plain is not None and plain.price == 13.95 and plain.valid_from == start.isoformat()
    assert to_offer({"Id": "1"}, start, end) is None
    items = basket_items(basket(2))
    assert [(i.id, i.amount, i.price) for i in items] == [(2301199, 2, 10.0)]
    assert basket_items({"Lines": ["x", {"Id": "1", "Quantity": 0}]}) == []
    with pytest.raises(NemligError):
        basket_items({"Lines": [{"Id": "1", "Quantity": "many"}]})
    groups = offer_groups(PAGE["content"])
    assert [h for h, _g in groups] == ["Ugens Priskup", "Skarp pris"]  # no favourites
    assert store_name(NEMLIG_ID) == "Nemlig.com"
    assert "REMA's opskrifter" in rema_only(NEMLIG_ID)
    assert not any("Priser på alle varer" in line for line in rema_only(NEMLIG_ID))


async def test_login_search_offers_and_basket(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    nemlig = client(hass)
    login_mocks(aioclient_mock)
    assert await nemlig.async_login() == 2630735
    assert await nemlig.async_login() == 2630735  # logged in already: only the token
    login = next(c for c in aioclient_mock.mock_calls if str(c[1]).endswith("/webapi/login"))
    assert login[3]["Authorization"] == "Bearer token"

    aioclient_mock.get(f"{BFF}/page", status=404)  # the old offer lists stand in
    aioclient_mock.get(f"{SITE}/tilbud", json=PAGE)
    aioclient_mock.get(
        f"{BASE}/Products/GetByProductGroupId",
        json={"Products": [JERSEY, MILK, JERSEY, "x", {"Id": "0"}]},
    )
    offers = await nemlig.async_offers()
    assert [o.id for o in offers] == ["nemlig-5062510", "nemlig-701012"]
    assert await nemlig.async_offers() is offers  # kept for an hour
    catalogs = await nemlig.async_catalogs()
    assert catalogs[0].label.startswith("Nemlig.com tilbud uge ")
    assert catalogs[0].offer_count == 2
    assert [p.id for p in nemlig.known([5062510, 1])] == [5062510]

    aioclient_mock.get(SEARCH, json={"Products": {"Products": [MILK, "x"]}})
    found = await nemlig.async_search("  Letmælk ", 5)
    assert [p.id for p in found] == [701012]
    assert await nemlig.async_search("letmælk", 5) == found  # cached
    assert await nemlig.async_search(" ") == []
    search = next(c for c in aioclient_mock.mock_calls if str(c[1]).startswith(SEARCH))
    assert search[1].query["deliveryZoneId"] == "44"

    aioclient_mock.get(f"{SITE}/webapi/basket/GetBasket", json=basket(1))
    aioclient_mock.post(f"{SITE}/webapi/basket/AddToBasket", json=basket(1))
    shopping = await nemlig.async_list()
    assert shopping.name == "Nemlig.com" and nemlig.amount(2301199) == 1
    await nemlig.async_set_amount(2301199, 1)
    assert any("AddToBasket" in str(c[1]) for c in aioclient_mock.mock_calls)
    with pytest.raises(NemligError):
        await nemlig.async_set_amount(2301199, 3)  # the basket still has 1
    await nemlig.async_set_amount(5, 2, verify=False)
    assert await nemlig.async_confirm({}) == set()
    nemlig._amounts.clear()
    assert nemlig.amount(2301199, ShoppingList(id=1, name="x", items=shopping.items)) == 1
    await nemlig.async_select_location()


async def test_login_rejected_and_errors(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    nemlig = client(hass)
    aioclient_mock.get(f"{SITE}/", text="")
    aioclient_mock.get(f"{SITE}/webapi/Token", json={"access_token": "token"})
    aioclient_mock.post(f"{SITE}/webapi/login", status=400)
    with pytest.raises(RemaAuthError):
        await nemlig.async_login()
    aioclient_mock.clear_requests()
    aioclient_mock.get(f"{SITE}/", text="")
    aioclient_mock.get(f"{SITE}/webapi/Token", json={"access_token": "token"})
    aioclient_mock.post(f"{SITE}/webapi/login", json={"ErrorMessage": "Forkert"})
    with pytest.raises(RemaAuthError):
        await nemlig.async_login()
    aioclient_mock.clear_requests()
    aioclient_mock.get(f"{SITE}/", text="")
    aioclient_mock.get(f"{SITE}/webapi/Token", json={"access_token": "token"})
    aioclient_mock.post(f"{SITE}/webapi/login", json={"RedirectUrl": "/"})
    aioclient_mock.get(f"{SITE}/webapi/user/GetCurrentUser", json={})
    with pytest.raises(RemaAuthError):
        await nemlig.async_login()
    aioclient_mock.clear_requests()
    aioclient_mock.get(f"{SITE}/", text="")
    aioclient_mock.get(f"{SITE}/webapi/Token", json={})
    with pytest.raises(NemligError):
        await nemlig.async_login()
    aioclient_mock.clear_requests()
    aioclient_mock.get(f"{SITE}/", text="")
    aioclient_mock.get(f"{SITE}/webapi/Token", json={"access_token": "token"})
    aioclient_mock.post(f"{SITE}/webapi/login", status=500)
    with pytest.raises(NemligError):
        await nemlig.async_login()
    aioclient_mock.clear_requests()
    aioclient_mock.get(f"{SITE}/", exc=aiohttp.ClientError("secret"))
    with pytest.raises(RemaConnectionError):
        await nemlig.async_login()
    aioclient_mock.clear_requests()
    # A real queue: the waiting room answers with its page.
    aioclient_mock.get(f"{SITE}/", status=302, headers={"Location": QUEUE})
    aioclient_mock.get(QUEUE, text="<html>Du er i kø</html>")
    with pytest.raises(NemligQueueError, match="kø"):
        await nemlig.async_login()
    aioclient_mock.clear_requests()
    aioclient_mock.get(f"{SITE}/webapi/Token", status=302, headers={"Location": "/other"})
    with pytest.raises(NemligError, match="videre"):
        await nemlig._async_token(force=True)
    aioclient_mock.clear_requests()
    aioclient_mock.get(f"{SITE}/webapi/Token", exc=TimeoutError())
    with pytest.raises(RemaConnectionError):
        await nemlig._async_token(force=True)


async def test_login_passes_the_waiting_room(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """Front page -> Queue-it -> back with a token -> the page: then the login goes on."""
    nemlig = client(hass)
    aioclient_mock.get(BACK, status=302, headers={"Location": "/"})
    aioclient_mock.get(QUEUE, status=302, headers={"Location": BACK})
    front = 0

    async def front_page(method: str, url: Any, data: Any) -> AiohttpClientMockResponse:
        nonlocal front
        front += 1
        if front == 1:  # no accept cookie yet
            return AiohttpClientMockResponse(method, url, status=302, headers={"Location": QUEUE})
        return AiohttpClientMockResponse(method, url, text="<html></html>")

    aioclient_mock.get(f"{SITE}/", side_effect=front_page)
    aioclient_mock.get(f"{SITE}/webapi/Token", json={"access_token": "token"})
    aioclient_mock.post(f"{SITE}/webapi/login", json={"RedirectUrl": "/"})
    aioclient_mock.get(f"{SITE}/webapi/user/GetCurrentUser", json={"DebitorId": "2630735"})
    assert await nemlig.async_login() == 2630735
    pages = [
        (c[1].host, c[1].path, "queueittoken" in c[1].query)
        for c in aioclient_mock.mock_calls
        if c[0] == "GET"
    ][:4]
    assert pages == [
        ("www.nemlig.com", "/", False),
        ("nemlig.queue-it.net", "/", False),
        ("www.nemlig.com", "/", True),
        ("www.nemlig.com", "/", False),
    ]
    # Browser-like for the pages, and never anywhere but Nemlig.com and Queue-it.
    assert aioclient_mock.mock_calls[1][3]["Accept"].startswith("text/html")

    aioclient_mock.clear_requests()
    aioclient_mock.get(f"{SITE}/", status=302, headers={"Location": "https://evil.example/"})
    with pytest.raises(NemligError, match="ukendt side"):
        await nemlig.async_login(force=True)
    aioclient_mock.clear_requests()
    aioclient_mock.get(f"{SITE}/", status=302, headers={"Location": QUEUE})
    aioclient_mock.get(QUEUE, status=302, headers={"Location": f"{SITE}/"})
    with pytest.raises(NemligQueueError, match="frem og tilbage"):
        await nemlig.async_login(force=True)
    aioclient_mock.clear_requests()
    aioclient_mock.get(f"{SITE}/", status=503)
    with pytest.raises(NemligError, match="HTTP 503"):
        await nemlig.async_login(force=True)
    aioclient_mock.clear_requests()
    aioclient_mock.get(f"{SITE}/", status=302, headers={"Location": QUEUE})
    aioclient_mock.get(QUEUE, exc=aiohttp.ClientError("secret"))
    with pytest.raises(RemaConnectionError):
        await nemlig.async_login(force=True)
    assert new_session_kwargs()["cookie_jar"]._quote_cookie is False


async def test_api_call_sent_to_the_queue_passes_it_again(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """An API call sent to the waiting room (the cookie ran out) goes through it and again."""
    nemlig = client(hass)
    calls = 0

    async def token(method: str, url: Any, data: Any) -> AiohttpClientMockResponse:
        nonlocal calls
        calls += 1
        if calls == 1:
            return AiohttpClientMockResponse(method, url, status=302, headers={"Location": QUEUE})
        return AiohttpClientMockResponse(method, url, json={"access_token": "fresh"})

    aioclient_mock.get(f"{SITE}/webapi/Token", side_effect=token)
    aioclient_mock.get(f"{SITE}/", text="<html></html>")
    assert await nemlig._async_token(force=True) == "fresh"
    assert calls == 2
    # Still sent there after passing: a real queue.
    aioclient_mock.clear_requests()
    aioclient_mock.get(f"{SITE}/webapi/Token", status=302, headers={"Location": QUEUE})
    aioclient_mock.get(f"{SITE}/", text="<html></html>")
    with pytest.raises(NemligQueueError):
        await nemlig._async_token(force=True)


async def test_session_ended_logs_in_again(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    nemlig = client(hass)
    login_mocks(aioclient_mock)
    aioclient_mock.get(f"{SITE}/webapi/basket/GetBasket", status=401)
    with pytest.raises(RemaAuthError):
        await nemlig.async_list()  # twice rejected
    logins = [c for c in aioclient_mock.mock_calls if str(c[1]).endswith("/webapi/login")]
    assert len(logins) == 2
    aioclient_mock.clear_requests()
    login_mocks(aioclient_mock)
    aioclient_mock.get(f"{SITE}/webapi/basket/GetBasket", json=["not", "a", "basket"])
    with pytest.raises(NemligError):
        await nemlig.async_list()
    aioclient_mock.clear_requests()
    login_mocks(aioclient_mock)
    aioclient_mock.get(f"{SITE}/tilbud", json={"Settings": {}})
    aioclient_mock.get(f"{SITE}/webapi/basket/GetBasket", json=basket(1))
    with pytest.raises(NemligError):
        await nemlig.async_search("mælk")
    aioclient_mock.clear_requests()
    login_mocks(aioclient_mock)
    aioclient_mock.get(f"{BFF}/page", status=500)
    aioclient_mock.get(f"{SITE}/tilbud", json=PAGE)
    aioclient_mock.get(f"{BASE}/Products/GetByProductGroupId", status=500)
    assert await nemlig.async_offers() == []
    aioclient_mock.post(f"{SITE}/webapi/basket/AddToBasket", exc=TimeoutError())
    aioclient_mock.get(f"{SITE}/webapi/basket/GetBasket", json=basket(2))
    await nemlig.async_set_amount(2301199, 2)  # timed out, but the basket has it


def test_campaign_prices() -> None:
    """The basket's price: CampaignPrice for a discount (also above Price), TotalPrice
    for a multi-buy; a gift, a sold-out product and the Discount label are no offers."""
    hit = {"Id": "1", "Name": "Smør", "Price": 25.0, "UnitPriceCalc": 100.0}
    discount = {
        "Type": "ProductCampaignDiscount",
        "CampaignPrice": 19.95,
        "CampaignUnitPrice": 79.8,
        "MaxQuantity": 2,
        "IntervalEnd": "2026-12-06T22:59:59Z",
    }
    product = to_product({**hit, "Campaign": discount})
    assert product is not None
    assert (product.price, product.normal_price, product.compare_unit_price) == (19.95, 25.0, 79.8)
    assert product.is_campaign and product.max_per_order == 2
    assert product.price_valid_to == "2026-12-06T22:59:59Z"
    offer = to_offer({**hit, "Campaign": discount}, *week_of(datetime(2026, 12, 2, tzinfo=UTC)))
    assert offer is not None
    assert (offer.price, offer.pre_price) == (19.95, 25.0)
    assert offer.description and "(max 2 stk.)" in offer.description

    # "God pris": the basket charges CampaignPrice, above Price. The price, no offer.
    dearer = to_product({**hit, "Campaign": {"CampaignPrice": 29.0, "Code": "K"}})
    assert dearer is not None
    assert (dearer.price, dearer.normal_price, dearer.is_campaign) == (29.0, 29.0, False)
    assert dearer.max_per_order is None

    gift = to_product(
        {
            **hit,
            "Campaign": {
                "Type": "ProductCampaignFreeProduct",
                "CampaignPrice": 0.0,
                "MaxQuantity": 1,
            },
        }
    )
    assert gift is not None and (gift.price, gift.is_campaign) == (25.0, False)

    multi = {"MinQuantity": 3, "TotalPrice": 60.0, "CampaignPrice": 20.0}
    three = to_product({**hit, "Campaign": multi})
    assert three is not None and (three.price, three.is_campaign) == (25.0, True)
    offer = to_offer({**hit, "Campaign": multi}, *week_of(datetime(2026, 12, 2, tzinfo=UTC)))
    assert offer is not None
    assert (offer.price, offer.quantity, offer.pre_price) == (60.0, "3 stk.", 75.0)

    sold_out = {**hit, "Availability": {"IsDeliveryAvailable": True, "IsAvailableInStock": False}}
    assert to_product(sold_out) is None
    plain = to_product({**hit, "Labels": ["Discount"], "DiscountItem": True})
    assert plain is not None and not plain.is_campaign
    assert to_product({**hit, "Price": 0.125}).price == 0.13  # half up to whole øre


OFFER_PAGE = {
    "pageContent": [
        {"contentType": "AdformBanner"},
        {"contentType": "ProductList", "header": {"title": "Skarp pris"}, "products": [
            {"id": "11", "title": "Short ribs", "description": "1 kg", "price": 10000,
             "priceOriginal": None, "campaignLines": [{"text": "Skarp pris"}],
             "pricePerUnit": {"value": 10000, "unitType": "Weight"},
             "availability": {"type": "Available"},
             "image": {"source": "https://img/11.webp"}},
            {"id": "12", "title": "Udsolgt", "price": 500, "availability": {"type": "SoldOut"}},
        ]},
        {"contentType": "ProductList", "header": {"title": "Undgå madspild"}, "products": [
            {"id": "13", "title": "Kort dato", "price": 500, "priceOriginal": 1000},
        ]},
        {"contentType": "ProductList", "header": {
            "title": "Mejeri og æg", "button": {"label": "Se alle", "url": "/tilbud/mejeri-og-aeg"}},
         "products": [{"id": "21", "title": "Smør", "price": 1500, "priceOriginal": 2500}]},
        {"contentType": "ProductList", "header": {
            "title": "Drikkevarer", "button": {"label": "Se alle", "url": "/tilbud/drikkevarer"}},
         "products": [{"id": "31", "title": "Cola", "price": 2000, "priceOriginal": 2500}]},
    ]
}  # fmt: skip
DAIRY_PAGE = {
    "pageContent": [
        {"contentType": "ProductList", "header": {"title": "Lurpak kun 12 kr."}, "products": [
            {"id": "21", "title": "Smør", "price": 1500, "priceOriginal": 2500},
            {"id": "22", "title": "Ost", "price": 3000, "priceOriginal": None,
             "campaignBadge": {"primaryText": "God pris"}},
            {"id": "23", "title": "Yoghurt", "price": 1200, "priceOriginal": 1500,
             "campaignLines": [{"text": "2 stk. 15,-"}], "labelMaxQuantity": 4},
            {"id": "24", "title": "Gave", "price": 0, "priceOriginal": 2000},
            {"id": "25", "title": "Dyrere", "price": 3000, "priceOriginal": 2500},
        ]},
    ]
}  # fmt: skip


def test_offer_page_data() -> None:
    blocks = bff_blocks(OFFER_PAGE)
    assert [(h, p) for h, p, _i in blocks] == [
        ("Skarp pris", ""),
        ("Undgå madspild", ""),
        ("Mejeri og æg", "/tilbud/mejeri-og-aeg"),
        ("Drikkevarer", "/tilbud/drikkevarer"),
    ]
    assert bff_blocks("x") == []
    start, end = week_of(datetime(2026, 12, 2, tzinfo=UTC))
    pair = bff_offer(blocks[0][2][0], start, end, listed=True)
    assert pair is not None
    offer, product = pair
    assert (offer.id, offer.price, offer.pre_price) == ("nemlig-11", 100.0, None)
    assert (product.compare_unit, product.compare_unit_price) == ("kg", 100.0)
    assert product.image == "https://img/11.webp"
    assert bff_offer(blocks[0][2][1], start, end, listed=True) is None  # sold out
    items = DAIRY_PAGE["pageContent"][0]["products"]
    found = [bff_offer(i, start, end, listed=False) for i in items]
    assert [p[0].id if p else None for p in found] == ["nemlig-21", None, "nemlig-23", None, None]
    yoghurt = found[2]
    assert yoghurt is not None
    assert (yoghurt[0].price, yoghurt[0].quantity, yoghurt[1].max_per_order) == (15.0, "2 stk.", 4)
    assert bff_offer({"id": "x"}, start, end, listed=True) is None


async def test_offers_from_the_offer_page(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """The offer lists, then every category's own page; a page that fails keeps its block."""
    nemlig = client(hass)
    login_mocks(aioclient_mock)

    async def page(method: str, url: Any, data: Any) -> AiohttpClientMockResponse:
        path = url.query["path"]
        if path == "/tilbud":
            return AiohttpClientMockResponse(method, url, json=OFFER_PAGE)
        if path == "/tilbud/mejeri-og-aeg":
            return AiohttpClientMockResponse(method, url, json=DAIRY_PAGE)
        return AiohttpClientMockResponse(method, url, status=500)

    aioclient_mock.get(f"{BFF}/page", side_effect=page)
    offers = await nemlig.async_offers()
    # Skarp pris first; madspild left out; Drikkevarer's page failed: its block stands in.
    assert [o.id for o in offers] == ["nemlig-11", "nemlig-31", "nemlig-21", "nemlig-23"]
    assert [p.id for p in nemlig.known([11, 23])] == [11, 23]
    assert not any(str(c[1]).startswith(f"{SITE}/tilbud") for c in aioclient_mock.mock_calls)


def test_basket_fees_and_cheapest_time() -> None:
    data = {
        "Email": "kunde@example.com",
        "TotalBagsPrice": 6.0,
        "TotalDepositsPrice": 0.0,
        "DeliveryPrice": 29.0,
        "IsMinTotalValid": False,
        "MinimumOrderTotal": 300.0,
        "FormattedDeliveryTime": "Tirsdag 3. nov. kl. 17-20",
        "Lines": [{"Id": "1", "Quantity": 1}],
    }
    terms = basket_terms(data)
    assert terms["mode"] == "home" and terms["delivery"] == 29.0 and terms["bags"] == 6.0
    assert (terms["minimum"], terms["minimum_met"], terms["empty"]) == (300.0, False, False)
    assert terms["slot"] == "Tirsdag 3. nov. kl. 17-20"
    assert basket_terms({"Lines": []})["empty"] is True
    days = {
        "DayRangeHours": [
            {"DayHours": [
                {"Date": "2026-11-03T00:00:00", "StartHour": 7, "EndHour": 9,
                 "DeliveryPrice": 0.0, "Availability": 1},
                {"Date": "2026-11-03T00:00:00", "StartHour": 14, "EndHour": 21,
                 "DeliveryPrice": 19.0, "Availability": 0},
            ]},
            {"DayHours": [
                {"Date": "2026-11-04T00:00:00", "StartHour": 14, "EndHour": 21,
                 "DeliveryPrice": 12.0, "Availability": 0},
                {"Date": "x", "StartHour": 1, "DeliveryPrice": 5.0, "Availability": 0},
            ]},
        ]
    }  # fmt: skip
    assert cheapest_slot(days) == (5.0, None)
    days["DayRangeHours"][1]["DayHours"].pop()
    assert cheapest_slot(days) == (12.0, "ons 14-21")
    assert cheapest_slot(None) == (None, None)


async def test_terms_read_from_the_account(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    nemlig = client(hass)
    login_mocks(aioclient_mock)
    aioclient_mock.get(
        f"{SITE}/webapi/basket/GetBasket",
        json={"Email": "kunde@example.com", "DeliveryPrice": 0.0, "Lines": []},
    )
    aioclient_mock.get(
        f"{SITE}/webapi/v2/Delivery/GetDeliveryDays",
        json={"DayRangeHours": [{"DayHours": [
            {"Date": "2026-11-05T00:00:00", "StartHour": 17, "EndHour": 22,
             "DeliveryPrice": 9.0, "Availability": 0}]}]},
    )  # fmt: skip
    terms = await nemlig.async_terms()
    assert (terms["delivery_from"], terms["delivery_from_slot"]) == (9.0, "tor 17-22")
    aioclient_mock.clear_requests()
    login_mocks(aioclient_mock)
    aioclient_mock.get(f"{SITE}/webapi/basket/GetBasket", json={"Email": "a@b.dk", "Lines": []})
    aioclient_mock.get(f"{SITE}/webapi/v2/Delivery/GetDeliveryDays", status=500)
    assert (await nemlig.async_terms())["delivery_from"] is None


async def test_a_visitors_basket_is_never_used(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """A session that ended gives a basket without e-mail: log in again, then give up."""
    nemlig = client(hass)
    login_mocks(aioclient_mock)
    aioclient_mock.get(f"{SITE}/webapi/basket/GetBasket", json={"Email": None, "Lines": []})
    aioclient_mock.post(f"{SITE}/webapi/basket/AddToBasket", json=basket(1))
    with pytest.raises(RemaAuthError):
        await nemlig.async_list()
    with pytest.raises(RemaAuthError):
        await nemlig.async_set_amount(2301199, 1)
    assert not any("AddToBasket" in str(c[1]) for c in aioclient_mock.mock_calls)


async def test_saved_session_in_place_of_the_password(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    session = async_get_clientsession(hass)
    saved: list[dict[str, str]] = []
    # A saved session logs in without the password.
    nemlig = NemligClient(session, EMAIL, "", {AUTH_COOKIE: "cookie"}, saved.append)
    login_mocks(aioclient_mock)
    assert await nemlig.async_login() == 2630735
    assert not any(str(c[1]).endswith("/webapi/login") for c in aioclient_mock.mock_calls)
    # The session is over and there is no password: the login has expired.
    aioclient_mock.clear_requests()
    aioclient_mock.get(f"{SITE}/", text="<html></html>")
    aioclient_mock.get(f"{SITE}/webapi/Token", json={"access_token": "token"})
    aioclient_mock.get(f"{SITE}/webapi/user/GetCurrentUser", json={"DebitorId": None})
    with pytest.raises(RemaAuthError, match="udløbet"):
        await nemlig.async_login(force=True)
    # With a password, it logs in and hands the new session over.
    aioclient_mock.clear_requests()
    login_mocks(aioclient_mock)
    nemlig = NemligClient(session, EMAIL, PASSWORD, None, saved.append)
    session.cookie_jar.update_cookies({AUTH_COOKIE: "fresh"}, response_url=URL(SITE))
    assert await nemlig.async_login() == 2630735
    assert saved == [{AUTH_COOKIE: "fresh"}]
    assert nemlig.saved == {AUTH_COOKIE: "fresh"}


async def test_many_products_are_forgotten(hass: HomeAssistant) -> None:
    nemlig = client(hass)
    for pid in range(1, 3002):
        product = to_product({"Id": str(pid), "Name": "Vare", "Price": 1})
        assert product is not None
        nemlig._remember(product)
    assert len(nemlig._products) < 3000


async def test_store_client(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    store = NemligStoreClient(hass, async_get_clientsession(hass), "e", EMAIL, PASSWORD)
    assert store.has_prices and store.cart is store.nemlig and store.dealer_id == NEMLIG_ID
    login_mocks(aioclient_mock)
    aioclient_mock.get(f"{BFF}/page", status=404)
    aioclient_mock.get(f"{SITE}/tilbud", json=PAGE)
    aioclient_mock.get(f"{BASE}/Products/GetByProductGroupId", json={"Products": [JERSEY]})
    assert await store.async_login() == 2630735
    catalogs = await store.async_get_catalogs()
    offers = await store.async_get_offers(catalogs[0].id)
    assert await store.async_get_offer_products(offers) == offers
    assert [p.id for p in await store.async_get_products([5062510])] == [5062510]
    aioclient_mock.post(f"{SITE}/webapi/basket/AddToBasket", json=basket(1))
    aioclient_mock.get(f"{SITE}/webapi/basket/GetBasket", json=basket(1))
    with pytest.raises(BilkaError, match=r"Nemlig\.com-vare"):
        await store.async_create_item(1, amount=1, name="Agurk")
    assert await store.async_create_item(1, amount=1, product_id=2301199) == {"id": 2301199}


async def test_config_flow(hass: HomeAssistant, mock_panel: Any) -> None:
    with (
        patch(
            "custom_components.middagsro.config_flow.NemligClient.async_login",
            AsyncMock(return_value=2630735),
        ),
        patch("custom_components.middagsro.async_setup_entry", AsyncMock(return_value=True)),
    ):
        result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_STORE: NEMLIG_ID}
        )
        assert result["step_id"] == "nemlig"
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_EMAIL: f" {EMAIL} ", CONF_PASSWORD: PASSWORD}
        )
        assert result["data"] == {
            CONF_STORE: NEMLIG_ID,
            CONF_EMAIL: EMAIL,
            CONF_PASSWORD: PASSWORD,
            "nemlig_user_id": 2630735,
        }
        # Only one Nemlig.com.
        result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_STORE: NEMLIG_ID}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_EMAIL: EMAIL, CONF_PASSWORD: PASSWORD}
        )
        assert result["reason"] == "already_configured"


@pytest.mark.parametrize(
    ("error", "expected"),
    [(RemaAuthError("x"), "invalid_auth"), (NemligError("x"), "cannot_connect"),
     (NemligQueueError("x"), "nemlig_queue"), (RuntimeError("x"), "unknown")],
)  # fmt: skip
async def test_config_flow_errors(
    hass: HomeAssistant, mock_panel: Any, error: Exception, expected: str
) -> None:
    with patch(
        "custom_components.middagsro.config_flow.NemligClient.async_login",
        AsyncMock(side_effect=error),
    ):
        result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_STORE: NEMLIG_ID}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_EMAIL: EMAIL, CONF_PASSWORD: PASSWORD}
        )
    assert result["errors"] == {"base": expected}


async def test_reconfigure_and_reauth(hass: HomeAssistant, mock_panel: Any) -> None:
    entry = MockConfigEntry(domain=DOMAIN, unique_id="store_netto", data={CONF_STORE: "9ba51"})
    entry.add_to_hass(hass)
    login = AsyncMock(return_value=2630735)
    with (
        patch("custom_components.middagsro.config_flow.NemligClient.async_login", login),
        patch.object(hass.config_entries, "async_reload", AsyncMock(return_value=True)),
    ):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": SOURCE_RECONFIGURE, "entry_id": entry.entry_id}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_STORE: NEMLIG_ID}
        )
        assert result["step_id"] == "reconfigure_nemlig"
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_EMAIL: EMAIL, CONF_PASSWORD: PASSWORD}
        )
        assert result["reason"] == "reconfigure_successful"
        assert entry.data[CONF_STORE] == NEMLIG_ID

        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": SOURCE_REAUTH, "entry_id": entry.entry_id}, data=entry.data
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_PASSWORD: "nyt"}
        )
        assert result["reason"] == "reauth_successful"
        assert entry.data[CONF_PASSWORD] == "nyt"

        login.return_value = 1
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": SOURCE_REAUTH, "entry_id": entry.entry_id}, data=entry.data
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_PASSWORD: "andet"}
        )
        assert result["reason"] == "wrong_account"

        login.side_effect = RemaAuthError("x")
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": SOURCE_REAUTH, "entry_id": entry.entry_id}, data=entry.data
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_PASSWORD: "forkert"}
        )
        assert result["errors"] == {"base": "invalid_auth"}


async def test_setup_entry_uses_nemlig(hass: HomeAssistant, mock_panel: Any) -> None:
    """A Nemlig entry gets the Nemlig client (its login failing: not ready)."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id="store_nemlig",
        data={CONF_STORE: NEMLIG_ID, CONF_EMAIL: EMAIL, CONF_PASSWORD: PASSWORD},
    )
    entry.add_to_hass(hass)
    with patch.object(
        NemligStoreClient, "async_login", AsyncMock(side_effect=NemligError("nede"))
    ) as login:
        await hass.config_entries.async_setup(entry.entry_id)
    login.assert_awaited()
    assert entry.state.name == "SETUP_RETRY"


async def test_setup_keeps_the_session_in_place_of_the_password(
    hass: HomeAssistant, mock_panel: Any
) -> None:
    """After a login with the password, the entry keeps the session and drops the password."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id="store_nemlig",
        data={CONF_STORE: NEMLIG_ID, CONF_EMAIL: EMAIL, CONF_PASSWORD: PASSWORD},
    )
    entry.add_to_hass(hass)

    async def login(self: NemligStoreClient) -> int:
        assert self.nemlig.password == PASSWORD and self.nemlig.saved == {}
        self.nemlig.on_session({AUTH_COOKIE: "cookie"})
        raise NemligError("nede")  # stop the setup here

    with patch.object(NemligStoreClient, "async_login", login):
        await hass.config_entries.async_setup(entry.entry_id)
    assert CONF_PASSWORD not in entry.data
    assert entry.data["session"] == {AUTH_COOKIE: "cookie"}
    assert entry.data[CONF_EMAIL] == EMAIL


async def test_search_without_the_page_as_data(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """The offer page answers as a web page: zone and time slot come from the basket."""
    login_mocks(aioclient_mock)
    aioclient_mock.get(f"{SITE}/tilbud?GetAsJson=1", text="<!doctype html><title>Tilbud</title>")
    aioclient_mock.get(
        f"{SITE}/webapi/basket/GetBasket",
        json={**basket(), "TimeslotUtc": "2026121614-120-900", "DeliveryZoneId": 44},
    )
    aioclient_mock.get(SEARCH, json={"Products": {"Products": [MILK]}})
    assert [p.id for p in await client(hass).async_search("mælk")] == [701012]
    url = next(c[1] for c in aioclient_mock.mock_calls if str(c[1]).startswith(SEARCH))
    assert (url.query["timeslotUtc"], url.query["deliveryZoneId"]) == ("2026121614-120-900", "44")
