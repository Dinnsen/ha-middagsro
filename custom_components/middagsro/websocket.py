"""Websocket commands used by the Middagsro panel."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
import functools
import logging
from typing import Any

from homeassistant.components import websocket_api
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.event import async_call_later, async_track_time_change
from homeassistant.util import dt as dt_util

from . import safety
from .api import Catalog, RemaError
from .baskets import (
    async_compare as async_baskets_compare,
    async_transfer as async_baskets_transfer,
)
from .budget import (
    async_book as async_budget_book,
    async_delete as async_purchase_delete,
    async_edit as async_purchase_edit,
    async_unbook_receipts,
    summary as budget_summary,
)
from .candidates import SORTS as CANDIDATE_SORTS, async_candidates
from .chains import (
    SHOPS,
    ChainError,
    async_add_offer,
    async_add_rema_offer,
    async_chain_line,
    async_clear_chain,
    async_compare,
    async_compare_products,
    async_move_line,
    async_search_everywhere,
)
from .const import DOMAIN
from .coordinator import RemaConfigEntry
from .etilbud import etilbud_list
from .freezer import async_generate as async_generate_freezer, async_portions
from .health import plan_health
from .inventory import inventory, surplus
from .kept_links import note_used, stamp, undo as undo_kept
from .linking import async_suggest as async_suggest_links, links as recipe_links
from .links import family_links, share_url
from .mealie import MealieError
from .mealplan import ai_choices, parse_date, plan_summary, signal_plans_updated
from .messages import async_danish
from .planedit import (
    async_add_pantry_item,
    async_add_product,
    async_add_text,
    async_approve_day,
    async_clear_day,
    async_edit_line,
    async_keep_day,
    async_move_day,
    async_remove_line,
    async_restore_day,
    async_review_line,
    async_say_home,
    async_set_day_text,
    async_set_left,
    async_set_leftovers,
    async_set_people,
    async_swap_dish,
    async_swap_options,
    async_sync_plan,
    cooked_day,
    pantry_needs,
)
from .receipts import receipt_summary
from .recipes import (
    ACTIONS,
    async_delete_recipe,
    async_extract,
    async_import,
    async_rate,
    async_rate_day,
    async_save_recipe,
    async_scan,
    find_recipe,
)
from .record import async_record_plan
from .rema_recipes import TAGS as REMA_TAGS
from .report import report
from .schema import vol
from .shoplist import (
    async_buy_in,
    async_cheaper_on_lists,
    async_empty,
    async_list,
    async_move,
    async_refill,
    async_to_shop,
    async_undo_empty,
    async_unlist_last,
    dealer_of,
    list_lines,
    list_origins,
    lists,
    takes_items,
)
from .sites import PAGE_OF_HITS, SITES, site_of
from .storage import (
    ALLERGY_OPTIONS,
    AVOID_OPTIONS,
    FAVORITE_FREQUENCIES,
    NOTICES,
    RemaPlanStore,
    merge_settings,
)
from .store_client import REMA, REMA_ONLY, rema_only, store_name, store_of
from .store_selection import SIGNAL as STORE_CHANGED, async_switch, selected_entry, selection
from .undo import async_undo, undoable
from .watch import (
    async_check as async_watch_check,
    async_deals as async_watch_deals,
    async_own_favorite,
    async_toggle as async_watch_toggle,
    notify_targets,
)

_LOGGER = logging.getLogger(__name__)

ENTRY = vol.Optional("entry_id")
# One-time notes in the panel: the shop can be chosen (2.7.0).

type _Handler = Callable[
    [HomeAssistant, websocket_api.ActiveConnection, dict[str, Any]], Awaitable[None]
]


def _entry(hass: HomeAssistant, msg: dict[str, Any]) -> RemaConfigEntry:
    entries: list[RemaConfigEntry] = hass.config_entries.async_loaded_entries(DOMAIN)
    if entry_id := msg.get("entry_id"):
        entries = [e for e in entries if e.entry_id == entry_id]
    if not entries:
        raise ServiceValidationError(translation_domain=DOMAIN, translation_key="entry_not_found")
    return selected_entry(hass, entries)


def _catalog(cat: Catalog | None) -> dict[str, Any] | None:
    if not cat:
        return None
    return {
        "id": cat.id,
        "label": cat.label,
        "valid_from": cat.valid_from.isoformat() if cat.valid_from else None,
        "valid_to": cat.valid_to.isoformat() if cat.valid_to else None,
    }


def _recipe_summary(
    recipe: dict[str, Any], pantry: str = "", products: bool = True
) -> dict[str, Any]:
    """A recipe in the collection without its ingredients and steps (those come on
    request), and whether its items are linked to products (ready)."""
    status = recipe_links(recipe, pantry, products)
    return {
        key: recipe.get(key)
        for key in (
            "id",
            "name",
            "type",
            "servings",
            "total_minutes",
            "active_minutes",
            "rating",
            "favorite",
            "source",
            "site",
            "url",
            "servings_said",
            "time_about",
            "ahead",
            "created",
            "times_planned",
            "last_planned",
        )
    } | {
        "ingredient_names": [i["name"] for i in recipe.get("ingredients") or []][:30],
        "ready": status["ready"],
        "missing": status["missing"],
    }


def _receipts_payload(coordinator: Any) -> dict[str, Any]:
    """Compact receipts for the panel: the list, the per-item stats, the count.

    The full receipt (with its lines) is fetched on demand (``middagsro/receipt``)
    so the state push stays small.
    """
    receipts = coordinator.data or []
    return {
        "list": [receipt_summary(receipt) for receipt in receipts],
        "items": coordinator.items,
        "overview": coordinator.overview,
        "logins": coordinator.logins_public(),
        "max_logins": coordinator.MAX_EXTRA_LOGINS,
        "count": len(receipts),
    }


def _state(hass: HomeAssistant, entry: RemaConfigEntry, receipts: bool = True) -> dict[str, Any]:
    """Everything the panel shows; without the receipts (most of it) for the cards."""
    data = entry.runtime_data
    store = data.store
    offers = data.offers.data
    shop = store_of(entry.data)
    shopping = data.shopping_list.data
    came = list_origins(data.planner, shopping.items) if shopping else {}

    latest = store.latest_plan
    today = dt_util.now().date()
    current = store.plan_covering(today)
    timeline = store.timeline(today, store.settings["start_weekday"])
    shown = {entry["plan_id"] for entry in timeline}
    return {
        "entry_id": entry.entry_id,
        "stores": [
            {
                "entry_id": other.entry_id,
                "name": store_name(store_of(other.data)),
                "pickup": getattr(
                    getattr(other.runtime_data.client, "cart", None), "pickup_name", ""
                ),
                # Where another shop's items on the list can be sent (shoplist.py).
                "dealer_id": dealer_of(other),
                "takes_items": takes_items(other),
                "cart_name": getattr(other.runtime_data.client, "cart_label", ""),
            }
            for other in hass.config_entries.async_loaded_entries(DOMAIN)
        ],
        "store_switch_preference": selection(hass).preference,
        "switched_plan": store.get_plan(str(selection(hass).data.get("copied_plan_id") or ""))
        if selection(hass).data.get("entry_id") == entry.entry_id
        else None,
        "start_new_plan": bool(
            selection(hass).data.get("start_new")
            and selection(hass).data.get("entry_id") == entry.entry_id
            and selection(hass).data.get("previous_plan_id") == (latest or {}).get("id")
        ),
        "title": entry.title,
        "settings": store.settings,
        # What is looked for of the family's own words about what they can't have.
        "safety": safety.told(store.settings, bool(store.declarations.texts)),
        "favorites": store.favorites,
        "plans": [plan_summary(plan) for plan in store.plans],
        "freezer_plans": [plan_summary(plan) for plan in store.freezer_plans],
        "latest_plan": latest,
        # The plan with tonight's dinner, when it is not the newest one.
        "current_plan": current if current is not latest else None,
        # This week and the coming days as one plan: which plan each date comes from.
        "timeline": timeline,
        "timeline_plans": [
            p for p in store.plans if p["id"] in shown and p is not latest and p is not current
        ],
        "note": store.note,
        "freezer_note": store.freezer_note,
        "freezer_inventory": inventory(hass).items,
        "freezer_consumed": inventory(hass).data["consumed"],
        "freezer_confirmed": inventory(hass).data.get("confirmed", {}),
        # When a setting the plans are made from last changed: "Opdater madplan".
        "settings_changed": store.settings_changed or None,
        "recipes": [
            _recipe_summary(r, store.settings["pantry"], data.planner.prices) for r in store.recipes
        ],
        "watch": store.watch,
        "own_favorites": store.own_favorites,
        # The food budget (budget.py): None when the family keeps none.
        "budget": budget_summary(store),
        "notify_targets": notify_targets(hass),
        # The sites, with how many recipes were found on each when it has been read.
        "recipe_sites": [
            {"id": site.id, "name": site.name, **(data.planner.sites.status().get(site.id) or {})}
            for site in SITES.values()
        ],
        # How far REMA's recipes are: a new family has none to plan from at first.
        "catalog": data.planner.rema_catalog.progress(),
        # The shop: REMA 1000 (with its login), or another without prices and app.
        "shop": {
            "id": shop,
            "name": store_name(shop),
            "rema": shop == REMA,
            # Bilka has every item's price (its webshop); the others only their offers'.
            "prices": bool(data.client.has_prices),
            **(
                {
                    "bilka_cart": True,
                    "cart_name": getattr(data.client, "cart_label", "BilkaToGo"),
                    "pickup_name": getattr(getattr(data.client, "cart", None), "pickup_name", ""),
                }
                if getattr(data.client, "cart", None) is not None
                else {}
            ),
            "rema_only": rema_only(shop) or list(REMA_ONLY),
        },
        # A family that hasn't said who they are is asked before the first plan.
        "set_up": store.set_up,
        # One-time notes to show (the family closes them once): what is new after an update.
        "notices": [n for n in NOTICES if n not in store.seen and shop == REMA and store.set_up],
        # The last change of a plan, and the word that takes it back (undo.py).
        "undo": {"plan_id": change.plan_id, "token": change.token}
        if (change := data.planner.last_change)
        else None,
        "status": data.planner.status,
        # Without an AI the dishes come from recipes alone: the panel says so, and asks for sites.
        "ai_ready": data.planner.ai_available(),
        "default_start": data.planner.free_start().isoformat(),
        "ai_entities": ai_choices(hass),
        "catalogs": {
            "current": _catalog(offers.current) if offers else None,
            "upcoming": _catalog(offers.upcoming) if offers else None,
        },
        "lists": lists(data.planner),
        "rema_list": {
            "name": shopping.name,
            "items": [
                {
                    "id": i.id,
                    "name": i.name,
                    "amount": i.amount,
                    "bought": i.bought,
                    "product_id": i.product_id,
                    "underline": i.underline,
                    "price": i.total_price,
                    "image": i.image,
                    "came": came.get(i.id),
                }
                for i in shopping.items
            ],
            "total": shopping.unbought_total,
        }
        if shopping
        else None,
        "mealie": {
            "available": data.planner.mealie.available,
            "url": data.planner.mealie.url,
            "recipes": data.planner.mealie.recipe_url(""),
        },
        "options": {
            "avoid": list(AVOID_OPTIONS),
            "allergies": list(ALLERGY_OPTIONS),
            "frequencies": list(FAVORITE_FREQUENCIES),
        },
        # The shared list in eTilbudsavis (etilbud.py), never its login.
        "etilbud": etilbud_list(hass).public(),
        # Digital receipts (REMA only): the list, per-item stats and count.
        "receipts": _receipts_payload(data.receipts)
        if receipts and data.receipts is not None
        else None,
    }


# Commands that only read: they don't wait for a change on its way (all others do).
_READS = frozenset(
    {
        "state", "subscribe", "plan", "plan/report", "receipt", "allergies/read", "health",
        "search", "search/everywhere", "swap/options", "list/compare", "baskets/compare",
        "chains", "chains/compare", "chains/offers", "chains/products", "candidates",
        "favorites", "favorites/own", "budget", "nutrition", "items/images", "product/contents",
        "etilbud/lists", "recipes/get", "recipes/links", "rema_recipes/get", "rema_recipes/list",
        "sites/search", "sites/recipe", "mealie/recipes", "watch", "store/ask", "notice_seen",
        # Takes both shops' locks itself, in one order.
        "store/switch",
        # The AI: read without the lock (lock.py, rule 2). Scanning and importing change no
        # plan; a day's recipe written again takes the lock itself, to keep it.
        "recipes/scan", "recipes/import", "recipe",
    }
)  # fmt: skip
# Logins and accounts: an administrator's (the rest of the family plans and shops).
_ADMIN = frozenset(
    {
        "receipt_login/add", "receipt_login/remove", "etilbud/code", "etilbud/login",
        "etilbud/logout", "etilbud/choose", "etilbud/remove", "store/switch",
    }
)  # fmt: skip


def _wrap(handler: _Handler) -> _Handler:
    """Turn errors into websocket error messages. A command that changes something waits
    for the one before it (lock.py); logins are for administrators."""

    @functools.wraps(handler)
    async def wrapper(
        hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
    ) -> None:
        kind = str(msg.get("type") or "").removeprefix(f"{DOMAIN}/")
        user = getattr(connection, "user", None)
        if kind in _ADMIN and user is not None and not user.is_admin:
            connection.send_error(
                msg["id"], websocket_api.ERR_UNAUTHORIZED, "Kun en administrator kan ændre det"
            )
            return
        try:
            if kind in _READS:
                await handler(hass, connection, msg)
                return
            async with _entry(hass, msg).runtime_data.planner._send_lock:
                await handler(hass, connection, msg)
        except (HomeAssistantError, RemaError, ValueError) as err:
            connection.send_error(msg["id"], "middagsro_error", await _async_danish(hass, err))

    return wrapper


def _undoable(handler: _Handler) -> _Handler:
    """A command whose change of the plan can be taken back (undo.py)."""

    @functools.wraps(handler)
    async def wrapper(
        hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
    ) -> None:
        async with undoable(_entry(hass, msg).runtime_data.planner, msg["plan_id"]):
            await handler(hass, connection, msg)

    return wrapper


_async_danish = async_danish


@websocket_api.websocket_command(
    {vol.Required("type"): "middagsro/state", ENTRY: str, vol.Optional("refresh"): bool}
)
@websocket_api.async_response
@_wrap
async def ws_state(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Everything the panel shows; refresh=True fetches the REMA list first."""
    entry = _entry(hass, msg)
    if msg.get("refresh"):
        await entry.runtime_data.shopping_list.async_refresh()
    connection.send_result(msg["id"], _state(hass, entry))


