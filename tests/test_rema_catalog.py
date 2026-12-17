"""REMA's recipes kept in Home Assistant (rema_catalog.py)."""

from __future__ import annotations

import asyncio
import contextlib
import copy
from datetime import timedelta
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed

from custom_components.middagsro import rema_catalog as rc, rema_recipes as rr
from custom_components.middagsro.api import RemaApiError
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from .test_rema_recipes import ENTITY, NOW, VEGGIE, ingredient


def _entity(
    slug: str, title: str, *, tag: str = "6mjo9YHow8fdXyG4LhmHoK", linked: bool = True
) -> dict[str, Any]:
    entity = copy.deepcopy(ENTITY)
    entity["fields"].update(slug=slug, title=title)
    entity["fields"]["tags"] = [{"id": tag, "fields": {"title": "Aftensmad"}}]
    if not linked:
        entity["fields"]["customForm"]["ingredientGroups"][0]["ingredients"].append(
            ingredient("galangarod", 1, "stk", None)
        )
    return entity


def _pages(by_tag: dict[str, list[list[dict[str, Any]]]]) -> AsyncMock:
    async def recipes(*, tag: str, page: int, per_page: int, sort: str, **_: Any) -> dict[str, Any]:
        pages = by_tag.get(tag, [[]])
        return {"data": pages[page - 1], "meta": {"pagination": {"last_page": len(pages)}}}

    return AsyncMock(side_effect=recipes)


def test_what_is_kept_of_a_recipe() -> None:
    """A recipe is kept with its products and their prices, and is ready when every
    item that is bought has a product; its card is the one REMA's page gives."""
    entry = rc.entry_from(ENTITY, 3, NOW)
    assert entry is not None
    assert (entry["slug"], entry["rank"], entry["ready"], entry["servings"]) == (
        "kylling-i-cremet-svampesauce-med-ris", 3, True, 4,
    )  # fmt: skip
    assert set(entry["prices"]) == {"404", "505"}  # not the oil (basic) nor the water
    assert entry["recipe"]["ingredients"][0]["product"]["id"] == 404
    assert "id" not in entry["recipe"]
    assert rc.card(entry, NOW) == rr.summary(ENTITY, NOW)
    unlinked = rc.entry_from(_entity("x", "Thaisuppe", linked=False), 0, NOW)
    assert unlinked is not None
    assert unlinked["ready"] is False
    assert rr.summary(_entity("x", "Thaisuppe", linked=False), NOW)["ready"] is False
    assert rc.entry_from({"fields": {"slug": "y"}}, 0, NOW) is None
    assert rc.entry_from(VEGGIE, 0, NOW)["ready"] is False  # no ingredients at all


async def test_sweep_reads_every_dinner_once(
    hass: HomeAssistant, init_integration: MockConfigEntry, mock_client: MagicMock
) -> None:
    """Every category is read page by page; a recipe in two is kept once; a recipe
    REMA took down is gone after the next read; what was read is saved."""
    planner = init_integration.runtime_data.planner
    catalog = planner.rema_catalog
    catalog.pause = 0
    assert catalog.due()
    assert catalog.page(None, 1, None) is None  # not read yet
    lasagne, chili, soup = (
        _entity("lasagne", "Lasagne"),
        _entity("chili", "Chili con carne"),
        _entity("suppe", "Thaisuppe", linked=False),
    )
    mock_client.async_get_recipes = _pages({
        rc.SWEEP_TAGS[0]: [[lasagne, "x"], [chili]],
        rc.SWEEP_TAGS[3]: [[soup, lasagne]],
    })  # fmt: skip
    await catalog.async_sweep()
    assert list(catalog.recipes) == ["lasagne", "chili", "suppe"]
    assert catalog.status() == {
        "count": 3, "ready": 2, "swept": catalog.swept, "running": False, "pages": 6,
        "state": "all", "error": None,
    }  # fmt: skip
    assert not catalog.due()
    assert catalog.due(dt_util.utcnow() + timedelta(days=8))

    again = rc.RemaRecipeCatalog(hass, init_integration.entry_id, mock_client)
    await again.async_load()
    assert list(again.recipes) == ["lasagne", "chili", "suppe"]
    assert again.complete

    mock_client.async_get_recipes = _pages({rc.SWEEP_TAGS[0]: [[chili]]})
    await catalog.async_sweep()
    assert list(catalog.recipes) == ["chili"]

    # REMA can't be reached: what was read stays.
    mock_client.async_get_recipes = AsyncMock(side_effect=RemaApiError("HTTP 500", 500))
    swept = catalog.swept
    await catalog.async_sweep()
    assert (list(catalog.recipes), catalog.swept, catalog.running) == (["chili"], swept, False)
    # Nothing at all: nothing changes either.
    mock_client.async_get_recipes = _pages({})
    await catalog.async_sweep()
    assert list(catalog.recipes) == ["chili"]


