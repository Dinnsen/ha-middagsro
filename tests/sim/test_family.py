"""Families using Middagsro at random, in four kinds of shop, with every rule checked.

A few families every time; before a release many, e.g. 1,000 in one shop (~6 min):

    FAMILY_SEEDS=0-999 FAMILY_SHOPS=rema pytest tests/sim/test_family.py -k random -s

FAMILY_STEPS: how much each family does (25). A failure is printed as its commands, cut as
short as it can be: add it to SEQUENCES, then fix it.
"""

from __future__ import annotations

from collections.abc import AsyncGenerator
from contextlib import ExitStack
import os
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.middagsro.api import RemaClient
from custom_components.middagsro.bilka_cart import CONF_PICKUP
from custom_components.middagsro.const import DOMAIN
from custom_components.middagsro.nemlig import NEMLIG_ID
from custom_components.middagsro.store_client import BILKA_ID, CONF_STORE
import homeassistant.components.ai_task as ai_task_component  # noqa: F401 - patched here
from homeassistant.const import CONF_EMAIL, CONF_PASSWORD
from tests.conftest import CURRENT, EMAIL, NOW, PASSWORD, UPCOMING
from tests.test_etilbud import log_in, site  # noqa: F401 - the list in eTilbudsavis

from . import family as fs

SHOPS = os.environ.get("FAMILY_SHOPS", "rema,lidl,bilka,nemlig").split(",")
STEPS = int(os.environ.get("FAMILY_STEPS", "25"))

type Steps = list[tuple[str, int, int]]


def _seeds() -> range:
    first, _, last = os.environ.get("FAMILY_SEEDS", "0-11").partition("-")
    return range(int(first), int(last or first) + 1)


@pytest.fixture
def october(freezer: Any) -> None:
    """The wednesday before the plan, before the websocket's token is made."""
    freezer.move_to(NOW)


@pytest.fixture(params=SHOPS)
async def world(
    request: Any, hass: Any, october: None, hass_storage: Any, mock_panel: Any, ai_task: str,
    site: Any, hass_ws_client: Any,  # noqa: F811
) -> AsyncGenerator[fs.World]:  # fmt: skip
    """The family's Middagsro: in REMA 1000 (its app's list), Lidl (a list kept here, no
    products), Bilka or Nemlig (a webshop's basket)."""
    shop = request.param
    ai = fs.ObeyingAI()
    ai.offers = shop == "rema"
    await hass.config.async_set_time_zone("Europe/Copenhagen")
    with ExitStack() as stack:
        use = stack.enter_context
        use(patch("homeassistant.components.ai_task.async_generate_data", new=ai))
        use(patch.object(RemaClient, "async_get_offers", AsyncMock(return_value=fs.OFFERS)))
        use(
            patch.object(
                RemaClient, "async_get_catalogs", AsyncMock(return_value=[CURRENT, UPCOMING])
            )
        )
        if shop == "rema":
            client: MagicMock = request.getfixturevalue("mock_client")
            entry = request.getfixturevalue("config_entry")
            items: fs.RemaList = fs.RemaList()
            _rema(client, items)
        else:
            items = fs.LocalList() if shop == "lidl" else fs.CartList()
            entry = _entry(shop)
            if shop != "lidl":
                _webshop(use, shop, items)
        entry.add_to_hass(hass)
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        if isinstance(items, fs.LocalList):
            items.client = entry.runtime_data.client
        await log_in(hass)
        use(
            patch.object(
                entry.runtime_data.planner.chains, "async_offers", AsyncMock(return_value=[])
            )
        )
        yield fs.World(hass, entry, await hass_ws_client(hass), items, site, ai, set())


def _rema(client: MagicMock, items: fs.RemaList) -> None:
    async def at(query: str, limit: int, times: list[Any]) -> list[Any]:
        return [await fs.search(query, limit) for _ in times]

    for name, answer in {
        "async_get_primary_list": items.get, "async_add_to_list": items.add,
        "async_update_item": items.update, "async_delete_items": items.delete,
        "async_search_products": fs.search, "async_get_products": fs.products,
        "async_search_products_at": at, "async_get_offer_products": fs.offer_products,
    }.items():  # fmt: skip
        setattr(client, name, AsyncMock(side_effect=answer))
    client.async_get_offers = AsyncMock(return_value=fs.OFFERS)


def _entry(shop: str) -> MockConfigEntry:
    store = {"lidl": fs.LIDL, "bilka": BILKA_ID, "nemlig": NEMLIG_ID}[shop]
    login = (
        {} if shop == "lidl" else {CONF_EMAIL: EMAIL, CONF_PASSWORD: PASSWORD, CONF_PICKUP: "21046"}
    )
    return MockConfigEntry(
        domain=DOMAIN, unique_id=f"store_{store}", data={CONF_STORE: store, **login}, title=shop
    )


