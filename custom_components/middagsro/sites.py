"""Recipes from the Danish recipe sites the family chooses (Valdemarsro, Madens Verden ...).

The sites are searched by their sitemaps: every recipe's address, whose last part
is its name ("kylling-i-cremet-parmesan-og-hvidloegssauce"). A search matches the
words of that name, so nothing but the sitemaps is read until a recipe is opened -
then its page is read like a link the family pasted (the recipe data most sites
have).

For a plan, dishes are looked for by the week's main offers and the season, at most
six new pages each time (``async_candidates``). We are a guest there: two pages at a
time from a site, what was read is kept here for a month, a page without a recipe is
remembered, and each site's robots.txt is respected. What is read stays on this Home
Assistant, with a link to the page it is from.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass, field
from datetime import date, timedelta
import html
import logging
import re
import time
from typing import TYPE_CHECKING, Any
from urllib.parse import urljoin, urlparse

import aiohttp

from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import DOMAIN
from .dish_words import is_dinner_address, search_words, spare_words, week_turn
from .dishes import food_conflicts, matches_any
from .kept_links import async_check, async_link, open_items, price, put
from .matching import choice_key
from .recipe_lines import guess_servings
from .recipe_page import async_read, page_links, page_title
from .recipes import (
    HEADERS,
    async_fetch_page,
    async_read_body,
    clean_recipe,
    disliked_names,
    page_session,
    parse_recipe_page,
)
from .safety import recipe_conflicts

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant

    from .api import Catalog, Offer
    from .mealplan import MealPlanner

_LOGGER = logging.getLogger(__name__)

CACHE_SECONDS = 24 * 3600
LISTED_SECONDS = 7 * 24 * 3600  # a site read by its category pages: many pages, so once a week
RETRY_SECONDS = 1800  # when a sitemap could not be read
TITLE_LIMIT = 300_000  # bytes of a page read for its title
TITLE_TIMEOUT = aiohttp.ClientTimeout(total=10)
SITEMAP_LIMIT = 15_000_000  # bytes of one sitemap file
MAX_SITEMAPS = 40  # files of one site
MAX_LISTINGS = 150  # category pages of a site without its recipes in the sitemaps
LISTING_LIMIT = 2_000_000
AT_A_TIME = 2  # pages read from a site at the same time
PAGE_OF_HITS = 10  # hits shown at a time: only their titles are read
TIMEOUT = aiohttp.ClientTimeout(total=30)
# What was read is kept: a recipe a month, a page without one longer, one that failed a day.
KEEP_PAGE, KEEP_EMPTY, KEEP_FAILED = timedelta(days=30), timedelta(days=90), timedelta(days=1)
KEEP_LINKS = timedelta(days=7)
MAX_PAGES = 400
STORES = ("recipe_pages", "recipe_sites")  # what is kept on disk
# For a plan: new pages read, and how long it waits for the sites in all.
NEW_PAGES = 6
NEW_ALONE = 18  # ... in a shop without products, where the sites are all the recipes there are
PLAN_SECONDS = 60
MAX_OPEN = 2  # items without a sure product a recipe may have and still be offered


@dataclass(frozen=True, slots=True)
class Site:
    """A recipe site."""

    id: str
    name: str
    base: str
    # What a recipe's address looks like (others are articles, categories ...).
    recipe: str = r"^/[a-z0-9-]+/?$"
    # Sitemaps with these words are not recipes.
    skip_maps: tuple[str, ...] = ("page", "category", "tag", "author", "attachment", "media")
    # Category pages that list the recipes, for a site whose sitemaps don't have them.
    listing: str | None = None


SITES: dict[str, Site] = {
    site.id: site
    for site in (
        Site("valdemarsro", "Valdemarsro", "https://www.valdemarsro.dk"),
        Site("madensverden", "Madens Verden", "https://madensverden.dk"),
        Site("louisesmadblog", "Louises madblog", "https://www.louisesmadblog.dk"),
        Site("dkkogebogen", "DK-kogebogen", "https://www.dk-kogebogen.dk", r"^/opskrifter/\d+/[a-z0-9-]+/?$",
             listing=r"^/retter/(?:hovedretter|suppe)/[a-z0-9-]+/?$"),
        Site("arla", "Arla", "https://www.arla.dk", r"^/opskrifter/[a-z0-9-]+/?$"),
    )
}  # fmt: skip

# Not recipes, whatever the address looks like.
_NOT_RECIPES = re.compile(
    r"madplan|indkoebsliste|guide|tips|konkurrence|nyhedsbrev|om-mig|kontakt|inspiration"
)
# Link texts that are not a recipe's name.
_GENERIC = re.compile(r"(?i)^(se|læs) (mere|opskrift)|^opskrift(en)?$|^klik")
_DANISH = str.maketrans({"æ": "ae", "ø": "oe", "å": "aa", "é": "e", "ü": "u", "ö": "oe", "ä": "ae"})
_BACK = ((r"oe", "ø"), (r"aa", "å"), (r"ae", "æ"))


def ascii_words(text: str) -> list[str]:
    """Words as a site writes them in an address: æ is ae, ø oe, å aa."""
    return re.findall(r"[a-z0-9]+", text.lower().translate(_DANISH))


def title_from_slug(slug: str) -> str:
    """ "kylling-i-hvidloegssauce" -> "Kylling i hvidløgssauce" (a fair guess at the title)."""
    words = []
    for part in slug.strip("/").split("-"):
        word = part
        for plain, danish in _BACK:
            word = word.replace(plain, danish)
        words.append(word)
    text = " ".join(w for w in words if w)
    return text[:1].upper() + text[1:]


@dataclass(slots=True)
class _Index:
    """A site's recipes: (address, words of its name, title)."""

    recipes: list[tuple[str, frozenset[str], str]] = field(default_factory=list)
    disallowed: list[str] = field(default_factory=list)
    loaded: float = 0.0
    failed: int = 0  # sitemaps that could not be read
    keep: int = CACHE_SECONDS

    def fresh(self) -> bool:
        """Read recently enough (sooner again when a sitemap failed)."""
        keep = self.keep if self.recipes and not self.failed else RETRY_SECONDS
        return time.monotonic() - self.loaded < keep