@websocket_api.websocket_command(
    {
        vol.Required("type"): "middagsro/notice_seen",
        ENTRY: str,
        vol.Required("notice"): vol.In(NOTICES),
    }
)
@websocket_api.async_response
@_wrap
async def ws_notice_seen(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """A one-time note in the panel was closed: not shown again."""
    await _entry(hass, msg).runtime_data.store.async_seen(msg["notice"])
    connection.send_result(msg["id"])


@websocket_api.websocket_command({vol.Required("type"): "middagsro/plan/report", ENTRY: str})
@websocket_api.async_response
@_wrap
async def ws_plan_report(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Which products the family put right, plan by plan, and the AI's last answers as they
    came: to find faults by. Read here only; nothing leaves the house."""
    store = _entry(hass, msg).runtime_data.store
    connection.send_result(msg["id"], {**report(store.plans), "answers": store.answers})


@websocket_api.websocket_command(
    {
        vol.Required("type"): "middagsro/subscribe",
        ENTRY: str,
        # Only that something changed (the panel reads its own, fuller state then).
        vol.Optional("changed_only", default=False): bool,
    }
)
@websocket_api.async_response
@_wrap
async def ws_subscribe(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """The same as middagsro/state, now and each time it changes (for the dashboard cards).

    Changes come from the plans and the budget (the planner's signal), the REMA list and
    midnight (a new "tonight"); a burst of them is sent once.
    """
    entry = _entry(hass, msg)
    msg_id = msg["id"]
    pending: list[Any] = []

    @callback
    def send(*_: Any) -> None:
        pending.clear()
        if not msg.get("entry_id") and _entry(hass, msg).entry_id != entry.entry_id:
            connection.send_message(websocket_api.event_message(msg_id, {"reload": True}))
            return
        if entry.state is not ConfigEntryState.LOADED:
            # Reloaded (new settings, a new login): the cards subscribe again.
            connection.send_message(websocket_api.event_message(msg_id, {"reload": True}))
            return
        connection.send_message(
            websocket_api.event_message(
                msg_id,
                {"changed": True} if msg["changed_only"] else _state(hass, entry, receipts=False),
            )
        )

    @callback
    def changed(*_: Any) -> None:
        if not pending:
            pending.append(async_call_later(hass, 0.5, send))

    unsubs = [
        async_dispatcher_connect(hass, STORE_CHANGED, changed),
        async_dispatcher_connect(hass, signal_plans_updated(entry.entry_id), changed),
        entry.runtime_data.shopping_list.async_add_listener(changed),
        async_track_time_change(hass, changed, hour=0, minute=0, second=10),
    ]
    if entry.runtime_data.receipts is not None:
        unsubs.append(entry.runtime_data.receipts.async_add_listener(changed))

    live = [True]

    @callback
    def unsubscribe() -> None:
        live.clear()
        for unsub in unsubs:
            unsub()
        for cancel in pending:
            cancel()

    @callback
    def unloaded() -> None:
        # The entry is reloaded with a new list and planner: the cards subscribe again.
        if live:
            unsubscribe()
            connection.send_message(websocket_api.event_message(msg_id, {"reload": True}))

    entry.async_on_unload(unloaded)

    connection.subscriptions[msg_id] = unsubscribe
    connection.send_result(msg_id)
    send()


@websocket_api.websocket_command(
    {vol.Required("type"): "middagsro/plan", ENTRY: str, vol.Required("plan_id"): str}
)
@websocket_api.async_response
@_wrap
async def ws_plan(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """One full plan."""
    plan = _entry(hass, msg).runtime_data.store.get_plan(msg["plan_id"])
    if plan is None:
        raise ServiceValidationError(translation_domain=DOMAIN, translation_key="plan_not_found")
    connection.send_result(msg["id"], plan)


@websocket_api.websocket_command(
    {vol.Required("type"): "middagsro/receipt", ENTRY: str, vol.Required("receipt_id"): str}
)
@websocket_api.async_response
@_wrap
async def ws_receipt(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """One full digital receipt, with its lines, for the detail view."""
    coordinator = _entry(hass, msg).runtime_data.receipts
    receipt = None
    if coordinator is not None and coordinator.data:
        receipt = next((r for r in coordinator.data if r.id == msg["receipt_id"]), None)
    if receipt is None:
        raise ServiceValidationError(translation_domain=DOMAIN, translation_key="receipt_not_found")
    connection.send_result(msg["id"], receipt.as_dict())


def _no_receipts() -> ServiceValidationError:
    return ServiceValidationError(translation_domain=DOMAIN, translation_key="receipts_rema_only")


@websocket_api.websocket_command(
    {
        vol.Required("type"): "middagsro/receipt_login/add",
        ENTRY: str,
        vol.Required("email"): str,
        vol.Required("password"): str,
        vol.Optional("label", default=""): str,
    }
)
@websocket_api.async_response
@_wrap
async def ws_receipt_login_add(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Add an extra REMA login used only to pull its receipts into the budget."""
    coordinator = _entry(hass, msg).runtime_data.receipts
    if coordinator is None:
        raise _no_receipts()
    await coordinator.async_add_login(msg["email"], msg["password"], msg["label"])
    connection.send_result(msg["id"], {"logins": coordinator.logins_public()})


@websocket_api.websocket_command(
    {
        vol.Required("type"): "middagsro/receipt_login/remove",
        ENTRY: str,
        vol.Required("login_id"): str,
    }
)
@websocket_api.async_response
@_wrap
async def ws_receipt_login_remove(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Remove an extra receipt login, its receipts and anything it booked."""
    entry = _entry(hass, msg)
    coordinator = entry.runtime_data.receipts
    if coordinator is None:
        raise _no_receipts()
    removed = await coordinator.async_remove_login(msg["login_id"])
    if removed:
        await async_unbook_receipts(entry.runtime_data.store, removed)
        entry.runtime_data.planner._notify()
    connection.send_result(msg["id"], {"logins": coordinator.logins_public()})


# ------------------------------------------------------------------ the list in eTilbudsavis


@websocket_api.websocket_command(
    {vol.Required("type"): "middagsro/etilbud/code", ENTRY: str, vol.Required("email"): str}
)
@websocket_api.async_response
@_wrap
async def ws_etilbud_code(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Have eTilbudsavis send a login code by e-mail."""
    await etilbud_list(hass).async_send_code(msg["email"])
    connection.send_result(msg["id"], etilbud_list(hass).public())


@websocket_api.websocket_command(
    {vol.Required("type"): "middagsro/etilbud/login", ENTRY: str, vol.Required("code"): str}
)
@websocket_api.async_response
@_wrap
async def ws_etilbud_login(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Log in with the code."""
    await etilbud_list(hass).async_confirm_code(msg["code"])
    connection.send_result(msg["id"], etilbud_list(hass).public())


@websocket_api.websocket_command({vol.Required("type"): "middagsro/etilbud/lists", ENTRY: str})
@websocket_api.async_response
@_wrap
async def ws_etilbud_lists(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Read the account's lists, to choose another."""
    await etilbud_list(hass).async_load_lists()
    connection.send_result(msg["id"], etilbud_list(hass).public())


@websocket_api.websocket_command(
    {vol.Required("type"): "middagsro/etilbud/choose", ENTRY: str, vol.Required("list_id"): int}
)
@websocket_api.async_response
@_wrap
async def ws_etilbud_choose(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Use one of the account's lists."""
    await etilbud_list(hass).async_choose(msg["list_id"])
    connection.send_result(msg["id"], etilbud_list(hass).public())


@websocket_api.websocket_command({vol.Required("type"): "middagsro/etilbud/remove", ENTRY: str})
@websocket_api.async_response
@_wrap
async def ws_etilbud_remove(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Stop showing the list here, still logged in (the list there is left as it is)."""
    await etilbud_list(hass).async_remove_list()
    connection.send_result(msg["id"], etilbud_list(hass).public())


@websocket_api.websocket_command({vol.Required("type"): "middagsro/etilbud/logout", ENTRY: str})
@websocket_api.async_response
@_wrap
async def ws_etilbud_logout(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Stop using eTilbudsavis (the list there is left as it is)."""
    await etilbud_list(hass).async_logout()
    connection.send_result(msg["id"], etilbud_list(hass).public())


@websocket_api.websocket_command(
    {
        vol.Required("type"): "middagsro/etilbud/refresh",
        ENTRY: str,
        vol.Optional("force", default=False): bool,
    }
)
@websocket_api.async_response
@_wrap
async def ws_etilbud_refresh(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Read the list now (not when it has just been read, unless forced)."""
    await etilbud_list(hass).async_refresh(msg["force"])
    connection.send_result(msg["id"], etilbud_list(hass).public())


@websocket_api.websocket_command(
    {
        vol.Required("type"): "middagsro/etilbud/send",
        ENTRY: str,
        vol.Required("plan_id"): str,
        vol.Optional("line_ids"): [str],
    }
)
@websocket_api.async_response
@_wrap
async def ws_etilbud_send(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Put a plan's items on the list, each under its shop."""
    planner = _entry(hass, msg).runtime_data.planner
    plan = await etilbud_list(hass).async_send(planner, msg["plan_id"], msg.get("line_ids"))
    connection.send_result(msg["id"], plan)


@websocket_api.websocket_command(
    {
        vol.Required("type"): "middagsro/etilbud/tick",
        ENTRY: str,
        vol.Required("client_id"): str,
        vol.Required("ticked"): bool,
    }
)
@websocket_api.async_response
@_wrap
async def ws_etilbud_tick(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Tick an item on the list on or off."""
    await etilbud_list(hass).async_tick(msg["client_id"], msg["ticked"])
    connection.send_result(msg["id"], etilbud_list(hass).public())


@websocket_api.websocket_command(
    {
        vol.Required("type"): "middagsro/etilbud/item",
        ENTRY: str,
        vol.Required("client_id"): str,
        vol.Optional("count"): vol.All(int, vol.Range(min=1, max=99)),
        vol.Optional("delete", default=False): bool,
    }
)
@websocket_api.async_response
@_wrap
async def ws_etilbud_item(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Change how many of an item on the list, or take it off."""
    await etilbud_list(hass).async_change(
        msg["client_id"], count=msg.get("count"), delete=msg["delete"]
    )
    connection.send_result(msg["id"], etilbud_list(hass).public())


@websocket_api.websocket_command(
    {
        vol.Required("type"): "middagsro/etilbud/add",
        ENTRY: str,
        vol.Required("name"): str,
        vol.Optional("dealer_id"): vol.Any(None, vol.In(list(SHOPS))),
        vol.Optional("offer"): vol.Any(None, dict),
    }
)
@websocket_api.async_response
@_wrap
async def ws_etilbud_add(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Put something straight on the list: for a shop, or for none."""
    await etilbud_list(hass).async_put(
        msg["name"], msg.get("dealer_id"), msg.get("offer"), _entry(hass, msg).runtime_data.planner
    )
    connection.send_result(msg["id"], etilbud_list(hass).public())


@websocket_api.websocket_command(
    {
        vol.Required("type"): "middagsro/settings",
        ENTRY: str,
        vol.Required("settings"): dict,
        vol.Optional("base"): dict,
    }
)
@websocket_api.async_response
@_wrap
async def ws_settings(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Save settings; with ``base`` (as they were when the form was opened) only what was
    changed in it, so what another phone saved meanwhile stays."""
    entry = _entry(hass, msg)
    store = entry.runtime_data.store
    before = store.settings
    # Merged once it is this save's turn (the family's lock), so a save from another phone
    # on another shop meanwhile stays.
    settings = await store.async_set_settings(
        (lambda now: merge_settings(now, msg["base"], msg["settings"]))
        if "base" in msg
        else msg["settings"]
    )
    # Who eats changed: the plans not yet over follow at once, so what is sent next is for
    # the family as it is now (lock.py: this command holds the lock). Their mark was saved
    # with the settings, so a power cut before this is made up for (MealPlanner.async_follow).
    await entry.runtime_data.planner.async_follow()
    entry.runtime_data.planner._notify()  # the budget's sensors follow
    # Just turned receipt booking on: book what is already known without waiting
    # for the next poll (the coordinator's listener books on refresh).
    receipts = entry.runtime_data.receipts
    if settings.get("book_receipts") and receipts is not None:
        await receipts.async_request_refresh()
    if settings != before and safety.has_rules(settings):
        # The plans were looked through by name just now; by the products' own texts next.
        planner = entry.runtime_data.planner
        entry.async_create_background_task(
            hass, planner.async_look_again(), "middagsro ingredient texts"
        )
    connection.send_result(msg["id"], settings)


@websocket_api.websocket_command(
    {
        vol.Required("type"): "middagsro/allergies/read",
        ENTRY: str,
        vol.Optional("allergies", default=list): [str],
        vol.Optional("peanuts_ok", default=False): bool,
        vol.Optional("allergies_other", default=""): vol.All(str, vol.Length(max=2000)),
        vol.Optional("avoid_other", default=""): vol.All(str, vol.Length(max=2000)),
    }
)
@callback
def ws_allergies_read(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """What would be looked for of what is written in the form, as it is being written."""
    connection.send_result(msg["id"], safety.told(msg))


@websocket_api.websocket_command(
    {
        vol.Required("type"): "middagsro/store/switch",
        ENTRY: str,
        vol.Required("target_entry_id"): str,
        vol.Required("action"): vol.In(["copy", "new"]),
        vol.Optional("remember", default=False): bool,
        vol.Optional("plan_id"): vol.Any(str, None),
    }
)
@websocket_api.async_response
@_wrap
async def ws_store_switch(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Select an installed account without reconfiguring or writing to its cart."""
    source = _entry(hass, msg)
    target = _entry(hass, {"entry_id": msg["target_entry_id"]})
    await async_switch(hass, source, target, msg["action"], msg["remember"], msg.get("plan_id"))
    connection.send_result(msg["id"], {"entry_id": target.entry_id})


@websocket_api.websocket_command({vol.Required("type"): "middagsro/store/ask", ENTRY: str})
@websocket_api.async_response
@_wrap
async def ws_store_ask(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Forget the remembered copy/new preference, keeping the selected account."""
    manager = selection(hass)
    async with manager.lock:
        data = {**manager.data, "plan_action": "ask"}
        await manager.store.async_save(data)
        manager.data = data
    connection.send_result(msg["id"], True)


@websocket_api.websocket_command(
    {vol.Required("type"): "middagsro/note", ENTRY: str, vol.Required("text"): str}
)
@websocket_api.async_response
@_wrap
async def ws_note(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Save the family's wishes for the next plan (empty removes them)."""
    store = _entry(hass, msg).runtime_data.store
    connection.send_result(msg["id"], {"note": await store.async_set_note(msg["text"])})


@websocket_api.websocket_command(
    {vol.Required("type"): "middagsro/favorite/save", ENTRY: str, vol.Required("favorite"): dict}
)
@websocket_api.async_response
@_wrap
async def ws_favorite_save(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Add or change a favourite dish."""
    store = _entry(hass, msg).runtime_data.store
    connection.send_result(msg["id"], await store.async_save_favorite(msg["favorite"]))


@websocket_api.websocket_command(
    {
        vol.Required("type"): "middagsro/favorite/delete",
        ENTRY: str,
        vol.Required("favorite_id"): str,
    }
)
@websocket_api.async_response
@_wrap
async def ws_favorite_delete(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Delete a favourite dish."""
    await _entry(hass, msg).runtime_data.store.async_delete_favorite(msg["favorite_id"])
    connection.send_result(msg["id"], True)


@websocket_api.websocket_command(
    {
        vol.Required("type"): "middagsro/generate",
        ENTRY: str,
        vol.Optional("start_date"): vol.Any(str, None),
        vol.Optional("skip_dates"): [str],
        vol.Optional("surprise", default=False): bool,
        # {date: {kind: ai|pick|skip|rest|rye|veg|fixed, text}}: what each day is this week
        vol.Optional("days"): {
            str: {
                vol.Required("kind"): vol.In(["ai", "pick", "skip", "rest", "rye", "veg", "fixed"]),
                vol.Optional("text"): vol.Any(str, None),
            }
        },
        vol.Optional("use_freezer", default=False): bool,
        # {date: {dish, source: collection|rema|mealie, recipe_id | slug, type}}
        vol.Optional("picks"): {
            str: {
                vol.Required("dish"): str,
                vol.Optional("source"): vol.In(["collection", "rema", "mealie", "web"]),
                vol.Optional("url"): vol.Any(str, None),
                vol.Optional("recipe_id"): vol.Any(str, None),
                vol.Optional("slug"): vol.Any(str, None),
                vol.Optional("type"): vol.Any(str, None),
            }
        },
    }
)
@websocket_api.async_response
@_wrap
async def ws_generate(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Start making a meal plan; skip_dates get no dinner."""
    planner = _entry(hass, msg).runtime_data.planner
    skip = {d for d in (parse_date(v) for v in msg.get("skip_dates") or []) if d}
    planner.async_start_generation(
        parse_date(msg.get("start_date")),
        skip=skip,
        surprise=msg["surprise"],
        picks=msg.get("picks"),
        day_kinds=msg.get("days"),
        use_freezer=msg["use_freezer"],
    )
    connection.send_result(msg["id"], planner.status)


@websocket_api.websocket_command(
    {vol.Required("type"): "middagsro/plan/update", ENTRY: str, vol.Required("plan_id"): str}
)
@websocket_api.async_response
@_wrap
async def ws_plan_update(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Update a plan to the changed settings (in the background, like a new plan)."""
    planner = _entry(hass, msg).runtime_data.planner
    planner.async_start_update(msg["plan_id"])
    connection.send_result(msg["id"], planner.status)


@websocket_api.websocket_command(
    {
        vol.Required("type"): "middagsro/send",
        ENTRY: str,
        vol.Optional("plan_id"): vol.Any(str, None),
        vol.Optional("part", default="main"): vol.In(["main", "late", "all"]),
        vol.Optional("line_id"): vol.Any(str, None),
        vol.Optional("line_ids"): [str],
    }
)
@websocket_api.async_response
@_wrap
async def ws_send(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Send a plan's shopping list (or one line of it) to the REMA list."""
    plan = await _entry(hass, msg).runtime_data.planner.async_send(
        msg.get("plan_id"), msg["part"], msg.get("line_id"), line_ids=msg.get("line_ids")
    )
    connection.send_result(msg["id"], {"plan_id": plan["id"], "status": plan["status"]})


@websocket_api.websocket_command(
    {
        vol.Required("type"): "middagsro/freezer/generate",
        ENTRY: str,
        vol.Required("count"): vol.In([4, 5]),
        vol.Optional("use_freezer", default=False): bool,
        vol.Optional("note"): vol.All(str, vol.Length(max=2000)),
    }
)
@websocket_api.async_response
@_wrap
async def ws_freezer_generate(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Generate in the background, just as weekly plans do."""
    planner = _entry(hass, msg).runtime_data.planner
    if planner.generating:
        raise ValueError("En plan er allerede ved at blive lavet.")
    if not planner.ai_available():
        raise ValueError("Vælg en AI-opgave under Indstillinger først.")
    planner._set_status("generating", "Laver fryserplan …")

    async def generate() -> None:
        try:
            await async_generate_freezer(
                planner, msg["count"], msg.get("note"), use_freezer=msg["use_freezer"]
            )
        except asyncio.CancelledError:
            planner._set_status("idle")  # unloaded: never "being made" for good
            raise
        except Exception as err:  # match the weekly background task's error reporting
            if isinstance(err, ValueError) or getattr(err, "translation_key", "") in (
                "ai_no_credit",
                "ai_busy",
                "ai_key_failed",
            ):
                # The AI service said no, or its answer was not a usable plan.
                _LOGGER.warning("Could not make a freezer plan: %s", err.__cause__ or err)
            else:
                _LOGGER.exception("Could not make a freezer plan")
            planner._set_status("error", await async_danish(hass, err) or err.__class__.__name__)
        else:
            planner._set_status("idle")

    planner._task = hass.async_create_background_task(generate(), name="middagsro freezer plan")
    connection.send_result(msg["id"], planner.status)


@websocket_api.websocket_command(
    {
        vol.Required("type"): "middagsro/freezer/portions",
        ENTRY: str,
        vol.Required("plan_id"): str,
        vol.Required("date"): str,
        vol.Required("portions"): vol.All(vol.Coerce(int), vol.Range(min=1, max=100)),
    }
)
@websocket_api.async_response
@_wrap
async def ws_freezer_portions(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Scale a single dish and update the shared list."""
    plan = await async_portions(
        _entry(hass, msg).runtime_data.planner, msg["plan_id"], msg["date"], msg["portions"]
    )
    connection.send_result(msg["id"], plan)


@websocket_api.websocket_command(
    {
        vol.Required("type"): "middagsro/recipe",
        ENTRY: str,
        vol.Required("plan_id"): str,
        vol.Required("date"): str,
    }
)
@websocket_api.async_response
@_wrap
async def ws_recipe(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Write one day's recipe again."""
    planner = _entry(hass, msg).runtime_data.planner
    day = await planner.async_regenerate_recipe(msg["plan_id"], msg["date"])
    connection.send_result(msg["id"], day)


@websocket_api.websocket_command(
    {vol.Required("type"): "middagsro/plan/delete", ENTRY: str, vol.Required("plan_id"): str}
)
@websocket_api.async_response
@_wrap
async def ws_plan_delete(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Delete a plan from the history."""
    data = _entry(hass, msg).runtime_data
    await data.store.async_delete_plan(msg["plan_id"])
    data.planner._notify()  # the sensors and calendar show the plan before it
    connection.send_result(msg["id"], True)


@websocket_api.websocket_command(
    {vol.Required("type"): "middagsro/search", ENTRY: str, vol.Required("query"): str}
)
@websocket_api.async_response
@_wrap
async def ws_search(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Search products (used for weekly must-haves).

    Each product says which shop (and account) it is from; when the chosen shop is not working and
    another answered, it also says which one was wanted (for other panels, e.g. Hverdagsro).
    """
    entry = _entry(hass, msg)
    products = await entry.runtime_data.client.async_search_products(msg["query"], 10)
    shop = {"store": store_name(store_of(entry.data)), "entry_id": entry.entry_id}
    active = selection(hass).data.get("entry_id")
    wanted = (
        hass.config_entries.async_get_entry(active)
        if active
        # nothing chosen: the first shop set up, if that one is not working
        else next(iter(hass.config_entries.async_entries(DOMAIN)), None)
    )
    if wanted and not msg.get("entry_id") and wanted.entry_id != entry.entry_id:
        shop["wanted"] = store_name(store_of(wanted.data))
    connection.send_result(msg["id"], [{**p.as_dict(), **shop} for p in products])


@websocket_api.websocket_command(
    {
        vol.Required("type"): "middagsro/favorites",
        ENTRY: str,
        vol.Optional("force"): bool,
        vol.Optional("week", default="current"): vol.In(["current", "next"]),
    }
)
@websocket_api.async_response
@_wrap
async def ws_favorites(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """The account's favourite products, and those on offer this or next week.

    Until next week's avis is out, next week shows this week's offers
    (fallback=True).
    """
    data = _entry(hass, msg).runtime_data
    force = bool(msg.get("force"))
    products = await data.client.async_get_favorites(force=force)
    # The family's own favourites (added in Middagsro), after the app's hearts.
    hearts = {p.id for p in products}
    own_ids = [p["id"] for p in data.store.own_favorites if p["id"] not in hearts]
    own: set[int] = set()
    if own_ids:
        try:
            extra = await data.client.async_get_products(own_ids)
        except RemaError:
            extra = []
        products = [*products, *extra]
        own = {p.id for p in extra}
    catalogs = data.offers.data
    current = catalogs.current if catalogs else None
    upcoming = catalogs.upcoming if catalogs else None
    catalog = upcoming if msg["week"] == "next" else current
    fallback = msg["week"] == "next" and upcoming is None
    if fallback:
        catalog = current
    offers = await data.favorite_offers.async_on_offer(products, catalog, force=force)
    connection.send_result(
        msg["id"],
        {
            "week": msg["week"],
            "fallback": fallback,
            "catalog": _catalog(catalog),
            "products": [{**p.as_dict(), "own": p.id in own} for p in products],
            "on_offer": offers,
        },
    )


@websocket_api.websocket_command(
    {
        vol.Required("type"): "middagsro/list/add",
        ENTRY: str,
        vol.Optional("product_id"): int,
        vol.Optional("name"): str,
        vol.Optional("amount", default=1): int,
    }
)
@websocket_api.async_response
@_wrap
async def ws_list_add(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Add one thing to the shop's list: a product, or a name.

    A shop without a login has no products: its list takes the name.
    """
    data = _entry(hass, msg).runtime_data
    item: dict[str, Any] = {"amount": max(1, min(99, msg["amount"]))}
    name = " ".join(msg.get("name", "").split())[:200]
    if "product_id" in msg and (data.client.has_prices or not name):
        item["product_id"] = msg["product_id"]
    elif name:
        item["name"] = name
    else:
        raise ServiceValidationError(translation_domain=DOMAIN, translation_key="empty_quick_add")
    note = await safety.async_clear_items(data.planner, [item])
    await data.shopping_list.async_add_items([item])
    connection.send_result(msg["id"], {"note": note} if note else True)


@websocket_api.websocket_command(
    {
        vol.Required("type"): "middagsro/list/clear",
        ENTRY: str,
        vol.Optional("bought_only", default=False): bool,
    }
)
@websocket_api.async_response
@_wrap
async def ws_list_clear(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Remove the items from the primary REMA list (or only those already bought)."""
    removed = await _entry(hass, msg).runtime_data.shopping_list.async_clear(msg["bought_only"])
    connection.send_result(msg["id"], {"removed": removed})


@websocket_api.websocket_command(
    {
        vol.Required("type"): "middagsro/swap/options",
        ENTRY: str,
        vol.Required("plan_id"): str,
        vol.Required("date"): str,
        # A leftovers day: a dish for that day ("day"), or for the day it is from.
        vol.Optional("leftovers", default="day"): vol.In(["day", "source"]),
        vol.Optional("vegetarian", default=False): bool,
    }
)
@websocket_api.async_response
@_wrap
async def ws_swap_options(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Three other dishes the AI suggests for a day."""
    planner = _entry(hass, msg).runtime_data.planner
    result = await async_swap_options(
        planner, msg["plan_id"], msg["date"], msg["leftovers"], msg["vegetarian"]
    )
    connection.send_result(msg["id"], result)


@websocket_api.websocket_command(
    {
        vol.Required("type"): "middagsro/swap",
        ENTRY: str,
        vol.Required("plan_id"): str,
        vol.Required("date"): str,
        vol.Required("option"): dict,
        vol.Optional("leftovers", default="day"): vol.In(["day", "source"]),
    }
)
@websocket_api.async_response
@_wrap
@_undoable
async def ws_swap(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Put the chosen dish on the day, with its shopping and recipe."""
    planner = _entry(hass, msg).runtime_data.planner
    plan = await async_swap_dish(
        planner, msg["plan_id"], msg["date"], msg["option"], msg["leftovers"]
    )
    connection.send_result(msg["id"], plan)


@websocket_api.websocket_command(
    {vol.Required("type"): "middagsro/pantry", ENTRY: str, vol.Required("plan_id"): str}
)
@websocket_api.async_response
@_wrap
async def ws_pantry(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """The basic items the plan's recipes use, which are not on the shopping list."""
    data = _entry(hass, msg).runtime_data
    plan = data.store.get_plan(msg["plan_id"])
    if plan is None:
        raise ServiceValidationError(translation_domain=DOMAIN, translation_key="plan_not_found")
    connection.send_result(msg["id"], pantry_needs(plan, data.store.settings["pantry"]))


@websocket_api.websocket_command(
    {
        vol.Required("type"): "middagsro/list/item",
        ENTRY: str,
        vol.Required("item_id"): int,
        vol.Optional("bought"): bool,
        vol.Optional("amount"): vol.All(int, vol.Range(min=1, max=99)),
        vol.Optional("delete", default=False): bool,
    }
)
@websocket_api.async_response
@_wrap
async def ws_list_item(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Tick off, change how many or delete one thing on the shop's list."""
    await _entry(hass, msg).runtime_data.shopping_list.async_change_item(
        msg["item_id"], bought=msg.get("bought"), amount=msg.get("amount"), delete=msg["delete"]
    )
    connection.send_result(msg["id"], True)


@websocket_api.websocket_command(
    {
        vol.Required("type"): "middagsro/list/empty",
        ENTRY: str,
        vol.Optional("plan_id"): vol.Any(None, str),
        vol.Optional("bought_only", default=False): bool,
        vol.Optional("dealer_id"): vol.Any(None, str),
        vol.Optional("only"): {
            vol.Optional("client_ids"): [str],
            vol.Optional("item_ids"): [int],
            vol.Optional("line_ids"): [str],
        },
    }
)
@websocket_api.async_response
@_wrap
async def ws_list_empty(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Take what is bought, or everything, off the list in every shop (or one), also where
    it was sent."""
    result = await async_empty(
        hass,
        _entry(hass, msg),
        bought_only=msg["bought_only"],
        shop=msg.get("dealer_id"),
        only=msg.get("only"),
    )
    connection.send_result(msg["id"], result)


_OFFER: dict[str | vol.Marker, Any] = {
    vol.Optional("price"): vol.Any(None, vol.Coerce(float)),
    vol.Optional("heading"): vol.Any(None, str),
    vol.Optional("offer_id"): vol.Any(None, str),
    vol.Optional("packages"): vol.Any(None, vol.All(int, vol.Range(min=1, max=99))),
}


@websocket_api.websocket_command(
    {
        vol.Required("type"): "middagsro/list/put",
        ENTRY: str,
        vol.Required("plan_id"): str,
        vol.Required("picks"): vol.All(
            [
                {
                    vol.Required("line_id"): str,
                    vol.Optional("dealer_id"): vol.Any(None, str),
                    **_OFFER,
                }
            ],
            vol.Length(min=1, max=300),
        ),
    }
)
@websocket_api.async_response
@_wrap
async def ws_list_put(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Put items from a plan's basket on the shops' lists."""
    result = await async_list(_entry(hass, msg), msg["plan_id"], msg["picks"])
    connection.send_result(msg["id"], result)


@websocket_api.websocket_command(
    {vol.Required("type"): "middagsro/list/take_back", ENTRY: str, vol.Required("plan_id"): str}
)
@websocket_api.async_response
@_wrap
async def ws_list_take_back(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Take what was put on the lists last back to the plan's basket."""
    count = await async_unlist_last(_entry(hass, msg), msg["plan_id"])
    connection.send_result(msg["id"], {"count": count})


@websocket_api.websocket_command(
    {
        vol.Required("type"): "middagsro/list/switch",
        ENTRY: str,
        vol.Required("item"): {
            vol.Optional("plan_id"): str,
            vol.Optional("line_id"): str,
            vol.Optional("client_id"): str,
            vol.Optional("item_id"): int,
        },
        vol.Required("dealer_id"): vol.Any(None, str),
        **_OFFER,
    }
)
@websocket_api.async_response
@_wrap
async def ws_list_switch(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Buy an item on a list in another shop."""
    offer = {str(key): msg.get(str(key)) for key in _OFFER}
    await async_buy_in(hass, _entry(hass, msg), msg["item"], msg["dealer_id"], offer)
    connection.send_result(msg["id"], True)


@websocket_api.websocket_command({vol.Required("type"): "middagsro/list/compare", ENTRY: str})
@websocket_api.async_response
@_wrap
async def ws_list_compare(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Which items on the lists are cheaper in another shop."""
    connection.send_result(msg["id"], await async_cheaper_on_lists(hass, _entry(hass, msg)))


@websocket_api.websocket_command(
    {
        vol.Required("type"): "middagsro/list/move",
        ENTRY: str,
        vol.Required("dealer_id"): str,
        vol.Required("to"): vol.In(["etilbud", "shop"]),
        vol.Optional("client_ids", default=list): [str],
        vol.Optional("item_ids", default=list): [int],
        vol.Optional("line_ids", default=list): [str],
    }
)
@websocket_api.async_response
@_wrap
async def ws_list_move(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Move a shop's items between its own list (or basket) and the one in eTilbudsavis."""
    result = await async_move(
        hass,
        _entry(hass, msg),
        msg["dealer_id"],
        shared=msg["to"] == "etilbud",
        client_ids=msg["client_ids"],
        item_ids=msg["item_ids"],
        line_ids=msg["line_ids"],
    )
    connection.send_result(msg["id"], result)


@websocket_api.websocket_command({vol.Required("type"): "middagsro/list/undo", ENTRY: str})
@websocket_api.async_response
@_wrap
async def ws_list_undo(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Put back what was just taken off the list."""
    await async_undo_empty(hass, _entry(hass, msg))
    connection.send_result(msg["id"], True)


@websocket_api.websocket_command(
    {vol.Required("type"): "middagsro/list/refill", ENTRY: str, vol.Required("plan_id"): str}
)
@websocket_api.async_response
@_wrap
async def ws_list_refill(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Put the plan's items back on the list after it was emptied."""
    count = await async_refill(_entry(hass, msg), msg["plan_id"])
    connection.send_result(msg["id"], {"count": count})


@websocket_api.websocket_command(
    {
        vol.Required("type"): "middagsro/plan/add",
        ENTRY: str,
        vol.Required("plan_id"): str,
        vol.Exclusive("product_id", "what"): int,
        vol.Exclusive("pantry", "what"): str,
        vol.Exclusive("name", "what"): str,
        vol.Optional("amount", default=1): int,
        vol.Optional("part", default="main"): vol.In(["main", "late"]),
        vol.Optional("listed", default=False): bool,
    }
)
@websocket_api.async_response
@_wrap
async def ws_plan_add(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Put a searched product, or a basic item the recipes use, on the plan's list."""
    planner = _entry(hass, msg).runtime_data.planner
    if "pantry" in msg:
        line = await async_add_pantry_item(planner, msg["plan_id"], msg["pantry"])
    elif "product_id" in msg:
        line = await async_add_product(
            planner, msg["plan_id"], msg["product_id"], msg["amount"], msg["part"], msg["listed"]
        )
    elif "name" in msg:
        line = await async_add_text(
            planner, msg["plan_id"], msg["name"], msg["amount"], msg["part"], msg["listed"]
        )
    else:
        raise ValueError("product_id, pantry or name is required")
    connection.send_result(msg["id"], line)


@websocket_api.websocket_command(
    {
        vol.Required("type"): "middagsro/plan/refresh",
        ENTRY: str,
        vol.Required("plan_id"): str,
        vol.Optional("unmatched", default=False): bool,
    }
)
@websocket_api.async_response
@_wrap
async def ws_plan_refresh(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Match the plan's offer items again with REMA's products and prices now."""
    planner = _entry(hass, msg).runtime_data.planner
    plan = await (
        planner.async_rematch_missing(msg["plan_id"])
        if msg["unmatched"]
        else planner.async_refresh_offers(msg["plan_id"])
    )
    connection.send_result(msg["id"], plan)


@websocket_api.websocket_command(
    {vol.Required("type"): "middagsro/plan/rematch", ENTRY: str, vol.Required("plan_id"): str}
)
@websocket_api.async_response
@_wrap
async def ws_plan_rematch(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Find every unsent item of the plan again with the matching as it is now."""
    planner = _entry(hass, msg).runtime_data.planner
    plan = await planner.async_rematch_all(msg["plan_id"])
    connection.send_result(msg["id"], plan)


@websocket_api.websocket_command(
    {vol.Required("type"): "middagsro/plan/record", ENTRY: str, vol.Required("plan_id"): str}
)
@websocket_api.async_response
@_wrap
async def ws_plan_record(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """The plan's answered items as test cases for the matcher (record.py)."""
    planner = _entry(hass, msg).runtime_data.planner
    plan = planner.store.get_plan(msg["plan_id"])
    if plan is None:
        raise ServiceValidationError(translation_domain=DOMAIN, translation_key="plan_not_found")
    connection.send_result(msg["id"], await async_record_plan(planner, plan))


@websocket_api.websocket_command({vol.Required("type"): "middagsro/links/share", ENTRY: str})
@websocket_api.async_response
@_wrap
async def ws_links_share(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """The family's chosen products, ready to share for the shared table (links.py)."""
    planner = _entry(hass, msg).runtime_data.planner
    links = family_links([*planner.store.plans, *planner.store.freezer_plans])
    connection.send_result(msg["id"], {"count": len(links), "url": share_url(planner.shop, links)})


@websocket_api.websocket_command(
    {
        vol.Required("type"): "middagsro/plan/remove",
        ENTRY: str,
        vol.Required("plan_id"): str,
        vol.Required("line_id"): str,
    }
)
@websocket_api.async_response
@_wrap
@_undoable
async def ws_plan_remove(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Take an added item off the plan's list."""
    planner = _entry(hass, msg).runtime_data.planner
    await async_remove_line(planner, msg["plan_id"], msg["line_id"])
    connection.send_result(msg["id"], True)


@websocket_api.websocket_command(
    {
        vol.Required("type"): "middagsro/day/clear",
        ENTRY: str,
        vol.Required("plan_id"): str,
        vol.Required("date"): str,
        vol.Optional("skip", default=False): bool,
    }
)
@websocket_api.async_response
@_wrap
@_undoable
async def ws_day_clear(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Delete a day's dish, or skip the day (no dinner at home)."""
    planner = _entry(hass, msg).runtime_data.planner
    plan = await async_clear_day(planner, msg["plan_id"], msg["date"], skip=msg["skip"])
    connection.send_result(msg["id"], plan)


@websocket_api.websocket_command(
    {
        vol.Required("type"): "middagsro/day/approve",
        ENTRY: str,
        vol.Required("plan_id"): str,
        vol.Required("date"): str,
        vol.Optional("dish"): vol.Any(None, str),
    }
)
@websocket_api.async_response
@_wrap
async def ws_day_approve(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Say yes to a new dish (it goes in the collection, and the list can be sent): the
    dish on the screen, never another one put on the day since (a page from before 3.2
    doesn't say which: it is asked to be loaded again)."""
    planner = _entry(hass, msg).runtime_data.planner
    if msg.get("dish") is None:
        raise ServiceValidationError(translation_domain=DOMAIN, translation_key="page_old")
    plan = await async_approve_day(planner, msg["plan_id"], msg["date"], msg["dish"])
    connection.send_result(msg["id"], plan)


@websocket_api.websocket_command(
    {
        vol.Required("type"): "middagsro/day/keep",
        ENTRY: str,
        vol.Required("plan_id"): str,
        vol.Required("date"): str,
        vol.Required("why"): [str],
        vol.Optional("dish"): vol.Any(None, str),
    }
)
@websocket_api.async_response
@_wrap
async def ws_day_keep(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Have a dinner though it has something in it the family can't have (none: not after all)."""
    planner = _entry(hass, msg).runtime_data.planner
    if msg["why"] and msg.get("dish") is None:
        raise ServiceValidationError(translation_domain=DOMAIN, translation_key="page_old")
    plan = await async_keep_day(planner, msg["plan_id"], msg["date"], msg["why"], msg.get("dish"))
    connection.send_result(msg["id"], plan)


@websocket_api.websocket_command(
    {
        vol.Required("type"): "middagsro/day/restore",
        ENTRY: str,
        vol.Required("plan_id"): str,
        vol.Required("date"): str,
    }
)
@websocket_api.async_response
@_wrap
@_undoable
async def ws_day_restore(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Take a skipped day back."""
    planner = _entry(hass, msg).runtime_data.planner
    plan = await async_restore_day(planner, msg["plan_id"], msg["date"])
    connection.send_result(msg["id"], plan)


@websocket_api.websocket_command(
    {
        vol.Required("type"): "middagsro/day/text",
        ENTRY: str,
        vol.Required("plan_id"): str,
        vol.Required("date"): str,
        vol.Required("text"): str,
    }
)
@websocket_api.async_response
@_wrap
@_undoable
async def ws_day_text(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Write a day by hand ("Spiser ude", "Skolefest")."""
    planner = _entry(hass, msg).runtime_data.planner
    plan = await async_set_day_text(planner, msg["plan_id"], msg["date"], msg["text"])
    connection.send_result(msg["id"], plan)


@websocket_api.websocket_command(
    {vol.Required("type"): "middagsro/plan/sync", ENTRY: str, vol.Required("plan_id"): str}
)
@websocket_api.async_response
@_wrap
async def ws_plan_sync(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Make the shopping list follow the plan's dinners."""
    planner = _entry(hass, msg).runtime_data.planner
    connection.send_result(msg["id"], await async_sync_plan(planner, msg["plan_id"]))


@websocket_api.websocket_command(
    {
        vol.Required("type"): "middagsro/day/leftovers",
        ENTRY: str,
        vol.Required("plan_id"): str,
        vol.Required("date"): str,
        vol.Optional("source"): vol.Any(str, None),
    }
)
@websocket_api.async_response
@_wrap
@_undoable
async def ws_day_leftovers(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Make a day a leftovers day (of the day ``source``, or the nearest before)."""
    planner = _entry(hass, msg).runtime_data.planner
    plan = await async_set_leftovers(planner, msg["plan_id"], msg["date"], msg.get("source"))
    connection.send_result(msg["id"], plan)


@websocket_api.websocket_command(
    {
        vol.Required("type"): "middagsro/day/move",
        ENTRY: str,
        vol.Required("plan_id"): str,
        vol.Required("date"): str,
        vol.Required("direction"): vol.In(["up", "down"]),
    }
)
@websocket_api.async_response
@_wrap
@_undoable
async def ws_day_move(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Swap a day's dinner with the day before or after."""
    planner = _entry(hass, msg).runtime_data.planner
    plan = await async_move_day(planner, msg["plan_id"], msg["date"], msg["direction"])
    connection.send_result(msg["id"], plan)


@websocket_api.websocket_command(
    {
        vol.Required("type"): "middagsro/day/people",
        ENTRY: str,
        vol.Required("plan_id"): str,
        vol.Required("date"): str,
        vol.Required("people"): vol.All(int, vol.Range(min=1, max=40)),
    }
)
@websocket_api.async_response
@_wrap
@_undoable
async def ws_day_people(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """How many eat on a day: its amounts and the list follow."""
    planner = _entry(hass, msg).runtime_data.planner
    plan = await async_set_people(planner, msg["plan_id"], msg["date"], msg["people"])
    connection.send_result(msg["id"], plan)


@websocket_api.websocket_command(
    {
        vol.Required("type"): "middagsro/plan/home",
        ENTRY: str,
        vol.Required("plan_id"): str,
        vol.Required("name"): str,
        vol.Required("have"): bool,
    }
)
@websocket_api.async_response
@_wrap
@_undoable
async def ws_plan_home(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """The answer to "Tjek hjemme": the family has it, or it goes on the list."""
    planner = _entry(hass, msg).runtime_data.planner
    plan = await async_say_home(planner, msg["plan_id"], msg["name"], msg["have"])
    connection.send_result(msg["id"], plan)


@websocket_api.websocket_command(
    {
        vol.Required("type"): "middagsro/plan/undo",
        ENTRY: str,
        vol.Required("plan_id"): str,
        vol.Required("token"): str,
    }
)
@websocket_api.async_response
@_wrap
async def ws_plan_undo(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Take the last change of a plan back ("Fortryd")."""
    planner = _entry(hass, msg).runtime_data.planner
    plan, recipes = await async_undo(planner, msg["plan_id"], msg["token"])
    if recipes:
        await _async_kept(planner, recipes)
    connection.send_result(msg["id"], plan)


@websocket_api.websocket_command(
    {
        vol.Required("type"): "middagsro/plan/line",
        ENTRY: str,
        vol.Required("plan_id"): str,
        vol.Required("line_id"): str,
        vol.Optional("delete", default=False): bool,
        vol.Optional("packages"): vol.Any(int, None),
        vol.Optional("product_id"): vol.Any(int, None),
        vol.Optional("bought"): bool,
    }
)
@websocket_api.async_response
@_wrap
@_undoable
async def ws_plan_line(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Delete a shopping item, change how many, or put another product on it."""
    planner = _entry(hass, msg).runtime_data.planner
    plan = await async_edit_line(
        planner,
        msg["plan_id"],
        msg["line_id"],
        delete=msg["delete"],
        packages=msg.get("packages"),
        product_id=msg.get("product_id"),
        bought=msg.get("bought"),
    )
    if msg.get("product_id") is not None:
        await _async_keep(planner, plan, msg["line_id"], chosen=True)
    connection.send_result(msg["id"], plan)


@websocket_api.websocket_command(
    {
        vol.Required("type"): "middagsro/plan/review",
        ENTRY: str,
        vol.Required("plan_id"): str,
        vol.Required("line_id"): str,
        vol.Required("action"): vol.In(
            ["keep", "unkeep", "choose", "skip", "have", "unskip", "forget"]
        ),
        vol.Optional("product_id"): vol.Any(int, None),
        # What the family saw as they said yes to something they can't have.
        vol.Optional("shown"): {vol.Required("for"): str, vol.Required("why"): [str]},
    }
)
@websocket_api.async_response
@_wrap
@_undoable
async def ws_plan_review(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """The family's answer to an uncertain shopping line."""
    planner = _entry(hass, msg).runtime_data.planner
    plan = await async_review_line(
        planner,
        msg["plan_id"],
        msg["line_id"],
        msg["action"],
        msg.get("product_id"),
        msg.get("shown"),
    )
    if msg["action"] in ("keep", "choose", "skip"):
        await _async_keep(planner, plan, msg["line_id"], chosen=msg["action"] == "choose")
    connection.send_result(msg["id"], plan)


async def _async_keep(planner: Any, plan: dict[str, Any], line_id: str, *, chosen: bool) -> None:
    """The family answered for a line: the recipes it is for keep the answer, so it is
    not asked again (``kept`` on the line says which, and can be taken back)."""
    line = next((item for item in plan["shopping"] if item.get("id") == line_id), None)
    if line is not None and note_used(planner.store, plan, line, chosen=chosen):
        await _async_kept(planner, line["kept"])


async def _async_kept(planner: Any, changed: list[dict[str, Any]]) -> None:
    for recipe_id in {k["recipe"] for k in changed}:
        recipe = find_recipe(planner.store, recipe_id)
        if recipe and recipe.get("rema_slug"):
            # One of REMA's: the family's product is kept on REMA's recipe too.
            await planner.rema_catalog.async_save_links(recipe["rema_slug"], recipe["ingredients"])
    await planner.store.async_save()
    planner._notify()


@websocket_api.websocket_command(
    {
        vol.Required("type"): "middagsro/recipes/unkeep",
        ENTRY: str,
        vol.Required("plan_id"): str,
        vol.Required("line_id"): str,
    }
)
@websocket_api.async_response
@_wrap
async def ws_recipe_unkeep(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Take back that a line's product was kept in its recipes (the line stays as it is)."""
    planner = _entry(hass, msg).runtime_data.planner
    plan = planner.store.get_plan(msg["plan_id"])
    line = next(
        (i for i in (plan or {}).get("shopping") or [] if i.get("id") == msg["line_id"]), None
    )
    if plan is None or line is None:
        raise ServiceValidationError(translation_domain=DOMAIN, translation_key="line_not_found")
    changed = list(line.get("kept") or [])
    names = undo_kept(planner.store, line)
    if changed:
        await _async_kept(planner, changed)
    connection.send_result(msg["id"], {"recipes": names})


@websocket_api.websocket_command(
    {
        vol.Required("type"): "middagsro/health",
        ENTRY: str,
        vol.Optional("plan_id"): vol.Any(str, None),
    }
)
@websocket_api.async_response
@_wrap
async def ws_health(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Nutrition, dietary advice and labels for a plan (the newest by default)."""
    data = _entry(hass, msg).runtime_data
    store = data.store
    plan = store.get_plan(msg["plan_id"]) if msg.get("plan_id") else store.latest_plan
    if plan is None:
        raise ServiceValidationError(translation_domain=DOMAIN, translation_key="no_plan")
    ids = [
        int(line["product"]["id"])
        for line in plan.get("shopping") or []
        if isinstance(line.get("product"), dict) and line["product"].get("id")
    ]
    try:
        table = await data.client.async_get_nutrition(ids)
    except RemaError:
        table = {}
    connection.send_result(msg["id"], plan_health(plan, store.settings, table))


@websocket_api.websocket_command(
    {
        vol.Required("type"): "middagsro/product/contents",
        ENTRY: str,
        vol.Required("product_id"): int,
        vol.Optional("name", default=""): vol.All(str, vol.Length(max=300)),
    }
)
@websocket_api.async_response
@_wrap
async def ws_product_contents(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """What the shop writes is in a product, in pieces with the allergens and the family's
    own marked; and which of their rules it says nothing of (empty: the shop has no text)."""
    data = _entry(hass, msg).runtime_data
    known = data.store.declarations
    number = msg["product_id"]
    await known.async_read(data.client, [{"id": number, "name": msg["name"]}])
    connection.send_result(
        msg["id"], safety.contents(known.texts.get(str(number), ""), data.store.settings)
    )


@websocket_api.websocket_command(
    {vol.Required("type"): "middagsro/nutrition", ENTRY: str, vol.Required("product_id"): int}
)
@websocket_api.async_response
@_wrap
async def ws_nutrition(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """REMA's nutrition per 100 g for one product (empty if REMA has none)."""
    client = _entry(hass, msg).runtime_data.client
    table = await client.async_get_nutrition([msg["product_id"]])
    connection.send_result(msg["id"], table.get(msg["product_id"]) or {})


@websocket_api.websocket_command(
    {
        vol.Required("type"): "middagsro/mealie/save",
        ENTRY: str,
        vol.Required("plan_id"): str,
        vol.Required("date"): str,
    }
)
@websocket_api.async_response
@_wrap
async def ws_mealie_save(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Save a day's recipe in Mealie (and put it in Mealie's calendar, if switched on)."""
    planner = _entry(hass, msg).runtime_data.planner
    plan = planner.store.get_plan(msg["plan_id"])
    day = next((d for d in plan["days"] if d["date"] == msg["date"]), None) if plan else None
    if plan is None or day is None:
        raise ServiceValidationError(translation_domain=DOMAIN, translation_key="day_not_found")
    day = cooked_day(plan, day)
    saved = await planner.mealie.async_save_recipe(day)
    day["mealie"] = saved["slug"]
    await planner.store.async_save()
    await planner.async_mealie_sync(plan)
    connection.send_result(msg["id"], saved)


@websocket_api.websocket_command({vol.Required("type"): "middagsro/mealie/recipes", ENTRY: str})
@websocket_api.async_response
@_wrap
async def ws_mealie_recipes(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """The family's recipes in Mealie (name and slug), to choose a dish for a day."""
    mealie = _entry(hass, msg).runtime_data.planner.mealie
    try:
        summaries = await mealie.async_summaries()
    except MealieError as err:
        raise HomeAssistantError(f"Mealie: {err}") from err
    connection.send_result(
        msg["id"],
        {"recipes": [{"slug": r["slug"], "name": r.get("name") or r["slug"]} for r in summaries]},
    )


@websocket_api.websocket_command(
    {vol.Required("type"): "middagsro/mealie/sync", ENTRY: str, vol.Required("plan_id"): str}
)
@websocket_api.async_response
@_wrap
async def ws_mealie_sync(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Put a plan's dinners in Mealie's calendar now."""
    planner = _entry(hass, msg).runtime_data.planner
    plan = planner.store.get_plan(msg["plan_id"])
    if plan is None:
        raise ServiceValidationError(translation_domain=DOMAIN, translation_key="plan_not_found")
    count = await planner.async_mealie_sync(plan, force=True)
    connection.send_result(msg["id"], {"count": count})


# ------------------------------------------------------------------ recipe collection


@websocket_api.websocket_command(
    {vol.Required("type"): "middagsro/recipes/get", ENTRY: str, vol.Required("recipe_id"): str}
)
@websocket_api.async_response
@_wrap
async def ws_recipe_get(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """One recipe in the collection, with ingredients and steps."""
    store = _entry(hass, msg).runtime_data.store
    recipe = find_recipe(store, msg["recipe_id"])
    if recipe is None:
        raise ServiceValidationError(translation_domain=DOMAIN, translation_key="recipe_not_found")
    connection.send_result(
        msg["id"],
        {**recipe, **_recipe_food(recipe, store)},
    )


def _recipe_food(recipe: dict[str, Any], store: RemaPlanStore) -> dict[str, list[str]]:
    """What of a recipe the family can't have ("piskefløde (mælkeallergi)"), and what they
    must read on the packages for ("mælk (pølser)")."""
    settings, declared = store.settings, store.declarations.texts
    bad = safety.recipe_conflicts(recipe, settings, declared)
    maybe: dict[str, list[str]] = {}
    for item in recipe.get("ingredients") or []:
        if isinstance(item, dict) and item.get("name"):
            texts = [{"name": text} for text in safety.side_texts(item)]
            for one in (item, *texts):
                for what in safety.look(one, settings, declared).may:
                    maybe.setdefault(what, []).append(str(item["name"]))
    may = [f"{what} ({', '.join(dict.fromkeys(names))})" for what, names in maybe.items()][:8]
    return {
        "conflicts": [f"{what} ({why})" for what, why in bad][:8],
        **({"may": may} if may else {}),
    }


@websocket_api.websocket_command(
    {
        vol.Required("type"): "middagsro/candidates",
        ENTRY: str,
        vol.Optional("start"): vol.Any(str, None),
        vol.Optional("sort", default="cheapest"): vol.In(CANDIDATE_SORTS),
    }
)
@websocket_api.async_response
@_wrap
async def ws_candidates(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """The week's dinners from the avis: ready recipes priced with its offers."""
    planner = _entry(hass, msg).runtime_data.planner
    start = parse_date(msg.get("start")) or planner.default_start()
    connection.send_result(msg["id"], await async_candidates(planner, start, msg["sort"]))


@websocket_api.websocket_command(
    {
        vol.Required("type"): "middagsro/recipes/links",
        ENTRY: str,
        vol.Required("recipe"): dict,
        vol.Optional("suggest", default=False): bool,
        # What else the shop has for the ones that are linked ("Vælg anden vare (3)").
        vol.Optional("others", default=False): bool,
    }
)
@websocket_api.async_response
@_wrap
async def ws_recipe_links(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """A recipe's ingredients and their products: kinds, what is bought and linked,
    and (suggest) products for those that have none. The recipe may be unsaved."""
    data = _entry(hass, msg).runtime_data
    # Row for row as the panel has them (also an empty row), so the answers line up.
    recipe: dict[str, Any] = {
        "ingredients": [
            {
                "name": str(item.get("name") or "")[:200],
                "amount": str(item.get("amount") or "")[:60],
                "note": str(item.get("note") or "")[:200],
                "product": item.get("product") if isinstance(item.get("product"), dict) else None,
                "link": item.get("link") if isinstance(item.get("link"), dict) else {},
                "basic": bool(item.get("basic")),
            }
            if isinstance(item, dict)
            else {"name": ""}
            for item in (msg["recipe"].get("ingredients") or [])[:80]
        ]
    }
    if msg["suggest"] or msg["others"]:
        result = await async_suggest_links(data.planner, recipe, msg["others"])
    else:
        result = recipe_links(recipe, data.store.settings["pantry"], data.planner.prices)
    connection.send_result(msg["id"], result)


@websocket_api.websocket_command(
    {vol.Required("type"): "middagsro/recipes/save", ENTRY: str, vol.Required("recipe"): dict}
)
@websocket_api.async_response
@_wrap
async def ws_recipe_save(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Add a recipe to the collection, or save changes to one."""
    data = _entry(hass, msg).runtime_data
    recipe = await async_save_recipe(data.store, stamp(msg["recipe"], data.store.shop))
    if recipe.get("rema_slug"):
        # One of REMA's: the family's products are kept on REMA's recipe too.
        await data.planner.rema_catalog.async_save_links(recipe["rema_slug"], recipe["ingredients"])
    data.planner._notify()
    connection.send_result(msg["id"], recipe)


@websocket_api.websocket_command(
    {
        vol.Required("type"): "middagsro/rema_recipes/save_links",
        ENTRY: str,
        vol.Required("slug"): str,
        vol.Required("ingredients"): list,
    }
)
@websocket_api.async_response
@_wrap
async def ws_rema_save_links(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Keep the family's products for one of REMA's recipes (not in the collection)."""
    catalog = _entry(hass, msg).runtime_data.planner.rema_catalog
    if msg["slug"] not in catalog.recipes:
        raise ServiceValidationError(translation_domain=DOMAIN, translation_key="recipe_not_found")
    await catalog.async_save_links(msg["slug"], msg["ingredients"])
    connection.send_result(msg["id"], {"ready": catalog.is_ready(catalog.recipes[msg["slug"]])})


@websocket_api.websocket_command(
    {vol.Required("type"): "middagsro/recipes/delete", ENTRY: str, vol.Required("recipe_id"): str}
)
@websocket_api.async_response
@_wrap
async def ws_recipe_delete(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Delete a recipe from the collection."""
    data = _entry(hass, msg).runtime_data
    await async_delete_recipe(data.store, msg["recipe_id"])
    data.planner._notify()
    connection.send_result(msg["id"])


@websocket_api.websocket_command(
    {
        vol.Required("type"): "middagsro/recipes/rate",
        ENTRY: str,
        vol.Required("recipe_id"): str,
        vol.Required("action"): vol.In(ACTIONS),
    }
)
@websocket_api.async_response
@_wrap
async def ws_recipe_rate(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """👍, 👎 or ❤️ a recipe (pressing again takes it back)."""
    data = _entry(hass, msg).runtime_data
    recipe = await async_rate(data.store, msg["recipe_id"], msg["action"])
    data.planner._notify()
    connection.send_result(msg["id"], recipe)


@websocket_api.websocket_command(
    {
        vol.Required("type"): "middagsro/recipes/rate_day",
        ENTRY: str,
        vol.Required("plan_id"): str,
        vol.Required("date"): str,
        vol.Required("action"): vol.In(ACTIONS),
    }
)
@websocket_api.async_response
@_wrap
async def ws_recipe_rate_day(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """👍, 👎 or ❤️ a dinner in a plan: it goes in the recipe collection."""
    planner = _entry(hass, msg).runtime_data.planner
    recipe = await async_rate_day(planner, msg["plan_id"], msg["date"], msg["action"])
    connection.send_result(msg["id"], recipe)


@websocket_api.websocket_command(
    {
        vol.Required("type"): "middagsro/sites/search",
        ENTRY: str,
        vol.Required("query"): str,
        vol.Optional("offset", default=0): vol.All(int, vol.Range(min=0, max=1000)),
        # Other sites than the chosen ones (to try a site before choosing it).
        vol.Optional("sites"): [vol.In(SITES)],
    }
)
@websocket_api.async_response
@_wrap
async def ws_sites_search(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Search the family's recipe sites."""
    planner = _entry(hass, msg).runtime_data.planner
    sites = msg.get("sites") or planner.store.settings["recipe_sites"]
    results = (
        await planner.sites.async_search(sites, msg["query"], offset=msg["offset"]) if sites else []
    )
    connection.send_result(msg["id"], {"results": results, "more": len(results) == PAGE_OF_HITS})


@websocket_api.websocket_command(
    {vol.Required("type"): "middagsro/sites/recipe", ENTRY: str, vol.Required("url"): str}
)
@websocket_api.async_response
@_wrap
async def ws_sites_recipe(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """A recipe from one of the sites, to look over and save (not saved yet)."""
    planner = _entry(hass, msg).runtime_data.planner
    if site_of(msg["url"]) is None:
        raise ServiceValidationError(translation_domain=DOMAIN, translation_key="recipe_bad_link")
    # One the family has already is shown as they have it, with their products.
    mine = next((r for r in planner.store.recipes if r.get("url") == msg["url"]), None)
    if mine is not None:
        connection.send_result(
            msg["id"],
            {**mine, **_recipe_food(mine, planner.store)},
        )
        return
    recipe = await planner.sites.async_recipe(msg["url"], lambda page: async_extract(planner, page))
    if recipe is None:
        raise ServiceValidationError(
            translation_domain=DOMAIN, translation_key="recipe_not_on_page"
        )
    connection.send_result(
        msg["id"],
        {**recipe, **_recipe_food(recipe, planner.store)},
    )


@websocket_api.websocket_command(
    {
        vol.Required("type"): "middagsro/recipes/scan",
        ENTRY: str,
        vol.Required("photos"): vol.All([str], vol.Length(min=1, max=4)),
    }
)
@websocket_api.async_response
@_wrap
async def ws_recipe_scan(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Read the recipe in photos of cookbook pages; saved when the family has looked it over."""
    planner = _entry(hass, msg).runtime_data.planner
    connection.send_result(msg["id"], await async_scan(planner, msg["photos"]))


@websocket_api.websocket_command(
    {vol.Required("type"): "middagsro/recipes/import", ENTRY: str, vol.Required("url"): str}
)
@websocket_api.async_response
@_wrap
async def ws_recipe_import(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Read the recipe behind a link; it is saved when the family has looked it over."""
    planner = _entry(hass, msg).runtime_data.planner
    connection.send_result(msg["id"], await async_import(planner, msg["url"]))


@websocket_api.websocket_command(
    {
        vol.Required("type"): "middagsro/recipes/plan",
        ENTRY: str,
        vol.Required("recipe_id"): str,
        vol.Required("plan_id"): str,
        vol.Required("date"): str,
    }
)
@websocket_api.async_response
@_wrap
@_undoable
async def ws_recipe_plan(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Put a recipe from the collection on a day of a plan (its items go on the list)."""
    planner = _entry(hass, msg).runtime_data.planner
    recipe = find_recipe(planner.store, msg["recipe_id"])
    if recipe is None:
        raise ServiceValidationError(translation_domain=DOMAIN, translation_key="recipe_not_found")
    option = {
        "dish": recipe["name"],
        "type": recipe["type"],
        "active_minutes": recipe["active_minutes"],
        "total_minutes": recipe["total_minutes"],
        "recipe_id": recipe["id"],
    }
    plan = await async_swap_dish(planner, msg["plan_id"], msg["date"], option)
    connection.send_result(msg["id"], plan)


# ------------------------------------------------------------------ other chains


@websocket_api.websocket_command({vol.Required("type"): "middagsro/chains", ENTRY: str})
@websocket_api.async_response
@_wrap
async def ws_chains(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """The chains that can be chosen, with their logos."""
    planner = _entry(hass, msg).runtime_data.planner
    dealers = await planner.chains.async_dealers()
    connection.send_result(msg["id"], {"chains": list(dealers.values())})


@websocket_api.websocket_command(
    {
        vol.Required("type"): "middagsro/chains/offers",
        ENTRY: str,
        vol.Required("dealer_id"): vol.In(list(SHOPS)),
        vol.Optional("force", default=False): bool,
    }
)
@websocket_api.async_response
@_wrap
async def ws_chain_offers(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """A chain's food offers."""
    planner = _entry(hass, msg).runtime_data.planner
    try:
        offers = await planner.chains.async_offers(msg["dealer_id"], msg["force"])
    except ChainError as err:
        raise HomeAssistantError(str(err)) from err
    connection.send_result(msg["id"], {"dealer_id": msg["dealer_id"], "offers": offers})


@websocket_api.websocket_command(
    {vol.Required("type"): "middagsro/chains/compare", ENTRY: str, vol.Required("plan_id"): str}
)
@websocket_api.async_response
@_wrap
async def ws_chain_compare(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Where the plan's items are cheaper than at REMA this week."""
    planner = _entry(hass, msg).runtime_data.planner
    connection.send_result(msg["id"], await async_compare(planner, msg["plan_id"]))


@websocket_api.websocket_command(
    {
        vol.Required("type"): "middagsro/chains/products",
        ENTRY: str,
        vol.Required("products"): [dict],
        vol.Optional("date"): vol.Any(None, str),
    }
)
@websocket_api.async_response
@_wrap
async def ws_chain_products(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Which of some REMA products are cheaper in another chain on a day (default today)."""
    planner = _entry(hass, msg).runtime_data.planner
    day = parse_date(msg.get("date")) or dt_util.now().date()
    found = await async_compare_products(planner, msg["products"], day)
    connection.send_result(msg["id"], {"products": found})


@websocket_api.websocket_command(
    {
        vol.Required("type"): "middagsro/chains/move",
        ENTRY: str,
        vol.Required("plan_id"): str,
        vol.Required("line_id"): str,
        vol.Required("dealer_id"): vol.Any(None, vol.In(list(SHOPS))),
        vol.Optional("price"): vol.Any(None, vol.Coerce(float)),
        vol.Optional("heading"): vol.Any(None, str),
        vol.Optional("offer_id"): vol.Any(None, str),
    }
)
@websocket_api.async_response
@_wrap
async def ws_chain_move(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Buy an item in another shop instead (or back at REMA)."""
    planner = _entry(hass, msg).runtime_data.planner
    plan = await async_move_line(
        planner,
        msg["plan_id"],
        msg["line_id"],
        msg["dealer_id"],
        msg.get("price"),
        msg.get("heading"),
        msg.get("offer_id"),
    )
    connection.send_result(msg["id"], plan)


@websocket_api.websocket_command(
    {
        vol.Required("type"): "middagsro/chains/add",
        ENTRY: str,
        vol.Required("plan_id"): str,
        vol.Required("offer"): dict,
    }
)
@websocket_api.async_response
@_wrap
async def ws_chain_add(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Put another chain's offer on that shop's list."""
    planner = _entry(hass, msg).runtime_data.planner
    connection.send_result(msg["id"], await async_add_offer(planner, msg["plan_id"], msg["offer"]))


@websocket_api.websocket_command(
    {
        vol.Required("type"): "middagsro/chains/line",
        ENTRY: str,
        vol.Required("plan_id"): str,
        vol.Required("line_id"): str,
        vol.Optional("bought"): bool,
        vol.Optional("packages"): vol.All(int, vol.Range(min=1, max=99)),
        vol.Optional("delete", default=False): bool,
    }
)
@websocket_api.async_response
@_wrap
@_undoable
async def ws_chain_line(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Tick off, change how many or delete an item on a shop's list."""
    planner = _entry(hass, msg).runtime_data.planner
    plan = await async_chain_line(
        planner,
        msg["plan_id"],
        msg["line_id"],
        bought=msg.get("bought"),
        packages=msg.get("packages"),
        delete=msg["delete"],
    )
    connection.send_result(msg["id"], plan)


@websocket_api.websocket_command(
    {
        vol.Required("type"): "middagsro/chains/send",
        ENTRY: str,
        vol.Required("plan_id"): str,
        vol.Required("dealer_id"): vol.In(list(SHOPS)),
        vol.Required("line_ids"): [str],
    }
)
@websocket_api.async_response
@_wrap
async def ws_chain_send(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Put another shop's items in that shop's own app or basket (never orders)."""
    result = await async_to_shop(
        hass, _entry(hass, msg), msg["plan_id"], msg["dealer_id"], msg["line_ids"]
    )
    connection.send_result(msg["id"], result)


@websocket_api.websocket_command(
    {
        vol.Required("type"): "middagsro/chains/clear",
        ENTRY: str,
        vol.Required("plan_id"): str,
        vol.Required("dealer_id"): vol.In(list(SHOPS)),
    }
)
@websocket_api.async_response
@_wrap
async def ws_chain_clear(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Empty a shop's basket: the ticked-off items are bought."""
    planner = _entry(hass, msg).runtime_data.planner
    plan = await async_clear_chain(planner, msg["plan_id"], msg["dealer_id"])
    connection.send_result(msg["id"], plan)


@websocket_api.websocket_command(
    {vol.Required("type"): "middagsro/search/everywhere", ENTRY: str, vol.Required("query"): str}
)
@websocket_api.async_response
@_wrap
async def ws_search_everywhere(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """A product at REMA and in the chosen chains' offers, cheapest marked."""
    planner = _entry(hass, msg).runtime_data.planner
    connection.send_result(msg["id"], await async_search_everywhere(planner, msg["query"]))


@websocket_api.websocket_command(
    {
        vol.Required("type"): "middagsro/chains/rema_add",
        ENTRY: str,
        vol.Required("offer"): dict,
        vol.Optional("plan_id"): vol.Any(None, str),
        vol.Optional("listed", default=False): bool,
    }
)
@websocket_api.async_response
@_wrap
async def ws_rema_offer_add(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Put an offer from REMA's avis on the plan's list (or the REMA list)."""
    planner = _entry(hass, msg).runtime_data.planner
    result = await async_add_rema_offer(planner, msg["offer"], msg.get("plan_id"), msg["listed"])
    connection.send_result(msg["id"], result)


# ------------------------------------------------------------------ watch list


@websocket_api.websocket_command({vol.Required("type"): "middagsro/watch", ENTRY: str})
@websocket_api.async_response
@_wrap
async def ws_watch(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """The watch list with the offers in REMA and the chosen chains."""
    data = _entry(hass, msg).runtime_data
    connection.send_result(
        msg["id"],
        {
            "items": await async_watch_deals(data.planner),
            "notify": data.store.settings["watch_notify"],
            "targets": notify_targets(hass),
        },
    )


@websocket_api.websocket_command(
    {vol.Required("type"): "middagsro/watch/toggle", ENTRY: str, vol.Required("item"): dict}
)
@websocket_api.async_response
@_wrap
async def ws_watch_toggle(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Watch a product or a text, or stop watching it."""
    store = _entry(hass, msg).runtime_data.store
    watched = await async_watch_toggle(store, msg["item"])
    connection.send_result(msg["id"], {"watched": watched, "watch": store.watch})


@websocket_api.websocket_command(
    {
        vol.Required("type"): "middagsro/favorites/own",
        ENTRY: str,
        vol.Required("product"): dict,
        vol.Optional("add", default=True): bool,
    }
)
@websocket_api.async_response
@_wrap
async def ws_own_favorite(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Add a REMA product to the family's own favourites, or remove it."""
    store = _entry(hass, msg).runtime_data.store
    connection.send_result(msg["id"], await async_own_favorite(store, msg["product"], msg["add"]))


@websocket_api.websocket_command({vol.Required("type"): "middagsro/watch/check", ENTRY: str})
@websocket_api.async_response
@_wrap
async def ws_watch_check(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Look for watched items on offer now, and tell about the new ones."""
    told = await async_watch_check(_entry(hass, msg).runtime_data.planner)
    connection.send_result(msg["id"], {"told": told})


# ------------------------------------------------------------------ REMA's recipes


@websocket_api.websocket_command(
    {
        vol.Required("type"): "middagsro/rema_recipes/list",
        ENTRY: str,
        vol.Optional("tag"): vol.Any(str, None),
        vol.Optional("sort", default="popular"): vol.In(["popular", "newest"]),
        vol.Optional("page", default=1): vol.All(int, vol.Range(min=1, max=100)),
        vol.Optional("query"): vol.Any(str, None),
    }
)
@websocket_api.async_response
@_wrap
async def ws_rema_recipes(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """A page of REMA 1000's recipes: in a category, all of them, or a search."""
    planner = _entry(hass, msg).runtime_data.planner
    result = await planner.rema_recipes.async_list(
        msg.get("tag"), msg["sort"], msg["page"], msg.get("query")
    )
    connection.send_result(msg["id"], {**result, "tags": REMA_TAGS})


@websocket_api.websocket_command(
    {vol.Required("type"): "middagsro/rema_recipes/get", ENTRY: str, vol.Required("slug"): str}
)
@websocket_api.async_response
@_wrap
async def ws_rema_recipe(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """One of REMA's recipes, ready to look over and save (not saved yet)."""
    planner = _entry(hass, msg).runtime_data.planner
    connection.send_result(msg["id"], await planner.rema_recipes.async_get(msg["slug"]))


@websocket_api.websocket_command(
    {
        vol.Required("type"): "middagsro/rema_recipes/plan",
        ENTRY: str,
        vol.Required("slug"): str,
        vol.Required("plan_id"): str,
        vol.Required("date"): str,
    }
)
@websocket_api.async_response
@_wrap
@_undoable
async def ws_rema_recipe_plan(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Put a REMA recipe on a day: it is saved in the collection, and its items go on the list."""
    planner = _entry(hass, msg).runtime_data.planner
    recipe = await async_save_recipe(
        planner.store, await planner.rema_recipes.async_get(msg["slug"])
    )
    option = {
        "dish": recipe["name"],
        "type": recipe["type"],
        "active_minutes": recipe["active_minutes"],
        "total_minutes": recipe["total_minutes"],
        "recipe_id": recipe["id"],
    }
    plan = await async_swap_dish(planner, msg["plan_id"], msg["date"], option)
    connection.send_result(msg["id"], plan)


@callback
# ------------------------------------------------------------------ the food budget


@websocket_api.websocket_command({vol.Required("type"): "middagsro/budget", ENTRY: str})
@websocket_api.async_response
@_wrap
async def ws_budget(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """The food budget: the week, the month, the weeks and the year, and the purchases."""
    connection.send_result(msg["id"], budget_summary(_entry(hass, msg).runtime_data.store))


_PURCHASE: dict[Any, Any] = {
    vol.Optional("amount"): vol.Any(int, float, str),
    vol.Optional("date"): vol.Any(str, None),
    vol.Optional("store"): vol.Any(str, None),
    vol.Optional("note"): vol.Any(str, None),
}


@websocket_api.websocket_command(
    {vol.Required("type"): "middagsro/purchases/add", ENTRY: str, **_PURCHASE}
)
@websocket_api.async_response
@_wrap
async def ws_purchase_add(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Book a purchase against the food budget."""
    planner = _entry(hass, msg).runtime_data.planner
    raw = {key: msg[key] for key in ("amount", "date", "store", "note") if msg.get(key) is not None}
    connection.send_result(msg["id"], await async_budget_book(planner, raw))


@websocket_api.websocket_command(
    {
        vol.Required("type"): "middagsro/purchases/edit",
        ENTRY: str,
        vol.Required("purchase_id"): str,
        **_PURCHASE,
    }
)
@websocket_api.async_response
@_wrap
async def ws_purchase_edit(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Change a purchase."""
    data = _entry(hass, msg).runtime_data
    raw = {key: msg[key] for key in ("amount", "date", "store", "note") if msg.get(key) is not None}
    await async_purchase_edit(data.store, msg["purchase_id"], raw)
    data.planner._notify()
    connection.send_result(msg["id"], budget_summary(data.store))


@websocket_api.websocket_command(
    {
        vol.Required("type"): "middagsro/purchases/delete",
        ENTRY: str,
        vol.Required("purchase_id"): str,
    }
)
@websocket_api.async_response
@_wrap
async def ws_purchase_delete(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Remove a purchase."""
    data = _entry(hass, msg).runtime_data
    await async_purchase_delete(data.store, msg["purchase_id"])
    data.planner._notify()
    connection.send_result(msg["id"], budget_summary(data.store))


@websocket_api.websocket_command(
    {
        vol.Required("type"): "middagsro/inventory/edit",
        ENTRY: str,
        vol.Optional("item_id"): vol.Any(str, None),
        vol.Required("name"): str,
        vol.Required("amount"): vol.Coerce(float),
        vol.Required("unit"): vol.In(["g", "kg", "ml", "l", "stk"]),
        vol.Optional("place"): vol.Any(str, None),
        vol.Optional("best_before"): vol.Any(str, None),
    }
)
@websocket_api.async_response
@_wrap
async def ws_inventory_edit(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Save an actual quantity, never an unlimited pantry item."""
    _entry(hass, msg)
    await inventory(hass).async_edit(
        msg.get("item_id"),
        msg["name"],
        msg["amount"],
        msg["unit"],
        msg.get("place") or "",
        msg.get("best_before"),
    )
    for loaded in hass.config_entries.async_loaded_entries(DOMAIN):
        loaded.runtime_data.planner._notify()
    connection.send_result(msg["id"], True)


@websocket_api.websocket_command(
    {vol.Required("type"): "middagsro/inventory/delete", ENTRY: str, vol.Required("item_id"): str}
)
@websocket_api.async_response
@_wrap
async def ws_inventory_delete(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    _entry(hass, msg)
    await inventory(hass).async_delete(msg["item_id"])
    for loaded in hass.config_entries.async_loaded_entries(DOMAIN):
        loaded.runtime_data.planner._notify()
    connection.send_result(msg["id"], True)


@websocket_api.websocket_command(
    {
        vol.Required("type"): "middagsro/inventory/consume",
        ENTRY: str,
        vol.Required("plan_id"): str,
        vol.Optional("group_id"): str,
        vol.Optional("item_ids"): [str],
    }
)
@websocket_api.async_response
@_wrap
async def ws_inventory_consume(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    entry = _entry(hass, msg)
    plan = entry.runtime_data.store.get_plan(msg["plan_id"])
    if plan is None:
        raise ValueError("Madplanen findes ikke længere.")
    await inventory(hass).async_consume(plan, msg.get("group_id"), msg.get("item_ids"))
    for loaded in hass.config_entries.async_loaded_entries(DOMAIN):
        loaded.runtime_data.planner._notify()
    connection.send_result(msg["id"], True)


@websocket_api.websocket_command(
    {
        vol.Required("type"): "middagsro/inventory/surplus",
        ENTRY: str,
        vol.Required("plan_id"): str,
        vol.Optional("apply", default=False): bool,
    }
)
@websocket_api.async_response
@_wrap
async def ws_inventory_surplus(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """What the plan's packages leave over; with apply, put it in the pantry (once)."""
    entry = _entry(hass, msg)
    store = entry.runtime_data.store
    plan = store.get_plan(msg["plan_id"])
    if plan is None:
        raise ValueError("Madplanen findes ikke længere.")
    items = surplus(plan)
    if msg["apply"]:
        if plan.get("pantry_stocked"):
            raise ValueError("Overskuddet fra denne madplan er allerede lagt i spisekammeret.")
        for item in items:
            await inventory(hass).async_add(item["name"], item["amount"], item["unit"])
        plan["pantry_stocked"] = dt_util.now().isoformat()
        await store.async_save()
        for loaded in hass.config_entries.async_loaded_entries(DOMAIN):
            loaded.runtime_data.planner._notify()
    connection.send_result(msg["id"], {"items": items, "stocked": plan.get("pantry_stocked")})


@websocket_api.websocket_command(
    {
        vol.Required("type"): "middagsro/line/left",
        ENTRY: str,
        vol.Required("plan_id"): str,
        vol.Required("line_id"): str,
        vol.Required("left"): vol.All(vol.Coerce(float), vol.Range(min=0, max=100000)),
    }
)
@websocket_api.async_response
@_wrap
async def ws_line_left(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """How much of a weekly item is left: only the rest is bought."""
    planner = _entry(hass, msg).runtime_data.planner
    connection.send_result(
        msg["id"], await async_set_left(planner, msg["plan_id"], msg["line_id"], msg["left"])
    )


# ------------------------------------------------------------------ webshops and images


@websocket_api.websocket_command(
    {
        vol.Required("type"): "middagsro/baskets/compare",
        ENTRY: str,
        vol.Optional("plan_id"): vol.Any(None, str),
    }
)
@websocket_api.async_response
@_wrap
async def ws_baskets_compare(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """A plan's items (without one: what is on the shops' lists) here and in the other
    installed webshops (Nemlig.com, Bilka ToGo)."""
    entry = _entry(hass, msg)
    plan_id = msg.get("plan_id")
    plan = (
        entry.runtime_data.store.get_plan(plan_id)
        if plan_id
        else {"id": None, "shopping": list_lines(hass, entry)}
    )
    if plan is None:
        raise ValueError("Madplanen findes ikke længere. Genindlæs siden og prøv igen.")
    connection.send_result(msg["id"], await async_baskets_compare(hass, entry, plan))


@websocket_api.websocket_command(
    {
        vol.Required("type"): "middagsro/baskets/transfer",
        ENTRY: str,
        vol.Required("target_entry_id"): str,
        vol.Required("items"): vol.All(
            [{vol.Required("product_id"): int, vol.Optional("packages", default=1): int}],
            vol.Length(max=100),
        ),
    }
)
@websocket_api.async_response
@_wrap
async def ws_baskets_transfer(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Put the found products in that webshop's basket (never orders)."""
    entry = _entry(hass, msg)
    connection.send_result(
        msg["id"], await async_baskets_transfer(hass, entry, msg["target_entry_id"], msg["items"])
    )


_IMAGES = f"{DOMAIN}_item_products"


@websocket_api.websocket_command(
    {
        vol.Required("type"): "middagsro/items/images",
        ENTRY: str,
        vol.Optional("names", default=list): vol.All([str], vol.Length(max=40)),
        vol.Optional("ids", default=list): vol.All([int], vol.Length(max=40)),
        vol.Optional("products", default=False): bool,
    }
)
@websocket_api.async_response
@_wrap
async def ws_item_images(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """A picture for receipt lines (by name, from REMA's search; kept while HA runs).

    With ``ids`` the answer is a picture per product id instead: for items on the
    shop's list that came without one (added in the shop's own app).

    With ``products`` the answer is the matched product itself (id, name, image,
    price), so the panel can put a receipt line straight on the list.
    """
    client = _entry(hass, msg).runtime_data.client
    cache: dict[str, dict[str, Any] | None] = hass.data.setdefault(_IMAGES, {})
    gate = asyncio.Semaphore(4)

    async def one(name: str) -> None:
        if name in cache:
            return
        async with gate:
            try:
                products = await client.async_search_products(name, 1)
            except (RemaError, HomeAssistantError, TimeoutError, OSError):
                return
        hit = products[0] if products else None
        cache[name] = (
            {"id": hit.id, "name": hit.name, "image": hit.image, "price": hit.price}
            if hit
            else None
        )

    if msg["ids"]:
        # Items on the shop's list that came without a picture: the product by its id.
        ids = [pid for pid in dict.fromkeys(msg["ids"]) if f"#{pid}" not in cache]
        if ids:
            try:
                products = await client.async_get_products(ids)
            except (RemaError, HomeAssistantError, TimeoutError, OSError):
                products = []
            got = {p.id: p.image for p in products}
            for pid in ids:
                if pid in got:
                    cache[f"#{pid}"] = {"image": got[pid]}
        connection.send_result(
            msg["id"],
            {str(pid): (cache.get(f"#{pid}") or {}).get("image") for pid in msg["ids"]},
        )
        return
    names = list(dict.fromkeys(n.strip() for n in msg["names"] if n.strip()))
    await asyncio.gather(*(one(name) for name in names))
    found = {name: cache.get(name) for name in names}
    if msg["products"]:
        connection.send_result(msg["id"], found)
        return
    connection.send_result(
        msg["id"], {name: (hit or {}).get("image") for name, hit in found.items()}
    )


def async_register_websocket(hass: HomeAssistant) -> None:
    """Register the panel's commands."""
    for command in (
        ws_state,
        ws_baskets_compare,
        ws_baskets_transfer,
        ws_item_images,
        ws_inventory_edit,
        ws_inventory_delete,
        ws_inventory_consume,
        ws_inventory_surplus,
        ws_line_left,
        ws_notice_seen,
        ws_plan,
        ws_receipt,
        ws_receipt_login_add,
        ws_receipt_login_remove,
        ws_etilbud_code,
        ws_etilbud_login,
        ws_etilbud_lists,
        ws_etilbud_choose,
        ws_etilbud_logout,
        ws_etilbud_remove,
        ws_etilbud_refresh,
        ws_etilbud_send,
        ws_etilbud_tick,
        ws_etilbud_item,
        ws_etilbud_add,
        ws_list_item,
        ws_list_empty,
        ws_list_compare,
        ws_list_move,
        ws_list_put,
        ws_list_switch,
        ws_list_take_back,
        ws_list_undo,
        ws_list_refill,
        ws_chain_send,
        ws_settings,
        ws_store_switch,
        ws_store_ask,
        ws_note,
        ws_favorite_save,
        ws_favorite_delete,
        ws_generate,
        ws_plan_update,
        ws_freezer_generate,
        ws_freezer_portions,
        ws_send,
        ws_recipe,
        ws_plan_delete,
        ws_search,
        ws_favorites,
        ws_list_add,
        ws_list_clear,
        ws_swap_options,
        ws_swap,
        ws_pantry,
        ws_plan_add,
        ws_plan_remove,
        ws_plan_refresh,
        ws_day_clear,
        ws_day_restore,
        ws_day_approve,
        ws_day_keep,
        ws_allergies_read,
        ws_day_text,
        ws_day_leftovers,
        ws_plan_sync,
        ws_day_move,
        ws_recipe_scan,
        ws_recipe_unkeep,
        ws_sites_search,
        ws_sites_recipe,
        ws_mealie_recipes,
        ws_day_people,
        ws_plan_home,
        ws_plan_undo,
        ws_plan_line,
        ws_plan_review,
        ws_plan_rematch,
        ws_plan_record,
        ws_links_share,
        ws_health,
        ws_nutrition,
        ws_product_contents,
        ws_mealie_save,
        ws_mealie_sync,
        ws_recipe_get,
        ws_recipe_links,
        ws_candidates,
        ws_recipe_save,
        ws_rema_save_links,
        ws_recipe_delete,
        ws_recipe_rate,
        ws_recipe_rate_day,
        ws_recipe_import,
        ws_recipe_plan,
        ws_chains,
        ws_chain_offers,
        ws_chain_compare,
        ws_chain_products,
        ws_chain_move,
        ws_chain_add,
        ws_chain_line,
        ws_chain_clear,
        ws_search_everywhere,
        ws_rema_offer_add,
        ws_rema_recipes,
        ws_rema_recipe,
        ws_watch,
        ws_watch_toggle,
        ws_own_favorite,
        ws_watch_check,
        ws_rema_recipe_plan,
        ws_budget,
        ws_purchase_add,
        ws_purchase_edit,
        ws_purchase_delete,
        ws_subscribe,
        ws_plan_report,
    ):
        websocket_api.async_register_command(hass, command)
