"""Tests for 3.1.1: REMA 1000 as an extra shop, and the shared list in eTilbudsavis."""

from __future__ import annotations

import base64
from collections.abc import AsyncGenerator, Awaitable, Callable
from datetime import timedelta
import json
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import aiohttp
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed
from pytest_homeassistant_custom_component.typing import WebSocketGenerator

from custom_components.middagsro import etilbud as et, watch
from custom_components.middagsro.api import Product, RemaClient
from custom_components.middagsro.chains import (
    REMA_ID,
    ChainError,
    async_chain_line,
    async_clear_chain,
    async_move_line,
)
from custom_components.middagsro.const import DOMAIN
from custom_components.middagsro.diagnostics import async_get_config_entry_diagnostics
from custom_components.middagsro.store_client import CONF_STORE
from custom_components.middagsro.store_selection import _copy_plan
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError

from .conftest import CURRENT, NOW, OFFERS, UPCOMING, make_plan, store_data

LIDL, COOP = "71c90", "DWZE1w"
MAIL = "familie@example.com"
type Ws = Callable[..., Awaitable[dict[str, Any]]]


def offer(dealer_id: str, heading: str, price: float, **more: Any) -> dict[str, Any]:
    """An offer as chains.offer_dict gives it."""
    return {
        "id": f"offer-{heading.lower()}",
        "heading": heading,
        "description": "400 g",
        "price": price,
        "pre_price": None,
        "quantity": None,
        "valid_from": "2026-10-10T22:00:00+0000",
        "valid_to": "2026-10-30T21:59:59+0000",
        "dealer_id": dealer_id,
        "image": "https://example.com/x.webp",
        **more,
    }


class Website:
    """eTilbudsavis' website: one account with its lists, as the calls see it."""

    def __init__(self) -> None:
        self.lists = [{"id": 7, "name": "Familien"}]
        self.rows: dict[int, list[dict[str, Any]]] = {7: [], 8: []}
        self.calls: list[tuple[str, Any]] = []
        self.status: dict[str, int] = {}  # path -> the status it answers with
        self.lose_answer = 0  # adds that get there, but whose answer is lost
        self.reject_offers = False
        self.swallow = False  # says yes to an add, but doesn't put it on the list
        self.raw: Any = None  # answers a query with this instead
        self.cookies: dict[str, Any] = {}
        self._next = 100

    def row(self, name: str, list_id: int = 7) -> dict[str, Any]:
        return next(r for r in self.rows[list_id] if r["name"].split(" · ")[0] == name)

    def names(self, list_id: int = 7) -> list[str]:
        return [r["name"].split(" · ")[0] for r in self.rows[list_id]]

    def put(self, item: dict[str, Any], list_id: int = 7) -> None:
        self._next += 1
        self.rows[list_id].append({"id": self._next, "ticked": False, "isActive": True, **item})

    def post(self, url: str, *, json: Any, headers: dict[str, str], timeout: Any) -> Any:
        path = url.removeprefix(et.BASE)
        self.calls.append((path, json))
        resp = MagicMock()
        resp.status, resp.cookies = self.status.get(path, 200), self.cookies
        body: Any = None
        if resp.status == 200:
            if not path.startswith("/api/auth"):
                assert "t0ken" in headers["Cookie"]
            body = self._answer(path, json)
            if isinstance(body, int):
                resp.status = body
        resp.text = AsyncMock(return_value="" if body is None else _dump(body))
        context = MagicMock()
        context.__aenter__ = AsyncMock(return_value=resp)
        context.__aexit__ = AsyncMock(return_value=False)
        if path == "/api/shopping-list-add-item" and resp.status == 200 and self.lose_answer:
            self.lose_answer -= 1
            context.__aenter__ = AsyncMock(side_effect=TimeoutError)
        return context

    def _answer(self, path: str, data: Any) -> Any:  # noqa: PLR0911
        if path == "/api/auth-otp-initialize":
            return {"otpId": "otp-1"}
        if path == "/api/auth-otp-finalize":
            return {"token": "t0ken"} if data["otp"] == "123456" else 400
        if path == "/":
            if self.raw is not None:
                return self.raw
            name, params = json.loads(base64.b64decode(data["data"][0]))
            if name == "shoppingLists":
                return [{"value": self.lists}]
            return [{"value": self.rows[params["shoppingListId"]]}]
        rows = self.rows[data["shoppingListId"]]
        if path == "/api/shopping-list-add-item":
            if self.reject_offers and "offer" in data["item"]:
                return 422
            if not self.swallow:
                self.put(data["item"], data["shoppingListId"])
        elif path == "/api/shopping-list-update-item":
            row = next(r for r in rows if r.get("clientId") == data["item"]["clientId"])
            row.update(ticked=data["item"]["ticked"], count=data["item"]["count"])
        else:
            rows[:] = [r for r in rows if r["id"] != data["itemId"]]
        return {}


