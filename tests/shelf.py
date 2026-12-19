"""REMA's shelf offline, and the names to find on it (test_gate.py, test_corpus.py).

``corpus/rema_search.json`` is what REMA's search answered for 130 queries one day;
``corpus/rema_shelf.json`` more products it has answered since (number, name, underline,
price, department, category, organic, labels). Together about 1,100 products: the right
ones for many names, and the wrong ones that a search puts next to them.

``corpus/names_*.tsv`` and ``heldout_*.tsv`` are ingredient names as recipes write them:
name, what the product must say, what it must not, with tabs between (regular expressions on its name,
underline and "[frost]" for a frozen one; ``&`` is and). "-": nothing is surely right, so the family is asked.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from functools import cache
import json
import pathlib
import re
from typing import Any

from custom_components.middagsro.api import Product
from custom_components.middagsro.matcher import ProductMatcher
from custom_components.middagsro.mealplan import recipe_line
from custom_components.middagsro.storage import RemaPlanStore, clean_settings

CORPUS = pathlib.Path(__file__).parent / "corpus"


def _product(raw: dict[str, Any]) -> Product:
    return Product(
        id=raw["id"],
        name=raw["name"],
        underline=raw["underline"],
        department=raw["department"],
        category=raw["category"],
        price=raw["price"],
        normal_price=raw["price"],
        compare_unit=None,
        compare_unit_price=None,
        is_advertised=False,
        is_campaign=False,
        price_valid_to=None,
        upcoming_price=None,
        upcoming_is_advertised=False,
        upcoming_from=None,
        is_organic=bool(raw["is_organic"]),
        labels=raw["labels"],
        image=None,
    )


def load_shelf() -> tuple[dict[int, Product], dict[str, list[int]]]:
    searches = json.loads((CORPUS / "rema_search.json").read_text(encoding="utf-8"))
    shelf = {p["id"]: _product(p) for found in searches.values() for p in found}
    keys = ("id", "name", "underline", "price", "department", "category", "is_organic", "labels")
    for row in json.loads((CORPUS / "rema_shelf.json").read_text(encoding="utf-8")):
        shelf.setdefault(row[0], _product(dict(zip(keys, row, strict=True))))
    return shelf, {query: [p["id"] for p in found] for query, found in searches.items()}


SHELF, ANSWERS = load_shelf()


def _words(text: str) -> list[str]:
    return re.findall(r"[a-zæøåéèêî]+", text.lower())


_INDEX = {p.id: _words(f"{p.name} {p.underline or ''}") for p in SHELF.values()}
_HOLDS: dict[str, set[int]] = {}  # a word of the labels: the products that say it
for _pid, _label in _INDEX.items():
    for _word in _label:
        _HOLDS.setdefault(_word, set()).add(_pid)


@cache
def _found(word: str) -> dict[int, int]:
    """How well a word is on each product that has it: whole, as the start or a part of one."""
    best: dict[int, int] = {}
    for said, ids in _HOLDS.items():
        score = (
            4 if said == word else 3 if said.startswith(word) else 2 if word in said else
            2 if len(said) > 4 and word.startswith(said) else 0
        )  # fmt: skip
        if score:
            best |= {pid: score for pid in ids if score > best.get(pid, 0)}
    return best


@cache
def _search(query: str) -> tuple[int, ...]:
    words = [w for w in _words(query) if len(w) > 1]
    hits = Counter(pid for word in words for pid in _found(word))
    ranked = sorted(
        (-count, -sum(_found(w).get(pid, 0) for w in words), len(_INDEX[pid]), pid)
        for pid, count in hits.items()
    )
    return tuple(dict.fromkeys([*ANSWERS.get(query.lower(), []), *(pid for *_, pid in ranked)]))


def search(query: str, limit: int = 15) -> list[Product]:
    """What REMA's search may answer: what it did answer, when the query was captured;
    then the products with the most of the words, whole or as the start or a part of one."""
    return [SHELF[pid] for pid in _search(query)[:limit]]


@dataclass(frozen=True)
class Name:
    name: str
    right: str
    wrong: str

    def is_right(self, product: Any) -> bool:
        get = product.get if isinstance(product, dict) else lambda k: getattr(product, k, None)
        # The shelf only says what is frozen: "Krydderurter" is no spice.
        frozen = " [frost]" if get("department") == "Frost" else ""
        text = f"{get('name')} / {get('underline') or ''}{frozen}".lower()
        if self.right == "-":
            return False
        return all(re.search(part, text) for part in self.right.split("&")) and not (
            self.wrong and re.search(self.wrong, text)
        )


def names(file: str) -> list[Name]:
    rows = (CORPUS / file).read_text(encoding="utf-8").splitlines()
    return [Name(*row.split("\t", 2)) for row in rows if row and not row.startswith("#")]


class Shop:
    """REMA with the shelf above, counting what it is asked."""

    has_prices = True

    def __init__(self, products: list[Product] | None = None) -> None:
        self.products = products
        self.searches: list[str] = []

    async def async_search_products(
        self, query: str, limit: int = 15, at: Any = None
    ) -> list[Product]:
        self.searches.append(query)
        return search(query, limit) if self.products is None else self.products[:limit]

    async def async_get_products(self, ids: list[int], at: Any = None) -> list[Product]:
        known = SHELF if self.products is None else {p.id: p for p in self.products}
        return [known[i] for i in ids if i in known]


class Store:
    """The family's settings and choices, kept as the real store does."""

    choice_for = RemaPlanStore.choice_for
    rejected_products = RemaPlanStore.rejected_products
    async_remember_choice = RemaPlanStore.async_remember_choice
    async_reject_product = RemaPlanStore.async_reject_product
    _choice_key = staticmethod(RemaPlanStore._choice_key)
    _exact_choice = RemaPlanStore._exact_choice

    def __init__(self, **settings: Any) -> None:
        self.settings = clean_settings({"organic": "none", **settings})
        self.choices: dict[str, dict[str, Any]] = {}

    async def async_save(self) -> None:
        pass


def matcher(products: list[Product] | None = None, **settings: Any) -> Any:
    """The matching on its own, without Home Assistant: a thousand names take seconds."""
    alone = ProductMatcher.__new__(ProductMatcher)
    alone.client = Shop(products)  # type: ignore[assignment]
    alone.store = Store(**settings)  # type: ignore[assignment]
    alone._search_cache = {}
    return alone


async def match(planner: Any, name: str, **line: Any) -> dict[str, Any] | None:
    """A recipe's ingredient as the line it becomes, matched (None: not bought)."""
    made = recipe_line({"name": name, "amount": ""})
    if made is not None:
        made.update(line)
        await planner._async_match(made)
    return made
