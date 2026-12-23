"""Middagsro: meal plans, recipes and REMA 1000 shopping in Home Assistant."""

from __future__ import annotations

import asyncio
from contextlib import suppress
from datetime import date, datetime, timedelta
import logging
from typing import Any

from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import CONF_EMAIL, CONF_PASSWORD, Platform
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import (
    ConfigEntryAuthFailed,
    ConfigEntryError,
    ConfigEntryNotReady,
    HomeAssistantError,
)
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.aiohttp_client import async_create_clientsession
from homeassistant.helpers.event import async_call_later, async_track_time_interval
from homeassistant.helpers.storage import Store
from homeassistant.helpers.typing import ConfigType

from .api import TJEK_DEALER_ID, Catalog, RemaAuthError, RemaClient, RemaError, is_offer_avis
from .bilka import BILKA_ID
from .bilka_cart import CONF_PICKUP
from .budget import async_sync_receipts
from .const import CONF_LOGIN_HELPER, CONF_REMA_SESSION, CONF_SESSION, DOMAIN, STORAGE_VERSION
from .coordinator import (
    RemaConfigEntry,
    RemaOffersCoordinator,
    RemaReceiptsCoordinator,
    RemaRuntimeData,
    RemaShoppingListCoordinator,
)
from .etilbud import etilbud_list
from .favorites import FavoriteOffers
from .inventory import inventory
from .kept_links import prepare as prepare_links, refresh_rema
from .login_helper import browser_app_code, browser_login
from .mealplan import MealPlanner, signal_plans_updated
from .migrate import async_migrate
from .nemlig import NEMLIG_ID, new_session_kwargs
from .panel import async_register_panel, async_unregister_panel
from .phone import async_flush as async_flush_phone
from .services import async_setup_services
from .sites import STORES as RECIPE_STORES
from .storage import STORE_VERSION, RemaPlanStore, StoreLostError
from .store_client import REMA, BilkaStoreClient, NemligStoreClient, StoreClient, store_of
from .store_selection import selection
from .watch import CHECK_EVERY as WATCH_CHECK_EVERY, async_check as async_watch_check
from .websocket import async_register_websocket

_LOGGER = logging.getLogger(__name__)
_SEND_WAIT = 30
LIST_RETRY_EVERY = timedelta(minutes=20)