_dump = json.dumps


@pytest.fixture
def site() -> Any:
    """The website, instead of the real one."""
    site = Website()
    with patch.object(et, "async_create_clientsession", return_value=site):
        yield site


@pytest.fixture
async def lidl(
    hass: HomeAssistant,
    hass_storage: dict[str, Any],
    mock_panel: tuple[AsyncMock, MagicMock],
    freezer: Any,
    site: Website,
) -> AsyncGenerator[MockConfigEntry]:
    """Middagsro for Lidl: Hakket oksekød and Spaghetti there, Persille in 365discount."""
    freezer.move_to(NOW)
    await hass.config.async_set_time_zone("Europe/Copenhagen")
    entry = MockConfigEntry(
        domain=DOMAIN, unique_id=f"store_{LIDL}", data={CONF_STORE: LIDL}, title="Middagsro – Lidl"
    )
    entry.add_to_hass(hass)
    plan = make_plan("p", start="2026-10-18")
    for line in plan["shopping"]:
        for key in ("product", "product_id", "offer", "offer_name", "avis_item", "buy_from"):
            line.pop(key, None)
    beef, parsley, pasta = plan["shopping"]
    beef.update(offer_name="Hakket oksekød 8-12%", amount=500, unit="g", packages=2)
    parsley.update(buy_at=COOP, chain_heading="Persille i potte", chain_price=12.0, packages=1)
    pasta.update(amount=None, unit=None)
    store_data(hass_storage, entry.entry_id, plans=[plan])
    with (
        patch.object(RemaClient, "async_get_catalogs", AsyncMock(return_value=[CURRENT, UPCOMING])),
        patch.object(RemaClient, "async_get_offers", AsyncMock(return_value=OFFERS)),
    ):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        found = {
            LIDL: [offer(LIDL, "Hakket oksekød 8-12%", 39.95)],
            COOP: [offer(COOP, "Persille i potte", 12.0)],
        }
        planner = entry.runtime_data.planner
        with patch.object(
            planner.chains, "async_offers", AsyncMock(side_effect=lambda d, force=False: found[d])
        ):
            yield entry


async def log_in(hass: HomeAssistant) -> et.EtilbudList:
    """Log in as the family does."""
    shared = et.etilbud_list(hass)
    await shared.async_send_code(MAIL)
    await shared.async_confirm_code("123 456")
    return shared


async def settle(hass: HomeAssistant, freezer: Any) -> None:
    """Let a change made here reach the list."""
    freezer.tick(3)
    async_fire_time_changed(hass)
    await hass.async_block_till_done()


def lines(entry: MockConfigEntry) -> list[dict[str, Any]]:
    """The plan's lines: beef, parsley, pasta."""
    result: list[dict[str, Any]] = entry.runtime_data.store.get_plan("p")["shopping"]
    return result


# ------------------------------------------------------------------ REMA 1000 as an extra shop