def _named(url: str, title: str = "") -> tuple[str, frozenset[str], str]:
    """A recipe in an index, by its address and (when it is known) its title."""
    slug = ([part for part in urlparse(url).path.split("/") if part] or [""])[-1]
    words = frozenset(ascii_words(slug)) | frozenset(ascii_words(title))
    return (url, words, title or title_from_slug(slug))


class _Kept:
    """What was read from the sites, kept on disk and shared by the accounts: the pages
    ({address: {at, recipe, failed, linked}}) and the sites' indexes."""

    def __init__(self, hass: HomeAssistant) -> None:
        self._pages_store: Store[dict[str, Any]] = Store(hass, 1, f"{DOMAIN}.{STORES[0]}")
        self._index_store: Store[dict[str, Any]] = Store(hass, 1, f"{DOMAIN}.{STORES[1]}")
        self._lock = asyncio.Lock()
        self._loaded = False
        self.pages: dict[str, dict[str, Any]] = {}
        self.indexes: dict[str, _Index] = {}
        self.titles: dict[str, str] = {}

    async def async_load(self) -> None:
        """Read what was kept, once."""
        async with self._lock:
            if self._loaded:
                return
            self._loaded = True
            data = await self._pages_store.async_load() or {}
            for url, page in (data.get("pages") or {}).items():
                if isinstance(page, dict) and site_of(str(url)) is not None:
                    self.pages.setdefault(str(url), page)
            data = await self._index_store.async_load() or {}
            now = dt_util.utcnow()
            for site_id, kept in (data.get("sites") or {}).items():
                read = dt_util.parse_datetime(str(kept.get("at") or ""))
                if site_id not in SITES or site_id in self.indexes or read is None:
                    continue
                age = max(0.0, (now - read).total_seconds())
                self.indexes[site_id] = _Index(
                    [_named(str(url), str(title)) for url, title in kept.get("recipes") or []],
                    [str(rule) for rule in kept.get("disallowed") or []],
                    time.monotonic() - age,
                    0,
                    int(kept.get("keep") or CACHE_SECONDS),
                )

    def page(self, url: str) -> dict[str, Any] | None:
        """What was read of a page, if it is recent enough to use."""
        page = self.pages.get(url)
        read = dt_util.parse_datetime(str((page or {}).get("at") or ""))
        if page is None or read is None:
            return None
        keep = (
            KEEP_FAILED if page.get("failed") else KEEP_PAGE if page.get("recipe") else KEEP_EMPTY
        )
        return page if dt_util.utcnow() - read < keep else None

    def put(self, url: str, recipe: dict[str, Any] | None, failed: bool = False) -> None:
        """Remember a page: its recipe, that it has none, or that it could not be read."""
        self.pages.pop(url, None)
        self.pages[url] = {"at": dt_util.utcnow().isoformat(), "recipe": recipe}
        if failed:
            self.pages[url]["failed"] = True
        while len(self.pages) > MAX_PAGES:
            del self.pages[next(iter(self.pages))]

    async def async_save_pages(self) -> None:
        """Keep the pages (not those that failed: they may be there after a restart)."""
        pages = {url: page for url, page in self.pages.items() if not page.get("failed")}
        await self._pages_store.async_save({"pages": pages})

    async def async_save_indexes(self) -> None:
        """Keep the indexes that were read whole."""
        now, at = time.monotonic(), dt_util.utcnow()
        await self._index_store.async_save(
            {
                "sites": {
                    site_id: {
                        "at": (at - timedelta(seconds=now - index.loaded)).isoformat(),
                        "keep": index.keep,
                        "disallowed": index.disallowed,
                        "recipes": [[url, title] for url, _, title in index.recipes],
                    }
                    for site_id, index in self.indexes.items()
                    if index.recipes and not index.failed
                }
            }
        )


