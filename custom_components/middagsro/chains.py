"""Other chains' offers (Netto, Lidl, føtex …) from Tjek, the same source as REMA's avis.

The app stays a REMA 1000 app: other chains' offers are shown on their own
pages, and the shopping list says where an item is cheaper this week. An item
can be moved to that shop's own list (``line["buy_at"]`` = the chain's Tjek
dealer id); it is then not sent to the REMA list.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, date, datetime, timedelta
from functools import lru_cache
import logging
import re
import time
from typing import TYPE_CHECKING, Any
import uuid

import aiohttp

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.util import dt as dt_util

from .api import Offer, Product, RemaError, parse_time
from .bilka import BILKA_ID
from .const import DOMAIN
from .gate import same
from .nemlig import NEMLIG_ID
from .safety import async_clear_items, is_unsafe, stop_unsafe, tell

if TYPE_CHECKING:
    from .matcher import ProductMatcher
    from .mealplan import MealPlanner

_LOGGER = logging.getLogger(__name__)

TJEK = "https://squid-api.tjek.com"
TIMEOUT = aiohttp.ClientTimeout(total=30)
OFFER_CACHE = 3600
DEALER_CACHE = 86400
MAX_OFFERS = 800
MIN_SAVING = 1.0  # kr. per item; less is not worth a trip
# REMA 1000 on Tjek: its avis is shown with the other chains' on the front page.
REMA_ID = "11deC"
# Grocery chains on Tjek (eTilbudsavis): their dealer ids.
CHAINS: dict[str, str] = {
    "9ba51": "Netto",
    "71c90": "Lidl",
    "bdf5A": "føtex",
    "93f13": "Bilka",
    "DWZE1w": "365discount",
    "267e1m": "MENY",
    "0b1e8": "SuperBrugsen",
    "c1edq": "Kvickly",
    "d311fg": "Brugsen",
    "88ddE": "SPAR",
    "65caN": "Løvbjerg",
    "603dfL": "Min Købmand",
    "70d42L": "ABC Lavpris",
}
# Every shop that can be chosen next to the family's own.
SHOPS: dict[str, str] = {REMA_ID: "REMA 1000", **CHAINS}
# Aviser that are not about food.
# Parts of a label that make it a catalogue of other things than food ...
_NONFOOD = (
    "nonfood", "non-food", "legetøj", "elektronik", "tekstil", "skønhed", "velvære",
    "ud af huset", "katalog", "magasin", "prosonic", "halloween", "julegave", "julepynt",
)  # fmt: skip
# ... and whole words that do ("Have" is garden, but "Haveavis" has food too; "Jul" alone
# is decoration, "Julemad" is food).
_NONFOOD_WORDS = frozenset({"have", "jul", "bolig", "hvidevarer", "isenkram"})


class ChainError(HomeAssistantError):
    """Tjek could not be reached for another chain's offers."""


def _invalid(key: str) -> ServiceValidationError:
    return ServiceValidationError(translation_domain=DOMAIN, translation_key=key)


def is_food_catalog(label: str | None) -> bool:
    """A weekly food avis, not a toy or electronics catalogue."""
    from .mealplan import _tokens  # noqa: PLC0415

    text = str(label or "").lower()
    if any(part in text for part in _NONFOOD):
        return False
    words = set(_tokens(text))
    return not (words & _NONFOOD_WORDS) or bool(words & {"mad", "madavis", "tilbudsavis", "uge"})


def offer_dict(data: dict[str, Any], dealer_id: str) -> dict[str, Any]:
    """A Tjek offer for the panel."""
    offer = Offer.from_api(data)
    images = data.get("images") or {}
    return {
        **offer.as_dict(),
        "dealer_id": dealer_id,
        "image": images.get("thumb") or images.get("view"),
    }


def as_offer(entry: dict[str, Any]) -> Offer:
    """A stored offer dict as an Offer again (to match it)."""
    return Offer(
        id=entry["id"],
        heading=entry["heading"],
        description=entry.get("description"),
        price=entry.get("price"),
        pre_price=entry.get("pre_price"),
        quantity=entry.get("quantity"),
        valid_from=entry.get("valid_from"),
        valid_to=entry.get("valid_to"),
    )