def _webshop(use: Any, shop: str, items: Any) -> None:
    """A webshop with a basket: Bilka's search and cart are two, Nemlig's are one."""
    home = "custom_components.middagsro"
    cart, search = {
        "bilka": (f"{home}.bilka_cart.BilkaCart", f"{home}.bilka.BilkaSearch"),
        "nemlig": (f"{home}.nemlig.NemligClient", f"{home}.nemlig.NemligClient"),
    }[shop]
    for name, answer in {
        "async_login": 42, "async_select_location": None, "async_terms": {},
    }.items():  # fmt: skip
        use(patch(f"{cart}.{name}", AsyncMock(return_value=answer)))
    for name, act in {
        "async_list": items.get, "async_set_amount": items.set, "async_confirm": items.confirm,
    }.items():  # fmt: skip
        use(patch(f"{cart}.{name}", AsyncMock(side_effect=act)))
    use(patch(f"{cart}.amount", side_effect=items.amount))
    use(patch(f"{search}.async_search", AsyncMock(side_effect=fs.search)))
    use(
        patch(
            f"{search}.known", side_effect=lambda ids: [fs.BY_ID[i] for i in ids if i in fs.BY_ID]
        )
    )
    if shop == "nemlig":
        use(patch(f"{cart}.async_offers", AsyncMock(return_value=[])))
        use(patch(f"{cart}.async_catalogs", AsyncMock(return_value=[CURRENT, UPCOMING])))