async def test_rema_is_an_extra_shop(
    hass: HomeAssistant, lidl: MockConfigEntry, hass_ws_client: WebSocketGenerator
) -> None:
    """REMA 1000 can be saved, searched and bought in when the family shops in Lidl."""
    planner = lidl.runtime_data.planner
    client = await hass_ws_client(hass)
    await client.send_json(
        {
            "id": 1,
            "type": "middagsro/settings",
            "settings": {**planner.store.settings, "chains": [REMA_ID, COOP, LIDL]},
        }
    )
    assert (await client.receive_json())["result"]["chains"] == [REMA_ID, COOP, LIDL]
    asked: list[str] = []

    async def offers(dealer_id: str, force: bool = False) -> list[dict[str, Any]]:
        asked.append(dealer_id)
        return [offer(dealer_id, "Kaffe", 30.0)]

    planner.store.watch = [{"key": "kaffe", "text": "kaffe"}]
    with patch.object(planner.chains, "async_offers", side_effect=offers):
        deals = (await watch.async_deals(planner))[0]["deals"]
        assert [k[1] for k in await planner._async_chain_offers([NOW.date()])] == [REMA_ID, COOP]
    assert asked == [LIDL, REMA_ID, COOP, REMA_ID, COOP]  # the own shop is not asked twice
    assert [watch.deal_line(d)[:12] for d in deals] == [
        "🛒 Lidl: Kaff",
        "🏷️ REMA 1000",
        "🏷️ 365discou",
    ]
    line = lines(lidl)[0]
    await client.send_json(
        {
            "id": 2,
            "type": "middagsro/chains/move",
            "plan_id": "p",
            "line_id": line["id"],
            "dealer_id": REMA_ID,
        }
    )
    assert (await client.receive_json())["success"]
    assert lines(lidl)[0]["buy_at"] == REMA_ID


def test_watch_names_the_own_shop() -> None:
    """An own-shop product on offer is that shop's, not always REMA 1000's."""
    product = MagicMock(spec=Product, upcoming_from=None, price_valid_to=None)
    product.configure_mock(name="Kaffe", id=1, price=30.0, normal_price=50.0, is_campaign=False)
    product.is_advertised, product.underline, product.image = True, "400 g", None
    deal = watch._own_deal(product, NOW, "nemlig")
    assert deal is not None
    assert watch.chain_name(deal["dealer_id"]) == "Nemlig.com"
    assert watch.deal_line({**deal, "own": True}).startswith("🛒 Nemlig.com: Kaffe")


# ------------------------------------------------------------------ login


async def test_log_in_and_out(
    hass: HomeAssistant,
    lidl: MockConfigEntry,
    site: Website,
    hass_ws_client: WebSocketGenerator,
    hass_storage: dict[str, Any],
) -> None:
    """A code by e-mail; the only list is chosen; the token never reaches the panel."""
    client = await hass_ws_client(hass)
    n = 0

    async def ws(kind: str, **msg: Any) -> dict[str, Any]:
        nonlocal n
        n += 1
        await client.send_json({"id": n, "type": f"middagsro/{kind}", **msg})
        result: dict[str, Any] = await client.receive_json()
        return result

    assert (await ws("state"))["result"]["etilbud"]["ready"] is False
    assert site.calls == []  # nothing is asked before somebody logs in
    assert not (await ws("etilbud/login", code="123456"))["success"]  # no code asked for yet
    assert not (await ws("etilbud/code", email="familie"))["success"]
    assert (await ws("etilbud/code", email=f" {MAIL} "))["result"]["code_sent"]
    wrong = await ws("etilbud/login", code="000000")
    assert "Koden passer ikke" in wrong["error"]["message"]
    done = (await ws("etilbud/login", code="123456"))["result"]
    assert (done["ready"], done["list_name"], done["email"]) == (True, "Familien", MAIL)
    assert "t0ken" not in _dump(await ws("state"))
    assert "t0ken" not in _dump(await async_get_config_entry_diagnostics(hass, lidl), default=str)

    site.lists.append({"id": 8, "name": "Sommerhus"})
    assert len((await ws("etilbud/lists"))["result"]["lists"]) == 2
    assert (await ws("etilbud/choose", list_id=8))["result"]["list_name"] == "Sommerhus"
    assert not (await ws("etilbud/choose", list_id=9))["success"]
    assert (await ws("etilbud/refresh", force=True))["success"]
    assert (await ws("etilbud/logout"))["result"]["logged_in"] is False
    assert hass_storage[et.STORAGE_KEY]["data"] == {}
    assert not (await ws("etilbud/send", plan_id="p"))["success"]


