"""Nothing is lost or bought twice when something stops halfway, or two phones are used.

Every case is from an attack on 3.1.4b1 where it went wrong.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
import json
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.typing import WebSocketGenerator

from custom_components.middagsro import planedit as pe
from custom_components.middagsro.api import Product, RemaApiError, ShoppingList, ShoppingListItem
from custom_components.middagsro.mealplan import plan_dates, recipe_line
from custom_components.middagsro.storage import merge_settings
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError

from .conftest import make_plan, make_product
from .test_etilbud import Website, lidl, lines, log_in, site
from .test_mealplan import START, FakeAI, _generate, ai_answer

__all__ = ["lidl", "site"]
DATES = plan_dates(START, 7)
Panel = Callable[..., Awaitable[Any]]


class Rema:
    """REMA's list, with what was really put on it."""

    def __init__(self, client: Any) -> None:
        self.rows: dict[Any, int] = {}
        self.gate: asyncio.Event | None = None
        self.gate_at = 0
        self.gone: set[int] = set()
        self.count = 0
        self.waits = asyncio.Event()
        client.async_get_primary_list = AsyncMock(side_effect=self.read)
        client.async_add_to_list = AsyncMock(side_effect=self.add)

    async def read(self) -> ShoppingList:
        return ShoppingList(
            1,
            "x",
            [
                ShoppingListItem(i, str(key), False, amount, key if isinstance(key, int) else None)
                for i, (key, amount) in enumerate(self.rows.items(), 1)
            ],
        )

    async def add(
        self, _list: Any, *, amount: int = 1, product_id: int | None = None, name: Any = None
    ) -> None:
        self.count += 1
        if self.gate and self.count == self.gate_at:
            self.waits.set()
            await self.gate.wait()
        if product_id in self.gone:
            raise RemaApiError("HTTP 422: store_item_id is invalid", 422)
        self.rows[product_id or name] = self.rows.get(product_id or name, 0) + amount


@pytest.fixture
def ws(hass_ws_client: WebSocketGenerator, hass: HomeAssistant) -> Panel:
    """The panel: one call, and its answer."""
    held: list[Any] = []
    count = iter(range(1, 999))

    async def call(command: str, **data: Any) -> Any:
        if not held:
            held.append(await hass_ws_client(hass))
        await held[0].send_json({"id": next(count), "type": f"middagsro/{command}", **data})
        return await held[0].receive_json()

    return call


async def names(ws: Panel) -> list[str]:
    """What is on the shop's own list."""
    return [item["name"] for item in (await ws("state"))["result"]["rema_list"]["items"]]


@pytest.fixture
def plan(init_integration: MockConfigEntry) -> dict[str, Any]:
    """A plan to send, with three items."""
    plan = make_plan("p", start="2026-10-11")
    for line in plan["shopping"]:
        line.update(offer=None, confidence="high")
    init_integration.runtime_data.store.plans = [plan]
    return plan


# ------------------------------------------------------------------ emptying and undo


async def test_both_phones_empty(lidl: MockConfigEntry, ws: Panel) -> None:
    """The second, empty, emptying doesn't take the first one's undo."""
    await ws("list/add", name="Bleer")
    await ws("list/add", name="Kaffe")
    before = await names(ws)
    assert (await ws("list/empty"))["result"]["removed"] >= 2
    assert (await ws("list/empty"))["result"]["removed"] == 0
    assert (await ws("list/undo"))["success"]
    assert await names(ws) == before
    assert not (await ws("list/undo"))["success"]  # once is enough


async def test_undo_can_be_tried_again(
    hass: HomeAssistant, lidl: MockConfigEntry, ws: Panel, site: Website
) -> None:
    await log_in(hass)
    await ws("etilbud/add", name="Bleer")
    await ws("list/add", name="Kaffe")
    await ws("list/empty")
    assert site.names() == []
    site.status["/api/shopping-list-add-item"] = 500
    assert not (await ws("list/undo"))["success"]
    site.status.clear()
    assert (await ws("list/undo"))["success"]
    assert site.names() == ["Bleer"]
    assert await names(ws) == ["Kaffe"]