PLATFORMS: list[Platform] = [
    Platform.BUTTON,
    Platform.CALENDAR,
    Platform.SENSOR,
    Platform.TEXT,
    Platform.TODO,
]

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Set up the actions and the panel's websocket commands."""
    await selection(hass).async_load()
    await inventory(hass).async_load()
    async_setup_services(hass)
    async_register_websocket(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: RemaConfigEntry) -> bool:
    """Set up Middagsro for a REMA 1000 account, or for another shop (no login)."""
    await async_migrate(hass, entry)
    # Own session so the login cookies of this account are kept apart.
    store_id = store_of(entry.data)
    session = async_create_clientsession(
        hass, **(new_session_kwargs() if store_id == NEMLIG_ID else {})
    )
    client: RemaClient

    @callback
    def keep_session(saved: dict[str, str]) -> None:
        """Keep the shop's session in the entry in the password's place."""
        data = {key: value for key, value in entry.data.items() if key != CONF_PASSWORD}
        hass.config_entries.async_update_entry(entry, data={**data, CONF_SESSION: saved})

    @callback
    def keep_rema(saved: dict[str, Any]) -> None:
        """Keep REMA 1000's session beside the password (the helper may need it again)."""
        hass.config_entries.async_update_entry(entry, data={**entry.data, CONF_REMA_SESSION: saved})

    if store_id == REMA:
        client = RemaClient(
            session,
            entry.data[CONF_EMAIL],
            entry.data[CONF_PASSWORD],
            entry.data.get(CONF_REMA_SESSION),
            keep_rema,
            browser_login(hass, entry.data.get(CONF_LOGIN_HELPER)),
            browser_app_code(hass, entry.data.get(CONF_LOGIN_HELPER)),
        )
    elif store_id == BILKA_ID:
        client = BilkaStoreClient(
            hass,
            session,
            entry.entry_id,
            entry.data.get(CONF_EMAIL, ""),
            entry.data.get(CONF_PASSWORD, ""),
            entry.data.get(CONF_PICKUP, ""),
            entry.data.get(CONF_SESSION),
            keep_session,
        )
    elif store_id == NEMLIG_ID:
        client = NemligStoreClient(
            hass,
            session,
            entry.entry_id,
            entry.data[CONF_EMAIL],
            entry.data.get(CONF_PASSWORD, ""),
            entry.data.get(CONF_SESSION),
            keep_session,
        )
    else:
        client = StoreClient(hass, session, entry.entry_id, store_id)
    try:
        await client.async_login()
    except RemaAuthError as err:
        raise ConfigEntryAuthFailed(
            translation_domain=DOMAIN,
            translation_key="auth_failed",
            translation_placeholders={"email": entry.data[CONF_EMAIL]},
        ) from err
    except RemaError as err:
        raise ConfigEntryNotReady(
            translation_domain=DOMAIN,
            translation_key="cannot_connect",
            translation_placeholders={"error": str(err)},
        ) from err

    # The shop's id on Tjek: what the family said yes to is kept by shop and product.
    store = RemaPlanStore(hass, entry.entry_id, getattr(client, "dealer_id", TJEK_DEALER_ID))
    try:
        await store.async_load()
    except StoreLostError as err:
        raise ConfigEntryError(translation_domain=DOMAIN, translation_key="store_lost") from err
    store.prices = client.has_prices

    shopping_list = RemaShoppingListCoordinator(hass, entry, client)
    offers = RemaOffersCoordinator(hass, entry, client)
    await shopping_list.async_config_entry_first_refresh()
    # Offers come from a third party (Tjek); don't block setup if it fails.
    await offers.async_refresh()
    # Digital receipts are a REMA-only extra from the Scan Selv backend; never
    # block setup on them (the backend may refuse the webshop token).
    receipts: RemaReceiptsCoordinator | None = None
    if store_id == REMA:
        receipts = RemaReceiptsCoordinator(hass, entry, client)
        await receipts.async_load_logins()
        await receipts.async_refresh()

    def catalogs() -> tuple[Catalog | None, ...]:
        """The current avis, the next one, and the others with offers of their own."""
        data = offers.data
        if not data:
            return (None, None)
        shown = {c.id for c in (data.current, data.upcoming) if c}
        return (
            data.current,
            data.upcoming,
            *(c for c in data.catalogs if c.id not in shown and is_offer_avis(c)),
        )

    async def _mirror(items: list[dict[str, Any]]) -> None:
        """Copy what was put on the list to the family's own to-do list, if chosen."""
        target = str(store.settings.get("ha_todo_entity") or "")
        if not target or hass.states.get(target) is None:
            return
        for item in items:
            name = str(item.get("name") or "").strip()
            amount = int(item.get("amount") or 1)
            if not name:
                continue
            try:
                await hass.services.async_call(
                    "todo",
                    "add_item",
                    {"item": f"{amount} x {name}" if amount > 1 else name},
                    target={"entity_id": target},
                    blocking=True,
                )
            except HomeAssistantError as err:
                _LOGGER.warning("Could not put %s on %s: %s", name, target, err)
                return

    if store_id != REMA:
        shopping_list.mirror = _mirror

    planner = MealPlanner(
        hass,
        entry.entry_id,
        client,
        store,
        catalogs,
        shopping_list.async_add_items,
        shopping_list.async_take_items,
    )
    store.shop = planner.shop
    prepare_links(store, planner.shop)
    if store_id == BILKA_ID and entry.data.get("bilka_rematch"):
        # Keep history intact; old product matches must be checked before send.
        for plan in [*store.plans, *store.freezer_plans]:
            plan["bilka_rematch"] = True
        await store.async_save()
        updated = dict(entry.data)
        updated.pop("bilka_rematch", None)
        hass.config_entries.async_update_entry(entry, data=updated)
    entry.runtime_data = RemaRuntimeData(
        client=client,
        shopping_list=shopping_list,
        offers=offers,
        store=store,
        planner=planner,
        favorite_offers=FavoriteOffers(client),
        receipts=receipts,
    )

    async def _async_book_receipts() -> None:
        """Book new digital receipts into the food budget, if the family chose to."""
        if receipts is None or receipts.data is None:
            return
        if not store.settings.get("book_receipts") or not store.settings.get("monthly_budget"):
            return
        raw_since = store.settings.get("book_receipts_since")
        since: date | None = None
        if raw_since:
            try:
                since = date.fromisoformat(str(raw_since)[:10])
            except ValueError:
                since = None
        try:
            added = await async_sync_receipts(store, receipts.data, since=since)
        except HomeAssistantError as err:
            _LOGGER.warning("Could not book receipts into the budget: %s", err)
            return
        if added:
            planner._notify()  # the budget's sensors and the panel follow

    if receipts is not None:

        @callback
        def _receipts_updated() -> None:
            hass.async_create_task(_async_book_receipts())

        entry.async_on_unload(receipts.async_add_listener(_receipts_updated))
        await _async_book_receipts()

    @callback
    def _offers_updated() -> None:
        if offers.data:
            planner.async_check_auto_generate(offers.data.upcoming)

    entry.async_on_unload(offers.async_add_listener(_offers_updated))
    entry.async_on_unload(planner.async_cancel)
    # REMA's own recipes, read slowly into Home Assistant (rema_catalog.py).
    await planner.rema_catalog.async_load()
    planner.rema_catalog.refreshed = lambda fresh: refresh_rema(store, fresh)
    planner.rema_catalog.async_start()
    entry.async_on_unload(planner.rema_catalog.async_stop)

    # The watch list: every few hours, tell about watched items that came on offer.
    async def _check_watch(_now: datetime) -> None:
        try:
            await async_watch_check(planner)
        except (HomeAssistantError, RemaError, ValueError, TypeError, KeyError) as err:
            _LOGGER.debug("The watch list was not checked: %s", err)

    entry.async_on_unload(async_track_time_interval(hass, _check_watch, WATCH_CHECK_EVERY))

    # The message centre: what the quiet hours held back is sent when they end.
    async def _flush_held(now: datetime) -> None:
        await async_flush_phone(planner, now)

    entry.async_on_unload(async_track_time_interval(hass, _flush_held, timedelta(minutes=1)))

    # What a shop didn't take off or put on (it didn't answer) is tried again.
    async def _retry_lists(_now: datetime) -> None:
        await planner.async_retry_lists()

    entry.async_on_unload(async_track_time_interval(hass, _retry_lists, LIST_RETRY_EVERY))
    # Also soon after a start: a household saved just before the power went (storage.py).
    entry.async_on_unload(async_call_later(hass, 90, _retry_lists))
    entry.async_on_unload(async_call_later(hass, 120, _check_watch))
    # Saved in another shop while this one was starting (its first refresh waits for the
    # network): it takes the newest family before anything is sent (store_selection).
    from .store_selection import async_join_family  # noqa: PLC0415

    await async_join_family(hass, entry.entry_id, store)
    planner.async_restore_sends()
    entry.async_create_task(hass, planner.async_name_sent(), eager_start=False)
    await planner.async_tell_interrupted()
    # The shared list in eTilbudsavis, if the family has logged in there (etilbud.py).
    await etilbud_list(hass).async_load()
    entry.async_on_unload(
        etilbud_list(hass).async_attach(entry.entry_id, signal_plans_updated(entry.entry_id))
    )

    # The panel first: forwarding the platforms is the last thing that may fail.
    await async_register_panel(hass)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    _offers_updated()

    async def _join_again(_now: Any = None) -> None:
        if entry.state is ConfigEntryState.LOADED:
            await async_join_family(hass, entry.entry_id, store)

    await async_join_family(hass, entry.entry_id, store)  # a save in between
    entry.async_on_unload(async_call_later(hass, 1, _join_again))
    return True


