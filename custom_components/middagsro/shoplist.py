"""The shops' lists: what is on them, wherever it has been sent.

A plan has a basket: what its dishes need, to look through and change. From there
its items are put on the shops' lists (``async_list``; a line has ``listed`` then).
A shop's list is what is listed here, on the shop's own list (REMA's app, a
webshop's basket, or the list kept here) and in eTilbudsavis, from every plan and
the family itself. It is sent to the one or the other, moved between them
(``async_move``), or emptied, with a way back.

Planned items that are emptied stay in the plan, marked as left out, so nothing
puts them on again and they can be fetched back. Items bought stay as bought
(``done``), so the plan still knows what the week costs.
"""

from __future__ import annotations

import copy
from dataclasses import dataclass, field
from datetime import timedelta
import logging
import re
from typing import TYPE_CHECKING, Any

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.util import dt as dt_util

from .api import RemaError, ShoppingListItem
from .baskets import ShopMatcher, async_find, async_not_for_us, async_transfer
from .chains import _AT_CHAIN, REMA_ID, async_add_offer, async_cheaper, async_put_in_shop
from .const import DOMAIN
from .errors import _invalid
from .etilbud import NOTE_SEP, NOWHERE, came_from, etilbud_list, last_day, leave
from .matching import needs_review
from .mealplan import list_entry, on_a_list, waiting_dishes
from .messages import async_danish
from .needs import async_sync
from .safety import async_clear, bare_name, is_unsafe, stop_unsafe
from .store_client import REMA, store_name, store_of

if TYPE_CHECKING:
    from .coordinator import RemaConfigEntry
    from .mealplan import MealPlanner

_LOGGER = logging.getLogger(__name__)

# How long the panel tells what was let go after a day without an answer (needs.py).
GAVE_UP_SHOWN = timedelta(days=2)
_EMPTIED = f"{DOMAIN}_emptied"
# Something on the shop's list is from a plan this recent, or the family's own.
_PLAN_DAYS = 21


@dataclass
class _Emptied:
    """What was on the lists before they were emptied, to put it back."""

    plans: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    items: list[ShoppingListItem] = field(default_factory=list)
    shared: list[dict[str, Any]] = field(default_factory=list)
    # The plans' lines right after, to see what was changed since; and the new ids in
    # eTilbudsavis of what is back there.
    after: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    ids: dict[str, str] = field(default_factory=dict)


# ------------------------------------------------------------------ sending to a shop


def dealer_of(entry: RemaConfigEntry) -> str:
    """An entry's shop by its Tjek id, as a line's ``buy_at`` has it."""
    store = store_of(entry.data)
    return REMA_ID if store == REMA else store


def takes_items(entry: RemaConfigEntry) -> bool:
    """Can products be sent to this shop: REMA's app, or a webshop with a login."""
    return (
        store_of(entry.data) == REMA
        or getattr(getattr(entry.runtime_data, "client", None), "cart", None) is not None
    )


def _other_shop(hass: HomeAssistant, entry: RemaConfigEntry, dealer_id: str) -> RemaConfigEntry:
    """Another shop that is set up in Middagsro too, and takes products."""
    for other in hass.config_entries.async_loaded_entries(DOMAIN):
        if (
            other.entry_id != entry.entry_id
            and dealer_of(other) == dealer_id
            and takes_items(other)
        ):
            return other
    raise ValueError("Log ind på butikken i Middagsro, før der kan sendes til den.")


def _wanted(line: dict[str, Any]) -> dict[str, Any]:
    """Another shop's item as something to look for there: by its heading, then its name."""
    heading = re.sub(r"\s*\([^)]*\)\s*$", "", str(line.get("chain_heading") or line["name"]))
    return {
        "id": line["id"],
        "name": heading,
        "search": heading,
        "packages": int(line.get("packages") or 1),
        "product": {"name": line["name"]},
    }


