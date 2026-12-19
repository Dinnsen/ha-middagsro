"""Nemlig.com: the family's account, its prices on every item, its offers and its basket.

Uses the webshop's own calls, as the browser makes them (unofficial, like REMA
1000's API: it may stop working if Nemlig changes the webshop):

- ``/webapi/Token`` hands out a short-lived bearer token (five minutes) for the
  session's cookies; ``/webapi/login`` logs the session in with the account.
- ``searchgateway/api/search`` finds products with the account's prices.
- ``/tilbud?GetAsJson=1`` has the offer page's product groups (Ugens Priskup,
  Skarp pris, Dagstilbud ...), read with ``Products/GetByProductGroupId``.
- ``basket/AddToBasket`` sets a product's quantity in the basket (an absolute
  quantity, 0 removes it) and answers with the whole basket.
- ``productbff/api/web/page?path=/tilbud`` is the offer page as data: its offer
  lists and one block per category, each with a "Se alle" page of its own.
- ``v2/Delivery/GetDeliveryDays`` lists the delivery times with their price (read
  only: the family chooses the time on nemlig.com).

Prices: with a discount campaign ``Price`` is the price before the offer and
``CampaignPrice`` the one the basket charges (also when it is higher: then it is
no offer). A multi-buy (``MinQuantity`` > 1) costs ``TotalPrice`` for that many.
The "Discount" label alone is Nemlig's everyday mark, not an offer.

Nemlig.com sits behind a Queue-it waiting room: a session without its accept
cookie is sent to ``nemlig.queue-it.net``, which (when there is no real queue)
sends it straight back with a ``queueittoken`` that the site exchanges for the
cookie. The client follows that the way a browser does, and only between the
two sites; a real queue or a check that needs a browser is reported as such.

After a login the session cookie (``.ASPXAUTH``, about a year) is handed to the
config entry instead of the password. A dead session gives an anonymous basket,
not an error, so every basket read checks that it is the account's.
Middagsro never chooses a delivery time and never places an order.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
import logging
import re
import time
from typing import Any
import uuid

import aiohttp
from yarl import URL

from homeassistant.util import dt as dt_util

from .api import (
    Catalog,
    Offer,
    Product,
    RemaApiError,
    RemaAuthError,
    RemaConnectionError,
    ShoppingList,
    ShoppingListItem,
)

_LOGGER = logging.getLogger(__name__)

NEMLIG_ID = "nemlig"
NEMLIG_NAME = "Nemlig.com"
SITE = "https://www.nemlig.com"
SEARCH = "https://webapi.prod.knl.nemlig.it/searchgateway/api/search"
BFF = "https://webapi.prod.knl.nemlig.it/productbff/api/web"
# The webshop's own version; Nemlig may turn an old one away. Update it here.
APP_VERSION = "11.236.2"
AUTH_COOKIE = ".ASPXAUTH"
TIMEOUT = aiohttp.ClientTimeout(total=25)
TOKEN_TTL = 240  # seconds; Nemlig's tokens last 300
SETTINGS_TTL = 1800
OFFERS_TTL = 3600
SEARCH_CACHE = 3600
MAX_PRODUCTS = 3000
MAX_GROUPS = 8
MAX_OFFERS = 1500
MAX_CATEGORY_PAGES = 16
FREE = "ProductCampaignFreeProduct"
DELIVERY_DAYS = 7
# The webshop sends these with every call; an unknown client may be turned away.
_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/130.0 Safari/537.36"
    ),
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "da-DK,da;q=0.9,en;q=0.5",
    "platform": "web",
    "version": APP_VERSION,
    "device-size": "desktop",
}
# What a browser sends for a page (the waiting room answers pages, not API calls).
_PAGE_HEADERS = {
    "User-Agent": _HEADERS["User-Agent"],
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": _HEADERS["Accept-Language"],
}
_SITE_HOSTS = {"www.nemlig.com", "nemlig.com"}
_QUEUE_HOST = re.compile(r"(^|\.)queue-it\.net$", re.IGNORECASE)
_REDIRECTS = (301, 302, 303, 307, 308)
MAX_HOPS = 10
# Product groups on the offer page that are not the week's offers.
_NOT_OFFERS = re.compile(r"favorit|madspild|sponsor|gave|inspiration|nyhed", re.IGNORECASE)
_UNIT = re.compile(r"kr\.?\s*/\s*([a-zæøå]+)", re.IGNORECASE)
# The offer lists on /tilbud (the other blocks there are categories).
_OFFER_LISTS = re.compile(r"skarp pris|priskup|dagstilbud", re.IGNORECASE)
# "2 stk. 15,-" or "Mix 3 stk. 35,-": a multi-buy on an offer page.
_MULTI = re.compile(r"^(?:mix\s+)?(\d+)\s*stk\.?\s*(\d+(?:[.,]\d+)?)", re.IGNORECASE)
_BFF_UNITS = {"Weight": "kg", "Volume": "l", "Pieces": "stk"}


class NemligError(RemaApiError):
    """Nemlig.com could not be used."""


class NemligQueueError(NemligError):
    """Nemlig.com's waiting room (Queue-it) did not let the session in."""


