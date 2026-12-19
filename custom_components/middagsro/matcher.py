"""Finding the products for a plan's shopping lines: the family's choice, the
shared table, the avis offers and the shop's search, and pricing them."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import replace
from datetime import date, datetime
import logging
import math
from typing import TYPE_CHECKING, Any

from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from .amounts import line_packages, package_size, packages_needed, to_base
from .api import DANISH_TIME, TJEK_DEALER_ID, Offer, Product, RemaClient, RemaError, parse_time
from .bilka import BilkaSearch
from .errors import _invalid
from .gate import asked_for, brand_of, fits, in_offer, lacks, near as is_near, options, settle
from .ingredients import Spec, allowed, other_thing, qualifier_only, variety_conflict
from .links import linked_ids
from .lock import PlanLock
from .matching import (
    _DESCRIBING,
    _EGG_LEVEL,
    SEARCH_CONCURRENCY,
    _alternative,
    _called,
    _percents,
    apply_spec,
    avis_packages,
    broad_choice_key,
    choice_key,
    distinguishing_words,
    egg_level,
    head_word,
    is_named,
    kind_penalty,
    line_kind,
    line_spec,
    merge_lines,
    name_fit,
    needs_review,
    noon,
    offer_covers,
    offer_print,
    offer_query,
    plan_total,
    prices_from,
    search_queries,
)
from .safety import free_words, says_free
from .shops import OtherShop, async_search, next_shops
from .storage import RemaPlanStore
from .store_client import genitive, store_name
from .words import (
    _NEUTRAL_WORDS,
    _tokens,
    canned_tomato_product,
    canned_tomatoes,
    herb_form_matches,
    ingredient_name,
)

if TYPE_CHECKING:
    from .bilka import BilkaSearch

_LOGGER = logging.getLogger(__name__)


def is_lost(line: dict[str, Any]) -> bool:
    """Was a line never found, because the shop didn't answer?"""
    return bool(line.get("failed")) and not any(
        line.get(key) for key in ("product", "sent", "bought", "done", "buy_at", "skipped")
    )