async def async_to_shop(
    hass: HomeAssistant, entry: RemaConfigEntry, plan_id: str, dealer_id: str, line_ids: list[str]
) -> dict[str, Any]:
    """Put a plan's items for another shop in that shop's app or basket (never orders)."""
    planner = entry.runtime_data.planner
    target = _other_shop(hass, entry, dealer_id)
    async with planner._send_lock:
        plan = planner.store.get_plan(plan_id)
        if plan is None:
            raise _invalid("plan_not_found")
        lines = [
            line
            for line in plan["shopping"]
            if line.get("id") in line_ids
            and line.get("buy_at") == dealer_id
            and not any(line.get(key) for key in ("bought", "skipped", "cart"))
        ]
        lines = await async_clear(planner, lines, plan=plan)
        matcher = ShopMatcher(planner, target.runtime_data.client)
        products: dict[str, int] = {}
        refused: dict[str, str] = {}
        for line in lines:
            if line.get("chain_product_id"):
                products[line["id"]] = int(line["chain_product_id"])
            elif found := await async_find(matcher, _wanted(line)):
                if why := await async_not_for_us(planner, line, found, target):
                    refused[line["id"]] = f"{line['name']} ({found['product']['name']}: {why})"
                else:
                    products[line["id"]] = int(found["product"]["id"])
        known = [line for line in lines if line["id"] in products]
        sent = known
        if store_of(target.data) == REMA:
            sent = lines  # REMA's list takes a name too
            await target.runtime_data.shopping_list.async_add_items(
                [
                    {
                        **(
                            {"product_id": products[line["id"]]}
                            if line["id"] in products
                            else {"name": _by_name(planner, line, refused)}
                        ),
                        "amount": int(line.get("packages") or 1),
                    }
                    for line in lines
                ]
            )
        elif known:
            result = await async_transfer(
                hass,
                entry,
                target.entry_id,
                [
                    {
                        "product_id": products[line["id"]],
                        "packages": int(line.get("packages") or 1),
                    }
                    for line in known
                ],
                judged=True,
            )
            lost = set(result["failed"])
            sent = [line for line in known if products[line["id"]] not in lost]
        stamp = dt_util.now().isoformat()
        for line in sent:
            line["cart"] = stamp
            if line["id"] in products:
                line["chain_product_id"] = products[line["id"]]
        await planner.store.async_save()
        planner._notify()
    return {
        "store": store_name(store_of(target.data)),
        "sent": len(sent),
        "missing": [
            refused.get(line["id"]) or str(line["name"]) for line in lines if line not in sent
        ],
    }


def _by_name(planner: MealPlanner, line: dict[str, Any], refused: dict[str, str]) -> str:
    """A line written on a list by its name: the other shop's product that was refused is
    not named, and the word the family can't do without is kept ("Pesto (glutenfri)")."""
    if line["id"] in refused:
        return bare_name(line, planner.store.settings)
    return str(line.get("chain_heading") or line["name"])


# ------------------------------------------------------------------ from the plan's basket


def recent_plans(planner: MealPlanner) -> list[dict[str, Any]]:
    """The plans whose items may still be on a list, the newest made first."""
    since = (dt_util.now().date() - timedelta(days=_PLAN_DAYS)).isoformat()
    return [p for p in planner.store.plans if str(p.get("start_date") or "") >= since]


def is_replaced(planner: MealPlanner, plan: dict[str, Any]) -> bool:
    """Has another plan been made for the same days since?"""
    newest = next(
        (p for p in planner.store.plans if p.get("start_date") == plan.get("start_date")), plan
    )
    return newest is not plan


def _counts(plan: dict[str, Any], line: dict[str, Any]) -> bool:
    """Is a line on a list, and still wanted? What a plan that is over left behind from
    before the lists were kept for every plan (no ``listed``) is not."""
    if line.get("done") or line.get("cleared") or not on_a_list(line):
        return False
    here = line.get("listed") or (line.get("etilbud") or {}).get("on")
    return bool(here) or last_day(plan) >= dt_util.now().date().isoformat()


def lists(planner: MealPlanner) -> dict[str, Any]:
    """What the panel needs of the plans: the weeks to look at, and the lines on the lists."""
    today = dt_util.now().date().isoformat()
    weeks, lines = [], []
    for plan in recent_plans(planner):
        replaced = is_replaced(planner, plan)
        about = {
            "plan_id": plan["id"],
            "start": plan.get("start_date"),
            "end": last_day(plan),
            "replaced": replaced,
        }
        if not replaced and about["end"] >= today:
            waiting = [x for x in plan["shopping"] if not x.get("skipped") and not on_a_list(x)]
            weeks.append({**about, "week": plan.get("week"), "waiting": len(waiting)})
        for line in plan.get("shopping") or []:
            if not _counts(plan, line) or (line.get("sent") and not line.get("etilbud")):
                continue
            lines.append({k: v for k, v in line.items() if k != "alternatives"} | {"came": about})
    return {
        "weeks": sorted(weeks, key=lambda w: str(w["start"])),
        "lines": lines,
        **_waiting_for_shop(planner),
    }


def _waiting_for_shop(planner: MealPlanner) -> dict[str, Any]:
    """What the family must know of the shop's list: what is still on it until the shop
    answers (``unlisting``: left the plan), and what was let go after a day (needs.py)."""
    since = (dt_util.now() - GAVE_UP_SHOWN).isoformat()
    plans = list(recent_plans(planner))
    unlisting = [
        {"name": line["name"], "plan_id": plan["id"]}
        for plan in plans
        for line in plan.get("unlisting") or []
    ]
    gave_up = [
        name
        for plan in plans
        if str((plan.get("list_gave_up") or {}).get("at") or "") >= since
        for name in plan["list_gave_up"].get("names") or []
    ]
    return {"unlisting": unlisting, "gave_up": list(dict.fromkeys(gave_up))}