async def test_pages_from_the_catalogue(
    hass: HomeAssistant, init_integration: MockConfigEntry, mock_client: MagicMock
) -> None:
    """Once every recipe is read, REMA's page in the panel is answered here: by
    popularity, by category, by words in the title or the ingredients."""
    planner = init_integration.runtime_data.planner
    catalog = planner.rema_catalog
    catalog.pause = 0
    fish = _entity("laks", "Ovnbagt laks", tag="7yfezsL41ufC4kYdHXjN8d")
    mock_client.async_get_recipes = _pages({
        rc.SWEEP_TAGS[0]: [[_entity(f"ret-{i}", f"Ret {i}") for i in range(25)]],
        rc.SWEEP_TAGS[4]: [[fish]],
    })  # fmt: skip
    await catalog.async_sweep()
    mock_client.async_get_recipes.reset_mock()

    first = await planner.rema_recipes.async_list(None, "popular", 1)
    assert [r["slug"] for r in first["recipes"]][:2] == ["ret-0", "ret-1"]
    assert (first["page"], first["last_page"], first["total"]) == (1, 2, 26)
    assert first["catalog"]["count"] == 26
    assert first["recipes"][0]["ready"] is True
    second = await planner.rema_recipes.async_list(None, "popular", 2)
    assert [r["slug"] for r in second["recipes"]] == [*(f"ret-{i}" for i in range(20, 25)), "laks"]
    tagged = await planner.rema_recipes.async_list("7yfezsL41ufC4kYdHXjN8d", "popular", 1)
    assert [r["slug"] for r in tagged["recipes"]] == ["laks"]
    found = await planner.rema_recipes.async_list(None, "popular", 1, "laks")
    assert [r["slug"] for r in found["recipes"]] == ["laks"]
    found = await planner.rema_recipes.async_list(None, "popular", 1, "piskefløde ret")
    assert found["total"] == 25  # an ingredient and a word of the title
    assert not mock_client.async_get_recipes.called

    # The newest, and a category the catalogue doesn't read, are asked of REMA.
    mock_client.async_get_recipes = AsyncMock(return_value={})
    await planner.rema_recipes.async_list(None, "newest", 1)
    await planner.rema_recipes.async_list(rr.TAGS[10]["id"], "popular", 1)
    assert mock_client.async_get_recipes.await_count == 2

    # One recipe: from the catalogue, a copy (saving it doesn't change the catalogue).
    mock_client.async_get_recipe = AsyncMock(return_value=None)
    recipe = await planner.rema_recipes.async_get("laks")
    assert (recipe["name"], recipe["id"]) == ("Ovnbagt laks", None)
    recipe["name"] = "Min laks"
    assert catalog.recipe("laks")["name"] == "Ovnbagt laks"
    assert not mock_client.async_get_recipe.called
    assert catalog.recipe("findes-ikke") is None


async def test_read_now_and_then(
    hass: HomeAssistant, init_integration: MockConfigEntry, mock_client: MagicMock
) -> None:
    """A while after start, and twice a day, the recipes are read when they are due;
    not for another shop; stopped on unload."""
    planner = init_integration.runtime_data.planner
    catalog = planner.rema_catalog
    catalog.async_stop()
    catalog.pause = 0
    mock_client.has_prices = True
    mock_client.async_get_recipes = _pages({rc.SWEEP_TAGS[0]: [[_entity("lasagne", "Lasagne")]]})
    catalog.async_start()
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=rc.FIRST_CHECK + 1))
    await hass.async_block_till_done(wait_background_tasks=True)
    assert list(catalog.recipes) == ["lasagne"]
    calls = mock_client.async_get_recipes.await_count
    async_fire_time_changed(hass, dt_util.utcnow() + rc.CHECK_EVERY + timedelta(seconds=1))
    await hass.async_block_till_done(wait_background_tasks=True)
    assert mock_client.async_get_recipes.await_count == calls  # not due yet
    catalog.async_stop()

    other = rc.RemaRecipeCatalog(hass, "other", MagicMock(has_prices=False))
    other.async_start()
    assert not other._unsubs

    # Unloaded in the middle of a read: the read stops.
    slow = rc.RemaRecipeCatalog(hass, "slow", mock_client)
    mock_client.async_get_recipes = _pages({rc.SWEEP_TAGS[0]: [[], []]})
    slow.async_start()
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=rc.FIRST_CHECK + 1))
    await hass.async_block_till_done()
    task = slow._task
    assert task is not None
    for _ in range(5):
        await asyncio.sleep(0)
    assert slow.running  # waiting a minute before the next page
    slow.async_stop()
    with contextlib.suppress(asyncio.CancelledError):
        await task
    assert not slow.running
    assert not slow._unsubs


