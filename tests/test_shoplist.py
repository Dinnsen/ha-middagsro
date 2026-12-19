"""Tests for the one shopping list: ticking, sending to a shop, emptying and undoing."""

from __future__ import annotations

from dataclasses import replace
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.typing import WebSocketGenerator

from custom_components.middagsro import shoplist
from custom_components.middagsro.api import ShoppingListItem
from custom_components.middagsro.bilka import BILKA_ID
from custom_components.middagsro.chains import REMA_ID, async_add_offer, async_move_line
from custom_components.middagsro.etilbud import EtilbudError
from custom_components.middagsro.mealplan import list_entry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError

from .test_baskets import FakeCart, _product, _webshop
from .test_etilbud import COOP, LIDL, Website, lidl, lines, log_in, offer, site

__all__ = ["lidl", "site"]


class Panel:
    """The panel's commands."""

    def __init__(self, client: Any) -> None:
        self._client = client
        self._id = 0

    async def __call__(self, kind: str, **msg: Any) -> Any:
        self._id += 1
        await self._client.send_json({"id": self._id, "type": f"middagsro/{kind}", **msg})
        answer: dict[str, Any] = await self._client.receive_json()
        return answer["result"] if answer["success"] else answer["error"]["message"]


@pytest.fixture
async def ws(
    hass: HomeAssistant, lidl: MockConfigEntry, hass_ws_client: WebSocketGenerator
) -> Panel:
    """The panel, with Lidl as the family's shop."""
    return Panel(await hass_ws_client(hass))


async def on_lists(ws: Panel, *picked: dict[str, Any]) -> Any:
    """Put lines from the plan's basket on their shops' lists."""
    return await ws("list/put", plan_id="p", picks=[{"line_id": line["id"]} for line in picked])


async def names(ws: Panel) -> list[tuple[str, int, bool]]:
    """What is on the shop's own list."""
    items = (await ws("state"))["rema_list"]["items"]
    return [(i["name"], i["amount"], i["bought"]) for i in items]


async def test_the_shops_own_list(ws: Panel) -> None:
    """Tick off, change how many and delete on the list that was sent to."""
    await ws("list/add", name="Kaffe")
    item = (await ws("state"))["rema_list"]["items"][0]
    assert (item["product_id"], item["price"], item["underline"]) == (None, None, None)
    assert await ws("list/item", item_id=item["id"], bought=True, amount=3)
    assert await names(ws) == [("Kaffe", 3, True)]
    assert await ws("list/item", item_id=item["id"])  # nothing to change
    assert await ws("list/item", item_id=item["id"], delete=True)
    assert await names(ws) == []
    assert isinstance(await ws("list/item", item_id=item["id"], bought=True), str)


async def test_ticked_here_is_not_sent(lidl: MockConfigEntry, ws: Panel) -> None:
    """An item ticked off in Middagsro itself is bought, and stays off the shop's list."""
    beef, _parsley, pasta = lines(lidl)
    plan = await ws("plan/line", plan_id="p", line_id=beef["id"], bought=True)
    assert plan["shopping"][0]["bought"] is True
    await ws("send", plan_id="p")
    assert [name for name, *_ in await names(ws)] == [pasta["name"]]