async def async_list(
    entry: RemaConfigEntry, plan_id: str, picks: list[dict[str, Any]]
) -> dict[str, Any]:
    """Put items from a plan's basket on the shops' lists.

    A pick is {line_id, dealer_id} and, for another shop, what is bought there:
    {price, heading, offer_id, packages}. Nothing is sent to an app yet.
    """
    from .planedit import update_total  # noqa: PLC0415

    planner = entry.runtime_data.planner
    async with planner._send_lock:
        plan = planner.store.get_plan(plan_id)
        if plan is None:
            raise _invalid("plan_not_found")
        if waiting := waiting_dishes(plan):
            raise _invalid("new_dishes_waiting", dishes=", ".join(waiting))
        wanted = {pick["line_id"]: pick for pick in picks}
        chosen = [x for x in plan["shopping"] if x.get("id") in wanted and not on_a_list(x)]
        stop_unsafe(chosen)
        unsure = [line for line in chosen if needs_review(line)]
        mode = planner.store.settings["uncertain_items"]
        if unsure and len(chosen) > 1 and mode == "review":
            count = f"{len(unsure)} vare" if len(unsure) == 1 else f"{len(unsure)} varer"
            raise _invalid("review_needed", count=count)
        if len(chosen) > 1 and mode == "skip":
            chosen = [line for line in chosen if line not in unsure]
        if not chosen:
            raise _invalid("line_not_found")
        stamp = dt_util.now().isoformat()
        before = copy.deepcopy(chosen)
        for line in chosen:
            pick = wanted[line["id"]]
            line.pop("skipped", None)
            dealer_id = pick.get("dealer_id")
            if dealer_id and dealer_id != planner.dealer_id:
                await async_put_in_shop(
                    planner,
                    line,
                    dealer_id,
                    pick.get("price"),
                    pick.get("heading"),
                    pick.get("offer_id"),
                    pick.get("packages"),
                )
            line["listed"] = stamp
        # What is bought in the other shop is another product: looked at as that too.
        planner.store.mark(plan)
        if any(is_unsafe(line) for line in chosen):
            for line in chosen:
                line.pop("listed", None)
            await planner.store.async_save()
            planner._notify()
            stop_unsafe(chosen)
        plan["last_listed"] = {"at": stamp, "lines": before}
        update_total(plan)
        await planner.store.async_save()
        planner._notify()
    return {"count": len(chosen)}


async def async_unlist_last(entry: RemaConfigEntry, plan_id: str) -> int:
    """Take what was put on the lists last back to the plan's basket. Returns how many.

    What has been sent to an app or is bought since stays where it is.
    """

    planner = entry.runtime_data.planner
    plan = planner.store.get_plan(plan_id)
    if plan is None:
        raise _invalid("plan_not_found")
    before = {line["id"]: line for line in (plan.get("last_listed") or {}).get("lines") or []}
    count = 0
    for line in plan["shopping"]:
        there = any(line.get(key) for key in ("sent", "bought", "done", "cart", "cleared"))
        if line.get("id") in before and not there and not (line.get("etilbud") or {}).get("on"):
            # In the basket again, as it was there; what was changed since stays.
            then = before[line["id"]]
            if line.get("home_packages"):
                line["packages"] = line["home_packages"]
            for key in ("listed", "skipped", "home_packages", *_AT_CHAIN):
                line.pop(key, None)
                if key in then:
                    line[key] = then[key]
            price = (line.get("product") or line.get("avis_item") or {}).get("price")
            if price is not None and not line.get("buy_at"):
                line["cost"] = round(float(price) * int(line.get("packages") or 1), 2)
            count += 1
    if not count:
        raise ValueError("Varerne er sendt videre eller købt. Ret dem under Lister.")
    plan.pop("last_listed", None)
    await async_sync(planner, plan)
    await planner.store.async_save()
    planner._notify()
    return count


# ------------------------------------------------------------------ every item on the lists


