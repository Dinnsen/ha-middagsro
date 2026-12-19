"""REMA 1000's recipes, kept in Home Assistant: every dinner recipe with its products.

REMA links every ingredient of its recipes to one of its products. The catalogue
reads all of REMA's dinner recipes, a page a minute so REMA is never pressed,
and keeps them on this Home Assistant (nothing of REMA's is copied anywhere
else). The first time it is four pages a minute, and each can be used as soon as
it is read: a new family has dinners to plan from in minutes, not in an hour. It is
read again once a week, so the products are REMA's current ones.

A recipe is *ready* when every ingredient that is bought has a product: then a
plan can use it without anyone checking its items.
"""

from __future__ import annotations

import asyncio
import copy
from datetime import datetime, timedelta
import logging
from typing import TYPE_CHECKING, Any

from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.event import async_call_later, async_track_time_interval
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .api import RemaError, parse_time
from .const import DOMAIN
from .linking import links
from .recipes import recipe_minutes
from .rema_recipes import (
    VEGETARIAN_TAG,
    _ingredients,
    _product,
    _tags,
    current_price,
    image_url,
    to_recipe,
)

if TYPE_CHECKING:
    from collections.abc import Callable

    from .api import RemaClient

_LOGGER = logging.getLogger(__name__)

STORE_VERSION = 1
# The categories read: together they hold REMA's dinners (a recipe in several is
# read once). Aftensmad first, in REMA's order of popularity.
SWEEP_TAGS = (
    "6mjo9YHow8fdXyG4LhmHoK",  # Aftensmad
    "13gnXZJQl6zEqH0Qnse3W5",  # Nem hverdagsmad
    "lw0hPueEJErVe4xopoDEy",  # Mad for børn
    "2rdeKY4498Ma5tPsizr0Er",  # Kødfri
    "7yfezsL41ufC4kYdHXjN8d",  # Fisk & skaldyr
)
PER_PAGE = 20
MAX_PAGES = 60  # per category: REMA has about 19 pages of dinners
PAGE_PAUSE = 60.0  # seconds between two pages
FIRST_PAUSE = 15.0  # ... the first time, when there is nothing to plan from yet
SOME = 40  # ready recipes a week can be made of, before all are read
SWEEP_EVERY = timedelta(days=7)
CHECK_EVERY = timedelta(hours=12)
FIRST_CHECK = 300  # seconds after start, so Home Assistant is up first
FIRST_READ = 20  # ... when nothing was ever read
RETRY_FIRST = 600  # ... and again this soon when the first read stopped


def entry_from(entity: dict[str, Any], rank: int, now: datetime) -> dict[str, Any] | None:
    """What the catalogue keeps of one of REMA's recipes."""
    fields = entity.get("fields") or {}
    slug, title = fields.get("slug"), str(fields.get("title") or "").strip()
    if not slug or not title:
        return None
    form = fields.get("customForm") or {}
    prices: dict[str, list[dict[str, Any]]] = {}
    ready = True
    for item in _ingredients(entity):
        digital, active = _product(item)
        if item.get("isExcludedFromShoppingList") or digital.get("is_basic_ingredient"):
            continue
        if not active.get("id"):
            ready = False
            continue
        prices[str(active["id"])] = [
            {k: p.get(k) for k in ("price", "is_advertised", "starting_at", "ending_at")}
            for p in active.get("prices") or []
            if isinstance(p, dict)
        ]
    recipe = to_recipe(entity)
    recipe.pop("id", None)
    tags = _tags(entity)
    return {
        "slug": str(slug),
        "title": title[:300],
        "image": image_url(fields.get("image"), 480),
        "servings": int((form.get("servings") or {}).get("amount") or 0) or None,
        "total_minutes": recipe["total_minutes"] or None,
        "time_about": bool(recipe.get("time_about")),
        "tags": [str((t.get("fields") or {}).get("title") or "") for t in tags][:6],
        "tag_ids": [str(t.get("id")) for t in tags if t.get("id")],
        "vegetarian": any(t.get("id") == VEGETARIAN_TAG for t in tags),
        "rank": rank,
        "ready": ready and bool(recipe["ingredients"]),
        "recipe": recipe,
        "prices": prices,
        "seen": now.isoformat(),
    }


def card(entry: dict[str, Any], now: datetime, ready: bool | None = None) -> dict[str, Any]:
    """A recipe card, priced now (as rema_recipes.summary has it); ``ready`` as the
    family's pantry and their own links have it."""
    on_offer = 0
    cost = 0.0
    for prices in entry.get("prices", {}).values():
        price, offer = current_price({"prices": prices}, now)
        on_offer += offer
        cost += price or 0
    return {
        "slug": entry["slug"],
        "title": entry["title"],
        "image": entry.get("image"),
        "servings": entry.get("servings"),
        "total_minutes": entry.get("total_minutes"),
        "time_about": bool(entry.get("time_about")),
        "tags": entry.get("tags", []),
        "vegetarian": bool(entry.get("vegetarian")),
        "ingredients": len(entry["recipe"].get("ingredients") or []),
        "on_offer": on_offer,
        "cost": round(cost, 2),
        "ready": bool(entry.get("ready")) if ready is None else ready,
    }