async def test_emptying_that_stops_halfway_can_be_undone(
    hass: HomeAssistant, lidl: MockConfigEntry, ws: Panel, site: Website
) -> None:
    await log_in(hass)
    for name in ("Bleer", "Kaffe", "Gær", "Salt"):
        await ws("etilbud/add", name=name)
    real, taken = site._answer, [0]

    def answer(path: str, data: Any) -> Any:
        if path.endswith("remove-item"):
            taken[0] += 1
            if taken[0] >= 3:
                return 500
        return real(path, data)

    with patch.object(site, "_answer", answer):
        result = (await ws("list/empty"))["result"]
    assert result["errors"]
    assert len(site.names()) == 2
    assert (await ws("list/undo"))["success"]
    assert sorted(site.names()) == ["Bleer", "Gær", "Kaffe", "Salt"]


async def test_undo_keeps_what_the_other_phone_did(lidl: MockConfigEntry, ws: Panel) -> None:
    beef = lines(lidl)[0]
    beef["listed"] = "2026-10-12"
    await ws("list/empty")
    assert (await ws("plan/line", plan_id="p", line_id=beef["id"], packages=5))["success"]
    await ws("list/undo")
    line = next(x for x in lines(lidl) if x["id"] == beef["id"])
    assert line["packages"] == 5
    assert not line.get("skipped")


# ------------------------------------------------------------------ sending


async def test_stopped_while_sending(
    init_integration: MockConfigEntry, mock_client: Any, plan: dict[str, Any], hass_storage: Any
) -> None:
    """What got there before Home Assistant stopped is known on disk: not bought twice."""
    rema = Rema(mock_client)
    rema.gate, rema.gate_at = asyncio.Event(), 3
    planner = init_integration.runtime_data.planner
    task = asyncio.create_task(planner.async_send("p", "all", strict=False))
    await rema.waits.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    stored = hass_storage[f"middagsro.{init_integration.entry_id}.mealplans"]["data"]["plans"][0]
    assert sum(bool(line.get("sent")) for line in stored["shopping"]) == len(rema.rows) == 2
    rema.gate = None
    await planner.async_send("p", "all", strict=False)
    assert list(rema.rows.values()) == [1, 1, 1]


async def test_reload_waits_for_a_send(
    hass: HomeAssistant, init_integration: MockConfigEntry, mock_client: Any, plan: dict[str, Any]
) -> None:
    rema = Rema(mock_client)
    rema.gate, rema.gate_at = asyncio.Event(), 2
    send = asyncio.create_task(
        init_integration.runtime_data.planner.async_send("p", "all", strict=False)
    )
    await rema.waits.wait()
    reload = asyncio.create_task(hass.config_entries.async_reload(init_integration.entry_id))
    for _ in range(20):
        await asyncio.sleep(0)
    assert not reload.done()
    rema.gate.set()
    await send
    assert await reload
    await init_integration.runtime_data.planner.async_send("p", "all", strict=False)
    assert list(rema.rows.values()) == [1, 1, 1]


async def test_a_product_rema_no_longer_sells(
    init_integration: MockConfigEntry, mock_client: Any, plan: dict[str, Any]
) -> None:
    """It is put on by its name; before, nothing after it ever reached the list."""
    rema = Rema(mock_client)
    rema.gone = {30001}
    await init_integration.runtime_data.planner.async_send("p", "all", strict=False)
    assert next(iter(rema.rows)) == "Hakket oksekød"
    assert len(rema.rows) == 3
    beef = plan["shopping"][0]
    assert beef["sent"]
    assert beef["product"] is None
    assert "tekst" in beef["note"]


# ------------------------------------------------------------------ updating a plan


