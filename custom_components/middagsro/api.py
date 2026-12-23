"""Client for the REMA 1000 Denmark web API.

REMA 1000 has no public API. This client talks to the same endpoints as
rema1000.dk and shop.rema1000.dk, so it may break if REMA changes their site.

Login flow (as used by the webshop):
1. GET  {site}/konto/auth                  -> the site starts an OAuth2/PKCE
                                              authorization and redirects to
                                              login.rema1000.dk
2. POST cphapp.rema1000.dk/api/oauth2/login -> e-mail + password, returns the
                                              authorize URL to continue with
3. GET  that URL                           -> authorize -> {site}/api/auth/callback
                                              which sets access_token and
                                              refresh_token cookies
The access token is a JWT (about 1 hour) sent as a Bearer token to
api.digital.rema1000.dk. It is renewed with POST {site}/api/auth/refresh,
and if that fails we log in again. REMA answers a session that is over with
HTTP 500, not 401: one 500 may be a busy server, two in a row mean log in again.
Redirects in the login are followed one at a time, to REMA's own sites only.
"""

from __future__ import annotations

import asyncio
import base64
from collections.abc import Awaitable, Callable
from dataclasses import asdict, dataclass, field, replace
from datetime import UTC, datetime, time as clock_time, timedelta
import hashlib
import json
import logging
import re
import secrets
import time
from typing import Any
from urllib.parse import unquote
import uuid
from zoneinfo import ZoneInfo

import aiohttp
from yarl import URL

from .allergens import declaration_text

_LOGGER = logging.getLogger(__name__)

LOGIN_API_URL = "https://cphapp.rema1000.dk/api/oauth2/login"
LOGIN_HOST = "login.rema1000.dk"
LOGIN_ORIGIN = f"https://{LOGIN_HOST}"
# The webshop flow is tried first because it was observed end to end.
SITES = ("https://shop.rema1000.dk", "https://rema1000.dk")
API_BASE = "https://api.digital.rema1000.dk/api"

# Digital receipts (kvitteringer) live on the REMA 1000 Scan Selv backend (an
# Azure API-management gateway), which validates a Scan Selv-audience token —
# the webshop token the client holds is refused there. So receipts use the
# Scan Selv app's own OAuth2+PKCE sign-in (reverse-engineered from
# dk.rema1000.app 1.8.15): authorize with the account's e-mail/password at the
# login host, exchange the code for a Scan Selv token, and call the gateway
# with it. All values below are the app's own.
SCAN_CLIENT_ID = "scan-and-pay"
SCAN_REDIRECT_URI = "dk.rema1000.app://logincallback"
AUTHORIZE_URL = "https://api.digital.rema1000.dk/api/oauth2/authorize"
TOKEN_NEW_URL = "https://apim-rema-scan-prod.azure-api.net/v1/token/new"
TOKEN_RENEW_URL = "https://apim-rema-scan-prod.azure-api.net/v1/token/renew"
RECEIPTS_URL = "https://apim-rema-scan-prod.azure-api.net/v1/user/receipts"
RECEIPTS_SINCE_DEFAULT = datetime(2000, 1, 1, tzinfo=UTC)  # "all receipts"

TJEK_DEFAULT_BASE = "https://squid-api.tjek.com"
TJEK_DEALER_ID = "11deC"  # REMA 1000 Danmark on Tjek / eTilbudsavis

STORE_ID = 1
REQUEST_TIMEOUT = aiohttp.ClientTimeout(total=30, sock_connect=10)
TOKEN_REFRESH_MARGIN = 120  # seconds before expiry we renew the token
RESUME_RETRY_DELAY = 3  # seconds before the kept session is renewed a second time
MAX_LOGIN_HOPS = 12
WRITE_CHECKS = 3  # reads of a list after a write that timed out
WRITE_CHECK_DELAY = 1.0
# A busy or briefly broken server: try again after a moment, twice.
RETRY_STATUSES = frozenset({429, 502, 503, 504})
RETRY_DELAYS = (1.0, 3.0)
PRIMARY_LIST_TTL = 15 * 60  # seconds the primary list's id is remembered
OFFER_PRODUCTS_TTL = 6 * 3600  # seconds Tjek's products of an offer are remembered
TJEK_CONFIG_RETRY = 5 * 60  # seconds before the Tjek key is looked for again after a failure

BASE_HEADERS = {
    "Accept": "application/json",
    "X-Device": "web",
    "X-Locale": "da",
    "X-Timezone": "Copenhagen/Europe",
}

_AMOUNT_PREFIX = re.compile(r"^\s*(\d+)\s*[x×*]\s*(.+?)\s*$", re.IGNORECASE)


class RemaError(Exception):
    """Base error for the REMA 1000 client."""


class RemaAuthError(RemaError):
    """Login rejected or session can no longer be renewed."""


class RemaConnectionError(RemaError):
    """REMA 1000 could not be reached."""


class RemaApiError(RemaError):
    """REMA 1000 answered with something unexpected."""

    def __init__(self, message: str, status: int | None = None) -> None:
        """Initialize the error."""
        super().__init__(message)
        self.status = status


class RemaBotCheckError(RemaApiError):
    """REMA 1000's login wants a browser (a bot check)."""


class RemaNoListError(RemaApiError):
    """The REMA 1000 account has no shopping list yet (none made in the app)."""


# A list id for an account without lists: the list is empty, nothing can be added.
NO_LIST = 0
NO_LIST_MESSAGE = (
    "Din REMA 1000-konto har ingen indkøbsliste endnu. Opret en i REMA 1000-appen, "
    "så bruger Middagsro den"
)


# --------------------------------------------------------------------- models


# How long the last prices still count when REMA has none for the moment.
PRICE_GAP = timedelta(days=2)
DANISH_TIME = ZoneInfo("Europe/Copenhagen")


def week_end(moment: datetime) -> datetime:
    """The first sunday 00:00 UTC at or after a moment: when REMA's new prices start.

    That is 02:00 danish summer time (01:00 in winter).
    """
    utc = moment.astimezone(UTC)
    sunday = utc.date() + timedelta(days=(6 - utc.weekday()) % 7)
    turn = datetime.combine(sunday, clock_time(), UTC)
    if turn < utc:
        turn = datetime.combine(sunday + timedelta(days=7), clock_time(), UTC)
    return turn


def parse_time(value: Any) -> datetime | None:
    """Parse an ISO 8601 timestamp from the API."""
    if not value or not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed


def _float(value: Any) -> float | None:
    """Convert a number-ish API value to float."""
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _shelf_price(value: Any) -> float | None:
    """A product's price; 0, a negative one and 0.01 are placeholders, not prices."""
    price = _float(value)
    return price if price is not None and price >= 0.5 else None


def _name_of(value: Any) -> str | None:
    """Department/category is an object with a name, or sometimes just a name."""
    if isinstance(value, dict):
        name = value.get("name")
        return str(name) if name else None
    return str(value) if value else None


def split_amount(text: str) -> tuple[int, str]:
    """Split '3 x mælk' into (3, 'mælk'). Plain text gives amount 1."""
    if match := _AMOUNT_PREFIX.match(text):
        return max(1, int(match.group(1))), match.group(2)
    return 1, text.strip()


def _kroner(value: Any) -> float | None:
    """A money amount from the receipts API as kroner.

    REMA stores receipt amounts as whole øre (integers), e.g. 1995 -> 19.95.
    A value that already carries a decimal separator is read as kroner, so the
    helper is right whether the field is an integer øre amount or a string.
    """
    if value is None or isinstance(value, bool) or value == "":
        return None
    if isinstance(value, int):
        return round(value / 100, 2)
    text = str(value).strip()
    try:
        if "." in text or "," in text:
            return round(float(text.replace(",", ".")), 2)
        return round(int(text) / 100, 2) if text else None  # a bare integer is øre
    except ValueError:
        return None


def _receipt_time(value: Any) -> datetime | None:
    """A receipt timestamp: an ISO string, or epoch milliseconds/seconds."""
    if isinstance(value, bool) or value in (None, ""):
        return None
    if isinstance(value, (int, float)):
        seconds = value / 1000 if value > 1e11 else value  # ms if it is that big
        try:
            return datetime.fromtimestamp(seconds, UTC)
        except (OverflowError, OSError, ValueError):
            return None
    return parse_time(str(value))


def _first(data: dict[str, Any], *keys: str) -> Any:
    """The first present, non-null value among several candidate keys."""
    for key in keys:
        if isinstance(data, dict) and data.get(key) is not None:
            return data[key]
    return None


@dataclass(slots=True, frozen=True)
class ReceiptItem:
    """One line on a digital receipt."""

    name: str
    quantity: int | None = None
    price: float | None = None  # kroner, the line's price as printed
    deposit: float | None = None
    discount: float | None = None
    vat: float | None = None

    @classmethod
    def from_api(cls, raw: Any) -> ReceiptItem:
        """Read a receipt line defensively from the API's JSON."""
        if not isinstance(raw, dict):
            raise TypeError("receipt line is not an object")
        name = _first(raw, "shelfText1", "shelf_text_1", "name", "text", "description")
        extra = _first(raw, "shelfText2", "shelf_text_2", "underline")
        label = " ".join(p for p in (str(name or "").strip(), str(extra or "").strip()) if p)
        price = _first(raw, "price", "amount", "total")
        qty = _first(raw, "quantity", "qty", "count")
        return cls(
            name=label or "Vare",
            quantity=int(qty)
            if isinstance(qty, (int, float, str)) and str(qty).isdigit()
            else None,
            price=_kroner(price),
            deposit=_kroner(_first(raw, "deposit", "pant")),
            discount=_kroner(_first(raw, "discount", "rabat")),
            vat=_kroner(_first(raw, "vat", "moms")),
        )

    @classmethod
    def from_dict(cls, raw: Any) -> ReceiptItem:
        """Rebuild from a stored ``as_dict`` (persisted receipts)."""
        if not isinstance(raw, dict):
            raise TypeError("receipt line is not an object")
        return cls(
            name=str(raw.get("name") or "Vare"),
            quantity=raw.get("quantity"),
            price=raw.get("price"),
            deposit=raw.get("deposit"),
            discount=raw.get("discount"),
            vat=raw.get("vat"),
        )

    def as_dict(self) -> dict[str, Any]:
        """A plain dict for service responses."""
        return asdict(self)