def list_lines(hass: HomeAssistant, entry: RemaConfigEntry) -> list[dict[str, Any]]:
    """Everything on the lists that isn't bought, as lines to compare prices with.

    Each has the panel's key for it as its id, what it is in the family's own shop
    and that shop's price. ``elsewhere``: it is on another shop's list already.
    """
    data = entry.runtime_data
    planner = data.planner
    main = planner.dealer_id
    rows: list[dict[str, Any]] = []

    def add(key: str, line: dict[str, Any], packages: int, elsewhere: bool) -> None:
        here = {k: v for k, v in line.items() if k not in ("buy_at", "sent", "etilbud", "skipped")}
        price = (line.get("product") or {}).get("price")
        cost = round(price * packages, 2) if price else line.get("cost")
        rows.append({**here, "id": key, "packages": packages, "cost": cost, "elsewhere": elsewhere})

    def own(key: str, name: str, packages: int, cost: float | None, **more: Any) -> None:
        line = {"name": name, "search": name.lower(), "amount": packages, "unit": "pk", **more}
        add(key, {**line, "added": True, "cost": cost}, packages, more.get("shop") != main)

    came: dict[str, dict[str, Any]] = {}
    for plan in recent_plans(planner):
        for line in plan.get("shopping") or []:
            if ref := line.get("etilbud"):
                came[ref["id"]] = line
            if not _counts(plan, line) or line.get("skipped") or line.get("bought"):
                continue
            if line.get("buy_at"):
                count = int(line.get("home_packages") or line.get("packages") or 1)
                add(f"c{line['id']}", line, count, True)
            elif not line.get("sent"):
                add(f"l{line['id']}", line, int(line.get("packages") or 1), False)
    shopping = data.shopping_list.data
    found = _sent_lines(planner, shopping.items) if shopping else {}
    for item in shopping.items if shopping else []:
        if item.bought:
            continue
        key = f"a{item.id}"
        if item.id in found:
            add(key, found[item.id][1], item.amount, False)
            continue
        price = item.total_price / item.amount if item.total_price and item.amount else None
        product = {"id": item.product_id, "name": item.name, "underline": item.underline}
        own(
            key,
            item.name,
            item.amount,
            item.total_price,
            shop=main,
            product={**product, "price": price} if item.product_id else None,
        )
    shared = etilbud_list(hass)
    for shown in shared.items if shared.ready else []:
        line = came.get(shown["client_id"])
        if shown["ticked"] or (line and line.get("buy_at")):
            continue
        key = f"e{shown['client_id']}"
        if line is not None:
            add(key, line, shown["count"], False)
        else:
            price = shown["price"]
            cost = round(price * shown["count"], 2) if price else None
            name = shown["name"].split(NOTE_SEP)[0]
            own(key, name, shown["count"], cost, shop=shown["shop"])
    return rows


async def async_cheaper_on_lists(hass: HomeAssistant, entry: RemaConfigEntry) -> dict[str, Any]:
    """Which items on the family's own shop's list are cheaper in another shop now."""
    rows = [line for line in list_lines(hass, entry) if not line["elsewhere"]]
    return await async_cheaper(entry.runtime_data.planner, rows, dt_util.now().date())


async def async_buy_in(
    hass: HomeAssistant,
    entry: RemaConfigEntry,
    item: dict[str, Any],
    dealer_id: str | None,
    offer: dict[str, Any],
) -> None:
    """Buy an item on a list in another shop: off the one list, and on the other's.

    ``item``: {plan_id, line_id}, {item_id} (the shop's own list) or {client_id}
    (eTilbudsavis). It is on the new shop's list here, to be sent from there.
    """
    from .planedit import async_add_text  # noqa: PLC0415

    data = entry.runtime_data
    planner = data.planner
    shared = etilbud_list(hass)
    home = not dealer_id or dealer_id == planner.dealer_id
    plan: dict[str, Any] | None = None
    line: dict[str, Any] | None = None
    more: list[tuple[dict[str, Any], dict[str, Any]]] = []  # that are on the same item
    name, count = "", 1
    if item.get("line_id"):
        plan = planner.store.get_plan(str(item.get("plan_id")))
        line = next(
            (x for x in (plan or {}).get("shopping") or [] if x["id"] == item["line_id"]), None
        )
    elif item.get("client_id"):
        shown = next((i for i in shared.items if i["client_id"] == item["client_id"]), None)
        if shown is not None:
            name, count = shown["name"].split(NOTE_SEP)[0], shown["count"]
            plan, line = next(
                (
                    (plan, line)
                    for _planner, plan, line in shared._lines()
                    if line["etilbud"]["id"] == item["client_id"]
                ),
                (None, None),
            )
    elif data.shopping_list.data is not None:
        items = data.shopping_list.data.items
        here = next((i for i in items if i.id == item.get("item_id")), None)
        if here is not None:
            name = here.name.capitalize() if here.name.isupper() else here.name
            count = here.amount
            if found := _lines_of(planner, items).get(here.id):
                (plan, line), *more = found
                count = max(1, here.amount - sum(int(x.get("packages") or 1) for _p, x in more))
    if line is None and not name:
        raise _invalid("line_not_found")
    ref = (line or {}).get("etilbud") or {}
    if line is not None and plan is not None:
        if count > 1 and not item.get("line_id"):
            line["packages"] = count
        for its_plan, one in [(plan, line), *more]:
            leave(one, NOWHERE)  # to be sent from the new shop's list
            one.pop("sent", None)
            await async_put_in_shop(
                planner,
                one,
                None if home else dealer_id,
                offer.get("price"),
                offer.get("heading"),
                offer.get("offer_id"),
                None if more else offer.get("packages"),
            )
            await async_sync(planner, its_plan)
        await planner.store.async_save()
    else:
        latest = planner.store.latest_plan
        if latest is None:
            await shared.async_put(name, dealer_id, planner=planner)
        elif home:
            await async_add_text(planner, latest["id"], name, count, listed=True)
        else:
            heading = offer.get("heading") or name
            entry_of = {**offer, "id": offer.get("offer_id"), "heading": heading}
            await async_add_offer(planner, latest["id"], {**entry_of, "dealer_id": dealer_id})
            added = latest["shopping"][-1]
            added["packages"] = count
            added["cost"] = round((added.get("chain_price") or 0) * count, 2)
            await planner.store.async_save()
    # Only now off the list it was on: nothing is lost if that list can't be reached.
    client_id = item.get("client_id") or ref.get("id")
    if client_id and shared.ready:
        await shared.async_take([client_id])
    elif item.get("item_id"):
        await data.shopping_list.async_remove_items([item["item_id"]])
    planner._notify()


