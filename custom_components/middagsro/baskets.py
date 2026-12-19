"""The week's list in the other installed webshops: what it costs there, and over.

REMA 1000 stays the plan's shop. When Nemlig.com or Bilka ToGo is set up too (as
its own Middagsro entry), the plan's lines are searched there with the account's
own prices, and the found products can be put in that shop's basket. Middagsro
never chooses a delivery time and never orders: the family finishes in the shop.

The products are found by the plan's own rules (matcher.py): salmon fillets are not
compared with smoked salmon because the shop's search puts that first. What no
product surely is, is missing there, not guessed at.

The fees, the minimum order and (Nemlig.com) the cheapest delivery time are read
from the shop's own basket when the entry has a login; the panel adds them to the
goods. Without a login the panel's own estimate stands in for them.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
import copy
from dataclasses import replace
from decimal import ROUND_HALF_UP, Decimal
import logging
import re
from typing import TYPE_CHECKING, Any

from .amounts import package_size, to_base
from .api import Product, RemaError
from .bilka import BILKA_ID
from .const import DOMAIN
from .lock import PlanLock
from .matcher import ProductMatcher
from .matching import _percents, line_kind
from .nemlig import NEMLIG_ID
from .safety import async_clear, is_unsafe
from .store_client import store_name, store_of
from .words import _stem, _tokens

if TYPE_CHECKING:
    from datetime import datetime

    from homeassistant.core import HomeAssistant

    from .coordinator import RemaConfigEntry
    from .mealplan import MealPlanner

_LOGGER = logging.getLogger(__name__)

WEBSHOPS = (NEMLIG_ID, BILKA_ID)
_CONCURRENCY = 4
_MAX_LINES = 60
_HITS = 30  # products read of each search


def webshop_entries(hass: HomeAssistant, entry: RemaConfigEntry) -> list[RemaConfigEntry]:
    """The other installed entries for a webshop with prices and a basket."""
    found: list[RemaConfigEntry] = []
    for other in hass.config_entries.async_loaded_entries(DOMAIN):
        if other.entry_id == entry.entry_id or store_of(other.data) not in WEBSHOPS:
            continue
        client = getattr(other, "runtime_data", None)
        client = getattr(client, "client", None)
        if client is not None and getattr(client, "has_prices", False):
            found.append(other)
    return found


def _lines(plan: dict[str, Any]) -> list[dict[str, Any]]:
    """The lines the family buys at the plan's shop (not left out, not elsewhere)."""
    return [
        line
        for line in plan.get("shopping") or []
        if not line.get("skipped") and not line.get("buy_at") and not is_unsafe(line)
    ][:_MAX_LINES]


