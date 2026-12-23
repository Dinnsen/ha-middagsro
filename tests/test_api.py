"""Tests for the REMA 1000 web client, against a fake HTTP session."""

from __future__ import annotations

import base64
from collections.abc import Callable
from datetime import UTC, datetime
import json
import time
from typing import Any
from unittest.mock import patch

import aiohttp
import pytest
from yarl import URL

from custom_components.middagsro import api
from custom_components.middagsro.api import (
    NO_LIST,
    Catalog,
    Offer,
    Product,
    RemaApiError,
    RemaAuthError,
    RemaClient,
    RemaConnectionError,
    RemaNoListError,
    ShoppingList,
    ShoppingListItem,
    split_amount,
    week_end,
)

SHOP = "https://shop.rema1000.dk"
SITE = "https://rema1000.dk"
API = "https://api.digital.rema1000.dk/api"


def token(user_id: int = 4242, expires_in: int = 3600) -> str:
    """A JWT like REMA's (only the payload matters)."""
    payload = json.dumps({"sub": str(user_id), "exp": int(time.time()) + expires_in})
    body = base64.urlsafe_b64encode(payload.encode()).decode().rstrip("=")
    return f"header.{body}.signature"


class FakeResponse:
    """Just enough of aiohttp's response."""

    def __init__(
        self,
        status: int = 200,
        data: Any = None,
        *,
        text: str | None = None,
        url: str = "https://example.dk/",
        cookies: dict[str, str] | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        self.status = status
        self._data = data
        self._text = text
        self.url = URL(url)
        self.cookies = cookies or {}
        self.headers = headers or {}

    async def json(self, content_type: str | None = None) -> Any:
        return self._data

    async def text(self) -> str:
        if self._text is not None:
            return self._text
        return "" if self._data is None else json.dumps(self._data)

    async def read(self) -> bytes:
        return (await self.text()).encode()

    async def __aenter__(self) -> FakeResponse:
        return self

    async def __aexit__(self, *args: object) -> None:
        return None


type Handler = Callable[..., FakeResponse | Exception]


class FakeSession:
    """Routes requests to handlers; a handler may be a list answered in turn."""

    def __init__(self) -> None:
        self.cookie_jar = aiohttp.CookieJar()
        self.routes: dict[tuple[str, str], list[FakeResponse | Exception | Handler]] = {}
        self.calls: list[tuple[str, str, dict[str, Any]]] = []

    def on(self, method: str, url: str, *answers: FakeResponse | Exception | Handler) -> None:
        self.routes[(method, url)] = list(answers)

    def request(self, method: str, url: str, **kwargs: Any) -> FakeResponse:
        self.calls.append((method, url, kwargs))
        answers = self.routes[(method, url)]
        answer = answers.pop(0) if len(answers) > 1 else answers[0]
        if callable(answer) and not isinstance(answer, FakeResponse):
            answer = answer(**kwargs)
        if isinstance(answer, Exception):
            raise answer
        if answer.cookies:  # set by the page the request ended on, like a browser
            self.cookie_jar.update_cookies(answer.cookies, answer.url)
        return answer

    def post(self, url: str, **kwargs: Any) -> FakeResponse:
        return self.request("POST", url, **kwargs)

    def get(self, url: str, **kwargs: Any) -> FakeResponse:
        return self.request("GET", url, **kwargs)


def login_routes(session: FakeSession, site: str = SHOP, access: str | None = None) -> None:
    """The three steps of REMA's web login."""
    session.on("GET", f"{site}/konto/auth", FakeResponse(url="https://login.rema1000.dk/?c=1"))
    session.on(
        "POST",
        api.LOGIN_API_URL,
        FakeResponse(data={"redirect_uri": "http://login.rema1000.dk/authorize?x=1"}),
    )
    session.on(
        "GET",
        "https://login.rema1000.dk/authorize?x=1",
        FakeResponse(url=f"{site}/konto", cookies={"access_token": access or token()}),
    )


async def logged_in() -> tuple[RemaClient, FakeSession]:
    session = FakeSession()
    login_routes(session)
    client = RemaClient(session, "family@example.com", "pw")  # type: ignore[arg-type]
    assert await client.async_login() == 4242
    return client, session


# ------------------------------------------------------------------ helpers


def test_helpers() -> None:
    """Small parsers."""
    assert api.parse_time(None) is None
    assert api.parse_time(5) is None
    assert api.parse_time("nope") is None
    assert api.parse_time("2026-10-18T00:00:00Z") == datetime(2026, 10, 18, tzinfo=UTC)
    assert api.parse_time("2026-10-18T00:00:00") == datetime(2026, 10, 18, tzinfo=UTC)
    assert api._float("") is None
    assert api._float("x") is None
    assert api._float("1.5") == 1.5
    assert api._name_of({"name": "Mejeri"}) == "Mejeri"
    assert api._name_of({"id": 1}) is None
    assert api._name_of("Kød") == "Kød"
    assert api._name_of(None) is None
    assert split_amount("3 x mælk") == (3, "mælk")
    assert split_amount("0 × æg") == (1, "æg")
    assert split_amount(" Opvasketabs ") == (1, "Opvasketabs")
    with pytest.raises(RemaApiError):
        api._jwt_claims("not-a-jwt")
    with pytest.raises(RemaApiError):
        api._jwt_claims("a." + base64.urlsafe_b64encode(b"[1]").decode() + ".c")


def test_models() -> None:
    """Products, list items, catalogues and offers from REMA's and Tjek's JSON."""
    now = datetime(2026, 10, 14, 12, tzinfo=UTC)
    product = Product.from_api(
        {
            "id": 20494,
            "name": "LETMÆLK 1,5% FEDT",
            "underline": "1 LTR. / REMA 1000",
            "department": {"name": "Mejeri"},
            "category": "Mælk",
            "labels": [{"name": "REMA1000"}, {"id": 2}],
            "images": [{"small": "s.webp"}],
            "prices": [
                {"price": 10.95, "starting_at": "2026-01-01T00:00:00Z", "compare_unit": "ltr",
                 "compare_unit_price": 10.95},
                {"price": 8.0, "is_advertised": True, "is_campaign": True,
                 "starting_at": "2026-10-11T00:00:00Z", "ending_at": "2026-10-17T22:00:00Z"},
                {"price": 7.5, "is_advertised": True, "starting_at": "2026-10-18T00:00:00Z"},
                {"price": 5.0, "starting_at": "2026-09-01T00:00:00Z",
                 "ending_at": "2026-09-07T00:00:00Z"},
            ],
        },
        now,
    )  # fmt: skip
    assert (product.price, product.normal_price) == (8.0, 10.95)
    assert product.is_advertised and product.is_campaign
    assert (product.upcoming_price, product.upcoming_is_advertised) == (7.5, True)
    assert product.department == "Mejeri"
    assert product.category == "Mælk"
    assert product.image == "s.webp"
    assert product.labels == ["REMA1000"]
    assert product.as_dict()["id"] == 20494

    favourite = Product.from_api(
        {"id": 1, "name": "ØKO. SMØR", "pricing": {"price": 20, "normal_price": 25,
         "is_on_discount": True, "price_changes_on": "2026-10-17"}},
        now,
    )  # fmt: skip
    assert (favourite.price, favourite.normal_price, favourite.is_campaign) == (20, 25, True)
    assert favourite.is_organic
    plain = Product.from_api({"id": 2, "name": "X", "underline": "ØKOLOGISK", "images": ["x"]})
    assert plain.price is None
    assert plain.is_organic
    assert plain.image is None

    item = ShoppingListItem.from_api(
        {"id": 1, "name": "RUGBRØD", "bought": True, "amount": 8, "store_item_id": 60033,
         "store_item": {"underline": "750 GR.", "pricing": {"price": 15, "max_quantity": 6,
                        "price_over_max": 22.5, "is_on_discount": True}}}
    )  # fmt: skip
    assert item.total_price == 6 * 15 + 2 * 22.5
    soda = ShoppingListItem.from_api(
        {
            "id": 2,
            "amount": 2,
            "store_item": {"name": "COLA", "pricing": {"price": 10, "deposit": 3}},
        }
    )
    assert soda.name == "COLA"
    assert soda.total_price == 26.0
    assert item.image is None
    pic = ShoppingListItem.from_api(
        {"id": 4, "name": "MADSNOR", "store_item_id": 5,
         "store_item": {"images": [{"small": "s.png", "medium": "m.png"}]}}
    )  # fmt: skip
    assert pic.image == "m.png"
    free = ShoppingListItem.from_api({"id": 3, "name": "Kage", "amount": None})
    assert free.total_price is None
    assert free.amount == 1
    lst = ShoppingList(1, "Indkøb", [item, soda, free])
    assert lst.unbought_total == 26.0
    assert lst.find(product_id=60033, name=None) is item
    assert lst.find(product_id=None, name=" kage ") is free
    assert lst.find(product_id=999, name="kage") is None

    catalog = Catalog.from_api(
        {"id": 7, "name": "Uge 43", "run_from": "2026-10-18T00:00:00+02:00", "offer_count": 3}
    )
    assert catalog.id == "7"
    assert catalog.label == "Uge 43"
    assert catalog.valid_to is None

    offer = Offer.from_api(
        {"id": 1, "heading": "Kaffe", "pricing": {"price": 30, "pre_price": 45},
         "quantity": {"size": {"from": 500}, "unit": {"symbol": "g"}, "pieces": {"from": 2}}}
    )  # fmt: skip
    assert offer.quantity == "2 stk. / 500 g"
    assert offer.as_dict()["pre_price"] == 45
    pieces = Offer.from_api(
        {"id": 2, "quantity": {"size": {"from": "1-2"}, "unit": {"symbol": "pcs"}}}
    )
    assert pieces.quantity == "1-2 stk."
    assert pieces.heading == ""
    assert Offer.from_api({"id": 3}).quantity is None


# ------------------------------------------------------------------ login


async def test_login() -> None:
    """The web login gives a token and the user id."""
    client, session = await logged_in()
    assert client.user_id == 4242
    assert session.calls[1][2]["json"] == {"email": "family@example.com", "password": "pw"}


async def test_login_falls_back_to_second_site() -> None:
    """If the webshop flow fails, rema1000.dk is tried."""
    session = FakeSession()
    session.on("GET", f"{SHOP}/konto/auth", FakeResponse(url=f"{SHOP}/maintenance"))
    login_routes(session, SITE)
    client = RemaClient(session, "a", "b")  # type: ignore[arg-type]
    assert await client.async_login() == 4242
    assert client._site == SITE


@pytest.mark.parametrize(
    ("answer", "error"),
    [
        (FakeResponse(401), RemaAuthError),
        (FakeResponse(400, data={"error": "invalid_grant"}), RemaAuthError),
        # Bot protection or a maintenance page: REMA's trouble, not a wrong password.
        (FakeResponse(403), RemaApiError),
        (FakeResponse(400, text="<html>blocked</html>"), RemaApiError),
        (FakeResponse(500), RemaApiError),
        (FakeResponse(200, text="<html>maintenance</html>"), RemaApiError),
        (aiohttp.ClientError("reset"), RemaConnectionError),
        (FakeResponse(data={"no": "redirect"}), RemaApiError),
    ],
)
async def test_login_errors(answer: FakeResponse | Exception, error: type[Exception]) -> None:
    """Rejected logins, server errors and odd answers."""
    session = FakeSession()
    for site in (SHOP, SITE):
        login_routes(session, site)
    session.on("POST", api.LOGIN_API_URL, answer)
    client = RemaClient(session, "a", "b")  # type: ignore[arg-type]
    with pytest.raises(error):
        await client.async_login()


async def test_login_without_token_or_unreachable() -> None:
    """No token cookie, and a site that can't be reached."""
    session = FakeSession()
    session.on("GET", f"{SHOP}/konto/auth", aiohttp.ClientError("dns"))
    login_routes(session, SITE)
    session.on("GET", "https://login.rema1000.dk/authorize?x=1", FakeResponse(url=f"{SITE}/konto"))
    client = RemaClient(session, "a", "b")  # type: ignore[arg-type]
    with pytest.raises(RemaApiError, match="No access token"):
        await client.async_login()

    session.on("GET", f"{SITE}/konto/auth", FakeResponse(503))
    with pytest.raises(RemaApiError, match="HTTP 503"):
        await client.async_login()


# ------------------------------------------------------------------ tokens


async def test_token_refresh_and_relogin() -> None:
    """An old token is renewed; if that fails, the client logs in again."""
    client, session = await logged_in()
    session.on("GET", f"{API}/search/products", FakeResponse(data={"data": []}))

    client._expires_at = time.time() + 10
    session.on(
        "POST",
        f"{SHOP}/api/auth/refresh",
        FakeResponse(data={"tokens": {"access_token": token(4242, 7200)}}),
    )
    await client.async_search_products("x")
    assert client._expires_at > time.time() + 7000

    client._expires_at = 0
    session.on(
        "POST",
        f"{SHOP}/api/auth/refresh",
        FakeResponse(url=f"{SHOP}/", cookies={"access_token": token(4242, 5000)}),
    )
    await client.async_search_products("x")
    assert 4900 < client._expires_at - time.time() < 5100

    client._expires_at = 0
    session.on("POST", f"{SHOP}/api/auth/refresh", FakeResponse(401))
    logins = sum(1 for call in session.calls if call[1] == api.LOGIN_API_URL)
    await client.async_search_products("x")
    assert sum(1 for call in session.calls if call[1] == api.LOGIN_API_URL) == logins + 1

    client._expires_at = 0
    session.on("POST", f"{SHOP}/api/auth/refresh", aiohttp.ClientError("reset"))
    with pytest.raises(RemaConnectionError):
        await client.async_search_products("x")


async def test_refresh_refused_with_500_logs_in_again() -> None:
    """REMA answers an ended session with 500: once may be busy, twice means log in."""
    client, session = await logged_in()
    session.on("GET", f"{API}/search/products", FakeResponse(data={"data": []}))
    session.on("POST", f"{SHOP}/api/auth/refresh", FakeResponse(500))
    logins = sum(1 for call in session.calls if call[1] == api.LOGIN_API_URL)
    client._expires_at = 0
    with pytest.raises(RemaConnectionError):
        await client.async_search_products("x")
    assert sum(1 for call in session.calls if call[1] == api.LOGIN_API_URL) == logins
    await client.async_search_products("x")  # the second 500: a fresh login
    assert sum(1 for call in session.calls if call[1] == api.LOGIN_API_URL) == logins + 1
    # A refresh that works resets the count.
    client._expires_at = 0
    session.on("POST", f"{SHOP}/api/auth/refresh", FakeResponse(500))
    with pytest.raises(RemaConnectionError):
        await client.async_search_products("x")
    client._expires_at = 0
    session.on(
        "POST",
        f"{SHOP}/api/auth/refresh",
        FakeResponse(data={"tokens": {"access_token": token(4242, 7200)}}),
    )
    await client.async_search_products("x")
    assert client._refresh_failures == 0


async def test_login_redirects_stay_with_rema() -> None:
    """Redirects are followed one at a time, and only to REMA's own sites."""
    session = FakeSession()
    login_routes(session)
    session.on(
        "GET",
        f"{SHOP}/konto/auth",
        FakeResponse(
            302, url=f"{SHOP}/konto/auth", headers={"Location": "https://login.rema1000.dk/?c=1"}
        ),
    )
    session.on(
        "GET", "https://login.rema1000.dk/?c=1", FakeResponse(url="https://login.rema1000.dk/?c=1")
    )
    client = RemaClient(session, "a", "b")  # type: ignore[arg-type]
    assert await client.async_login() == 4242
    assert all(
        call[2].get("allow_redirects") is False for call in session.calls if call[0] == "GET"
    )
    assert ("GET", "https://login.rema1000.dk/?c=1") in [(c[0], c[1]) for c in session.calls]

    session.on(
        "GET",
        f"{SHOP}/konto/auth",
        FakeResponse(302, headers={"Location": "https://evil.example/login"}),
    )
    session.on("GET", f"{SITE}/konto/auth", FakeResponse(302, headers={"Location": "http://x.dk/"}))
    with pytest.raises(RemaApiError, match="another site"):
        await client.async_login()
    assert not any("evil.example" in call[1] for call in session.calls)
    loop = FakeResponse(302, headers={"Location": f"{SHOP}/konto/auth"})
    session.on("GET", f"{SHOP}/konto/auth", loop)
    session.on("GET", f"{SITE}/konto/auth", loop)
    with pytest.raises(RemaApiError, match="too many redirects"):
        await client.async_login()


async def test_refresh_edge_cases() -> None:
    """Refreshing needs a login and a token in the answer."""
    client = RemaClient(FakeSession(), "a", "b")  # type: ignore[arg-type]
    with pytest.raises(RemaAuthError):
        await client._async_refresh()

    client, session = await logged_in()
    session.cookie_jar.clear()
    session.on("POST", f"{SHOP}/api/auth/refresh", FakeResponse(data={"tokens": {}}))
    with pytest.raises(RemaAuthError):
        await client._async_refresh()


# ------------------------------------------------------------------ API calls


async def test_requests_and_retries() -> None:
    """401 renews the token once; other errors become RemaErrors."""
    client, session = await logged_in()
    url = f"{API}/search/products"
    session.on("POST", f"{SHOP}/api/auth/refresh", FakeResponse(data={"tokens": {
        "access_token": token()}}))  # fmt: skip

    session.on("GET", url, FakeResponse(401), FakeResponse(data={"data": [{"id": 1, "name": "A"}]}))
    assert [p.name for p in await client.async_search_products("a", 500)] == ["A"]
    assert session.calls[-1][2]["params"]["per_page"] == 100

    # Still refused with a fresh token: REMA's side, so no reauth prompt.
    session.on("GET", url, FakeResponse(401))
    with pytest.raises(RemaApiError, match="after renewal"):
        await client.async_search_products("a")

    session.on("GET", url, FakeResponse(500, text="Server error"))
    with pytest.raises(RemaApiError, match="HTTP 500: Server error"):
        await client.async_search_products("a")

    # A maintenance page instead of JSON is an API error, not a crash.
    session.on("GET", url, FakeResponse(200, text="<html>Vi er snart tilbage</html>"))
    with pytest.raises(RemaApiError, match="did not return JSON"):
        await client.async_search_products("a")

    # Busy: tried again after a moment (as the server asks), then given up.
    with patch.object(api, "RETRY_DELAYS", (0, 0)):
        session.on(
            "GET", url, FakeResponse(503), FakeResponse(data={"data": [{"id": 7, "name": "R"}]})
        )
        assert [p.id for p in await client.async_search_products("a")] == [7]
        busy = FakeResponse(429, headers={"Retry-After": "0"})
        session.on("GET", url, busy, busy, busy, FakeResponse(data={"data": []}))
        with pytest.raises(RemaApiError, match="HTTP 429"):
            await client.async_search_products("a")

    session.on("GET", url, TimeoutError())
    with pytest.raises(RemaConnectionError):
        await client.async_search_products("a")

    session.on("GET", url, FakeResponse(204))
    assert await client.async_search_products("a") == []
    session.on("GET", url, FakeResponse(200, text=""))
    assert await client.async_search_products("a") == []
    session.on("GET", url, FakeResponse(data={"data": [{"name": "no id"}, {"id": 2, "name": "B"}]}))
    assert [p.id for p in await client.async_search_products("a")] == [2]

    # Priced as of a later time: next week's avis price is the price then.
    prices = [
        {"price": 20, "starting_at": "2026-01-01T00:00:00Z", "ending_at": None},
        {"price": 15, "is_advertised": True, "starting_at": "2099-01-04T00:00:00Z",
         "ending_at": "2099-01-10T22:00:00Z"},
    ]  # fmt: skip
    session.on("GET", url, FakeResponse(data={"data": [{"id": 3, "name": "C", "prices": prices}]}))
    [now] = await client.async_search_products("c")
    assert (now.price, now.upcoming_price) == (20, 15)
    session.on("GET", url, FakeResponse(data={"data": [{"id": 3, "name": "C", "prices": prices}]}))
    [later] = await client.async_search_products("c", at=datetime(2099, 1, 5, tzinfo=UTC))
    assert (later.price, later.normal_price, later.is_advertised) == (15, 20, True)


def test_prices_through_the_week() -> None:
    """REMA's week prices end before the avis; they last until the week turns."""

    def at(prices: list[dict[str, Any]], now: str) -> Product:
        return Product.from_api({"id": 1, "name": "PISKEFLØDE", "prices": prices},
                                datetime.fromisoformat(now))  # fmt: skip

    cream = [
        {"price": 12, "is_advertised": True, "starting_at": "2026-10-11T00:00:00Z",
         "ending_at": "2026-10-17T00:00:00Z"},
        {"price": 12.95, "starting_at": "2026-08-01T00:00:00Z", "ending_at": "2026-10-17T00:00:00Z"},
        {"price": 12.95, "starting_at": "2026-10-18T00:00:00Z"},
    ]  # fmt: skip
    saturday = at(cream, "2026-10-17T10:00:00+00:00")  # no REMA price, avis still runs
    assert (saturday.price, saturday.normal_price, saturday.is_advertised) == (12, 12.95, True)
    sunday_night = at(cream, "2026-10-17T23:00:00+00:00")  # week turned, new prices not yet
    assert sunday_night.price == 12
    sunday = at(cream, "2026-10-18T10:00:00+00:00")
    assert (sunday.price, sunday.is_advertised) == (12.95, False)
    later = at(cream[:2], "2026-10-25T10:00:00+00:00")  # long gone
    assert later.price is None

    # The offer ended but the normal price runs on: the offer lasts to the week's end.
    running = [{"price": 20, "starting_at": "2026-01-01T00:00:00Z"}, cream[0]]
    assert at(running, "2026-10-17T10:00:00+00:00").price == 12
    assert at(running, "2026-10-18T10:00:00+00:00").price == 20

    # A price replaced in the middle of the week is not carried on.
    raised = [
        {"price": 10, "starting_at": "2026-01-01T00:00:00Z", "ending_at": "2026-10-14T00:00:00Z"},
        {"price": 11, "starting_at": "2026-10-14T00:00:00Z"},
    ]  # fmt: skip
    assert at(raised, "2026-10-15T10:00:00+00:00").price == 11
    # REMA's week turns sunday 00:00 UTC (02:00 danish time).
    assert week_end(datetime(2026, 10, 17, 22, tzinfo=UTC)) == datetime(2026, 10, 18, tzinfo=UTC)
    assert week_end(datetime(2026, 10, 18, tzinfo=UTC)) == datetime(2026, 10, 18, tzinfo=UTC)

    # During an offer REMA has no normal price; the one after (or before) it is used.
    offer_only = [cream[0], {"price": 12.95, "starting_at": "2026-10-18T00:00:00Z"}]
    assert at(offer_only, "2026-10-14T10:00:00+00:00").normal_price == 12.95
    before_only = [
        {"price": 13.5, "starting_at": "2026-08-01T00:00:00Z", "ending_at": "2026-10-11T00:00:00Z"},
        cream[0],
    ]  # fmt: skip
    assert at(before_only, "2026-10-14T10:00:00+00:00").normal_price == 13.5


async def test_shopping_lists() -> None:
    """Find the primary list and change items."""
    client, session = await logged_in()
    lists = f"{API}/v3/users/4242/shopping-lists"
    session.on(
        "GET", lists, FakeResponse(data={"data": [{"id": 1}, {"id": 2, "is_primary": True}]})
    )
    session.on("GET", f"{API}/v2/shoppinglists/2", FakeResponse(data={
        "id": 2, "name": "Indkøb", "items": [{"id": 9, "name": "Mælk", "amount": 2,
                                               "store_item_id": 20494}]}))  # fmt: skip
    shopping = await client.async_get_primary_list()
    assert shopping.name == "Indkøb"
    assert shopping.items[0].amount == 2

    # The primary list's id is remembered for a while, so the list is one request.
    session.on("GET", lists, FakeResponse(data={"data": [{"id": 5}]}))
    assert await client.async_get_primary_list_id() == 2
    assert await client.async_get_primary_list_id(force=True) == 5
    session.on("GET", lists, FakeResponse(data={"data": []}))
    with pytest.raises(RemaApiError):
        await client.async_get_primary_list_id(force=True)
    session.on("GET", lists, FakeResponse(data={"data": [{"no": "id"}]}))
    with pytest.raises(RemaApiError, match="no id"):
        await client.async_get_primary_list_id(force=True)
    # Gone (deleted in the app): the lists are read again.
    session.on("GET", lists, FakeResponse(data={"data": [{"id": 2, "is_primary": True}]}))
    session.on("GET", f"{API}/v2/shoppinglists/5", FakeResponse(404, text="gone"))
    client._primary_list = (time.monotonic(), 5)
    assert (await client.async_get_primary_list()).id == 2
    session.on("GET", f"{API}/v2/shoppinglists/2", FakeResponse(data=[]))
    with pytest.raises(RemaApiError, match="without data"):
        await client.async_get_primary_list()

    items = f"{API}/v2/shoppinglists/2/items"
    session.on("POST", items, lambda **kw: FakeResponse(data={"sent": kw["json"]}))
    assert (await client.async_create_item(2, product_id=20494, amount=2))["sent"] == {
        "amount": 2, "store_id": 1, "store_item_id": 20494}  # fmt: skip
    assert (await client.async_create_item(2, name="Kage"))["sent"]["name"] == "Kage"
    with pytest.raises(ValueError):
        await client.async_create_item(2)

    session.on("PATCH", f"{items}/9", lambda **kw: FakeResponse(data=kw["json"]))
    assert await client.async_update_item(2, 9, bought=True) == {"bought": True}

    session.on("PATCH", f"{API}/v2/shoppinglists/2", FakeResponse(204))
    await client.async_delete_items(2, [])
    await client.async_delete_items(2, [9, 10])
    assert session.calls[-1][2]["json"] == {
        "items": [{"id": 9, "delete": True}, {"id": 10, "delete": True}]
    }


async def test_recipes() -> None:
    """REMA's own recipes: a page of a category, a search, and one by its slug."""
    client, session = await logged_in()
    entities = f"{API}/rema1000dk/entities"
    session.on(
        "GET", entities, lambda **kw: FakeResponse(data={"data": [{"params": kw["params"]}]})
    )
    page = await client.async_get_recipes(tag="t1", page=2)
    assert page["data"][0]["params"] == {
        "filter[type]": "recipe", "per_page": 20, "page": 2, "sort": "-popularity",
        "filter[tags.sys.id]": "t1",
    }  # fmt: skip
    assert (await client.async_get_recipe("lasagne")) == {
        "params": {"filter[type]": "recipe", "filter[slug]": "lasagne"}
    }
    session.on("GET", f"{API}/search/recipes", lambda **kw: FakeResponse(data={"q": kw["params"]}))
    assert (await client.async_get_recipes(query="laks")) == {
        "q": {"query": "laks", "page": 1, "per_page": 20}
    }
    session.on("GET", entities, FakeResponse(data={"data": []}))
    assert await client.async_get_recipe("findes-ikke") is None
    session.on("GET", entities, FakeResponse(data=["ikke en side"]))
    assert await client.async_get_recipes() == {}
    session.on("GET", f"{API}/search/recipes", FakeResponse(data=None))
    assert await client.async_get_recipes(query="x") == {}


async def test_add_to_list_merges_like_the_app() -> None:
    """Existing lines get more; bought lines start over."""
    client, session = await logged_in()
    shopping = ShoppingList(
        2,
        "Indkøb",
        [
            ShoppingListItem(1, "RUGBRØD", True, 8, 60033),
            ShoppingListItem(2, "kage", False, 1, None),
        ],
    )
    session.on("PATCH", f"{API}/v2/shoppinglists/2/items/1", FakeResponse(data={}))
    session.on("PATCH", f"{API}/v2/shoppinglists/2/items/2", FakeResponse(data={}))
    session.on("POST", f"{API}/v2/shoppinglists/2/items", FakeResponse(data={}))
    await client.async_add_to_list(shopping, product_id=60033, amount=2)
    assert session.calls[-1][2]["json"] == {"amount": 2, "bought": False}
    await client.async_add_to_list(shopping, product_id=60033, amount=1)
    assert session.calls[-1][2]["json"] == {"amount": 3, "bought": False}
    await client.async_add_to_list(shopping, name="Kage", amount=2)
    assert session.calls[-1][2]["json"] == {"amount": 3, "bought": False}
    await client.async_add_to_list(shopping, name="Opvasketabs")
    assert session.calls[-1][0] == "POST"


async def test_add_to_list_that_timed_out_is_not_added_twice() -> None:
    """A write lost on the way: the list is read before anyone tries again."""
    client, session = await logged_in()
    shopping = ShoppingList(2, "Indkøb", [ShoppingListItem(1, "RUGBRØD", False, 1, 60033)])
    lines = f"{API}/v2/shoppinglists/2"

    def listed(amount: int, bought: bool = False) -> FakeResponse:
        return FakeResponse(data={"id": 2, "name": "Indkøb", "items": [
            {"id": 1, "name": "RUGBRØD", "amount": amount, "bought": bought,
             "store_item_id": 60033}]})  # fmt: skip

    session.on("PATCH", f"{lines}/items/1", aiohttp.ServerTimeoutError("lost"))
    session.on("GET", lines, listed(3))
    with patch.object(api, "WRITE_CHECK_DELAY", 0):
        await client.async_add_to_list(shopping, product_id=60033, amount=2)  # REMA has it
        assert shopping.items[0].amount == 3
        session.on("GET", lines, listed(3))
        with pytest.raises(RemaConnectionError):
            await client.async_add_to_list(shopping, product_id=60033, amount=1)  # did not
        reads = sum(1 for call in session.calls if call[:2] == ("GET", lines))
        assert reads == 1 + api.WRITE_CHECKS
        session.on("POST", f"{lines}/items", aiohttp.ServerTimeoutError("lost"))
        session.on("GET", lines, FakeResponse(404, text="gone"), listed(3), listed(3))
        empty = ShoppingList(2, "Indkøb", [])
        with pytest.raises(RemaConnectionError):
            await client.async_add_to_list(empty, product_id=70000, amount=1)


async def test_favorites() -> None:
    """All pages are read, odd entries skipped, and the result cached."""
    client, session = await logged_in()
    url = f"{API}/v3/users/4242/favorites"
    pages = [
        FakeResponse(data={
            "data": [
                {"product": {"data": {"id": 1, "name": "MÆLK", "pricing": {"price": 10}}}},
                {"product": {"id": 2, "name": "SMØR"}},
                {"id": 3, "name": "ÆG"},
                {"product": {"id": 1, "name": "MÆLK"}},
                {"product": {"name": "no id"}},
                {"product": {"id": "x", "name": "bad"}},
                "odd",
            ],
            "meta": {"pagination": {"last_page": 2}},
        }),
        FakeResponse(data={"data": [{"product": {"id": 4, "name": "OST"}}]}),
    ]  # fmt: skip
    session.on("GET", url, *pages)
    favourites = await client.async_get_favorites()
    assert [p.id for p in favourites] == [1, 2, 3, 4]
    calls = len(session.calls)
    assert await client.async_get_favorites() is favourites
    assert len(session.calls) == calls
    session.on("GET", url, FakeResponse(data={"data": []}))
    assert await client.async_get_favorites(force=True) == []


# ------------------------------------------------------------------ offers


TJEK_HTML = 'x tjek:{api_key:"KEY",api_base_url:"https://tjek.example"} y'


async def test_catalogs_and_offers() -> None:
    """The Tjek key is read from the site, then catalogues and offers are fetched."""
    session = FakeSession()
    session.on("GET", f"{SHOP}/", aiohttp.ClientError("down"))
    session.on("GET", f"{SITE}/", FakeResponse(text=TJEK_HTML))
    session.on("GET", "https://tjek.example/v2/catalogs", FakeResponse(data=[
        {"id": "a", "label": "Uge 42", "run_from": "2026-10-11T00:00:00+02:00"},
        {"label": "no id"},
    ]))  # fmt: skip
    client = RemaClient(session, "a", "b")  # type: ignore[arg-type]
    catalogs = await client.async_get_catalogs()
    assert [c.id for c in catalogs] == ["a"]
    params = session.calls[-1][2]["params"]
    assert params["api_key"] == "KEY"
    assert params["dealer_ids"] == api.TJEK_DEALER_ID

    first = [{"id": i, "heading": f"Vare {i}"} for i in range(100)]
    session.on(
        "GET",
        "https://tjek.example/v2/offers",
        FakeResponse(data=first),
        FakeResponse(data=[{"id": 100, "heading": "Sidste"}]),
    )
    offers = await client.async_get_offers("a")
    assert len(offers) == 101
    assert offers[-1].heading == "Sidste"


async def test_offer_products() -> None:
    """Tjek says which REMA products an offer is for; they are fetched in one batch."""
    client, session = await logged_in()
    session.on("GET", f"{SHOP}/", FakeResponse(text=TJEK_HTML))
    rpc = "https://tjek.example/v4/rpc/get_offer_products"
    session.on(
        "POST",
        rpc,
        FakeResponse(data={"offer_products": [
            {"name": "KØDPØLSE", "external_id": "411655"},
            {"name": "PEBER SPEGEPØLSE", "external_id": "411652"},
            {"name": "IKKE I WEBSHOPPEN", "external_id": None},
            "x",
        ]}),
        FakeResponse(data={"offer_products": []}),
        aiohttp.ClientError("down"),
    )  # fmt: skip
    offers = [
        api.Offer("a", "Gøl spegepølse eller kødpølse", None, 10, None, None, None, None),
        api.Offer("b", "Partivare", None, 10, None, None, None, None),
        api.Offer("c", "Ukendt", None, 10, None, None, None, None),
    ]
    found = await client.async_get_offer_products(offers)
    assert [o.product_ids for o in found] == [(411655, 411652), (), None]
    # A product without REMA's id: the ids are not the whole offer.
    assert [o.unlinked for o in found] == [True, True, False]
    assert found[0].unlinked_names == ("IKKE I WEBSHOPPEN",)
    assert found[0].product_names == ("KØDPØLSE", "PEBER SPEGEPØLSE", "IKKE I WEBSHOPPEN")
    assert found[1].unlinked_names == ()  # Tjek lists nothing at all
    assert session.calls[-1][2]["json"] == {"id": "c"}
    calls = len(session.calls)
    await client.async_get_offer_products(offers[:2])  # cached
    assert len(session.calls) == calls

    product = {"id": 411655, "name": "KØDPØLSE", "underline": "110 GR. / GØL", "prices": [
        {"price": 10, "is_advertised": True, "starting_at": "2026-10-11T00:00:00+00:00",
         "ending_at": "2026-10-17T00:00:00+00:00"},
        {"price": 11.95, "starting_at": "2026-10-18T00:00:00+00:00",
         "ending_at": "2099-12-31T00:00:00+00:00"},
    ]}  # fmt: skip
    session.on("POST", f"{API}/v3/batch", FakeResponse(data=[
        {"status": 200, "body": {"data": product}},
        {"status": 404, "body": {"data": None}},
        {"status": 200, "body": {"data": {"id": "bad"}}},
        "x",
    ]))  # fmt: skip
    products = await client.async_get_products(
        [411655, 1, 2], datetime(2026, 10, 18, 10, tzinfo=UTC)
    )
    assert [(p.id, p.price) for p in products] == [(411655, 11.95)]
    assert session.calls[-1][2]["json"]["requests"][0] == {
        "uri": "/api/v3/products/411655",
        "method": "GET",
    }


async def test_tjek_errors() -> None:
    """A rejected key is read again next time; errors become RemaErrors."""
    session = FakeSession()
    session.on("GET", f"{SHOP}/", FakeResponse(text="no key here"))
    session.on("GET", f"{SITE}/", FakeResponse(500))
    client = RemaClient(session, "a", "b")  # type: ignore[arg-type]
    with pytest.raises(RemaApiError, match="Tjek"):
        await client.async_get_catalogs()
    # Not looked for again for a while: the front page isn't downloaded for every call.
    session.on("GET", f"{SHOP}/", FakeResponse(text='tjek:{api_key:"K2"}'))
    calls = len(session.calls)
    with pytest.raises(RemaApiError, match="a moment ago"):
        await client.async_get_catalogs()
    assert len(session.calls) == calls
    client._tjek_failed_at = None

    session.on("GET", f"{api.TJEK_DEFAULT_BASE}/v2/catalogs", FakeResponse(403, text="no"))
    with pytest.raises(RemaApiError, match="HTTP 403"):
        await client.async_get_catalogs()
    assert client._tjek is None

    session.on("GET", f"{api.TJEK_DEFAULT_BASE}/v2/catalogs", aiohttp.ClientError("reset"))
    with pytest.raises(RemaConnectionError):
        await client.async_get_catalogs()
    session.on("GET", f"{api.TJEK_DEFAULT_BASE}/v2/catalogs", FakeResponse(data=None))
    assert await client.async_get_catalogs() == []
    # Busy: tried again; HTML instead of JSON is an error.
    with patch.object(api, "RETRY_DELAYS", (0, 0)):
        session.on(
            "GET",
            f"{api.TJEK_DEFAULT_BASE}/v2/catalogs",
            FakeResponse(503),
            FakeResponse(data=[{"id": "c1", "label": "Uge 1", "run_from": None, "run_till": None}]),
        )
        assert [c.id for c in await client.async_get_catalogs()] == ["c1"]
    session.on("GET", f"{api.TJEK_DEFAULT_BASE}/v2/catalogs", FakeResponse(text="<html>"))
    with pytest.raises(RemaApiError, match="did not return JSON"):
        await client.async_get_catalogs()


def test_parse_nutrition() -> None:
    """REMA's nutrition table per 100 g, as the app shows it."""
    table = [
        {"name": "Energi", "value": "932 KJ / 224 kcal"},
        {"name": "Fedt", "value": "16"},
        {"name": "Heraf mættede fedtsyrer", "value": "2,3"},
        {"name": "Kulhydrat", "value": "< 0,5"},
        {"name": "Kostfibre", "value": ""},
        {"name": "Protein", "value": "20"},
        {"name": "Salt", "value": "0,11"},
        "x",
    ]
    assert api.parse_nutrition(table) == {
        "kcal": 224.0, "fat_g": 16.0, "carbs_g": 0.0, "protein_g": 20.0, "salt_g": 0.11,
    }  # fmt: skip
    assert api.parse_nutrition([{"name": "Energi", "value": "932 KJ"}]) == {}
    assert api.parse_nutrition(None) == {}


async def test_get_nutrition() -> None:
    """Nutrition per product, fetched once."""
    client, session = await logged_in()
    salmon = {"data": {"id": 440095, "nutrition_info": [{"name": "Energi", "value": "224 kcal"}]}}
    session.on("GET", f"{API}/v3/products/440095", FakeResponse(data=salmon))
    session.on("GET", f"{API}/v3/products/1", FakeResponse(data={"data": {"id": 1}}))
    session.on("GET", f"{API}/v3/products/2", FakeResponse(404))
    found = await client.async_get_nutrition([440095, 1, 2, 440095])
    assert found == {440095: {"kcal": 224.0}}
    calls = len(session.calls)
    assert await client.async_get_nutrition([440095, 1]) == {440095: {"kcal": 224.0}}
    assert len(session.calls) == calls  # cached


async def test_account_without_shopping_lists() -> None:
    """A new REMA account has no list until one is made in the app: setup still works."""
    client, session = await logged_in()
    lists = f"{API}/v3/users/4242/shopping-lists"
    session.on("GET", lists, FakeResponse(data={"data": []}))
    empty = await client.async_get_primary_list()
    assert (empty.id, empty.items) == (NO_LIST, [])
    with pytest.raises(RemaNoListError, match="Opret en i REMA 1000-appen"):
        await client.async_add_to_list(empty, name="Mælk")
    # Made in the app later: it is found at the next look.
    session.on("GET", lists, FakeResponse(data={"data": [{"id": 3}]}))
    session.on("GET", f"{API}/v2/shoppinglists/3", FakeResponse(data={"id": 3, "items": []}))
    assert (await client.async_get_primary_list()).id == 3


async def test_login_new_answers(caplog: pytest.LogCaptureFixture) -> None:
    """REMA's login answer changing shape: another field, a redirect, or nothing to go on."""
    done = FakeResponse(url=f"{SHOP}/konto", cookies={"access_token": token()})
    # the address under another name, relative and nested
    session = FakeSession()
    login_routes(session)
    session.on(
        "POST", api.LOGIN_API_URL, FakeResponse(data={"data": {"redirectUrl": "/authorize?y=2"}})
    )
    session.on("GET", "https://login.rema1000.dk/authorize?y=2", done)
    assert await RemaClient(session, "a", "b").async_login() == 4242  # type: ignore[arg-type]
    # the login service redirects by itself
    session = FakeSession()
    login_routes(session)
    session.on(
        "POST",
        api.LOGIN_API_URL,
        FakeResponse(302, headers={"Location": "https://login.rema1000.dk/authorize?z=3"}),
    )
    session.on("GET", "https://login.rema1000.dk/authorize?z=3", done)
    assert await RemaClient(session, "a", "b").async_login() == 4242  # type: ignore[arg-type]
    # nothing to go on: the site's login again goes straight through, and the log has names only
    session = FakeSession()
    login_routes(session)
    session.on(
        "GET",
        f"{SHOP}/konto/auth",
        FakeResponse(url="https://login.rema1000.dk/?c=1"),
        done,
    )
    session.on(
        "POST",
        api.LOGIN_API_URL,
        FakeResponse(
            data={"status": "ok", "session": {"id": "secret-value"}}, cookies={"sid": "x"}
        ),
    )
    assert await RemaClient(session, "a", "b").async_login() == 4242  # type: ignore[arg-type]
    assert "fields: status, session, session.id" in caplog.text
    assert "secret-value" not in caplog.text
    # a code by e-mail or SMS: said plainly
    session = FakeSession()
    for site in (SHOP, SITE):
        login_routes(session, site)
    session.on("POST", api.LOGIN_API_URL, FakeResponse(data={"mfa_required": True}))
    with pytest.raises(RemaApiError, match="extra login step"):
        await RemaClient(session, "a", "b").async_login()  # type: ignore[arg-type]


async def test_login_bot_check(caplog: pytest.LogCaptureFixture) -> None:
    """A bot check (a page with HTTP 202) is said plainly, and not asked again at once."""
    session = FakeSession()
    for site in (SHOP, SITE):
        login_routes(session, site)
    session.on(
        "POST",
        api.LOGIN_API_URL,
        FakeResponse(202, text="<html>js</html>", headers={"Content-Type": "text/html"}),
    )
    with pytest.raises(RemaApiError, match="bot check"):
        await RemaClient(session, "a", "b").async_login()  # type: ignore[arg-type]
    assert "bot check" in caplog.text
    assert sum(1 for call in session.calls if call[1] == f"{SHOP}/konto/auth") == 1
    session.on(
        "POST",
        api.LOGIN_API_URL,
        FakeResponse(200, data={}, headers={"x-amzn-waf-action": "captcha"}),
    )
    with pytest.raises(RemaApiError, match="bot check"):
        await RemaClient(session, "a", "b").async_login()  # type: ignore[arg-type]


async def test_kept_session_and_browser() -> None:
    """A kept session needs no login; a bot check goes to the browser; the session is kept."""
    kept: list[dict[str, Any]] = []
    refresh = FakeResponse(data={"tokens": {"access_token": token(4242, 7200)}})
    # the session from last time still works: no password login
    session = FakeSession()
    login_routes(session)
    session.on("POST", f"{SHOP}/api/auth/refresh", refresh)
    saved = {"site": SHOP, "cookies": {"refresh_token": "r1"}}
    client = RemaClient(session, "a", "b", saved, kept.append)  # type: ignore[arg-type]
    assert await client.async_login() == 4242
    assert not any(call[1] == api.LOGIN_API_URL for call in session.calls)
    assert kept == [{"site": SHOP, "cookies": {"refresh_token": "r1"}}]
    # the same session again is not kept twice
    client._expires_at = 0
    session.on("GET", f"{API}/search/products", FakeResponse(data={"data": []}))
    await client.async_search_products("x")
    assert len(kept) == 1
    # the session is over: a password login; a bot check there: the browser logs in
    session = FakeSession()
    for site in (SHOP, SITE):
        login_routes(session, site)
    session.on("POST", f"{SHOP}/api/auth/refresh", FakeResponse(401))
    session.on(
        "POST",
        api.LOGIN_API_URL,
        FakeResponse(202, text="<html></html>", headers={"Content-Type": "text/html"}),
    )
    asked: list[tuple[str, str, str]] = []

    async def browser(email: str, password: str, site: str) -> dict[str, str] | None:
        asked.append((email, password, site))
        return {"access_token": token(77), "refresh_token": "r2"}

    kept.clear()
    client = RemaClient(session, "a", "b", saved, kept.append, browser)  # type: ignore[arg-type]
    assert await client.async_login() == 77
    assert asked == [("a", "b", SHOP)]
    assert kept[-1]["cookies"]["refresh_token"] == "r2"

    async def no_browser(email: str, password: str, site: str) -> dict[str, str] | None:
        return None

    client = RemaClient(session, "a", "b", {"site": "https://example.dk"}, None, no_browser)  # type: ignore[arg-type]
    with pytest.raises(api.RemaBotCheckError, match="login helper"):
        await client.async_login()


async def test_renewed_refresh_cookie_replaces_the_helpers() -> None:
    """After a helper login the renewed refresh token (set for all of rema1000.dk) wins.

    The helper's cookies are stored for the site alone; without dropping the old one it
    stayed beside the new and was sent at the next renewal, which REMA refused.
    """
    session = FakeSession()
    refresh_url = f"{SHOP}/api/auth/refresh"
    sent: list[str] = []

    def renew(**kwargs: Any) -> FakeResponse:
        cookie = session.cookie_jar.filter_cookies(URL(refresh_url))["refresh_token"].value
        sent.append(cookie)
        return FakeResponse(data={"tokens": {"access_token": token()}})

    session.on("POST", refresh_url, renew)

    async def helper(email: str, password: str, site: str) -> dict[str, str]:
        return {"access_token": token(), "refresh_token": "FROM-HELPER"}

    kept: list[dict[str, Any]] = []
    client = RemaClient(session, "a@b.dk", "pw", None, kept.append, helper)  # type: ignore[arg-type]
    await client._async_login_browser(SHOP)
    # REMA renews the refresh token for the whole domain, as its Set-Cookie says.
    from http.cookies import SimpleCookie  # noqa: PLC0415

    for new in ("SECOND", "THIRD"):
        rotated = SimpleCookie(f"refresh_token={new}; Domain=.rema1000.dk; Path=/; Secure")

        def answer(rotated: SimpleCookie = rotated, **kwargs: Any) -> FakeResponse:
            renew(**kwargs)
            session.cookie_jar.update_cookies(rotated, URL(refresh_url))
            response = FakeResponse(data={"tokens": {"access_token": token()}})
            response.cookies = rotated  # type: ignore[assignment]
            return response

        session.on("POST", refresh_url, answer)
        await client._async_refresh()
    assert sent == ["FROM-HELPER", "SECOND"]  # each renewal sends the newest one
    assert kept[-1]["cookies"]["refresh_token"] == "THIRD"


async def test_kept_session_survives_one_busy_answer(monkeypatch: pytest.MonkeyPatch) -> None:
    """One 500 (or a busy REMA) while renewing the kept session is tried once more,
    rather than a whole login with the bot check; two in a row mean it is over."""
    monkeypatch.setattr(api, "RESUME_RETRY_DELAY", 0)
    saved = {"site": SHOP, "cookies": {"refresh_token": "r1"}}
    good = FakeResponse(data={"tokens": {"access_token": token(4242, 7200)}})
    session = FakeSession()
    login_routes(session)
    session.on("POST", f"{SHOP}/api/auth/refresh", FakeResponse(500), good)
    client = RemaClient(session, "a", "b", saved)  # type: ignore[arg-type]
    assert await client.async_login() == 4242
    assert not any(call[1] == api.LOGIN_API_URL for call in session.calls)
    # Two 500s: the session is over, and it logs in.
    session = FakeSession()
    login_routes(session)
    session.on("POST", f"{SHOP}/api/auth/refresh", FakeResponse(500), FakeResponse(500))
    client = RemaClient(session, "a", "b", saved)  # type: ignore[arg-type]
    assert await client.async_login() == 4242
    assert any(call[1] == api.LOGIN_API_URL for call in session.calls)
