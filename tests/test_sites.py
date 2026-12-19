"""Tests for 2.6.0: recipes from the family's recipe sites (Valdemarsro, Madens Verden ...)."""

from __future__ import annotations

import asyncio
from dataclasses import replace
from datetime import date, timedelta
import json
import time
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import aiohttp
from freezegun.api import FrozenDateTimeFactory
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker
from pytest_homeassistant_custom_component.typing import WebSocketGenerator

from custom_components.middagsro import recipes as rc, sites
from custom_components.middagsro.dish_words import (
    is_dinner_address,
    main_offers,
    search_words,
    spare_words,
)
from custom_components.middagsro.linking import links
from custom_components.middagsro.storage import clean_settings
import homeassistant.components.ai_task as ai_task_component  # noqa: F401 - patched in the tests
from homeassistant.core import HomeAssistant

from .conftest import OFFERS
from .test_recipes import PAGE

VALDEMARSRO = "https://www.valdemarsro.dk"
MADENSVERDEN = "https://madensverden.dk"

ROBOTS = f"""User-agent: Googlebot
Disallow: /alt/
User-agent: *
Disallow: /wp-admin/  # admin
Disallow: /hemmelig-
Disallow: /*-print$
Sitemap: {VALDEMARSRO}/sitemap_index.xml
"""

INDEX = f"""<?xml version="1.0"?><sitemapindex>
<sitemap><loc>{VALDEMARSRO}/post-sitemap.xml</loc></sitemap>
<sitemap><loc>{VALDEMARSRO}/page-sitemap.xml</loc></sitemap>
<sitemap><loc>{VALDEMARSRO}/post-sitemap2.xml</loc></sitemap>
<sitemap><loc>{VALDEMARSRO}/post-sitemap.xml</loc></sitemap>
<sitemap><loc>https://example.com/post-sitemap.xml</loc></sitemap>
</sitemapindex>"""

POSTS = f"""<?xml version="1.0"?><urlset>
<url><loc>{VALDEMARSRO}/kylling-i-karry/</loc></url>
<url><loc><![CDATA[{VALDEMARSRO}/kylling-i-karry-med-ris-og-mango/]]></loc></url>
<url><loc>{VALDEMARSRO}/karrykylling/</loc></url>
<url><loc>{VALDEMARSRO}/madplan-uge-43/</loc></url>
<url><loc>{VALDEMARSRO}/hemmelig-kylling-karry/</loc></url>
<url><loc>{VALDEMARSRO}/kylling-karry-print</loc></url>
<url><loc>{VALDEMARSRO}/opskrifter/kylling/karry/</loc></url>
<url><loc>{VALDEMARSRO}/frikadeller-med-kartoffelsalat/</loc></url>
<url><loc>{VALDEMARSRO}/broendkarse-suppe/</loc></url>
<url><loc>https://example.com/kylling-karry/</loc></url>
</urlset>"""


def test_words_and_titles() -> None:
    """Addresses write æ, ø and å as ae, oe and aa; titles are guessed back."""
    assert sites.ascii_words("Brøndkarse-suppe & Æblekage") == ["broendkarse", "suppe", "aeblekage"]
    assert sites.title_from_slug("/kylling-i-hvidloegssauce/") == "Kylling i hvidløgssauce"
    assert sites.title_from_slug("") == ""
    assert sites.site_of("https://valdemarsro.dk/lasagne/") is sites.SITES["valdemarsro"]
    assert sites.site_of("https://www.madensverden.dk/x/") is sites.SITES["madensverden"]
    assert sites.site_of("https://example.com/lasagne/") is None


