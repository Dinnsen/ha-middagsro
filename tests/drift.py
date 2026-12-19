"""Shops that fail, commands at the same time, power cuts: on tests/sim's family world.

Every call to a shop goes through ``Tap``, which counts it, can fail it (before or after it
got there), or stop at it while another command runs.
"""

from __future__ import annotations

import asyncio
from collections import defaultdict
import copy
from typing import Any
from unittest.mock import NonCallableMock, patch

from custom_components.middagsro import api, etilbud as et, mealplan as mp
from custom_components.middagsro.api import RemaClient, RemaConnectionError, RemaError
from custom_components.middagsro.inventory import inventory
from custom_components.middagsro.shoplist import _EMPTIED
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.storage import Store
from tests.sim import family as fs

READS = (
    "async_get_primary_list", "async_search_products", "async_get_products",
    "async_search_products_at", "async_get_offer_products", "async_get_offers",
    "async_get_catalogs", "async_get_nutrition", "async_get_favorites",
)  # fmt: skip
WRITES = ("async_add_to_list", "async_update_item", "async_delete_items")
SITE_READS, SITE_WRITES = ("async_items",), ("async_add", "async_update", "async_remove")


class RemaHttp:
    """REMA's list as its website answers, under the real client's methods."""

    def __init__(self, items: fs.RemaList) -> None:
        self.list = items

    async def __call__(
        self, method: str, path: str, *, params: Any = None, payload: Any = None
    ) -> Any:
        parts = path.strip("/").split("/")
        assert parts[:2] == ["v2", "shoppinglists"], path
        if len(parts) == 2:
            return {"data": [{"id": 777, "name": "Indkøb", "is_primary": True}]}
        if method == "GET":
            return {"id": 777, "name": "Indkøb", "items": [
                {"id": i.id, "name": i.name, "bought": i.bought, "amount": i.amount,
                 "store_item_id": i.product_id,
                 "store_item": {"id": i.product_id, "name": i.name, "underline": i.underline,
                                "price": i.price} if i.product_id else None}
                for i in self.list.items]}  # fmt: skip
        if method == "POST":
            # A second item of the same is a second row, as a list read too early makes.
            before = self.list.items
            self.list.items = []
            await self.list.add(None, amount=payload["amount"], product_id=payload.get("store_item_id"),
                                name=payload.get("name"))  # fmt: skip
            self.list.items = [*before, *self.list.items]
            return {}
        if len(parts) == 5:
            await self.list.update(777, int(parts[4]), **payload)
            return {}
        await self.list.delete(777, [i["id"] for i in payload["items"] if i.get("delete")])
        return {}


def real_lists(client: Any, http: Any) -> None:
    client._primary_list = (0.0, 777)
    client._async_request = http
    client.async_get_primary_list_id = _primary
    for name in ("async_get_list", "async_get_primary_list", "async_create_item", "async_update_item",
                 "async_delete_items", "async_add_to_list", "_async_written"):  # fmt: skip
        setattr(client, name, getattr(RemaClient, name).__get__(client))


async def _primary(force: bool = False) -> int:
    return 777