def runs_on(entry: dict[str, Any], day: date) -> bool:
    """The offer can be bought on a day."""
    start = parse_time(entry.get("valid_from"))
    end = parse_time(entry.get("valid_to"))
    moment = datetime.combine(day, datetime.min.time(), tzinfo=UTC) + timedelta(hours=12)
    return (start is None or start <= moment) and (end is None or moment <= end)


class ChainOffers:
    """Reads other chains' offers from Tjek's public API."""

    def __init__(self, hass: HomeAssistant) -> None:
        """Initialize."""
        self.hass = hass
        self._dealers: tuple[float, dict[str, dict[str, Any]]] | None = None
        self._offers: dict[str, tuple[float, list[dict[str, Any]]]] = {}

    async def _get(self, path: str, params: dict[str, Any]) -> Any:
        session = async_get_clientsession(self.hass)
        try:
            async with session.get(
                f"{TJEK}{path}",
                params=params,
                headers={"Accept": "application/json"},
                timeout=TIMEOUT,
            ) as resp:
                if resp.status >= 400:
                    raise ChainError(f"Tjek {path} svarede {resp.status}")
                return await resp.json(content_type=None)
        except (aiohttp.ClientError, TimeoutError) as err:
            raise ChainError(f"Kunne ikke nå Tjek: {err}") from err

    def _near(self) -> dict[str, Any]:
        """Home's location, so a chain's local aviser are found too."""
        lat, lng = self.hass.config.latitude, self.hass.config.longitude
        if not lat and not lng:
            return {}
        return {"r_lat": lat, "r_lng": lng, "r_radius": 30000}

    async def async_dealers(self) -> dict[str, dict[str, Any]]:
        """The chains with their name, colour and logo (cached for a day)."""
        if self._dealers and time.monotonic() - self._dealers[0] < DEALER_CACHE:
            return self._dealers[1]
        dealers = {
            dealer_id: {"id": dealer_id, "name": name, "color": None, "logo": None}
            for dealer_id, name in {REMA_ID: "REMA 1000", **CHAINS}.items()
        }
        try:
            data = await self._get(
                "/v2/dealers", {"dealer_ids": ",".join(dealers), "limit": len(dealers)}
            )
        except ChainError as err:
            _LOGGER.debug("Chain logos not read: %s", err)
            return dealers  # names only; try again next time
        for entry in data or []:
            if isinstance(entry, dict) and entry.get("id") in dealers:
                color = str(entry.get("color") or "").strip("#")
                dealers[entry["id"]].update(
                    color=f"#{color}" if color else None, logo=entry.get("logo")
                )
        self._dealers = (time.monotonic(), dealers)
        return dealers

    async def async_offers(self, dealer_id: str, force: bool = False) -> list[dict[str, Any]]:
        """A chain's food offers now and in its next avis (cached for an hour)."""
        if dealer_id not in CHAINS and dealer_id != REMA_ID:
            raise _invalid("chain_not_found")
        cached = self._offers.get(dealer_id)
        if cached and not force and time.monotonic() - cached[0] < OFFER_CACHE:
            return cached[1]
        catalogs = await self._get(
            "/v2/catalogs", {"dealer_ids": dealer_id, "limit": 24, **self._near()}
        )
        now = datetime.now(UTC)
        chosen = [
            c
            for c in catalogs or []
            if isinstance(c, dict)
            and is_food_catalog(c.get("label"))
            and (parse_time(c.get("run_till")) or now) >= now
        ]
        offers: list[dict[str, Any]] = []
        seen: set[str] = set()
        for catalog in chosen:
            offset = 0
            while len(offers) < MAX_OFFERS:
                page = await self._get(
                    "/v2/offers",
                    {"catalog_ids": catalog["id"], "limit": 100, "offset": offset},
                )
                entries = [e for e in page or [] if isinstance(e, dict)]
                for entry in entries:
                    if str(entry.get("id")) not in seen and entry.get("heading"):
                        seen.add(str(entry.get("id")))
                        offers.append(
                            offer_dict(entry, dealer_id) | {"catalog": catalog.get("label")}
                        )
                if len(entries) < 100:
                    break
                offset += 100
        self._offers[dealer_id] = (time.monotonic(), offers)
        return offers


# ------------------------------------------------------------------ comparing