async def test_empty_and_undo(lidl: MockConfigEntry, ws: Panel, site: Website) -> None:
    """Everything goes, also where it was sent, and comes back as it was."""
    shared = await log_in(lidl.runtime_data.planner.hass)
    beef, parsley, pasta = lines(lidl)
    planner = lidl.runtime_data.planner
    assert await on_lists(ws, beef, pasta) == {"count": 2}
    await async_add_offer(planner, "p", {"dealer_id": COOP, "heading": "Kaffe", "price": 30})
    await ws("etilbud/send", plan_id="p", line_ids=[beef["id"], parsley["id"]])
    assert site.names() == ["Hakket oksekød 8-12%", "Persille i potte"]
    assert planner.store.get_plan("p")["status"] == "draft"  # the pasta is still here
    await ws("etilbud/tick", client_id=parsley["etilbud"]["id"], ticked=True)
    await ws("etilbud/add", name="  Stearinlys ")
    assert site.row("Stearinlys").get("businessPublicId") is None
    await ws("list/add", name="Køkkenrulle")
    item = (await ws("state"))["rema_list"]["items"][0]
    await ws("list/item", item_id=item["id"], bought=True)

    assert (await ws("list/empty", plan_id="p", bought_only=True))["removed"] == 3
    assert (await names(ws), site.names()) == ([], ["Hakket oksekød 8-12%", "Stearinlys"])
    # Bought: off the list, and still in what the week costs.
    assert lines(lidl)[1]["done"] is True and "etilbud" not in lines(lidl)[1]
    assert await ws("list/undo") is True
    assert await names(ws) == [("Køkkenrulle", 1, True)]
    back = site.row("Persille i potte")
    assert back["ticked"] is True and lines(lidl)[1]["etilbud"]["id"] == back["clientId"]
    assert "done" not in lines(lidl)[1]
    assert "fortryde" in await ws("list/undo")

    assert (await ws("list/empty", plan_id="p"))["removed"] == 7
    assert (await names(ws), site.names()) == ([], [])
    left = {line["name"]: line for line in lines(lidl)}
    assert "Kaffe" not in left  # the family's own item leaves the plan
    assert (left["Spaghetti"]["cleared"], left["Spaghetti"]["skipped"]) == ("list", True)
    assert left["Hakket oksekød"]["sent"] and "etilbud" not in left["Hakket oksekød"]
    await planner.async_send("p", part="all")
    assert await names(ws) == []
    # The planned items can be fetched back, also later.
    assert (await ws("list/refill", plan_id="p"))["count"] == 1
    assert not lines(lidl)[2].get("skipped") and not lines(lidl)[2].get("listed")
    assert await ws("list/undo") is True
    assert [line["name"] for line in lines(lidl)][-1] == "Kaffe"
    assert sorted(site.names()) == ["Hakket oksekød 8-12%", "Persille i potte", "Stearinlys"]
    await shared.async_refresh(force=True)
    assert len(site.rows[7]) == 3  # nothing is taken for left over


async def test_empty_one_shop(lidl: MockConfigEntry, ws: Panel) -> None:
    """Shopped in one shop: only its ticked items go."""
    beef, parsley, pasta = lines(lidl)
    await on_lists(ws, beef, pasta)
    await ws("plan/line", plan_id="p", line_id=beef["id"], bought=True)
    await ws("chains/line", plan_id="p", line_id=parsley["id"], bought=True)
    pasta.update(skipped=True)
    result = await ws("list/empty", plan_id="p", bought_only=True, dealer_id=COOP)
    assert result == {"removed": 1, "errors": []}
    assert parsley["done"] and not beef.get("done")
    assert (await ws("list/empty", plan_id="p", dealer_id=LIDL))["removed"] == 2
    assert beef["done"] and beef["sent"]
    assert (await ws("list/refill", plan_id="p"))["count"] == 0
    assert pasta["skipped"]  # left out before the list was emptied, and still is
    assert (await ws("list/empty"))["removed"] == 1
    assert isinstance(await ws("list/refill", plan_id="x"), str)


async def test_empty_when_a_list_is_away(lidl: MockConfigEntry, ws: Panel, site: Website) -> None:
    """One list can't be reached: the rest is emptied, and the family is told."""
    await log_in(lidl.runtime_data.planner.hass)
    await on_lists(ws, *lines(lidl)[::2])
    site.status["/"] = 500
    result = await ws("list/empty", plan_id="p")
    assert result["removed"] == 3 and len(result["errors"]) == 1
    assert "eTilbudsavis" in await ws("list/empty", plan_id="p")  # nothing at all was done
    await ws("list/add", name="Kaffe")
    coordinator = lidl.runtime_data.shopping_list
    with patch.object(coordinator, "async_clear", side_effect=HomeAssistantError("nede")):
        assert await ws("list/empty") == "eTilbudsavis svarer ikke lige nu. Prøv igen om lidt."
    assert (await ws("list/empty"))["removed"] == 1


async def test_one_item_in_etilbudsavis(
    hass: HomeAssistant, lidl: MockConfigEntry, ws: Panel, site: Website
) -> None:
    """Add, change how many and delete on the shared list."""
    shared = await log_in(hass)
    offer = {"id": "o1", "heading": "Kaffe", "price": 30.0, "dealer_id": COOP}
    await ws("etilbud/add", name="Kaffe", dealer_id=COOP, offer=offer)
    await ws("etilbud/add", name="Mælk", dealer_id=COOP, offer={**offer, "id": "bilka-3"})
    coffee, milk = site.row("Kaffe"), site.row("Mælk")
    assert coffee["offer"]["publicOfferId"] == "o1" and "offer" not in milk
    state = await ws("etilbud/item", client_id=coffee["clientId"], count=4)
    assert site.row("Kaffe")["count"] == 4
    assert all("offer" not in item for item in state["items"])
    await ws("etilbud/item", client_id=coffee["clientId"], delete=True)
    assert site.names() == ["Mælk"]
    await ws("etilbud/item", client_id="x", delete=True)  # gone already: nothing to do
    assert "ikke længere" in await ws("etilbud/item", client_id="x", count=2)
    assert isinstance(await ws("etilbud/add", name=" "), str)
    site.swallow = True
    with pytest.raises(EtilbudError):
        await shared.async_put("Te")
    # Emptied and put back with its offer.
    site.swallow = False
    offered = [{**shared.items[0], "offer": {"publicOfferId": "o9", "price": 5}}]
    await shared.async_put_back(offered)
    assert site.rows[7][-1]["offer"]["publicOfferId"] == "o9"
    assert (await shared.async_empty(False, "")) == []