def _kept(hass: HomeAssistant) -> _Kept:
    key = f"{DOMAIN}_recipe_pages"
    if key not in hass.data:
        hass.data[key] = _Kept(hass)
    kept: _Kept = hass.data[key]
    return kept


def _locs(text: str) -> list[str]:
    """The addresses in a sitemap."""
    out = []
    for part in text.split("<loc>")[1:]:
        value = part[:2000].partition("</loc>")[0].strip()
        out.append(html.unescape(value.removeprefix("<![CDATA[").removesuffix("]]>").strip()))
    return out


def _find(indexes: list[tuple[str, _Index]], words: list[str]) -> list[tuple[str, str, str]]:
    """The recipes whose name has every word: (site, address, title), best first, a few
    from each site in turn, so one big site doesn't fill the list."""
    hits: list[tuple[int, int, int, int, str, str, str]] = []
    for order, (site_id, index) in enumerate(indexes):
        mine = []
        for url, name_words, title in index.recipes:
            if all(any(q in w for w in name_words) for q in words):
                # Exact words first, then short names (the dish itself, not a variant).
                mine.append((-sum(q in name_words for q in words), len(name_words), url, title))
        mine.sort(key=lambda h: h[:2])
        hits += [(n // 4, h[0], h[1], order, site_id, h[2], h[3]) for n, h in enumerate(mine)]
    hits.sort(key=lambda h: h[:4])
    return [(site_id, url, title) for *_, site_id, url, title in hits]


class RecipeSites:
    """Search the chosen sites, and read a recipe from one of them."""

    def __init__(self, hass: HomeAssistant) -> None:
        """Initialize."""
        self.hass = hass
        self.kept = _kept(hass)
        self._loading: dict[str, asyncio.Task[_Index]] = {}
        self._gates: dict[str, asyncio.Semaphore] = {}

    @property
    def _indexes(self) -> dict[str, _Index]:
        return self.kept.indexes

    def _gate(self, url: str) -> asyncio.Semaphore:
        """Two pages at a time from each site."""
        host = (urlparse(url).hostname or "").removeprefix("www.")
        return self._gates.setdefault(host, asyncio.Semaphore(AT_A_TIME))

    def status(self) -> dict[str, dict[str, Any]]:
        """What is known of each site: how many recipes, and whether it can't be read."""
        return {
            site_id: {"count": len(index.recipes), "failed": bool(index.failed)}
            for site_id, index in self._indexes.items()
        }

    async def _get(self, url: str, limit: int = SITEMAP_LIMIT) -> str:
        session = page_session(self.hass)
        async with session.get(
            url, headers={**HEADERS, "Accept": "*/*"}, timeout=TIMEOUT, allow_redirects=True
        ) as resp:
            if resp.status >= 400:
                raise aiohttp.ClientError(f"HTTP {resp.status}")
            return await async_read_body(resp, limit)

    async def _robots(self, site: Site) -> tuple[list[str], list[str]]:
        """(sitemaps, disallowed paths) from the site's robots.txt."""
        try:
            text = await self._get(f"{site.base}/robots.txt", 200_000)
        except (aiohttp.ClientError, TimeoutError):
            return [], []
        maps: list[str] = []
        disallowed: list[str] = []
        applies = False
        agents = False  # in a run of User-agent lines: one group for all of them
        for raw_line in text.splitlines():
            line = raw_line.split("#")[0].strip()
            key, _, value = line.partition(":")
            key, value = key.strip().lower(), value.strip()
            if key == "sitemap" and value:
                maps.append(value)
            elif key == "user-agent":
                applies = (applies and agents) or value == "*"
                agents = True
                continue
            elif key == "disallow" and applies and value and value.count("*") < 5:
                disallowed.append(value[:300])
            if key:
                agents = False
        return maps, disallowed[:500]

    async def _index(self, site: Site) -> _Index:
        """The site's recipes (read again after a day). Read on its own, so a plan that
        can't wait for it leaves it running, and the next one has it."""
        await self.kept.async_load()
        index = self._indexes.get(site.id)
        if index and index.fresh():
            return index
        task = self._loading.get(site.id)
        if task is None or task.done():
            task = self.hass.async_create_background_task(
                self._async_read_index(site), f"{DOMAIN} {site.id}"
            )
            self._loading[site.id] = task
        return await asyncio.shield(task)

    async def _async_read_index(self, site: Site) -> _Index:
        maps, disallowed = await self._robots(site)
        queue = [m for m in maps if site_of(m) is site] or [
            f"{site.base}/sitemap.xml",
            f"{site.base}/sitemap_index.xml",
        ]
        seen: set[str] = set()
        failures: list[str] = []
        found: dict[str, tuple[str, frozenset[str], str]] = {}
        pattern = re.compile(site.recipe)
        listing = re.compile(site.listing) if site.listing else None
        listings: list[str] = []
        while queue and len(seen) < MAX_SITEMAPS:
            url = queue.pop(0)
            if url in seen:
                continue
            seen.add(url)
            try:
                text = await self._get(url)
            except (aiohttp.ClientError, TimeoutError) as err:
                _LOGGER.debug("Could not read %s: %s", url, err)
                failures.append(url)
                continue
            locs = await async_read(self.hass, _locs, text)
            if "<sitemapindex" in text:
                queue += [
                    loc
                    for loc in locs
                    if site_of(loc) is site
                    and not any(word in loc.lower() for word in site.skip_maps)
                ]
                continue
            for loc in locs:
                path = urlparse(loc).path
                if listing and listing.match(path) and site_of(loc) is site:
                    listings.append(loc)
                elif (
                    site_of(loc) is site
                    and pattern.match(path)
                    and not _NOT_RECIPES.search(path)
                    and not any(_blocked(path, rule) for rule in disallowed)
                ):
                    found[loc] = _named(loc)
        if listing:
            await self._async_listings(site, listings, found, disallowed)
        # Without sitemaps in robots.txt, only one of the usual addresses need be there.
        defaults = {f"{site.base}/sitemap.xml", f"{site.base}/sitemap_index.xml"}
        failed = len([u for u in failures if u not in defaults]) + (defaults <= set(failures))
        keep = LISTED_SECONDS if listing else CACHE_SECONDS
        index = _Index(list(found.values()), disallowed, time.monotonic(), failed, keep)
        _LOGGER.debug(
            "%s: %d recipes in %d sitemaps (%d failed)",
            site.name,
            len(index.recipes),
            len(seen),
            failed,
        )
        old = self._indexes.get(site.id)
        if old is not None and len(old.recipes) > len(index.recipes) and failed:
            old.loaded = time.monotonic()  # keep what was read before; try again later
            old.failed = failed
            return old
        self._indexes[site.id] = index
        if not failed and index.recipes:
            await self.kept.async_save_indexes()
        return index

    async def _async_listings(
        self,
        site: Site,
        queue: list[str],
        found: dict[str, tuple[str, frozenset[str], str]],
        disallowed: list[str],
    ) -> None:
        """The recipes linked from a site's category pages (and their next pages)."""
        assert site.listing is not None
        pattern = re.compile(site.recipe)
        listing = re.compile(site.listing)
        seen: set[str] = set()

        async def read(url: str) -> list[tuple[str, str]]:
            try:
                text = await self._get(url, LISTING_LIMIT)
            except (aiohttp.ClientError, TimeoutError) as err:
                _LOGGER.debug("Could not read %s: %s", url, err)
                return []
            return await async_read(self.hass, page_links, text)

        while queue and len(seen) < MAX_LISTINGS:
            batch: list[str] = []
            while queue and len(batch) < AT_A_TIME and len(seen) < MAX_LISTINGS:
                url = queue.pop(0).rstrip("/") + "/"
                if url not in seen and not any(
                    _blocked(urlparse(url).path, rule) for rule in disallowed
                ):
                    seen.add(url)
                    batch.append(url)
            pages = await asyncio.gather(*(read(u) for u in batch))
            for url, anchors in zip(batch, pages, strict=True):
                for href, title in anchors:
                    loc = urljoin(url, href).split("#")[0]
                    path = urlparse(loc).path
                    if site_of(loc) is not site:
                        continue
                    if pattern.match(path) and not any(_blocked(path, r) for r in disallowed):
                        if title and not _GENERIC.match(title) and loc not in found:
                            found[loc] = _named(loc, title[:120])
                            self.kept.titles[loc] = title[:120]
                    elif re.search(r"/\d+/?$", path) and listing.match(
                        path.rstrip("/").rsplit("/", 1)[0]
                    ):
                        queue.append(loc)  # the category's next page

    async def _async_hits(
        self, site_ids: list[str], queries: list[str]
    ) -> list[list[tuple[str, str, str]]]:
        """For each query, every recipe on the sites whose name has all its words."""
        sites = [SITES[s] for s in dict.fromkeys(site_ids) if s in SITES]
        read = await asyncio.gather(*(self._index(site) for site in sites))
        indexes = [(site.id, index) for site, index in zip(sites, read, strict=True)]
        asked = [[w for w in ascii_words(q) if len(w) > 2] for q in queries]

        def find() -> list[list[tuple[str, str, str]]]:
            return [_find(indexes, words) if words else [] for words in asked]

        return await self.hass.async_add_executor_job(find)

    async def async_search(
        self,
        site_ids: list[str],
        query: str,
        limit: int = PAGE_OF_HITS,
        offset: int = 0,
        titles: bool = True,
    ) -> list[dict[str, Any]]:
        """Recipes on the sites whose name has every word of the query, best first: the
        ones shown (``limit`` from ``offset``), and only their titles are read."""
        found = (await self._async_hits(site_ids, [query]))[0][offset : offset + limit]
        out = [
            {"site": site_id, "site_name": SITES[site_id].name, "url": url, "title": title}
            for site_id, url, title in found
        ]
        if titles:
            await self._async_titles(out)
        return out

    async def _async_titles(self, hits: list[dict[str, Any]]) -> None:
        """The real titles of the hits (an address leaves out æ, ø and å on some sites)."""
        titles = self.kept.titles

        async def title(url: str) -> None:
            if (page := self.kept.page(url)) and page.get("recipe"):
                titles[url] = str(page["recipe"]["name"])
                return
            async with self._gate(url):
                try:
                    async with page_session(self.hass).get(
                        url, headers=HEADERS, timeout=TITLE_TIMEOUT, allow_redirects=True
                    ) as resp:
                        page_start = (
                            await async_read_body(resp, TITLE_LIMIT) if resp.status < 400 else ""
                        )
                except (aiohttp.ClientError, TimeoutError):
                    return
            if found := await async_read(self.hass, page_title, page_start):
                titles[url] = found

        missing = {hit["url"] for hit in hits if hit["url"] not in titles}
        await asyncio.gather(*(title(url) for url in missing))
        for hit in hits:
            hit["title"] = titles.get(hit["url"], hit["title"])

    async def async_recipe(
        self, url: str, extract: Callable[[str], Awaitable[dict[str, Any]]] | None = None
    ) -> dict[str, Any] | None:
        """The recipe on a page of one of the sites, in the collection's shape (not saved).

        A page without recipe data is read by the AI (extract), when it is given.
        """
        site = site_of(url)
        await self.kept.async_load()
        if (kept := self.kept.page(url)) and kept.get("recipe"):
            return _copy(kept["recipe"])
        async with self._gate(url):
            page = await async_fetch_page(self.hass, url)
        found = await async_read(self.hass, parse_recipe_page, page)
        if (not found or not found.get("ingredients")) and extract is not None:
            found = await extract(page)
        if not found or not found.get("ingredients"):
            if site is not None:
                self.kept.put(url, None)
            return None
        recipe = clean_recipe({**found, "source": "web"})
        recipe["id"] = None
        recipe["site"] = site.name if site else urlparse(url).hostname
        recipe["url"] = url
        if site is not None:
            self.kept.put(url, _copy(recipe))
        return recipe

    async def async_candidates(
        self,
        site_ids: list[str],
        words: list[str],
        most: int = 12,
        skip: Callable[[str, str], bool] | None = None,
        turn: int = 0,
        spare: Iterable[str] = (),
        new_pages: int = NEW_PAGES,
    ) -> list[dict[str, Any]]:
        """Dinners for a plan: for each of the words (dishes of the week's offers) in turn,
        what was read before and at most ``new_pages`` new pages. ``skip``: (address, name)
        not to read; ``turn``: which of the hits come first, another from week to week;
        ``spare``: words to look for when the others give too little. No page is read by
        the AI here."""
        spare = list(spare)
        lists = [
            [
                (url, title)
                for _site, url, title in found
                if is_dinner_address(urlparse(url).path.rstrip("/").rsplit("/", 1)[-1])
                and not (skip and skip(url, title))
            ][:40]
            for found in await self._async_hits(site_ids, [*words, *spare])
        ]
        # The best few of each, from another place every week; the rest after them.
        lists = [
            [*found[(at := turn % max(1, min(8, len(found)))) :][:8], *found[:at], *found[at + 8 :]]
            for found in lists
        ]
        urls = list(
            dict.fromkeys(
                found[place][0]
                for part in (lists[: len(words)], lists[len(words) :])
                for place in range(max((len(f) for f in part), default=0))
                for found in part
                if place < len(found)
            )
        )
        known = [u for u in urls if (page := self.kept.page(u)) and page.get("recipe")]
        new = [u for u in urls if self.kept.page(u) is None][:new_pages]

        async def read(url: str) -> dict[str, Any] | None:
            try:
                return await self.async_recipe(url)
            except (HomeAssistantError, aiohttp.ClientError, TimeoutError, ValueError) as err:
                _LOGGER.debug("Could not read %s: %s", url, err)
                self.kept.put(url, None, failed=True)
                return None

        wanted = {*known[: most * 2], *new}
        recipes = await asyncio.gather(*(read(url) for url in urls if url in wanted))
        if new:
            await self.kept.async_save_pages()
        return [r for r in recipes if r][:most]


def _copy(recipe: dict[str, Any]) -> dict[str, Any]:
    """A recipe that can be changed without changing what is kept."""
    return {
        **recipe,
        "ingredients": [dict(i) for i in recipe["ingredients"]],
        "steps": [dict(s) for s in recipe["steps"]],
    }


# ------------------------------------------------------------------ for a plan


def _usable(recipe: dict[str, Any]) -> bool:
    """Is a page's recipe a dinner that can be planned: enough in it, and for a number
    of people somebody knows (or that its meat tells)?"""
    if len(recipe["ingredients"]) < 3 or not recipe["steps"]:
        return False
    return not recipe.get("servings_said") or guess_servings(recipe["ingredients"], 0) > 0


async def _async_linked(planner: MealPlanner, recipe: dict[str, Any]) -> list[str]:
    """Link a site's recipe, with what was found for it in the last days; the names of the
    ingredients left open."""
    from .mealplan import recipe_line  # noqa: PLC0415 - mealplan imports this module

    store, shop = planner.store, planner.shop
    page = planner.sites.kept.pages.get(str(recipe["url"])) or {}
    linked: dict[str, Any] = page.setdefault("linked", {})
    before: dict[str, Any] = linked.get(shop) or {}
    found_at = dt_util.parse_datetime(str(before.get("at") or ""))
    if found_at is None or dt_util.utcnow() - found_at > KEEP_LINKS:
        before = {}
    for ingredient in recipe["ingredients"]:
        product = (before.get("products") or {}).get(ingredient["name"])
        if not product or (line := recipe_line(ingredient)) is None:
            continue
        key = choice_key(line)
        theirs = (store.choice_for(key, shop) or product).get("product_id", product["id"])
        # Unless the family has said something else since.
        if theirs == product["id"] and product["id"] not in store.rejected_products(key, shop):
            put(ingredient, product, "auto", shop)
    still_open = open_items(planner, recipe)
    if not before or set(still_open) - set(before.get("open") or []):
        still_open = (await async_link(planner, recipe))["open"]
        linked[shop] = {
            "at": dt_util.utcnow().isoformat(),
            "products": {
                i["name"]: i["product"] for i in recipe["ingredients"] if i.get("product")
            },
            "open": still_open,
        }
    return still_open


async def async_candidates(
    planner: MealPlanner,
    start: date,
    *,
    avis: tuple[Catalog | None, list[Offer]] | None = None,
    avoid: Iterable[str] = (),
    most: int = 12,
    alone: bool = False,
    new_pages: bool = True,
    wished: Iterable[str] = (),
) -> list[dict[str, Any]]:
    """The family's recipe sites' dinners for a plan from ``start``, ready to be used like
    REMA's: read as a cook would, checked against what the family can't have, their sure
    products linked, at most MAX_OPEN items left to ask about, and priced.

    Each is a recipe in the collection's shape (id None, source "web", site, url) with
    ``open`` (the ingredients without a sure product), ``prices`` ({product id: (price,
    on offer)} on the plan's first day, as REMA's recipes have) and ``price`` (what it
    costs this household, see kept_links.price). ``avoid``: dishes not wanted now.
    ``alone``: a shop without products has no recipes of its own, so the sites the family
    chose are where its dinners come from: they are used whatever the switch says (it is
    about using them beside REMA's), and more pages are read, or there is no week.
    Never raises: a site that is down is no reason not to have a plan."""
    settings = planner.store.settings
    if not settings.get("recipe_sites") or not (alone or settings.get("recipe_sites_in_plan")):
        return []
    try:
        return await _async_candidates(
            planner, start, avis, list(avoid), most, alone, new_pages, list(wished)
        )
    except Exception:
        _LOGGER.exception("The recipe sites could not be used for the plan")
        return []


async def _async_candidates(
    planner: MealPlanner,
    start: date,
    avis: tuple[Catalog | None, list[Offer]] | None,
    avoid: list[str],
    most: int,
    alone: bool,
    new_pages: bool = True,
    wished: list[str] | None = None,
) -> list[dict[str, Any]]:
    from .candidates import offer_kinds  # noqa: PLC0415

    store = planner.store
    settings = store.settings
    _catalog, offers = avis if avis is not None else await planner._async_offers(start)
    have = {r["url"] for r in store.recipes if r.get("url")}  # candidates already, as the family's
    unwanted = [*avoid, *disliked_names(store), *settings["disliked_dishes"]]

    def skip(url: str, title: str) -> bool:
        return (
            url in have
            or bool(food_conflicts([title], settings, title=True))
            or matches_any(title, unwanted) is not None
        )

    headings = [o.heading for o in offers]
    # What the family asked for by name ("lasagne onsdag") is looked for first.
    words = list(dict.fromkeys([*(wished or [])[:3], *search_words(headings, settings, start)]))
    try:
        async with asyncio.timeout(PLAN_SECONDS):
            recipes = await planner.sites.async_candidates(
                settings["recipe_sites"],
                words,
                most=most * 2,
                skip=skip,
                turn=week_turn(start),
                spare=spare_words(headings, settings),
                new_pages=(NEW_ALONE if alone else NEW_PAGES) if new_pages else 0,
            )
    except TimeoutError:
        _LOGGER.info("The recipe sites took too long; the plan is made without them")
        return []
    out: list[dict[str, Any]] = []
    own_cache = planner._search_cache is None
    if own_cache:
        planner._search_cache = {}  # the recipes share many ingredients: searched for once
    try:
        for recipe in recipes:
            if not _usable(recipe) or recipe_conflicts(
                recipe, settings, planner.store.declarations.texts
            ):
                continue
            if matches_any(recipe["name"], unwanted) is not None:
                continue
            try:
                still_open = await _async_linked(planner, recipe)
            except Exception:  # one page written wrong never stops the week (r3mad H4-1)
                _LOGGER.warning("A recipe could not be read: %s", recipe.get("url"), exc_info=True)
                continue
            if len(still_open) <= MAX_OPEN:
                out.append({**recipe, "open": still_open})
            if len(out) >= most:
                break
    finally:
        if own_cache:
            planner._search_cache = None
    await planner.sites.kept.async_save_pages()
    products = await async_check(planner, out, planner.price_time(start))
    by_kind = offer_kinds(offers)
    for recipe in out:
        recipe["prices"] = {
            p.id: (p.price, bool(p.is_advertised))
            for p in products
            if p.id in {(i.get("product") or {}).get("id") for i in recipe["ingredients"]}
        }
        recipe["price"] = price(recipe, products, by_kind, settings)
    _LOGGER.debug("%d of %d site recipes can be planned", len(out), len(recipes))
    return sorted(out, key=lambda recipe: len(recipe["open"]))  # the fewest questions first


def _blocked(path: str, rule: str) -> bool:
    """Whether a robots.txt Disallow rule covers a path ("*" is anything, "$" the end)."""
    pattern = re.escape(rule).replace(r"\*", ".*")
    if pattern.endswith(r"\$"):
        pattern = pattern[:-2] + "$"
    return re.match(pattern, path) is not None


def site_of(url: str) -> Site | None:
    """The site an address is on."""
    host = urlparse(url).hostname or ""
    return next(
        (s for s in SITES.values() if (urlparse(s.base).hostname or "").removeprefix("www.")
         == host.removeprefix("www.")),
        None,
    )  # fmt: skip