def _words(entry: dict[str, Any]) -> str:
    names = " ".join(str(i.get("name") or "") for i in entry["recipe"].get("ingredients") or [])
    return f"{entry['title']} {names}".lower()


class RemaRecipeCatalog:
    """All of REMA's dinner recipes, read slowly and kept here."""

    def __init__(self, hass: HomeAssistant, entry_id: str, client: RemaClient) -> None:
        """Initialize."""
        self.hass = hass
        self.client = client
        self._store: Store[dict[str, Any]] = Store(
            hass, STORE_VERSION, f"{DOMAIN}.{entry_id}.rema_recipes"
        )
        self.recipes: dict[str, dict[str, Any]] = {}
        self.swept: str | None = None  # when the last whole read finished (ISO)
        self.running = False
        self.pages = 0  # pages read in the running sweep
        self._task: asyncio.Task[None] | None = None
        self._unsubs: list[Callable[[], None]] = []
        self.pause = PAGE_PAUSE
        self._check: Callable[[Any], None] | None = None
        self.error: str | None = None  # why the last read stopped, if it did
        # Told when REMA's recipes were read again ({slug: recipe}): kept_links.refresh_rema.
        self.refreshed: Callable[[dict[str, dict[str, Any]]], int] = lambda _fresh: 0
        # The family's own products for an ingredient of a recipe ("Gem"): slug ->
        # ingredient name -> {product, basic, exact}. Kept when the recipes are read again.
        self.links: dict[str, dict[str, dict[str, Any]]] = {}
        self.pantry_of: Callable[[], str] = lambda: ""  # the family's basic items

    async def async_load(self) -> None:
        """Load what was read before."""
        data = await self._store.async_load() or {}
        self.recipes = {
            str(slug): entry
            for slug, entry in (data.get("recipes") or {}).items()
            if isinstance(entry, dict) and isinstance(entry.get("recipe"), dict)
        }
        for entry in self.recipes.values():
            if not entry.get("total_minutes"):
                # Read before times were worked out from the steps.
                total, about = recipe_minutes(entry["recipe"])
                entry.update(total_minutes=total or None, time_about=about)
                entry["recipe"].update(total_minutes=total, time_about=about)
        self.swept = data.get("swept") if isinstance(data.get("swept"), str) else None
        self.links = {
            str(slug): {str(k): v for k, v in found.items() if isinstance(v, dict)}
            for slug, found in (data.get("links") or {}).items()
            if isinstance(found, dict)
        }

    async def _async_save(self) -> None:
        await self._store.async_save(
            {"recipes": self.recipes, "swept": self.swept, "links": self.links}
        )

    def ingredients(self, entry: dict[str, Any]) -> list[dict[str, Any]]:
        """A recipe's ingredients with the family's own links on them."""
        own = self.links.get(entry["slug"]) or {}
        out = []
        for item in entry["recipe"].get("ingredients") or []:
            change = own.get(str(item.get("name") or "").lower())
            if change is None:
                out.append(item)
                continue
            merged = {k: v for k, v in item.items() if k not in ("product", "basic", "exact")}
            merged.update({k: v for k, v in change.items() if v})
            out.append(merged)
        return out

    def is_ready(self, entry: dict[str, Any]) -> bool:
        """Does every item that is bought have a product, by the family's pantry? Ready
        by REMA (an item without a product is one REMA leaves off the list) is ready,
        unless the family changed its items."""
        if entry.get("ready") and entry["slug"] not in self.links:
            return True
        return bool(links({"ingredients": self.ingredients(entry)}, self.pantry_of())["ready"])

    async def async_save_links(self, slug: str, ingredients: list[Any]) -> None:
        """Keep the family's products for a recipe's ingredients (where they differ
        from REMA's), so the recipe is theirs as they linked it."""
        entry = self.recipes.get(slug)
        if entry is None:
            return
        base = {
            str(i.get("name") or "").lower(): i for i in entry["recipe"].get("ingredients") or []
        }
        own: dict[str, dict[str, Any]] = {}
        for item in ingredients:
            if not isinstance(item, dict):
                continue
            name = str(item.get("name") or "").lower()
            if name not in base:
                continue
            product = item.get("product") if isinstance(item.get("product"), dict) else None
            change = {
                "product": product,
                "basic": bool(item.get("basic")),
                "exact": bool(item.get("exact")),
            }
            old = base[name]
            same = (
                (product or {}).get("id") == (old.get("product") or {}).get("id")
                and change["basic"] == bool(old.get("basic"))
                and not change["exact"]
            )
            if not same:
                own[name] = change
        if own:
            self.links[slug] = own
        else:
            self.links.pop(slug, None)
        await self._async_save()

    @property
    def complete(self) -> bool:
        """Has every recipe been read at least once?"""
        return self.swept is not None and bool(self.recipes)

    def status(self) -> dict[str, Any]:
        """For the panel: how many, how many ready, and when; and where a new family is
        (``state``): "none" (the shop has no recipes), "waiting" (nothing read yet),
        "some" (being read the first time, enough to plan from) or "all"."""
        ready = sum(1 for e in self.recipes.values() if self.is_ready(e))
        if not getattr(self.client, "has_prices", False):
            state = "none"
        elif self.complete:
            state = "all"
        else:
            state = "some" if ready >= SOME else "waiting"
        return {
            "count": len(self.recipes),
            "ready": ready,
            "swept": self.swept,
            "running": self.running,
            "pages": self.pages,
            "state": state,
            "error": self.error,
        }

    def progress(self) -> dict[str, Any] | None:
        """For every push to the panel: how far the first read is; None when it is done
        or there is nothing to read (then the panel has nothing to say about it)."""
        if self.complete or not getattr(self.client, "has_prices", False):
            return None
        return self.status()

    def due(self, now: datetime | None = None) -> bool:
        """Is it time to read REMA's recipes again?"""
        last = parse_time(self.swept) if self.swept else None
        return last is None or (now or dt_util.utcnow()) - last >= SWEEP_EVERY

    @callback
    def async_start(self) -> None:
        """Read the recipes now and then, when a REMA account is there to read them."""
        if not getattr(self.client, "has_prices", False):
            return  # another shop: REMA's recipes need a REMA account

        @callback
        def check(_now: Any = None) -> None:
            if self.due() and not self.running:
                self._task = self.hass.async_create_background_task(
                    self.async_sweep(), f"{DOMAIN} REMA recipes"
                )

        self._check = check
        self._unsubs.append(
            async_call_later(self.hass, FIRST_CHECK if self.recipes else FIRST_READ, check)
        )
        self._unsubs.append(async_track_time_interval(self.hass, check, CHECK_EVERY))

    @callback
    def async_stop(self) -> None:
        """Stop reading (on unload)."""
        for unsub in self._unsubs:
            unsub()
        self._unsubs.clear()
        if self._task and not self._task.done():
            self._task.cancel()

    async def async_sweep(self) -> None:
        """Read every dinner recipe, a page at a time with a pause between pages."""
        self.running, self.pages, self.error = True, 0, None
        first = not self.complete
        seen: dict[str, dict[str, Any]] = {}
        try:
            for tag in SWEEP_TAGS:
                page, last = 1, 1
                while page <= min(last, MAX_PAGES):
                    if self.pages:
                        await asyncio.sleep(min(self.pause, FIRST_PAUSE) if first else self.pause)
                    data = await self.client.async_get_recipes(
                        tag=tag, page=page, per_page=PER_PAGE, sort="-popularity"
                    )
                    self.pages += 1
                    now = dt_util.utcnow()
                    for entity in data.get("data") or []:
                        if not isinstance(entity, dict):
                            continue
                        entry = entry_from(entity, len(seen), now)
                        if entry is not None and entry["slug"] not in seen:
                            seen[entry["slug"]] = entry
                    if first:
                        self.recipes = {**self.recipes, **seen}  # a plan can use them now
                    pagination = (data.get("meta") or {}).get("pagination") or {}
                    last = int(pagination.get("last_page") or page)
                    page += 1
        except RemaError as err:
            _LOGGER.info("REMA's recipes could not be read (tried again later): %s", err)
            self.error = str(err) or err.__class__.__name__
            if first and self._check is not None:
                self._unsubs.append(async_call_later(self.hass, RETRY_FIRST, self._check))
            return
        finally:
            self.running = False
        if not seen:
            return
        # A recipe REMA took down is gone here too.
        self.recipes = seen
        self.swept = dt_util.utcnow().isoformat()
        await self._async_save()
        self.refreshed({slug: self.recipe(slug) or {} for slug in seen})
        _LOGGER.info("Read %d of REMA's recipes (%d ready)", len(seen), self.status()["ready"])

    def page(
        self, tag: str | None, page: int, query: str | None, per_page: int = PER_PAGE
    ) -> dict[str, Any] | None:
        """A page of cards from the catalogue, as REMA's API would give it; None
        when the catalogue can't answer it (not read yet, a category it skips)."""
        if not self.complete or (tag and tag not in SWEEP_TAGS):
            return None
        entries = sorted(self.recipes.values(), key=lambda e: e.get("rank", 0))
        if tag:
            entries = [e for e in entries if tag in e.get("tag_ids", [])]
        if query:
            words = query.lower().split()
            entries = [e for e in entries if all(w in _words(e) for w in words)]
        total = len(entries)
        last = max(1, -(-total // per_page))
        now = dt_util.utcnow()
        chunk = entries[(page - 1) * per_page : page * per_page]
        return {
            "recipes": [card(e, now, self.is_ready(e)) for e in chunk],
            "page": page,
            "last_page": last,
            "total": total,
        }

    def recipe(self, slug: str) -> dict[str, Any] | None:
        """One recipe in the collection's shape (not saved), if the catalogue has it."""
        entry = self.recipes.get(slug)
        if entry is None:
            return None
        recipe: dict[str, Any] = copy.deepcopy(entry["recipe"])
        recipe["ingredients"] = copy.deepcopy(self.ingredients(entry))
        recipe["id"] = None
        return recipe