# ------------------------------------------------------------------ to another shop


def _with(hass: HomeAssistant, entry: MockConfigEntry, other: Any) -> Any:
    real = hass.config_entries.async_loaded_entries
    fake = MagicMock(wraps=hass)
    fake.data = hass.data
    fake.config_entries.async_loaded_entries = lambda domain: [*real(domain), other]
    return fake


async def test_to_bilkas_basket(hass: HomeAssistant, lidl: MockConfigEntry) -> None:
    """Bilka's items go in the family's basket there; what isn't found stays here."""
    planner = lidl.runtime_data.planner
    for heading, number in (("Letmælk (1 L / ARLA)", None), ("Æg", "bilka-7"), ("Xyzzy", None)):
        await async_add_offer(
            planner, "p", {"id": number, "dealer_id": BILKA_ID, "heading": heading, "price": 10}
        )
    milk, eggs, unknown = lines(lidl)[-3:]
    assert (milk["chain_product_id"], eggs["chain_product_id"]) == (None, 7)
    cart = FakeCart()
    client = _webshop({"letmælk": [_product(5, "Letmælk", 10.0)]}, cart)
    bilka = SimpleNamespace(
        entry_id="b", data={"store": BILKA_ID}, runtime_data=SimpleNamespace(client=client)
    )
    fake = _with(hass, lidl, bilka)
    ids = [line["id"] for line in (milk, eggs, unknown)]
    result = await shoplist.async_to_shop(fake, lidl, "p", BILKA_ID, ids)
    assert result == {"store": "Bilka", "sent": 2, "missing": ["Xyzzy"]}
    assert cart.have == {5: 1, 7: 1}
    assert milk["cart"] and eggs["cart"] and not unknown.get("cart")
    again = await shoplist.async_to_shop(fake, lidl, "p", BILKA_ID, ids[:2])
    assert again["sent"] == 0  # already there
    # Bought somewhere else after all: the basket's mark goes with it.
    await async_move_line(planner, "p", milk["id"], COOP, 9.0, "Letmælk")
    assert "cart" not in milk
    with pytest.raises(HomeAssistantError):
        await shoplist.async_to_shop(fake, lidl, "x", BILKA_ID, ids)
    with pytest.raises(ValueError, match="Log ind"):
        await shoplist.async_to_shop(hass, lidl, "p", BILKA_ID, ids)


async def test_to_remas_app(hass: HomeAssistant, lidl: MockConfigEntry, ws: Panel) -> None:
    """REMA's list takes products, and names for what its search doesn't have."""
    planner = lidl.runtime_data.planner
    for heading in ("Letmælk", "Xyzzy"):
        await async_add_offer(planner, "p", {"dealer_id": REMA_ID, "heading": heading, "price": 10})
    milk, unknown = lines(lidl)[-2:]
    add = AsyncMock()
    rema = SimpleNamespace(
        entry_id="r",
        data={"store": "rema"},
        runtime_data=SimpleNamespace(
            client=_webshop({"letmælk": [_product(5, "Letmælk", 10.0)]}),
            shopping_list=SimpleNamespace(async_add_items=add),
        ),
    )
    fake = _with(hass, lidl, rema)
    result = await shoplist.async_to_shop(fake, lidl, "p", REMA_ID, [milk["id"], unknown["id"]])
    assert result == {"store": "REMA 1000", "sent": 2, "missing": []}
    add.assert_awaited_once_with([{"product_id": 5, "amount": 1}, {"name": "Xyzzy", "amount": 1}])
    answer = await ws("chains/send", plan_id="p", dealer_id=BILKA_ID, line_ids=[])
    assert "Log ind" in answer