async def test_search(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """The sitemaps are read once a day, and the best matches come first."""
    aioclient_mock.get(f"{VALDEMARSRO}/robots.txt", text=ROBOTS)
    aioclient_mock.get(f"{VALDEMARSRO}/sitemap_index.xml", text=INDEX)
    aioclient_mock.get(f"{VALDEMARSRO}/post-sitemap.xml", text=POSTS)
    aioclient_mock.get(f"{VALDEMARSRO}/post-sitemap2.xml", status=500)
    # No robots.txt: the usual sitemap addresses.
    aioclient_mock.get(f"{MADENSVERDEN}/robots.txt", exc=aiohttp.ClientError("nede"))
    aioclient_mock.get(
        f"{MADENSVERDEN}/sitemap.xml",
        text=f"<urlset><url><loc>{MADENSVERDEN}/kylling-karry/</loc></url></urlset>",
    )
    aioclient_mock.get(f"{MADENSVERDEN}/sitemap_index.xml", exc=TimeoutError())
    finder = sites.RecipeSites(hass)
    finder._async_titles = AsyncMock()  # type: ignore[method-assign]

    found = await finder.async_search(["valdemarsro", "madensverden", "ukendt"], "Kylling karry")
    assert [hit["url"] for hit in found] == [
        f"{MADENSVERDEN}/kylling-karry/",
        f"{VALDEMARSRO}/kylling-i-karry/",
        f"{VALDEMARSRO}/kylling-i-karry-med-ris-og-mango/",
        f"{VALDEMARSRO}/karrykylling/",
    ]
    assert found[1] == {
        "site": "valdemarsro",
        "site_name": "Valdemarsro",
        "url": f"{VALDEMARSRO}/kylling-i-karry/",
        "title": "Kylling i karry",
    }
    assert [h["title"] for h in await finder.async_search(["valdemarsro"], "brøndkarse")] == [
        "Brøndkarse suppe"
    ]
    calls = aioclient_mock.call_count
    assert await finder.async_search(["valdemarsro"], "frikadeller") != []
    assert aioclient_mock.call_count == calls  # kept (half an hour, as a sitemap failed)
    assert await finder.async_search(["valdemarsro"], "i og") == []  # no real words
    assert await finder.async_search(["valdemarsro"], "madplan") == []  # not a recipe

    # A few from each site, so one big site doesn't fill the list.
    many = "".join(f"<url><loc>{VALDEMARSRO}/suppe-{i}/</loc></url>" for i in range(30))
    finder._indexes.clear()
    aioclient_mock.clear_requests()
    aioclient_mock.get(f"{VALDEMARSRO}/robots.txt", status=404)
    aioclient_mock.get(f"{VALDEMARSRO}/sitemap.xml", text=f"<urlset>{many}</urlset>")
    aioclient_mock.get(f"{VALDEMARSRO}/sitemap_index.xml", status=404)
    aioclient_mock.get(f"{MADENSVERDEN}/robots.txt", text=f"Sitemap: {MADENSVERDEN}/sitemap.xml")
    aioclient_mock.get(
        f"{MADENSVERDEN}/sitemap.xml",
        text=f"<urlset><url><loc>{MADENSVERDEN}/suppe/</loc></url></urlset>",
    )
    found = await finder.async_search(["valdemarsro", "madensverden"], "suppe", limit=6)
    assert len(found) == 6  # the page is filled, with every site on it
    assert found[0]["url"] == f"{MADENSVERDEN}/suppe/"


async def test_search_keeps_the_last_index(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """A site that is down keeps the recipes read before."""
    aioclient_mock.get(f"{VALDEMARSRO}/robots.txt", status=500)
    aioclient_mock.get(f"{VALDEMARSRO}/sitemap.xml", status=500)
    aioclient_mock.get(f"{VALDEMARSRO}/sitemap_index.xml", status=500)
    finder = sites.RecipeSites(hass)
    finder._async_titles = AsyncMock()  # type: ignore[method-assign]
    finder._indexes["valdemarsro"] = sites._Index(
        [(f"{VALDEMARSRO}/lasagne/", frozenset({"lasagne"}), "Lasagne")], [], -1e9
    )
    assert [h["title"] for h in await finder.async_search(["valdemarsro"], "lasagne")] == [
        "Lasagne"
    ]
    assert finder._indexes["valdemarsro"].failed == 1
    calls = aioclient_mock.call_count
    await finder.async_search(["valdemarsro"], "lasagne")
    assert aioclient_mock.call_count == calls  # tried again in half an hour
    finder._indexes["valdemarsro"].loaded -= sites.RETRY_SECONDS + 1
    assert not finder._indexes["valdemarsro"].fresh()
    finder._indexes["valdemarsro"].failed = 0
    assert finder._indexes["valdemarsro"].fresh()  # a day, when all was read


async def test_titles(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """The hits get the titles of their pages (addresses leave out æ, ø and å)."""
    finder = sites.RecipeSites(hass)
    urls = [f"{VALDEMARSRO}/{slug}/" for slug in ("aben-lasagne", "karry", "nede", "fejl")]
    aioclient_mock.get(urls[0], text="<html><h1>\n Åben <em>lasagne</em></h1></html>")
    aioclient_mock.get(
        urls[1],
        text='<meta property="og:title" content="Kylling i karry - Valdemarsro">',
    )
    aioclient_mock.get(urls[2], status=404)
    aioclient_mock.get(urls[3], exc=aiohttp.ClientError("nede"))
    hits = [{"url": url, "title": "Slug"} for url in urls]
    await finder._async_titles(hits)
    assert [h["title"] for h in hits] == ["Åben lasagne", "Kylling i karry", "Slug", "Slug"]
    calls = aioclient_mock.call_count
    await finder._async_titles([{"url": urls[0], "title": "Slug"}])
    assert aioclient_mock.call_count == calls  # kept


def test_page_title() -> None:
    """A page's heading, else og:title or <title> without the site's name."""
    assert sites.page_title("<h1> </h1><title>Lasagne | Arla</title>") == "Lasagne"
    assert sites.page_title("<title>Boller i karry – DK-kogebogen</title>") == "Boller i karry"
    assert sites.page_title("<p>Ingen titel</p>") == ""


async def test_recipe(hass: HomeAssistant) -> None:
    """A recipe is read from its page, in the collection's shape."""
    finder = sites.RecipeSites(hass)
    url = f"{VALDEMARSRO}/kylling-i-karry/"
    with patch.object(sites, "async_fetch_page", AsyncMock(return_value=PAGE)):
        recipe = await finder.async_recipe(url)
    assert recipe is not None
    assert recipe["name"] == "Kylling i karry & ris"
    assert recipe["source"] == "web"
    assert recipe["site"] == "Valdemarsro"
    assert recipe["url"] == url
    assert recipe["id"] is None
    assert recipe["ingredients"][0] == {"amount": "600 g", "name": "kyllingebryst"}
    with patch.object(sites, "async_fetch_page", AsyncMock(return_value=PAGE)):
        other = await finder.async_recipe("https://example.com/kylling/")
    assert other is not None
    assert other["site"] == "example.com"
    # A page is read once a month; one without a recipe is remembered too.
    finder.kept.pages.clear()
    empty = AsyncMock(return_value="<html></html>")
    with patch.object(sites, "async_fetch_page", empty):
        assert await finder.async_recipe(url) is None
    assert finder.kept.page(url) is not None


async def test_candidates(hass: HomeAssistant) -> None:
    """Dinners for each of the week's main items in turn, a few new pages at a time; a
    page that fails and one without a recipe are remembered, and not read again."""
    finder = sites.RecipeSites(hass)
    names = ["laks", "laks-sashimi", "laks-i-fad", "laks-med-dild", "laks-med-ris", "kylling-i-fad",
             "kylling-i-karry", "kylling-med-ris", "kylling-nede"]  # fmt: skip
    finder._indexes["valdemarsro"] = sites._Index(
        [sites._named(f"{VALDEMARSRO}/{n}/") for n in names], [], float("inf")
    )
    read: list[str] = []

    async def fetch(hass: HomeAssistant, url: str) -> str:
        read.append(url.rstrip("/").rsplit("/", 1)[1])
        if url.endswith("nede/"):
            raise aiohttp.ClientError("nede")
        if url.endswith("ris/"):
            return "<p>Ingen opskrift</p>"
        return PAGE.replace("Kylling i karry", read[-1])

    with patch.object(sites, "async_fetch_page", side_effect=fetch):
        found = await finder.async_candidates(["valdemarsro"], ["kylling", "laks"])
        assert sorted(r["name"].split(" ")[0] for r in found) == [
            "kylling-i-fad", "kylling-i-karry", "laks-i-fad", "laks-med-dild",
        ]  # fmt: skip
        # Never the category page or a starter, and at most six.
        assert len(read) == 6
        assert not {"laks", "laks-sashimi"} & set(read)
        read.clear()
        again = await finder.async_candidates(["valdemarsro"], ["kylling", "laks"])
        assert len(again) == 4
        assert read == ["kylling-med-ris"]  # what was left; nothing is read twice
        await finder.async_candidates(["valdemarsro"], ["kylling", "laks"])
        assert read == ["kylling-med-ris"]  # nor the page that failed today, the same day
    found[0]["ingredients"][0]["name"] = "ændret"  # what is kept is not changed by its use
    assert "ændret" not in str(finder.kept.pages)


def test_settings() -> None:
    """Only known sites are kept."""
    settings = clean_settings({"recipe_sites": ["arla", "ukendt", 3], "recipe_sites_in_plan": 1})
    assert settings["recipe_sites"] == ["arla"]
    assert settings["recipe_sites_in_plan"] is True
    assert clean_settings({})["recipe_sites"] == []
    assert clean_settings({})["recipe_sites_in_plan"] is False


async def test_plan_from_the_sites(
    hass: HomeAssistant, init_integration: MockConfigEntry, ai_task: str
) -> None:
    """A recipe from the sites that is chosen is saved in the collection, with its products."""
    planner = init_integration.runtime_data.planner
    store = planner.store
    web_recipe = rc.clean_recipe(
        {
            "name": "Kylling i karry",
            "type": "normal",
            "source": "web",
            "ingredients": [
                {"amount": "600 g", "name": "kyllingebryst"},
                {"amount": "2 spsk", "name": "olie"},
                {"amount": "1 tsk", "name": "salt"},
            ],
            "steps": [{"text": "Steg kyllingen.", "minutes": 10}],
        }
    ) | {"id": None, "site": "Valdemarsro", "url": f"{VALDEMARSRO}/kylling-i-karry/"}
    prompts: list[str] = []

    async def fake(hass: HomeAssistant, **kwargs: Any) -> SimpleNamespace:
        prompt = kwargs["instructions"]
        prompts.append(prompt)
        number = next(
            line.split(" | ")[0] for line in prompt.splitlines() if " | Kylling i karry |" in line
        )
        return SimpleNamespace(data={"days": [{"date": "2026-10-25", "id": number}]})

    await store.async_set_settings(
        {"days": 1, "recipe_sites": ["valdemarsro"], "recipe_sites_in_plan": True}
    )
    planner._get_catalogs = lambda: (None, None)
    candidates = AsyncMock(side_effect=lambda *_, **__: [json.loads(json.dumps(web_recipe))])
    with (
        patch("homeassistant.components.ai_task.async_generate_data", new=fake),
        patch.object(planner.sites, "async_candidates", candidates),
    ):
        plan = await planner.async_generate(date(2026, 10, 25))
    assert candidates.call_args.args[1]  # no offers known: everyday dishes
    day = plan["days"][0]
    saved = rc.find_recipe(store, day["recipe_id"])
    assert saved is not None
    assert saved["source"] == "web"
    assert saved["url"] == f"{VALDEMARSRO}/kylling-i-karry/"
    assert saved["site"] == "Valdemarsro"
    assert saved["ingredients"][0]["product"]["id"] == 30002  # linked once, for next time
    assert "new_dish" not in day and "ai_recipe" not in day
    assert day["steps"] == [{"text": "Steg kyllingen.", "minutes": 10}]
    assert sum(r.get("source") == "web" for r in store.recipes) == 1

    # Next time the family's own copy (with their changes) is used, not the site's.
    saved["name"] = "Mors kylling i karry"
    store.plans.clear()
    with (
        patch("homeassistant.components.ai_task.async_generate_data", side_effect=RuntimeError),
        patch.object(planner.sites, "async_candidates", candidates),
    ):
        plan = await planner.async_generate(date(2026, 10, 25))
    assert plan["days"][0]["recipe_id"] == saved["id"]
    assert plan["days"][0]["dish"] == "Mors kylling i karry"


async def test_websocket(
    hass: HomeAssistant, init_integration: MockConfigEntry, hass_ws_client: WebSocketGenerator
) -> None:
    """The panel searches the chosen sites and opens a recipe from them."""
    client = await hass_ws_client(hass)
    planner = init_integration.runtime_data.planner

    async def ws(msg_id: int, **msg: Any) -> dict[str, Any]:
        await client.send_json({"id": msg_id, **msg})
        result: dict[str, Any] = await client.receive_json()
        return result

    msg = await ws(1, type="middagsro/state")
    assert {"id": "arla", "name": "Arla"} in msg["result"]["recipe_sites"]

    search = AsyncMock(return_value=[{"title": "Lasagne"}])
    with patch.object(planner.sites, "async_search", search):
        msg = await ws(2, type="middagsro/sites/search", query="lasagne")
        assert msg["result"] == {"results": [], "more": False}  # no sites chosen
        await planner.store.async_set_settings({"recipe_sites": ["valdemarsro"]})
        msg = await ws(3, type="middagsro/sites/search", query="lasagne")
    assert msg["result"] == {"results": [{"title": "Lasagne"}], "more": False}
    assert search.call_args.args == (["valdemarsro"], "lasagne")
    with patch.object(planner.sites, "async_search", search):
        msg = await ws(4, type="middagsro/sites/search", query="lasagne", sites=["arla"])
    assert search.call_args.args == (["arla"], "lasagne")

    msg = await ws(5, type="middagsro/sites/recipe", url="https://example.com/lasagne/")
    assert not msg["success"]
    recipe = {"name": "Lasagne", "source": "web"}
    with patch.object(planner.sites, "async_recipe", AsyncMock(side_effect=[recipe, None])):
        msg = await ws(6, type="middagsro/sites/recipe", url=f"{VALDEMARSRO}/lasagne/")
        assert msg["result"] == {**recipe, "conflicts": []}
        msg = await ws(7, type="middagsro/sites/recipe", url=f"{VALDEMARSRO}/lasagne/")
    assert not msg["success"]


@pytest.fixture
def storage_contents() -> dict[str, Any]:
    """A plan from sunday 18/10."""
    from .conftest import make_plan  # noqa: PLC0415

    return {"plans": [make_plan("p", start="2026-10-18")]}


MICRODATA = """<html><h1>Lasagne</h1><div itemscope itemtype="https://schema.org/Recipe">
<meta itemprop="totalTime" content="PT3H"><span itemprop="prepTime">PT40M</span>
<span itemprop="recipeYield">4 personer</span><span itemprop="recipeCategory">Aftensmad</span>
<h2 itemprop="name">Lasagne &amp; kødsovs</h2><img itemprop="image" src="x.jpg"/>
<ul><li itemprop="recipeIngredient">500 g hakket oksekød</li>
<li itemprop="ingredients"><span>2</span>
 løg</li><li itemprop="recipeIngredient"> </li></ul>
<div itemprop="recipeInstructions"><ol><li>Brun kødet.</li><li>Lag lasagnen.</li></ol></div>
<p itemprop="recipeInstructions">Bag den.<br>Server.</p>
<p itemprop="description">God og klassisk</p></div></html>"""


def test_microdata() -> None:
    """A page with the recipe as microdata (itemprop) instead of JSON-LD."""
    recipe = rc.parse_recipe_page(MICRODATA)
    assert recipe == {
        "name": "Lasagne",
        "servings": 4,
        "total_minutes": 180,
        "active_minutes": 40,
        "type": "normal",
        "ingredients": [
            {"amount": "500 g", "name": "hakket oksekød"},
            {"amount": "2", "name": "løg"},
        ],
        "steps": [
            {"text": text, "minutes": 0}
            for text in ("Brun kødet.", "Lag lasagnen.", "Bag den.", "Server.")
        ],
        "tip": "God og klassisk",
    }
    nameless = MICRODATA.replace('itemprop="name"', "")
    assert rc.parse_recipe_page(nameless)["name"] == "Lasagne"  # type: ignore[index]
    named = MICRODATA.replace("<h1>Lasagne</h1>", "<h1> </h1>")
    assert rc.parse_recipe_page(named)["name"] == "Lasagne & kødsovs"  # type: ignore[index]
    assert rc.parse_recipe_page(nameless.replace("<h1>Lasagne</h1>", "")) is None
    assert rc.parse_recipe_page(MICRODATA.replace("recipeIngredient", "x").replace(
        "ingredients", "x")) is None  # fmt: skip
    assert rc.parse_recipe_page("<p>Ingen opskrift</p>") is None
    # Line breaks inside the JSON-LD texts.
    page = '<script type="application/ld+json">{"@type": "Recipe", "name": "A",\n'
    page += '"recipeIngredient": ["1 løg\nhakket"]}</script>'
    assert rc.parse_recipe_page(page)["ingredients"] == [  # type: ignore[index]
        {"amount": "1", "name": "løg hakket"}  # never a line break in a name
    ]


async def test_page_session(hass: HomeAssistant) -> None:
    """One session for the recipe sites, with room for long headers."""
    session = rc.page_session(hass)
    assert rc.page_session(hass) is session


async def test_recipe_read_by_the_ai(hass: HomeAssistant) -> None:
    """A page without recipe data is read by the AI, when the panel asks for it."""
    finder = sites.RecipeSites(hass)
    url = f"{VALDEMARSRO}/lasagne/"
    extract = AsyncMock(return_value={"name": "Lasagne", "ingredients": ["500 g oksekød"]})
    with patch.object(sites, "async_fetch_page", AsyncMock(return_value="<p>Lasagne</p>")):
        recipe = await finder.async_recipe(url, extract)
        assert extract.call_args.args == ("<p>Lasagne</p>",)
        assert recipe is not None
        assert recipe["name"] == "Lasagne"
        assert recipe["site"] == "Valdemarsro"
        finder.kept.pages.clear()
        extract.return_value = {"name": "Intet"}
        assert await finder.async_recipe(url, extract) is None


async def test_category_pages(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """DK-kogebogen's recipes are found on its category pages, with their names."""
    dk = "https://www.dk-kogebogen.dk"
    aioclient_mock.get(
        f"{dk}/robots.txt", text=f"User-agent: *\nDisallow: /udskrift/\nSitemap: {dk}/sitemap.xml"
    )
    aioclient_mock.get(
        f"{dk}/sitemap.xml",
        text=f"""<urlset><url><loc>{dk}/retter/hovedretter/farsret-farsretter</loc></url>
        <url><loc>{dk}/retter/suppe/supper/</loc></url>
        <url><loc>{dk}/retter/kager/lagkager/</loc></url>
        <url><loc>{dk}/retter/hovedretter</loc></url></urlset>""",
    )
    aioclient_mock.get(
        f"{dk}/retter/hovedretter/farsret-farsretter/",
        text=f"""<a href="/opskrifter/849/forloren-hare"><img src="x.jpg"></a>
        <a href="/opskrifter/849/forloren-hare">se mere her</a>
        <a class="x" href="https://www.dk-kogebogen.dk/opskrifter/849/forloren-hare">Forloren
         hare med <b>vildtsovs</b></a>
        <a href="/opskrifter/61/graeskfarsbroed#top">Græskfarsbrød</a>
        <a href="/udskrift/61/">Græskfarsbrød</a>
        <a href="https://example.com/opskrifter/1/fremmed">Fremmed</a>
        <a href="?order=navn">Navn</a>
        <a href="{dk}/retter/hovedretter/farsret-farsretter/100/">næste</a>""",
    )
    aioclient_mock.get(
        f"{dk}/retter/hovedretter/farsret-farsretter/100/",
        text='<a href="/opskrifter/62/kalvefrikadeller">Kalvefrikadeller</a>',
    )
    aioclient_mock.get(f"{dk}/retter/suppe/supper/", status=500)
    finder = sites.RecipeSites(hass)
    finder._async_titles = AsyncMock()  # type: ignore[method-assign]

    found = await finder.async_search(["dkkogebogen"], "forloren hare")
    assert found == [
        {
            "site": "dkkogebogen",
            "site_name": "DK-kogebogen",
            "url": f"{dk}/opskrifter/849/forloren-hare",
            "title": "Forloren hare med vildtsovs",
        }
    ]
    assert [h["title"] for h in await finder.async_search(["dkkogebogen"], "vildtsovs")] == [
        "Forloren hare med vildtsovs"  # the words of the name, too
    ]
    assert [h["title"] for h in await finder.async_search(["dkkogebogen"], "frikadeller")] == [
        "Kalvefrikadeller"
    ]
    assert len(finder._indexes["dkkogebogen"].recipes) == 3
    assert finder.kept.titles[f"{dk}/opskrifter/61/graeskfarsbroed"] == "Græskfarsbrød"
    requested = {str(call[1]) for call in aioclient_mock.mock_calls}
    assert f"{dk}/retter/kager/lagkager/" not in requested


def test_what_is_looked_for() -> None:
    """Dishes of the main offers, not the shelf's words, and other ones the next week."""
    headings = [
        "Hakket oksekød 8-12%", "REMA 1000 laksefileter", "Kyllingepålæg", "Bananer", "Porrer",
        "Dansk hakket grisekød", "Nakkekoteletter",
    ]  # fmt: skip
    assert main_offers(headings) == [
        "hakket oksekød", "laks", "hakket svinekød", "koteletter", "grøntsager",
    ]  # fmt: skip
    first = search_words(headings, {}, date(2026, 12, 20))
    second = search_words(headings, {}, date(2026, 12, 27))
    assert len(first) == len(second) == 8
    assert first != second
    assert not {"hakket", "oksekød", "nakke"} & set(first)
    assert {"gryderet", "grønlangkål", "suppe"} & set(first)  # the season
    # What the family can't have is not looked for.
    no_pork = search_words(headings, {"avoid": ["pork"]}, date(2026, 12, 20))
    assert not [w for w in no_pork if "kotelet" in w]
    green = search_words(headings, {"avoid": ["meat"], "allergies": ["fish"]}, date(2026, 12, 20))
    assert not [w for w in green if "laks" in w]
    assert any(w.startswith("veget") for w in green)
    assert any(
        w.startswith("veget") for w in search_words([], {"min_vegetarian": 1}, date(2026, 5, 4))
    )
    assert len(search_words([], {}, date(2026, 5, 4))) >= 5  # no avis: what everybody cooks
    assert spare_words(headings, {}) == ["oksekød", "laks", "svinekød", "koteletter", "grøntsager"]


@pytest.mark.parametrize(
    ("slug", "dinner"),
    [
        ("laks", False), ("frikadeller", True), ("lasagne", True), ("laks-sashimi", False),
        ("gravad-laks", False), ("boller-i-karry", True), ("boller", False), ("aeggekage", True),
        ("chokoladekage", False), ("pasta-med-pesto", True), ("pesto-med-basilikum", False),
        ("laks-i-smoersauce", True), ("smoersauce", False), ("dip-til-chips", False),
        ("kylling-med-salat", True), ("nemme-opskrifter-med-laks", False), ("", False),
        ("fiskefrikadeller-med-remoulade", True), ("mad-til-madpakken", False),
    ],
)  # fmt: skip
def test_dinner_addresses(slug: str, dinner: bool) -> None:
    """Categories, starters and baking are told from a dinner before a page is read."""
    assert is_dinner_address(f"/{slug}/") is dinner


async def test_two_at_a_time(hass: HomeAssistant) -> None:
    """Never more than two pages of a site at once, in a plan or a search."""
    finder = sites.RecipeSites(hass)
    now = most = 0

    async def fetch(hass: HomeAssistant, url: str) -> str:
        nonlocal now, most
        now += 1
        most = max(most, now)
        await asyncio.sleep(0)
        now -= 1
        return PAGE

    with patch.object(sites, "async_fetch_page", side_effect=fetch):
        urls = [f"{VALDEMARSRO}/ret-{i}/" for i in range(9)]
        await asyncio.gather(*(finder.async_recipe(url) for url in urls))
    assert most == sites.AT_A_TIME == 2


async def test_pages_are_kept_for_a_month(
    hass: HomeAssistant, hass_storage: dict[str, Any], freezer: FrozenDateTimeFactory
) -> None:
    """What was read is there after a restart, and read again after thirty days; a page
    without a recipe after ninety. A site's index is kept too."""
    finder = sites.RecipeSites(hass)
    url, empty = f"{VALDEMARSRO}/suppe-a/", f"{VALDEMARSRO}/om-os/"
    finder.kept.put(url, {"name": "Suppe", "ingredients": [], "steps": []})
    finder.kept.put(empty, None)
    finder.kept.put(f"{VALDEMARSRO}/nede/", None, failed=True)
    finder._indexes["valdemarsro"] = sites._Index([sites._named(url, "Suppe")], ["/x"], 0.0)
    finder._indexes["valdemarsro"].loaded = time.monotonic()
    await finder.kept.async_save_pages()
    await finder.kept.async_save_indexes()

    again = sites._Kept(hass)
    await again.async_load()
    await again.async_load()
    assert set(again.pages) == {url, empty}  # one that failed is tried again
    assert again.indexes["valdemarsro"].fresh()
    assert again.indexes["valdemarsro"].recipes[0][2] == "Suppe"
    assert again.page(url) is not None
    freezer.tick(timedelta(days=31))
    assert again.page(url) is None
    assert again.page(empty) is not None
    freezer.tick(timedelta(days=60))
    assert again.page(empty) is None
    with patch.object(sites, "MAX_PAGES", 2):
        again.put("https://madensverden.dk/ny/", None)
    assert list(again.pages) == [empty, "https://madensverden.dk/ny/"]


async def test_a_slow_site_does_not_hold_up_the_plan(
    hass: HomeAssistant, init_integration: MockConfigEntry
) -> None:
    """After a while the plan is made without the sites; a fault in them is no fault in it."""
    planner = init_integration.runtime_data.planner
    await planner.store.async_set_settings(
        {"recipe_sites": ["valdemarsro"], "recipe_sites_in_plan": True}
    )

    avis: Any = (None, [])
    # (The tests' clock stands still, so the time limit itself is played here.)
    with patch.object(planner.sites, "async_candidates", side_effect=TimeoutError):
        assert await sites.async_candidates(planner, date(2026, 10, 25), avis=avis) == []
    with patch.object(planner.sites, "async_candidates", side_effect=RuntimeError):
        assert await sites.async_candidates(planner, date(2026, 10, 25), avis=avis) == []


async def test_links_are_found_once(
    hass: HomeAssistant, init_integration: MockConfigEntry, mock_client: MagicMock
) -> None:
    """The products found for a site's recipe are used for a week; what the family says
    about a product in the meantime comes first."""
    planner = init_integration.runtime_data.planner
    recipe = rc.clean_recipe(
        {"name": "X", "source": "web", "url": f"{VALDEMARSRO}/x-i-fad/",
         "ingredients": ["600 g kyllingebryst", "1 broccoli", "1 stk månestøv"]}
    )  # fmt: skip
    planner.sites.kept.put(recipe["url"], sites._copy(recipe))

    async def linked() -> dict[str, int | None]:
        mine = sites._copy(recipe)
        await sites._async_linked(planner, mine)
        return {i["name"]: (i.get("product") or {}).get("id") for i in mine["ingredients"]}

    assert await linked() == {"kyllingebryst": 30002, "broccoli": 50002, "månestøv": None}
    calls = mock_client.async_search_products.call_count
    assert await linked() == {"kyllingebryst": 30002, "broccoli": 50002, "månestøv": None}
    assert mock_client.async_search_products.call_count == calls
    await planner.store.async_reject_product("broccoli", planner.shop, 50002)
    assert (await linked())["broccoli"] != 50002


async def test_a_shop_without_products(
    hass: HomeAssistant, init_integration: MockConfigEntry, mock_client: MagicMock
) -> None:
    """Lidl, Netto: ready is every item known and with an amount; nothing is linked, and
    what is not in the avis has no price."""
    planner = init_integration.runtime_data.planner
    store = planner.store
    await store.async_set_settings(
        {"recipe_sites": ["valdemarsro"], "recipe_sites_in_plan": True, "pantry": "salt"}
    )
    mock_client.has_prices = False
    good = rc.clean_recipe(
        {"name": "Kylling med ris", "source": "web", "url": f"{VALDEMARSRO}/a/", "steps": ["Kog."],
         "ingredients": ["600 g kyllingebryst", "300 g ris", "1 broccoli", "salt"]}
    )  # fmt: skip
    vague = rc.clean_recipe(
        {"name": "Ret med ting", "source": "web", "url": f"{VALDEMARSRO}/b/", "steps": ["Kog."],
         "ingredients": ["ris", "broccoli", "1 stk månestøv", "kartofler"]}
    )  # fmt: skip
    for recipe in (good, vague):
        planner.sites.kept.put(recipe["url"], recipe)
    with patch.object(planner.sites, "async_candidates", AsyncMock(return_value=[good, vague])):
        found = await sites.async_candidates(
            planner, date(2026, 10, 25), avis=(None, [replace(OFFERS[1], quantity="1 stk")])
        )
    assert [r["name"] for r in found] == ["Kylling med ris"]
    assert found[0]["open"] == []
    assert found[0]["price"]["on_offer"] == ["broccoli"]
    assert found[0]["price"]["unpriced"] == ["kyllingebryst", "ris"]
    mock_client.async_search_products.assert_not_called()
    status = links(good, "salt", products=False)
    assert status["ready"]
    assert links(vague, "salt", products=False)["missing"] == 4


async def test_the_sites_are_all_there_is(
    hass: HomeAssistant, init_integration: MockConfigEntry
) -> None:
    """Six new pages beside REMA's recipes, only when the family said yes; in a shop
    without products the sites they chose are the recipes there are, and more are read."""
    planner = init_integration.runtime_data.planner
    avis: Any = (None, [])
    day = date(2026, 10, 25)
    read = AsyncMock(return_value=[])
    with patch.object(planner.sites, "async_candidates", read):
        await planner.store.async_set_settings({"recipe_sites": ["valdemarsro"]})
        assert await sites.async_candidates(planner, day, avis=avis) == []
        read.assert_not_called()
        await sites.async_candidates(planner, day, avis=avis, alone=True)
        assert read.call_args.kwargs["new_pages"] == sites.NEW_ALONE
        await planner.store.async_set_settings(
            {"recipe_sites": ["valdemarsro"], "recipe_sites_in_plan": True}
        )
        await sites.async_candidates(planner, day, avis=avis)
        assert read.call_args.kwargs["new_pages"] == sites.NEW_PAGES == 6


async def test_one_group_for_several_user_agents(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """planer1 no. 21: "User-agent: *" followed by another agent is one group: its Disallow
    is for every reader, us too."""
    aioclient_mock.get(
        f"{VALDEMARSRO}/robots.txt",
        text="User-agent: *\nUser-agent: Googlebot\nDisallow: /hemmelig/\n\nUser-agent: Bingbot\nDisallow: /andet/\n",
    )
    _maps, no = await sites.RecipeSites(hass)._robots(sites.SITES["valdemarsro"])
    assert no == ["/hemmelig/"]


async def test_skift_ret_reads_no_new_pages(
    hass: HomeAssistant, init_integration: MockConfigEntry, ai_task: str
) -> None:
    """planer1: each press on *Skift ret* read six new pages (ten presses, sixty). It uses
    the pages read for the plan; an odd fault of the AI's doesn't stop it (no. 18)."""
    from custom_components.middagsro.candidates import async_swap_options  # noqa: PLC0415

    from .sim.recipes import ALL  # noqa: PLC0415
    from .site_pages import valdemarsro  # noqa: PLC0415

    planner = init_integration.runtime_data.planner
    await planner.store.async_set_settings(
        {
            "days": 3,
            "recipe_sites": ["valdemarsro"],
            "recipe_sites_in_plan": True,
            "leftover_days": 0,
            "fixed_days": [],
        }
    )
    names = [
        r["name"].lower().replace("æ", "ae").replace("ø", "oe").replace("å", "aa").replace(" ", "-")
        for r in ALL
    ]
    names = [f"{n}{x}" for n in names for x in ("", "-nem", "-hurtig", "-klassisk")]
    planner.sites._indexes["valdemarsro"] = sites._Index(
        [sites._named(f"{VALDEMARSRO}/{n}/") for n in names], [], float("inf")
    )
    read: list[str] = []

    async def fetch(hass: Any, url: str) -> str:
        read.append(url)
        name = url.rstrip("/").rsplit("/", 1)[1].replace("-", " ").capitalize()
        return valdemarsro(
            name,
            ["600 g kyllingebryst", "1 broccoli", "2 løg"],
            ["Steg kødet i 10 minutter.", "Server."],
        )

    with (
        patch.object(sites, "async_fetch_page", side_effect=fetch),
        patch(
            "homeassistant.components.ai_task.async_generate_data",
            side_effect=RuntimeError("openai.APIError"),
        ),
    ):
        plan = await planner.async_generate(date(2026, 10, 18))
        first = len(read)
        seen: list[str] = []
        for _ in range(5):
            found = await async_swap_options(planner, plan, plan["days"][0], seen=seen)
            assert found
            seen += [o["dish"] for o in found]
    assert first and len(read) == first