async def test_more_lists_are_chosen_between(
    hass: HomeAssistant, lidl: MockConfigEntry, site: Website
) -> None:
    """With several lists, nothing is used until the family has picked one."""
    site.lists.append({"id": 8, "name": "Sommerhus"})
    shared = await log_in(hass)
    assert (shared.ready, len(shared.public()["lists"])) == (False, 2)
    await shared.async_refresh(force=True)  # nothing to read yet
    await shared.async_choose(8)
    assert shared.ready


async def test_login_runs_out(
    hass: HomeAssistant, lidl: MockConfigEntry, site: Website, freezer: Any
) -> None:
    """The family is asked to log in again, and the same list goes on where it was."""
    shared = await log_in(hass)
    await shared.async_send(lidl.runtime_data.planner, "p")
    site.status["/"] = 401
    freezer.tick(timedelta(seconds=et.POLL_SECONDS + 1))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    state = shared.public()
    assert (state["expired"], state["ready"]) == (True, False)
    assert "Log ind" in state["error"]
    site.status.clear()
    site.row("Persille i potte")["ticked"] = True
    await log_in(hass)
    assert shared.ready
    assert lines(lidl)[1]["bought"] is True  # ticked while we were logged out


async def test_the_list_is_read_after_a_start(
    hass: HomeAssistant, lidl: MockConfigEntry, site: Website, freezer: Any
) -> None:
    """What is on the list is known soon after Home Assistant has started."""
    shared = await log_in(hass)
    site.put({"clientId": "a", "name": "Kaffe", "count": 1})
    assert await hass.config_entries.async_unload(lidl.entry_id)
    shared.items, shared._read_at = [], None
    assert shared.public()["read"] is False
    assert await hass.config_entries.async_setup(lidl.entry_id)
    await hass.async_block_till_done()
    freezer.tick(et.FIRST_SECONDS + 1)
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert shared.public()["read"] is True
    assert [item["name"] for item in shared.public()["items"]] == ["Kaffe"]


async def test_the_website_renews_the_login(
    hass: HomeAssistant, lidl: MockConfigEntry, site: Website, hass_storage: dict[str, Any]
) -> None:
    """A new token in an answer is kept."""
    shared = await log_in(hass)
    site.cookies = {et.COOKIE: MagicMock(value="%7B%22token%22%3A%22t0ken-2%22%7D")}
    await shared.async_refresh(force=True)
    assert hass_storage[et.STORAGE_KEY]["data"]["token"] == "t0ken-2"
    site.cookies = {et.COOKIE: MagicMock(value="noget andet")}
    await shared.async_refresh(force=True)
    assert shared.data["token"] == "t0ken-2"


# ------------------------------------------------------------------ over


async def test_send(hass: HomeAssistant, lidl: MockConfigEntry, site: Website) -> None:
    """Every item under its shop, offers as offers, and nothing twice."""
    shared = await log_in(hass)
    planner = lidl.runtime_data.planner
    lines(lidl)[2]["buy_from"] = "2026-10-22"
    await shared.async_send(planner, "p")
    beef, parsley, pasta = (
        site.row("Hakket oksekød 8-12%"),
        site.row("Persille i potte"),
        site.row("Spaghetti"),
    )
    assert (beef["businessPublicId"], beef["count"]) == (LIDL, 2)
    # The amount is in the name: the list doesn't keep a note.
    assert beef["name"] == "Hakket oksekød 8-12% · i alt 500 g"
    assert "shortDescription" not in beef
    assert beef["offer"]["publicOfferId"] == "offer-hakket oksekød 8-12%"
    assert (beef["offer"]["price"], beef["offer"]["currencyCode"]) == (39.95, "DKK")
    assert (parsley["businessPublicId"], parsley["offer"]["price"]) == (COOP, 12)
    assert isinstance(parsley["offer"]["price"], int)
    assert (pasta["businessPublicId"], pasta.get("offer")) == (LIDL, None)
    assert pasta["name"] == "Spaghetti · fra 22/10"
    plan = planner.store.get_plan("p")
    assert [bool(line.get("sent")) for line in plan["shopping"]] == [True, False, True]
    assert plan["status"] == "sent"
    with pytest.raises(HomeAssistantError, match="sendt i forvejen"):
        await shared.async_send(planner, "p")
    assert len(site.rows[7]) == 3
    # The normal send has nothing left either, and the plan isn't made again on top of it.
    await planner.async_send("p", part="all")
    assert (await planner.client.async_get_primary_list()).items == []
    with pytest.raises(HomeAssistantError):
        await planner.async_start_update("p")