def _equivalent_price(product: dict[str, Any], offer: Offer) -> float | None:
    """The offer's price for as much as one of REMA's packages (None if they can't be compared).

    With a size range ("400-500 g") the smallest size is used, so a saving is never overstated.
    """
    from .amounts import package_size  # noqa: PLC0415
    from .matching import avis_size  # noqa: PLC0415

    if offer.price is None:
        return None
    size = package_size(product.get("underline"))
    if size is None or size[0] == "pack":
        return offer.price
    sizes = avis_size(offer, size[0])
    if not sizes or sizes[0] <= 0:
        return None
    content = sizes[0] * (offer_pieces(offer) if size[0] != "stk" else 1)
    # A 2 kg bag is no match for a 500 g pack: the shopper would buy four times as much.
    if not 0.5 <= content / size[1] <= 2.5:
        return None
    return offer.price * size[1] / content


def offer_pieces(offer: Offer) -> int:
    """How many pieces an offer's price buys ("2 stk. / 175 g" is two bags)."""
    match = re.match(r"^\s*(\d+)\s*stk\.?\s*/", offer.quantity or "")
    return max(1, int(match.group(1))) if match else 1


def _same_kind(product: dict[str, Any], offer: Offer) -> bool:
    """Is another shop's offer the same thing as a product here? The gate says so (gate.py);
    here only whether they can be compared: the maker of something its name says little of,
    frozen with frozen, organic with organic."""
    from .words import _FROZEN_WORDS, _NEUTRAL_WORDS, _tokens  # noqa: PLC0415

    name = str(product.get("name") or "")
    words = [w for w in _tokens(name) if len(w) > 1 and w not in _NEUTRAL_WORDS]
    if not words:
        return False
    # Cheap first: every word of the name must be in the heading at all.
    heading = _heading_words(offer.heading)
    if not all(_word_in(w, heading) for w in words):
        return False
    if len(words) == 1 and (specific := _specifics(product.get("underline"))):
        # "SMOOTHIE" says little: it is Lovemade's quinoa & æble, so the offer must
        # name the brand or the variety, or it is just some smoothie.
        in_offer = _text_words(f"{offer.heading}\n{offer.description or ''}")
        if not any(_word_in(w, in_offer) for w in specific):
            return False
    # The heading says what it is; of the description only its percentages: "Perfekt til salat".
    said = re.findall(r"\d+(?:[.,]\d+)?(?:\s*-\s*\d+(?:[.,]\d+)?)?\s*%", offer.description or "")
    if not same(product, offer.heading, " ".join(said)):
        return False
    text_words = set(_text_words(f"{offer.heading}\n{offer.description or ''}"))
    frozen_offer = bool(text_words & _FROZEN_WORDS)
    frozen_product = bool(set(_tokens(name)) & _FROZEN_WORDS) or (
        str(product.get("department") or "").lower() == "frost"
    )
    return frozen_offer == frozen_product and ("økologisk" in text_words) == bool(
        product.get("is_organic")
    )


def _specifics(underline: str | None) -> list[str]:
    """The brand and variety in REMA's underline ("100 GR. / LOVEMADE, QUINOA & ÆBLE")."""
    from .matching import _ORIGINS  # noqa: PLC0415
    from .words import _NEUTRAL_WORDS, _tokens  # noqa: PLC0415

    if not underline or "/" not in underline:
        return []
    return [
        w
        for w in _tokens(underline.split("/", 1)[1])
        if len(w) > 2 and w not in _ORIGINS and w not in _NEUTRAL_WORDS and w != "rema"
    ]


@lru_cache(maxsize=4096)
def _heading_words(heading: str) -> tuple[str, ...]:
    from .mealplan import _tokens  # noqa: PLC0415

    return tuple(_tokens(heading))


@lru_cache(maxsize=4096)
def _text_words(text: str) -> tuple[str, ...]:
    from .mealplan import _tokens  # noqa: PLC0415

    return tuple(_tokens(text))


# Short words that still count at the end of a compound ("frilandsæg" is æg) ...
_SHORT_TAILS = frozenset({"æg", "ris", "ost", "øl"})
# ... but not in these, which are other words altogether.
_NOT_TAILS = frozenset({"pris", "kgpris", "literpris", "post", "most", "kost"})


def _word_in(word: str, tokens: tuple[str, ...]) -> bool:
    """A word, or a compound of it ("mælk" in "letmælk"); not any string inside a token."""
    for t in tokens:
        if t == word:
            return True
        if len(word) > 3 and (t.endswith(word) or t.startswith(word)):
            return True
        if word in _SHORT_TAILS and t.endswith(word) and t not in _NOT_TAILS:
            return True
    return False