async def async_remove_entry(hass: HomeAssistant, entry: RemaConfigEntry) -> None:
    """Remove the account's stored plans and offers when the account is removed."""
    for name, version in (
        ("mealplans", STORE_VERSION),
        ("catalogs", STORAGE_VERSION),
        ("receipts", STORAGE_VERSION),
        ("receipt_logins", STORAGE_VERSION),
        ("list", 1),
        ("bilka_transfers", 1),
        ("nemlig_transfers", 1),
        ("rema_recipes", 1),
        ("broken", 1),
        ("known", 1),
        ("declarations", 1),
    ):
        await Store(hass, version, f"{DOMAIN}.{entry.entry_id}.{name}").async_remove()
    if not hass.config_entries.async_entries(DOMAIN):
        await etilbud_list(hass).async_remove()
        for name in RECIPE_STORES:
            await Store(hass, 1, f"{DOMAIN}.{name}").async_remove()


async def async_unload_entry(hass: HomeAssistant, entry: RemaConfigEntry) -> bool:
    """Unload a config entry."""
    with suppress(TimeoutError):
        # A send on its way is finished first, or nobody knows what got there.
        async with asyncio.timeout(_SEND_WAIT), entry.runtime_data.planner._send_lock:
            pass
    entry.runtime_data.store.declarations.stop()
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded and not [
        e for e in hass.config_entries.async_loaded_entries(DOMAIN) if e.entry_id != entry.entry_id
    ]:
        async_unregister_panel(hass)
    return unloaded