# ------------------------------------------------------------------ from one list to another


def _sent_lines(
    planner: MealPlanner, items: list[ShoppingListItem]
) -> dict[int, tuple[dict[str, Any], dict[str, Any]]]:
    """The plan and line each item on the shop's list came from, the newest plan first."""
    return {key: found[0] for key, found in _lines_of(planner, items).items()}


def _same(item: ShoppingListItem, put: dict[str, Any]) -> bool:
    """Is an item on the shop's list the one a line puts there (list_entry)?"""
    if put.get("product_id"):
        return bool(item.product_id == put["product_id"])
    name = str(put.get("name") or "").strip().casefold()
    return not item.product_id and item.name.strip().casefold() == name


def _lines_of(
    planner: MealPlanner, items: list[ShoppingListItem]
) -> dict[int, list[tuple[dict[str, Any], dict[str, Any]]]]:
    """Every plan and line an item on the shop's list came from: two weeks' milk, or what
    was sent first and the rest of it later, is one item there."""
    plans = sorted(recent_plans(planner), key=lambda p: str(p["start_date"]), reverse=True)
    found: dict[int, list[tuple[dict[str, Any], dict[str, Any]]]] = {}
    room = {item.id: item.amount for item in items}
    for plan in plans:
        for line in plan.get("shopping") or []:
            if not line.get("sent") or line.get("buy_at") or line.get("etilbud"):
                continue
            put = list_entry(line)
            same = [item for item in items if _same(item, put)]
            if same:  # there twice: each line is the one that has room for it
                item = next((i for i in same if room[i.id] > 0), same[0])
                room[item.id] -= int(put.get("amount") or 1)
                found.setdefault(item.id, []).append((plan, line))
    return found


def list_origins(planner: MealPlanner, items: list[ShoppingListItem]) -> dict[int, dict[str, Any]]:
    """What the panel shows of where the items on the shop's list came from. ``waits``:
    the shop didn't answer about it yet; ``leaving``: its line left the plan, and it is
    taken off when the shop answers (needs.py)."""
    found = {
        key: {
            **came_from(plan, line),
            "replaced": is_replaced(planner, plan),
            **{k: line[k] for k in ("has", "may") if line.get(k)},
            # What the plan counted it at, and from which day (an offer that starts later):
            # the list shows the plan's price until then, so the two pages agree.
            "cost": line.get("cost"),
            "packages": line.get("packages"),
            "price_day": line.get("buy_from") or plan.get("start_date"),
            **({"waits": True} if waits(line) else {}),
        }
        for key, (plan, line) in _sent_lines(planner, items).items()
    }
    for plan in recent_plans(planner):
        for line in plan.get("unlisting") or []:
            put = list_entry(line)
            if item := next((i for i in items if _same(i, put)), None):
                found[item.id] = {**(found.get(item.id) or came_from(plan, line)), "leaving": True}
    return found


def waits(line: dict[str, Any]) -> bool:
    """Is a line waiting for the shop to answer (stuck, taking, put_again, sending)?"""
    return any(
        line.get(key) not in (None, False) for key in ("stuck", "taking", "put_again", "sending")
    )


async def async_move(
    hass: HomeAssistant,
    entry: RemaConfigEntry,
    dealer_id: str,
    *,
    shared: bool,
    client_ids: list[str],
    item_ids: list[int],
    line_ids: list[str],
) -> dict[str, Any]:
    """Move a shop's items between its own list and the one in eTilbudsavis.

    ``shared``: to eTilbudsavis (items on the shop's list, or lines in another shop's
    basket), else from it. An item leaves the one list only once it is on the other.
    """
    own = dealer_id == entry.runtime_data.planner.dealer_id
    target = entry if own else _other_shop(hass, entry, dealer_id)
    async with entry.runtime_data.planner._send_lock:
        if shared:
            result = await _async_to_shared(hass, entry, target, dealer_id, item_ids, line_ids)
        else:
            result = await _async_from_shared(hass, entry, target, client_ids)
    entry.runtime_data.planner._notify()
    return result


