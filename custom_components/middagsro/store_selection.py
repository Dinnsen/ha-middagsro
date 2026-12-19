"""Select an installed shop and optionally carry a plan across accounts."""

from __future__ import annotations

import asyncio
from contextlib import AsyncExitStack
import copy
import logging
from typing import Any
import uuid

from homeassistant.core import HomeAssistant
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import DOMAIN
from .coordinator import RemaConfigEntry
from .matching import plan_total
from .storage import MAX_PLANS

_LOGGER = logging.getLogger(__name__)
SIGNAL = f"{DOMAIN}_selected_store_changed"
_KEY = f"{DOMAIN}_store_selection"
_FAMILY = (
    "household",
    "portion_percent",
    "allergies",
    "allergies_other",
    "peanuts_ok",
    "avoid",
    "avoid_other",
    "wishes",
    "rules",
    "pantry",
)


class StoreSelection:
    """Household-wide default for the panel/cards, independent of credentials."""

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass
        self.store: Store[dict[str, Any]] = Store(hass, 1, f"{DOMAIN}.store_selection")
        self.data: dict[str, Any] = {}
        self.lock = asyncio.Lock()

    async def async_load(self) -> None:
        self.data = await self.store.async_load() or {}

    @property
    def preference(self) -> str:
        value = self.data.get("plan_action", "ask")
        return str(value) if value in ("copy", "new") else "ask"


def selection(hass: HomeAssistant) -> StoreSelection:
    """One selector shared by all configured shop accounts."""
    if _KEY not in hass.data:
        hass.data[_KEY] = StoreSelection(hass)
    result: StoreSelection = hass.data[_KEY]
    return result


def family_of(settings: dict[str, Any]) -> dict[str, Any]:
    """What the settings say about the family, not the shop: who eats, what they can't
    have or avoid, their wishes and rules."""
    return {key: copy.deepcopy(settings[key]) for key in _FAMILY if key in settings}


def _stores(hass: HomeAssistant, but: str) -> list[tuple[str, Any]]:
    """The other shops' stores that are set up: (entry id, store)."""
    return [
        (entry.entry_id, store)
        for entry in hass.config_entries.async_loaded_entries(DOMAIN)
        if entry.entry_id != but
        and (store := getattr(getattr(entry, "runtime_data", None), "store", None)) is not None
    ]


async def async_share_family(
    hass: HomeAssistant, entry_id: str, settings: dict[str, Any], at: str = ""
) -> None:
    """The family is one, whichever shop it plans and sends for: what one shop's settings
    now say about it is every shop's (each through its own settings, so what was chosen
    before a new allergy waits for a yes there too). A shop left behind never plans or
    sends by old allergies. ``at``: when it was said (RemaPlanStore.family_at). Each shop
    keeps its own time with its own save, so a power cut or a failed write in between
    can't bring an older family back: at a start the newest wins (async_join_family)."""
    family = family_of(settings)
    await _async_remember(hass, family, at)
    for _other, store in _stores(hass, entry_id):
        if {key: store.settings.get(key) for key in family} != family:
            try:
                await store.async_set_settings(
                    {**store.settings, **family}, share=False, family_at=at
                )
            except Exception:
                _LOGGER.exception("The family could not be saved for another shop")


def newer_than(hass: HomeAssistant, own: str) -> str:
    """The time a family is said now: later than any time said before, also when two saves
    come within the clock's resolution (or the clock went back)."""
    now = dt_util.utcnow().isoformat()
    last = max(own or "", str(selection(hass).data.get("family_at") or ""))
    return now if now > last else last + "+"


async def _async_remember(hass: HomeAssistant, family: dict[str, Any], at: str) -> None:
    """The family as last saved, beside the shops, with its time: a shop that loads while
    the others are down (or before them) still gets the newest family."""
    chosen = selection(hass)
    if (chosen.data.get("family"), chosen.data.get("family_at")) == (family, at):
        return
    chosen.data = {**chosen.data, "family": copy.deepcopy(family), "family_at": at}
    try:
        await chosen.store.async_save(chosen.data)
    except Exception:
        _LOGGER.exception("The family could not be saved beside the shops")


