"""Tests for the one shopping list: ticking, sending to a shop, emptying and undoing."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.typing import WebSocketGenerator

from custom_components.middagsro import shoplist
from custom_components.middagsro.bilka import BILKA_ID
from custom_components.middagsro.chains import REMA_ID, async_add_offer, async_move_line
from custom_components.middagsro.etilbud import EtilbudError
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError

from .test_baskets import FakeCart, _product, _webshop
from .test_etilbud import COOP, LIDL, Website, lidl, lines, log_in, site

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
    beef, parsley, _pasta = lines(lidl)
    planner = lidl.runtime_data.planner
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
    assert not lines(lidl)[2].get("skipped")
    assert await ws("list/undo") is True
    assert [line["name"] for line in lines(lidl)][-1] == "Kaffe"
    assert sorted(site.names()) == ["Hakket oksekød 8-12%", "Persille i potte", "Stearinlys"]
    await shared.async_refresh(force=True)
    assert len(site.rows[7]) == 3  # nothing is taken for left over


async def test_empty_one_shop(lidl: MockConfigEntry, ws: Panel) -> None:
    """Shopped in one shop: only its ticked items go."""
    beef, parsley, pasta = lines(lidl)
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
    assert (await ws("list/empty"))["removed"] == 0
    assert isinstance(await ws("list/refill", plan_id="x"), str)


async def test_empty_when_a_list_is_away(lidl: MockConfigEntry, ws: Panel, site: Website) -> None:
    """One list can't be reached: the rest is emptied, and the family is told."""
    await log_in(lidl.runtime_data.planner.hass)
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
    assert "ikke længere" in await ws("etilbud/item", client_id="x", delete=True)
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