class Tap:
    """Every call to the shops: counted, failed, or stopped at."""

    def __init__(self, world: fs.World, hass_storage: dict[str, Any]) -> None:
        self.w, self.storage = world, hass_storage
        self.n = 0
        self.names: list[str] = []
        self.fail_at: int | None = None
        self.after = False  # the write got there, the answer was lost
        self.pause_at: int | None = None
        self.paused, self.go = asyncio.Event(), asyncio.Event()
        self.snaps: list[tuple[str, Any]] | None = None
        self.saves = True
        planner = world.planner
        self.rema = type(world.rema) is fs.RemaList
        self.error: Any = None
        self.until_end = False
        api.WRITE_CHECK_DELAY = 0
        skip: tuple[str, ...] = ()
        if self.rema:
            real_lists(planner.client, RemaHttp(world.rema))
            self._wrap(planner.client, "_async_request", None, RemaConnectionError)
            skip = ("async_get_primary_list", *WRITES)
        elif getattr(planner.client, "cart", None) is not None:
            skip = ("async_get_primary_list", *WRITES)
        for name in (*READS, *WRITES):
            if name not in skip and hasattr(planner.client, name):
                self._wrap(planner.client, name, name in WRITES, RemaConnectionError)
        cart = getattr(planner.client, "cart", None)
        if cart is not None and not hasattr(cart, "_mock_name"):
            for name in ("async_list", "async_set_amount", "async_confirm"):
                self._wrap(cart, name, name == "async_set_amount", RemaConnectionError)
        self.shared = et.etilbud_list(world.hass)
        site_api = self.shared._api()
        for name in (*SITE_READS, *SITE_WRITES):
            self._wrap(site_api, name, name in SITE_WRITES, et.EtilbudError, "site.")

    def _wrap(
        self, owner: Any, name: str, write: bool | None, error: type[Exception], pre: str = ""
    ) -> None:
        real = getattr(owner, name)
        real = (
            vars(real).get("tap_real", real) if hasattr(real, "__dict__") else real
        )  # wrapped before: the real one

        async def call(*args: Any, **kw: Any) -> Any:
            writes = args[0] != "GET" if write is None else write
            number, self.n = self.n, self.n + 1
            self.names.append(pre + name)
            if write is None:
                self.names[-1] = args[0]
            label = self.names[-1]
            if number == self.pause_at:
                self.paused.set()
                await self.go.wait()
            else:
                await asyncio.sleep(0)
            if self.fail_first == label:
                self.fail_at, self.fail_first = number, None
            hit = number == self.fail_at
            down = self.until_end and self.fail_at is not None and number > self.fail_at
            fault = (self.error or error)("drift1: no answer") if hit or down else None
            if fault is not None and not (hit and writes and self.after):
                raise fault
            answer = await real(*args, **kw)
            if writes:
                self.snap(label)
            if fault is not None:
                raise fault
            return answer

        call.tap_real = real  # type: ignore[attr-defined]
        setattr(owner, name, call)

    def snap(self, what: str) -> None:
        if self.snaps is not None:
            self.snaps.append((what, (copy.deepcopy(self.storage), self.shops())))

    def shops(self) -> Any:
        return copy.deepcopy((self.w.rema.__dict__.get("items"), self.w.site.rows))

    def start(self, **how: Any) -> None:
        self.n, self.names = 0, []
        self.fail_at = how.get("fail_at")
        self.fail_first = how.get("fail_first")
        self.after = bool(how.get("after"))
        self.until_end, self.error = bool(how.get("until_end")), how.get("error")
        self.pause_at = how.get("pause_at")
        self.paused, self.go = asyncio.Event(), asyncio.Event()

    # ---------------------------------------------------------------- the state to go back to

    def keep(self) -> Any:
        s, w = self.w.store, self.w
        return copy.deepcopy(
            {
                "plans": s.plans, "freezer": s.freezer_plans, "recipes": s.recipes,
                "choices": s.choices, "approved": s.approved, "holds": s.holds,
                "settings": s.settings, "note": s.note,
                "items": w.rema.items, "next": w.rema.next, "rows": w.site.rows,
                "data": self.shared.data, "shared": self.shared.items,
                "inventory": inventory(w.hass).data,
                # A webshop's receipts of what it took, on the disk (store_client.py).
                "receipts": self.storage.get(self._receipts_key()),
            }
        )  # fmt: skip

    def _receipts_key(self) -> str | None:
        transfers = getattr(self.w.planner.client, "_transfers", None)
        return transfers.key if transfers is not None else None

    async def back(self, kept: Any) -> None:
        k, s, w = copy.deepcopy(kept), self.w.store, self.w
        forget_calls(w)
        for key in list(w.planner._sends):
            w.planner._sends.pop(key)()
        s.plans, s.freezer_plans, s.recipes = k["plans"], k["freezer"], k["recipes"]
        s.choices, s.approved, s.holds = k["choices"], k["approved"], k["holds"]
        s.settings, s.note = k["settings"], k["note"]
        w.rema.next = k["next"]
        if isinstance(w.rema, fs.LocalList):
            w.rema.client._items = [
                {"id": i.id, "name": i.name, "amount": i.amount, "bought": i.bought}
                for i in k["items"]
            ]
            await w.rema.client._async_save()  # on the disk too, for a power cut after
        else:
            w.rema.items = k["items"]
        w.site.rows.clear()
        w.site.rows.update(k["rows"])
        self.shared.data, self.shared.items = k["data"], k["shared"]
        inventory(w.hass).data = k["inventory"]
        w.hass.data.pop(_EMPTIED, None)
        w.planner.suggested.clear()
        if w.planner.generating:
            w.planner._task.cancel()
        w.planner._task = None
        w.planner.status = {"state": "idle", "message": None, "started": None}
        client = w.planner.client
        if getattr(client, "cart", None) is not None:  # a webshop's receipts of what it took
            # As they were, on the disk too: a power cut after this starts from them, and an
            # operation id used again is not found "done" from a run that was taken back.
            key = self._receipts_key()
            if k["receipts"] is None:
                self.storage.pop(key, None)
            else:
                self.storage[key] = k["receipts"]
            client._receipts, client._pending = None, {}
        self.start()
        await self.w.entry.runtime_data.shopping_list.async_refresh()
        self.start()


