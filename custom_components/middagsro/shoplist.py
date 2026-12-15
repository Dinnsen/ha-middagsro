"""The one shopping list: what is on it in every shop, wherever it has been sent.

The panel shows the plan's lines, the family's own shop's list (REMA's app, a
webshop's basket, or the list kept here) and the list in eTilbudsavis as one list
under its shops. This is what is done to all of them at once: sending a shop's
items to that shop's own basket, and emptying the list (with a way back).

Planned items that are emptied stay in the plan, marked as left out, so nothing
puts them on again and they can be fetched back. Items bought stay as bought
(``done``), so the plan still knows what the week costs.
"""

from __future__ import annotations

import copy
from dataclasses import dataclass, field
import logging
import re
from typing import TYPE_CHECKING, Any

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.util import dt as dt_util

from .api import RemaError, ShoppingListItem
from .baskets import ShopMatcher, async_find, async_transfer
from .chains import REMA_ID
from .const import DOMAIN
from .errors import _invalid
from .etilbud import etilbud_list
from .messages import async_danish
from .store_client import REMA, store_name, store_of

if TYPE_CHECKING:
    from .coordinator import RemaConfigEntry

_LOGGER = logging.getLogger(__name__)
_EMPTIED = f"{DOMAIN}_emptied"


@dataclass
class _Emptied:
    """What was on the list before it was emptied, to put it back."""

    plan_id: str | None = None
    shopping: list[dict[str, Any]] = field(default_factory=list)
    items: list[ShoppingListItem] = field(default_factory=list)
    shared: list[dict[str, Any]] = field(default_factory=list)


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
    target = next(
        (
            other
            for other in hass.config_entries.async_loaded_entries(DOMAIN)
            if other.entry_id != entry.entry_id
            and dealer_of(other) == dealer_id
            and takes_items(other)
        ),
        None,
    )
    if target is None:
        raise ValueError("Log ind på butikken i Middagsro, før der kan sendes til den.")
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
        matcher = ShopMatcher(planner, target.runtime_data.client)
        products: dict[str, int] = {}
        for line in lines:
            if line.get("chain_product_id"):
                products[line["id"]] = int(line["chain_product_id"])
            elif found := await async_find(matcher, _wanted(line)):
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
                            else {"name": str(line.get("chain_heading") or line["name"])}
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
        "missing": [str(line["name"]) for line in lines if line not in sent],
    }


# ------------------------------------------------------------------ emptying


def _leaves(line: dict[str, Any], bought_only: bool, stamp: str) -> bool:
    """Take a line off the list. True when it leaves the plan too (the family's own item)."""
    gone = line.get("done") or line.get("cleared")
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
    plan_id: str | None,
    *,
    bought_only: bool,
    shop: str | None = None,
) -> dict[str, Any]:
    """Take what is bought, or everything, off the list: all shops, or one.

    Also where it was sent: REMA's app (or the shop's own list) and eTilbudsavis.
    Another webshop's basket is left alone. A list that can't be reached doesn't
    stop the others; what went wrong is in ``errors``.
    """
    from .planedit import update_total  # noqa: PLC0415

    data = entry.runtime_data
    planner = data.planner
    plan = planner.store.get_plan(plan_id) if plan_id else None
    before = _Emptied()
    errors: list[str] = []
    own = shop is None or shop == planner.dealer_id
    if plan is not None:
        before.plan_id = plan["id"]
        before.shopping = copy.deepcopy(plan["shopping"])
    shared = etilbud_list(hass)
    if shared.ready:
        try:
            before.shared = await shared.async_empty(bought_only, shop)
        except HomeAssistantError as err:
            errors.append(await async_danish(hass, err))
    if own and data.shopping_list.data is not None:
        items = [i for i in data.shopping_list.data.items if i.bought or not bought_only]
        if items:
            try:
                await data.shopping_list.async_clear(bought_only)
                before.items = items
            except (RemaError, HomeAssistantError) as err:
                errors.append(await async_danish(hass, err))
    changed = 0
    if plan is not None:
        stamp = dt_util.now().isoformat()
        kept = []
        for line in plan["shopping"]:
            mine = shop is None or (line.get("buy_at") or planner.dealer_id) == shop
            was = (bool(line.get("done")), line.get("cleared"))
            if mine and _leaves(line, bought_only, stamp):
                changed += 1
                continue
            changed += was != (bool(line.get("done")), line.get("cleared"))
            kept.append(line)
        plan["shopping"] = kept
        update_total(plan)
        await planner.store.async_save()
        planner._notify()
    removed = changed + len(before.items) + len(before.shared)
    if errors and not removed:
        raise HomeAssistantError(errors[0])
    hass.data.setdefault(_EMPTIED, {})[entry.entry_id] = before
    return {"removed": removed, "errors": errors}


async def async_undo_empty(hass: HomeAssistant, entry: RemaConfigEntry) -> None:
    """Put everything back that was just taken off, where it was."""
    from .planedit import update_total  # noqa: PLC0415

    before: _Emptied | None = hass.data.get(_EMPTIED, {}).pop(entry.entry_id, None)
    if before is None:
        raise ValueError("Der er ikke noget at fortryde.")
    data = entry.runtime_data
    planner = data.planner
    ids = await etilbud_list(hass).async_put_back(before.shared) if before.shared else {}
    if before.items:
        await data.shopping_list.async_put_back(before.items)
    plan = planner.store.get_plan(before.plan_id) if before.plan_id else None
    if plan is None:
        return
    for line in before.shopping:
        if (line.get("etilbud") or {}).get("id") in ids:
            line["etilbud"]["id"] = ids[line["etilbud"]["id"]]
    etilbud_list(hass).follow(plan["id"], ids.values(), before.shopping)
    old = {line["id"] for line in before.shopping}
    plan["shopping"] = [*before.shopping, *(x for x in plan["shopping"] if x["id"] not in old)]
    update_total(plan)
    await planner.store.async_save()
    planner._notify()


async def async_refill(entry: RemaConfigEntry, plan_id: str) -> int:
    """Put the planned items that were emptied back on the list. Returns how many."""
    from .planedit import update_total  # noqa: PLC0415

    planner = entry.runtime_data.planner
    plan = planner.store.get_plan(plan_id)
    if plan is None:
        raise _invalid("plan_not_found")
    count = 0
    for line in plan["shopping"]:
        if (how := line.pop("cleared", None)) and how == "list":
            line.pop("skipped", None)
            count += 1
    update_total(plan)
    await planner.store.async_save()
    planner._notify()
    return count