async def async_join_family(hass: HomeAssistant, entry_id: str, store: Any) -> None:
    """A shop set up (at a start, and once more when it is ready): every shop gets the
    newest family any of them, or the copy beside them, was saved with. With no time
    anywhere (stores from before 3.2): the chosen shop's family, the one the panel shows
    (with none chosen: the first installed)."""
    others = dict(_stores(hass, entry_id))
    saved = selection(hass).data
    shops = {entry_id: store, **others}
    old = [key for key, each in shops.items() if getattr(each, "family_old", False)]
    if old:
        # Written by an older Middagsro since (a step back from the beta): what it says is
        # newer than any time kept, but not how new. The chosen shop's, if it is one of them.
        chosen = saved.get("entry_id")
        source = shops[chosen if chosen in old else entry_id if entry_id in old else old[0]]
        family, at = family_of(source.settings), newer_than(hass, "")
        for each in shops.values():
            each.family_old = False
            await each.async_set_settings({**each.settings, **family}, share=False, family_at=at)
        await _async_remember(hass, family, at)
        return
    found: list[tuple[str, dict[str, Any]]] = [
        (str(getattr(store, "family_at", "") or ""), family_of(store.settings)),
        *(
            (str(getattr(other, "family_at", "") or ""), family_of(other.settings))
            for other in others.values()
        ),
    ]
    if isinstance(saved.get("family"), dict) and saved.get("family_at"):
        found.append((str(saved["family_at"]), copy.deepcopy(saved["family"])))
    at, family = max(found, key=lambda pair: pair[0])
    if not at:
        if not others:
            return
        entries = [entry.entry_id for entry in hass.config_entries.async_entries(DOMAIN)]
        chosen = saved.get("entry_id")
        chosen = chosen if chosen in entries else next(iter(entries), None)
        if chosen == entry_id:
            family = family_of(store.settings)
        elif chosen in others:
            family = family_of(others[chosen].settings)
        else:
            return
    for each in [store, *others.values()]:
        if {key: each.settings.get(key) for key in family} != family:
            await each.async_set_settings({**each.settings, **family}, share=False, family_at=at)
    if at:
        await _async_remember(hass, family, at)


def selected_entry(hass: HomeAssistant, entries: list[RemaConfigEntry]) -> RemaConfigEntry:
    """Fall back safely when the selected account was removed or is not loaded."""
    active = selection(hass).data.get("entry_id")
    return next((entry for entry in entries if entry.entry_id == active), entries[0])