def came_ids(items: list[dict[str, Any]]) -> set[str]:
    """The client ids of items read from the list in eTilbudsavis."""
    return {str(item["client_id"]) for item in items}


async def _async_from_shared(
    hass: HomeAssistant, entry: RemaConfigEntry, target: RemaConfigEntry, client_ids: list[str]
) -> dict[str, Any]:
    data = target.runtime_data
    planner = entry.runtime_data.planner
    shared = etilbud_list(hass)
    items = await shared.async_items(client_ids)
    came = {line["etilbud"]["id"]: line for _planner, _plan, line in shared._lines()}
    cart = getattr(data.client, "cart", None) is not None
    matcher = ShopMatcher(planner, data.client) if data.client.has_prices else None
    moves: list[tuple[str, dict[str, Any], dict[str, Any] | None]] = []
    missing: list[str] = []
    # Noted before the first write (how many the shop's list should have then), so a new
    # try after a lost answer, or one whose last step failed, doesn't put them on twice.
    returning: dict[str, Any] = shared.data.setdefault("returning", {})
    there: list[str] = []
    if moved := [c for c in client_ids if c in returning and c not in came_ids(items)]:
        # On the shop's list, and off this one, the last time: only the answer was lost.
        await shared.async_moved(moved)
        for client_id in moved:
            returning.pop(client_id, None)
        await shared.async_save()
    known = None
    if any(item["client_id"] in returning for item in items):
        known = await data.client.async_get_primary_list()
    for item in items:
        line = came.get(item["client_id"])
        shop = (line.get("buy_at") or planner.dealer_id) if line is not None else item["shop"]
        if shop != (planner.dealer_id if target is entry else dealer_of(target)):
            continue  # another shop's (a phone that wasn't up to date): it stays here
        name = item["name"].split(NOTE_SEP)[0]
        put: dict[str, Any] = {"amount": item["count"], "transfer_id": f"move:{item['client_id']}"}
        product = None
        if line is not None and not line.get("buy_at") and target is entry:
            put = {**list_entry(line), **put}
        else:
            product = (
                line.get("chain_product_id")
                if line is not None
                else shared.product_of(item["client_id"], dealer_of(target))
            )
            if not product and matcher is not None:
                wanted = _wanted(line or {"id": item["client_id"], "name": name})
                found = await async_find(matcher, {**wanted, "packages": item["count"]})
                # The family's own words: only a product that surely is it.
                if (
                    found
                    and (line is not None or found["confidence"] == "high")
                    and not await async_not_for_us(planner, line or {"name": name}, found, target)
                ):
                    product = found["product"]["id"]
            put |= {"product_id": int(product)} if product else {"name": name}
        if cart and not put.get("product_id"):
            missing.append(name)
            continue
        note = returning.get(item["client_id"])
        if note is not None and known is not None and known.held(put) >= int(note):
            there.append(item["client_id"])  # it got there the last time
            continue
        moves.append((item["client_id"], put, line))
    ids = {id(put): client_id for client_id, put, _line in moves}

    async def noted(puts: list[dict[str, Any]]) -> None:
        for put in puts:
            returning[ids[id(put)]] = put["want"]
        await shared.async_save()

    try:
        if moves:
            await data.shopping_list.async_add_items(
                [put for _client_id, put, _line in moves],
                lambda put: there.append(ids[id(put)]),
                noted,
            )
    finally:
        stamp = dt_util.now().isoformat()
        for client_id, put, line in moves:
            if client_id in there and line is not None and line.get("buy_at"):
                line["cart"] = stamp
                if put.get("product_id"):
                    line["chain_product_id"] = put["product_id"]
        await shared.async_take(there)
        for client_id in there:
            returning.pop(client_id, None)
        await shared.async_save()
    return {"moved": len(there), "missing": missing}