async def test_where_items_come_from(lidl: MockConfigEntry, ws: Panel, site: Website) -> None:
    """The panel can tell a plan's items from the family's own, on both lists."""
    await log_in(lidl.runtime_data.planner.hass)
    beef, parsley, pasta = lines(lidl)
    pasta["must_have"] = True
    await ws("etilbud/send", plan_id="p", line_ids=[parsley["id"]])
    await ws("etilbud/add", name="Stearinlys")
    await on_lists(ws, beef, pasta)
    await ws("send", plan_id="p", line_ids=[beef["id"], pasta["id"]])
    await ws("list/add", name="Køkkenrulle")
    state = await ws("state")
    assert state["etilbud"]["read_at"]
    shared = {i["name"].split(" · ")[0]: i["came"] for i in state["etilbud"]["items"]}
    assert shared["Stearinlys"] is None
    from_plan = shared["Persille i potte"]
    plan = lidl.runtime_data.planner.store.get_plan("p")
    assert (from_plan["plan_id"], from_plan["start"]) == ("p", plan["start_date"])
    assert from_plan["end"] >= from_plan["start"]
    assert (from_plan["line_id"], from_plan["name"]) == (parsley["id"], "Persille")
    here = {i["name"]: i["came"] for i in state["rema_list"]["items"]}
    assert here["Køkkenrulle"] is None
    assert here["Hakket oksekød (500 g)"]["plan_id"] == "p"
    assert "must_have" not in here["Hakket oksekød (500 g)"]
    assert here[pasta["name"]]["must_have"] is True
    # What the plan counted the item at, and from which day: Lister shows the same price.
    meat = here["Hakket oksekød (500 g)"]
    assert (meat["cost"], meat["packages"]) == (beef["cost"], beef["packages"])
    assert meat["price_day"] == (beef.get("buy_from") or plan["start_date"])
    # An old plan's items are no longer told apart.
    plan["start_date"] = "2020-01-01"
    items = (await ws("state"))["rema_list"]["items"]
    assert [i["came"] for i in items] == [None] * 3


async def test_move_to_etilbudsavis_and_back(
    lidl: MockConfigEntry, ws: Panel, site: Website
) -> None:
    """An item is on one list at a time, and keeps its plan on the way."""
    beef = lines(lidl)[0]
    ids = {"dealer_id": LIDL, "to": "etilbud"}
    await ws("send", plan_id="p", line_id=beef["id"])
    await ws("list/add", name="KØKKENRULLE", amount=2)
    await ws("list/add", name="Bliver her")
    items = (await ws("state"))["rema_list"]["items"]
    assert "Forbind først" in await ws("list/move", **ids, item_ids=[items[0]["id"]])
    await log_in(lidl.runtime_data.planner.hass)
    await ws("list/item", item_id=items[0]["id"], amount=3)  # more of it since it was sent

    moved = await ws("list/move", **ids, item_ids=[i["id"] for i in items[:2]])
    assert moved == {"moved": 2, "missing": []}
    assert [name for name, *_ in await names(ws)] == ["Bliver her"]
    there = {i["came"]["name"] if i["came"] else i["name"]: i for i in
             (await ws("state"))["etilbud"]["items"]}  # fmt: skip
    assert (there["Hakket oksekød"]["count"], there["Hakket oksekød"]["shop"]) == (3, LIDL)
    assert (there["Køkkenrulle"]["count"], there["Køkkenrulle"]["came"]) == (2, None)
    line = lines(lidl)[0]
    assert line["sent"] and line["etilbud"]["on"] is True
    assert "ikke længere" in await ws("list/move", **ids, item_ids=[items[0]["id"]])

    back = await ws(
        "list/move", dealer_id=LIDL, to="shop", client_ids=[i["client_id"] for i in there.values()]
    )
    assert back["moved"] == 2 and site.names() == []
    assert sorted(await names(ws)) == [
        ("Bliver her", 1, False), ("Hakket oksekød (500 g)", 3, False), ("Køkkenrulle", 2, False),
    ]  # fmt: skip
    line = lines(lidl)[0]
    assert line["sent"] and "etilbud" not in line
    await lidl.runtime_data.planner.async_send("p", part="all")  # not sent a second time
    assert [n for n, *_ in await names(ws)].count("Hakket oksekød (500 g)") == 1


async def test_move_only_this_shops_items(lidl: MockConfigEntry, ws: Panel, site: Website) -> None:
    """r3drift: a phone that wasn't up to date moves another chain's item "to the shop": it
    stays in eTilbudsavis, and never comes on this shop's list."""
    await log_in(lidl.runtime_data.planner.hass)
    await ws("etilbud/add", name="Kaffe", dealer_id=COOP)
    await ws("etilbud/add", name="Te", dealer_id=LIDL)
    ids = [i["client_id"] for i in (await ws("state"))["etilbud"]["items"]]
    answer = await ws("list/move", dealer_id=LIDL, to="shop", client_ids=ids)
    assert answer["moved"] == 1
    assert ([n for n, *_ in await names(ws)], site.names()) == (["Te"], ["Kaffe"])