@dataclass(slots=True, frozen=True)
class ReceiptStore:
    """The store a receipt was issued by."""

    number: str | None = None
    name: str | None = None
    address: str | None = None  # the street (address1)
    address2: str | None = None  # e.g. "v/ Rasmus Brødsgaard Christensen"
    zip: str | None = None
    city: str | None = None
    phone: str | None = None
    cvr: str | None = None

    @classmethod
    def from_api(cls, raw: Any) -> ReceiptStore | None:
        """Read the store block of a receipt, if present.

        The address can be a nested object ``{address1, address2, zip, city}``
        or flat keys on the store block; both are accepted.
        """
        if not isinstance(raw, dict):
            return None
        nested = _first(raw, "address", "storeAddress", "location")
        addr = nested if isinstance(nested, dict) else {}
        street = _first(addr, "address1", "street", "address_line1") or _first(
            raw, "address1", "street"
        )
        # A top-level "address" is a street only when it is a plain string.
        if street is None and isinstance(nested, str):
            street = nested
        return cls(
            number=_as_str(_first(raw, "storeNumber", "store_number", "number", "id")),
            name=_as_str(_first(raw, "name", "storeName")),
            address=_as_str(street),
            address2=_as_str(
                _first(addr, "address2", "address_line2") or _first(raw, "address2", "owner")
            ),
            zip=_as_str(
                _first(addr, "zip", "zipCode", "postalCode")
                or _first(raw, "zip", "zipCode", "postalCode")
            ),
            city=_as_str(_first(addr, "city", "town") or _first(raw, "city", "town")),
            phone=_as_str(
                _first(raw, "phone", "phoneNumber", "tlf") or _first(addr, "phone", "phoneNumber")
            ),
            cvr=_as_str(_first(raw, "cvr", "cvrNumber", "vatNumber")),
        )

    @classmethod
    def from_dict(cls, raw: Any) -> ReceiptStore | None:
        """Rebuild from a stored ``as_dict`` (persisted receipts)."""
        if not isinstance(raw, dict):
            return None
        return cls(
            number=raw.get("number"),
            name=raw.get("name"),
            address=raw.get("address"),
            address2=raw.get("address2"),
            zip=raw.get("zip"),
            city=raw.get("city"),
            phone=raw.get("phone"),
            cvr=raw.get("cvr"),
        )

    def as_dict(self) -> dict[str, Any]:
        """A plain dict for service responses."""
        return asdict(self)


@dataclass(slots=True, frozen=True)
class Receipt:
    """A digital receipt (kvittering) for one purchase."""

    id: str
    display_id: str | None
    date: datetime | None
    total: float | None  # kroner - paid, i.e. after discounts
    total_string: str | None
    total_discount: float | None
    total_vat: float | None
    gross: float | None  # "bruttosubtotal" - before discounts
    payment_source: str | None
    card_type: str | None
    masked_pan: str | None
    store: ReceiptStore | None
    items: tuple[ReceiptItem, ...]

    @classmethod
    def from_api(cls, raw: Any) -> Receipt:
        """Read a receipt defensively from the API's JSON.

        Field names are reverse-engineered from the app's local store, so both
        the names seen there and common alternatives are accepted; a line that
        cannot be read is skipped rather than failing the whole receipt.
        """
        if not isinstance(raw, dict):
            raise TypeError("receipt is not an object")
        rid = _first(raw, "id", "receiptId", "displayId", "display_id")
        if rid is None:
            raise ValueError("receipt without an id")
        provider = _first(raw, "paymentProvider", "payment_provider", "paymentProviderInfo") or {}
        if not isinstance(provider, dict):
            provider = {}
        raw_items = _first(raw, "items", "lines", "receiptItems") or []
        items: list[ReceiptItem] = []
        for line in raw_items if isinstance(raw_items, list) else []:
            try:
                items.append(ReceiptItem.from_api(line))
            except (TypeError, ValueError):
                continue
        total = _kroner(_first(raw, "totalPrice", "total_price", "total", "amount"))
        total_discount = _kroner(_first(raw, "totalDiscount", "total_discount"))
        gross = _kroner(
            _first(raw, "grossSubtotal", "gross_subtotal", "subtotal", "bruttoSubtotal")
        )
        if gross is None and total is not None:
            # The printed "bruttosubtotal" = paid total + the discounts given.
            gross = round(total + (total_discount or 0.0), 2)
        return cls(
            id=str(rid),
            display_id=_as_str(_first(raw, "displayId", "display_id", "number")),
            date=_receipt_time(_first(raw, "paymentDate", "payment_date", "date", "createdAt")),
            total=total,
            total_string=_as_str(_first(raw, "totalPriceString", "total_price_string")),
            total_discount=total_discount,
            total_vat=_kroner(_first(raw, "totalVat", "total_vat")),
            gross=gross,
            payment_source=_as_str(_first(raw, "paymentSource", "payment_source")),
            card_type=_as_str(_first(provider, "cardType", "card_type", "type")),
            masked_pan=_as_str(_first(provider, "maskedPan", "masked_pan", "pan")),
            store=ReceiptStore.from_api(_first(raw, "store", "shop")),
            items=tuple(items),
        )

    @classmethod
    def from_dict(cls, raw: Any) -> Receipt:
        """Rebuild from a stored ``as_dict`` (persisted receipts)."""
        if not isinstance(raw, dict) or raw.get("id") is None:
            raise ValueError("stored receipt without an id")
        items: list[ReceiptItem] = []
        for line in raw.get("items") or []:
            try:
                items.append(ReceiptItem.from_dict(line))
            except (TypeError, ValueError):
                continue
        return cls(
            id=str(raw["id"]),
            display_id=raw.get("display_id"),
            date=_receipt_time(raw.get("date")),
            total=raw.get("total"),
            total_string=raw.get("total_string"),
            total_discount=raw.get("total_discount"),
            total_vat=raw.get("total_vat"),
            gross=raw.get("gross"),
            payment_source=raw.get("payment_source"),
            card_type=raw.get("card_type"),
            masked_pan=raw.get("masked_pan"),
            store=ReceiptStore.from_dict(raw.get("store")),
            items=tuple(items),
        )

    def as_dict(self) -> dict[str, Any]:
        """A plain dict for service responses."""
        return {
            "id": self.id,
            "display_id": self.display_id,
            "date": self.date.isoformat() if self.date else None,
            "total": self.total,
            "total_string": self.total_string,
            "total_discount": self.total_discount,
            "total_vat": self.total_vat,
            "gross": self.gross,
            "payment_source": self.payment_source,
            "card_type": self.card_type,
            "masked_pan": self.masked_pan,
            "store": self.store.as_dict() if self.store else None,
            "items": [item.as_dict() for item in self.items],
        }


def _as_str(value: Any) -> str | None:
    """A trimmed string, or None for empty/missing values."""
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _image_of(data: dict[str, Any]) -> str | None:
    """A product's picture in REMA's shape (``images[0].medium``), if it has one."""
    images = data.get("images") or []
    if images and isinstance(images[0], dict):
        return images[0].get("medium") or images[0].get("small") or None
    return None


@dataclass(slots=True)
class ShoppingListItem:
    """An item on a shopping list."""

    id: int
    name: str
    bought: bool
    amount: int
    product_id: int | None
    underline: str | None = None
    price: float | None = None
    max_quantity: int = 0
    price_over_max: float | None = None
    deposit: float = 0.0
    is_on_discount: bool = False
    image: str | None = None

    @classmethod
    def from_api(cls, data: dict[str, Any]) -> ShoppingListItem:
        """Create from an API item."""
        store_item = data.get("store_item") or {}
        pricing = store_item.get("pricing") or {}
        return cls(
            id=int(data["id"]),
            name=str(data.get("name") or store_item.get("name") or ""),
            bought=bool(data.get("bought")),
            amount=int(data.get("amount") or 1),
            product_id=data.get("store_item_id"),
            underline=store_item.get("underline"),
            price=_float(pricing.get("price")),
            max_quantity=int(pricing.get("max_quantity") or 0),
            price_over_max=_float(pricing.get("price_over_max")),
            deposit=_float(pricing.get("deposit")) or 0.0,
            is_on_discount=bool(pricing.get("is_on_discount")),
            image=_image_of(store_item),
        )

    @property
    def total_price(self) -> float | None:
        """Price for the whole amount, incl. max-quantity rules and deposit."""
        if self.price is None:
            return None
        amount = self.amount
        if self.max_quantity and amount > self.max_quantity and self.price_over_max:
            total = (
                self.max_quantity * self.price + (amount - self.max_quantity) * self.price_over_max
            )
        else:
            total = amount * self.price
        return round(total + self.deposit * amount, 2)


@dataclass(slots=True)
class ShoppingList:
    """A shopping list with its items."""

    id: int
    name: str
    items: list[ShoppingListItem] = field(default_factory=list)

    @property
    def unbought_total(self) -> float:
        """Estimated price of all items not yet bought."""
        return round(
            sum(item.total_price or 0.0 for item in self.items if not item.bought),
            2,
        )

    def held(self, item: dict[str, Any]) -> int:
        """How many of an item ({product_id|name}) are on the list, not bought."""
        product_id = item.get("product_id")
        name = str(item.get("name") or "").strip().lower()
        return sum(
            int(row.amount or 0)
            for row in self.items
            if not row.bought
            and (row.product_id == product_id if product_id else row.name.strip().lower() == name)
        )

    def find(self, *, product_id: int | None, name: str | None) -> ShoppingListItem | None:
        """Find an existing item the way REMA's own web code does."""
        wanted = name.strip().lower() if name else None
        for item in self.items:
            if product_id and item.product_id == product_id:
                return item
            if wanted and not product_id and item.name.strip().lower() == wanted:
                return item
        return None