async def test_lost_answer_is_not_sent_twice(
    hass: HomeAssistant, lidl: MockConfigEntry, site: Website
) -> None:
    """The item got there but the answer didn't: the next send only sends the rest."""
    shared = await log_in(hass)
    planner = lidl.runtime_data.planner
    site.lose_answer = 1
    with pytest.raises(HomeAssistantError, match="forbindelse"):
        await shared.async_send(planner, "p")
    assert [bool(line.get("sent")) for line in lines(lidl)] == [True, False, False]
    await shared.async_send(planner, "p")
    assert sorted(site.names()) == ["Hakket oksekød 8-12%", "Persille i potte", "Spaghetti"]


async def test_lost_answer_and_lost_list(
    hass: HomeAssistant, lidl: MockConfigEntry, site: Website
) -> None:
    """Neither the answer nor the list could be read: found on the list next time."""
    shared = await log_in(hass)
    site.lose_answer = 1
    read = et.EtilbudClient.async_items
    reads = 0

    async def items(self: et.EtilbudClient, list_id: int) -> list[dict[str, Any]]:
        nonlocal reads
        reads += 1
        if reads == 2:
            raise et.EtilbudError("væk")
        return await read(self, list_id)

    with patch.object(et.EtilbudClient, "async_items", items):
        with pytest.raises(HomeAssistantError, match="forbindelse"):
            await shared.async_send(lidl.runtime_data.planner, "p")
        assert not any(line.get("sent") for line in lines(lidl))
        await shared.async_send(lidl.runtime_data.planner, "p")
    assert len(site.rows[7]) == 3
    assert lines(lidl)[0]["sent"]


async def test_offer_not_accepted(
    hass: HomeAssistant, lidl: MockConfigEntry, site: Website
) -> None:
    """The item still gets there, under its shop and with the price in its name."""
    shared = await log_in(hass)
    site.reject_offers = True
    await shared.async_send(lidl.runtime_data.planner, "p")
    beef = site.row("Hakket oksekød 8-12%")
    assert (beef["businessPublicId"], beef["name"].split(" · ", 1)[1]) == (
        LIDL,
        "i alt 500 g · 39,95 kr.",
    )
    assert site.row("Persille i potte")["name"] == "Persille i potte · 12 kr."


async def test_not_confirmed_stays_here(
    hass: HomeAssistant, lidl: MockConfigEntry, site: Website
) -> None:
    """Said yes, but not on the list: the items are still in the basket here."""
    shared = await log_in(hass)
    site.swallow = True
    with pytest.raises(HomeAssistantError, match="3 af 3 varer"):
        await shared.async_send(lidl.runtime_data.planner, "p")
    assert not any(line.get("sent") for line in lines(lidl))
    site.swallow = False
    await shared.async_send(lidl.runtime_data.planner, "p")
    assert len(site.rows[7]) == 3