# What families have found, as short as it can be. The first 19 broke 3.1.4b2; the rest
# were found while the list was made to follow the dinners.
SEQUENCES: dict[str, Steps] = {
    "grams become packages: 400 packs of cream": [("gen", 578, 365), ("leftovers", 71, 255), ("packs", 422, 106), ("swap", 888, 548)],
    "a shared item is gone with a day taken back": [("gen", 128, 294), ("skip", 260, 151), ("clear", 487, 566), ("restore", 572, 999)],
    "half the beef after a day is taken back": [("gen", 115, 760), ("skip", 401, 166), ("restore", 97, 430)],
    "a day taken back is in eTilbudsavis no more": [("gen", 729, 392), ("esend", 741, 944), ("skip", 347, 916), ("restore", 610, 818)],
    "undo puts back what is sent since": [("gen", 931, 121), ("empty", 691, 612), ("send", 516, 327), ("undo", 510, 822)],
    "leftovers of a dinner that is sent": [("gen", 185, 125), ("send", 342, 245), ("leftovers", 691, 780)],
    "half of it in another shop after another day is skipped": [("gen", 585, 33), ("skip", 832, 503), ("put", 241, 137), ("skip", 931, 310)],
    "back in the basket with the amount of before": [("gen", 541, 365), ("put", 863, 234), ("swap", 523, 842), ("takeback", 795, 158)],
    "a deleted line is back": [("gen", 585, 33), ("delete", 591, 15), ("skip", 832, 503)],
    "a number is lost when the recipe is written again": [("gen", 909, 78), ("packs", 602, 600), ("recipe_again", 32, 31)],
    "an own item is gone in an updated plan": [("gen", 693, 44), ("add", 402, 355), ("update", 296, 598)],
    "left out, and back after undo": [("gen", 125, 516), ("empty", 759, 439), ("review", 287, 841), ("undo", 825, 976)],
    "undo brings the old dish's items": [("gen", 463, 886), ("empty", 710, 649), ("swap", 405, 987), ("undo", 64, 60)],
    "leftovers of a dish that is no longer cooked": [("gen", 407, 997), ("skip", 924, 189), ("move", 167, 122), ("restore", 900, 203)],
    "cooked for a day that eats something else": [("gen", 495, 535), ("skip", 570, 932), ("skip", 979, 254), ("swap", 294, 747), ("restore", 432, 645)],
    "the price here for another shop's item": [("gen", 983, 293), ("chain", 434, 563), ("swap", 573, 938)],
    "a double dinner nobody eats the rest of": [("gen", 812, 587), ("text", 822, 624)],
    "a double dinner saved as one": [("gen", 54, 586), ("rate", 696, 226), ("recipe_again", 205, 68)],
    "too much after the products are found again": [("gen", 243, 606), ("swap", 13, 930), ("rematch", 399, 759)],
    "what is at home already is bought": [("stock", 137, 582), ("gen", 261, 120)],
    "a thing kept after it was emptied off the list": [("gen", 664, 491), ("skip", 66, 260), ("add", 73, 747), ("chain", 933, 767), ("empty", 38, 794), ("review", 155, 271), ("refill", 361, 12)],
    "a skipped day's dish is on the plan twice": [("gen", 274, 55), ("guests", 817, 422), ("move", 34, 920), ("skip", 738, 542), ("swap", 645, 613), ("restore", 204, 568)],
    "a double dinner with a heart, written again": [("gen", 971, 115), ("leftovers", 747, 495), ("rate", 867, 797), ("recipe_again", 171, 535)],
    "something bought is moved to another shop": [("gen", 814, 380), ("leftovers", 19, 423), ("bought", 894, 903), ("clear", 546, 682), ("chain", 139, 134)],
    "two sent lines, one dinner less": [("gen", 765, 782), ("skip", 598, 884), ("esend", 211, 61), ("leftovers", 325, 73), ("swap", 786, 186), ("restore", 331, 647), ("send", 501, 488), ("text", 650, 166)],
    "two lines are one item on the shop's list": [("stock", 68, 352), ("gen", 770, 567), ("send", 516, 224), ("restore", 141, 98), ("skip", 788, 931), ("restore", 447, 983), ("send", 709, 719), ("emove", 383, 711)],
    "three of a name, in another shop": [("gen", 596, 709), ("esend", 498, 169), ("review", 353, 366), ("leftovers", 336, 88), ("move", 137, 728), ("leftovers", 274, 728), ("packs", 31, 22), ("chain", 515, 190), ("leftovers", 116, 342)],
    "a sent item is bought elsewhere after more was needed": [("gen", 432, 867), ("send", 306, 31), ("leftovers", 454, 129), ("switch", 182, 170)],
    "deleted while a day that needs it is skipped": [("gen", 493, 425), ("send", 253, 254), ("move", 626, 820), ("review", 369, 944), ("switch", 160, 108), ("skip", 561, 321), ("delete", 786, 494), ("restore", 79, 512)],
    "the rest is emptied, then the first is back": [("gen", 134, 680), ("esend", 620, 951), ("leftovers", 812, 80), ("put", 791, 67), ("empty", 583, 622), ("bought", 948, 310), ("unsend", 145, 737)],
    "emptied, a dinner less, and undone": [("gen", 375, 246), ("esend", 436, 854), ("empty", 271, 658), ("clear", 42, 868), ("undo", 772, 255)],
    "a plan updated to a longer period": [("gen", 112, 908), ("gen", 486, 765), ("update", 814, 753)],
    "a number on a weekly item, products found again": [("stock", 953, 611), ("stock", 820, 830), ("gen", 83, 361), ("swap", 592, 418), ("delete", 536, 433), ("packs", 852, 334), ("rematch", 529, 755)],
    "a number on a freezer plan, products found again": [("stock", 195, 214), ("freeze", 689, 615), ("packs", 82, 341), ("rematch", 497, 408)],
    "a weekly item back from another shop": [("gen", 235, 919), ("put", 36, 804), ("skip", 680, 98), ("skip", 842, 1), ("chain", 299, 716), ("takeback", 340, 856)],
    "the rest is ticked off, and a dinner less": [("stock", 402, 283), ("gen", 921, 251), ("esend", 895, 431), ("skip", 134, 477), ("leftovers", 229, 919), ("esend", 105, 313), ("tick", 788, 986), ("swap", 853, 123)],
    "left out after the list was emptied, and undone": [("stock", 175, 85), ("stock", 92, 701), ("gen", 404, 505), ("swap", 468, 553), ("text", 381, 22), ("delete", 371, 313), ("chain", 482, 914), ("empty", 191, 120), ("review", 311, 288), ("undo", 347, 227)],
    "a day skipped before an update is taken back": [("gen", 554, 743), ("skip", 920, 629), ("update", 154, 310), ("restore", 628, 602)],
    "a number on something bought, products found again": [("stock", 546, 518), ("freeze", 116, 270), ("packs", 366, 522), ("bought", 366, 285), ("rematch", 32, 452)],
    "bought elsewhere while a day is skipped, which is taken back": [("fixed", 584, 79), ("gen", 952, 406), ("leftovers", 627, 253), ("move", 373, 238), ("chain", 938, 815), ("skip", 358, 853), ("chain_line", 391, 966), ("restore", 418, 38)],
    "two of the same put on the shop's list in one go": [("gen", 669, 347), ("text", 429, 139), ("esend", 298, 920), ("leftovers", 663, 120), ("esend", 781, 626), ("emove", 239, 616), ("emove", 541, 905)],
    "deleted in another shop while a day is skipped, which is taken back": [("stock", 886, 775), ("stock", 150, 477), ("fixed", 9, 627), ("gen", 861, 842), ("chain", 356, 703), ("chain_line", 892, 79), ("move", 926, 345), ("skip", 572, 148), ("chain_line", 705, 752), ("restore", 42, 848)],
}  # fmt: skip


async def test_sequences(world: fs.World) -> None:
    """Every sequence a family has broken a rule with."""
    broken = {}
    for name, steps in SEQUENCES.items():
        err, _at = await fs.play(world, steps)
        if err is not None:
            broken[name] = str(err)
    assert not broken


async def test_random_families(world: fs.World) -> None:
    """No family breaks a rule, whatever it does."""
    found = []
    for seed in _seeds():
        world.household = list(fs.HOUSEHOLDS.values())[seed // 6 % len(fs.HOUSEHOLDS)]
        steps = fs.sequence(seed, STEPS)
        err, _at = await fs.play(world, steps)
        if err is None:
            continue
        if len(found) < int(os.environ.get("FAMILY_SHRINK", "3")):
            short, err = await fs.shrink(world, steps, err.code)
            await fs.play(world, short)
            print(f"\n=== seed {seed}: {err}\n    {short}", *world.log, sep="\n    ")
        found.append((seed, err.code))
    print(f"\n{len(found)} of {len(_seeds())} families: {found}")
    assert not found, found