@dataclass(slots=True)
class Product:
    """A product from the REMA 1000 catalogue."""

    id: int
    name: str
    underline: str | None
    department: str | None
    category: str | None
    price: float | None
    normal_price: float | None
    compare_unit: str | None
    compare_unit_price: float | None
    is_advertised: bool
    is_campaign: bool
    price_valid_to: str | None
    upcoming_price: float | None
    upcoming_from: str | None
    upcoming_is_advertised: bool
    is_organic: bool
    labels: list[str]
    image: str | None
    # How many a shop sells at the offer price in one order (None: no limit known).
    max_per_order: int | None = None

    @classmethod
    def from_api(cls, data: dict[str, Any], now: datetime | None = None) -> Product:
        """Create from a product search result."""
        now = now or datetime.now(UTC)
        active: list[dict[str, Any]] = []
        upcoming: list[dict[str, Any]] = []
        ended: list[tuple[datetime, dict[str, Any]]] = []
        latest_start: datetime | None = None  # of the prices that apply now
        for price in data.get("prices") or []:
            start = parse_time(price.get("starting_at"))
            end = parse_time(price.get("ending_at"))
            if start and start > now:
                upcoming.append(price)
            elif end is None or end >= now:
                active.append(price)
                if start and (latest_start is None or start > latest_start):
                    latest_start = start
            else:
                ended.append((end, price))
        # REMA's prices for a week end before the avis does (the avis runs to
        # saturday night), so a price that ended still applies until REMA's
        # new prices start (sunday 02:00 danish time), unless one replaced it.
        active += [
            price
            for end, price in ended
            if now < week_end(end) and (latest_start is None or latest_start < end)
        ]
        if not active and ended:
            # Sunday night, before the new week's prices start: the last ones.
            last = max(end for end, _ in ended)
            if now - last <= PRICE_GAP:
                active = [price for end, price in ended if last - end <= timedelta(hours=1)]

        def _price(entry: dict[str, Any]) -> float:
            return _float(entry.get("price")) or float("inf")

        if not data.get("prices") and isinstance(data.get("pricing"), dict):
            # Some endpoints (shopping lists, favourites) give one "pricing" block.
            pricing = data["pricing"]
            active = [
                {
                    "price": pricing.get("price"),
                    "is_advertised": pricing.get("is_advertised"),
                    "is_campaign": pricing.get("is_on_discount"),
                    "ending_at": pricing.get("price_changes_on"),
                }
            ]
            if pricing.get("normal_price") not in (None, pricing.get("price")):
                active.append({"price": pricing.get("normal_price")})

        best = min(active, key=_price) if active else None

        def plain(entry: dict[str, Any]) -> bool:
            return not entry.get("is_campaign") and not entry.get("is_advertised")

        regular = [p for p in active if plain(p)]
        if not regular:
            # During an offer REMA often has no normal price at the same time:
            # use the one that comes after the offer, else the one before it.
            after = [p for p in upcoming if plain(p)]
            before = [(end, p) for end, p in ended if plain(p)]
            if after:
                regular = [min(after, key=lambda p: parse_time(p.get("starting_at")) or now)]
            elif before:
                regular = [max(before, key=lambda item: item[0])[1]]
        normal = max(regular, key=_price) if regular else best
        next_price = min(upcoming, key=_price) if upcoming else None

        labels = [str(label.get("name")) for label in data.get("labels") or [] if label.get("name")]
        underline = data.get("underline")
        organic = (
            any("økolog" in label.lower() for label in labels)
            or (bool(underline) and "ØKOLOGISK" in str(underline).upper())
            or bool(re.search(r"(^|[^A-ZÆØÅ])ØKO", str(data.get("name") or "").upper()))
        )
        image = _image_of(data)

        return cls(
            id=int(data["id"]),
            name=str(data.get("name") or ""),
            underline=underline,
            department=_name_of(data.get("department")),
            category=_name_of(data.get("category")),
            price=_shelf_price(best.get("price")) if best else None,
            normal_price=_float(normal.get("price")) if normal else None,
            compare_unit=best.get("compare_unit") if best else None,
            compare_unit_price=_float(best.get("compare_unit_price")) if best else None,
            is_advertised=bool(best and best.get("is_advertised")),
            is_campaign=bool(best and best.get("is_campaign")),
            price_valid_to=best.get("ending_at") if best else None,
            upcoming_price=_float(next_price.get("price")) if next_price else None,
            upcoming_from=next_price.get("starting_at") if next_price else None,
            upcoming_is_advertised=bool(next_price and next_price.get("is_advertised")),
            is_organic=organic,
            labels=labels,
            image=image,
        )

    def as_dict(self) -> dict[str, Any]:
        """Return a JSON-friendly dict."""
        return asdict(self)


@dataclass(slots=True)
class Catalog:
    """A tilbudsavis (offer catalogue) from Tjek."""

    id: str
    label: str | None
    valid_from: datetime | None
    valid_to: datetime | None
    offer_count: int | None

    @classmethod
    def from_api(cls, data: dict[str, Any]) -> Catalog:
        """Create from a Tjek catalog."""
        return cls(
            id=str(data["id"]),
            label=data.get("label") or data.get("name"),
            valid_from=parse_time(data.get("run_from")),
            valid_to=parse_time(data.get("run_till")),
            offer_count=data.get("offer_count"),
        )

    def runs_within(self, other: Catalog) -> bool:
        """True if this avis runs inside another one's period."""
        return bool(
            self.valid_from
            and self.valid_to
            and other.valid_from
            and other.valid_to
            and other.valid_from <= self.valid_from
            and self.valid_to <= other.valid_to
        )


_NUTRITION_NAMES = {
    "fedt": "fat_g",
    "kulhydrat": "carbs_g",
    "kostfibre": "fiber_g",
    "protein": "protein_g",
    "salt": "salt_g",
}


def parse_nutrition(entries: Any) -> dict[str, float]:
    """REMA's nutrition table (per 100 g/ml): 'Energi' '932 KJ / 224 kcal', 'Fedt' '16', '< 0,5'."""
    out: dict[str, float] = {}
    for entry in entries or []:
        if not isinstance(entry, dict):
            continue
        name = str(entry.get("name") or "").strip().lower()
        value = str(entry.get("value") or "")
        if name == "energi":
            match = re.search(r"(\d+(?:[.,]\d+)?)\s*kcal", value, re.IGNORECASE)
            if match:
                out["kcal"] = float(match.group(1).replace(",", "."))
            continue
        key = _NUTRITION_NAMES.get(name)
        match = re.search(r"\d+(?:[.,]\d+)?", value)
        if key and match:
            # "< 0,5" is next to nothing.
            out[key] = 0.0 if "<" in value else float(match.group(0).replace(",", "."))
    return out if "kcal" in out else {}


def parse_declaration(entry: Any) -> str:
    """The ingredient text of one product out of REMA's answer: ``declaration`` is always a
    string, empty for what has none (fruit), else HTML with the allergens in bold and at the
    end what it may have traces of (seen 17 December 2026). ``warnings`` is an array that was
    empty in the answers seen, so it isn't read."""
    return declaration_text(entry.get("declaration")) if isinstance(entry, dict) else ""


# A week's avis runs about a week (sunday to saturday); a "Meget mere" avis runs
# for weeks, without offers of its own.
WEEK_AVIS_MAX_DAYS = 10


def is_offer_avis(catalog: Catalog) -> bool:
    """Does an avis have offers of its own, for days (not one that runs for weeks)?"""
    return (
        catalog.offer_count != 0
        and catalog.valid_from is not None
        and catalog.valid_to is not None
        and (catalog.valid_to - catalog.valid_from).days <= WEEK_AVIS_MAX_DAYS
    )


def is_week_avis(catalog: Catalog, catalogs: list[Catalog]) -> bool:
    """Can this avis be a week's avis (the current one, or next week's)?

    Not an insert (indstik) inside another avis's week, not an avis with no
    offers, and not one that runs for weeks ("Meget Mere REMA 1000", 4 to 25
    November, no offers): that one must never start next week's plan.
    """
    if catalog.offer_count == 0 or is_insert(catalog, catalogs):
        return False
    if catalog.valid_from is not None and catalog.valid_to is not None:
        return (catalog.valid_to - catalog.valid_from).days <= WEEK_AVIS_MAX_DAYS
    return True


_WEEK_LABEL = re.compile(r"\buge\s*(\d{1,2})", re.IGNORECASE)


def _other_week(one: Catalog, other: Catalog) -> bool:
    """Do the two aviser call themselves different weeks ("Uge 52" and "Uge 51B")?"""
    a, b = (_WEEK_LABEL.search(c.label or "") for c in (one, other))
    return bool(a and b and int(a[1]) != int(b[1]))


def merge_catalogs(catalogs: list[Catalog]) -> Catalog | None:
    """Several aviser read as one: their ids together ("a,b"), so a plan's offers can
    be read again later from all of them."""
    if len(catalogs) < 2:
        return catalogs[0] if catalogs else None
    starts = [c.valid_from for c in catalogs if c.valid_from]
    ends = [c.valid_to for c in catalogs if c.valid_to]
    return Catalog(
        id=",".join(c.id for c in catalogs),
        label=" + ".join(c.label for c in catalogs if c.label) or None,
        valid_from=min(starts, default=None),
        valid_to=max(ends, default=None),
        offer_count=sum(c.offer_count or 0 for c in catalogs),
    )


def is_insert(catalog: Catalog, catalogs: list[Catalog]) -> bool:
    """An insert (indstik): a smaller avis inside another avis's week.

    "Uge 42 Indstik" (thursday to saturday, 12 offers) runs inside "Uge 42",
    and its offers are in the week's avis too. It is out on wednesday, before
    it starts, so it must not be taken for next week's avis. A month-long avis
    without offers ("Meget mere sæson") holds no inserts. Around Christmas a week's
    own avis can run inside another's ("Uge 52", 20 to 23 December, in "Uge 51B"):
    that is no insert.
    """
    return any(
        other.id != catalog.id
        and not _other_week(catalog, other)
        and catalog.runs_within(other)
        and (other.offer_count or 0) > 0
        and (other.offer_count or 0) >= (catalog.offer_count or 0)
        and other.valid_from is not None
        and other.valid_to is not None
        and catalog.valid_from is not None
        and catalog.valid_to is not None
        and other.valid_to - other.valid_from > catalog.valid_to - catalog.valid_from
        for other in catalogs
    )