async def _copy_plan(
    source: RemaConfigEntry, target: RemaConfigEntry, plan_id: str | None
) -> dict[str, Any] | None:
    old = (
        source.runtime_data.store.get_plan(plan_id)
        if plan_id
        else source.runtime_data.store.latest_plan
    )
    if old is None:
        if plan_id:
            raise ValueError("Madplanen findes ikke længere. Genindlæs siden og prøv igen.")
        return None
    plan = copy.deepcopy(old)
    # Keep plan/line identities across accounts. Existing receipts remain valid,
    # and returning to a shop must not forget items already sent there.
    existing = target.runtime_data.store.get_plan(plan["id"])
    sent = {line["id"]: line for line in (existing or {}).get("shopping", []) if line.get("sent")}
    for line in plan["shopping"]:
        was_sent = line.get("sent") or sent.get(line["id"], {}).get("sent")
        if (line.get("etilbud") or {}).get("on"):
            # Another shop's item that is on the list in eTilbudsavis: not bought twice.
            was_sent = was_sent or dt_util.now().isoformat()
        for key in (
            "product",
            "product_id",
            "offer",
            "offer_name",
            "avis_item",
            "price_source",
            "buy_at",
            "buy_from",
            "bilka_price_store",
            "on_list",
            "listed",
            "home_packages",
            "sent",
            "sent_amount",
            "recipe_product",
            "prefer",
        ):
            line.pop(key, None)
        if not line.get("have"):
            line.pop("skipped", None)
        if was_sent:
            line["sent"] = was_sent
        line["must_have"] = False  # resolve by ingredient/amount, never by another shop's SKU
        line["recipe"] = True
        line["offer"] = None
    for key in (
        "last_sent",
        "last_listed",
        "sent_at",
        "late_sent_at",
        "missing_products",
        "bilka_rematch",
        "refreshed_at",
    ):
        plan.pop(key, None)
    plan.update(status="draft", catalog=None, over_budget=False)
    # A saved recipe's identifier is account-local. Carry referenced recipes only;
    # never overwrite an independently edited recipe in the destination account.
    copied_recipes = []
    mapping: dict[str, str] = {}
    for day in plan.get("days", []):
        rid = day.get("recipe_id")
        if not rid:
            continue
        if rid not in mapping:
            recipe = next((r for r in source.runtime_data.store.recipes if r["id"] == rid), None)
            if recipe:
                recipe = copy.deepcopy(recipe)
                for ingredient in recipe.get("ingredients", []):
                    ingredient.pop("product", None)
                equivalent = next(
                    (
                        r
                        for r in target.runtime_data.store.recipes
                        if {k: v for k, v in r.items() if k != "id"}
                        == {k: v for k, v in recipe.items() if k != "id"}
                    ),
                    None,
                )
                recipe["id"] = equivalent["id"] if equivalent else uuid.uuid4().hex[:12]
                mapping[rid] = recipe["id"]
                if not equivalent:
                    copied_recipes.append(recipe)
        day["recipe_id"] = mapping.get(rid)
    await target.runtime_data.planner._async_price_lines(plan["shopping"], [])
    plan["total"] = plan_total(plan["shopping"])
    plan["over_budget"] = bool(plan.get("budget")) and plan["total"] > plan["budget"]
    return {"plan": plan, "recipes": copied_recipes}


async def async_switch(
    hass: HomeAssistant,
    source: RemaConfigEntry,
    target: RemaConfigEntry,
    action: str,
    remember: bool,
    plan_id: str | None,
) -> None:
    """Prepare completely before selecting the new shop. Never writes to a cart."""
    manager = selection(hass)
    async with manager.lock, AsyncExitStack() as stack:
        if source.entry_id == target.entry_id:
            return
        for entry in sorted((source, target), key=lambda entry: entry.entry_id):
            await stack.enter_async_context(entry.runtime_data.planner._send_lock)
            if entry.runtime_data.planner.generating:
                raise ValueError("Vent til madplanen er færdig, før du skifter butik.")
        store = target.runtime_data.store
        previous_settings = copy.deepcopy(store.settings)
        previous_plans, previous_freezer, previous_recipes = (
            store.plans[:],
            store.freezer_plans[:],
            store.recipes[:],
        )
        store.settings = {
            **store.settings,
            **{key: copy.deepcopy(source.runtime_data.store.settings[key]) for key in _FAMILY},
        }
        try:
            copied = await _copy_plan(source, target, plan_id) if action == "copy" else None
            if copied:
                plan = copied["plan"]
                plans = store.freezer_plans if plan.get("kind") == "freezer" else store.plans
                plans[:] = [p for p in plans if p["id"] != plan["id"]]
                plans.insert(0, plan)
                del plans[MAX_PLANS:]
                store.recipes.extend(copied["recipes"])
            await store.async_save()
        except BaseException:
            store.settings = previous_settings
            store.plans, store.freezer_plans, store.recipes = (
                previous_plans,
                previous_freezer,
                previous_recipes,
            )
            raise
        data = {
            **manager.data,
            "entry_id": target.entry_id,
            "plan_action": action if remember else "ask",
            "start_new": not copied,
            "previous_plan_id": (store.latest_plan or {}).get("id"),
            "copied_plan_id": copied["plan"]["id"] if copied else None,
        }
        await manager.store.async_save(data)
        manager.data = data
        target.runtime_data.planner._notify()
        async_dispatcher_send(hass, SIGNAL)