@pytest.mark.parametrize("status", [400, 429, 500])
async def test_send_refused(
    hass: HomeAssistant, lidl: MockConfigEntry, site: Website, status: int
) -> None:
    """Refused: the family is told, and nothing counts as sent."""
    shared = await log_in(hass)
    site.status["/api/shopping-list-add-item"] = status
    with pytest.raises(HomeAssistantError):
        await shared.async_send(lidl.runtime_data.planner, "p")
    assert not any(line.get("sent") for line in lines(lidl))


async def test_send_checks_the_plan(
    hass: HomeAssistant, lidl: MockConfigEntry, site: Website
) -> None:
    """No such plan, a dish nobody has said yes to, and offers that can't be read."""
    shared = await log_in(hass)
    planner = lidl.runtime_data.planner
    with pytest.raises(HomeAssistantError):
        await shared.async_send(planner, "x")
    with (
        patch("custom_components.middagsro.mealplan.waiting_dishes", return_value=["Ny ret"]),
        pytest.raises(HomeAssistantError),
    ):
        await shared.async_send(planner, "p")
    with patch.object(planner.chains, "async_offers", AsyncMock(side_effect=ChainError("væk"))):
        await shared.async_send(planner, "p")
    assert "offer" not in site.row("Persille i potte")


def test_line_item_names() -> None:
    """What an item is called on the list."""
    ref = {"etilbud": {"id": "a"}}
    milk = {"name": "Mælk", "must_have": True, "product": {"name": "LETMÆLK 1 L"}, **ref}
    assert et.line_item(milk, "nemlig", None) == {"clientId": "a", "name": "Mælk", "count": 1}
    coffee = {"name": "Formalet kaffe", "buy_at": LIDL, "chain_heading": "Merrild", **ref}
    assert et.line_item(coffee, LIDL, None)["name"] == "Merrild · Formalet kaffe"
    sized = {"name": "Laks", "packages": 3, "product": {"underline": "225 GR. / REMA 1000"}, **ref}
    assert et.line_item(sized, REMA_ID, None)["name"] == "Laks · 225 g"
    sized["product"]["underline"] = "0.25 LTR. / KAROLINES"
    assert et.line_item(sized, REMA_ID, None)["name"] == "Laks · 0,25 l"
    pieces = {"name": "Broccoli", "amount": 2, "unit": "stk", "packages": 2, **ref}
    assert et.line_item(pieces, LIDL, None)["name"] == "Broccoli"
    assert et.line_item({**pieces, "packages": 1}, LIDL, None)["name"] == "Broccoli · 2 stk"
    old = offer(LIDL, "Kaffe", 30.0, valid_to="2026-10-01T00:00:00+0000")
    late = offer(LIDL, "Kaffe", 35.0, id="late", valid_from="2026-10-20T00:00:00+0000")
    now = offer(LIDL, "KAFFE", 35.0, id="now")
    assert et.find_offer([old, late, now], "kaffe", None, NOW) is now
    assert et.find_offer([late, now], "kaffe", 35.0, NOW) is now
    assert et.find_offer([old], "Kaffe", 30.0, NOW) is None
    assert et.find_offer([now], "", None, NOW) is None
    assert et._item({"id": 1, "name": "x", "isActive": False}) is None
    assert et._item({"id": None, "name": "x"}) is None


# ------------------------------------------------------------------ and back


async def test_ticks_and_counts_both_ways(
    hass: HomeAssistant, lidl: MockConfigEntry, site: Website, freezer: Any
) -> None:
    """The side that changed is followed."""
    shared = await log_in(hass)
    planner = lidl.runtime_data.planner
    await shared.async_send(planner, "p")
    row, line = site.row("Persille i potte"), lines(lidl)[1]
    row.update(ticked=True, count=3)
    freezer.tick(timedelta(seconds=et.POLL_SECONDS + 1))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert (line["bought"], line["packages"], line["cost"]) == (True, 3, 36.0)
    await async_chain_line(planner, "p", line["id"], bought=False, packages=2)
    await settle(hass, freezer)
    assert (row["ticked"], row["count"]) == (False, 2)
    calls = len(site.calls)
    planner._notify()  # something else changed: nothing is asked
    await settle(hass, freezer)
    assert len(site.calls) == calls