def money(value: float) -> float:
    """Kroner rounded half up to whole øre."""
    return float(Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def cost(product: Any, packages: int) -> float:
    """What ``packages`` of a product cost: an offer's limit per order counted.

    Over the limit the shop charges the price without the offer.
    """
    price = float(product.price or 0)
    limit = getattr(product, "max_per_order", None)
    normal = getattr(product, "normal_price", None) or price
    if limit and packages > limit and normal > price:
        return money(limit * price + (packages - limit) * normal)
    return money(price * packages)


# What a line knows about the product bought here: nothing the other shop can use.
_HERE = (
    "product",
    "product_id",
    "avis_item",
    "offer",
    "offer_name",
    "price_source",
    "alternatives",
    "must_have",
    "recipe",
    "confidence",
    "note",
    "catalog_id",
)
_FAT = re.compile(r"\d+(?:[.,]\d+)?(?:\s*-\s*\d+)?\s*%")
_SURE = ("high", "medium", "low")


class ShopMatcher(ProductMatcher):
    """The plan's matching, with the family's rules and choices, in another shop."""

    def __init__(self, planner: MealPlanner, client: Any) -> None:
        """Initialize for the other shop's client."""
        self.hass = planner.hass
        self.store = planner.store
        self.client = client
        self.bilka = planner.bilka
        self._search_cache = {}
        self._send_lock = PlanLock()
        self.failed = 0
        self.answered = 0

    async def _async_search(self, query: str, at: datetime | None) -> list[Product]:
        """Search the shop as it is now, and count the searches that went wrong."""
        key = (query.lower(), "")
        if self._search_cache is not None and key in self._search_cache:
            return self._search_cache[key]
        try:
            products: list[Product] = await self.client.async_search_products(query, _HITS)
        except Exception as err:
            self.failed += 1
            raise RemaError(str(err)) from err
        self.answered += 1
        if self._search_cache is not None:
            self._search_cache[key] = products
        return products

    def _requirement(
        self, line: dict[str, Any]
    ) -> tuple[Callable[[Product], bool], str, list[str]] | None:
        """The family's rules, and organic for what is bought organic here: like for like."""
        here = line.get("organic_here")
        rule = None if here is False and line_kind(line) != "egg" else super()._requirement(line)
        if rule is None and here:
            return lambda p: p.is_organic, "en økologisk vare", [f"{line['search']} øko"]
        return rule

    def _candidates(
        self, line: dict[str, Any], products: list[Product], *args: Any, **kwargs: Any
    ) -> tuple[list[Product], dict[int, float]]:
        """Every hit counts (a shop may put ten kinds of smoked salmon before the fillets).

        For an amount by weight, a package's weight goes before its pieces ("6 STK. / 330 G").
        """
        kwargs["limit"] = len(products)
        unit = to_base(1, line.get("unit"))
        if unit and unit[0] in ("g", "ml"):
            products = [_by_weight(p, unit[0]) for p in products]
        found, penalty = super()._candidates(line, products, *args, **kwargs)
        if line.get("organic_here") is False and found:
            # Not organic here: the ordinary one there too, when it is just as much what
            # is asked for (a lemon is an organic lemon before it is a lemon biscuit).
            best = min(found, key=lambda p: penalty.get(p.id, 1.0))
            limit = penalty.get(best.id, 1.0) + 0.6
            plain = [p for p in found if not p.is_organic]
            if any(
                penalty.get(p.id, 1.0) <= limit and p.department == best.department for p in plain
            ):
                found = plain
        return found, penalty


def _by_weight(product: Product, kind: str) -> Product:
    parts = (product.underline or "").split(" / ")
    weight = next((x for x in parts if (size := package_size(x)) and size[0] == kind), None)
    if weight is None or weight == parts[0]:
        return product
    return replace(
        product, underline=" / ".join([weight, *(part for part in parts if part != weight)])
    )


def _singular(name: str) -> str:
    """ "laksefilet" for "LAKSEFILETER": a shop's search may only know the one."""
    words = _tokens(name)
    return _stem(words[0]) if len(words) == 1 and name.lower().endswith("eter") else ""


def _asked(line: dict[str, Any], by: str) -> dict[str, Any] | None:
    """What a line asks another shop for, without the product it is here.

    ``by``: searched by the line's whole name when that says more than its search
    ("revet mozzarella" for "mozzarella"), by its search, or by what the product here
    is called ("laksefileter" for "laks", also when there is only one of them).
    """
    own = line.get("product") or line.get("avis_item") or {}
    name = str(line.get("name") or "").strip()
    search = str(line.get("search") or name).strip()
    if by == "name":
        words = set(_tokens(name))
        if "eller" in words or not set(_tokens(search)) < words:
            return None
        search = name
    elif line.get("confidence") in ("medium", "low"):
        return None  # what is only a guess here says nothing of what to buy there
    elif by == "product":
        name = search = str(own.get("name") or "")
    elif by == "one":
        name = search = _singular(str(own.get("name") or ""))
    if not name or not search:
        return None
    if (fat := _FAT.search(f"{own.get('name') or ''}")) and "%" not in name:
        name = f"{name} {fat.group(0)}"  # minced beef 8-12% here is not 14-18% there
    asked = {key: copy.copy(value) for key, value in line.items() if key not in _HERE}
    asked.update(
        name=name,
        search=search,
        product_id=None,
        organic_here=bool(own.get("is_organic")) if own.get("id") else None,
    )
    unit = to_base(1, asked.get("unit"))
    size = package_size(own.get("underline"))
    if size and size[0] in ("g", "ml") and (not unit or unit[0] not in ("g", "ml")):
        # Two tubes of 200 g here: 400 g there too, whatever its tubes hold.
        asked.update(amount=size[1] * int(line.get("packages") or 1), unit=size[0])
        asked.pop("need", None)
    elif line.get("packages_set") and size:
        asked.update(amount=size[1] * int(line.get("packages") or 1), unit=size[0])
        asked.pop("need", None)
    elif not asked.get("amount"):
        asked.update(amount=int(line.get("packages") or 1), unit="pk")
    return asked


async def async_find(matcher: ShopMatcher, line: dict[str, Any]) -> dict[str, Any] | None:
    """A line with the other shop's product on it, or None when none surely is it.

    Searched in a few ways. What fits the whole name wins; else the surest, and
    the cheapest of two that are both sure.
    """
    best: dict[str, Any] | None = None

    def order(asked: dict[str, Any]) -> tuple[int, float]:
        sure = asked["confidence"] == "high"
        return _SURE.index(asked["confidence"]), float(asked["cost"] or 0) if sure else 0.0

    for by in ("name", "search", "product", "one"):
        asked = _asked(line, by)
        if asked is None:
            continue
        await matcher._async_match(asked)
        rule = str(asked.get("note") or "").startswith("Ingen vare opfylder kravet")
        if not asked.get("product") or (asked["confidence"] == "low" and not rule):
            continue
        fat = _percents(asked["product"]["name"])
        if fat and (wanted := _percents(asked["name"])) and not fat & wanted:
            continue  # 0,4 % cottage cheese is not the 4 % one
        if best is None or order(asked) < order(best):
            best = asked
        if by == "name" and best["confidence"] == "high":
            break
    return best


async def async_not_for_us(
    planner: MealPlanner, line: dict[str, Any], found: dict[str, Any], other: RemaConfigEntry
) -> str:
    """Why the product another shop has for a line can't be bought, in words: judged at the
    one door (safety.async_clear) by that shop's own texts where it has them. It is a product
    the family hasn't seen, so a yes to the line's own product isn't one to this."""
    there: dict[str, Any] = {"name": str(line.get("name") or ""), "product": dict(found["product"])}
    shop = getattr(other.runtime_data, "planner", None)
    if await async_clear(planner, [there], strict=False, shop=shop):
        return ""
    return ", ".join(there["unsafe"])


async def async_check_basket(
    planner: MealPlanner, other: RemaConfigEntry, items: list[dict[str, Any]]
) -> None:
    """Refuse products for another webshop's basket that the family can't have (by number:
    what they are is looked up there)."""
    lines = [{"name": "", "product": {"id": int(item["product_id"])}} for item in items]
    await async_clear(planner, lines, shop=getattr(other.runtime_data, "planner", None))


async def _search_shop(
    planner: MealPlanner, other: RemaConfigEntry, lines: list[dict[str, Any]]
) -> dict[str, Any]:
    client = other.runtime_data.client
    cart = getattr(client, "cart", None)
    gate = asyncio.Semaphore(_CONCURRENCY)
    matcher = ShopMatcher(planner, client)
    refused: dict[str, str] = {}

    async def one(line: dict[str, Any]) -> dict[str, Any] | None:
        async with gate:
            found = await async_find(matcher, line)
        if found is None:
            return None
        product = found["product"]
        if why := await async_not_for_us(planner, line, found, other):
            # Fine here, but not what that shop has for it: not to be had there.
            refused[str(line.get("id"))] = f"{line.get('name')} ({why})"
            return None
        known = next(
            (
                p
                for products in (matcher._search_cache or {}).values()
                for p in products
                if p.id == product["id"]
            ),
            None,
        )
        return {
            "line_id": line.get("id"),
            "name": line.get("name"),
            "product": {
                key: product.get(key) for key in ("id", "name", "underline", "price", "image")
            },
            "packages": found["packages"],
            "cost": cost(known, found["packages"]) if known else money(found["cost"]),
            "max_per_order": getattr(known, "max_per_order", None),
            "unsure": found["confidence"] != "high",
        }

    async def terms() -> dict[str, Any] | None:
        read = getattr(client, "async_terms", None)
        if cart is None or read is None:
            return None
        try:
            found: dict[str, Any] | None = await read()
        except Exception as err:  # the estimate stands in for the fees
            _LOGGER.debug("Fees from %s could not be read: %s", store_of(other.data), err)
            return None
        return found

    results, shop_terms = await asyncio.gather(
        asyncio.gather(*(one(line) for line in lines)), terms()
    )
    items = [item for item in results if item]
    found = {item["line_id"] for item in items}
    return {
        "entry_id": other.entry_id,
        "store": store_of(other.data),
        "name": store_name(store_of(other.data)),
        "basket": cart is not None,
        "pickup": getattr(cart, "pickup_name", "") or "",
        "items": items,
        # Nothing could be searched: that is no price of 0 kr.
        "error": bool(matcher.failed) and not matcher.answered,
        "failed": matcher.failed,
        "missing": [
            refused.get(str(line.get("id"))) or line.get("name")
            for line in lines
            if line.get("id") not in found
        ],
        # What the missing items cost here, so the shops can be compared like for like.
        "missing_cost": money(
            sum(line.get("cost") or 0 for line in lines if line.get("id") not in found)
        ),
        "total": money(sum(item["cost"] for item in items)),
        "terms": shop_terms,
    }


async def async_compare(
    hass: HomeAssistant, entry: RemaConfigEntry, plan: dict[str, Any]
) -> dict[str, Any]:
    """The plan's list here and in each other webshop (goods only, no fees)."""
    lines = _lines(plan)
    own = {
        "entry_id": entry.entry_id,
        "store": store_of(entry.data),
        "name": store_name(store_of(entry.data)),
        "count": len(lines),
        "total": money(sum(line.get("cost") or 0 for line in lines)),
        "priced": sum(1 for line in lines if line.get("cost")),
    }
    planner = entry.runtime_data.planner
    shops = await asyncio.gather(
        *(_search_shop(planner, other, lines) for other in webshop_entries(hass, entry))
    )
    return {"plan_id": plan.get("id"), "own": own, "shops": list(shops)}


async def async_transfer(
    hass: HomeAssistant,
    entry: RemaConfigEntry,
    target_id: str,
    items: list[dict[str, Any]],
    *,
    judged: bool = False,
) -> dict[str, Any]:
    """Put products in another webshop's basket: at least as many as asked.

    Setting "at least" (not adding) makes a second press harmless. ``judged``: the products
    were each judged for their line already (shoplist.async_to_shop); else they are here.
    """
    target = next((o for o in webshop_entries(hass, entry) if o.entry_id == target_id), None)
    cart = getattr(getattr(target, "runtime_data", None), "client", None)
    cart = getattr(cart, "cart", None)
    if target is None or cart is None:
        raise ValueError("Butikken har ingen kurv at lægge varerne i. Log ind på den først.")
    if not judged:
        await async_check_basket(entry.runtime_data.planner, target, items)
    wanted: dict[int, int] = {}
    for item in items:
        product_id = int(item.get("product_id") or 0)
        if product_id:
            wanted[product_id] = wanted.get(product_id, 0) + max(1, int(item.get("packages") or 1))
    basket = await cart.async_list()
    targets: dict[int, int] = {}
    for product_id, packages in wanted.items():
        have = cart.amount(product_id, basket)
        if have >= packages:
            continue
        targets[product_id] = packages
        await cart.async_set_amount(product_id, packages, verify=False)
    confirmed = await cart.async_confirm(targets) if targets else set()
    already = len(wanted) - len(targets)
    return {
        "store": store_name(store_of(target.data)),
        "added": len(confirmed),
        "already": already,
        "failed": [pid for pid in targets if pid not in confirmed],
    }