async def test_move_stops_halfway(lidl: MockConfigEntry, ws: Panel, site: Website) -> None:
    """What did not get to the other list stays where it was."""
    await log_in(lidl.runtime_data.planner.hass)
    for name in ("Kaffe", "Te"):
        await ws("etilbud/add", name=name, dealer_id=LIDL)
    ids = [i["client_id"] for i in (await ws("state"))["etilbud"]["items"]]
    client = lidl.runtime_data.client
    real = client.async_add_to_list

    async def add(*args: Any, **kwargs: Any) -> None:
        if kwargs["name"] == "Te":
            raise HomeAssistantError("nede")
        await real(*args, **kwargs)

    with patch.object(client, "async_add_to_list", add):
        answer = await ws("list/move", dealer_id=LIDL, to="shop", client_ids=ids)
    assert isinstance(answer, str)
    assert ([n for n, *_ in await names(ws)], site.names()) == (["Kaffe"], ["Te"])
    # Ticked off in the meantime: bought, and left alone.
    await ws("etilbud/tick", client_id=ids[1], ticked=True)
    assert (await ws("list/move", dealer_id=LIDL, to="shop", client_ids=ids))["moved"] == 0


async def test_move_with_a_webshops_basket(
    hass: HomeAssistant, lidl: MockConfigEntry, ws: Panel, site: Website
) -> None:
    """Bilka's items: from eTilbudsavis to the basket as products, and back again."""
    await log_in(hass)
    planner = lidl.runtime_data.planner
    await async_add_offer(planner, "p", {"dealer_id": BILKA_ID, "heading": "Letmælk", "price": 10})
    milk = lines(lidl)[-1]
    planner.chains.async_offers.side_effect = lambda _dealer, force=False: []
    await ws("etilbud/send", plan_id="p", line_ids=[milk["id"]])
    for name in ("Æg", "Xyzzy"):
        await ws("etilbud/add", name=name, dealer_id=BILKA_ID)
    ids = [i["client_id"] for i in (await ws("state"))["etilbud"]["items"]]
    client = _webshop(
        {"letmælk": [_product(5, "Letmælk", 10.0)], "æg": [_product(7, "Æg", 20.0)]}, FakeCart()
    )
    added: list[dict[str, Any]] = []
    taken: list[dict[str, Any]] = []

    async def add(items: list[dict[str, Any]], on_added: Any, before_write: Any = None) -> None:
        for item in items:
            added.append(item)
            on_added(item)

    async def take(items: list[dict[str, Any]], before_write: Any = None) -> None:
        for item in items:
            item["state"] = "off"
        taken.extend(items)

    bilka = SimpleNamespace(
        entry_id="b",
        data={"store": BILKA_ID},
        runtime_data=SimpleNamespace(
            client=client,
            shopping_list=SimpleNamespace(
                async_add_items=add, async_take_items=take, async_refresh=AsyncMock(), data=None
            ),
        ),
    )
    fake = _with(hass, lidl, bilka)
    where: dict[str, Any] = {"item_ids": [], "line_ids": [], "client_ids": []}
    result = await shoplist.async_move(
        fake, lidl, BILKA_ID, shared=False, **{**where, "client_ids": ids}
    )
    assert result["missing"] == ["Xyzzy"]  # a basket has no room for just a name
    assert milk["cart"] and "etilbud" not in milk
    assert 5 in [item["product_id"] for item in added]
    assert "Xyzzy" in site.names() and "Letmælk" not in site.names()

    back = await shoplist.async_move(
        fake, lidl, BILKA_ID, shared=True, **{**where, "line_ids": [milk["id"]]}
    )
    assert back["moved"] == 1 and "Letmælk" in site.names()
    assert "cart" not in milk and milk["etilbud"]["on"] is True
    assert taken == [{"product_id": 5, "name": "Letmælk", "amount": 1, "state": "off"}]


async def test_own_product_is_remembered(
    hass: HomeAssistant, init_integration: MockConfigEntry, mock_client: MagicMock
) -> None:
    """A product of the family's own is the same product when it is moved back."""
    shared = shoplist.etilbud_list(hass)
    shared.data["products"] = {"x": {"shop": REMA_ID, "id": 25506}}
    assert shared.product_of("x", REMA_ID) == 25506
    assert shared.product_of("x", BILKA_ID) is None
    assert shared.product_of("y", REMA_ID) is None