async def updated(entry: MockConfigEntry, answer: Any, gate: asyncio.Event | None = None) -> str:
    """Start an update of the latest plan, that the AI answers (when the gate opens)."""
    planner = entry.runtime_data.planner
    first = planner.store.latest_plan["id"]
    fake = FakeAI(answer)

    offers = planner._async_offers

    async def slow(start: Any) -> Any:
        if gate is not None:
            for day in planner.store.latest_plan["days"]:
                day.pop("new_dish", None)  # approved
            await planner.async_send(first, "all", strict=False)  # the other phone
        return await offers(start)

    with (
        patch("homeassistant.components.ai_task.async_generate_data", new=fake),
        patch.object(planner, "_async_offers", new=slow),
    ):
        planner.async_start_update(first)
        await planner._task
    return str(first)


@pytest.fixture
async def made(init_integration: MockConfigEntry, ai_task: str) -> MockConfigEntry:
    planner = init_integration.runtime_data.planner
    await _generate(planner, FakeAI(ai_answer(DATES)))
    assert planner.status["state"] == "idle"
    return init_integration


async def test_update_while_the_other_phone_sends(made: MockConfigEntry, mock_client: Any) -> None:
    rema = Rema(mock_client)
    first = await updated(made, ai_answer(DATES), asyncio.Event())
    planner = made.runtime_data.planner
    assert planner.store.latest_plan["id"] == first
    assert "allerede sendt" in planner.status["message"]
    once = dict(rema.rows)
    await planner.async_send(first, "all", strict=False)
    assert rema.rows == once


@pytest.mark.parametrize(
    "answer",
    [
        {"days": []},
        {"days": [{"date": DATES[0].isoformat(), "id": "ny", "dish": "Tacos"}]},
    ],
)
async def test_update_with_an_empty_answer(made: MockConfigEntry, answer: Any) -> None:
    """Whatever the AI says, an update keeps the dinners the family has."""
    planner = made.runtime_data.planner
    before = [day["dish"] for day in planner.store.latest_plan["days"]]
    await updated(made, answer)
    assert planner.status["state"] == "idle"
    assert len(planner.store.plans) == 1
    assert [day["dish"] for day in planner.store.latest_plan["days"]] == before


async def test_update_with_nothing_to_cook(made: MockConfigEntry) -> None:
    """New settings that leave no recipe for the days: the plan they have stays."""
    planner = made.runtime_data.planner
    first = planner.store.latest_plan["id"]
    await planner.store.async_set_settings({**planner.store.settings, "avoid_other": "spaghetti"})
    await updated(made, {"days": []})
    assert planner.status["state"] == "error"
    assert [plan["id"] for plan in planner.store.plans] == [first]


async def test_updated_plan_takes_the_old_ones_place(made: MockConfigEntry) -> None:
    first = await updated(made, ai_answer(DATES))
    plans = made.runtime_data.store.plans
    assert len(plans) == 1
    assert plans[0]["updated_from"] == first


# ------------------------------------------------------------------ settings and prices


async def test_settings_saved_from_an_old_form(
    init_integration: MockConfigEntry, ws: Panel
) -> None:
    """Phone A has the settings open while B adds an allergy; A then saves its budget."""
    store = init_integration.runtime_data.store
    opened = json.loads(json.dumps(store.settings))
    await ws("settings", settings={**opened, "allergies": ["peanuts"]}, base=opened)
    await ws("settings", settings={**opened, "budget": 700}, base=opened)
    assert store.settings["allergies"] == ["peanuts"]
    assert store.settings["budget"] == 700


def test_merge_settings() -> None:
    """Both ticked or unticked something in the same list: both count."""
    now = {"allergies": ["milk", "egg"], "budget": 1, "rules": [{"id": 1}]}
    base = {"allergies": ["milk", "nuts"], "budget": 1, "rules": []}
    new = {"allergies": ["nuts", "fish"], "budget": 2, "rules": []}
    assert merge_settings(now, base, new) == {
        "allergies": ["fish", "egg"],
        "budget": 2,
        "rules": [{"id": 1}],
    }


