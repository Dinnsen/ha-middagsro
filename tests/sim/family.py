"""A family using Middagsro at random, over the websocket, with the rules checked after every step.

The AI here does exactly as it is told, so what goes wrong is Middagsro's. The rules are
what a family would say: every dinner's food is on the list once, as much as it takes and
no more, what we have sent or bought is counted, and what we said ourselves stays.

Used by test_family.py. A failure is made as short as it can be and printed as commands:
put it in SEQUENCES there, and fix it.
"""

from __future__ import annotations

import asyncio
from collections import defaultdict
import copy
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
import json
import math
import random
import re
from types import SimpleNamespace
from typing import Any

from custom_components.middagsro import etilbud as et, mealplan as mp, planedit as pe
from custom_components.middagsro.amounts import package_size, parse_amount, to_base
from custom_components.middagsro.api import Offer, ShoppingList, ShoppingListItem
from custom_components.middagsro.dishes import (
    DAY_TEXTS,
    extra_eaters,
    household_portions,
    is_cooked,
    plan_day_kinds,
)
from custom_components.middagsro.inventory import inventory
from custom_components.middagsro.shoplist import _EMPTIED
from tests.conftest import make_product

LIDL, COOP = "71c90", "DWZE1w"
START = date(2026, 10, 18)  # a sunday
THURSDAY = date(2026, 10, 22)

# key -> (recipe name, product id, product name, underline, price, department, unit)
GOODS = {
    "beef": ("Hakket oksekød", 1001, "HK. OKSEKØD 8-12%", "500 GR. / DANSK", 40.0, "Kød", "g"),
    "chicken": ("Kyllingebryst", 1002, "KYLLINGEBRYST", "600 GR. / DANSK", 45.0, "Kød", "g"),
    "salmon": ("Laksefilet", 1003, "LAKSEFILET", "400 GR. / NORGE", 55.0, "Fisk & skaldyr", "g"),
    "bacon": ("Bacon", 1004, "BACON", "150 GR. / DANSK", 15.0, "Kød", "g"),
    "shrimp": ("Rejer", 1005, "REJER", "200 GR. / PILLEDE", 30.0, "Fisk & skaldyr", "g"),
    "chickpeas": ("Kikærter", 1006, "KIKÆRTER", "400 GR. / REMA 1000", 6.0, "Kolonial", "g"),
    "spaghetti": ("Spaghetti", 1007, "SPAGHETTI", "1 KG / REMA 1000", 9.0, "Kolonial", "g"),
    "rice": ("Jasminris", 1008, "JASMINRIS", "1 KG / REMA 1000", 15.0, "Kolonial", "g"),
    "potatoes": ("Kartofler", 1009, "KARTOFLER", "2 KG / DANSK", 14.0, "Frugt & grønt", "g"),
    "carrots": ("Gulerødder", 1010, "GULERØDDER", "1 KG / DANSK", 10.0, "Frugt & grønt", "g"),
    "broccoli": ("Broccoli", 1011, "BROCCOLI", "400 GR. / SPANIEN", 12.0, "Frugt & grønt", "g"),
    "cream": ("Piskefløde", 1013, "PISKEFLØDE", "500 ML / REMA 1000", 14.0, "Mejeri", "ml"),
    "coconut": ("Kokosmælk", 1014, "KOKOSMÆLK", "400 ML / REMA 1000", 8.0, "Kolonial", "ml"),
    "spinach": ("Spinat", 1016, "SPINAT", "200 GR. / DANSK", 10.0, "Frugt & grønt", "g"),
    "lentils": ("Røde linser", 1018, "RØDE LINSER", "500 GR. / REMA 1000", 12.0, "Kolonial", "g"),
    "feta": ("Feta", 1019, "FETA", "200 GR. / ARLA", 18.0, "Mejeri", "g"),
}
PRODUCTS = [
    make_product(pid, name, price, underline=under, department=dep)
    for _n, pid, name, under, price, dep, _u in GOODS.values()
] + [
    make_product(2001, "SPAGHETTI FULDKORN", 13.0, underline="500 GR. / REMA 1000"),
    make_product(2002, "JASMINRIS LUKSUS", 25.0, underline="500 GR. / REMA 1000"),
    make_product(2003, "TOILETPAPIR", 30.0, underline="8 STK. / LAMBI", department="Husholdning"),
    make_product(2004, "KAFFE", 50.0, underline="400 GR. / MERRILD"),
]
BY_ID = {p.id: p for p in PRODUCTS}
KEY_OF_NAME = {g[0].lower(): k for k, g in GOODS.items()}
KEY_OF_PID = {g[1]: k for k, g in GOODS.items()} | {2001: "spaghetti", 2002: "rice"}

# dish -> (kind, {good: amount for four}); the first ten are in the family's collection
DISHES: dict[str, tuple[str, dict[str, int]]] = {
    "Spaghetti bolognese": ("normal", {"beef": 500, "spaghetti": 400, "carrots": 300}),
    "Lakseret med spinat": ("normal", {"salmon": 500, "spinach": 200, "potatoes": 800}),
    "Kyllingewok": ("normal", {"chicken": 600, "broccoli": 400, "rice": 300}),
    "Linsesuppe": ("vegetar", {"lentils": 300, "coconut": 400, "carrots": 400}),
    "Carbonara": ("normal", {"bacon": 200, "spaghetti": 400, "cream": 200}),
    "Fiskegratin": ("normal", {"shrimp": 400, "potatoes": 1000, "cream": 300}),
    "Frikadeller": ("normal", {"beef": 500, "potatoes": 1000, "carrots": 400}),
    "Kikærtecurry": ("vegetar", {"chickpeas": 600, "coconut": 400, "rice": 300}),
    "Hønsefrikasse": ("normal", {"chicken": 500, "cream": 200, "potatoes": 800}),
    "Græsk fad": ("vegetar", {"feta": 200, "broccoli": 500, "potatoes": 1000}),
    # written by the AI
    "Rejepasta": ("normal", {"shrimp": 300, "spaghetti": 400, "cream": 200}),
    "Baconkartofler": ("normal", {"bacon": 300, "potatoes": 1200, "spinach": 200}),
}
NAMES = list(DISHES)
USERS = {key: {name for name, (_k, goods) in DISHES.items() if key in goods} for key in GOODS}
OWN = NAMES[:10]
# On offer from thursday: the dinners from then on are built on it.
LATE = ("chicken", "feta")
OFFERS = [
    Offer(
        id=f"late-{key}", heading=GOODS[key][0], description=None, price=GOODS[key][4] - 5,
        pre_price=GOODS[key][4], quantity=GOODS[key][3].split(" /")[0].lower(),
        valid_from=datetime(2026, 10, 21, 22, 0, tzinfo=UTC).isoformat(),
        valid_to=datetime(2026, 10, 24, 21, 59, tzinfo=UTC).isoformat(),
    )
    for key in LATE
]  # fmt: skip


def text_amount(key: str, amount: float) -> str:
    return f"{math.ceil(amount - 1e-6):d} {GOODS[key][6]}"


def collection() -> list[dict[str, Any]]:
    """The recipes the family has: half of them linked to products."""
    out = []
    for n, name in enumerate(OWN):
        kind, goods = DISHES[name]
        out.append(
            {
                "id": f"r{n}", "name": name, "type": kind, "servings": 4, "active_minutes": 20,
                "total_minutes": 30, "rating": "like", "favorite": False, "tip": "",
                "source": "own", "url": None, "image": None, "times_planned": 0,
                "last_planned": None,
                "ingredients": [
                    {
                        "name": GOODS[k][0], "amount": text_amount(k, a),
                        "product": {"id": GOODS[k][1], "name": GOODS[k][2], "underline": GOODS[k][3]},
                    }
                    if n % 2 == 0
                    else {"name": GOODS[k][0], "amount": text_amount(k, a)}
                    for k, a in goods.items()
                ],
                "steps": [{"text": "Lav maden.", "minutes": 20}],
            }
        )  # fmt: skip
    return out


def people(*ages: int) -> list[dict[str, Any]]:
    return [{"role": "adult" if a > 17 else "child", "age": a, "sex": "female"} for a in ages]