async def test_from_the_basket_to_the_lists(
    lidl: MockConfigEntry, ws: Panel, hass: HomeAssistant, site: Website
) -> None:
    """A plan's items wait in its basket until the family puts them on a shop's list."""
    planner = lidl.runtime_data.planner
    beef, parsley, pasta = lines(lidl)
    state = (await ws("state"))["lists"]
    assert [line["id"] for line in state["lines"]] == [parsley["id"]]  # already in 365discount
    week = state["weeks"][0]
    assert (week["plan_id"], week["waiting"], week["replaced"]) == ("p", 2, False)

    pick = {"dealer_id": COOP, "price": 30.0, "heading": "Oksekød (1 KG)", "packages": 1}
    both = [{"line_id": beef["id"], **pick}, {"line_id": pasta["id"], "dealer_id": LIDL}]
    assert await ws("list/put", plan_id="p", picks=both) == {"count": 2}
    assert (beef["buy_at"], beef["packages"], beef["cost"], beef["home_packages"]) == (
        COOP, 1, 30.0, 2,
    )  # fmt: skip
    assert pasta["listed"] and not pasta.get("buy_at") and await names(ws) == []
    assert (await ws("state"))["lists"]["weeks"][0]["waiting"] == 0
    assert isinstance(await on_lists(ws, pasta), str)  # on a list already

    # Only what is asked for goes to the app; the rest can come back to the basket.
    await ws("send", plan_id="p", line_ids=[pasta["id"]])
    assert await names(ws) == [("Spaghetti", 1, False)]
    assert planner.store.get_plan("p")["status"] == "sent"
    assert await ws("list/take_back", plan_id="p") == {"count": 1}
    beef = lines(lidl)[0]
    # Counted again: the dinner takes 500 g.
    assert (beef["packages"], beef.get("buy_at"), beef.get("listed")) == (1, None, None)
    assert "Lister" in await ws("list/take_back", plan_id="p")
    assert isinstance(await ws("list/take_back", plan_id="x"), str)
    assert isinstance(await ws("list/put", plan_id="x", picks=[{"line_id": "y"}]), str)

    # Added on the lists page: straight on the list, and not in the basket.
    line = await ws("plan/add", plan_id="p", name="Kaffe", listed=True)
    assert line["listed"]
    # Moved home again it takes as many packages as it did here.
    await ws("plan/line", plan_id="p", line_id=beef["id"], packages=2)
    await ws("list/put", plan_id="p", picks=[both[0]])
    assert lines(lidl)[0]["packages"] == 1
    await async_move_line(planner, "p", lines(lidl)[0]["id"], None)
    assert (lines(lidl)[0]["packages"], lines(lidl)[0]["listed"] is not None) == (2, True)


async def test_unsure_items_are_looked_at_first(lidl: MockConfigEntry, ws: Panel) -> None:
    """The family's setting for unsure items holds when a basket is put on the lists."""
    store = lidl.runtime_data.store
    beef, _parsley, pasta = lines(lidl)
    beef["confidence"] = "low"
    store.settings["uncertain_items"] = "review"
    assert "1 vare" in await on_lists(ws, beef, pasta)
    store.settings["uncertain_items"] = "skip"
    assert await on_lists(ws, beef, pasta) == {"count": 1}
    assert not beef.get("listed")
    assert await on_lists(ws, beef) == {"count": 1}  # pressed for this one


async def test_bought_in_another_shop(lidl: MockConfigEntry, ws: Panel, site: Website) -> None:
    """An item on any list can be bought in another shop; it leaves the list it was on."""
    await log_in(lidl.runtime_data.planner.hass)
    beef, _parsley, pasta = lines(lidl)
    await ws("etilbud/send", plan_id="p", line_ids=[beef["id"]])
    await ws("send", plan_id="p", line_ids=[pasta["id"]])
    await ws("list/add", name="KAFFE", amount=2)
    await ws("etilbud/add", name="Lys", dealer_id=COOP)
    offer = {"price": 25.0, "heading": "Oksekød", "offer_id": "x1"}
    client_id = beef["etilbud"]["id"]
    assert await ws("list/switch", item={"client_id": client_id}, dealer_id=COOP, **offer)
    assert site.names() == ["Lys"]
    beef = lines(lidl)[0]
    assert (beef["buy_at"], beef["cost"], beef.get("sent")) == (COOP, 50.0, None)
    assert await ws("list/switch", item={"plan_id": "p", "line_id": beef["id"]}, dealer_id=None)
    assert "buy_at" not in lines(lidl)[0]

    items = {i["name"]: i["id"] for i in (await ws("state"))["rema_list"]["items"]}
    for item_id in items.values():
        assert await ws("list/switch", item={"item_id": item_id}, dealer_id=COOP) is True
    assert await names(ws) == []
    coffee = lines(lidl)[-1]
    assert (coffee["chain_heading"], coffee["packages"], coffee["buy_at"]) == ("Kaffe", 2, COOP)
    assert lines(lidl)[2]["buy_at"] == COOP and not lines(lidl)[2].get("sent")
    lamp = site.row("Lys")["clientId"]
    assert await ws("list/switch", item={"client_id": lamp}, dealer_id=LIDL) is True
    assert (lines(lidl)[-1]["name"], site.names()) == ("Lys", [])
    assert isinstance(await ws("list/switch", item={"item_id": 99}, dealer_id=COOP), str)