def cheaper_offer(
    line: dict[str, Any], offers: list[dict[str, Any]], day: date
) -> dict[str, Any] | None:
    """The other chain's offer that is the same item as a line, and the cheapest; None if REMA wins."""
    product = line.get("product") or {}
    price = product.get("price")
    if not price or line.get("buy_at"):
        return None
    best: dict[str, Any] | None = None
    for entry in offers:
        if not runs_on(entry, day):
            continue
        offer = as_offer(entry)
        if not _same_kind(product, offer):
            continue
        equivalent = _equivalent_price(product, offer)
        if equivalent is None or equivalent > price * 0.95 or price - equivalent < MIN_SAVING:
            continue
        saving = round((price - equivalent) * (line.get("packages") or 1), 2)
        if best is None or saving > best["saving"]:
            best = {
                "dealer_id": entry["dealer_id"],
                "id": entry["id"],
                "offer_id": entry["id"],
                "heading": entry["heading"],
                "description": entry.get("description"),
                "quantity": entry.get("quantity"),
                "price": entry["price"],
                "pre_price": entry.get("pre_price"),
                "image": entry.get("image"),
                "per_package": round(equivalent, 2),
                "saving": saving,
                "valid_from": entry.get("valid_from"),
                "valid_to": entry.get("valid_to"),
            }
    return best


def bilka_entry(product: Product) -> dict[str, Any]:
    """A Bilka ToGo product as an offer-like entry: its price every day, not only on offer."""
    size = (product.underline or "").split(" / ")[0] or None
    normal = product.normal_price
    return {
        "dealer_id": BILKA_ID,
        "id": f"bilka-{product.id}",
        "heading": product.name,
        # "Økologisk" as the avis writes it (Bilka's names say "øko").
        "description": f"{size or ''} Økologisk".strip() if product.is_organic else size,
        "quantity": size,
        "price": product.price,
        "pre_price": normal if normal and product.price and normal > product.price else None,
        "image": product.image,
        "valid_from": None,
        "valid_to": None,
        "full_price": True,
    }


def other_shops(planner: ProductMatcher) -> list[str]:
    """The shops chosen next to the family's own (REMA 1000 too, when it isn't that)."""
    return [d for d in planner.store.settings["chains"] if d in SHOPS and d != planner.dealer_id]


def wants_bilka(planner: ProductMatcher) -> bool:
    """Bilka's prices on every item: when Bilka is among the chains (and not the shop)."""
    return BILKA_ID in planner.store.settings["chains"] and planner.dealer_id != BILKA_ID


async def async_bilka_entries(
    planner: MealPlanner, queries: list[str]
) -> dict[str, list[dict[str, Any]]]:
    """Bilka ToGo's products for each search, as entries (none if it can't be read)."""
    semaphore = asyncio.Semaphore(6)
    out: dict[str, list[dict[str, Any]]] = {}

    async def search(query: str) -> None:
        async with semaphore:
            try:
                found = await planner.bilka.async_search(query, 8)
            except RemaError as err:
                _LOGGER.debug("Bilka ToGo not searched for %s: %s", query, err)
                found = []
        out[query] = [bilka_entry(p) for p in found]

    await asyncio.gather(*(search(q) for q in dict.fromkeys(q for q in queries if q)))
    return out


async def async_compare(planner: MealPlanner, plan_id: str) -> dict[str, Any]:
    """Where the plan's items are cheaper in the family's other chains this week."""
    plan = planner.store.get_plan(plan_id)
    if plan is None:
        raise _invalid("plan_not_found")
    # Not before today: an offer that ended yesterday is no saving this week.
    first = max(date.fromisoformat(plan["start_date"]), dt_util.now().date())
    lines = [line for line in plan["shopping"] if not line.get("bought")]
    return {"plan_id": plan["id"], **await async_cheaper(planner, lines, first)}