def forget_calls(world: fs.World) -> None:
    """The mocks under the world note every call with what it was given: each save of the
    whole store (pytest-homeassistant's ``_async_write_data``) and every call to a shop's
    mocked client. A sweep makes hundreds of thousands, kept until the test ends: gigabytes
    in a full sweep. eTilbudsavis' fake site notes every request too (``site.calls``).
    Nothing reads them here, so they are forgotten between runs."""
    world.site.calls.clear()
    write = vars(Store).get("_async_write_data")
    offers = getattr(world.planner.chains, "async_offers", None)
    for mocked in (getattr(write, "mock", write), world.planner.client, offers):
        if isinstance(mocked, NonCallableMock):
            mocked.reset_mock()


def said_sent(world: fs.World) -> dict[str, int]:
    """What the plans say is on the shop's own list."""
    sent: dict[str, int] = defaultdict(int)
    for plan in world.plans:
        for line in plan["shopping"]:
            if (
                line.get("etilbud")
                or not line.get("sent")
                or line.get("buy_at")
                or line.get("done")
            ):
                continue
            put = mp.list_entry(line)
            sent[str(put.get("product_id") or put["name"].strip().lower())] += put["amount"]
    return dict(sent)


def on_site(world: fs.World) -> dict[str, int]:
    out: dict[str, int] = defaultdict(int)
    for row in world.site.rows[7]:
        if not row["ticked"]:
            out[row["name"].split(" · ")[0].lower()] += int(row.get("count") or 1)
    return dict(out)


def facts(world: fs.World) -> dict[str, Any]:
    return {
        "shop": world.rema.amounts(),
        "site": on_site(world),
        "sent": said_sent(world),
        "bought": sorted(
            (x["name"], x["packages"]) for p in world.plans for x in p["shopping"]
            if x.get("sent") or x.get("bought") or x.get("cart")
        ),
        "lines": sorted(
            (x["name"], x["packages"], bool(x.get("skipped"))) for p in world.plans for x in p["shopping"]
        ),
        "days": [(d["date"], d["dish"]) for p in world.plans for d in p["days"]],
    }  # fmt: skip