def _queue_url(location: str) -> bool:
    return bool(_QUEUE_HOST.search(URL(location).host or ""))


def new_session_kwargs() -> dict[str, Any]:
    """What a Nemlig.com session needs: cookies sent as the site set them.

    Queue-it's accept cookie holds "=" and "&"; quoted (aiohttp's default) the
    site would not recognise it and send the session back to the queue.
    """
    return {"cookie_jar": aiohttp.CookieJar(quote_cookie=False)}


def _num(value: Any) -> float | None:
    """Kroner rounded half up to whole øre (never a binary-float half-way surprise)."""
    if value is None or isinstance(value, bool):
        return None
    try:
        return float(Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
    except (InvalidOperation, ValueError):
        return None


def _ore(value: Any) -> float | None:
    """An amount in øre (the product API's prices) as kroner."""
    if value is None or isinstance(value, bool):
        return None
    try:
        return float(Decimal(str(value)) / 100)
    except (InvalidOperation, ValueError):
        return None


def _campaign_price(campaign: dict[str, Any]) -> float | None:
    """What one piece costs with a single-item campaign, or None for none/multi-buy."""
    if not campaign:
        return None
    try:
        if int(campaign.get("MinQuantity") or 0) > 1:
            return None
    except (TypeError, ValueError):
        return None
    if campaign.get("Type") == FREE:
        return None  # a gift (one free with an order) is no price for the plan
    return _num(campaign.get("CampaignPrice"))


def _multi(campaign: dict[str, Any]) -> tuple[int, float] | None:
    """(pieces, total) of a multi-buy campaign ("3 for 48 kr."), or None."""
    try:
        pieces = int(campaign.get("MinQuantity") or 0)
    except (TypeError, ValueError):
        return None
    total = _num(campaign.get("TotalPrice")) or _num(campaign.get("CampaignPrice"))
    return (pieces, total) if pieces > 1 and total else None


def _max(value: Any) -> int | None:
    try:
        number = int(value or 0)
    except (TypeError, ValueError):
        return None
    return number if number > 0 else None


def _pid(value: Any) -> int | None:
    try:
        number = int(str(value).strip())
    except (TypeError, ValueError):
        return None
    return number if number > 0 else None


def _organic(item: dict[str, Any]) -> bool:
    labels = " ".join(str(label) for label in item.get("Labels") or []).lower()
    return "øko" in labels or bool(re.search(r"\bøko", str(item.get("Name") or "").lower()))


def to_product(item: dict[str, Any]) -> Product | None:
    """A Nemlig product in the shape the app knows (REMA's products).

    ``price`` is what the basket charges for one piece now; ``normal_price`` the
    price without the offer. A product that can't be delivered or is sold out is
    left out.
    """
    pid = _pid(item.get("Id"))
    name = " ".join(str(item.get("Name") or "").split())
    normal = _num(item.get("Price"))
    if pid is None or not name or normal is None:
        return None
    availability = item.get("Availability") or {}
    if availability and (
        availability.get("IsDeliveryAvailable") is False
        or availability.get("IsAvailableInStock") is False
    ):
        return None
    campaign = item.get("Campaign") or {}
    if not isinstance(campaign, dict):
        campaign = {}
    pay = _campaign_price(campaign)
    price = normal if pay is None else pay
    cheaper = pay is not None and pay < normal
    multi = _multi(campaign)
    on_offer = cheaper or (multi is not None and multi[1] < normal * multi[0])
    unit_label = str(item.get("UnitPriceLabel") or "")
    unit = _UNIT.search(unit_label)
    labels = [str(label) for label in item.get("Labels") or []]
    unit_price = _num(campaign.get("CampaignUnitPrice")) if pay is not None else None
    return Product(
        id=pid,
        name=name,
        underline=str(item.get("Description") or "").upper() or None,
        department=str(item.get("ProductMainGroupName") or item.get("Category") or "") or None,
        category=str(item.get("ProductSubGroupName") or item.get("SubCategory") or "") or None,
        price=price,
        normal_price=normal if cheaper else price,
        compare_unit=unit.group(1).lower() if unit else None,
        compare_unit_price=unit_price
        if unit_price is not None
        else _num(item.get("UnitPriceCalc")),
        is_advertised=on_offer,
        is_campaign=on_offer,
        price_valid_to=(str(campaign.get("IntervalEnd") or "") or None) if on_offer else None,
        upcoming_price=None,
        upcoming_from=None,
        upcoming_is_advertised=False,
        is_organic=_organic(item),
        labels=labels,
        image=str(item.get("PrimaryImage") or "") or None,
        max_per_order=_max(campaign.get("MaxQuantity")) if on_offer else None,
    )


def to_offer(item: dict[str, Any], start: datetime, end: datetime) -> Offer | None:
    """A product on Nemlig's offer page as an avis offer (its product linked)."""
    product = to_product(item)
    if product is None:
        return None
    campaign = item.get("Campaign") or {}
    if not isinstance(campaign, dict):
        campaign = {}
    multi = _multi(campaign)
    text = str(item.get("Description") or "") or None
    price: float | None
    pre_price: float | None = None
    quantity: str | None
    description: str | None
    if multi:
        pieces, total = multi
        price, quantity = total, f"{pieces} stk."
        before = _num(item.get("Price"))
        pre_price = _num(before * pieces) if before else None
        description = f"{pieces} for {total:.2f} kr. · {text or ''}".strip(" ·")
    else:
        price, quantity, description = product.price, text, text
        if (
            product.normal_price
            and product.price is not None
            and product.price < product.normal_price
        ):
            pre_price = product.normal_price
    if product.max_per_order:
        description = f"{description or ''} (max {product.max_per_order} stk.)".strip()
    valid_from = str(campaign.get("IntervalStart") or "") or start.isoformat()
    valid_to = str(campaign.get("IntervalEnd") or "") or end.isoformat()
    return Offer(
        id=f"nemlig-{product.id}",
        heading=product.name,
        description=description,
        price=price,
        pre_price=pre_price,
        quantity=quantity,
        valid_from=valid_from,
        valid_to=valid_to,
        product_ids=(product.id,),
        product_names=(product.name,),
        unlinked=False,
    )


def _bff_lines(item: dict[str, Any]) -> list[str]:
    return [
        str(line.get("text") or "").strip()
        for line in item.get("campaignLines") or []
        if isinstance(line, dict)
    ]


def bff_offer(
    item: dict[str, Any], start: datetime, end: datetime, *, listed: bool
) -> tuple[Offer, Product] | None:
    """A product from the offer page's data (prices in øre) as an offer and a product.

    ``listed``: it is on one of the offer lists (Skarp pris, Priskup ...). In a
    category block only a product that is cheaper than before, or a multi-buy, is
    an offer; the rest stand there at their normal price ("God pris").
    """
    pid = _pid(item.get("id"))
    name = " ".join(str(item.get("title") or "").split())
    price = _ore(item.get("price"))
    if pid is None or not name or not price:
        return None  # no price, or a gift (free with an order): not for the plan
    if str((item.get("availability") or {}).get("type") or "Available") != "Available":
        return None
    before = _ore(item.get("priceOriginal"))
    if before is not None and price >= before:
        return None  # no cheaper than its normal price: no offer
    lines = _bff_lines(item)
    multi_line = next((line for line in lines if _MULTI.match(line)), None)
    multi = _MULTI.match(multi_line) if multi_line else None
    if not (listed or multi or (before is not None and price < before)):
        return None
    limit = _max(item.get("labelMaxQuantity"))
    text = str(item.get("description") or "") or None
    per_unit = item.get("pricePerUnit") or {}
    image = item.get("image") or {}
    product = Product(
        id=pid,
        name=name,
        underline=(text or "").upper() or None,
        department=None,
        category=None,
        price=price,
        normal_price=before if before is not None else price,
        compare_unit=_BFF_UNITS.get(str(per_unit.get("unitType") or "")),
        compare_unit_price=_ore(per_unit.get("value")),
        is_advertised=True,
        is_campaign=True,
        price_valid_to=None,
        upcoming_price=None,
        upcoming_from=None,
        upcoming_is_advertised=False,
        is_organic=bool(re.search(r"\bøko", name.lower())),
        labels=lines,
        image=(str(image.get("source") or "") or None) if isinstance(image, dict) else None,
        max_per_order=limit,
    )
    quantity: str | None = text
    offer_price: float | None = price
    pre_price = before
    description = text
    if multi:
        pieces = int(multi.group(1))
        offer_price = _num(multi.group(2).replace(",", "."))
        quantity = f"{pieces} stk."
        pre_price = _num((before or price) * pieces)
        description = f"{multi_line} · {text or ''}".strip(" ·")
    if limit:
        description = f"{description or ''} (max {limit} stk.)".strip()
    offer = Offer(
        id=f"nemlig-{pid}",
        heading=name,
        description=description,
        price=offer_price,
        pre_price=pre_price,
        quantity=quantity,
        valid_from=start.isoformat(),
        valid_to=end.isoformat(),
        product_ids=(pid,),
        product_names=(name,),
        unlinked=False,
    )
    return offer, product


def bff_blocks(page: Any) -> list[tuple[str, str, list[dict[str, Any]]]]:
    """(heading, "Se alle" path, products) of each product list on an offer page."""
    blocks: list[tuple[str, str, list[dict[str, Any]]]] = []
    if not isinstance(page, dict):
        return blocks
    for block in page.get("pageContent") or []:
        if not isinstance(block, dict):
            continue
        products = block.get("products")
        if block.get("contentType") != "ProductList" and not products:
            continue
        header = block.get("header") or {}
        heading = str(header.get("title") or "").strip()
        button = header.get("button") or {}
        path = str(button.get("url") or "") if isinstance(button, dict) else ""
        if not re.fullmatch(r"/tilbud/[a-z0-9-]+", path):
            path = ""
        items = [p for p in products or [] if isinstance(p, dict)]
        blocks.append((heading, path, items))
    return blocks


def basket_terms(data: dict[str, Any]) -> dict[str, Any]:
    """The basket's fees and minimum order, as Nemlig.com charges them now."""
    lines = [
        line
        for line in data.get("Lines") or []
        if isinstance(line, dict) and int(_num(line.get("Quantity")) or 0) > 0
    ]
    return {
        "mode": "home",
        "pickup_store": None,
        "delivery": _num(data.get("DeliveryPrice")),
        "bags": _num(data.get("TotalBagsPrice")),
        "deposit": _num(data.get("TotalDepositsPrice")),
        "packing": None,
        "minimum": _num(data.get("MinimumOrderTotal")),
        "minimum_met": data.get("IsMinTotalValid")
        if isinstance(data.get("IsMinTotalValid"), bool)
        else None,
        "slot": str(data.get("FormattedDeliveryTime") or "") or None,
        "empty": not lines,
    }


def cheapest_slot(data: Any) -> tuple[float | None, str | None]:
    """The cheapest delivery time that can still be chosen: (price, "tir 14-21")."""
    best: tuple[float, str] | None = None
    days = data.get("DayRangeHours") if isinstance(data, dict) else None
    names = ("man", "tir", "ons", "tor", "fre", "lør", "søn")
    for day in days or []:
        if not isinstance(day, dict):
            continue
        for hour in day.get("DayHours") or []:
            if not isinstance(hour, dict) or hour.get("Availability") != 0:
                continue
            price = _num(hour.get("DeliveryPrice"))
            if price is None:
                continue
            try:
                when = datetime.fromisoformat(str(hour.get("Date"))[:10])
                label = f"{names[when.weekday()]} {int(hour['StartHour'])}-{int(hour['EndHour'])}"
            except (KeyError, TypeError, ValueError):
                label = ""
            if best is None or price < best[0]:
                best = (price, label)
    return (best[0], best[1] or None) if best else (None, None)


def basket_items(data: dict[str, Any]) -> list[ShoppingListItem]:
    """The basket's products (not bags, deposits or meal boxes)."""
    items: list[ShoppingListItem] = []
    for line in data.get("Lines") or []:
        if not isinstance(line, dict):
            continue
        pid = _pid(line.get("Id"))
        try:
            amount = int(line.get("Quantity") or 0)
        except (TypeError, ValueError):
            raise NemligError("Nemlig.com returned an invalid basket line") from None
        if pid is None or amount <= 0:
            continue
        items.append(
            ShoppingListItem(
                id=pid,
                product_id=pid,
                name=str(line.get("Name") or pid),
                bought=False,
                amount=amount,
                underline=str(line.get("Description") or "") or None,
                price=_num(line.get("ItemPrice")),
                image=str(line.get("PrimaryImage") or "") or None,
            )
        )
    return items


def offer_groups(page: Any) -> list[tuple[str, str]]:
    """(heading, product group id) of the offer page's lists of products."""
    found: list[tuple[str, str]] = []

    def visit(node: Any) -> None:
        if isinstance(node, list):
            for child in node:
                visit(child)
        elif isinstance(node, dict):
            group = node.get("ProductGroupId")
            heading = str(node.get("Heading") or "").strip()
            if (
                isinstance(group, str)
                and re.fullmatch(r"[0-9a-f-]{36}", group)
                and str(node.get("TemplateName") or "").startswith("productlist")
                and not _NOT_OFFERS.search(heading)
                and group not in {g for _h, g in found}
            ):
                found.append((heading, group))
            for child in node.values():
                visit(child)

    visit(page)
    return found[:MAX_GROUPS]


def week_of(now: datetime) -> tuple[datetime, datetime]:
    """Monday 00:00 to Sunday 23:59:59, Danish time, of the week ``now`` is in."""
    local = dt_util.as_local(now)
    monday = (local - timedelta(days=local.weekday())).replace(
        hour=0, minute=0, second=0, microsecond=0
    )
    return monday, monday + timedelta(days=7, seconds=-1)


class NemligClient:
    """A Nemlig.com account: search, offers and basket (never checkout)."""

    pickup_name = ""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        email: str,
        password: str,
        saved: dict[str, Any] | None = None,
        on_session: Callable[[dict[str, str]], None] | None = None,
    ) -> None:
        """Log in with a saved session (or, the first time, the password).

        ``on_session`` is told the session after a login with the password, so
        the config entry can keep it in the password's place.
        """
        self.session = session
        self.email = email
        self.password = password
        self.saved = dict(saved or {})
        self.on_session = on_session
        self.user_id: int | None = None
        self._token: str | None = None
        self._token_at = 0.0
        self._logged_in = False
        self._login_lock = asyncio.Lock()
        self._change = asyncio.Lock()
        self._settings_lock = asyncio.Lock()
        self._settings: dict[str, Any] = {}
        self._groups: list[tuple[str, str]] = []
        self._settings_at = 0.0
        self._offers: list[Offer] = []
        self._offers_at = 0.0
        self._searches: dict[str, tuple[float, list[int]]] = {}
        self._products: dict[int, Product] = {}
        self._amounts: dict[int, int] = {}

    # ------------------------------------------------------------ requests

    def _xsrf(self) -> str | None:
        cookie = self.session.cookie_jar.filter_cookies(URL(SITE)).get("XSRF-TOKEN")
        return cookie.value if cookie else None

    async def _async_pass_queue(self, url: str = f"{SITE}/") -> None:
        """Open a Nemlig.com page the way a browser does, through the waiting room.

        Redirects are followed one at a time, and only between Nemlig.com and
        Queue-it: the site sends the session to the queue, the queue sends it
        back with a token, and the site sets its accept cookie for the token.
        A page from the queue itself is a real queue (or a check that needs a
        browser): Middagsro can't wait in it.
        """
        for _hop in range(MAX_HOPS):
            target = URL(url)
            host = (target.host or "").lower()
            queue = bool(_QUEUE_HOST.search(host))
            if target.scheme != "https" or (host not in _SITE_HOSTS and not queue):
                raise NemligError("Nemlig.com sendte videre til en ukendt side")
            try:
                async with self.session.get(
                    target, headers=_PAGE_HEADERS, timeout=TIMEOUT, allow_redirects=False
                ) as response:
                    status = response.status
                    location = response.headers.get("Location", "")
                    await response.read()
            except (aiohttp.ClientError, TimeoutError):
                raise RemaConnectionError("Could not reach Nemlig.com") from None
            if status in _REDIRECTS and location:
                url = str(target.join(URL(location)))
                continue
            if queue:
                raise NemligQueueError(
                    "Nemlig.com har kø lige nu (Queue-it lukkede ikke Middagsro ind). "
                    "Prøv igen om lidt"
                )
            if status >= 400:
                raise NemligError(f"Nemlig.com answered HTTP {status}")
            return
        raise NemligQueueError("Nemlig.com's kø sendte frem og tilbage. Prøv igen om lidt")

    async def _raw(
        self,
        method: str,
        url: str,
        *,
        params: dict[str, Any] | None = None,
        body: dict[str, Any] | None = None,
        auth: bool = True,
        xsrf: bool = False,
    ) -> Any:
        for attempt in (0, 1):
            headers = {**_HEADERS, "X-Correlation-Id": str(uuid.uuid4())}
            if auth and self._token:
                headers["Authorization"] = f"Bearer {self._token}"
            if xsrf and (token := self._xsrf()):
                headers["X-XSRF-TOKEN"] = token
            try:
                async with self.session.request(
                    method,
                    url,
                    params=params,
                    json=body,
                    headers=headers,
                    timeout=TIMEOUT,
                    allow_redirects=False,
                ) as response:
                    status = response.status
                    location = response.headers.get("Location", "")
                    if status in (401, 403):
                        raise RemaAuthError("Nemlig.com authentication was rejected")
                    if status < 300 or status >= 400:
                        if status >= 400:
                            raise NemligError(f"Nemlig.com answered HTTP {status}")
                        return await response.json(content_type=None)
            except (aiohttp.ClientError, TimeoutError, ValueError) as err:
                # Never expose request URLs, credentials or response bodies.
                _LOGGER.debug("Nemlig.com %s: %s", URL(url).path, type(err).__name__)
                raise RemaConnectionError("Could not reach Nemlig.com") from None
            if not (status in _REDIRECTS and location and _queue_url(location)):
                raise NemligError(f"Nemlig.com sendte videre (HTTP {status})")
            if attempt:
                raise NemligQueueError(
                    "Nemlig.com har kø lige nu (Queue-it lukkede ikke Middagsro ind). "
                    "Prøv igen om lidt"
                )
            # The accept cookie ran out: through the waiting room once more, then again.
            await self._async_pass_queue()
        raise AssertionError("unreachable")  # pragma: no cover

    async def _async_token(self, *, force: bool = False) -> str:
        if not force and self._token and time.monotonic() - self._token_at < TOKEN_TTL:
            return self._token
        data = await self._raw("GET", f"{SITE}/webapi/Token", auth=False)
        token = data.get("access_token") if isinstance(data, dict) else None
        if not isinstance(token, str) or not token:
            raise NemligError("Nemlig.com did not hand out a token")
        self._token, self._token_at = token, time.monotonic()
        return token

    async def async_login(self, *, force: bool = False) -> int:
        """Session cookies -> token -> login -> the account's token and number.

        A saved session is tried first; when it is over, the password (if the
        entry still has one) logs in again, else the login has expired.
        """
        async with self._login_lock:
            if not force and self._logged_in and self.user_id:
                await self._async_token()
                return self.user_id
            self._logged_in = False
            self._token = None
            # The front page gives the session its cookies (the waiting room's
            # accept cookie and the XSRF token).
            await self._async_pass_queue()
            cookie = str(self.saved.get(AUTH_COOKIE) or "")
            if cookie:
                self.session.cookie_jar.update_cookies(
                    {AUTH_COOKIE: cookie}, response_url=URL(SITE)
                )
                uid = await self._async_account()
                if uid is not None:
                    return uid
                self.saved = {}  # over: nemlig answers as for a visitor
                self.session.cookie_jar.clear(lambda morsel: morsel.key == AUTH_COOKIE)
                if not self.password:
                    raise RemaAuthError("Nemlig.com-login er udløbet. Log ind igen")
            if not self.password:
                raise RemaAuthError("Nemlig.com needs a login")
            await self._async_token(force=True)
            try:
                answer = await self._raw(
                    "POST",
                    f"{SITE}/webapi/login",
                    body={
                        "Username": self.email,
                        "Password": self.password,
                        "CheckForExistingProducts": True,
                        "DoMerge": True,
                        "AppInstalled": False,
                        "SaveExistingBasket": False,
                    },
                    xsrf=True,
                )
            except NemligError as err:
                if "HTTP 4" in str(err):
                    raise RemaAuthError("Nemlig.com did not accept the login") from None
                raise
            if not isinstance(answer, dict) or (
                answer.get("ErrorMessage") and not answer.get("RedirectUrl")
            ):
                raise RemaAuthError("Nemlig.com did not accept the login")
            uid = await self._async_account()
            if uid is None:
                raise RemaAuthError("Nemlig.com did not confirm the account")
            self._hand_over_session()
            return uid

    async def _async_account(self) -> int | None:
        """The account's number with the session's cookies, or None for a visitor."""
        await self._async_token(force=True)
        try:
            user = await self._raw("GET", f"{SITE}/webapi/user/GetCurrentUser")
        except RemaAuthError:
            return None
        uid = _pid((user or {}).get("DebitorId")) if isinstance(user, dict) else None
        if uid is None:
            return None
        self.user_id, self._logged_in = uid, True
        self._settings_at = 0.0  # the account's delivery zone and prices
        return uid

    def _hand_over_session(self) -> None:
        cookie = self.session.cookie_jar.filter_cookies(URL(SITE)).get(AUTH_COOKIE)
        if cookie is None or not cookie.value:
            return
        self.saved = {AUTH_COOKIE: cookie.value}
        if self.on_session is not None:
            self.on_session(dict(self.saved))

    async def _call(
        self,
        method: str,
        url: str,
        *,
        params: dict[str, Any] | None = None,
        body: dict[str, Any] | None = None,
        xsrf: bool = False,
    ) -> Any:
        """A logged-in call; logged in again once if the session has ended."""
        await self.async_login()
        for attempt in (0, 1):
            try:
                return await self._raw(method, url, params=params, body=body, xsrf=xsrf)
            except RemaAuthError:
                if attempt:
                    raise
                await self.async_login(force=True)
        raise RemaAuthError("Nemlig.com login expired")

    # ------------------------------------------------------------ settings and offers

    async def _async_settings(self) -> dict[str, Any]:
        """The account's delivery zone, time slot and the catalogue's stamp.

        From the offer page as data; when the webshop only shows it as a page, from the
        basket, which has the account's own zone and time slot too.
        """
        async with self._settings_lock:  # a whole list is searched at once: read it once
            if self._settings and time.monotonic() - self._settings_at < SETTINGS_TTL:
                return self._settings
            return await self._async_read_settings()

    async def _async_read_settings(self) -> dict[str, Any]:
        page: Any = None
        try:
            page = await self._call("GET", f"{SITE}/tilbud", params={"GetAsJson": 1})
        except (NemligError, RemaConnectionError) as err:
            _LOGGER.debug("Nemlig.com's offer page could not be read: %s", err)
        settings = page.get("Settings") if isinstance(page, dict) else None
        if not isinstance(settings, dict) or not settings.get("TimeslotUtc"):
            page, settings = {}, await self._async_basket()
            if not settings.get("TimeslotUtc"):
                raise NemligError("Nemlig.com's delivery zone could not be read")
            settings = {key: settings.get(key) for key in ("TimeslotUtc", "DeliveryZoneId")}
        self._settings = settings
        self._groups = offer_groups(page.get("content"))
        self._settings_at = time.monotonic()
        return settings

    def _base(self, settings: dict[str, Any]) -> str:
        return (
            f"{SITE}/webapi/{settings.get('CombinedProductsAndSitecoreTimestamp') or 'x'}/"
            f"{settings['TimeslotUtc']}/{settings.get('DeliveryZoneId') or 0}/"
            f"{settings.get('UserId') or self.user_id or 0}"
        )

    async def async_offers(self) -> list[Offer]:
        """This week's offers (kept for an hour): the offer lists first, then every
        offer on each category's own page. The old product-group calls are the
        fallback if the offer page's data can't be read."""
        if self._offers and time.monotonic() - self._offers_at < OFFERS_TTL:
            return self._offers
        start, end = week_of(datetime.now(UTC))
        try:
            offers = await self._async_page_offers(start, end)
        except (NemligError, RemaConnectionError) as err:
            _LOGGER.debug("Nemlig.com's offer page data could not be read: %s", err)
            offers = []
        if not offers:
            offers = await self._async_group_offers(start, end)
        self._offers, self._offers_at = offers[:MAX_OFFERS], time.monotonic()
        return self._offers

    async def _async_page(self, path: str) -> Any:
        return await self._call("GET", f"{BFF}/page", params={"path": path})

    async def _async_page_offers(self, start: datetime, end: datetime) -> list[Offer]:
        page = await self._async_page("/tilbud")
        blocks = bff_blocks(page)
        found: dict[str, Offer] = {}

        def take(items: list[dict[str, Any]], *, listed: bool) -> None:
            for item in items:
                try:
                    pair = bff_offer(item, start, end, listed=listed)
                except (KeyError, TypeError, ValueError):
                    continue
                if pair is not None and pair[0].id not in found:
                    found[pair[0].id] = pair[0]
                    if pair[1].id not in self._products:  # a search knows it better
                        self._remember(pair[1])

        blocks = [b for b in blocks if not _NOT_OFFERS.search(b[0])]
        for heading, _path, items in blocks:
            if _OFFER_LISTS.search(heading):
                take(items, listed=True)
        paths = list(dict.fromkeys(path for _h, path, _i in blocks if path))[:MAX_CATEGORY_PAGES]
        pages = await asyncio.gather(
            *(self._async_page(path) for path in paths), return_exceptions=True
        )
        # A category page that fails: its block on /tilbud stands in for it.
        failed = {
            path for path, got in zip(paths, pages, strict=True) if isinstance(got, BaseException)
        }
        for heading, path, items in blocks:
            if not _OFFER_LISTS.search(heading) and (
                not path or path in failed or path not in paths
            ):
                take(items, listed=False)
        for got in pages:
            if isinstance(got, BaseException):
                continue
            for heading, _path, items in bff_blocks(got):
                if not _NOT_OFFERS.search(heading):
                    take(items, listed=False)
        return list(found.values())

    async def _async_group_offers(self, start: datetime, end: datetime) -> list[Offer]:
        settings = await self._async_settings()
        offers: dict[str, Offer] = {}
        for heading, group in self._groups:
            try:
                data = await self._call(
                    "GET",
                    f"{self._base(settings)}/Products/GetByProductGroupId",
                    params={"productGroupId": group, "sortorder": "default"},
                )
            except NemligError as err:
                _LOGGER.debug("Nemlig.com's %s could not be read: %s", heading, err)
                continue
            items = data.get("Products") if isinstance(data, dict) else None
            for item in items or []:
                if not isinstance(item, dict):
                    continue
                offer = to_offer(item, start, end)
                if offer is not None and offer.id not in offers:
                    offers[offer.id] = offer
                    if (product := to_product(item)) is not None:
                        self._remember(product)
        return list(offers.values())

    async def async_catalogs(self) -> list[Catalog]:
        """This week's offers as one avis (Nemlig has no printed one)."""
        offers = await self.async_offers()
        start, end = week_of(datetime.now(UTC))
        week = start.isocalendar().week
        return [
            Catalog(
                id=f"nemlig-{start.date().isoformat()}",
                label=f"Nemlig.com tilbud uge {week}",
                valid_from=start,
                valid_to=end,
                offer_count=len(offers) or None,
            )
        ]

    # ------------------------------------------------------------ search

    def _remember(self, product: Product) -> None:
        self._products[product.id] = product
        if len(self._products) > MAX_PRODUCTS:
            for pid in list(self._products)[: MAX_PRODUCTS // 2]:
                del self._products[pid]
            self._searches.clear()

    async def async_search(self, query: str, limit: int = 12) -> list[Product]:
        """Products for a search with the account's prices, best first (kept an hour)."""
        text = " ".join(str(query or "").split()).lower()[:80]
        if not text:
            return []
        limit = max(1, min(limit, 40))
        key = f"{limit}|{text}"
        cached = self._searches.get(key)
        if cached and time.monotonic() - cached[0] < SEARCH_CACHE:
            return [self._products[i] for i in cached[1] if i in self._products]
        settings = await self._async_settings()
        data = await self._call(
            "GET",
            SEARCH,
            params={
                "query": text,
                "take": limit,
                "skip": 0,
                "recipeCount": 0,
                "timestamp": settings.get("CombinedProductsAndSitecoreTimestamp") or "",
                "timeslotUtc": settings["TimeslotUtc"],
                "deliveryZoneId": settings.get("DeliveryZoneId") or 0,
            },
        )
        block = (data or {}).get("Products") if isinstance(data, dict) else None
        hits = block.get("Products") if isinstance(block, dict) else None
        products = [
            p for p in (to_product(h) for h in hits or [] if isinstance(h, dict)) if p is not None
        ]
        for product in products:
            self._remember(product)
        self._searches[key] = (time.monotonic(), [p.id for p in products])
        return products

    def known(self, product_ids: list[int]) -> list[Product]:
        """Products found before (by a search or on the offer page)."""
        return [self._products[i] for i in product_ids if i in self._products]

    # ------------------------------------------------------------ basket

    async def async_select_location(self, *, force: bool = True) -> None:
        """Nemlig delivers to the account's address: nothing to choose."""

    async def _async_basket(self) -> dict[str, Any]:
        """The account's basket. A session that ended gives a visitor's basket (no
        e-mail), not an error: log in again once, and never use a visitor's basket."""
        for attempt in (0, 1):
            data = await self._call("GET", f"{SITE}/webapi/basket/GetBasket")
            if not isinstance(data, dict):
                raise NemligError("Nemlig.com returned an unexpected basket")
            if data.get("Email") or "Email" not in data:
                return data
            if attempt:
                break
            await self.async_login(force=True)
        raise RemaAuthError("Nemlig.com gav en kurv uden login")

    async def async_list(self) -> ShoppingList:
        """The basket as it is now."""
        data = await self._async_basket()
        items = basket_items(data)
        self._amounts = {item.id: item.amount for item in items}
        return ShoppingList(id=1, name=NEMLIG_NAME, items=items)

    def amount(self, product_id: int, shopping_list: ShoppingList | None = None) -> int:
        """How many of a product the basket has, as last read or set here."""
        if product_id in self._amounts:
            return self._amounts[product_id]
        items = shopping_list.items if shopping_list else []
        return next((i.amount for i in items if i.id == product_id), 0)

    async def async_set_amount(self, product_id: int, amount: int, *, verify: bool = True) -> None:
        """Set an absolute quantity (Nemlig's AddToBasket sets, it doesn't add)."""
        async with self._change:
            data: Any = None
            await self._async_basket()  # never fill a visitor's basket
            # A timed-out write may have succeeded; the check after it tells.
            try:
                data = await self._call(
                    "POST",
                    f"{SITE}/webapi/basket/AddToBasket",
                    body={
                        "ProductId": str(product_id),
                        "quantity": max(0, int(amount)),
                        "AffectPartialQuantity": False,
                        "disableQuantityValidation": False,
                    },
                    xsrf=True,
                )
            except RemaConnectionError:
                data = None
            if isinstance(data, dict) and "Lines" in data:
                items = basket_items(data)
                self._amounts = {item.id: item.amount for item in items}
            else:
                self._amounts[product_id] = amount
            if not verify:
                return
            if (await self.async_confirm({product_id: amount})) != {product_id}:
                raise NemligError("Nemlig.com bekræftede ikke antallet. Prøv igen")

    async def async_confirm(self, targets: dict[int, int]) -> set[int]:
        """The products whose quantity in the basket is now the wanted one (one read)."""
        if not targets:
            return set()
        shopping = await self.async_list()
        actual = {item.id: item.amount for item in shopping.items}
        return {pid for pid, amount in targets.items() if actual.get(pid, 0) == amount}

    # ------------------------------------------------------------ fees

    async def async_terms(self) -> dict[str, Any]:
        """Fees, minimum order and the cheapest delivery time now (read only)."""
        terms = basket_terms(await self._async_basket())
        try:
            days = await self._call(
                "GET",
                f"{SITE}/webapi/v2/Delivery/GetDeliveryDays",
                params={"days": DELIVERY_DAYS, "showForSubscriptions": "false"},
            )
        except (NemligError, RemaConnectionError) as err:
            _LOGGER.debug("Nemlig.com's delivery times could not be read: %s", err)
            days = None
        terms["delivery_from"], terms["delivery_from_slot"] = cheapest_slot(days)
        return terms