async def async_cheaper(
    planner: MealPlanner, shopping: list[dict[str, Any]], first: date
) -> dict[str, Any]:
    """Which of some lines are cheaper in the family's other shops, from a day on."""
    chosen = other_shops(planner)
    offers: list[dict[str, Any]] = []
    for dealer_id in chosen:
        try:
            offers += await planner.chains.async_offers(dealer_id)
        except ChainError as err:
            _LOGGER.debug("Offers of %s not read: %s", dealer_id, err)
    lines: dict[str, dict[str, Any]] = {}
    totals: dict[str, dict[str, Any]] = {}
    # Bilka's price on every item, searched by each line's own words.
    bilka = (
        await async_bilka_entries(
            planner,
            [
                str(line.get("search") or line.get("name") or "")
                for line in shopping
                if line.get("product") and not line.get("sent") and not line.get("buy_at")
            ],
        )
        if wants_bilka(planner)
        else {}
    )
    for line in shopping:
        if line.get("skipped"):
            continue
        day = max(date.fromisoformat(line["buy_from"]), first) if line.get("buy_from") else first
        extra = bilka.get(str(line.get("search") or line.get("name") or ""), [])
        if found := cheaper_offer(line, offers + extra, day):
            lines[line["id"]] = found
            total = totals.setdefault(found["dealer_id"], {"count": 0, "saving": 0.0})
            total["count"] += 1
            total["saving"] = round(total["saving"] + found["saving"], 2)
    return {"lines": lines, "chains": totals}


async def async_compare_products(
    planner: MealPlanner, products: list[dict[str, Any]], day: date
) -> dict[str, dict[str, Any]]:
    """REMA products (the family's favourites) that are cheaper in another chain on a day."""
    offers: list[dict[str, Any]] = []
    for dealer_id in other_shops(planner):
        try:
            offers += await planner.chains.async_offers(dealer_id)
        except ChainError as err:
            _LOGGER.debug("Offers of %s not read: %s", dealer_id, err)
    # Hundreds of products against thousands of offers: CPU work, off the event loop.
    return await planner.hass.async_add_executor_job(_compare_products, products, offers, day)


def _compare_products(
    products: list[dict[str, Any]], offers: list[dict[str, Any]], day: date
) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for product in products[:500]:
        if isinstance(product, dict) and product.get("id") is not None:
            found = cheaper_offer({"product": product, "packages": 1}, offers, day)
            if found:
                out[str(product["id"])] = found
    return out


# ------------------------------------------------------------------ one search, every shop


def _unit(kind: str, amount: float, price: float) -> dict[str, Any]:
    if kind == "g":
        return {"unit": "kg", "price": round(price / amount * 1000, 2)}
    if kind == "ml":
        return {"unit": "l", "price": round(price / amount * 1000, 2)}
    return {"unit": "stk", "price": round(price / amount, 2)}


def product_unit_price(product: dict[str, Any]) -> dict[str, Any] | None:
    """A REMA product's price per kg, litre or piece (from its underline)."""
    from .mealplan import package_size  # noqa: PLC0415

    size = package_size(product.get("underline"))
    price = product.get("price")
    if not size or not price or size[0] == "pack" or size[1] <= 0:
        return None
    return _unit(size[0], size[1], float(price))


def offer_unit_price(entry: dict[str, Any]) -> dict[str, Any] | None:
    """An offer's price per kg, litre or piece (its smallest size, so never too low)."""
    from .matching import avis_size  # noqa: PLC0415

    offer = as_offer(entry)
    if offer.price is None:
        return None
    for kind in ("g", "ml", "stk"):
        if (sizes := avis_size(offer, kind)) and sizes[0] > 0:
            return _unit(kind, sizes[0], offer.price)
    return None


def query_words(query: str) -> list[str]:
    """The words of a search ("let mælk" -> ["let", "mælk"])."""
    from .mealplan import _tokens  # noqa: PLC0415

    return [w for w in _tokens(query) if len(w) > 1]


def text_has(words: list[str], text: str) -> bool:
    """Every word is in the text, also inside a longer word ("mælk" in "letmælk")."""
    from .mealplan import _tokens  # noqa: PLC0415

    tokens = tuple(_tokens(text))
    return bool(words) and all(_word_in(w, tokens) for w in words)


def query_fit(query: str, name: str) -> tuple[bool, bool]:
    """Does a name fit a search: (every word is in it, and it is the very kind asked for).

    The kind is wrong if a word makes it another product ("oksekød 35% grønt") or the
    fat % differs ("oksekød 4-7%" for "oksekød 8-12%").
    """
    from .matching import _percents, name_fit  # noqa: PLC0415
    from .words import _NEUTRAL_WORDS  # noqa: PLC0415

    words = query_words(query)
    words = [w for w in words if w not in _NEUTRAL_WORDS] or words
    if not words:
        return False, False
    matched, penalty = name_fit(words, name)
    if matched < len(words):
        return False, False
    asked, theirs = _percents(query), _percents(name)
    return True, penalty < 5 and not (asked and theirs and not asked & theirs)