async def test_all_lists_are_compared(
    lidl: MockConfigEntry, ws: Panel, hass: HomeAssistant, site: Website
) -> None:
    """Every item that isn't bought counts, wherever it is."""
    await log_in(hass)
    beef, parsley, pasta = lines(lidl)
    pasta["product"] = {"id": 1, "name": "SPAGHETTI", "underline": "500 GR.", "price": 8.0}
    assert [r["id"] for r in shoplist.list_lines(hass, lidl)] == [f"c{parsley['id']}"]
    await on_lists(ws, beef, pasta)
    await ws("etilbud/send", plan_id="p", line_ids=[beef["id"]])
    await ws("etilbud/add", name="Lys", dealer_id=COOP)
    await ws("etilbud/add", name="Sæbe")
    await ws("list/add", name="Kaffe")
    rows = {row["name"]: row for row in shoplist.list_lines(hass, lidl)}
    assert sorted(rows) == ["Hakket oksekød", "Kaffe", "Lys", "Persille", "Spaghetti", "Sæbe"]
    assert (rows["Spaghetti"]["cost"], rows["Spaghetti"]["elsewhere"]) == (8.0, False)
    assert (rows["Hakket oksekød"]["packages"], rows["Lys"]["elsewhere"]) == (2, True)
    offers = [
        {"id": "o", "dealer_id": COOP, "heading": "Spaghetti", "description": "500 g",
         "quantity": "500 g", "price": 4.0, "valid_from": None, "valid_to": None}
    ]  # fmt: skip
    lidl.runtime_data.store.settings["chains"] = [COOP]
    lidl.runtime_data.planner.chains.async_offers.side_effect = lambda *_a, **_k: offers
    found = (await ws("list/compare"))["lines"]
    assert {key: hit["saving"] for key, hit in found.items()} == {f"l{pasta['id']}": 4.0}
    result = await ws("baskets/compare")
    assert (result["own"]["count"], result["shops"]) == (6, [])


async def test_a_plan_made_again(lidl: MockConfigEntry, ws: Panel, site: Website) -> None:
    """A new plan for the same days: what the old one put on the lists is marked, and can go."""
    await log_in(lidl.runtime_data.planner.hass)
    beef, _parsley, pasta = lines(lidl)
    await ws("etilbud/send", plan_id="p", line_ids=[beef["id"]])
    await on_lists(ws, pasta)
    store = lidl.runtime_data.store
    new = {**store.get_plan("p"), "id": "q", "shopping": [{**pasta, "id": "n", "listed": None}]}
    await store.async_add_plan(new)
    state = await ws("state")
    assert [w["plan_id"] for w in state["lists"]["weeks"]] == ["q"]
    old = [line for line in state["lists"]["lines"] if line["came"]["replaced"]]
    assert {line["name"] for line in old} == {"Hakket oksekød", "Persille", "Spaghetti"}
    assert state["etilbud"]["items"][0]["came"]["replaced"] is True
    only = {"client_ids": [beef["etilbud"]["id"]], "line_ids": [line["id"] for line in old]}
    assert (await ws("list/empty", only=only))["removed"] >= 3
    assert site.names() == [] and (await ws("state"))["lists"]["lines"] == []
    assert store.get_plan("q")["shopping"][0]["id"] == "n"  # the new one's basket is left
    assert await ws("list/undo") is True
    assert len((await ws("state"))["lists"]["lines"]) >= 3 and len(site.names()) == 1