async def _async_to_shared(
    hass: HomeAssistant,
    entry: RemaConfigEntry,
    target: RemaConfigEntry,
    dealer_id: str,
    item_ids: list[int],
    line_ids: list[str],
) -> dict[str, Any]:
    data = target.runtime_data
    planner = entry.runtime_data.planner
    await data.shopping_list.async_refresh()
    here = data.shopping_list.data.items if data.shopping_list.data else []
    rows: list[tuple[dict[str, Any] | None, dict[str, Any]]] = []
    takes: list[dict[str, Any]] = []
    keys: list[str] = []  # each row as the shop has it: the same in a new try
    if target is entry:
        items = [item for item in here if item.id in item_ids and not item.bought]
        came = _lines_of(planner, here)
        for item in items:
            if lines := came.get(item.id):
                # Each line is followed there by itself.
                rest = item.amount - sum(int(x.get("packages") or 1) for _p, x in lines)
                for n, (its_plan, one) in enumerate(lines):
                    rows.append((its_plan, one))
                    count = int(one.get("packages") or 1) + (rest if n == 0 else 0)
                    takes.append({"id": item.id, "amount": max(1, count)})
                    keys.append(f"{dealer_id}:{item.id}:{n}")
            else:
                name = item.name.capitalize() if item.name.isupper() else item.name
                line = {
                    "name": name,
                    "product_id": item.product_id,
                    "product": {
                        "underline": item.underline,
                        "price": item.price,
                        "is_on_discount": item.is_on_discount,
                    },
                }
                rows.append((None, line))
                takes.append({"id": item.id, "amount": item.amount})
                keys.append(f"{dealer_id}:{item.id}:0")
    else:
        for plan in planner.store.plans:
            for line in plan.get("shopping") or []:
                if (
                    line.get("id") in line_ids
                    and line.get("cart")
                    and line.get("buy_at") == dealer_id
                ):
                    rows.append((plan, line))
                    takes.append(
                        {
                            "product_id": line.get("chain_product_id"),
                            "name": line.get("chain_heading") or line["name"],
                            "amount": int(line.get("packages") or 1),
                        }
                    )
                    keys.append(f"{dealer_id}:line:{line['id']}")
    if not rows:
        raise HomeAssistantError("Varerne er ikke længere på listen.")
    shared = etilbud_list(hass)
    there = await shared.async_bring(planner, dealer_id, rows, [t["amount"] for t in takes], keys)
    if target is entry:
        # An item two lines share goes when both are there.
        waits = {take["id"] for n, take in enumerate(takes) if n not in there}
        moved = {takes[n]["id"] for n in there}
        await data.shopping_list.async_remove_items(sorted(moved - waits))
        for item in (i for i in here if i.id in moved & waits):
            left = item.amount - sum(takes[n]["amount"] for n in there if takes[n]["id"] == item.id)
            await data.shopping_list.async_change_item(item.id, amount=max(1, left))
    else:
        # Out of the basket. Noted first, so a new try after a lost answer doesn't take
        # them out twice (coordinator.py).
        picked = [(rows[n][1], takes[n]) for n in there]
        for line, take in picked:
            if line.get("taking") is not None:
                take["until"] = line["taking"]

        async def noted(_items: list[dict[str, Any]]) -> None:
            for line, take in picked:
                line["taking"] = take.get("until")
            await planner.store.async_save()

        try:
            await data.shopping_list.async_take_items([take for _line, take in picked], noted)
        finally:
            for line, take in picked:
                if take.get("state"):
                    line.pop("cart", None)
                    line.pop("taking", None)
            await planner.store.async_save()
    await shared.async_brought(keys[n] for n in there)
    if len(there) < len(rows):
        # The rest is where it was; a new try finds what got there (keys).
        raise HomeAssistantError("Ikke alle varer kom over i eTilbudsavis. Prøv igen for resten")
    return {"moved": len(there), "missing": []}


# ------------------------------------------------------------------ emptying


def _leaves(line: dict[str, Any], bought_only: bool, stamp: str) -> bool:
    """Take a line off the list. True when it leaves the plan too (the family's own item)."""
    gone = line.get("done") or line.get("cleared") or not on_a_list(line)
    if gone or (line.get("sent") and not line.get("buy_at")):
        return False
    if line.get("bought"):
        line["done"] = True
        line.pop("etilbud", None)
        if not line.get("buy_at"):
            line["sent"] = stamp
        return False
    if bought_only:
        return False
    if (line.get("added") or line.get("chain_only")) and not line.get("pantry"):
        return True
    line["cleared"] = "skipped" if line.get("skipped") else "list"
    line["skipped"] = True
    line.pop("etilbud", None)
    return False