class ProductMatcher:
    """The planner's product matching (mealplan.MealPlanner is one)."""

    hass: HomeAssistant
    client: RemaClient
    store: RemaPlanStore
    bilka: BilkaSearch
    _search_cache: dict[tuple[str, str], list[Product]] | None
    _send_lock: PlanLock

    if TYPE_CHECKING:

        def _notify(self) -> None: ...

        async def _async_ai_choices(self, plan: dict[str, Any]) -> None: ...

    @staticmethod
    def price_time(start: date) -> datetime | None:
        """When to read prices for a plan: noon on its first day, or now (None).

        A plan for next week is bought next week, so it gets next week's
        prices and offers, matching the avis it is built on.
        """
        return noon(start)

    @property
    def prices(self) -> bool:
        """Every item has a price (REMA 1000); with another shop only the offers have."""
        return bool(self.client.has_prices)

    @property
    def dealer_id(self) -> str:
        """The shop's id on Tjek: REMA 1000's, or the shop chosen instead."""
        return str(getattr(self.client, "dealer_id", TJEK_DEALER_ID))

    @property
    def shop(self) -> str:
        """Where the family shops: REMA 1000, Netto, føtex ..."""
        return "REMA 1000" if self.dealer_id == TJEK_DEALER_ID else store_name(self.dealer_id)

    async def _async_next_shops(self, plan: dict[str, Any]) -> None:
        """Look in the next shops (shops.py: Bilka ToGo) for what REMA has no sure
        product for (galangarod, romainesalat …). A sure match there goes on that
        shop's list at its price; a line no shop is sure of stays for the family's
        check."""
        shops = next_shops(self)
        if not shops:
            return
        lines = [
            line
            for line in plan["shopping"]
            if needs_review(line)
            and not line.get("buy_at")
            and not line.get("avis_item")
            and not line.get("product_id")
            and (not line.get("product") or line.get("confidence") == "low")
        ] + [
            line
            for line in plan["shopping"]
            if line.get("not_sold") and not line.get("product") and not line.get("buy_at")
            and not line.get("skipped") and not line.get("sent")
        ]  # fmt: skip
        if not lines:
            return
        semaphore = asyncio.Semaphore(4)
        here = self.shop.removesuffix(" 1000")
        names = " eller ".join(shop.name for shop in shops)

        async def look(line: dict[str, Any]) -> None:
            asked = False
            for shop in shops:
                # The line's own name first ("Romainesalat"), then the search ("salat").
                for query in dict.fromkeys((ingredient_name(line["name"]), line["search"])):
                    async with semaphore:
                        found = await async_search(shop, query, 15)
                    if found is None:
                        _LOGGER.debug("%s not searched for %s", shop.name, query)
                        break
                    asked = True
                    if (product := self._sure_elsewhere(line, found)) is not None:
                        self._buy_elsewhere(line, shop, product, here)
                        return
            if not asked:
                return  # no shop could be asked: the line stays as it was
            line["note"] = (
                f"{line['note']} (heller ikke sikker i {names})"
                if line.get("product") and line.get("note")
                else f"Ikke fundet hos {here} eller {names}"
                if not line.get("product")
                else f"Heller ikke sikker i {names} – tjek den"
            )

        await asyncio.gather(*(look(line) for line in lines))
        plan["total"] = plan_total(plan["shopping"])

    def _buy_elsewhere(
        self, line: dict[str, Any], shop: OtherShop, product: Product, here: str
    ) -> None:
        """A line goes on another shop's list, with that shop's product and price."""
        spec = line_spec(line)
        packages = line_packages(line, product, spec.piece_g)
        line.update(
            buy_at=shop.dealer_id,
            chain_price=product.price,
            chain_heading=f"{product.name} ({product.underline})"
            if product.underline
            else product.name,
            chain_product_id=product.id,
            bought=False,
            packages=packages,
            cost=round(packages * (product.price or 0), 2),
            note=f"Ikke sikkert i {here} – fundet i {shop.name}",
        )
        line.pop("not_sold", None)
        line["confidence"] = "medium"
        settle(line, product, free=self._free(line))

    def _sure_elsewhere(self, line: dict[str, Any], products: list[Product]) -> Product | None:
        """The product of another shop that surely is the line, by the same gate and the
        family's same rules."""
        requirement = self._requirement(line)
        good = self._good(line, products, requirement[0] if requirement else None)
        return self._pick(line, good)[0] if good else None

    async def _async_search(self, query: str, at: datetime | None) -> list[Product]:
        """Search REMA, priced now or (at) when the plan is bought."""
        key = (query.lower(), at.isoformat() if at else "")
        if self._search_cache is not None and key in self._search_cache:
            return self._search_cache[key]
        if at is None:
            products = await self.client.async_search_products(query, 15)
        else:
            products = await self.client.async_search_products(query, 15, at=at)
        if self._search_cache is not None:
            self._search_cache[key] = products
        return products

    async def _async_match(
        self, line: dict[str, Any], at: datetime | None = None, offer: Offer | None = None
    ) -> None:
        """Pick a product for a shopping line and price it (now, or at a time).

        The recipe's own product or the family's earlier choice is taken first, without
        a search; then what the shared table says it is; then the best by name, kind
        and price. Whatever it was, the gate (gate.py) has the last word on how sure it
        is (``confidence``: high, medium or low, with ``alternatives`` to choose from
        when it isn't high).
        """
        line.update(product=None, avis_item=None, packages=1, cost=None, note=None)
        for key in ("price_source", "alternatives", "reviewed", "remembered", "linked", "failed"):
            line.pop(key, None)
        line["confidence"] = "medium"
        if not line.get("product_id"):
            line["search"] = ingredient_name(line["search"])
            if "key" not in line:
                apply_spec(line)
        try:
            await self._async_find(line, at, offer)
        except RemaError as err:
            _LOGGER.debug("Could not look for %s: %s", line["name"], err)
            line.update(product=None, failed=True, note=f"{self.shop} svarede ikke")
        settle(line, prices=self.prices, free=self._free(line))
        if line.get("prefer") == "relevance" and line["confidence"] != "high":
            # Typed by a person, and nobody is asked: their own words, then.
            line.update(product=None, packages=1, cost=None)

    async def _async_find(
        self, line: dict[str, Any], at: datetime | None, offer: Offer | None
    ) -> None:
        """Put the product on a line that the first route with an answer gives."""
        if line.get("must_have"):
            await self._async_match_must_have(line, at)
            return
        if line.get("product_id") and await self._async_match_fixed(line, at):
            return
        if not self.prices:
            # Another shop: no products online. An offer the line is about is bought as
            # the avis has it, at its price; everything else is free text without one.
            if offer is not None and self._store_only(line, offer):
                line["note"] = f"Tilbud i {genitive(self.shop)} avis"
            return
        if await self._async_match_remembered(line, at):
            return  # the family's own choice also beats the week's offer
        if offer is None and await self._async_match_linked(line, at):
            return
        await self._async_match_by_name(line, at, offer)

    async def _async_match_must_have(self, line: dict[str, Any], at: datetime | None) -> None:
        """A weekly item: its own product, or what is called just that."""
        products = await self._async_search(line["search"], at)
        if not products and line["search"] != line["name"]:
            products = await self._async_search(line["name"], at)
        wanted = line.get("product_id")
        chosen = next((p for p in products if p.id == wanted), None) if wanted else None
        if wanted and chosen is None:
            chosen = await self._async_product(int(wanted), at)
        if chosen is None:
            priced = [p for p in products if p.price]
            names = (str(line.get("name") or ""), str(line.get("search") or ""))
            chosen = next((p for p in priced if any(fits(n, p)[0] for n in names)), None)
        if chosen is None:
            if self.prices:
                line["note"] = "Ingen vare fundet – skrives på listen, som den står"
            return
        if not line.get("use_mode"):
            packages = int(line["amount"] or 1)  # a weekly item: its amount is packages
        elif wanted:
            packages = line_packages(line, chosen, line_spec(line).piece_g)
        else:
            packages = packages_needed(line["amount"], line["unit"], chosen)
        self._apply(line, chosen, packages)

    async def _async_product(self, product_id: int, at: datetime | None) -> Product | None:
        """One product by its number: not always among the search results."""
        try:
            found = await self.client.async_get_products([product_id], at)
        except RemaError:
            return None
        return next((p for p in found if p.id == product_id), None)

    async def _async_match_fixed(self, line: dict[str, Any], at: datetime | None) -> bool:
        """The product a recipe names, or the family put on the line: that one. But a
        recipe doesn't know the family's rules (organic milk and eggs), and one that
        names another thing than it asks for (BRØD for pitabrød) is searched again."""
        chosen = next(
            (p for p in await self._async_search(line["search"], at) if p.id == line["product_id"]),
            None,
        ) or await self._async_product(int(line["product_id"]), at)
        if chosen is None:
            return False
        if line.get("recipe") and not line.get("packages_set") and self.prices:
            requirement = self._requirement(line)
            name = str(line.get("name") or "")
            broken = requirement is not None and not requirement[0](chosen)
            trusted = bool(line.get("trusted"))
            if broken or not fits(self._asked(line), chosen, chosen=trusted)[0]:
                fixed = line["product_id"]
                own = self.store.choice_for(choice_key(line), self.shop)
                if not own or own.get("product_id") != fixed:
                    other = dict(line, product_id=None, search=name)
                    apply_spec(other)
                    await self._async_match_by_name(other, at, None)
                    if other.get("product") and fits(self._asked(line), other["product"])[0]:
                        line.update(other)
                        return True
                    self._apply(line, chosen, self._packages(line, chosen))
                    line["confidence"] = "low" if broken else "medium"
                    if broken and requirement:
                        line["note"] = f"Opskriftens vare opfylder ikke kravet om {requirement[1]}"
                    line["alternatives"] = other.get("alternatives") or []
                    return True
                line["remembered"] = True
        self._apply(line, chosen, self._packages(line, chosen))
        return True

    @staticmethod
    def _packages(line: dict[str, Any], product: Product) -> int:
        return line_packages(line, product, line_spec(line).piece_g)

    async def _async_match_remembered(self, line: dict[str, Any], at: datetime | None) -> bool:
        """The product the family chose for an ingredient of just this name before, if it
        is still sold and meets their rules. A choice from when they were kept for the
        whole kind ("hakket oksekød", whatever the %) counts only when it fits this name."""
        choice = self.store.choice_for(choice_key(line), self.shop)
        exact = bool(choice and choice.get("exact"))
        choice = choice or self.store.choice_for(broad_choice_key(line), self.shop)
        if not choice:
            return False
        try:
            product = await self._async_product(int(choice["product_id"]), at)
        except (TypeError, ValueError):
            return False
        requirement = self._requirement(line)
        if product is None or not product.price or (requirement and not requirement[0](product)):
            return False
        if not exact and not self._still_theirs(line, product):
            if line.get("prefer") == "relevance":
                return False  # typed, and nobody is asked: what they typed
            # Chosen when a choice was for the whole kind, and not surely this: asked once,
            # with theirs first. Their answer is for just this name.
            other = dict(line)
            await self._async_match_by_name(other, at)
            self._apply(line, product, self._packages(line, product))
            line["note"] = "I plejer at vælge denne. Er det også den her?"
            found = [p for p in (other.get("product"), *(other.get("alternatives") or [])) if p]
            line["alternatives"] = [p for p in found if p["id"] != product.id][:4]
            return True
        self._apply(line, product, self._packages(line, product))
        line["note"] = "Jeres valg fra en tidligere madplan"
        line["remembered"] = True
        return True

    def _still_theirs(self, line: dict[str, Any], product: Product) -> bool:
        """Is an old choice surely for this ingredient too? It fits, or only says more of
        what the name leaves open (MINIMÆLK for "mælk", 4-7 % for "hakket oksekød")."""
        name = self._asked(line)
        return fits(name, product)[0] or (
            fits(name, product, chosen=True)[0] and not lacks(name, product)
        )

    async def _async_match_linked(self, line: dict[str, Any], at: datetime | None) -> bool:
        """The product the shared table says the line is (links.py), when it is sold,
        fits the words (a table name has no %) and meets the family's rules."""
        ids = linked_ids(self.shop, str(line.get("name") or ""))
        if not ids:
            return False
        try:
            products = await self.client.async_get_products(list(ids), at)
        except RemaError:
            return False
        requirement = self._requirement(line)
        good = self._good(
            line, [p for p in products if p.id in ids], requirement[0] if requirement else None
        )
        if not good:
            return False
        chosen, _, _ = self._choose(line, good, {})
        self._apply(line, chosen, self._packages(line, chosen))
        line["linked"] = True
        return True

    def _good(
        self,
        line: dict[str, Any],
        products: list[Product],
        require: Callable[[Product], bool] | None,
    ) -> list[Product]:
        """The products that surely are what a line is called, and the family may want."""
        name = self._asked(line)
        rejected = self._rejected(line)
        return [
            p
            for p in products
            if p.price
            and p.id not in rejected
            and (require is None or require(p))
            and fits(name, p)[0]
        ]

    def _free(self, line: dict[str, Any]) -> list[str]:
        """What the family must have said on the product ("glutenfri" for the pasta)."""
        return free_words({"name": line.get("name")}, self.store.settings)

    def _asked(self, line: dict[str, Any]) -> str:
        return asked_for(line, self._free(line))

    def _rejected(self, line: dict[str, Any]) -> set[int]:
        """The products the family said no to for an ingredient of just this name."""
        return self.store.rejected_products(choice_key(line), self.shop)

    @staticmethod
    def _of_brand(name: str, products: list[Product]) -> list[Product]:
        """Those of the maker the line names ("Schulstad brød"), when there are any."""
        wanted = brand_of(name)
        named = [p for p in products if wanted & brand_of(f"{p.name} {p.underline or ''}")]
        return named or products

    def _pick(
        self, line: dict[str, Any], good: list[Product]
    ) -> tuple[Product, Callable[[Product], tuple[float, bool, float]], list[Product]]:
        """The best of the products that all surely are the line: the plainest name and
        the best price for what it needs."""
        good = self._of_brand(str(line.get("name") or ""), good)
        found, penalty = self._candidates(line, good, line["search"], limit=len(good))
        if len(found) < len(good):
            found, penalty = self._candidates(line, good, str(line["name"]), limit=len(good))
        if not found:
            found = good
            penalty = {p.id: kind_penalty(line, p, [], True) + 1.0 for p in good}
        return self._choose(line, found, penalty)

    def _requirement(
        self, line: dict[str, Any]
    ) -> tuple[Callable[[Product], bool], str, list[str]] | None:
        """The family's rule for this kind of item: (test, label, extra searches)."""
        settings = self.store.settings
        kind = line_kind(line)
        if kind == "egg" and settings["egg_min"] != "caged":
            level = _EGG_LEVEL[settings["egg_min"]]
            if level == 1:
                return (
                    lambda p: egg_level(p) >= 1,
                    "frilandsæg eller økologiske æg",
                    ["frilandsæg", "økologiske æg"],
                )
            return lambda p: egg_level(p) >= 2, "økologiske æg", ["økologiske æg", "øko æg"]
        if (kind == "milk" and settings["milk_organic"]) or (
            kind == "produce" and settings["produce_organic"]
        ):
            label = "økologisk mælk" if kind == "milk" else "økologisk frugt og grønt"
            search = line["search"]
            return lambda p: p.is_organic, label, [f"økologisk {search}", f"øko {search}"]
        return None

    async def _async_match_by_name(
        self, line: dict[str, Any], at: datetime | None = None, offer: Offer | None = None
    ) -> None:
        """Choose the best product by name, the family's rules and price: one that surely
        is the line when any search finds it, else the likeliest for them to look at."""
        offered = await self._async_offered(offer, at)
        if (
            offer is not None
            and offered == []
            and not offer.unlinked
            and self._store_only(line, offer)
        ):
            return
        requirement = self._requirement(line)
        require = requirement[0] if requirement else None
        names = options(str(line.get("name") or ""))
        if len(names) > 1:
            await self._async_match_either(line, names, at, require)
            return
        seen: dict[str, list[Product]] = {}
        good = await self._async_search_good(line, at, offer, offered, require, seen)
        if not good and requirement:
            # None of the usual results meet the rule: search for it directly.
            for query in requirement[2]:
                if good := self._good(line, await self._async_hits(query, at), require):
                    break
        if good:
            chosen, fit, rest = self._pick(line, good)
            self._apply(line, chosen, self._packages(line, chosen))
            others = sorted((p for p in rest if p.id != chosen.id), key=fit)[:4]
            if others:
                line["alternatives"] = [_alternative(p) for p in others]
            return
        await self._async_suggest_one(line, at, requirement, seen)

    async def _async_hits(self, query: str, at: datetime | None) -> list[Product]:
        """What a search finds, or nothing when it fails (another may do)."""
        try:
            return await self._async_search(query, at)
        except RemaError:
            return []

    async def _async_search_good(
        self,
        line: dict[str, Any],
        at: datetime | None,
        offer: Offer | None,
        offered: list[Product] | None,
        require: Callable[[Product], bool] | None,
        seen: dict[str, list[Product]],
    ) -> list[Product]:
        """Try the search terms in turn until one finds products that surely are the line
        (``seen``: what each of them found).

        With an avis offer the products it is for come first (as REMA has them, then by
        the offer's own name), when they are what the line asks for.
        """
        queries = search_queries(line)
        if offer is not None:
            if offered and (good := self._good(line, self._avis_priced(offered, offer), require)):
                return good
            for query in (queries[0], offer_query(offer, line["name"])):
                hits = self._avis_priced(await self._async_hits(query, at), offer)
                on_offer = [
                    p for p in hits if offer_covers(offer, p.id, p.name, p.underline, p.is_organic)
                ]
                if good := self._good(line, on_offer, require):
                    return good
        # The first may fail: the shop can't be asked, and that is the answer, not "not found".
        seen[queries[0]] = await self._async_search(queries[0], at)
        if good := self._good(line, seen[queries[0]], require):
            return good
        for query in queries[1:]:
            seen[query] = await self._async_hits(query, at)
            if good := self._good(line, seen[query], require):
                return good
        return []

    async def _async_match_either(
        self,
        line: dict[str, Any],
        names: list[str],
        at: datetime | None,
        require: Callable[[Product], bool] | None,
    ) -> None:
        """ "Rød eller gul peberfrugt": the best of each, for the family to choose from."""
        found: list[Product] = []
        seen: dict[str, list[Product]] = {}
        for name in names[:3]:
            one = dict(line, name=name, search=ingredient_name(name))
            one.pop("key", None)
            apply_spec(one)
            rule = self._requirement(one)
            if good := await self._async_search_good(
                one, at, None, None, rule[0] if rule else require, seen
            ):
                best = self._pick(one, good)[0]
                if best.id not in {p.id for p in found}:
                    found.append(best)
        if not found:
            await self._async_suggest_one(line, at, None, seen)
            return
        self._apply(line, found[0], self._packages(line, found[0]))
        line["alternatives"] = [_alternative(p) for p in found[1:]]
        line["note"] = "Vælg mellem " + " og ".join(names)

    async def _async_suggest_one(
        self,
        line: dict[str, Any],
        at: datetime | None,
        requirement: tuple[Callable[[Product], bool], str, list[str]] | None,
        seen: dict[str, list[Product]],
    ) -> None:
        """Nothing surely is the line. What comes nearest is shown for the family to say
        yes or no to: the right kind of thing as the line's product, otherwise only
        something to choose from - better a line of free text than a wrong product."""
        name = str(line.get("name") or "")
        near: list[Product] = []
        hits: list[Product] = []
        penalty: dict[int, float] = {}
        for query, found in seen.items():
            hits.extend(p for p in found if p.id not in {h.id for h in hits})
            candidates, fit = self._candidates(line, found, query)
            near.extend(p for p in candidates if p.id not in {n.id for n in near})
            penalty |= fit
        spec = line_spec(line)
        fitting = [
            p
            for p in hits
            if p.price
            and allowed(spec, p.department, p.category, p.name, p.underline) is not False
            and not other_thing(spec, p.name)
        ]
        near = near or [p for p in fitting if not lacks(name, p)]
        line["confidence"] = "low"
        note: str | None = None
        if requirement:
            meets = [p for p in near if requirement[0](p)]
            if not meets and near:
                note = f"Ingen vare opfylder kravet om {requirement[1]} – billigste valgt"
            near = meets or near
        likely = [p for p in near if any(is_near(n, p) for n in (name, line.get("catalog") or ""))]
        fewest = min((lacks(name, p) for p in likely), default=0)
        likely = self._of_brand(name, [p for p in likely if lacks(name, p) == fewest])
        if likely:
            line.pop("not_sold", None)
            chosen, order, rest = self._choose(line, likely, penalty)
            self._apply(line, chosen, self._packages(line, chosen))
            if penalty.get(chosen.id, 1.0) < 5 and not note:
                line["confidence"] = "medium"
            line["note"] = note
            others = sorted((p for p in rest if p.id != chosen.id), key=order)
        else:
            # Nothing sure and nothing near: the shop doesn't sell it (REMA has no ricotta).
            # No question: its own words on the list, and the family knows where it isn't.
            line["note"] = f"Ikke fundet hos {self.shop}"
            line["not_sold"] = True
            others = []
        # What it could be as well: products of the right kind, even if not by that name.
        others += [p for p in (*near, *hits) if p in fitting]
        taken = {(line.get("product") or {}).get("id")}
        line["alternatives"] = []
        for p in others:
            if p.id not in taken and len(line["alternatives"]) < 4:
                taken.add(p.id)
                line["alternatives"].append(_alternative(p))

    def _choose(
        self, line: dict[str, Any], candidates: list[Product], penalty: dict[int, float]
    ) -> tuple[Product, Callable[[Product], tuple[float, bool, float]], list[Product]]:
        """The best of the products that fit a line, by price for what it needs and
        the family's organic rule; how each one fits, to order the others; and the
        products still in the running (sizes that can be compared)."""
        spec = line_spec(line)
        need = to_base(line["amount"], line.get("unit")) if line.get("amount") else None
        size_penalty: dict[int, float] = {}
        if need and need[0] in ("g", "ml"):
            # 3 kg potatoes: only products whose size can be counted in kg,
            # not one sweet potato sold per piece.
            comparable = [
                p for p in candidates if (size := package_size(p.underline)) and size[0] == need[0]
            ]
            candidates = comparable or candidates
        elif need is None or need[0] == "pack" or not spec.piece_g:
            # "2 dåser kokosmælk": the usual size on the shelf, not a mini can
            # because it is the cheapest package - among the products that are
            # what the line is called (fettuccine with spinach comes in 250 g).
            best_fit = min((penalty.get(p.id, 1.0) for p in candidates), default=1.0)
            sizes = sorted(
                size
                for p in candidates
                if penalty.get(p.id, 1.0) <= best_fit + 0.5 and (size := package_size(p.underline))
            )
            if len(sizes) > 1 and len({size[0] for size in sizes}) == 1:
                usual = sizes[len(sizes) // 2][1]
                per = min(
                    (p.price or 0) / size[1]
                    for p in candidates
                    if (size := package_size(p.underline)) and size[1] == usual
                )
                for p in candidates:
                    size = package_size(p.underline)
                    # ... but a kilo of sugar is no mini of the two-kilo bag, if it is
                    # the cheaper one by weight too.
                    cheaper = need is None and size and (p.price or 0) / size[1] <= per
                    if size and size[1] < usual * 0.6 and not cheaper:
                        size_penalty[p.id] = 5.0

        def package_cost(product: Product) -> float:
            return line_packages(line, product, spec.piece_g) * (product.price or 0)

        cost = package_cost

        def fit(product: Product) -> tuple[float, bool, float]:
            # Same cost: an offer beats the normal price, and more beats less.
            size = package_size(product.underline)
            return (
                cost(product) * (penalty.get(product.id, 1.0) + size_penalty.get(product.id, 0)),
                not product.is_advertised,
                -(size[1] if size else 0),
            )

        settings = self.store.settings
        if line.get("prefer") == "relevance":
            # Typed by a person ("letmælk"): only products named close to it,
            # then the lowest price per litre/kilo, so 1 L beats a 250 ml carton.
            best_fit = min(penalty.get(p.id, 1.0) for p in candidates)
            candidates = [p for p in candidates if penalty.get(p.id, 1.0) <= best_fit + 0.5]
            unit = next((p.compare_unit for p in candidates if p.compare_unit_price), None)

            def unit_cost(product: Product) -> float:
                if unit is None:
                    return product.price or 0
                if product.compare_unit == unit and product.compare_unit_price:
                    return product.compare_unit_price
                return math.inf  # cannot be compared per litre/kilo

            cost = unit_cost
            # min() keeps REMA's own order on ties.
            cheapest = min(candidates, key=lambda p: (cost(p), not p.is_advertised))
        else:
            cheapest = min(candidates, key=fit)
        # An organic alternative must be the same kind of product, not just organic.
        organic = [
            p
            for p in candidates
            if p.is_organic and penalty.get(p.id, 1.0) <= penalty.get(cheapest.id, 1.0) + 0.5
        ]
        best_organic = min(organic, key=fit) if organic else None
        chosen = cheapest
        if settings["organic"] == "only":
            if best_organic:
                chosen = best_organic
            else:
                line["note"] = "Ingen økologisk variant fundet"
        elif settings["organic"] == "prefer" and best_organic:
            limit = cost(cheapest) * (1 + settings["organic_max_extra_pct"] / 100)
            if cost(best_organic) <= limit + 0.001:
                chosen = best_organic
        return chosen, fit, candidates

    @staticmethod
    def _avis_priced(products: list[Product], offer: Offer) -> list[Product]:
        """The offer's products at its price, when the shop has no price for them yet.

        REMA ends the normal price before an offer starts and only shows the offer's
        at 02:00 on its first day: in between the product has none, but is sold.
        """
        if not offer.price:
            return products
        return [
            replace(p, price=offer.price, is_advertised=True)
            if not p.price and offer_covers(offer, p.id, p.name, p.underline, p.is_organic)
            else p
            for p in products
        ]

    async def _async_offered(
        self, offer: Offer | None, at: datetime | None
    ) -> list[Product] | None:
        """The very products an offer is for, as REMA has them (None: unknown).

        An empty list means REMA's webshop has none of them: a *partivare*,
        sold only in the shops.
        """
        if offer is None or not offer.product_ids:
            return None
        try:
            return await self.client.async_get_products(list(offer.product_ids), at)
        except RemaError:
            return None

    def _store_only(self, line: dict[str, Any], offer: Offer) -> bool:
        """Put an offer REMA's webshop doesn't have on the list as the avis has it.

        Tjek's name for it ("REMA 1000 laksefilet 600g") at the avis's price.
        Before the offer starts, its product is often not in REMA yet: it is
        looked up again when the list is sent (from 02:00 on the shopping day
        it is there, if REMA sells it online). If REMA still doesn't have it,
        it goes on the list as free text, like the webshop does with a
        *partivare*. Only when it is what the line asks for (no meatballs for
        kebab when the AI picked the wrong offer).
        """
        piece = in_offer(self._asked(line), offer.heading, offer_print(offer))
        if piece is None:
            return False
        label = offer.product_names[0] if len(offer.product_names) == 1 else f"{piece} (tilbud)"
        packages = avis_packages(
            line.get("amount"), line.get("unit"), offer, line_spec(line).piece_g
        )
        start = parse_time(offer.valid_from)
        started = (
            start is None or prices_from(start.astimezone(DANISH_TIME).date()) <= dt_util.utcnow()
        )
        line["avis_item"] = {
            "name": label,
            "underline": offer.quantity,
            "price": offer.price,
            "is_advertised": True,
            "product_ids": list(offer.product_ids or ()),
        }
        line["packages"] = packages
        line["cost"] = round(packages * offer.price, 2) if offer.price else None
        line["price_source"] = "avis"
        line["note"] = (
            "Partivare – kun i butikken, skrives på listen, som den står"
            if started
            else "Avisvare – REMA har den først, når tilbuddet starter; vælges, når listen sendes"
        )
        return True

    def _candidates(
        self,
        line: dict[str, Any],
        products: list[Product],
        query: str,
        require: Callable[[Product], bool] | None = None,
        offer: Offer | None = None,
        limit: int = 12,
    ) -> tuple[list[Product], dict[int, float]]:
        """Products that really are what the line asks for, and a price penalty
        for each (extra words in the name make a product a worse fit).

        With an avis offer, only the products that offer is for.
        """
        priced = [p for p in products[:limit] if p.price and (require is None or require(p))]
        asked = f"{line.get('name') or ''} {line.get('search') or ''}"
        # The shop's own category first: a product of another kind than the line
        # asks for is out (cup noodles for noodles, a can of pepper strips for a
        # fresh pepper, ground chili for a fresh one), and so is a product the
        # family said no to for this ingredient, or one the catalogue knows is
        # another thing ("skalotteløg" for løg).
        spec = line_spec(line)
        rejected = self._rejected(line)
        trusted: set[int] = set()
        kept: list[Product] = []
        for p in priced:
            if p.id in rejected or other_thing(spec, p.name):
                continue
            if variety_conflict(line.get("name") or "", p.name):
                continue  # yellow pepper for "rød peberfrugt", iceberg for romaine
            fits_kind = allowed(spec, p.department, p.category, p.name, p.underline)
            if fits_kind is False:
                continue
            if fits_kind and spec.entry is not None:
                trusted.add(p.id)
            kept.append(p)
        priced = kept
        # Words the line itself uses are no mark against a product ("light" when
        # the line says light), nor are the words the catalogue allows for the thing.
        neutral = (*(spec.entry.ok_words if spec.entry is not None else ()), *spec.asked)
        priced = [p for p in priced if herb_form_matches(asked, p.name, p.department, p.category)]
        if canned_tomatoes(asked):
            priced = [
                p
                for p in priced
                if canned_tomato_product(p.name, p.underline, p.department, p.category)
            ]
        asked_words = set(_tokens(asked))
        if "svinemørbrad" in asked_words:
            priced = [
                p
                for p in priced
                if name_fit(["mørbrad"], p.name)[0]
                and (
                    "svinemørbrad" in _tokens(p.name)
                    or set(_tokens(f"{p.name} {p.category or ''}")) & {"gris", "svin", "svinekød"}
                )
            ]
        if {"oksekød", "gryderet"} <= asked_words and query.lower() == "gullasch":
            priced = [
                p
                for p in priced
                if "oksekød" in _tokens(p.category or "")
                and (p.department or "").lower() in ("kød", "kød og fisk", "frost")
                and not set(_tokens(p.name)) & {"hakket", "fars", "hakkebøffer"}
            ]
        if "karrypulver" in asked_words:
            priced = [
                p
                for p in priced
                if "karrypulver" in _tokens(p.name)
                or (
                    "karry" in _tokens(p.name)
                    and (
                        set(_tokens(p.category or "")) & {"krydderi", "krydderier"}
                        or set(_tokens(p.name)) <= {"karry", "mild", "stærk", "madras", "økologisk"}
                    )
                )
            ]
        if line.get("stock_cubes"):
            priced = [
                p
                for p in priced
                if not (
                    ((size := package_size(p.underline)) and size[0] == "ml")
                    or set(_tokens(f"{p.name} {p.underline or ''}"))
                    & {"pulver", "fond", "flydende", "drikkeklar"}
                )
            ]
        if not priced:
            return [], {}
        words = [w for w in _tokens(query) if len(w) > 1 and w not in _NEUTRAL_WORDS]
        if not words:
            return [], {}
        fits = {p.id: name_fit(words, p.name, neutral) for p in priced}
        # Called by another of the catalogue's names for the thing ("GRANA PADANO"
        # for parmesan, "RØDSPÆTTEFILETER" for fiskefilet): as good as the word itself.
        called = {p.id for p in priced if _called(spec, p.name)}
        penalty = {
            p.id: fits[p.id][1] + kind_penalty(line, p, words, p.id in trusted, spec)
            for p in priced
        }
        if wanted_pct := _percents(asked):
            # "Creme fraiche 18%": the fat content asked for, when the shelf states one.
            for p in priced:
                has = _percents(f"{p.name} {p.underline or ''}")
                if has and not has & wanted_pct:
                    penalty[p.id] += 5.0

        head = head_word(query)
        if head:
            # The thing itself beats a product that only has the word as a qualifier
            # ("DADDELBAR, PEANUTS" for peanuts, "BOLLER I KARRY" for karry).
            for p in priced:
                if qualifier_only(p.name, head):
                    penalty[p.id] += 5.0
        if offer is not None:
            # The AI built the dish on this avis offer: only the product it is
            # for, and only if that is also what the line asks for - the thing
            # itself, not just "hakket" (an offer on minced beef, pork and veal or
            # chicken is beef for "hakket oksekød").
            fitting = [
                p
                for p in priced
                if fits[p.id][0]
                and (fits[p.id][0] == len(words) or not head or name_fit([head], p.name)[0])
                and self._named_like(line, p, words, spec)
                and offer_covers(offer, p.id, p.name, p.underline, p.is_organic)
            ]
            return (self._free_from(fitting), penalty) if fitting else ([], penalty)

        best = max(fit[0] for fit in fits.values())
        relevant = [p for p in priced if (best and fits[p.id][0] == best) or p.id in called]
        if best < len(words) and head:
            # Only some of the words fit: the one the thing is (the last before
            # "med", "uden" ...) must be among them - "grønne bønner" is never
            # "grønne druer", but "laksefilet med skind" may be "LAKSEFILET".
            relevant = [p for p in relevant if p.id in called or name_fit([head], p.name)[0]]
        if not relevant or (line.get("prefer") == "relevance" and best < len(words)):
            # Nothing is called what we searched for. Typed by a person: every
            # word must fit, or "kage til Anna" could become anything with "ana"
            # in it. Free text is the safe answer.
            return [], penalty
        # "Laksefilet" searched as "laks": products that are what the line is
        # called (or what the catalogue calls it) beat the rest (salmon fillet,
        # not salmon in pastry; vanilla ice cream, not the cheapest ice).
        named = [
            w for w in _tokens(line.get("name") or "") if len(w) > 1 and w not in _NEUTRAL_WORDS
        ]
        full = {
            p.id
            for p in relevant
            if named and named != words and name_fit(named, p.name)[0] == len(named)
        }
        if not full:
            full = called or {p.id for p in relevant if fits[p.id][0] == len(words)}
        # "Fettuccine spinat pasta": the pasta that is fettuccine with spinach beats
        # the cheapest pasta, when the shop has it.
        if extra := distinguishing_words(str(line.get("name") or ""), spec):
            named_so = {p.id for p in relevant if is_named(extra, f"{p.name} {p.underline or ''}")}
            if named_so:
                full = (full & named_so) or named_so
        if full and len(full) < len(relevant):
            for p in relevant:
                if p.id not in full:
                    penalty[p.id] = penalty.get(p.id, 1.0) + 5.0
        # Stay in the department of the best-fitting product (fish, not cold
        # cuts), unless the catalogue vouches for the product's kind (the
        # freezer's chicken legs are chicken legs).
        anchor = min(relevant, key=lambda p: penalty.get(p.id, 1.0)).department
        relevant = [p for p in relevant if p.department == anchor or p.id in trusted] or relevant
        return self._free_from(relevant), penalty

    @staticmethod
    def _named_like(line: dict[str, Any], product: Product, words: list[str], spec: Spec) -> bool:
        """An offer's product must also be what the line is called: "Mini-baguettes"
        searched as "brød" is not the Schulstad offer's sødmælksbrød."""
        named = [
            w
            for w in _tokens(ingredient_name(str(line.get("name") or "")))
            if len(w) > 2 and w not in _NEUTRAL_WORDS and w not in _DESCRIBING
        ]
        if not named or set(named) <= set(words):
            return True
        return bool(name_fit(named, product.name)[0]) or _called(spec, product.name)

    def _free_from(self, relevant: list[Product]) -> list[Product]:
        """Prefer gluten-free / lactose-free products when the family needs them."""
        for allergy in self.store.settings["allergies"]:
            if free := [
                p for p in relevant if says_free(allergy, p.name, p.underline, *(p.labels or []))
            ]:
                relevant = free
        return relevant

    async def _async_match_on_day(
        self, line: dict[str, Any], at: datetime | None, offer: Offer | None
    ) -> None:
        """Match a line on the day it is bought: a thursday offer's line on thursday."""
        day = line.get("buy_from")
        await self._async_match(line, noon(date.fromisoformat(day)) if day else at, offer)
        if offer is None:
            return
        if day and not self._bought_on_offer(line, offer):
            # The dish was built on a thursday offer, but the product chosen isn't it
            # (the family's organic eggs, not the avis's skrabeæg): bought and
            # priced on the shopping day like the rest.
            line["buy_from"] = None
            await self._async_match(line, at, offer)
        await self._async_settle_offer(line, at, offer)

    async def _async_settle_offer(
        self, line: dict[str, Any], at: datetime | None, offer: Offer
    ) -> None:
        """The avis's price on a line bought on its offer; one that isn't is matched as
        any other line, and no longer called the avis's (``offer_missed``)."""
        line.pop("offer_missed", None)
        self._avis_price(line, offer)
        if not self.prices or line.get("must_have") or self._bought_on_offer(line, offer):
            return
        if not line.get("product_id") and not line.get("remembered"):
            await self._async_match(line, at)
        line["offer_missed"] = True

    async def async_rematch_all(self, plan_id: str) -> dict[str, Any]:
        """Find every unsent item of a plan again, with the matching as it is now.

        The dishes stay. What the family chose, kept, left out or moved to another
        shop stays too; the rest is read again from its words (one line per
        thing), matched, priced and, when still not sure, looked for in Bilka.
        """
        async with self._send_lock:
            plan = self.store.get_plan(plan_id)
            if plan is None:
                raise _invalid("plan_not_found")
            fixed = (
                "sent", "bought", "must_have", "added", "buy_at", "reviewed", "skipped", "chain_only",
            )  # fmt: skip
            todo = [
                line
                for line in plan["shopping"]
                if not any(line.get(key) for key in fixed)
                # A product is chosen when it is on the line; a linked one that wasn't found
                # while the shop was down is looked for again.
                and not (line.get("product_id") and line.get("product"))
            ]
            lost = [x for x in plan["shopping"] if x not in todo and is_lost(x)]
            for line in todo:
                line.pop("key", None)  # read again by today's catalogue
                line["search"] = ingredient_name(str(line.get("search") or line["name"]))
                apply_spec(line)
            kept = merge_lines(todo, plan.get("days") or [])
            gone = {id(line) for line in todo} - {id(line) for line in kept}
            plan["shopping"] = [line for line in plan["shopping"] if id(line) not in gone]
            await self._async_find_again(plan, [*kept, *lost])
            await self._async_ai_choices(plan)
            await self._async_next_shops(plan)
            plan["total"] = plan_total(plan["shopping"])
            plan["over_budget"] = bool(plan.get("budget")) and plan["total"] > plan["budget"]
            plan["rematched_at"] = dt_util.utcnow().isoformat()
            await self.store.async_save()
            self._notify()
            return plan

    async def _async_find_again(self, plan: dict[str, Any], lines: list[dict[str, Any]]) -> None:
        """Match lines as when the plan was made, with the offers they are built on."""
        offers = await self._async_plan_offers(plan, lines)
        at = self.price_time(date.fromisoformat(plan["start_date"]))
        semaphore = asyncio.Semaphore(SEARCH_CONCURRENCY)

        async def match(line: dict[str, Any]) -> None:
            async with semaphore:
                offer = offers.get(str(line.get("offer_name") or ""))
                await self._async_match_on_day(line, at, offer)

        await asyncio.gather(*(match(line) for line in lines))

    async def _async_plan_offers(
        self, plan: dict[str, Any], lines: list[dict[str, Any]]
    ) -> dict[str, Offer]:
        """The avis offers the lines are built on, by heading, with their products."""
        catalog_id = (plan.get("catalog") or {}).get("id")
        wanted = {line["offer_name"] for line in lines if line.get("offer_name")}
        if not catalog_id or not wanted:
            return {}
        try:
            offers = await self.client.async_get_offers(catalog_id)
            found = await self.client.async_get_offer_products(
                [o for o in offers if o.heading in wanted]
            )
        except RemaError as err:
            _LOGGER.debug("The plan's offers could not be read: %s", err)
            return {}
        return {offer.heading: offer for offer in found}

    @staticmethod
    def _bought_on_offer(line: dict[str, Any], offer: Offer) -> bool:
        """Is what the line buys the offer's product (or the avis's own item)?"""
        if line.get("avis_item"):
            return True
        product = line.get("product")
        if not product:
            return True  # the offer itself, as free text: its day still holds
        return offer_covers(
            offer,
            product.get("id"),
            product.get("name") or "",
            product.get("underline"),
            bool(product.get("is_organic")),
        )

    @staticmethod
    def _avis_price(line: dict[str, Any], offer: Offer | None) -> None:
        """Use the avis's price for a line built on an offer REMA doesn't show yet.

        REMA only has an offer's price once it takes effect (02:00 on its first
        day), so a plan made before that would otherwise get the normal price.
        """
        product = line.get("product")
        if not offer or not offer.price or not product:
            return
        if product.get("price") and product["price"] <= offer.price:
            return  # REMA already has the offer, or its own price is lower anyway
        if not offer_covers(
            offer,
            product.get("id"),
            product.get("name") or "",
            product.get("underline"),
            bool(product.get("is_organic")),
        ):
            return  # another product than the one on offer
        product["normal_price"] = product.get("price")
        product["price"] = offer.price
        product["is_advertised"] = True
        line["cost"] = round(line["packages"] * offer.price, 2)
        line["price_source"] = "avis"

    @staticmethod
    def _apply(line: dict[str, Any], product: Product, packages: int) -> None:
        line["packages"] = packages
        line["cost"] = round(packages * (product.price or 0), 2)
        line["product"] = {
            "id": product.id,
            "name": product.name,
            "underline": product.underline,
            **({"labels": product.labels} if product.labels else {}),
            "price": product.price,
            "normal_price": product.normal_price,
            "is_advertised": product.is_advertised,
            "is_campaign": product.is_campaign,
            "is_organic": product.is_organic,
            "image": product.image,
            "department": product.department,
            "category": product.category,
            "labels": product.labels,
        }