async def test_an_offer_keeps_its_link(lidl: MockConfigEntry, ws: Panel, site: Website) -> None:
    """An offer in the family's own shop is still that offer in eTilbudsavis, however it got there."""
    planner = lidl.runtime_data.planner
    await log_in(planner.hass)
    cheese = {"id": "offer-cheese", "heading": "MILBONA  Smøreost", "price": 9.95}
    found = {
        LIDL: [
            offer(LIDL, "MILBONA  Smøreost", 9.95, id="offer-cheese"),
            offer(LIDL, "Spaghetti", 8.0),
        ]
    }
    ids = {"dealer_id": LIDL, "to": "etilbud"}
    with patch.object(
        planner.chains, "async_offers", AsyncMock(side_effect=lambda d, force=False: found[d])
    ):
        # Without a plan: on the shop's own list first, and from there.
        await ws("chains/rema_add", offer=cheese)
        item = (await ws("state"))["rema_list"]["items"][0]
        await ws("list/move", **ids, item_ids=[item["id"]])
        row = site.rows[7][-1]
        assert (row["offer"]["publicOfferId"], row["offer"]["price"]) == ("offer-cheese", 9.95)
        shown = (await ws("state"))["etilbud"]["items"][-1]
        assert (shown["shop"], shown["price"]) == (LIDL, 9.95)
        # With a plan.
        site.rows[7].clear()
        await ws("chains/rema_add", offer=cheese, plan_id="p", listed=True)
        pasta, line = lines(lidl)[2], lines(lidl)[-1]
        await on_lists(ws, pasta)
        await ws("etilbud/send", plan_id="p", line_ids=[line["id"], pasta["id"]])
        rows = {r["name"].split(" · ")[0]: r.get("offer") for r in site.rows[7]}
        assert rows["MILBONA Smøreost"]["publicOfferId"] == "offer-cheese"
        assert rows[pasta["name"]] is None  # an ingredient that is only called the same
        # Typed, with exactly the offer's name; and something that isn't on offer.
        site.rows[7].clear()
        await ws("etilbud/add", name="milbona smøreost", dealer_id=LIDL)
        await ws("etilbud/add", name="Smøreost", dealer_id=LIDL)
        assert [bool(r.get("offer")) for r in site.rows[7]] == [True, False]


async def test_a_product_on_offer_keeps_its_link(
    lidl: MockConfigEntry, ws: Panel, site: Website
) -> None:
    """REMA's products are linked to the offer that covers them; not to one that looks alike."""
    planner = lidl.runtime_data.planner
    shared = await log_in(planner.hass)
    found = [
        offer(LIDL, "Lurpak bagning", 12.0),
        offer(LIDL, "Lurpak smør, smørbar eller plantebaseret", 7.0, id="offer-butter"),
        offer(LIDL, "Lurpak næste uge", 5.0, valid_from="2026-10-25T22:00:00+0000"),
    ]
    covers = {"offer-lurpak bagning": (1,), "offer-butter": (25506, 2)}

    async def products(offers: list[Any]) -> list[Any]:
        assert "offer-lurpak næste uge" not in [o.id for o in offers]
        return [SimpleNamespace(product_ids=covers.get(o.id)) for o in offers]

    def own(product_id: int, name: str, **product: Any) -> dict[str, Any]:
        return {"name": name, "product_id": product_id, "product": {"price": 7.0, **product}}

    rows = [
        own(25506, "Lurpak smørbar", is_on_discount=True),
        own(25506, "Lurpak smørbar", is_on_discount=False),
        own(99, "Lurpak light"),
    ]
    with (
        patch.object(planner.chains, "async_offers", AsyncMock(return_value=found)),
        patch.object(planner.client, "async_get_offer_products", side_effect=products),
    ):
        rows_in = [(None, r) for r in rows]
        assert await shared.async_bring(planner, LIDL, rows_in, [1] * 3, ["a", "b", "c"]) == [
            0,
            1,
            2,
        ]
    assert [(r.get("offer") or {}).get("publicOfferId") for r in site.rows[7]] == [
        "offer-butter",
        None,
        None,
    ]


def test_two_items_of_one_name_are_a_line_each() -> None:
    """Two rows of the same on the shop's list (an older version made them) are one line
    each: moving one of them doesn't take both lines along."""
    line = {"name": "Spaghetti", "amount": 400, "unit": "g", "packages": 1, "sent": "x"}
    plan = {"start_date": "2026-10-18", "shopping": [{**line, "id": "a"}, {**line, "id": "b"}]}
    name = list_entry(line)["name"]
    items = [
        ShoppingListItem(id=n, name=name, bought=False, amount=1, product_id=None) for n in (1, 2)
    ]
    with patch("custom_components.middagsro.shoplist.recent_plans", return_value=[plan]):
        found = shoplist._lines_of(MagicMock(), items)
        both = shoplist._lines_of(MagicMock(), [replace(items[0], amount=2)])
    assert {key: [x["id"] for _p, x in lines] for key, lines in found.items()} == {
        1: ["a"],
        2: ["b"],
    }
    assert [x["id"] for _p, x in both[1]] == ["a", "b"]