HOUSEHOLDS = {
    "four adults": people(40, 40, 40, 40), "single": people(30), "two": people(60, 61),
    "baby": people(30, 31, 0), "big": people(40, 41, 15, 13, 9, 7, 4), "family": people(40, 41, 8, 5),
}  # fmt: skip


class RemaList:
    """REMA's own list, as the app has it."""

    def __init__(self) -> None:
        self.items: list[ShoppingListItem] = []
        self.next = 1

    def reset(self) -> None:
        self.items, self.next = [], 1

    async def get(self, *_a: Any) -> ShoppingList:
        return ShoppingList(id=777, name="Indkøb", items=[copy.copy(i) for i in self.items])

    async def add(
        self, shopping_list: ShoppingList | None, *, amount: int = 1,
        product_id: int | None = None, name: str | None = None,
    ) -> None:  # fmt: skip
        # Added to what the caller has read, as the app does: a list read before something
        # was put on it makes a second item of it.
        known = shopping_list or ShoppingList(id=1, name="", items=self.items)
        found = known.find(product_id=product_id, name=name)
        if found is not None:
            found = next(i for i in self.items if i.id == found.id)
        if found is not None:
            found.amount = amount if found.bought else found.amount + amount
            found.bought = False
            return
        product = BY_ID.get(product_id or 0)
        self.items.append(
            ShoppingListItem(
                id=self.next, name=product.name if product else str(name), bought=False,
                amount=amount, product_id=product_id,
                underline=product.underline if product else None,
                price=product.price if product else None, is_on_discount=False,
            )
        )  # fmt: skip
        self.next += 1

    async def update(self, _list: int, item_id: int, **changes: Any) -> dict[str, Any]:
        for item in self.items:
            if item.id == item_id:
                for key, value in changes.items():
                    setattr(item, key, value)
        return {}

    async def delete(self, _list: int, ids: list[int]) -> None:
        self.items = [i for i in self.items if i.id not in ids]

    def tick(self, item: ShoppingListItem) -> None:
        item.bought = True

    def take(self, item: ShoppingListItem) -> None:
        self.items.remove(item)

    def amounts(self) -> dict[str, int]:
        out: dict[str, int] = defaultdict(int)
        for i in self.items:
            if not i.bought:
                out[str(i.product_id or i.name.strip().lower())] += i.amount
        return dict(out)


class CartList(RemaList):
    """BilkaToGo's basket: products and how many."""

    async def set(self, product_id: int, amount: int, *, verify: bool = True) -> None:
        self.items = [i for i in self.items if i.product_id != product_id]
        if amount > 0:
            await self.add(None, amount=amount, product_id=product_id)
            self.items[-1].id = product_id  # as the real basket has it

    async def confirm(self, targets: dict[int, int]) -> set[int]:
        there = self.amounts()
        return {p for p, n in targets.items() if there.get(str(p), 0) == n}

    def amount(self, product_id: int, shopping_list: Any = None) -> int:
        return self.amounts().get(str(product_id), 0)


class LocalList(RemaList):
    """The list Middagsro keeps itself, for a shop without one."""

    client: Any = None

    def reset(self) -> None:
        if self.client is not None:
            self.client._items = []

    @property
    def items(self) -> list[ShoppingListItem]:  # type: ignore[override]
        return [
            ShoppingListItem(id=i["id"], name=i["name"], bought=bool(i.get("bought")),
                             amount=i["amount"], product_id=None, underline=None, price=None,
                             is_on_discount=False)
            for i in (self.client._items or [])
        ]  # fmt: skip

    @items.setter
    def items(self, value: list[ShoppingListItem]) -> None:
        pass

    def tick(self, item: ShoppingListItem) -> None:
        next(i for i in self.client._items if i["id"] == item.id)["bought"] = True

    def take(self, item: ShoppingListItem) -> None:
        self.client._items[:] = [i for i in self.client._items if i["id"] != item.id]


def shown(text: str) -> dict[str, str]:
    """The dishes a prompt lets the AI choose among: {name: id}."""
    rows = [line.split(" | ") for line in text.splitlines() if re.match(r"r\d+ \| ", line)]
    return {row[1]: row[0] for row in rows}


class ObeyingAI:
    """An AI that does exactly as it is told: what goes wrong is Middagsro's."""

    def __init__(self) -> None:
        self.days: list[dict[str, Any]] = []
        self.portions = 4.0  # what the household eats
        self.percent = 100  # ... and how much of it this family wants
        self.offers = False  # thursday's offers are in the avis
        self.slip: str | None = None  # an ingredient it adds though it must not
        self.extra: str | None = None  # something more its recipes use ("Persille")

    def goods(self, dish: str, factor: float) -> dict[str, float]:
        return {k: a * factor for k, a in DISHES.get(dish, ("", {}))[1].items()}

    async def __call__(self, hass: Any, **kw: Any) -> SimpleNamespace:
        await asyncio.sleep(0)
        task, text = kw["task_name"], kw["instructions"]
        if task == "REMA 1000 madplan":
            return SimpleNamespace(data=self.plan(text))
        if task.startswith("REMA 1000 opskrift"):
            return SimpleNamespace(data=self.recipe(text))
        if task == "Fryserplan":
            return SimpleNamespace(data=self.freezer(text))
        return SimpleNamespace(data={})

    def plan(self, text: str) -> dict[str, Any]:
        """The week's dishes by the ids they are shown with; new ones by their names."""
        rows = shown(text)
        return {"days": [
            {"date": day["date"], "id": "rester"} if day["uses_leftovers_from"]
            else {"date": day["date"], "id": rows.get(day["dish"], "ny"), "dish": day["dish"]}
            for day in self.days
        ]}  # fmt: skip

    def offer(self, key: str) -> str | None:
        """Thursday's offer on a thing, when every dinner with it is from thursday on."""
        days = [d["date"] for d in self.days if key in DISHES.get(d["dish"], ("", {}))[1]]
        late = self.offers and key in LATE and min(days) >= THURSDAY.isoformat()
        return f"o{LATE.index(key)}" if late else None

    def freezer(self, text: str) -> dict[str, Any]:
        """Four dishes for the freezer: of those shown, or with recipes for four each."""
        if rows := shown(text):
            return {"options": [{"id": rows[d]} for d in self.frozen if d in rows]}
        return {
            "days": [
                {
                    "dish": dish, "servings": 4, "active_minutes": 20, "total_minutes": 60, "tip": "",
                    "ingredients": [{"name": GOODS[k][0], "amount": text_amount(k, a)}
                                    for k, a in DISHES[dish][1].items()],
                    "steps": [{"text": "Lav maden.", "minutes": 20}],
                }
                for dish in self.frozen
            ]
        }  # fmt: skip

    frozen: list[str] = []

    def recipe(self, text: str) -> dict[str, Any]:
        dish = re.search(r"aftensmaden \w+ [\d-]+: (.+?)\.\n", text).group(1)  # type: ignore[union-attr]
        assert "præcis 4 voksenportioner" in text
        goods = self.goods(dish, 1)
        ingredients = [{"name": GOODS[k][0], "amount": text_amount(k, a)} for k, a in goods.items()]
        if self.extra:
            ingredients.append({"name": self.extra, "amount": "1 bundt"})
        if self.slip:
            ingredients.append({"name": self.slip, "amount": "100 g"})
        return {"ingredients": ingredients, "steps": [{"text": "Lav maden.", "minutes": 20}],
                "tip": "", "active_minutes": 20, "total_minutes": 30}  # fmt: skip


class Broken(Exception):
    """A rule is broken."""

    def __init__(self, code: str, detail: str) -> None:
        super().__init__(f"{code}: {detail}")
        self.code, self.detail = code, detail


async def search(query: str, limit: int = 24, at: datetime | None = None) -> list[Any]:
    words = [w for w in re.split(r"[^\wæøå]+", query.lower()) if len(w) > 1]
    alias = {"oksekød": "okse"}
    return [
        p for p in PRODUCTS
        if any(w in p.name.lower() or alias.get(w, "\0") in p.name.lower() for w in words)
    ][:limit]  # fmt: skip


async def products(ids: list[int], at: datetime | None = None) -> list[Any]:
    return [BY_ID[i] for i in ids if i in BY_ID]


