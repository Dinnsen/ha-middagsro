"""The world a simulated family shops in: REMA's recorded searches, its recipes and offers.

Products, searches and offers were recorded in october and december 2026 (tests/corpus,
world.json). A week's avis is drawn from the offers; a product on offer has the offer's
price. Other shops are the same shelves with other numbers (Bilka, Nemlig) or only an avis
(Lidl, Netto).
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, time, timedelta
from functools import cache
import json
import pathlib
import random
import re
from typing import Any

from custom_components.middagsro.api import Catalog, Offer, Product
from custom_components.middagsro.candidates import SWAPPABLE
from custom_components.middagsro.linking import kind_of
from custom_components.middagsro.matching import avis_match
from custom_components.middagsro.recipes import clean_recipe

from ..test_corpus import CORPUS, corpus_product
from .recipes import ALL

WORLD = json.loads((pathlib.Path(__file__).parent / "world.json").read_text(encoding="utf-8"))
DEPARTMENTS = {
    "Kød": "Kød, fisk & fjerkræ", "Fisk": "Kød, fisk & fjerkræ", "Mejeri": "Køl",
    "Brød": "Brød & Bavinchi", "Frost": "Frost", "Frugt & grønt": "Frugt & grønt",
}  # fmt: skip
PRODUCTS: dict[int, Product] = {
    p["id"]: corpus_product(p) for found in CORPUS.values() for p in found
}
for _raw in WORLD["extra_products"]:
    _price = 8.0 + _raw["id"] % 40
    PRODUCTS.setdefault(
        _raw["id"],
        Product(
            id=_raw["id"], name=_raw["name"], underline=_raw["underline"],
            department=DEPARTMENTS.get(_raw["cat"], "Kolonial"), category=None, price=_price,
            normal_price=_price, compare_unit=None, compare_unit_price=None, is_advertised=False,
            is_campaign=False, price_valid_to=None, upcoming_price=None,
            upcoming_is_advertised=False, upcoming_from=None, is_organic="ØKO" in _raw["name"],
            labels=[], image=None,
        ),
    )  # fmt: skip
EXTRA = [PRODUCTS[p["id"]] for p in WORLD["extra_products"]]
OFFERS = [Offer(valid_from=None, valid_to=None, **o) for o in WORLD["offers"]]


def _matches(offer: Offer) -> list[int]:
    """The products an offer is for by name (only those that share a word are looked at)."""
    stems = {w[:4] for w in re.findall(r"[\wæøå]{3,}", offer.heading.lower())} - {"rema", "1000"}
    return [
        p.id
        for p in PRODUCTS.values()
        if any(stem in p.name.lower() for stem in stems)
        and avis_match(p.name, p.underline, p.is_organic, offer)
    ]


def _own_product(number: int, offer: Offer) -> Product | None:
    """What an offer is for, when it was not among the recorded searches: the shop has it."""
    part = re.split(r",| eller ", re.sub(r"^REMA 1000 ", "", offer.heading))[0]
    kind = kind_of(part)
    if not offer.price or kind not in SWAPPABLE or not offer.quantity:
        return None
    frozen = (offer.description or "").startswith("Frost")
    shelves = [p for p in PRODUCTS.values() if kind_of(p.name) == kind and p.price]
    shelf = next((p for p in shelves if (p.department == "Frost") == frozen), None)
    if shelf is None:
        return None
    price = round(offer.price * 1.5, 2)
    unit = offer.quantity.upper().replace(" KG", " KG.").replace(" G", " GR.")
    return replace(
        shelf, id=9_000_000 + number, name=part.upper(), underline=f"{unit} / REMA 1000",
        price=price, normal_price=price, is_organic=False, labels=[],
    )  # fmt: skip


for _number, _offer in enumerate(OFFERS):
    if not _matches(_offer) and (_found := _own_product(_number, _offer)):
        PRODUCTS[_found.id] = _found
OWN = [p for p in PRODUCTS.values() if p.id >= 9_000_000]
BILKA, NEMLIG, LIDL = "93f13", "nemlig", "71c90"


@cache
def _covered(offer_id: str) -> list[int]:
    """The products an offer is for."""
    offer = next(o for o in OFFERS if o.id == offer_id)
    number = 9_000_000 + OFFERS.index(offer)
    return [*_matches(offer), *([number] if number in PRODUCTS else [])]


@dataclass
class Shop:
    """A shop for some weeks: what is on its shelves and in its avis."""

    name: str
    dealer_id: str | None = None
    prices: bool = True
    shift: int = 0  # added to the product numbers, so another shop's are never REMA's

    def draw(self, start: date, rng: random.Random, overlap: bool = False) -> None:
        """This week's avis (with ``overlap`` two that run at once)."""

        def catalog(key: str, first: date, days: int, count: int) -> Catalog:
            at = datetime.combine(first, time(0), UTC) - timedelta(hours=2)
            return Catalog(
                id=key, label=f"Uge {first.isocalendar().week}", valid_from=at,
                valid_to=at + timedelta(days=days) - timedelta(minutes=1), offer_count=count,
            )  # fmt: skip

        drawn = rng.sample(OFFERS, 60)
        self.catalogs = [catalog(f"a{start}", start, 7, 60 if not overlap else 35)]
        self.avis = {f"a{start}": drawn if not overlap else drawn[:35]}
        if overlap:
            other = f"b{start}"
            self.catalogs.append(catalog(other, start - timedelta(days=3), 6, 25))
            self.avis[other] = drawn[35:]
        self.offered: dict[int, float] = {}
        for offer in drawn:
            for product_id in _covered(offer.id) if offer.price else ():
                old = self.offered.get(product_id, offer.price)
                self.offered[product_id] = min(float(offer.price or 0), float(old or 0))

    def sell(self, product: Product) -> Product:
        """A product as the shop has it this week."""
        price = self.offered.get(product.id)
        out = replace(product, id=product.id + self.shift)
        if price is not None and (product.price is None or price < product.price):
            out = replace(out, price=price, is_advertised=True)
        return out

    async def search(self, query: str, limit: int = 15, at: Any = None) -> list[Product]:
        if not self.prices:
            return []
        key = query.lower()
        if key not in CORPUS:
            found = [k for k in CORPUS if k in key or any(w.endswith(k) for w in key.split())]
            key = max(found, key=len) if found else key
        hits = [PRODUCTS[p["id"]] for p in CORPUS.get(key, [])]
        words = [w[:6] for w in re.findall(r"\w{3,}", query.lower())]
        hits += [p for p in [*EXTRA, *OWN] if words and all(w in p.name.lower() for w in words)]
        return [self.sell(p) for p in {p.id: p for p in hits}.values()][:limit]

    async def products(self, ids: list[int], at: Any = None) -> list[Product]:
        if not self.prices:
            return []
        return [self.sell(PRODUCTS[i - self.shift]) for i in ids if i - self.shift in PRODUCTS]

    async def offer_products(self, offers: list[Offer]) -> list[Offer]:
        """The offers with the products they are for, as Tjek tells them."""
        if not self.prices:
            return offers
        return [
            replace(o, product_ids=tuple(i + self.shift for i in _covered(o.id))) for o in offers
        ]

    async def offers(self, catalog_id: str) -> list[Offer]:
        return [offer for key in str(catalog_id).split(",") for offer in self.avis.get(key, [])]