@dataclass(slots=True)
class Offer:
    """A single offer in a tilbudsavis."""

    id: str
    heading: str
    description: str | None
    price: float | None
    pre_price: float | None
    quantity: str | None
    valid_from: str | None
    valid_to: str | None
    # REMA's product ids for the offer (from Tjek); None when not looked up.
    product_ids: tuple[int, ...] | None = None
    # The names Tjek gives the offer's products ("REMA 1000 laksefilet 600g").
    product_names: tuple[str, ...] = ()
    # Tjek lists products without a REMA id (or none at all), so the ids are
    # not the whole offer: other products may still fit it by name.
    unlinked: bool = False
    # Tjek's names for those products ("Arla Skyr Airy Jordbær").
    unlinked_names: tuple[str, ...] = ()

    @classmethod
    def from_api(cls, data: dict[str, Any]) -> Offer:
        """Create from a Tjek offer."""
        pricing = data.get("pricing") or {}
        quantity = data.get("quantity") or {}
        size = quantity.get("size") or {}
        unit = (quantity.get("unit") or {}).get("symbol")
        unit = {"pcs": "stk."}.get(unit, unit) if unit else unit
        pieces = (quantity.get("pieces") or {}).get("from")
        parts: list[str] = []
        if pieces and pieces != 1:
            parts.append(f"{pieces} stk.")
        if size.get("from") and unit:
            parts.append(
                f"{size['from']:g} {unit}"
                if isinstance(size["from"], (int, float))
                else f"{size['from']} {unit}"
            )
        return cls(
            id=str(data.get("id")),
            heading=str(data.get("heading") or ""),
            description=data.get("description"),
            price=_float(pricing.get("price")),
            pre_price=_float(pricing.get("pre_price")),
            quantity=" / ".join(parts) or None,
            valid_from=data.get("run_from"),
            valid_to=data.get("run_till"),
        )

    def as_dict(self) -> dict[str, Any]:
        """Return a JSON-friendly dict."""
        return asdict(self)


# --------------------------------------------------------------------- client


def _jwt_claims(token: str) -> dict[str, Any]:
    """Decode the payload of a JWT without verifying it."""
    try:
        payload = token.split(".")[1]
        payload += "=" * (-len(payload) % 4)
        claims = json.loads(base64.urlsafe_b64decode(payload))
    except (IndexError, ValueError) as err:
        raise RemaApiError("Access token could not be read") from err
    if not isinstance(claims, dict):
        raise RemaApiError("Access token could not be read")
    return claims


def _pkce_pair() -> tuple[str, str]:
    """A PKCE (verifier, S256 challenge) pair, both base64url without padding."""
    verifier = base64.urlsafe_b64encode(secrets.token_bytes(64)).decode().rstrip("=")
    digest = hashlib.sha256(verifier.encode()).digest()
    challenge = base64.urlsafe_b64encode(digest).decode().rstrip("=")
    return verifier, challenge


def _rema_host(host: str | None) -> bool:
    """rema1000.dk or one of its sub-sites (login., shop., cphapp., api.digital.)."""
    host = (host or "").lower()
    return host == "rema1000.dk" or host.endswith(".rema1000.dk")


def _is_json(text: str) -> bool:
    try:
        json.loads(text)
    except ValueError:
        return False
    return True


# Where REMA's login service may say to go on (it was "redirect_uri" until December 2026).
_REDIRECT_KEYS = (
    "redirect_uri",
    "redirectUri",
    "redirect_url",
    "redirectUrl",
    "redirect",
    "redirectTo",
    "redirect_to",
    "returnUrl",
    "return_url",
    "location",
    "url",
    "next",
)
# Field names that mean the login wants one more step from a person (a code by e-mail or SMS).
_STEP_UP = re.compile(r"mfa|otp|two.?factor|2fa|verif|challenge|captcha", re.IGNORECASE)


def _login_redirect(data: Any, depth: int = 0) -> str | None:
    """The address the login answer says to continue at, wherever in the answer it is."""
    if not isinstance(data, dict) or depth > 2:
        return None
    for key in _REDIRECT_KEYS:
        value = data.get(key)
        if isinstance(value, str) and (value.startswith(("http://", "https://", "/"))):
            return value
    for value in data.values():
        if isinstance(value, dict) and (found := _login_redirect(value, depth + 1)):
            return found
    return None


def _field_names(data: Any, depth: int = 0) -> list[str]:
    """The answer's field names (never its values), for the log."""
    if not isinstance(data, dict) or depth > 2:
        return []
    names: list[str] = []
    for key, value in data.items():
        names.append(str(key))
        names += [f"{key}.{name}" for name in _field_names(value, depth + 1)]
    return names[:40]


def _json_or_error(text: str, what: str) -> Any:
    """The body as JSON; a page of HTML (maintenance, bot check) is an API error."""
    if not text.strip():
        return None
    try:
        return json.loads(text)
    except ValueError as err:
        raise RemaApiError(f"{what} did not return JSON: {text[:80]!r}") from err


def _retry_after(header: str | None, default: float) -> float:
    """Seconds to wait as the server asks (at most a minute), else the default."""
    try:
        return min(60.0, max(0.5, float(header or "")))
    except ValueError:
        return default