async def offer_products(offers: list[Offer]) -> list[Offer]:
    """The products the week's offers are for."""
    return [
        replace(o, product_ids=(GOODS[o.id.removeprefix("late-")][1],), unlinked=False)
        for o in offers
    ]


class World:
    """The family's Middagsro: the entry, the AI, the shops' lists, and what the family has set."""

    def __init__(self, hass: Any, entry: Any, ws: Any, rema: RemaList, site: Any, ai: ObeyingAI,
                 ignore: set[str], settings: dict[str, Any] | None = None) -> None:  # fmt: skip
        self.hass, self.entry, self.ws = hass, entry, ws
        self.rema, self.site, self.ai, self.ignore = rema, site, ai, ignore
        self.base_settings = settings or {}
        self.n = 0
        self.log: list[str] = []
        self.household = HOUSEHOLDS["four adults"]
        self.frozen = False  # the family is at its freezer plan, not the week's

    @property
    def planner(self) -> Any:
        return self.entry.runtime_data.planner

    @property
    def eats(self) -> float:
        """The household's portions as the settings are now."""
        return household_portions(self.store.settings)

    @property
    def away(self) -> str:
        return COOP if self.planner.dealer_id == LIDL else LIDL

    @property
    def store(self) -> Any:
        return self.entry.runtime_data.store

    async def call(self, kind: str, **msg: Any) -> dict[str, Any]:
        self.n += 1
        await self.ws.send_json({"id": self.n, "type": f"middagsro/{kind}", **msg})
        answer = await self.ws.receive_json()
        if not answer["success"] and answer["error"]["code"] != "middagsro_error":
            raise Broken("CRASH", f"{kind} {msg}: {answer['error']}")
        self.log.append(
            f"{kind} {json.dumps(msg if kind != 'settings' else {}, ensure_ascii=False)}"
            + ("" if answer["success"] else f"  -> {answer['error']['message']}")
        )
        return answer

    # ------------------------------------------------------------ start again

    async def reset(self) -> None:
        for key in list(self.planner._sends):
            self.planner._sends.pop(key)()
        store = self.store
        store.plans, store.freezer_plans, store.choices = [], [], {}
        store.recipes, store.note = collection(), ""
        inventory(self.hass).data = {"items": [], "consumed": []}
        self.hass.data.pop(_EMPTIED, None)
        self.rema.reset()
        self.site.rows[7].clear()
        shared = et.etilbud_list(self.hass)
        shared.items = []
        for key in ("refs", "products"):
            shared.data.pop(key, None)
        self.ai.slip = self.ai.extra = None
        await store.async_set_settings(
            {
                "ai_task_entity": "ai_task.assistant", "days": 5, "budget": 0, "fixed_days": [],
                "leftover_days": 1, "max_vegetarian": 5, "recipe_planner": False,
                "no_repeat_weeks": 0, "uncertain_items": "send",
                "household": self.household,
                "must_haves": [{"name": "Kaffe", "product_id": 2004 if self.planner.prices else None,
                                "amount": 1}],
                "portion_percent": 100, "pantry": "salt, peber", "shop_late_week": self.ai.offers,
                **self.base_settings,
            }
        )  # fmt: skip
        self.ai.portions, self.ai.percent = self.eats, 100
        self.frozen = False
        await self.entry.runtime_data.shopping_list.async_refresh()
        # What the family has set: checked to stay.
        self.packs: dict[str, int] = {}
        self.added: dict[str, str] = {}
        self.texts: dict[tuple[str, str], str] = {}
        self.deleted: dict[tuple[str, str], set[str]] = defaultdict(set)  # and for which dinners
        self.skipped: set[str] = set()
        # What the family has spoken about: the dishes a thing was for when it deleted the
        # line, set a number or left it out. How much of it is bought for them is theirs.
        self.said: dict[tuple[str, str], set[str]] = defaultdict(set)
        # (plan, dish): the portions it is for (two, when a skipped day has it as well).
        self.written: dict[tuple[str, str], set[float]] = defaultdict(set)
        self.dirty: set[str] = set()  # on the shop's list, changed there by the family
        self.dirty_rows = False
        self.log = []
        self.before: Any = None  # the plan and the family's books before the last change
        self.planner.last_change = None

    # ------------------------------------------------------------ what to act on

    @property
    def plans(self) -> list[dict[str, Any]]:
        """The week's plans and the freezer's."""
        return [*self.store.plans, *self.store.freezer_plans]

    def plan(self) -> dict[str, Any] | None:
        if self.frozen:
            return self.store.freezer_plans[0] if self.store.freezer_plans else None
        return self.store.latest_plan

    def users(self, key: str | None) -> set[str]:
        """The dinners that use a thing now."""
        return {d["dish"] for d in (self.plan() or {}).get("days", [])
                if is_cooked(d) and key in DISHES.get(d["dish"], ("", {}))[1]}  # fmt: skip

    def speak(self, key: str | None) -> None:
        """The family decides about a thing, for the dinners that use it now."""
        plan = self.plan()
        if key and plan:
            self.said[plan["id"], key] |= self.users(key)

    def wrote(self, *dishes: str) -> None:
        """Dishes are written for the household as it is now."""
        plan = self.plan()
        if plan:
            for dish in dishes:
                aside = [a["day"]["dish"] for a in (plan.get("skipped_days") or {}).values()]
                if dish not in aside:
                    self.written[plan["id"], dish].clear()
                portions = self.eats * plan.get("portion_percent", 100) / 100
                self.written[plan["id"], dish].add(portions)

    # What the family has set, as the checks know it: it goes back with the plan.
    BOOKS = ("packs", "added", "texts", "deleted", "skipped", "said", "written")

    async def act(self, action: tuple[str, int, int]) -> None:
        kind, a, b = action
        change = self.planner.last_change
        if kind != "back":
            books = {name: copy.deepcopy(getattr(self, name)) for name in self.BOOKS}
            plan = copy.deepcopy(self.plan())
        await getattr(self, f"do_{kind}")(a, b)
        if kind != "back":  # Fortryd is for what was just done
            self.before = (books, plan) if self.planner.last_change is not change else None
        if kind not in ("gen", "freeze") and self.plan() is None:
            return
        await self.hass.async_block_till_done()
        shared = et.etilbud_list(self.hass)
        if shared.ready:
            await shared.async_refresh(force=True)
        await self.entry.runtime_data.shopping_list.async_refresh()

    async def do_gen(self, a: int, b: int) -> None:
        """Make (or remake) the plan: five days, one of leftovers, perhaps a day skipped."""
        if self.frozen:
            return await self.do_freeze(a, b)
        rng = random.Random(a * 1000 + b)
        days = self.store.settings["days"]
        window = [START + timedelta(days=i) for i in range(days)]
        skip = {window[b % days]} if b % 3 == 0 and days > 2 else set()
        kinds = self.kinds(window)
        dates = [d for d in window if d not in skip and kinds[d.isoformat()]["kind"] != "rye"]
        names = rng.sample(NAMES, len(dates))
        left = rng.randrange(1, len(dates)) if len(dates) >= 3 else None
        self.menu(dates, names, left, kinds)
        answer = await self.call("generate", start_date=START.isoformat(),
                                 skip_dates=[d.isoformat() for d in skip],
                                 use_freezer=bool(inventory(self.hass).items))  # fmt: skip
        if answer["success"]:
            await self.planner._task
            if self.planner.status["state"] == "error":
                raise Broken("NOPLAN", str(self.planner.status["message"]))
            self.wrote(*(d["dish"] for d in self.plan()["days"]))  # type: ignore[index]
            self.rye(kinds)

    def kinds(self, window: list[date], plan: dict[str, Any] | None = None) -> dict[str, Any]:
        """What the days are: the settings' fixed days, and what the plan was made with."""
        return plan_day_kinds(self.store.settings, window, (plan or {}).get("day_kinds"))

    def rye(self, kinds: dict[str, Any]) -> None:
        """The rye bread days of a plan just made: written there, as by the family."""
        plan = self.plan()
        for iso in (d["date"] for d in plan["days"]) if plan else ():
            if kinds.get(iso, {}).get("kind") == "rye":
                self.texts.setdefault((plan["id"], iso), DAY_TEXTS["rye"])  # type: ignore[index]

    def menu(
        self, dates: list[date], names: list[str], left: int | None, kinds: dict[str, Any]
    ) -> None:
        """What the AI answers for these days: the dishes, with the fixed days as they are."""
        names = list(names)
        for n, day in enumerate(dates):
            kind = kinds[day.isoformat()]
            if kind["kind"] == "rest":
                left = n or None
            elif kind["kind"] in ("fixed", "veg"):
                dish = kind["text"]
                if kind["kind"] == "veg":
                    dish = next(
                        x for x in NAMES if DISHES[x][0] == "vegetar" and x not in names[:n]
                    )
                if dish in names:
                    names[names.index(dish)] = names[n]
                names[n] = dish
        self.ai.days = []
        for n, day in enumerate(dates):
            rest, fixed = n == left, kinds[day.isoformat()]["kind"] == "fixed"
            dish = self.ai.days[-1]["dish"] if rest else names[n]
            self.ai.days.append(
                {
                    "date": day.isoformat(), "dish": pe.leftovers_dish(dish) if rest else dish,
                    "type": "rester" if rest else "fast" if fixed else DISHES[dish][0],
                    "uses_leftovers_from": dates[n - 1].isoformat() if rest else None,
                    "makes_leftovers": left is not None and n + 1 == left,
                    "servings": round(self.ai.portions), "active_minutes": 20, "total_minutes": 30,
                    "recipe_id": f"r{OWN.index(dish)}" if dish in OWN and not rest else None,
                    "uses": [] if rest else [GOODS[k][0] for k in DISHES[dish][1]],
                }
            )  # fmt: skip

    async def do_fixed(self, a: int, b: int) -> None:
        """Days that are the same every week: the next plan (or the update) has them."""
        fixed = [
            {"weekday": 0, "kind": "veg"}, {"weekday": 1, "kind": "fixed", "text": NAMES[b % 12]},
            {"weekday": 2, "kind": "rye"}, {"weekday": 3, "kind": "rest"},
        ]  # fmt: skip
        chosen = [f for n, f in enumerate(fixed) if a >> n & 1]
        await self.call("settings", settings={**self.store.settings, "fixed_days": chosen})

    async def do_freeze(self, a: int, b: int) -> None:
        """Make a freezer plan of four dishes."""
        self.frozen = True
        self.ai.frozen = random.Random(a * 1000 + b).sample(NAMES, 4)
        got = await self.call(
            "freezer/generate", count=4, use_freezer=bool(inventory(self.hass).items)
        )
        if got["success"]:
            await self.planner._task
            if self.planner.status["state"] == "error":
                raise Broken("NOPLAN", str(self.planner.status["message"]))
            plan = self.plan()
            for day in plan["days"]:  # type: ignore[index]
                self.written[plan["id"], day["dish"]] = {4}  # type: ignore[index]

    async def do_portions(self, a: int, b: int) -> None:
        """Another number of portions of one of the freezer's dishes."""
        plan = self.plan()
        if plan and plan.get("kind") == "freezer":
            day = self.day(a)
            got = await self.call(
                "freezer/portions", plan_id=plan["id"], date=day["date"], portions=1 + b % 12
            )
            if got["success"]:
                self.written[plan["id"], day["dish"]] = {1 + b % 12}

    async def do_stock(self, a: int, b: int) -> None:
        """The family writes down what it has at home (it counts in the next plan)."""
        key = list(GOODS)[a % len(GOODS)]
        await self.call("inventory/edit", name=GOODS[key][0], amount=100 + b, unit=GOODS[key][6])

    async def do_guests(self, a: int, b: int) -> None:
        """Other people at the table from now on, or another portion size."""
        if b % 3:
            people_now = list(HOUSEHOLDS.values())[a % len(HOUSEHOLDS)]
            await self.call("settings", settings={**self.store.settings, "household": people_now})
        else:
            await self.call(
                "settings",
                settings={**self.store.settings, "portion_percent": (75, 100, 130)[a % 3]},
            )
            self.ai.percent = self.store.settings["portion_percent"]
        self.ai.portions = self.eats

    async def do_people(self, a: int, b: int) -> None:
        """More, or fewer, at the table one day."""
        if self.plan() and not self.frozen:
            day = self.day(a)
            await self.call(
                "day/people", plan_id=self.plan()["id"], date=day["date"], people=1 + b % 12
            )  # type: ignore[index]

    async def do_back(self, a: int, b: int) -> None:
        """Fortryd: the plan is as it was before the last change, but for what is in the
        shop's list."""
        change, then = self.planner.last_change, self.before
        if change is None or then is None:
            return
        got = await self.call("plan/undo", plan_id=change.plan_id, token=change.token)
        if not got["success"]:
            return
        books, plan = then
        for name, book in books.items():
            setattr(self, name, book)
        self.before = None
        now = self.store.get_plan(change.plan_id)

        def week(p: dict[str, Any]) -> list[Any]:
            return [
                (d["date"], d["dish"], d.get("people"), [i["amount"] for i in d["ingredients"]])
                for d in p["days"]
            ]

        def basket(p: dict[str, Any]) -> list[Any]:
            gone = ("sent", "bought", "done", "buy_at", "cleared")
            return sorted(
                (x["name"], x["packages"]) for x in p["shopping"] if not any(x.get(k) for k in gone)
            )

        if plan["id"] == now["id"]:
            if week(plan) != week(now):
                self.broken("BACK_DAYS", f"{week(plan)} became {week(now)}")
            touched = any(
                x.get("sent") or x.get("buy_at") for x in [*plan["shopping"], *now["shopping"]]
            )
            if not touched and basket(plan) != basket(now):
                self.broken("BACK_LIST", f"{basket(plan)} became {basket(now)}")

    async def do_pantry(self, a: int, b: int) -> None:
        """The family always has carrots, or no longer does."""
        pantry = "salt, peber, gulerødder" if b % 2 else "salt, peber"
        await self.call("settings", settings={**self.store.settings, "pantry": pantry})
        for plan in self.plans:  # the list follows the next change, or when it is asked to
            await self.call("plan/sync", plan_id=plan["id"])

    def has(self, key: str) -> bool:
        return key == "carrots" and "gulerødder" in self.store.settings["pantry"]

    def day(self, n: int) -> dict[str, Any]:
        days = self.plan()["days"]  # type: ignore[index]
        return days[n % len(days)]

    def line(self, n: int, test: Any = lambda line: True) -> dict[str, Any] | None:
        lines = [x for x in self.plan()["shopping"] if test(x)]  # type: ignore[index]
        return lines[n % len(lines)] if lines else None

    def forget_text(self, *dates: str) -> None:
        for iso in dates:
            self.texts.pop((self.plan()["id"], iso), None)  # type: ignore[index]

    async def do_swap(self, a: int, b: int) -> None:
        if not self.plan():
            return
        day, dish = self.day(a), NAMES[b % len(NAMES)]
        if dish in [d["dish"] for d in self.plan()["days"]]:  # type: ignore[index]
            return
        self.forget_text(day["date"])
        rid = next((r["id"] for r in self.store.recipes if r["name"] == dish), None)
        if rid and b % 2:
            await self.call(
                "recipes/plan", recipe_id=rid, plan_id=self.plan()["id"], date=day["date"]
            )  # type: ignore[index]
        else:
            await self.call("swap", plan_id=self.plan()["id"], date=day["date"],  # type: ignore[index]
                            option={"dish": dish, "type": DISHES[dish][0], "recipe_id": rid})  # fmt: skip
        if dish in [d["dish"] for d in self.plan()["days"]]:  # type: ignore[index]
            self.new_food(dish)
            self.wrote(dish)

    def new_food(self, dish: str) -> None:
        """A dish just chosen: the family has said nothing about what it takes yet."""
        for (plan_id, _key), dishes in self.said.items():
            if plan_id == self.plan()["id"]:  # type: ignore[index]
                dishes.discard(dish)
        for key in [
            k
            for k in self.deleted
            if k[0] == self.plan()["id"] and KEY_OF_NAME.get(k[1]) in DISHES[dish][1]
        ]:
            del self.deleted[key]

    async def do_move(self, a: int, b: int) -> None:
        if not self.plan():
            return
        day = self.day(a)
        plan = self.plan()
        other = date.fromisoformat(day["date"]) + timedelta(days=1 if b % 2 else -1)
        got = await self.call(
            "day/move", plan_id=plan["id"], date=day["date"], direction="down" if b % 2 else "up"
        )  # type: ignore[index]
        if got["success"]:
            x, y = (plan["id"], day["date"]), (plan["id"], other.isoformat())  # type: ignore[index]
            one, two = self.texts.pop(x, None), self.texts.pop(y, None)
            if one:
                self.texts[y] = one
            if two:
                self.texts[x] = two

    async def do_clear(self, a: int, b: int) -> None:
        if self.plan():
            day = self.day(a)
            self.forget_text(day["date"])
            await self.call("day/clear", plan_id=self.plan()["id"], date=day["date"])  # type: ignore[index]

    async def do_skip(self, a: int, b: int) -> None:
        if self.plan() and len(self.plan()["days"]) > 1:  # type: ignore[index]
            day = self.day(a)
            self.forget_text(day["date"])
            await self.call("day/clear", plan_id=self.plan()["id"], date=day["date"], skip=True)  # type: ignore[index]

    async def do_restore(self, a: int, b: int) -> None:
        plan = self.plan()
        if plan and plan.get("skipped"):
            await self.call(
                "day/restore", plan_id=plan["id"], date=plan["skipped"][a % len(plan["skipped"])]
            )

    async def do_text(self, a: int, b: int) -> None:
        if self.plan():
            day = self.day(a)
            iso, plan_id = day["date"], self.plan()["id"]  # type: ignore[index]
            got = await self.call("day/text", plan_id=plan_id, date=iso, text="Spiser ude")
            if got["success"]:
                self.texts[plan_id, iso] = "Spiser ude"

    async def do_leftovers(self, a: int, b: int) -> None:
        if not self.plan():
            return
        day = self.day(a)
        before = [
            d["date"] for d in self.plan()["days"] if d["date"] < day["date"] and is_cooked(d)
        ]  # type: ignore[index]
        source = before[b % len(before)] if before and b % 2 else None
        got = await self.call(
            "day/leftovers", plan_id=self.plan()["id"], date=day["date"], source=source
        )  # type: ignore[index]
        if got["success"]:
            self.forget_text(day["date"])

    async def do_packs(self, a: int, b: int) -> None:
        line = (
            self.line(
                a, lambda x: not x.get("sent") and not x.get("cleared") and not x.get("buy_at")
            )
            if self.plan()
            else None
        )
        if line:
            got = await self.call(
                "plan/line", plan_id=self.plan()["id"], line_id=line["id"], packages=1 + b % 5
            )  # type: ignore[index]
            if got["success"]:
                self.packs[line["id"]] = 1 + b % 5
                if not line.get("must_have") and not line.get("added"):
                    self.speak(self.good(line))

    async def do_product(self, a: int, b: int) -> None:
        """Another product for the spaghetti or the rice."""
        line = self.line(a, lambda x: not x.get("sent") and not x.get("buy_at")
                         and x["name"] in ("Spaghetti", "Jasminris")) if self.plan() else None  # fmt: skip
        if line:
            pid = 2001 if line["name"] == "Spaghetti" else 2002
            self.skipped.discard(line["id"])
            await self.call(
                "plan/line", plan_id=self.plan()["id"], line_id=line["id"], product_id=pid
            )  # type: ignore[index]

    async def do_delete(self, a: int, b: int) -> None:
        line = (
            self.line(
                a, lambda x: not x.get("must_have") and not x.get("added") and not x.get("buy_at")
            )
            if self.plan()
            else None
        )
        if line:
            plan = self.plan()
            got = await self.call("plan/line", plan_id=plan["id"], line_id=line["id"], delete=True)  # type: ignore[index]
            if got["success"]:
                self.speak(self.good(line))
            if got["success"] and all(x["name"] != line["name"] for x in self.plan()["shopping"]):
                self.deleted[plan["id"], line["name"].lower()] |= self.users(self.good(line))  # type: ignore[index]

    async def do_review(self, a: int, b: int) -> None:
        line = (
            self.line(a, lambda x: not x.get("added") and not x.get("must_have"))
            if self.plan()
            else None
        )
        if line:
            action = ("have", "have", "skip", "unskip", "keep", "forget")[b % 6]
            got = await self.call(
                "plan/review", plan_id=self.plan()["id"], line_id=line["id"], action=action
            )  # type: ignore[index]
            if got["success"]:
                if action in ("have", "skip"):
                    self.skipped.add(line["id"])
                    self.speak(self.good(line))
                elif action in ("unskip", "keep"):
                    self.skipped.discard(line["id"])

    async def do_add(self, a: int, b: int) -> None:
        if self.plan():
            plan_id = self.plan()["id"]  # type: ignore[index]
            what = (
                {"product_id": 2003, "amount": 1 + a % 3}
                if b % 2
                else {"name": f"Ting {a}", "amount": 1}
            )
            got = await self.call("plan/add", plan_id=plan_id, listed=b % 4 > 1, **what)
            if got["success"]:
                self.added[got["result"]["id"]] = plan_id

    async def do_unadd(self, a: int, b: int) -> None:
        line = self.line(a, lambda x: x.get("added")) if self.plan() else None
        if line:
            got = await self.call("plan/remove", plan_id=self.plan()["id"], line_id=line["id"])  # type: ignore[index]
            if got["success"]:
                self.added.pop(line["id"], None)

    async def do_put(self, a: int, b: int) -> None:
        """Put all (or one thing, or one thing in Lidl) on the lists."""
        plan = self.plan()
        if not plan:
            return
        lines = [x for x in plan["shopping"] if not mp.on_a_list(x) and not x.get("skipped")]
        if not lines:
            return
        if b % 3:
            lines = [lines[a % len(lines)]]
        lidl = (
            {"dealer_id": self.away, "price": 9.0, "heading": lines[0]["name"]}
            if b % 3 == 2
            else {}
        )
        await self.call(
            "list/put", plan_id=plan["id"], picks=[{"line_id": x["id"], **lidl} for x in lines]
        )

    async def do_takeback(self, a: int, b: int) -> None:
        if self.plan():
            ids = {x["id"] for x in (self.plan().get("last_listed") or {}).get("lines") or []}  # type: ignore[union-attr]
            for line_id in ids:
                self.skipped.discard(line_id)
            await self.call("list/take_back", plan_id=self.plan()["id"])  # type: ignore[index]

    async def do_send(self, a: int, b: int) -> None:
        plan = self.plan()
        if not plan:
            return
        if b % 3 == 0:
            line = self.line(a, lambda x: not x.get("sent") and not x.get("buy_at"))
            if line:
                self.skipped.discard(line["id"])
                await self.call("send", plan_id=plan["id"], line_id=line["id"])
        else:
            await self.call("send", plan_id=plan["id"], part="all")

    async def do_unsend(self, a: int, b: int) -> None:
        """REMA's list was lost: the family takes the last send off it in the app. Middagsro
        isn't told (its "put back" is gone, 3.1.2b1): those items are the family's now."""
        plan = self.plan()
        if not plan or not plan.get("last_sent"):
            return
        ids = set(plan["last_sent"]["ids"])
        for line in plan["shopping"]:
            if line["id"] in ids and line.get("sent") and not line.get("etilbud"):
                put = mp.list_entry(line)
                found = ShoppingList(id=1, name="", items=self.rema.items).find(
                    product_id=put.get("product_id"), name=put.get("name"))  # fmt: skip
                if found:
                    self.rema.take(found)
                    self.dirty.add(str(found.product_id or found.name.strip().lower()))

    async def do_esend(self, a: int, b: int) -> None:
        if self.plan():
            await self.call("etilbud/send", plan_id=self.plan()["id"])  # type: ignore[index]

    async def do_emove(self, a: int, b: int) -> None:
        """Between REMA's list and eTilbudsavis."""
        if b % 2:
            items = [i.id for i in self.rema.items if not i.bought]
            if items:
                await self.call("list/move", dealer_id=self.planner.dealer_id, to="etilbud",
                                item_ids=[items[a % len(items)]] if b % 4 == 1 else items)  # fmt: skip
        else:
            rows = [r["clientId"] for r in self.site.rows[7]
                    if not r["ticked"] and r.get("businessPublicId") == self.planner.dealer_id]  # fmt: skip
            if rows:
                await self.call("list/move", dealer_id=self.planner.dealer_id, to="shop",
                                client_ids=[rows[a % len(rows)]] if b % 4 == 2 else rows)  # fmt: skip

    async def do_chain(self, a: int, b: int) -> None:
        """Buy an item in Lidl, or at home again."""
        home = b % 3 == 0
        # The panel only offers this on lines that are not sent.
        line = (
            self.line(
                a,
                lambda x: (
                    not x.get("skipped") and not x.get("sent") and bool(x.get("buy_at")) == home
                ),
            )
            if self.plan()
            else None
        )
        if line:
            await self.call("chains/move", plan_id=self.plan()["id"], line_id=line["id"],  # type: ignore[index]
                            dealer_id=None if home else self.away, price=None if home else 8.0,
                            heading=None if home else line["name"])  # fmt: skip

    async def do_chain_line(self, a: int, b: int) -> None:
        """On Lidl's list: tick off, another number, or delete."""
        line = self.line(a, lambda x: bool(x.get("buy_at"))) if self.plan() else None
        if line is None:
            return
        plan_id = self.plan()["id"]  # type: ignore[index]
        change = ({"bought": bool(a % 3)}, {"packages": 1 + a % 5}, {"delete": True})[b % 3]
        got = await self.call("chains/line", plan_id=plan_id, line_id=line["id"], **change)
        if got["success"] and b % 3 == 2:
            self.added.pop(line["id"], None)  # they deleted their own item
        if got["success"] and b % 3 and not line.get("added"):
            self.speak(self.good(line))
            if b % 3 == 2 and all(
                x["name"] != line["name"]
                for x in self.plan()["shopping"]  # type: ignore[index]
            ):
                self.deleted[plan_id, line["name"].lower()] |= self.users(self.good(line))

    async def do_switch(self, a: int, b: int) -> None:
        """On the lists: buy this in Lidl / at home, also when it has been sent."""
        items = [i for i in self.rema.items if not i.bought]
        if items:
            item = items[a % len(items)]
            await self.call(
                "list/switch",
                item={"item_id": item.id},
                dealer_id=self.away,
                price=7.0,
                heading=item.name,
            )

    async def do_empty(self, a: int, b: int) -> None:
        self.dirty |= set(self.rema.amounts())
        for plan in self.plans:  # sent, and now nowhere: the plan still says sent
            for x in plan["shopping"]:
                if x.get("sent"):
                    put = mp.list_entry(x)
                    self.dirty.add(str(put.get("product_id") or put["name"].strip().lower()))
        self.dirty_rows = True
        got = await self.call("list/empty", bought_only=bool(b % 2))
        if got["success"]:
            gone = {i for i, p in self.added.items()
                    if not any(x["id"] == i for plan in self.plans for x in plan["shopping"])}  # fmt: skip
            for line_id in gone:
                del self.added[line_id]

    async def do_undo(self, a: int, b: int) -> None:
        await self.call("list/undo")

    async def do_refill(self, a: int, b: int) -> None:
        if self.plan():
            await self.call("list/refill", plan_id=self.plan()["id"])  # type: ignore[index]

    async def do_bought(self, a: int, b: int) -> None:
        line = self.line(a, lambda x: not x.get("sent")) if self.plan() else None
        if line:
            await self.call(
                "plan/line", plan_id=self.plan()["id"], line_id=line["id"], bought=bool(b % 4)
            )  # type: ignore[index]

    async def do_tick(self, a: int, b: int) -> None:
        """Tick something in REMA's app or in eTilbudsavis."""
        if b % 2 and self.rema.items:
            item = self.rema.items[a % len(self.rema.items)]
            self.rema.tick(item)
            self.dirty.add(str(item.product_id or item.name.strip().lower()))
        elif self.site.rows[7]:
            self.site.rows[7][a % len(self.site.rows[7])]["ticked"] = True

    async def do_sync(self, a: int, b: int) -> None:
        if self.plan():
            await self.call("plan/sync", plan_id=self.plan()["id"])  # type: ignore[index]

    async def do_rematch(self, a: int, b: int) -> None:
        if self.plan():
            kind, more = (
                ("plan/rematch", {}),
                ("plan/refresh", {}),
                ("plan/refresh", {"unmatched": True}),
            )[b % 3]
            await self.call(kind, plan_id=self.plan()["id"], **more)  # type: ignore[index]

    async def do_recipe_again(self, a: int, b: int) -> None:
        if self.plan():
            day = self.day(a)
            if is_cooked(day) and not self.frozen:
                await self.call("recipe", plan_id=self.plan()["id"], date=day["date"])  # type: ignore[index]
                self.wrote(day["dish"])

    async def do_recipe_gone(self, a: int, b: int) -> None:
        if len(self.store.recipes) > 2:
            await self.call(
                "recipes/delete", recipe_id=self.store.recipes[a % len(self.store.recipes)]["id"]
            )

    async def do_rate(self, a: int, b: int) -> None:
        if self.plan():
            day = self.day(a)
            if day.get("dish"):
                await self.call("recipes/rate_day", plan_id=self.plan()["id"], date=day["date"],  # type: ignore[index]
                                action=("like", "dislike", "favorite")[b % 3])  # fmt: skip

    async def do_update(self, a: int, b: int) -> None:
        """The family changed its settings and has the plan updated."""
        plan = self.plan()
        if not plan or self.frozen:
            return
        # The days of the period as the settings have it now, without those of their own.
        first = date.fromisoformat(plan["start_date"])
        window = [first + timedelta(days=n) for n in range(self.store.settings["days"])]
        kinds = self.kinds(window, plan)
        away = [d["date"] for d in plan["days"] if d.get("type") == "egen"]
        away += [*(plan.get("skipped") or []), *(i for i, k in kinds.items() if k["kind"] == "rye")]
        dates = [d for d in window if d.isoformat() not in away]
        if not dates:
            return
        self.menu(dates, random.Random(a * 7 + b).sample(NAMES, len(dates)), None, kinds)
        old = plan["id"]
        got = await self.call("plan/update", plan_id=old)
        if got["success"]:
            await self.planner._task
            if self.planner.status["state"] == "error":
                raise Broken("NOPLAN", str(self.planner.status["message"]))
            new = self.plan()["id"]  # type: ignore[index]
            self.added = {k: (new if v == old else v) for k, v in self.added.items()}
            self.texts = {((new if k[0] == old else k[0]), k[1]): v for k, v in self.texts.items()}
            for (plan_id, dish), portions in list(self.written.items()):
                if plan_id == old:  # a skipped day can be taken back on the new plan
                    self.written[new, dish] |= portions
            self.packs.clear()
            self.skipped.clear()
            self.deleted.clear()
            self.wrote(*(d["dish"] for d in self.plan()["days"]))  # type: ignore[index]
            self.rye(kinds)

    # ------------------------------------------------------------ the rules

    def broken(self, code: str, detail: str) -> None:
        if code not in self.ignore:
            raise Broken(code, detail)

    def check(self) -> None:
        for plan in self.plans:
            self.check_days(plan)
            self.check_lines(plan)
        self.check_family()
        self.check_shops()

    def check_days(self, plan: dict[str, Any]) -> None:
        days = {d["date"]: d for d in plan["days"]}
        if len(days) != len(plan["days"]):
            self.broken("DAYS", "a date is there twice")
        if list(days) != sorted(days):
            self.broken("DAYS", "the days are not in order")
        eats = [d["uses_leftovers_from"] for d in plan["days"] if d.get("uses_leftovers_from")]
        for day in plan["days"]:
            if source := day.get("uses_leftovers_from"):
                food = days.get(source)
                if food is None or not is_cooked(food):
                    self.broken(
                        "LEFT_NOFOOD", f"{day['date']} eats {source}, where nothing is cooked"
                    )
                    continue
                if source >= day["date"]:
                    self.broken("LEFT_ORDER", f"{day['date']} eats {source}")
                if day["dish"] != pe.leftovers_dish(food["dish"]):
                    self.broken(
                        "LEFT_WRONG",
                        f"{day['date']} says {day['dish']!r}, {source} cooks {food['dish']!r}",
                    )
                if not food.get("makes_leftovers"):
                    self.broken(
                        "LEFT_SINGLE", f"{source} does not make leftovers for {day['date']}"
                    )
            if not is_cooked(day):
                continue
            if day.get("makes_leftovers") and day["date"] not in eats:
                self.broken(
                    "LEFT_NOBODY", f"{day['date']} {day['dish']} makes leftovers nobody eats"
                )
            wanted = DISHES.get(day["dish"])
            if wanted is None:
                self.broken("DISH", f"unknown dish {day['dish']!r}")
                continue
            have = {KEY_OF_NAME.get(i["name"].lower()): i["amount"] for i in day["ingredients"]}
            for key, amount in wanted[1].items():
                got = parse_amount(have.get(key) or "")
                # One dinner as written for each day that eats it; a day the family said
                # how many eat: for them, by the household as it is now.
                table = [
                    day,
                    *(d for d in plan["days"] if d.get("uses_leftovers_from") == day["date"]),
                ]
                percent = int(plan.get("portion_percent") or 100) / 100
                factor = min(
                    (
                        sum(
                            (self.eats + extra_eaters(d, self.store.settings)) * percent
                            if d.get("people")
                            else p
                            for d in table
                        )
                        / 4
                        for p in self.written[plan["id"], day["dish"]]
                    ),
                    key=lambda f, a=amount, g=got: abs(a * f - (g[0] if g else 0)),
                )
                if (
                    got is None
                    and plan.get("kind") == "freezer"
                    and key in ("spaghetti", "rice", "potatoes")
                ):
                    continue  # cooked fresh, the day it is eaten
                if got is None:
                    self.broken("RECIPE_LOST", f"{day['date']} {day['dish']} has no {key}: {have}")
                elif got[0] < amount * factor * 0.94 - 2:
                    self.broken(
                        "RECIPE_SMALL",
                        f"{day['date']} {day['dish']}: {key} {got[0]:g}, needs {amount * factor:g}",
                    )
                elif got[0] > amount * factor * 1.1 + 10:
                    self.broken(
                        "RECIPE_BIG",
                        f"{day['date']} {day['dish']}: {key} {got[0]:g}, needs {amount * factor:g}",
                    )

    @staticmethod
    def good(line: dict[str, Any]) -> str | None:
        return KEY_OF_PID.get((line.get("product") or {}).get("id")) or KEY_OF_NAME.get(
            line["name"].lower()
        )

    def stocked(self, plan: dict[str, Any]) -> dict[str, float]:
        """What the plan counts on from the pantry."""
        stock: dict[str, float] = defaultdict(float)
        for item in (plan.get("inventory_snapshot") or []) if plan.get("use_freezer") else []:
            stock[KEY_OF_NAME[item["name"].lower()]] += item["amount"]
        return stock

    def check_lines(self, plan: dict[str, Any]) -> None:
        ids = [x.get("id") for x in plan["shopping"]]
        if len(set(ids)) != len(ids) or None in ids:
            self.broken("IDS", "two lines have the same id")
        need: dict[str, dict[tuple[str, str], float]] = defaultdict(dict)
        stock = self.stocked(plan)
        for day in plan["days"]:
            for item in day["ingredients"] if is_cooked(day) else []:
                key = KEY_OF_NAME.get(item["name"].lower())
                amount = parse_amount(item["amount"])
                if key and amount and not self.has(key):
                    here = min(stock[key], amount[0])
                    stock[key] -= here
                    if amount[0] - here > 0.01:
                        need[key][day["date"], day["dish"]] = amount[0] - here
                elif not key and not any(
                    x["name"].lower() == item["name"].lower() for x in plan["shopping"]
                ):
                    self.broken("NOLINE", f"{day['dish']} uses {item['name']}, which is on no line")
        lines: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for line in plan["shopping"]:
            if line.get("must_have") or line.get("added") or (key := self.good(line)) is None:
                continue
            lines[key].append(line)
            if key not in need and not self.has(key):
                self.check_unused(plan, line, stock)
        for key, dinners in need.items():
            self.check_good(plan, key, dinners, lines.get(key, []))
        self.check_money(plan)

    def check_unused(
        self, plan: dict[str, Any], line: dict[str, Any], stock: dict[str, float]
    ) -> None:
        """A line for a thing no dinner needs: only what is bought already."""
        if any(line.get(k) for k in ("bought", "done", "cart")):
            return
        users = {d["dish"] for d in plan["days"] if is_cooked(d)} & USERS.get(
            self.good(line) or "", set()
        )
        if users and (line.get("packages_set") or line.get("skipped")):
            return  # it is all at home, but the family set a number for a dinner that has it
        put = mp.list_entry(line)
        if (
            line.get("sent")
            and str(put.get("product_id") or put["name"].strip().lower()) in self.dirty
        ):
            return  # ticked or changed on the shop's own list
        self.broken("NOUSER", f"{line['name']} is on the list, no dish uses it")

    @staticmethod
    def holds(line: dict[str, Any]) -> float:
        """What is bought with a line."""
        product = BY_ID.get((line.get("product") or {}).get("id") or 0)
        offer = (line.get("avis_item") or {}).get("underline")  # a shop with only its avis
        size = package_size(product.underline if product else offer)
        if size and not line.get("home_packages"):
            return float(size[1] * line["packages"])
        base = to_base(float(line.get("amount") or 0), line.get("unit"))
        many = line["packages"] if line.get("packages_set") else 1
        return base[1] * many if base else 0

    def check_good(
        self, plan: dict[str, Any], key: str, dinners: dict[tuple[str, str], float],
        mine: list[dict[str, Any]],
    ) -> None:  # fmt: skip
        """One thing: bought for every dinner that takes it, once, and not much more."""
        amount = sum(dinners.values())
        spoken = self.said.get((plan["id"], key), set())
        open_need = sum(a for (_d, dish), a in dinners.items() if dish not in spoken)
        unit = package_size(GOODS[key][3])[1]  # type: ignore[index]
        if not mine:
            if open_need > unit * 0.06:
                self.broken("NOLINE", f"{key} ({open_need:g}) is on no line")
            return
        gone = [x for x in mine if any(x.get(k) for k in ("sent", "bought", "done", "cart"))]
        set_ = [x for x in mine if x not in gone and (x.get("packages_set") or x.get("skipped"))]
        open_ = [x for x in mine if x not in gone and x not in set_]
        days = [str(x.get("buy_from")) for x in open_]
        if len(set(days)) != len(days):
            self.broken("TWOLINES", f"{key}: {[(x['name'], x['packages']) for x in open_]}")
        bought = sum(self.holds(x) for x in mine)
        if bought < open_need * 0.94 - 2:
            self.broken(
                "TOOLITTLE_SENT" if gone else "TOOLITTLE", f"{key}: {bought:g} of {open_need:g}"
            )
        # Before thursday there is only what is bought on the shopping day.
        early = sum(
            a for (d, dish), a in dinners.items() if d < THURSDAY.isoformat() and dish not in spoken
        )
        main = sum(self.holds(x) for x in mine if not x.get("buy_from"))
        if any(x.get("buy_from") for x in mine) and main < early * 0.94 - 2:
            self.broken("TOOLATE", f"{key}: {main:g} of {early:g} before thursday")
        # What is ticked off or bought can't be bought less of, and the family's numbers are theirs.
        fixed = sum(self.holds(x) for x in mine if x in set_ or x.get("packages_set") or x.get("skipped")
                    or any(x.get(k) for k in ("bought", "done", "cart")) or self.ticked(x))  # fmt: skip
        trips = 2 if any(x.get("buy_from") for x in mine) else 1
        if bought - fixed > 0 and bought > max(amount, fixed) + unit * 1.1 * trips:
            self.broken("TOOMUCH_SENT" if gone else "TOOMUCH", f"{key}: {bought:g} for {amount:g}")

    def ticked(self, line: dict[str, Any]) -> bool:
        """Has the family changed it on the shop's own list, or in eTilbudsavis?"""
        if not line.get("sent"):
            return False
        if ref := line.get("etilbud"):
            row = next((r for r in self.site.rows[7] if r["clientId"] == ref["id"]), None)
            return row is None or bool(row["ticked"])
        put = mp.list_entry(line)
        return str(put.get("product_id") or put["name"].strip().lower()) in self.dirty

    def check_money(self, plan: dict[str, Any]) -> None:
        total = round(sum(x.get("cost") or 0 for x in plan["shopping"] if not x.get("skipped")), 2)
        if abs(total - (plan.get("total") or 0)) > 0.01:
            self.broken("TOTAL", f"the plan says {plan.get('total')}, the lines are {total}")
        for x in plan["shopping"]:
            if x["packages"] > 20:
                self.broken("HUGE", f"{x['name']}: {x['packages']} packages")
            price = (
                x.get("chain_price") if x.get("buy_at") else (x.get("product") or {}).get("price")
            )
            if price and abs((x.get("cost") or 0) - price * x["packages"]) > 0.01:
                self.broken("COST", f"{x['name']}: {x.get('cost')} for {x['packages']} at {price}")

    def check_family(self) -> None:
        by_id = {x["id"]: (p, x) for p in self.plans for x in p["shopping"]}
        for line_id, count in list(self.packs.items()):
            if line_id not in by_id:
                del self.packs[line_id]
                continue
            line = by_id[line_id][1]
            if line.get("buy_at"):
                del self.packs[line_id]
            elif line["packages"] != count:
                self.broken(
                    "SET_PACKS", f"{line['name']}: the family set {count}, it is {line['packages']}"
                )
        for line_id in self.added:
            if line_id not in by_id:
                self.broken("SET_ADDED", f"an item the family added is gone ({line_id})")
        for line_id in list(self.skipped):
            if line_id not in by_id:
                self.skipped.discard(line_id)
            elif not by_id[line_id][1].get("skipped"):
                self.broken(
                    "SET_SKIPPED", f"{by_id[line_id][1]['name']}: left out by the family, and back"
                )
        for (plan_id, name), dishes in self.deleted.items():
            plan, key = self.store.get_plan(plan_id), KEY_OF_NAME.get(name)
            if plan is None or key is None:
                continue
            # Said about the dinners then: a day taken back since may need it.
            users = {d["dish"] for d in plan["days"] if is_cooked(d)} & USERS[key]
            if users <= dishes and any(
                x["name"].lower() == name and not x.get("sent") for x in plan["shopping"]
            ):
                self.broken("SET_DELETED", f"{name}: deleted by the family, and back on the list")
        for (plan_id, iso), text in self.texts.items():
            plan = self.store.get_plan(plan_id)
            if plan is None:
                continue
            day = next((d for d in plan["days"] if d["date"] == iso), None)
            if day is None or day["dish"] != text:
                self.broken(
                    "SET_TEXT", f"{iso}: written by the family, now {day and day['dish']!r}"
                )

    def check_shops(self) -> None:
        sent: dict[str, int] = defaultdict(int)
        rows = {r["clientId"]: r for r in self.site.rows[7]}
        held = set()
        for plan in self.plans:
            for line in plan["shopping"]:
                ref = line.get("etilbud")
                if ref and ref.get("on"):
                    held.add(ref["id"])
                    if ref["id"] not in rows and not self.dirty_rows:
                        self.broken(
                            "LOST", f"{line['name']} is said to be in eTilbudsavis, and isn't"
                        )
                    if line.get("sent") and ref["id"] not in rows:
                        pass
                elif (
                    line.get("sent")
                    and not line.get("buy_at")
                    and not line.get("done")
                    and not line.get("etilbud_left")  # the family's own now (etilbud.leave)
                ):
                    put = mp.list_entry(line)
                    sent[str(put.get("product_id") or put["name"].strip().lower())] += put["amount"]
        there = self.rema.amounts()
        for key in {*sent, *there} - self.dirty:
            if there.get(key, 0) < sent.get(key, 0):
                self.broken(
                    "LOST", f"{key}: sent {sent.get(key, 0)}, REMA's list has {there.get(key, 0)}"
                )
            elif there.get(key, 0) > sent.get(key, 0) and isinstance(self.rema, CartList):
                self.broken(
                    "CART_LEFT",
                    f"{key}: the basket has {there.get(key, 0)}, the plans sent {sent.get(key, 0)}",
                )
            elif there.get(key, 0) > sent.get(key, 0):
                self.broken(
                    "TWICE",
                    f"{key}: REMA's list has {there.get(key, 0)}, the plans sent {sent.get(key, 0)}",
                )
        if not self.dirty_rows:
            for client_id in {k for k, r in rows.items() if not r["ticked"]} - held:
                self.broken("TWICE", f"{rows[client_id]['name']} is in eTilbudsavis, from no line")