async def async_search_everywhere(planner: MealPlanner, query: str) -> dict[str, Any]:
    """REMA's products and the chosen chains' offers for a search, cheapest first."""
    words = query_words(query)
    if not words:
        return {"query": query, "products": [], "offers": [], "best": None}
    products = [p.as_dict() for p in await planner.client.async_search_products(query, 8)]
    fits: dict[int, tuple[bool, bool]] = {}
    for product in products:
        product["unit_price"] = product_unit_price(product)
        fits[id(product)] = query_fit(query, str(product.get("name") or ""))
    # REMA's search also finds near misses (grisekød for oksekød): leave them out
    # when something fits, and put the very kind first.
    if any(fit[0] for fit in fits.values()):
        products = [p for p in products if fits[id(p)][0]]
    products.sort(key=lambda p: not fits[id(p)][1])
    now = datetime.now(UTC)
    offers: list[dict[str, Any]] = []
    for dealer_id in other_shops(planner):
        try:
            found = await planner.chains.async_offers(dealer_id)
        except ChainError as err:
            _LOGGER.debug("Offers of %s not read: %s", dealer_id, err)
            continue
        for entry in found:
            end = parse_time(entry.get("valid_to"))
            if (end is None or end >= now) and text_has(
                words, f"{entry['heading']} {entry.get('description') or ''}"
            ):
                offers.append({**entry, "unit_price": offer_unit_price(entry)})
    if wants_bilka(planner):
        for entry in (await async_bilka_entries(planner, [query])).get(query, []):
            if text_has(words, entry["heading"]):
                offers.append({**entry, "unit_price": offer_unit_price(entry)})

    def order(item: dict[str, Any]) -> tuple[int, float]:
        unit = item.get("unit_price")
        return (0, unit["price"]) if unit else (1, float(item.get("price") or 1e9))

    offers.sort(key=order)
    offers = offers[:30]
    # The cheapest of the very kind asked for, compared per kg, litre or piece in
    # the unit most of them have.
    candidates = [("rema", p) for p in products if p.get("unit_price") and fits[id(p)][1]] + [
        ("chain", o)
        for o in offers
        if o.get("unit_price") and query_fit(query, str(o.get("heading") or ""))[1]
    ]
    best: dict[str, Any] | None = None
    if candidates:
        units = [c[1]["unit_price"]["unit"] for c in candidates]
        unit = max(set(units), key=units.count)
        source, item = min(
            (c for c in candidates if c[1]["unit_price"]["unit"] == unit),
            key=lambda c: c[1]["unit_price"]["price"],
        )
        best = {"source": source, "id": item["id"], "unit_price": item["unit_price"]}
    return {"query": query, "products": products, "offers": offers, "best": best}


async def async_add_rema_offer(
    planner: MealPlanner, offer: dict[str, Any], plan_id: str | None, listed: bool = False
) -> dict[str, Any]:
    """An offer from REMA's avis on the plan's shopping list (else the REMA list)."""
    from .planedit import ADDED_CATEGORY, _new_line, async_add_product, update_total  # noqa: PLC0415

    heading = str(offer.get("heading") or "").strip()[:200]
    if not heading or not offer.get("id"):
        raise _invalid("chain_not_found")
    found = await planner.client.async_get_offer_products([as_offer({**offer, "heading": heading})])
    ids = list(found[0].product_ids or ()) if found else []
    plan = planner.store.get_plan(plan_id) if plan_id else None
    if plan is None:
        items = [{"product_id": ids[0], "amount": 1}] if ids else [{"name": heading, "amount": 1}]
        note = await async_clear_items(planner, items)
        await planner._add_items(items)
        return {"added_to": "rema_list", "name": heading, **({"note": note} if note else {})}
    if ids:
        try:
            line = await async_add_product(planner, plan["id"], ids[0], listed=listed)
        except ServiceValidationError as err:
            # A partivare: sold in the shops, not in the webshop REMA's search reads.
            if err.translation_key != "product_not_found":
                raise
        else:
            return {"added_to": "plan", "name": line["name"], **_told(line)}
    line = _new_line(heading, heading, ADDED_CATEGORY, buy_from=None)
    price = offer.get("price")
    line.update(
        amount=1,
        packages=1,
        cost=round(float(price), 2) if price else 0,
        note=offer.get("description"),
    )
    if ids:
        # The avis's name and price; sent as text, or as REMA's product once it has it.
        line.update(
            avis_item={
                "name": heading,
                "underline": str(offer.get("description") or offer.get("quantity") or "")[:120],
                "price": float(price) if price else None,
                "is_advertised": True,
                "product_ids": ids,
                "image": offer.get("image"),
            },
            price_source="avis",
        )
    if listed:
        line["listed"] = dt_util.now().isoformat()
    plan["shopping"].append(line)
    update_total(plan)
    await planner.store.async_save()
    planner._notify()
    return {"added_to": "plan", "name": heading, **_told(line)}