async def async_empty(
    hass: HomeAssistant,
    entry: RemaConfigEntry,
    *,
    bought_only: bool,
    shop: str | None = None,
    only: dict[str, list[Any]] | None = None,
) -> dict[str, Any]:
    """Take what is bought, or everything, off the lists: all shops, or one.

    ``only``: just these {client_ids, item_ids, line_ids}. Also where it was sent:
    REMA's app (or the shop's own list) and eTilbudsavis. Another webshop's basket is
    left alone, and so is what is still in a plan's basket. A list that can't be
    reached doesn't stop the others; what went wrong is in ``errors``.
    """
    from .planedit import update_total  # noqa: PLC0415

    data = entry.runtime_data
    planner = data.planner
    plans = recent_plans(planner)
    before = _Emptied(plans={plan["id"]: copy.deepcopy(plan["shopping"]) for plan in plans})
    errors: list[str] = []
    own = shop is None or shop == planner.dealer_id
    shared = etilbud_list(hass)
    client_ids = None if only is None else set(only.get("client_ids") or [])
    if shared.ready and (client_ids is None or client_ids):
        try:
            await shared.async_empty(bought_only, shop, client_ids, before.shared)
        except HomeAssistantError as err:
            errors.append(await async_danish(hass, err))
    if own and data.shopping_list.data is not None:
        items = [
            i
            for i in data.shopping_list.data.items
            if (i.bought or not bought_only)
            and (only is None or i.id in (only.get("item_ids") or []))
        ]
        if items:
            try:
                if only is None:
                    await data.shopping_list.async_clear(bought_only)
                else:
                    await data.shopping_list.async_remove_items([i.id for i in items])
                before.items = items
            except (RemaError, HomeAssistantError) as err:
                errors.append(await async_danish(hass, err))
    changed = 0
    stamp = dt_util.now().isoformat()
    for plan in plans:
        kept, so_far = [], changed
        for line in plan["shopping"]:
            mine = shop is None or (line.get("buy_at") or planner.dealer_id) == shop
            mine = mine and (only is None or line.get("id") in (only.get("line_ids") or []))
            was = (bool(line.get("done")), line.get("cleared"))
            if mine and _leaves(line, bought_only, stamp):
                changed += 1
                continue
            changed += was != (bool(line.get("done")), line.get("cleared"))
            kept.append(line)
        plan["shopping"] = kept
        if changed != so_far:
            await async_sync(planner, plan)  # what is left out, is so for these dinners
        update_total(plan)
    if plans:
        await planner.store.async_save()
        planner._notify()
    removed = changed + len(before.items) + len(before.shared)
    if errors and not removed:
        raise HomeAssistantError(errors[0])
    if removed:  # the other phone emptied it already: its undo stays
        before.after = {plan["id"]: copy.deepcopy(plan["shopping"]) for plan in plans}
        hass.data.setdefault(_EMPTIED, {})[entry.entry_id] = before
    return {"removed": removed, "errors": errors}


def _as_before(
    before: list[dict[str, Any]], after: list[dict[str, Any]], now: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """The lines as before the emptying, with what was changed since (the other phone)."""
    emptied = {line["id"]: line for line in after}
    current = {line["id"]: line for line in now}
    lines = []
    for line in before:
        then, today = emptied.get(line["id"]), current.get(line["id"])
        if then is not None and today is None:
            continue  # taken away since, on purpose
        if then is not None and today is not None:
            for key in {*then, *today}:
                if then.get(key) != today.get(key):
                    if key in today:
                        line[key] = today[key]
                    else:
                        line.pop(key, None)
            if then.get("cleared") and today.get("skipped") and not today.get("cleared"):
                line["skipped"] = True  # emptied, and then left out by the family itself
        lines.append(line)
    old = {line["id"] for line in before}
    return [*lines, *(line for line in now if line["id"] not in old)]


async def async_undo_empty(hass: HomeAssistant, entry: RemaConfigEntry) -> None:
    """Put everything back that was just taken off, where it was."""

    before: _Emptied | None = hass.data.get(_EMPTIED, {}).get(entry.entry_id)
    if before is None:
        raise ValueError("Der er ikke noget at fortryde.")
    data = entry.runtime_data
    planner = data.planner
    ids = before.ids
    # What is back leaves ``before``: if a list can't be reached, undo can be tried again.
    if before.shared:
        await etilbud_list(hass).async_put_back(before.shared, ids)
    if before.items:
        await data.shopping_list.async_put_back(before.items)
    hass.data[_EMPTIED].pop(entry.entry_id, None)
    for plan_id, shopping in before.plans.items():
        if (plan := planner.store.get_plan(plan_id)) is None:
            continue
        for line in shopping:
            if (line.get("etilbud") or {}).get("id") in ids:
                line["etilbud"]["id"] = ids[line["etilbud"]["id"]]
        etilbud_list(hass).follow(plan_id, ids.values(), shopping)
        plan["shopping"] = _as_before(shopping, before.after.get(plan_id) or [], plan["shopping"])
        for line in plan["shopping"]:
            if line.get("sized") is False:
                line["sized"] = True  # it is on the shop's list again
        await async_sync(planner, plan)  # the dinners may be others now
    await planner.store.async_save()
    planner._notify()


async def async_refill(entry: RemaConfigEntry, plan_id: str) -> int:
    """Put the planned items that were emptied back in the plan's basket. Returns how many."""

    planner = entry.runtime_data.planner
    plan = planner.store.get_plan(plan_id)
    if plan is None:
        raise _invalid("plan_not_found")
    count = 0
    for line in plan["shopping"]:
        if (how := line.pop("cleared", None)) and how == "list":
            for key in ("skipped", "listed"):
                line.pop(key, None)
            line.pop("covers", None)
            count += 1
    await async_sync(planner, plan)
    await planner.store.async_save()
    planner._notify()
    return count