async def test_offline_tick_is_sent_later(
    hass: HomeAssistant, lidl: MockConfigEntry, site: Website, freezer: Any
) -> None:
    """Ticked here while eTilbudsavis is away: it gets there with the next reading."""
    shared = await log_in(hass)
    planner = lidl.runtime_data.planner
    await shared.async_send(planner, "p")
    site.status["/api/shopping-list-update-item"] = 500
    await async_chain_line(planner, "p", lines(lidl)[1]["id"], bought=True)
    await settle(hass, freezer)
    assert shared.public()["error"]
    assert (site.row("Persille i potte")["ticked"], lines(lidl)[1]["bought"]) == (False, True)
    site.status.clear()
    await shared.async_refresh(force=True)
    assert site.row("Persille i potte")["ticked"] is True
    assert shared.public()["error"] is None


async def test_what_leaves_the_plan_leaves_the_list(
    hass: HomeAssistant, lidl: MockConfigEntry, site: Website, freezer: Any
) -> None:
    """Deleted or moved here: gone there. Bought, or the family's own: left alone."""
    shared = await log_in(hass)
    planner = lidl.runtime_data.planner
    site.put({"name": "Toiletpapir", "count": 1})  # the family's own, in no shop
    await shared.async_send(planner, "p")
    beef, parsley, _pasta = lines(lidl)
    await async_move_line(planner, "p", parsley["id"], REMA_ID, 10.0, "Persille")
    await planner.async_unlist([beef])
    await settle(hass, freezer)
    assert sorted(site.names()) == ["Spaghetti", "Toiletpapir"]
    assert not beef.get("sent")
    with patch.object(planner.chains, "async_offers", AsyncMock(return_value=[])):
        await shared.async_send(planner, "p")
    assert site.row("Persille")["businessPublicId"] == REMA_ID
    await async_chain_line(planner, "p", parsley["id"], bought=True)
    await settle(hass, freezer)
    await async_clear_chain(planner, "p", REMA_ID)
    await settle(hass, freezer)
    assert site.row("Persille")["ticked"] is True  # bought: stays ticked off there
    assert "Toiletpapir" in site.names()


async def test_restore_takes_the_items_back(
    hass: HomeAssistant, lidl: MockConfigEntry, site: Website, freezer: Any
) -> None:
    """Genskab seneste kurv: the basket is here again, and not on the list."""
    shared = await log_in(hass)
    planner = lidl.runtime_data.planner
    await shared.async_send(planner, "p")
    await planner.async_restore_sent("p")
    await settle(hass, freezer)
    assert site.names() == ["Persille i potte"]
    await shared.async_send(planner, "p")
    assert len(site.rows[7]) == 3


async def test_taken_off_there_is_not_put_back(
    hass: HomeAssistant, lidl: MockConfigEntry, site: Website, freezer: Any
) -> None:
    """The family took an item off the list: it isn't sent again."""
    shared = await log_in(hass)
    planner = lidl.runtime_data.planner
    await shared.async_send(planner, "p")
    site.rows[7].clear()
    await shared.async_refresh(force=True)
    with pytest.raises(HomeAssistantError, match="sendt i forvejen"):
        await shared.async_send(planner, "p")
    assert site.names() == []
    # The plan is deleted: what was sent from it is no longer followed.
    await planner.store.async_delete_plan("p")
    await shared.async_refresh(force=True)
    assert shared.data["refs"] == {}


async def test_odd_answer_changes_nothing(
    hass: HomeAssistant, lidl: MockConfigEntry, site: Website
) -> None:
    """An answer that isn't a list is an error, never an empty list."""
    shared = await log_in(hass)
    await shared.async_send(lidl.runtime_data.planner, "p")
    for raw in ([{"value": None}], {"error": "x"}, []):
        site.raw = raw
        with pytest.raises(HomeAssistantError, match="anden måde"):
            await shared.async_refresh(force=True)
    site.raw = None
    assert len(shared.items) == 3
    await shared.async_refresh()  # just read: not asked again
    with patch.object(site, "post", side_effect=aiohttp.ClientError):
        await shared.async_refresh()
        with pytest.raises(HomeAssistantError, match="forbindelse"):
            await shared.async_refresh(force=True)