def _told(line: dict[str, Any]) -> dict[str, str]:
    """What the family is told about an offer they put on the plan's list (safety.tell)."""
    return {"note": note} if (note := tell(line)) else {}


# ------------------------------------------------------------------ the shops' own lists


def _line(plan: dict[str, Any], line_id: str) -> dict[str, Any]:
    line: dict[str, Any] | None = next(
        (x for x in plan["shopping"] if x.get("id") == line_id), None
    )
    if line is None:
        raise _invalid("line_not_found")
    return line


# What only says something about a line while it is on another shop's list.
_AT_CHAIN = (
    "buy_at",
    "chain_price",
    "chain_heading",
    "chain_product_id",
    "chain_planned",
    "bought",
    "cart",
)


async def async_move_line(
    planner: MealPlanner,
    plan_id: str,
    line_id: str,
    dealer_id: str | None,
    price: float | None = None,
    heading: str | None = None,
    offer_id: str | None = None,
) -> dict[str, Any]:
    """Buy an item in another shop (its price there), or back at REMA.

    A line on the family's own shop's list (sent) is taken off it first, or it would be
    bought in both shops; if the shop doesn't take it off now, it stays where it is."""
    from .needs import async_sync  # noqa: PLC0415

    plan = planner.store.get_plan(plan_id)
    if plan is None:
        raise _invalid("plan_not_found")
    line = _line(plan, line_id)
    if dealer_id and not line.get("buy_at") and _on_own_list(line):
        await planner.async_unlist([line], plan)
        if _on_own_list(line):
            await planner.store.async_save()
            planner._notify()
            raise _invalid("line_sent_move")
    await async_put_in_shop(planner, line, dealer_id, price, heading, offer_id)
    await async_sync(planner, plan)
    # The one door, as "list/put" (shoplist.py): what waits for the family's yes is
    # bought there only after it, so it stays in the basket meanwhile.
    planner.store.mark(plan)
    if is_unsafe(line):
        line.pop("listed", None)
    await planner.store.async_save()
    planner._notify()
    stop_unsafe([line])
    return plan


def _on_own_list(line: dict[str, Any]) -> bool:
    """Is a line on the family's own shop's list or in its basket (or on its way there)?"""
    return any(line.get(key) for key in ("sent", "sending", "etilbud", "etilbud_left"))


async def async_put_in_shop(
    planner: MealPlanner,
    line: dict[str, Any],
    dealer_id: str | None,
    price: float | None = None,
    heading: str | None = None,
    offer_id: str | None = None,
    packages: int | None = None,
) -> None:
    """Put a line on another shop's list, or back on the family's own shop's.

    ``packages``: how many of that shop's, when its packages are another size.
    """
    from .planedit import ADDED_CATEGORY  # noqa: PLC0415

    if dealer_id is not None and dealer_id not in SHOPS and dealer_id != NEMLIG_ID:
        raise _invalid("chain_not_found")
    here = int(line.pop("home_packages", None) or line.get("packages") or 1)
    line["listed"] = line.get("listed") or dt_util.now().isoformat()
    if dealer_id and packages and packages != here:
        line["home_packages"] = here  # as many as it takes here, if it is bought here again
        here = packages
    packages = line["packages"] = here
    line.pop("etilbud", None)  # another shop: the item there is no longer right (etilbud.py)
    line.pop("put_again", None)  # nor goes back on the list it waited for: one list a line
    if dealer_id:
        for key in _AT_CHAIN:
            line.pop(key, None)
        line["buy_at"] = dealer_id
        line["chain_price"] = price
        line["chain_heading"] = heading or (line["name"] if line.get("chain_only") else None)
        line["chain_product_id"] = _product_id(offer_id)
        line["bought"] = False
        if price is not None:
            line["cost"] = round(price * packages, 2)
    elif line.get("chain_only"):
        # Never an item here: what it is called is found in the family's own shop.
        for key in (*_AT_CHAIN, "chain_only"):
            line.pop(key, None)
        line.update(category=ADDED_CATEGORY, amount=packages, prefer="relevance")
        await planner._async_match(line)
        line["packages"] = packages
        price = (line.get("product") or {}).get("price")
        line["cost"] = round(price * packages, 2) if price else None
    else:
        for key in _AT_CHAIN:
            line.pop(key, None)
        product = line.get("product") or {}
        line["cost"] = round((product.get("price") or 0) * packages, 2)