SHOPS = {
    "rema": lambda: Shop("REMA 1000"),
    "bilka": lambda: Shop("Bilka", BILKA, True, 10_000_000),
    "nemlig": lambda: Shop("Nemlig", NEMLIG, True, 20_000_000),
    "lidl": lambda: Shop("Lidl", LIDL, False),
}


def rema_entries() -> dict[str, dict[str, Any]]:
    """REMA's recipes as the catalogue in Home Assistant keeps them."""
    entries: dict[str, dict[str, Any]] = {}
    for rank, raw in enumerate(WORLD["recipes"]):
        recipe = {
            **raw,
            "steps": [{"text": "Lav retten.", "minutes": 20}, {"text": "Server.", "minutes": 5}],
        }
        recipe.update(active_minutes=0, total_minutes=0, tip="")
        prices = {
            str(i["product"]["id"]): [
                {"price": PRODUCTS[i["product"]["id"]].price, "is_advertised": False}
            ]
            for i in raw["ingredients"]
            if i.get("product") and i["product"]["id"] in PRODUCTS
        }
        entries[raw["slug"]] = {
            "slug": raw["slug"], "title": raw["name"], "image": None, "servings": raw["servings"],
            "total_minutes": None, "tags": ["Aftensmad"], "tag_ids": [], "rank": rank, "ready": True,
            "vegetarian": raw["type"] == "vegetar", "recipe": recipe, "prices": prices,
        }  # fmt: skip
    return entries


def linked(recipe: dict[str, Any], shop: Shop) -> dict[str, Any]:
    """A site's recipe as it is after its items were linked to the shop's products."""
    items = []
    for item in recipe["ingredients"]:
        kind = kind_of(item["name"])
        stems = [w[:4] for w in re.findall(r"\w{3,}", item["name"].lower())]
        fits = [
            p
            for p in PRODUCTS.values()
            if p.price
            and kind
            and kind_of(p.name) == kind
            and any(stem in p.name.lower() for stem in stems)
            and not re.search(
                r"cup|kaffe|salat|torpedo|æble|cuisine", p.name.lower()
            )  # RIS CUISINE is a cream
        ]
        best = min(fits, key=lambda p: (len(p.name.split()), p.price or 0), default=None)
        product = (
            {"id": best.id + shop.shift, "name": best.name, "underline": best.underline}
            if best and shop.prices
            else None
        )
        items.append({**item, **({"product": product} if product else {})})
    return {**recipe, "ingredients": items}


def collection(shop: Shop, count: int) -> list[dict[str, Any]]:
    """Recipes the family has saved from sites, linked."""
    return [
        {**clean_recipe({**linked(r, shop), "source": "web"}), "id": f"own{i}"}
        for i, r in enumerate(ALL[:count])
    ]