async def test_tick_from_the_panel(
    hass: HomeAssistant, lidl: MockConfigEntry, site: Website, hass_ws_client: WebSocketGenerator
) -> None:
    """Also an item the family put on the list itself."""
    shared = await log_in(hass)
    site.put({"name": "Toiletpapir", "count": 1, "clientId": "own"})
    client = await hass_ws_client(hass)
    await client.send_json({"id": 1, "type": "middagsro/etilbud/send", "plan_id": "p"})
    assert (await client.receive_json())["success"]
    parsley = lines(lidl)[1]
    for n, client_id in enumerate(("own", parsley["etilbud"]["id"]), 2):
        await client.send_json(
            {"id": n, "type": "middagsro/etilbud/tick", "client_id": client_id, "ticked": True}
        )
        assert (await client.receive_json())["success"]
    assert site.row("Toiletpapir")["ticked"] is True
    assert parsley["bought"] is True
    with pytest.raises(HomeAssistantError, match="ikke længere"):
        await shared.async_tick("x", True)


async def test_another_list(hass: HomeAssistant, lidl: MockConfigEntry, site: Website) -> None:
    """Another list: the items on the first are left there and no longer followed."""
    shared = await log_in(hass)
    await shared.async_send(lidl.runtime_data.planner, "p")
    site.lists.append({"id": 8, "name": "Sommerhus"})
    await shared.async_load_lists()
    await shared.async_choose(8)
    assert not any(line.get("etilbud") for line in lines(lidl))
    assert len(site.rows[7]) == 3
    await shared.async_send(lidl.runtime_data.planner, "p")  # the other shops' items
    assert site.names(8) == ["Persille i potte"]


async def test_remove_the_list(
    hass: HomeAssistant, lidl: MockConfigEntry, site: Website, hass_ws_client: WebSocketGenerator
) -> None:
    """Taken out of Middagsro: not shown or followed, but still there and still logged in."""
    shared = await log_in(hass)
    await shared.async_send(lidl.runtime_data.planner, "p")
    client = await hass_ws_client(hass)
    await client.send_json({"id": 1, "type": "middagsro/etilbud/remove"})
    state = (await client.receive_json())["result"]
    assert (state["ready"], state["logged_in"], state["items"]) == (False, True, [])
    assert (state["list_id"], state["list_name"]) == (None, None)
    assert len(site.rows[7]) == 3
    assert not any(line.get("etilbud") for line in lines(lidl))
    with pytest.raises(HomeAssistantError, match="Forbind først"):
        await shared.async_send(lidl.runtime_data.planner, "p")
    await shared.async_choose(7)
    assert shared.ready


async def test_shop_switch_keeps_what_was_sent(
    hass: HomeAssistant, lidl: MockConfigEntry, site: Website
) -> None:
    """A plan copied to another shop doesn't buy again what is on the list."""
    shared = await log_in(hass)
    await shared.async_send(lidl.runtime_data.planner, "p")
    target = MagicMock()
    target.runtime_data.store.get_plan.return_value = None
    target.runtime_data.store.recipes = []
    target.runtime_data.planner._async_price_lines = AsyncMock()
    copied = await _copy_plan(lidl, target, "p")
    assert copied is not None
    assert all(line["sent"] for line in copied["plan"]["shopping"])


async def test_removed_with_middagsro(
    hass: HomeAssistant, lidl: MockConfigEntry, site: Website, hass_storage: dict[str, Any]
) -> None:
    """The login is forgotten when Middagsro is removed."""
    shared = await log_in(hass)
    assert et.STORAGE_KEY in hass_storage
    assert await hass.config_entries.async_remove(lidl.entry_id)
    await hass.async_block_till_done()
    assert et.STORAGE_KEY not in hass_storage
    assert not shared.ready
    assert list(shared._plans()) == []