def _product_id(offer_id: Any) -> int | None:
    """A webshop's product number, when an entry is one of its products (bilka_entry)."""
    shop, _, number = str(offer_id or "").partition("-")
    return int(number) if shop in ("bilka", NEMLIG_ID) and number.isdigit() else None


async def async_add_offer(
    planner: MealPlanner, plan_id: str, offer: dict[str, Any]
) -> dict[str, Any]:
    """Put another chain's offer on its shop's list."""
    from .planedit import update_total  # noqa: PLC0415

    plan = planner.store.get_plan(plan_id)
    if plan is None:
        raise _invalid("plan_not_found")
    dealer_id = str(offer.get("dealer_id") or "")
    heading = str(offer.get("heading") or "").strip()[:200]
    if dealer_id not in SHOPS or not heading:
        raise _invalid("chain_not_found")
    try:
        price = float(offer["price"]) if offer.get("price") is not None else None
    except (TypeError, ValueError):
        price = None
    plan["shopping"].append(
        {
            "id": uuid.uuid4().hex[:8],
            "name": heading,
            "amount": 1,
            "unit": "pk",
            "search": heading.lower(),
            "category": SHOPS[dealer_id],
            "must_have": False,
            "added": True,
            "chain_only": True,  # not a REMA item: deleting it from the shop's list removes it
            "product": None,
            "product_id": None,
            "packages": 1,
            "cost": round(price or 0, 2),
            "buy_at": dealer_id,
            "chain_price": price,
            "chain_heading": heading,
            "chain_product_id": _product_id(offer.get("id")),
            "bought": False,
            "listed": dt_util.now().isoformat(),
            "note": str(offer.get("description") or "")[:200] or None,
        }
    )
    update_total(plan)
    await planner.store.async_save()
    planner._notify()
    return plan


async def async_chain_line(
    planner: MealPlanner,
    plan_id: str,
    line_id: str,
    *,
    bought: bool | None = None,
    packages: int | None = None,
    delete: bool = False,
) -> dict[str, Any]:
    """Tick off, change how many or delete an item on a shop's list."""
    from .needs import async_sync, take_off  # noqa: PLC0415

    plan = planner.store.get_plan(plan_id)
    if plan is None:
        raise _invalid("plan_not_found")
    line = _line(plan, line_id)
    if not line.get("buy_at"):
        raise _invalid("line_not_found")
    if delete:
        take_off(plan, line)
        plan["shopping"].remove(line)
    else:
        if bought is not None:
            line["bought"] = bool(bought)
        if packages is not None:
            line["packages"] = line["packages_set"] = max(1, min(99, int(packages)))
            line.pop("covers", None)  # the family's number, for the dinners as they are now
            unit = line.get("chain_price")
            if unit is None and line.get("product"):
                unit = line["product"].get("price")
            line["cost"] = round((unit or 0) * line["packages"], 2)
    await async_sync(planner, plan)
    await planner.store.async_save()
    planner._notify()
    return plan


async def async_clear_chain(planner: MealPlanner, plan_id: str, dealer_id: str) -> dict[str, Any]:
    """Empty the basket: the shop's ticked-off items are bought and leave the list. The
    plan still knows them, so they are not bought again."""
    from .planedit import update_total  # noqa: PLC0415

    plan = planner.store.get_plan(plan_id)
    if plan is None:
        raise _invalid("plan_not_found")
    for line in plan["shopping"]:
        if line.get("buy_at") == dealer_id and line.get("bought"):
            line["done"] = True
    update_total(plan)
    await planner.store.async_save()
    planner._notify()
    return plan