def commands(world: fs.World) -> dict[str, tuple[str, dict[str, Any]]]:
    """Every command that changes a plan or a list, for the world as it is now."""
    plan = world.store.latest_plan
    pid, days = plan["id"], plan["days"]
    cooked = [d for d in days if d.get("ingredients") and not d.get("uses_leftovers_from")]
    last, first = cooked[-1], cooked[0]
    dinner = [x for x in plan["shopping"] if not x.get("must_have") and not x.get("added")]
    open_ = [x for x in dinner if not x.get("sent")] or dinner
    sent = [x for x in dinner if x.get("sent")]
    other = next(n for n in fs.OWN if all(n.lower() not in d["dish"].lower() for d in days))
    rid = next((r["id"] for r in world.store.recipes if r["name"] == other), None)
    line, two = open_[0], open_[-1]
    shop = world.planner.dealer_id
    out: dict[str, tuple[str, dict[str, Any]]] = {
        "send all": ("send", {"plan_id": pid, "part": "all"}),
        "send line": ("send", {"plan_id": pid, "line_id": line["id"]}),
        "etilbud send": ("etilbud/send", {"plan_id": pid}),
        "list put": ("list/put", {"plan_id": pid, "picks": [{"line_id": x["id"]} for x in open_]}),
        "put in lidl": ("list/put", {"plan_id": pid, "picks": [
            {"line_id": line["id"], "dealer_id": world.away, "price": 9.0, "heading": line["name"]}]}),
        "take back": ("list/take_back", {"plan_id": pid}),
        "empty": ("list/empty", {}),
        "empty bought": ("list/empty", {"bought_only": True}),
        "refill": ("list/refill", {"plan_id": pid}),
        "swap": ("swap", {"plan_id": pid, "date": last["date"], "option": {
            "dish": other, "type": "normal", "recipe_id": rid}}),
        "clear day": ("day/clear", {"plan_id": pid, "date": last["date"]}),
        "skip day": ("day/clear", {"plan_id": pid, "date": first["date"], "skip": True}),
        "text": ("day/text", {"plan_id": pid, "date": last["date"], "text": "Spiser ude"}),
        "leftovers": ("day/leftovers", {"plan_id": pid, "date": last["date"], "source": first["date"]}),
        "move": ("day/move", {"plan_id": pid, "date": last["date"], "direction": "up"}),
        "recipe again": ("recipe", {"plan_id": pid, "date": last["date"]}),
        "packs": ("plan/line", {"plan_id": pid, "line_id": line["id"], "packages": 4}),
        "delete": ("plan/line", {"plan_id": pid, "line_id": two["id"], "delete": True}),
        "have": ("plan/review", {"plan_id": pid, "line_id": two["id"], "action": "have"}),
        "skip line": ("plan/review", {"plan_id": pid, "line_id": two["id"], "action": "skip"}),
        "keep": ("plan/review", {"plan_id": pid, "line_id": line["id"], "action": "keep"}),
        "add": ("plan/add", {"plan_id": pid, "product_id": 2003, "amount": 2, "listed": True}),
        "add text": ("plan/add", {"plan_id": pid, "name": "Stearinlys"}),
        "sync": ("plan/sync", {"plan_id": pid}),
        "rematch": ("plan/rematch", {"plan_id": pid}),
        "refresh": ("plan/refresh", {"plan_id": pid}),
        "unmatched": ("plan/refresh", {"plan_id": pid, "unmatched": True}),
        "list add": ("list/add", {"product_id": 2003}),
        "list clear": ("list/clear", {}),
        "chain move": ("chains/move", {"plan_id": pid, "line_id": line["id"],
                       "dealer_id": world.away, "price": 8.0, "heading": line["name"]}),
        "delete plan": ("plan/delete", {"plan_id": pid}),
    }  # fmt: skip
    if sent:
        out["have sent"] = (
            "plan/review",
            {"plan_id": pid, "line_id": sent[0]["id"], "action": "have"},
        )
        out["delete sent"] = (
            "plan/line",
            {"plan_id": pid, "line_id": sent[0]["id"], "delete": True},
        )
        item = next((i for i in world.rema.items if not i.bought), None)
        if item:
            out["switch"] = ("list/switch", {"item": {"item_id": item.id}, "dealer_id": world.away,
                                             "price": 7.0, "heading": item.name})  # fmt: skip
            ids = [i.id for i in world.rema.items]
            out["move to etilbud"] = (
                "list/move",
                {"dealer_id": shop, "to": "etilbud", "item_ids": ids},
            )
            out["tick list item"] = ("list/item", {"item_id": item.id, "bought": True})
            out["delete list item"] = ("list/item", {"item_id": item.id, "delete": True})
    rows = [r["clientId"] for r in world.site.rows[7]]
    if rows:
        out["move to shop"] = ("list/move", {"dealer_id": shop, "to": "shop", "client_ids": rows})
        out["etilbud tick"] = ("etilbud/tick", {"client_id": rows[0], "ticked": True})
        out["etilbud delete"] = ("etilbud/item", {"client_id": rows[0], "delete": True})
    return out


STATES: dict[str, list[tuple[str, int, int]]] = {
    "draft": [("gen", 578, 365)],
    "half sent": [("gen", 578, 365), ("send", 342, 246)],
    "sent": [("gen", 578, 365), ("send", 342, 245)],
    "etilbud": [("gen", 578, 365), ("esend", 1, 1)],
}


async def settle(world: fs.World) -> None:
    await world.hass.async_block_till_done()
    shared = et.etilbud_list(world.hass)
    if shared.ready:
        await shared.async_refresh(force=True)
    await world.entry.runtime_data.shopping_list.async_refresh()


def saves(tap: Tap) -> Any:
    """Every write to Home Assistant's disk, noted."""
    real = Store.async_save

    async def save(self: Any, data: Any) -> None:
        number, tap.n = tap.n, tap.n + 1
        tap.names.append("save")
        if number == tap.pause_at:
            tap.paused.set()
            await tap.go.wait()
        else:
            await asyncio.sleep(0)
        await real(self, data)
        tap.snap(f"save {self.key.rsplit('.', 1)[-1]}")

    return patch.object(Store, "async_save", save)