# what a family does, and how often
WEIGHTS = {
    "gen": 2, "swap": 10, "move": 6, "clear": 5, "skip": 5, "restore": 5, "text": 4, "leftovers": 8,
    "packs": 5, "product": 3, "delete": 4, "review": 6, "add": 4, "unadd": 2, "put": 5, "takeback": 3,
    "send": 6, "unsend": 2, "esend": 4, "emove": 5, "chain": 4, "chain_line": 3, "switch": 3, "empty": 2, "undo": 2,
    "refill": 2, "bought": 3, "tick": 2, "sync": 3, "rematch": 3, "recipe_again": 2, "recipe_gone": 2,
    "rate": 2, "update": 1, "guests": 2, "pantry": 1, "stock": 1, "fixed": 1, "people": 5, "back": 12,
}  # fmt: skip
# ... with a freezer plan: the week's things (leftovers, skipped days) are not for it.
FREEZER_WEIGHTS = {
    "freeze": 2, "portions": 14, "packs": 6, "product": 3, "delete": 5, "review": 6, "add": 4, "unadd": 2,
    "put": 4, "takeback": 3, "send": 2, "chain": 3, "chain_line": 2, "bought": 3, "sync": 3, "rematch": 3, "empty": 1,
    "undo": 1, "refill": 1, "guests": 1, "pantry": 1, "stock": 2, "back": 4,
}  # fmt: skip