@pytest.mark.parametrize(("price", "read"), [(0.01, None), (-5, None), (0, None), (1.5, 1.5)])
def test_placeholder_prices(price: float, read: float | None) -> None:
    product = Product.from_api(
        {"id": 1, "name": "X", "prices": [{"price": price, "starting_at": "2020-01-01"}]}
    )
    assert product.price == read


# ------------------------------------------------------------------ amounts


async def test_grams_are_not_packages(init_integration: MockConfigEntry, mock_client: Any) -> None:
    """A line with the family's own product, matched again when a dish using it was
    swapped in: 400 g cream became 400 packages, 5,600 kr., sent to REMA's list."""
    cream = make_product(21927, "PISKEFLØDE 36%", 14.0, underline="0.5 LTR.", department="Mejeri")
    mock_client.async_get_products = AsyncMock(return_value=[cream])
    planner = init_integration.runtime_data.planner
    line = recipe_line({"name": "Piskefløde", "amount": "400 ml"})
    assert line is not None
    line.pop("recipe")
    line.update(product_id=21927, packages_set=True)
    await planner._async_match(line)
    assert (line["packages"], line["cost"]) == (1, 14.0)
    line["amount"] = 1200
    await planner._async_match(line)
    assert line["packages"] == 3
    weekly = {**line, "must_have": True, "amount": 2, "unit": "pk"}
    await planner._async_match(weekly)
    assert weekly["packages"] == 2  # a weekly item: its amount is packages


async def test_shared_item_is_back_with_the_day(init_integration: MockConfigEntry) -> None:
    """Skip sunday, delete tuesday that shares its beef, take sunday back: before, the
    beef was on no line and nothing said so."""
    planner = init_integration.runtime_data.planner
    plan = make_plan("p", start="2026-10-18")
    sunday, tuesday = plan["days"][0], plan["days"][2]
    for day in (sunday, tuesday):
        day.update(type="normal", uses=["Hakket oksekød"], makes_leftovers=False)
        day["ingredients"] = [{"name": "Hakket oksekød", "amount": "500 g"}]
    plan["days"] = [sunday, tuesday]
    planner.store.plans = [plan]
    await planner.store.async_save()
    await pe.async_clear_day(planner, "p", sunday["date"], skip=True)
    await pe.async_clear_day(planner, "p", tuesday["date"])
    plan = await pe.async_restore_day(planner, "p", sunday["date"])
    beef = [line for line in plan["shopping"] if line["name"] == "Hakket oksekød"]
    assert len(beef) == 1


async def test_day_taken_back_can_be_sent_to_etilbudsavis(
    hass: HomeAssistant, lidl: MockConfigEntry, site: Website
) -> None:
    """Before: "de er sendt i forvejen", and the items were on no list."""
    shared = await log_in(hass)
    planner = lidl.runtime_data.planner
    sunday = planner.store.get_plan("p")["days"][0]
    sunday["uses"] = ["Hakket oksekød", "Spaghetti"]
    await shared.async_send(planner, "p")
    day = sunday["date"]
    await pe.async_clear_day(planner, "p", day, skip=True)

    plan = await pe.async_restore_day(planner, "p", day)

    waiting = [line["name"] for line in plan["shopping"] if not line.get("etilbud")]
    assert waiting
    await shared.async_send(planner, "p")
    assert all(line.get("etilbud") for line in planner.store.get_plan("p")["shopping"])


async def test_update_keeps_the_familys_own_items(made: MockConfigEntry) -> None:
    planner = made.runtime_data.planner
    plan = planner.store.latest_plan
    await pe.async_add_text(planner, plan["id"], "Lys til kagen")
    first = await updated(made, ai_answer(DATES))
    plan = planner.store.latest_plan
    assert plan["updated_from"] == first
    assert [line["name"] for line in plan["shopping"] if line.get("added")] == ["Lys til kagen"]


async def test_no_update_once_something_is_bought(made: MockConfigEntry) -> None:
    planner = made.runtime_data.planner
    plan = planner.store.latest_plan
    plan["shopping"][0]["bought"] = True
    with pytest.raises(HomeAssistantError):
        planner.async_start_update(plan["id"])