async def test_a_new_family_is_told_how_far_it_is(
    hass: HomeAssistant, init_integration: MockConfigEntry, mock_client: MagicMock
) -> None:
    """The first read is quicker, each page can be used at once, and one that stops is
    tried again soon; the state says whether there is enough to plan from."""
    catalog = rc.RemaRecipeCatalog(hass, "ny", mock_client)
    assert catalog.status()["state"] == "waiting"
    seen: list[tuple[int, str]] = []
    pages = [[_entity(f"r{page}{i}", f"Ret {page}{i}") for i in range(3)] for page in range(3)]

    async def read(*, tag: str, page: int, **_: Any) -> dict[str, Any]:
        seen.append((len(catalog.recipes), catalog.status()["state"]))
        if page == 3 and len(seen) < 4:
            raise RemaApiError("HTTP 500", 500)
        return {"data": pages[page - 1] if tag == rc.SWEEP_TAGS[0] else [],
                "meta": {"pagination": {"last_page": 3 if tag == rc.SWEEP_TAGS[0] else 1}}}  # fmt: skip

    mock_client.async_get_recipes = AsyncMock(side_effect=read)
    waits: list[float] = []
    later: list[float] = []

    async def sleep(seconds: float) -> None:
        waits.append(seconds)

    def call_later(hass: HomeAssistant, delay: float, action: Any) -> Any:
        later.append(delay)
        return lambda: None

    with (
        patch.object(rc, "SOME", 6),
        patch("custom_components.middagsro.rema_catalog.asyncio.sleep", side_effect=sleep),
        patch.object(rc, "async_call_later", side_effect=call_later),
        patch.object(rc, "async_track_time_interval", return_value=lambda: None),
    ):
        catalog.async_start()
        assert later == [rc.FIRST_READ]
        await catalog.async_sweep()
        assert seen == [(0, "waiting"), (3, "waiting"), (6, "some")]
        assert later == [rc.FIRST_READ, rc.RETRY_FIRST]
        status = catalog.status()
        assert (status["state"], status["error"], status["swept"]) == ("some", "HTTP 500", None)
        assert catalog.progress() == status
        told: list[int] = []
        catalog.refreshed = lambda fresh: told.append(len(fresh)) or 0
        await catalog.async_sweep()
    assert set(waits) == {rc.FIRST_PAUSE}
    assert catalog.status()["state"] == "all"
    assert catalog.progress() is None
    assert catalog.status()["error"] is None
    assert told == [9]
    mock_client.has_prices = False
    assert catalog.status()["state"] == "none"


async def test_old_recipes_get_a_time(
    hass: HomeAssistant, init_integration: MockConfigEntry, mock_client: MagicMock
) -> None:
    """Recipes read before times were worked out get one when they are loaded."""
    entity = _entity("a", "A")
    entity["fields"]["customForm"]["totalTime"] = 0
    entry = rc.entry_from(entity, 0, NOW)
    assert entry is not None
    entry.update(total_minutes=None)
    entry["recipe"].update(total_minutes=0, steps=[{"text": "Bag i 50 min.", "minutes": 0}])
    entry["recipe"].pop("time_about", None)
    catalog = rc.RemaRecipeCatalog(hass, "gammel", mock_client)
    catalog.recipes = {"a": entry}
    await catalog._async_save()
    again = rc.RemaRecipeCatalog(hass, "gammel", mock_client)
    await again.async_load()
    loaded = again.recipes["a"]
    assert (loaded["total_minutes"], loaded["time_about"]) == (60, True)
    recipe = again.recipe("a")
    assert recipe is not None
    assert (recipe["total_minutes"], recipe["time_about"]) == (60, True)