def sequence(seed: int, length: int) -> list[tuple[str, int, int]]:
    """What one family does: a plan, then a number of things. Some have food at home,
    some have fixed days, and every sixth is at its freezer plan."""
    rng = random.Random(seed)
    weights = FREEZER_WEIGHTS if seed % 6 == 5 else WEIGHTS
    kinds, odds = list(weights), list(weights.values())

    def step(kind: str) -> tuple[str, int, int]:
        return kind, rng.randrange(1000), rng.randrange(1000)

    return [
        *(step("stock") for _ in range(3 if seed % 4 == 1 else 0)),
        *(step("fixed") for _ in range(seed % 3 == 1)),
        step("freeze" if seed % 6 == 5 else "gen"),
        *(step(rng.choices(kinds, odds)[0]) for _ in range(length)),
    ]


async def play(world: World, actions: list[tuple[str, int, int]]) -> tuple[Broken | None, int]:
    """Do the actions from a fresh start; the first rule broken, and at which step."""
    await world.reset()
    for n, action in enumerate(actions):
        try:
            await world.act(action)
            world.check()
        except Broken as err:
            return err, n
        except Exception as err:  # the code under test crashed
            return Broken("CRASH", f"{action}: {type(err).__name__}: {err}"), n
    return None, len(actions)


async def shrink(
    world: World, actions: list[tuple[str, int, int]], code: str
) -> tuple[list[tuple[str, int, int]], Broken]:
    """The shortest sequence (by taking steps out) that still breaks the same rule."""
    best = actions
    err, at = await play(world, best)
    assert err is not None
    best = best[: at + 1]
    changed = True
    while changed:
        changed = False
        for n in range(len(best) - 1, 0, -1):
            trial = best[:n] + best[n + 1 :]
            found, at = await play(world, trial)
            if found is not None and found.code == code:
                best, err, changed = trial[: at + 1], found, True
                break
    return best, err