class RemaClient:
    """Talk to REMA 1000 on behalf of one account."""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        email: str,
        password: str,
        saved: dict[str, Any] | None = None,
        keep: Callable[[dict[str, Any]], None] | None = None,
        browser: Callable[[str, str, str], Awaitable[dict[str, str] | None]] | None = None,
        app_code: Callable[[str, str, str], Awaitable[str | None]] | None = None,
    ) -> None:
        """Initialize the client. The session must have its own cookie jar.

        ``saved``: the session kept from last time (site and cookies), so a restart
        needs no login. ``keep`` is told the session whenever it changes. ``browser``
        logs in with a real browser (Middagsro's login helper app) when REMA's login
        wants one: it gets e-mail, password and site, and gives the site's cookies.
        ``app_code`` signs in to the REMA app (digital receipts) the same way: it gets
        e-mail, password and the app's sign-in address, and gives the one-time code.
        """
        self._session = session
        self._email = email
        self._password = password
        self._saved = saved if isinstance(saved, dict) else None
        self._keep = keep
        self._browser = browser
        self._app_code = app_code
        self._kept: dict[str, Any] = {}
        self._site: str | None = None
        self._access_token: str | None = None
        self._expires_at: float = 0
        self._user_id: int | None = None
        self._lock = asyncio.Lock()
        # Scan Selv token (for digital receipts), separate from the webshop one.
        self._scan_token: str | None = None
        self._scan_refresh: str | None = None
        self._scan_expires_at: float = 0
        self._device_id = str(uuid.uuid4())  # the app sends a per-install X-App-DeviceId
        if self._saved:
            # The Scan Selv sign-in kept from last time: no new sign-in after a restart.
            self._scan_refresh = str(self._saved.get("scan_refresh") or "") or None
            self._device_id = str(self._saved.get("device_id") or "") or self._device_id
        self._tjek: tuple[str, str] | None = None
        self._tjek_lock = asyncio.Lock()
        self._tjek_failed_at: float | None = None
        self._favorites: tuple[float, list[Product]] | None = None
        self._nutrition: dict[int, dict[str, float]] = {}
        self._declarations: dict[int, str] = {}
        self._offer_products: dict[
            str, tuple[float, tuple[tuple[int, ...], tuple[str, ...], tuple[str, ...]]]
        ] = {}
        self._primary_list: tuple[float, int] | None = None
        self._refresh_failures = 0  # HTTP 500s in a row from the token refresh
        self.dealer_id = TJEK_DEALER_ID  # the shop's avis on Tjek

    @property
    def has_prices(self) -> bool:
        """Every product has a price (another shop than REMA 1000 has only its offers)."""
        return True

    @property
    def user_id(self) -> int | None:
        """Return the REMA user id of the logged-in account."""
        return self._user_id

    # ------------------------------------------------------------ auth

    async def async_login(self) -> int:
        """Log in. Returns the REMA user id.

        The session kept from last time first (no password needed), then e-mail and
        password, and when REMA's bot check stops that, the login helper's browser.
        """
        if await self._async_resume():
            assert self._user_id is not None
            return self._user_id
        last_error: RemaError | None = None
        for site in SITES:
            try:
                await self._async_login_via(site)
            except RemaAuthError:
                raise
            except RemaBotCheckError as err:
                last_error = err
                if self._browser:
                    await self._async_login_browser(site)
                    break
                continue
            except RemaError as err:
                _LOGGER.debug("Login via %s failed: %s", site, err)
                last_error = err
                continue
            break
        else:
            raise last_error or RemaApiError("Login failed")
        self._keep_session()
        assert self._user_id is not None
        return self._user_id

    async def _async_resume(self) -> bool:
        """Carry on with the session kept from last time, if it still works."""
        saved, self._saved = self._saved, None  # tried once; later logins start afresh
        site = str((saved or {}).get("site") or "")
        cookies = (saved or {}).get("cookies")
        if site not in SITES or not isinstance(cookies, dict) or not cookies.get("refresh_token"):
            return False
        self._session.cookie_jar.update_cookies(
            {str(k): str(v) for k, v in cookies.items()}, URL(site)
        )
        self._site = site
        try:
            try:
                await self._async_refresh()
            except RemaConnectionError as err:
                # Busy, or REMA's first 500: once more before logging in all over
                # (a login means the bot check and the login helper).
                _LOGGER.debug("Renewing the kept REMA 1000 session: %s; trying again", err)
                await asyncio.sleep(RESUME_RETRY_DELAY)
                await self._async_refresh()
        except RemaError as err:
            _LOGGER.debug("The kept REMA 1000 session is over: %s", err)
            self._site = None
            self._session.cookie_jar.clear()
            return False
        _LOGGER.debug("Carried on with the kept REMA 1000 session")
        return True

    async def _async_login_browser(self, site: str) -> None:
        """Log in with the login helper's browser; it gives the site's cookies."""
        assert self._browser is not None
        cookies = await self._browser(self._email, self._password, site)
        token = (cookies or {}).get("access_token")
        if not cookies or not token:
            raise RemaBotCheckError("The login helper could not log in to REMA 1000")
        self._session.cookie_jar.clear()
        self._session.cookie_jar.update_cookies(cookies, URL(site))
        self._site = site
        self._set_token(token)
        _LOGGER.debug("Logged in to REMA 1000 via the login helper (%s)", site)

    def _keep_session(self) -> None:
        """Tell the entry the session (site, cookies and the Scan Selv sign-in), when it changed."""
        if not self._keep or not self._site:
            return
        cookies = {
            name: unquote(morsel.value)
            for name, morsel in self._session.cookie_jar.filter_cookies(URL(self._site)).items()
            if morsel.value
        }
        if not cookies.get("refresh_token"):
            return
        kept: dict[str, Any] = {"site": self._site, "cookies": cookies}
        if self._scan_refresh:
            kept["scan_refresh"] = self._scan_refresh
            kept["device_id"] = self._device_id
        if kept == self._kept:
            return
        self._kept = kept
        self._keep(kept)

    async def _async_login_via(self, site: str) -> None:
        """Run the browser login flow against one of REMA's sites."""
        self._session.cookie_jar.clear()
        # 1. Let the site start the OAuth2/PKCE authorization.
        start = await self._async_fetch(
            "GET",
            f"{site}/konto/auth",
            params={"redirect_uri": "/konto"},
            headers={"Accept": "text/html"},
        )
        if start.host != LOGIN_HOST:
            raise RemaApiError(f"Login did not reach {LOGIN_HOST} (ended at {start.host})")

        # 2. Send the credentials, like login.rema1000.dk does.
        try:
            async with self._session.post(
                LOGIN_API_URL,
                json={"email": self._email, "password": self._password},
                headers={
                    **BASE_HEADERS,
                    "X-Language": "da",
                    "Origin": LOGIN_ORIGIN,
                    "Referer": str(start),
                },
                allow_redirects=False,
                timeout=REQUEST_TIMEOUT,
            ) as resp:
                text = await resp.text()
                status = resp.status
                location = resp.headers.get("Location", "")
                kind = resp.headers.get("Content-Type", "").split(";")[0]
                cookies = sorted(str(name) for name in (resp.cookies or {}))
                if status in (401, 422) or (status == 400 and _is_json(text)):
                    # The login service itself says no: wrong e-mail or password.
                    raise RemaAuthError("E-mail or password was rejected")
                waf = resp.headers.get("x-amzn-waf-action", "")
                if waf or (status == 202 and kind == "text/html"):
                    # A bot check (AWS WAF answers 202 with a page that needs a browser
                    # to run it). Asking again at once does not help.
                    _LOGGER.warning(
                        "REMA 1000's login was stopped by a bot check (HTTP %s%s)",
                        status,
                        f", {waf}" if waf else "",
                    )
                    raise RemaBotCheckError(
                        "REMA 1000's bot check stopped the login (a browser check)"
                    )
                if status in (301, 302, 303, 307, 308) and location:
                    data: Any = {"redirect_uri": str(URL(LOGIN_API_URL).join(URL(location)))}
                elif status >= 400:
                    # Bot protection, maintenance, a 403 or a 5xx: REMA is unhappy
                    # right now, which is no reason to ask for the password again.
                    raise RemaApiError(f"Login returned HTTP {status}", status)
                else:
                    data = (
                        _json_or_error(text, "login")
                        if _is_json(text) or not text.strip()
                        else None
                    )
        except (aiohttp.ClientError, TimeoutError) as err:
            raise RemaConnectionError(f"Could not reach REMA 1000: {err}") from err

        redirect = _login_redirect(data)
        if redirect:
            if redirect.startswith("/"):
                redirect = f"{LOGIN_ORIGIN}{redirect}"
            redirect = re.sub(r"^http://", "https://", redirect)
            # 3. Follow authorize -> site callback, which sets the token cookies.
            await self._async_fetch("GET", redirect, headers={"Accept": "text/html"})
        else:
            # REMA changed the answer. Say what it looked like (names only, never values),
            # then try the way a browser would: the login is now remembered, so asking the
            # site to log in again goes straight through authorize to the callback.
            fields = _field_names(data)
            _LOGGER.warning(
                "REMA 1000's login answered without an address to go on to "
                "(HTTP %s, %s, fields: %s, cookies: %s); trying the site's login again",
                status,
                kind or "no content type",
                ", ".join(fields) or "none",
                ", ".join(cookies) or "none",
            )
            if any(_STEP_UP.search(name) for name in fields):
                raise RemaApiError(
                    "REMA 1000 asks for an extra login step (a code) Middagsro cannot do yet"
                )
            if not self._cookie(site, "access_token"):
                await self._async_fetch(
                    "GET",
                    f"{site}/konto/auth",
                    params={"redirect_uri": "/konto"},
                    headers={"Accept": "text/html"},
                )
        token = self._cookie(site, "access_token")
        if not token:
            raise RemaApiError(f"No access token after login via {site}")
        self._site = site
        self._set_token(token)
        _LOGGER.debug("Logged in to REMA 1000 via %s as user %s", site, self._user_id)

    async def _async_fetch(
        self,
        method: str,
        url: str,
        *,
        params: dict[str, str] | None = None,
        headers: dict[str, str] | None = None,
    ) -> URL:
        """Request a page, following redirects to REMA's own sites; return where we ended up.

        Each hop is checked before it is followed: a login never goes to
        another site than rema1000.dk's, whatever a redirect says.
        """
        address = url
        for _hop in range(MAX_LOGIN_HOPS):
            target = URL(address)
            if target.scheme == "http" and _rema_host(target.host):
                target = target.with_scheme("https")
                address = str(target)
            if target.scheme != "https" or not _rema_host(target.host):
                raise RemaApiError(f"Login was sent to another site ({target.host})")
            try:
                async with self._session.request(
                    method,
                    address,
                    params=params,
                    headers=headers,
                    allow_redirects=False,
                    timeout=REQUEST_TIMEOUT,
                ) as resp:
                    await resp.read()
                    location = resp.headers.get("Location", "")
                    if resp.status in (301, 302, 303, 307, 308) and location:
                        address = str(URL(address).join(URL(location)))
                        method, params = "GET", None
                        continue
                    if resp.status >= 400:
                        raise RemaApiError(f"{address} returned HTTP {resp.status}", resp.status)
                    return resp.url
            except (aiohttp.ClientError, TimeoutError) as err:
                raise RemaConnectionError(f"Could not reach REMA 1000: {err}") from err
        raise RemaApiError("Login: too many redirects")

    def _cookie(self, site: str, name: str) -> str | None:
        """Read a cookie the site has set."""
        morsel = self._session.cookie_jar.filter_cookies(URL(site)).get(name)
        return unquote(morsel.value) if morsel and morsel.value else None

    def _set_token(self, token: str) -> None:
        """Store a new access token and read its claims."""
        claims = _jwt_claims(token)
        self._access_token = token
        self._expires_at = float(claims.get("exp") or time.time() + 3000)
        if claims.get("sub") is not None:
            self._user_id = int(claims["sub"])

    def _drop_stale_cookies(self, fresh: Any) -> None:
        """Forget older cookies with the same names as the ones just set.

        The login helper hands over the browser's cookies as names and values, so they
        are stored for the site alone. REMA sets the renewed refresh token for the
        whole rema1000.dk, so the old one stayed beside it and was the one sent and
        kept: the next renewal was refused, and Middagsro logged in again with the
        helper about every second hour.
        """
        new = {
            str(name): str(getattr(morsel, "value", morsel))
            for name, morsel in (fresh or {}).items()
            if getattr(morsel, "value", morsel)
        }
        if new:
            self._session.cookie_jar.clear(
                lambda morsel: morsel.key in new and morsel.value != new[morsel.key]
            )

    async def _async_refresh(self) -> None:
        """Renew the access token using the refresh token cookie."""
        if not self._site:
            raise RemaAuthError("Not logged in")
        try:
            async with self._session.post(
                f"{self._site}/api/auth/refresh",
                headers={**BASE_HEADERS, "Origin": self._site},
                timeout=REQUEST_TIMEOUT,
            ) as resp:
                if resp.status == 500:
                    # REMA answers a session that is over with 500. The first may
                    # be a busy server; a second in a row: log in again.
                    self._refresh_failures += 1
                    if self._refresh_failures >= 2:
                        self._refresh_failures = 0
                        raise RemaAuthError("Token refresh refused twice (HTTP 500)")
                    raise RemaConnectionError("Token refresh returned HTTP 500")
                if resp.status in RETRY_STATUSES or resp.status >= 500:
                    # REMA is busy: not a reason to log in again with the password.
                    raise RemaConnectionError(f"Token refresh returned HTTP {resp.status}")
                if resp.status >= 400:
                    raise RemaAuthError(f"Token refresh returned HTTP {resp.status}")
                self._refresh_failures = 0
                self._drop_stale_cookies(resp.cookies)
                data = _json_or_error(await resp.text(), "token refresh")
        except (aiohttp.ClientError, TimeoutError) as err:
            raise RemaConnectionError(f"Could not reach REMA 1000: {err}") from err
        token = None
        if isinstance(data, dict):
            token = (data.get("tokens") or {}).get("access_token")
        token = token or self._cookie(self._site, "access_token")
        if not token:
            raise RemaAuthError("Token refresh gave no access token")
        self._set_token(token)
        self._keep_session()

    async def _async_ensure_token(self, stale: str | None = None) -> None:
        """Make sure we hold a valid access token.

        ``stale``: a token REMA just rejected. If another request already renewed
        it meanwhile, the new one is used; otherwise it is renewed once.
        """
        async with self._lock:
            if stale is not None and self._access_token != stale:
                return  # renewed by another request already
            if (
                stale is None
                and self._access_token
                and self._expires_at - time.time() > TOKEN_REFRESH_MARGIN
            ):
                return
            if self._access_token:
                try:
                    await self._async_refresh()
                except RemaConnectionError:
                    raise
                except RemaError as err:
                    _LOGGER.debug("Token refresh failed, logging in again: %s", err)
                else:
                    return
            await self.async_login()

    # ------------------------------------------------------------ requests

    async def _async_request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        payload: Any = None,
        retry: bool = True,
    ) -> Any:
        """Call api.digital.rema1000.dk with the access token.

        A rejected token is renewed once. A busy server (429, 502-504) is tried
        again after a moment, twice, when the request can safely be repeated.
        """
        await self._async_ensure_token()
        token = self._access_token
        headers = {
            **BASE_HEADERS,
            "Authorization": f"Bearer {token}",
            "Origin": self._site or SITES[0],
        }
        attempt = 0
        while True:
            delay = 0.0
            try:
                async with self._session.request(
                    method,
                    f"{API_BASE}{path}",
                    params=params,
                    json=payload,
                    headers=headers,
                    timeout=REQUEST_TIMEOUT,
                ) as resp:
                    if resp.status == 401 and retry:
                        await self._async_ensure_token(stale=token)
                        return await self._async_request(
                            method, path, params=params, payload=payload, retry=False
                        )
                    if resp.status == 401:
                        # Just renewed and still refused: REMA's side, try later.
                        raise RemaApiError("Access token rejected after renewal", 401)
                    if (
                        resp.status in RETRY_STATUSES
                        and attempt < len(RETRY_DELAYS)
                        and (method == "GET" or path == "/v3/batch")  # both only read
                    ):
                        delay = _retry_after(resp.headers.get("Retry-After"), RETRY_DELAYS[attempt])
                        attempt += 1
                        _LOGGER.debug(
                            "%s %s: HTTP %s, trying again in %ss", method, path, resp.status, delay
                        )
                    elif resp.status >= 400:
                        body = (await resp.text())[:300]
                        raise RemaApiError(
                            f"{method} {path} returned HTTP {resp.status}: {body}", resp.status
                        )
                    else:
                        if resp.status == 204:
                            return None
                        return _json_or_error(await resp.text(), f"{method} {path}")
            except (aiohttp.ClientError, TimeoutError) as err:
                raise RemaConnectionError(f"Could not reach REMA 1000: {err}") from err
            await asyncio.sleep(delay)

    # ------------------------------------------------------------ receipts

    def _app_headers(self) -> dict[str, str]:
        """The headers the Scan Selv app puts on every backend request."""
        return {
            "X-App-Platform": "Android",
            "X-App-Version": "1.8.15",
            "X-App-Language": "da",
            "X-App-DeviceId": self._device_id,
            "User-Agent": "okhttp/4.12.0",
        }

    async def _async_ensure_scan_token(self) -> None:
        """Make sure a valid Scan Selv access token is held (renew or sign in)."""
        async with self._lock:
            if self._scan_token and self._scan_expires_at - time.time() > TOKEN_REFRESH_MARGIN:
                return
            if self._scan_refresh:
                try:
                    await self._async_scan_renew()
                except RemaConnectionError:
                    raise
                except RemaError as err:
                    _LOGGER.debug("Scan token renew failed, signing in again: %s", err)
                else:
                    return
            await self._async_scan_login()

    async def _async_scan_login(self) -> None:
        """Run the Scan Selv OAuth2/PKCE sign-in and store its tokens."""
        verifier, challenge = _pkce_pair()
        authorize = str(
            URL(AUTHORIZE_URL).with_query(
                {
                    "client_id": SCAN_CLIENT_ID,
                    "response_type": "code",
                    "code_challenge_method": "S256",
                    "code_challenge": challenge,
                    "redirect_uri": SCAN_REDIRECT_URI,
                    "screen": "login",
                    "lang": "da",
                }
            )
        )
        try:
            code = await self._async_scan_authorize(authorize)
        except RemaBotCheckError:
            if not self._app_code:
                raise
            # REMA wants a browser: the login helper signs in to the app instead.
            found = await self._app_code(self._email, self._password, authorize)
            if not found:
                raise
            code = found
            _LOGGER.debug("Signed in to the REMA app via the login helper")
        data = await self._async_scan_token_request(
            TOKEN_NEW_URL,
            {"codeVerifier": verifier, "code": code, "redirectUri": SCAN_REDIRECT_URI},
            "token exchange",
        )
        self._set_scan_token(data)

    async def _async_scan_authorize(self, url: str) -> str:
        """Follow the authorize flow (signing in once) and return the auth code."""
        logged_in = False
        current = url
        for _ in range(20):
            try:
                async with self._session.get(
                    current,
                    allow_redirects=False,
                    headers={**BASE_HEADERS, "Accept": "text/html"},
                    timeout=REQUEST_TIMEOUT,
                ) as resp:
                    await resp.read()
                    status, location, final = resp.status, resp.headers.get("Location"), resp.url
            except (aiohttp.ClientError, TimeoutError) as err:
                raise RemaConnectionError(f"Could not reach REMA 1000: {err}") from err
            if status in (301, 302, 303, 307, 308) and location:
                if location.startswith(SCAN_REDIRECT_URI):
                    code = URL(location).query.get("code")
                    if not code:
                        raise RemaApiError("Scan sign-in callback had no code")
                    return code
                current = str(final.join(URL(location)))
                continue
            if status < 400:
                # A page, not a redirect: the login form. Submit credentials once.
                if not logged_in and final.host == LOGIN_HOST:
                    current = await self._async_scan_credentials(str(final))
                    logged_in = True
                    continue
                raise RemaApiError(f"Scan sign-in stopped at {final.host} (HTTP {status})")
            raise RemaApiError(f"Scan sign-in returned HTTP {status}", status)
        raise RemaApiError("Scan sign-in: too many redirects")

    async def _async_scan_credentials(self, referer: str) -> str:
        """POST the account's e-mail/password; return the continuation URL."""
        try:
            async with self._session.post(
                LOGIN_API_URL,
                json={"email": self._email, "password": self._password},
                headers={
                    **BASE_HEADERS,
                    "X-Language": "da",
                    "Origin": LOGIN_ORIGIN,
                    "Referer": referer,
                },
                timeout=REQUEST_TIMEOUT,
            ) as resp:
                text = await resp.text()
                if resp.status in (401, 422) or (resp.status == 400 and _is_json(text)):
                    raise RemaAuthError("E-mail or password was rejected")
                kind = resp.headers.get("Content-Type", "").split(";")[0]
                if resp.headers.get("x-amzn-waf-action") or (
                    resp.status == 202 and (kind == "text/html" or not _is_json(text))
                ):
                    # The same bot check as the site's login: a browser is needed.
                    raise RemaBotCheckError(
                        "REMA 1000's bot check stopped the app sign-in (a browser check)"
                    )
                if resp.status >= 400:
                    raise RemaApiError(f"Login returned HTTP {resp.status}", resp.status)
                data = _json_or_error(text, "login")
        except (aiohttp.ClientError, TimeoutError) as err:
            raise RemaConnectionError(f"Could not reach REMA 1000: {err}") from err
        redirect = _login_redirect(data)
        if not redirect:
            # The login is remembered now: asking for the same page again goes on from there.
            return referer
        if redirect.startswith("/"):
            redirect = f"{LOGIN_ORIGIN}{redirect}"
        return re.sub(r"^http://", "https://", redirect)

    async def _async_scan_renew(self) -> None:
        """Renew the Scan Selv token with the refresh token."""
        if not self._scan_refresh:
            raise RemaAuthError("No Scan Selv refresh token")
        data = await self._async_scan_token_request(
            TOKEN_RENEW_URL, {"refreshToken": self._scan_refresh}, "token renew"
        )
        self._set_scan_token(data)

    async def _async_scan_token_request(self, url: str, body: dict[str, Any], what: str) -> Any:
        """POST a Scan Selv token request (new or renew) and return the JSON."""
        try:
            async with self._session.post(
                url,
                json=body,
                headers={**self._app_headers(), "Tokenless": "Yes", "Accept": "application/json"},
                timeout=REQUEST_TIMEOUT,
            ) as resp:
                text = await resp.text()
                if resp.status in (401, 403):
                    raise RemaAuthError(f"Scan {what} was rejected (HTTP {resp.status})")
                if resp.status >= 400:
                    raise RemaApiError(f"Scan {what} returned HTTP {resp.status}: {text[:200]}")
                return _json_or_error(text, f"scan {what}")
        except (aiohttp.ClientError, TimeoutError) as err:
            raise RemaConnectionError(f"Could not reach REMA 1000: {err}") from err

    def _set_scan_token(self, data: Any) -> None:
        """Store the Scan Selv tokens from a TokenData response."""
        if not isinstance(data, dict):
            raise RemaApiError("Scan token response could not be read")
        access = _first(data, "accessToken", "access_token", "token")
        if not access:
            raise RemaApiError("Scan token response had no access token")
        self._scan_token = str(access)
        refresh = _first(data, "refreshToken", "refresh_token")
        for inner in ("tokens", "data", "token"):
            if not refresh and isinstance(data.get(inner), dict):
                refresh = _first(data[inner], "refreshToken", "refresh_token")
        if not refresh:
            # Names only, never values: what to look for when it cannot be renewed.
            _LOGGER.debug(
                "The REMA app's token answer has no refresh token (fields: %s)",
                ", ".join(sorted(map(str, data))),
            )
        if refresh:
            self._scan_refresh = str(refresh)
        expires_in = _first(data, "expiresIn", "expires_in", "accessTokenExpiresIn")
        if expires_in is not None:
            self._scan_expires_at = time.time() + int(expires_in)
        else:
            try:
                self._scan_expires_at = float(_jwt_claims(self._scan_token).get("exp") or 0)
            except RemaApiError:
                self._scan_expires_at = time.time() + 3000
        self._keep_session()  # a new refresh token: kept for the next start

    async def async_get_receipts(
        self, *, since: datetime | None = None, limit: int | None = None
    ) -> list[Receipt]:
        """The account's digital receipts (kvitteringer), newest first.

        Signs in to the Scan Selv backend (its own token) and reads
        ``user/receipts``. ``since`` limits how far back; ``limit`` keeps only
        the newest few.
        """
        await self._async_ensure_scan_token()
        return await self._async_fetch_receipts(since, limit, retry=True)

    async def _async_fetch_receipts(
        self, since: datetime | None, limit: int | None, *, retry: bool
    ) -> list[Receipt]:
        """GET the receipts with the Scan Selv token; renew once on a 401."""
        # The backend requires the ``since`` filter (ISO-8601 with ms, as the
        # app sends it); default to far back for "all receipts".
        start = since or RECEIPTS_SINCE_DEFAULT
        params = {"since": start.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.000Z")}
        headers = {
            **self._app_headers(),
            "Accept": "application/json",
            "Authorization": f"Bearer {self._scan_token}",
        }
        try:
            async with self._session.get(
                RECEIPTS_URL, params=params, headers=headers, timeout=REQUEST_TIMEOUT
            ) as resp:
                text = await resp.text()
                if resp.status == 401 and retry:
                    self._scan_expires_at = 0  # force a renew / re-sign-in
                    await self._async_ensure_scan_token()
                    return await self._async_fetch_receipts(since, limit, retry=False)
                if resp.status >= 400:
                    raise RemaApiError(f"Receipts returned HTTP {resp.status}: {text[:200]}")
                data = _json_or_error(text, "receipts") if text.strip() else []
        except (aiohttp.ClientError, TimeoutError) as err:
            raise RemaConnectionError(f"Could not reach REMA 1000: {err}") from err
        raw_list: Any = (
            _first(data, "data", "receipts", "items") if isinstance(data, dict) else data
        )
        receipts: list[Receipt] = []
        for entry in raw_list if isinstance(raw_list, list) else []:
            try:
                receipts.append(Receipt.from_api(entry))
            except (TypeError, ValueError) as err:
                _LOGGER.debug("Skipping a receipt that could not be read: %s", err)
        receipts.sort(key=lambda r: r.date or datetime.min.replace(tzinfo=UTC), reverse=True)
        return receipts[:limit] if limit else receipts

    # ------------------------------------------------------------ shopping lists

    async def async_get_lists(self) -> list[dict[str, Any]]:
        """Return the account's shopping lists (raw)."""
        await self._async_ensure_token()
        data = await self._async_request(
            "GET",
            f"/v3/users/{self._user_id}/shopping-lists",
            params={
                "per_page": 100,
                "include": "users,items_count",
                "sort": "-latest_activity_at",
            },
        )
        return list((data or {}).get("data") or [])

    async def async_get_primary_list_id(self, force: bool = False) -> int:
        """The id of the primary shopping list (the one in the app), remembered a while."""
        if (
            not force
            and self._primary_list
            and time.monotonic() - self._primary_list[0] < PRIMARY_LIST_TTL
        ):
            return self._primary_list[1]
        lists = [entry for entry in await self.async_get_lists() if isinstance(entry, dict)]
        if not lists:
            raise RemaNoListError("The account has no shopping lists")
        chosen = next((entry for entry in lists if entry.get("is_primary")), lists[0])
        try:
            list_id = int(chosen["id"])
        except (KeyError, TypeError, ValueError) as err:
            raise RemaApiError("The shopping lists have no id") from err
        self._primary_list = (time.monotonic(), list_id)
        return list_id

    async def async_get_list(self, list_id: int) -> ShoppingList:
        """Return a shopping list with items."""
        data = await self._async_request(
            "GET", f"/v2/shoppinglists/{list_id}", params={"with": "users,items"}
        )
        if not isinstance(data, dict) or "id" not in data:
            raise RemaApiError(f"Shopping list {list_id} came back without data")
        return ShoppingList(
            id=int(data["id"]),
            name=str(data.get("name") or ""),
            items=[
                ShoppingListItem.from_api(item)
                for item in data.get("items") or []
                if isinstance(item, dict)
            ],
        )

    async def async_get_primary_list(self) -> ShoppingList:
        """Return the primary shopping list with items.

        If the remembered list is gone (deleted, or another made primary in the
        app), the lists are read again.
        """
        try:
            try:
                return await self.async_get_list(await self.async_get_primary_list_id())
            except RemaApiError as err:
                if err.status not in (403, 404) or self._primary_list is None:
                    raise
                return await self.async_get_list(await self.async_get_primary_list_id(force=True))
        except RemaNoListError:
            # A new account has no list until one is made in the app: an empty list,
            # so the rest of Middagsro works (and the list is looked for again later).
            self._primary_list = None
            return ShoppingList(id=NO_LIST, name="", items=[])

    async def async_create_item(
        self,
        list_id: int,
        *,
        amount: int = 1,
        product_id: int | None = None,
        name: str | None = None,
    ) -> dict[str, Any]:
        """Add a product (by id) or a free-text item to a list."""
        if list_id == NO_LIST:
            raise RemaNoListError(NO_LIST_MESSAGE)
        payload: dict[str, Any] = {"amount": amount, "store_id": STORE_ID}
        if product_id:
            payload["store_item_id"] = product_id
        elif name:
            payload["name"] = name
        else:
            raise ValueError("product_id or name is required")
        result: dict[str, Any] = await self._async_request(
            "POST", f"/v2/shoppinglists/{list_id}/items", payload=payload
        )
        return result

    async def async_update_item(self, list_id: int, item_id: int, **changes: Any) -> dict[str, Any]:
        """Change amount, bought state or name of an item."""
        result: dict[str, Any] = await self._async_request(
            "PATCH", f"/v2/shoppinglists/{list_id}/items/{item_id}", payload=changes
        )
        return result

    async def async_delete_items(self, list_id: int, item_ids: list[int]) -> None:
        """Delete items from a list (one request, like the webshop)."""
        if not item_ids:
            return
        await self._async_request(
            "PATCH",
            f"/v2/shoppinglists/{list_id}",
            payload={"items": [{"id": item_id, "delete": True} for item_id in item_ids]},
        )

    async def async_add_to_list(
        self,
        shopping_list: ShoppingList,
        *,
        amount: int = 1,
        product_id: int | None = None,
        name: str | None = None,
    ) -> None:
        """Add to a list, merging with an existing line like REMA's app does.

        A line that was already bought starts over at the new amount instead of
        adding to what was bought last time, and is always set back to unbought.
        """
        existing = shopping_list.find(product_id=product_id, name=name)
        before = existing.amount if existing and not existing.bought else 0
        target = amount if existing is None or existing.bought else existing.amount + amount
        try:
            if existing is None:
                await self.async_create_item(
                    shopping_list.id, amount=amount, product_id=product_id, name=name
                )
                return
            await self.async_update_item(shopping_list.id, existing.id, amount=target, bought=False)
        except (RemaConnectionError, RemaApiError) as err:
            # Lost on the way, or the proxy in front of REMA said 5xx: REMA may have done
            # it. Look before anyone tries again, so a second send never puts it on twice.
            if isinstance(err, RemaApiError) and (err.status or 0) < 500:
                raise
            if not await self._async_written(shopping_list.id, product_id, name, target, before):
                raise
        if existing is not None:
            existing.amount = target
            existing.bought = False

    async def _async_written(
        self, list_id: int, product_id: int | None, name: str | None, target: int, before: int
    ) -> bool:
        """After a write that timed out: is the line on the list at the wanted amount?

        Read a few times, a moment apart (REMA's list can lag). ``before``: the
        line's amount before the write, so an unchanged line is not taken for it.
        """
        for attempt in range(WRITE_CHECKS):
            if attempt:
                await asyncio.sleep(WRITE_CHECK_DELAY)
            try:
                current = await self.async_get_list(list_id)
            except RemaError:
                continue
            line = current.find(product_id=product_id, name=name)
            if line is not None and not line.bought and line.amount == target != before:
                return True
        return False

    # ------------------------------------------------------------ products

    # ------------------------------------------------------------------ recipes

    async def async_get_recipes(
        self,
        *,
        tag: str | None = None,
        page: int = 1,
        per_page: int = 20,
        sort: str = "-popularity",
        query: str | None = None,
    ) -> dict[str, Any]:
        """A page of REMA 1000's own recipes (raw entities and pagination), or a search."""
        if query:
            data = await self._async_request(
                "GET",
                "/search/recipes",
                params={"query": query, "page": page, "per_page": per_page},
            )
            return data if isinstance(data, dict) else {}
        params: dict[str, Any] = {
            "filter[type]": "recipe",
            "per_page": per_page,
            "page": page,
            "sort": sort,
        }
        if tag:
            params["filter[tags.sys.id]"] = tag
        data = await self._async_request("GET", "/rema1000dk/entities", params=params)
        return data if isinstance(data, dict) else {}

    async def async_get_recipe(self, slug: str) -> dict[str, Any] | None:
        """One of REMA 1000's recipes by its slug (raw entity), or None."""
        data = await self._async_request(
            "GET", "/rema1000dk/entities", params={"filter[type]": "recipe", "filter[slug]": slug}
        )
        items = (data or {}).get("data") if isinstance(data, dict) else None
        return (
            items[0] if isinstance(items, list) and items and isinstance(items[0], dict) else None
        )

    async def async_search_products(
        self, query: str, limit: int = 24, at: datetime | None = None
    ) -> list[Product]:
        """Search the REMA 1000 catalogue, priced as of now or a later time."""
        return (await self.async_search_products_at(query, limit, [at or datetime.now(UTC)]))[0]

    async def async_search_products_at(
        self, query: str, limit: int, times: list[datetime]
    ) -> list[list[Product]]:
        """Search once and price the results at each of several times."""
        data = await self._async_request(
            "GET",
            "/search/products",
            params={"per_page": max(1, min(limit, 100)), "page": 1, "query": query},
        )
        priced: list[list[Product]] = [[] for _ in times]
        for entry in (data or {}).get("data") or []:
            try:
                versions = [Product.from_api(entry, moment) for moment in times]
            except (KeyError, TypeError, ValueError) as err:
                _LOGGER.debug("Skipping product that could not be read: %s", err)
                continue
            for products, product in zip(priced, versions, strict=True):
                products.append(product)
        return priced

    async def async_get_favorites(self, force: bool = False) -> list[Product]:
        """The account's favourite products (the hearts in the app), with prices.

        Cached for 15 minutes; the list can be a few hundred products long.
        """
        if not force and self._favorites and time.monotonic() - self._favorites[0] < 900:
            return self._favorites[1]
        await self._async_ensure_token()
        now = datetime.now(UTC)
        products: list[Product] = []
        seen: set[int] = set()
        page = 1
        while page <= 40:
            data = await self._async_request(
                "GET",
                f"/v3/users/{self._user_id}/favorites",
                params={"include": "product", "page": page, "per_page": 100},
            )
            entries = list((data or {}).get("data") or [])
            for entry in entries:
                raw = entry.get("product") if isinstance(entry, dict) else None
                if isinstance(raw, dict) and isinstance(raw.get("data"), dict):
                    raw = raw["data"]  # some APIs wrap includes in {"data": ...}
                if not isinstance(raw, dict):
                    raw = entry if isinstance(entry, dict) and entry.get("name") else None
                if not raw or not raw.get("id") or not raw.get("name"):
                    continue
                try:
                    product = Product.from_api(raw, now)
                except (KeyError, TypeError, ValueError) as err:
                    _LOGGER.debug("Skipping favourite that could not be read: %s", err)
                    continue
                if product.id not in seen:
                    seen.add(product.id)
                    products.append(product)
            pagination = ((data or {}).get("meta") or {}).get("pagination") or {}
            last_page = pagination.get("last_page") or page
            if not entries or page >= last_page:
                break
            page += 1
        self._favorites = (time.monotonic(), products)
        return products

    # ------------------------------------------------------------ offers (Tjek)

    async def _async_tjek_config(self) -> tuple[str, str]:
        """Read the public Tjek API key from the webshop's runtime config.

        One request at a time, and after a failure not again for a few minutes
        (so a burst of offer lookups doesn't download the front page eight times).
        """
        async with self._tjek_lock:
            if self._tjek:
                return self._tjek
            failed = self._tjek_failed_at
            if failed is not None and time.monotonic() - failed < TJEK_CONFIG_RETRY:
                raise RemaApiError("The offer (Tjek) API key could not be read a moment ago")
            try:
                self._tjek = await self._async_read_tjek_config()
            except RemaError:
                self._tjek_failed_at = time.monotonic()
                raise
            self._tjek_failed_at = None
            return self._tjek

    async def _async_read_tjek_config(self) -> tuple[str, str]:
        html = ""
        for site in SITES:
            try:
                async with self._session.get(
                    f"{site}/", headers={"Accept": "text/html"}, timeout=REQUEST_TIMEOUT
                ) as resp:
                    if resp.status < 400:
                        html = await resp.text()
            except (aiohttp.ClientError, TimeoutError) as err:
                _LOGGER.debug("Could not load %s for Tjek config: %s", site, err)
                continue
            if "tjek" in html:
                break
        block = re.search(r"tjek:\{([^}]*)\}", html)
        key = re.search(r'api_key:"([^"]+)"', block.group(1)) if block else None
        if not key:
            raise RemaApiError("Could not find the offer (Tjek) API key on rema1000.dk")
        base = re.search(r'api_base_url:"([^"]+)"', block.group(1)) if block else None
        return (base.group(1) if base else TJEK_DEFAULT_BASE, key.group(1))

    async def _async_tjek(
        self, path: str, params: dict[str, Any], payload: dict[str, Any] | None = None
    ) -> Any:
        """Call the Tjek API (GET, or POST with a payload)."""
        base, key = await self._async_tjek_config()
        attempt = 0
        while True:
            delay = 0.0
            try:
                async with self._session.request(
                    "GET" if payload is None else "POST",
                    f"{base}{path}",
                    params={**params, "api_key": key},
                    json=payload,
                    headers={"Accept": "application/json", "X-Api-Key": key},
                    timeout=REQUEST_TIMEOUT,
                ) as resp:
                    if resp.status in (401, 403):
                        self._tjek = None  # key may have rotated, read it again next time
                    if resp.status in RETRY_STATUSES and attempt < len(RETRY_DELAYS):
                        delay = _retry_after(resp.headers.get("Retry-After"), RETRY_DELAYS[attempt])
                        attempt += 1
                    elif resp.status >= 400:
                        body = (await resp.text())[:300]
                        raise RemaApiError(
                            f"Tjek {path} returned HTTP {resp.status}: {body}", resp.status
                        )
                    else:
                        return _json_or_error(await resp.text(), f"Tjek {path}")
            except (aiohttp.ClientError, TimeoutError) as err:
                raise RemaConnectionError(f"Could not reach Tjek: {err}") from err
            await asyncio.sleep(delay)

    async def async_get_catalogs(self) -> list[Catalog]:
        """Return the shop's (REMA 1000's) current and upcoming tilbudsaviser."""
        data = await self._async_tjek(
            "/v2/catalogs", {"dealer_ids": self.dealer_id, "limit": 24, "offset": 0}
        )
        catalogs: list[Catalog] = []
        for entry in data or []:
            try:
                catalogs.append(Catalog.from_api(entry))
            except (KeyError, TypeError) as err:
                _LOGGER.debug("Skipping catalog that could not be read: %s", err)
        return catalogs

    async def async_get_offer_products(self, offers: list[Offer]) -> list[Offer]:
        """The offers with the REMA products each one is for (``product_ids``).

        Tjek knows which of REMA's products an offer covers (the webshop shows
        them when an offer is opened). An offer that can't be looked up keeps
        ``product_ids=None``. Products Tjek lists without a REMA id (a brand
        REMA's webshop doesn't link, e.g. *Arla Skyr Airy*) make the offer
        ``unlinked``: the ids are then not all of it. ``product_names`` are
        Tjek's names for the products, also those REMA's webshop doesn't sell
        (a *partivare*, only in the shops).
        """
        semaphore = asyncio.Semaphore(6)
        now = time.monotonic()
        failed: list[str] = []

        def cached(offer_id: str) -> bool:
            entry = self._offer_products.get(offer_id)
            return entry is not None and now - entry[0] < OFFER_PRODUCTS_TTL

        async def lookup(offer: Offer) -> None:
            if cached(offer.id):
                return
            async with semaphore:
                try:
                    data = await self._async_tjek(
                        "/v4/rpc/get_offer_products", {}, {"id": offer.id}
                    )
                except RemaError as err:
                    failed.append(str(err))
                    return
            if not isinstance(data, dict):
                failed.append(f"offer {offer.id}: no data")
                return
            entries = [
                entry
                for entry in (data or {}).get("offer_products") or []
                if isinstance(entry, dict)
            ]
            ids = [
                int(entry["external_id"])
                for entry in entries
                if str(entry.get("external_id") or "").isdigit()
            ]
            names = [str(entry.get("name") or "").strip() for entry in entries]
            unlinked = [
                name
                for entry, name in zip(entries, names, strict=True)
                if not str(entry.get("external_id") or "").isdigit()
            ]
            self._offer_products[offer.id] = (
                now,
                (
                    tuple(dict.fromkeys(ids)),
                    tuple(dict.fromkeys(n for n in names if n)),
                    # None listed at all: unlinked too, with no names to go by.
                    tuple(unlinked) if entries else ("",),
                ),
            )

        await asyncio.gather(*(lookup(offer) for offer in offers))
        if failed:
            _LOGGER.warning(
                "%d of %d offer lookups at Tjek failed (last: %s); some offers won't be "
                "matched to REMA's products",
                len(failed),
                len(offers),
                failed[-1],
            )
        if len(self._offer_products) > 5000:  # a year of aviser: forget the oldest
            for key in sorted(self._offer_products, key=lambda k: self._offer_products[k][0])[
                :2500
            ]:
                del self._offer_products[key]
        found: list[Offer] = []
        for offer in offers:
            if offer.id not in self._offer_products:
                found.append(offer)
                continue
            ids, names, unlinked = self._offer_products[offer.id][1]
            found.append(
                replace(
                    offer,
                    product_ids=ids,
                    product_names=names,
                    unlinked=bool(unlinked),
                    unlinked_names=tuple(n for n in unlinked if n),
                )
            )
        return found

    async def async_get_products(
        self, product_ids: list[int], at: datetime | None = None
    ) -> list[Product]:
        """REMA products by id, priced as of now or a later time."""
        moment = at or datetime.now(UTC)
        products: list[Product] = []
        for start in range(0, len(product_ids), 20):
            chunk = product_ids[start : start + 20]
            data = await self._async_request(
                "POST",
                "/v3/batch",
                payload={
                    "requests": [
                        {"uri": f"/api/v3/products/{pid}", "method": "GET"} for pid in chunk
                    ]
                },
            )
            for answer in data or []:
                body = answer.get("body") if isinstance(answer, dict) else None
                entry = body.get("data") if isinstance(body, dict) else None
                if not isinstance(entry, dict) or answer.get("status") != 200:
                    continue
                try:
                    products.append(Product.from_api(entry, moment))
                except (KeyError, TypeError, ValueError) as err:
                    _LOGGER.debug("Skipping product that could not be read: %s", err)
        return products

    async def async_get_nutrition(self, product_ids: list[int]) -> dict[int, dict[str, float]]:
        """REMA's nutrition per 100 g/ml for products (as the app shows it), cached.

        Products without nutrition (fruit and vegetables, free text) are left out.
        """
        cache = self._nutrition
        semaphore = asyncio.Semaphore(6)

        async def lookup(pid: int) -> None:
            async with semaphore:
                try:
                    data = await self._async_request(
                        "GET", f"/v3/products/{pid}", params={"include": "nutrition_info"}
                    )
                except RemaError as err:
                    _LOGGER.debug("Nutrition of %s not found: %s", pid, err)
                    return
            entry = (data or {}).get("data") if isinstance(data, dict) else None
            cache[pid] = parse_nutrition((entry or {}).get("nutrition_info"))

        await asyncio.gather(
            *(lookup(pid) for pid in dict.fromkeys(product_ids) if pid not in cache)
        )
        if len(cache) > 3000:
            for pid in list(cache)[:1500]:  # the oldest looked up
                del cache[pid]
        return {pid: cache[pid] for pid in product_ids if cache.get(pid)}

    async def async_get_declarations(self, product_ids: list[int]) -> dict[int, str]:
        """The ingredient texts of products as REMA writes them, cached: empty for what has
        none. One that couldn't be asked about is left out."""
        cache = self._declarations
        semaphore = asyncio.Semaphore(6)

        async def lookup(pid: int) -> None:
            async with semaphore:
                try:
                    data = await self._async_request(
                        "GET",
                        f"/v3/products/{pid}",
                        params={"include": "declaration,nutrition_info,warnings"},
                    )
                except RemaError as err:
                    _LOGGER.debug("The ingredients of %s were not found: %s", pid, err)
                    return
            entry = (data or {}).get("data") if isinstance(data, dict) else None
            cache[pid] = parse_declaration(entry)

        await asyncio.gather(
            *(lookup(pid) for pid in dict.fromkeys(product_ids) if pid not in cache)
        )
        if len(cache) > 1000:
            for pid in list(cache)[:500]:  # the oldest looked up
                del cache[pid]
        return {pid: cache[pid] for pid in product_ids if pid in cache}

    async def async_get_offers(self, catalog_id: str, max_offers: int = 1000) -> list[Offer]:
        """Return all offers in a tilbudsavis (or in several: "a,b"), each once."""
        if "," in catalog_id:
            found: dict[tuple[Any, ...], Offer] = {}
            for one in catalog_id.split(","):
                for offer in await self.async_get_offers(one, max_offers):
                    heading = " ".join(offer.heading.split()).casefold()
                    found.setdefault((heading, offer.price, offer.description), offer)
            return list(found.values())
        offers: list[Offer] = []
        offset = 0
        page_size = 100
        while offset < max_offers:
            data = await self._async_tjek(
                "/v2/offers",
                {"catalog_ids": catalog_id, "limit": page_size, "offset": offset},
            )
            page = list(data or [])
            for entry in page:
                try:
                    offers.append(Offer.from_api(entry))
                except (KeyError, TypeError, ValueError, AttributeError) as err:
                    _LOGGER.debug("Skipping offer that could not be read: %s", err)
            if len(page) < page_size:
                break
            offset += page_size
        return offers