class _Link:
    """A websocket connection without the socket."""

    def __init__(self, user: Any = None) -> None:
        self.user, self.subscriptions, self.answer = user, {}, None
        self.messages: list[Any] = []

    def send_result(self, number: int, result: Any = None) -> None:
        import json  # noqa: PLC0415

        from homeassistant.helpers.json import json_bytes  # noqa: PLC0415

        self.answer = {"success": True, "result": json.loads(json_bytes(result))}

    def send_error(self, number: int, code: str, text: str, **_kw: Any) -> None:
        self.answer = {"success": False, "error": {"code": code, "message": text}}

    def send_message(self, message: Any) -> None:
        self.messages.append(message)

    def async_handle_exception(self, msg: Any, err: Exception) -> None:
        import traceback  # noqa: PLC0415

        self.answer = {"success": False, "error": {"code": "CRASH", "message": repr(err),
                       "trace": "".join(traceback.format_exception(err)[-3:])}}  # fmt: skip


def begin(world: fs.World, kind: str, **msg: Any) -> _Link:
    """Start a command; its answer is in ``.answer``."""
    handler, schema = world.hass.data["websocket_api"][f"middagsro/{kind}"]
    link = _Link()
    data = {"id": 1, "type": f"middagsro/{kind}", **msg}
    if schema is not False:
        data = schema(data)
    handler(world.hass, link, data)
    return link


async def spin(test: Any, turns: int = 20000) -> bool:
    for _ in range(turns):
        if test():
            return True
        await asyncio.sleep(0)
    return False


async def call(world: fs.World, kind: str, **msg: Any) -> dict[str, Any]:
    """A command that must answer: what everybody waits for is printed when it doesn't."""
    link = begin(world, kind, **msg)
    if not await spin(lambda: link.answer is not None):
        for t in asyncio.all_tasks():
            t.print_stack(limit=6)
        raise AssertionError(f"HANG {kind} {msg}")
    return link.answer  # type: ignore[return-value]


def watchdog(seconds: float) -> None:
    """Print what every task waits for, after a while."""
    import sys  # noqa: PLC0415
    import threading  # noqa: PLC0415

    loop = asyncio.get_running_loop()

    def look() -> None:
        for t in asyncio.all_tasks(loop):
            print("TASK", t.get_name(), file=sys.stderr)
            t.print_stack(limit=8, file=sys.stderr)

    timer = threading.Timer(seconds, look)
    timer.daemon = True
    timer.start()


class _Job(_Link):
    """Something Middagsro does by itself, as a command."""

    def __init__(self, work: Any) -> None:
        super().__init__()

        async def run() -> None:
            try:
                await work
                self.answer = {"success": True, "result": None}
            except (HomeAssistantError, RemaError, ValueError) as err:
                self.send_error(1, "middagsro_error", str(err))
            except Exception as err:
                self.async_handle_exception(None, err)

        self.task = asyncio.ensure_future(run())


def start_any(world: fs.World, name: str, kind: str, msg: dict[str, Any]) -> _Link:
    """Start a command, or (kind "~...") one of the jobs."""
    if not kind.startswith("~"):
        return begin(world, kind, **msg)
    planner = world.planner
    pid = msg["plan_id"]

    async def plan(update: bool) -> None:
        if update:
            planner.async_start_update(pid)
        else:
            planner.async_start_generation(fs.START)
        await planner._task
        if planner.status["state"] == "error":
            raise ValueError(planner.status["message"])

    work = {
        "~update": lambda: plan(True),
        "~generate": lambda: plan(False),
        "~refresh due": lambda: planner._async_refresh_due(pid, "main"),
        "~send due": lambda: planner._async_send_due(pid, "main"),
        "~poll": lambda: et.etilbud_list(world.hass).async_refresh(force=True),
        "~list": world.entry.runtime_data.shopping_list.async_refresh,
    }[kind]
    return _Job(work())


def jobs(world: fs.World) -> dict[str, tuple[str, dict[str, Any]]]:
    pid = {"plan_id": world.store.latest_plan["id"]}
    return {
        k: (k, pid) for k in ("~update", "~generate", "~refresh due", "~send due", "~poll", "~list")
    }
