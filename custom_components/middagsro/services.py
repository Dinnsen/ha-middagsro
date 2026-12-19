"""Actions (services) for REMA 1000."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from homeassistant.core import (
    HomeAssistant,
    ServiceCall,
    ServiceResponse,
    SupportsResponse,
    callback,
)
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import config_validation as cv

from .api import RemaError
from .budget import async_book
from .const import (
    ATTR_AMOUNT,
    ATTR_CATALOG,
    ATTR_CONFIG_ENTRY_ID,
    ATTR_ITEMS,
    ATTR_LIMIT,
    ATTR_NAME,
    ATTR_PRODUCT_ID,
    ATTR_QUERY,
    ATTR_SINCE,
    DOMAIN,
    SERVICE_ADD_ITEMS,
    SERVICE_ADD_TO_PANTRY,
    SERVICE_GENERATE_MEAL_PLAN,
    SERVICE_GET_OFFERS,
    SERVICE_GET_RECEIPTS,
    SERVICE_REGISTER_PURCHASE,
    SERVICE_SEARCH_PRODUCTS,
    SERVICE_SEND_MEAL_PLAN,
)
from .coordinator import RemaConfigEntry
from .inventory import PLACES, inventory
from .mealplan import parse_date
from .safety import async_clear_items
from .schema import vol


def _ensure_list(value: Any) -> list[Any]:
    """Accept a single item as a list of one."""
    if value is None:
        return []
    return value if isinstance(value, list) else [value]


def _product_or_name(value: dict[str, Any]) -> dict[str, Any]:
    """Each item needs a product_id or a name."""
    if not value.get(ATTR_PRODUCT_ID) and not value.get(ATTR_NAME):
        raise vol.Invalid("Each item needs product_id or name")
    return value


_ITEM_SCHEMA = vol.All(
    vol.Schema(
        {
            vol.Optional(ATTR_PRODUCT_ID): vol.Coerce(int),
            vol.Optional(ATTR_NAME): cv.string,
            vol.Optional(ATTR_AMOUNT, default=1): vol.All(
                vol.Coerce(int), vol.Range(min=1, max=99)
            ),
        }
    ),
    _product_or_name,
)

SEARCH_SCHEMA = vol.Schema(
    {
        vol.Optional(ATTR_CONFIG_ENTRY_ID): cv.string,
        vol.Required(ATTR_QUERY): cv.string,
        vol.Optional(ATTR_LIMIT, default=10): vol.All(vol.Coerce(int), vol.Range(min=1, max=100)),
    }
)
ADD_SCHEMA = vol.Schema(
    {
        vol.Optional(ATTR_CONFIG_ENTRY_ID): cv.string,
        vol.Required(ATTR_ITEMS): vol.All(_ensure_list, [_ITEM_SCHEMA]),
    }
)
GENERATE_SCHEMA = vol.Schema(
    {
        vol.Optional(ATTR_CONFIG_ENTRY_ID): cv.string,
        vol.Optional("start_date"): cv.string,
        vol.Optional("send", default=False): cv.boolean,
    }
)
SEND_SCHEMA = vol.Schema(
    {
        vol.Optional(ATTR_CONFIG_ENTRY_ID): cv.string,
        vol.Optional("plan_id"): cv.string,
        vol.Optional("part", default="main"): vol.In(["main", "late", "all"]),
    }
)
PURCHASE_SCHEMA = vol.Schema(
    {
        vol.Optional(ATTR_CONFIG_ENTRY_ID): cv.string,
        # A number, or text as a card payment shows it ("600,00 kr."): checked when booked.
        vol.Required(ATTR_AMOUNT): vol.Any(vol.Coerce(float), cv.string),
        vol.Optional("store"): cv.string,
        vol.Optional("date"): cv.string,
        vol.Optional("note"): cv.string,
    }
)
PANTRY_SCHEMA = vol.Schema(
    {
        vol.Required(ATTR_NAME): cv.string,
        vol.Required(ATTR_AMOUNT): vol.All(vol.Coerce(float), vol.Range(min=0.001, max=100000)),
        vol.Optional("unit", default="stk"): vol.In(["g", "kg", "ml", "l", "stk"]),
        vol.Optional("place"): vol.In(PLACES),
        vol.Optional("best_before"): cv.string,
    }
)
RECEIPTS_SCHEMA = vol.Schema(
    {
        vol.Optional(ATTR_CONFIG_ENTRY_ID): cv.string,
        vol.Optional(ATTR_LIMIT, default=20): vol.All(vol.Coerce(int), vol.Range(min=1, max=200)),
        vol.Optional(ATTR_SINCE): cv.string,
    }
)

OFFERS_SCHEMA = vol.Schema(
    {
        vol.Optional(ATTR_CONFIG_ENTRY_ID): cv.string,
        vol.Optional(ATTR_CATALOG, default="current"): vol.In(["current", "upcoming"]),
    }
)


def _get_entry(hass: HomeAssistant, call: ServiceCall) -> RemaConfigEntry:
    """Find the loaded config entry a call is meant for."""
    entries: list[RemaConfigEntry] = hass.config_entries.async_loaded_entries(DOMAIN)
    if entry_id := call.data.get(ATTR_CONFIG_ENTRY_ID):
        for entry in entries:
            if entry.entry_id == entry_id:
                return entry
        raise ServiceValidationError(translation_domain=DOMAIN, translation_key="entry_not_found")
    if len(entries) == 1:
        return entries[0]
    raise ServiceValidationError(
        translation_domain=DOMAIN,
        translation_key="entry_required" if entries else "entry_not_found",
    )


def _error(err: RemaError) -> HomeAssistantError:
    return HomeAssistantError(
        translation_domain=DOMAIN,
        translation_key="update_failed",
        translation_placeholders={"error": str(err)},
    )


@callback
def async_setup_services(hass: HomeAssistant) -> None:
    """Register the REMA 1000 actions."""

    async def search_products(call: ServiceCall) -> ServiceResponse:
        entry = _get_entry(hass, call)
        try:
            products = await entry.runtime_data.client.async_search_products(
                call.data[ATTR_QUERY], call.data[ATTR_LIMIT]
            )
        except RemaError as err:
            raise _error(err) from err
        return {"products": [product.as_dict() for product in products]}

    async def add_items(call: ServiceCall) -> ServiceResponse:
        entry = _get_entry(hass, call)
        items: list[dict[str, Any]] = call.data[ATTR_ITEMS]
        planner = entry.runtime_data.planner
        try:
            note = await async_clear_items(planner, items)
            await entry.runtime_data.shopping_list.async_add_items(items)
        except RemaError as err:
            raise _error(err) from err
        if note:
            # An automation put it there: nobody saw what it has in it, so it is told.
            await planner.async_warn("Sat på listen af en automatisering", f"{note}.")
        return {"note": note} if call.return_response else None

    async def get_offers(call: ServiceCall) -> ServiceResponse:
        entry = _get_entry(hass, call)
        data = entry.runtime_data.offers.data
        catalog = None
        if data:
            catalog = data.current if call.data[ATTR_CATALOG] == "current" else data.upcoming
        if catalog is None:
            return {"catalog": None, "offers": []}
        try:
            offers = await entry.runtime_data.client.async_get_offers(catalog.id)
        except RemaError as err:
            raise _error(err) from err
        return {
            "catalog": {
                "id": catalog.id,
                "label": catalog.label,
                "valid_from": catalog.valid_from.isoformat() if catalog.valid_from else None,
                "valid_to": catalog.valid_to.isoformat() if catalog.valid_to else None,
            },
            "offers": [offer.as_dict() for offer in offers],
        }

    hass.services.async_register(
        DOMAIN,
        SERVICE_SEARCH_PRODUCTS,
        search_products,
        schema=SEARCH_SCHEMA,
        supports_response=SupportsResponse.ONLY,
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_ADD_ITEMS,
        add_items,
        schema=ADD_SCHEMA,
        supports_response=SupportsResponse.OPTIONAL,
    )

    async def generate_meal_plan(call: ServiceCall) -> None:
        entry = _get_entry(hass, call)
        entry.runtime_data.planner.async_start_generation(
            parse_date(call.data.get("start_date")), send=call.data["send"]
        )

    async def send_meal_plan(call: ServiceCall) -> None:
        entry = _get_entry(hass, call)
        try:
            await entry.runtime_data.planner.async_send(call.data.get("plan_id"), call.data["part"])
        except RemaError as err:
            raise _error(err) from err

    hass.services.async_register(
        DOMAIN, SERVICE_GENERATE_MEAL_PLAN, generate_meal_plan, schema=GENERATE_SCHEMA
    )
    hass.services.async_register(DOMAIN, SERVICE_SEND_MEAL_PLAN, send_meal_plan, schema=SEND_SCHEMA)
    hass.services.async_register(
        DOMAIN,
        SERVICE_GET_OFFERS,
        get_offers,
        schema=OFFERS_SCHEMA,
        supports_response=SupportsResponse.ONLY,
    )

    async def register_purchase(call: ServiceCall) -> ServiceResponse:
        """Book a purchase (from a phone's shortcut, a card payment or a voice command)."""
        entry = _get_entry(hass, call)
        raw = {key: call.data[key] for key in ("store", "date", "note") if call.data.get(key)}
        data = await async_book(
            entry.runtime_data.planner,
            {**raw, "amount": call.data[ATTR_AMOUNT], "source": "action"},
        )
        week, month = data["week"], data["month"]
        return {
            "week_left": week["remaining"],
            "week_spent": week["spent"],
            "week_available": week["available"],
            "week_planned": week["planned"],
            "month_spent": month["spent"],
            "month_forecast": month["forecast"],
        }

    hass.services.async_register(
        DOMAIN,
        SERVICE_REGISTER_PURCHASE,
        register_purchase,
        schema=PURCHASE_SCHEMA,
        supports_response=SupportsResponse.OPTIONAL,
    )

    async def get_receipts(call: ServiceCall) -> ServiceResponse:
        """Return the account's digital receipts (kvitteringer), newest first."""
        entry = _get_entry(hass, call)
        if entry.runtime_data.receipts is None:
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="receipts_rema_only"
            )
        since: datetime | None = None
        if raw := call.data.get(ATTR_SINCE):
            try:
                since = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
            except ValueError as err:
                raise ServiceValidationError(
                    translation_domain=DOMAIN, translation_key="bad_since"
                ) from err
            if since.tzinfo is None:
                since = since.replace(tzinfo=UTC)
        try:
            receipts = await entry.runtime_data.client.async_get_receipts(
                since=since, limit=call.data[ATTR_LIMIT]
            )
        except RemaError as err:
            raise _error(err) from err
        return {"receipts": [receipt.as_dict() for receipt in receipts]}

    hass.services.async_register(
        DOMAIN,
        SERVICE_GET_RECEIPTS,
        get_receipts,
        schema=RECEIPTS_SCHEMA,
        supports_response=SupportsResponse.ONLY,
    )

    async def add_to_pantry(call: ServiceCall) -> ServiceResponse:
        """Put something in the pantry ("vi har 2 peberfrugter"), added to what is there."""
        try:
            item = await inventory(hass).async_add(
                call.data[ATTR_NAME],
                call.data[ATTR_AMOUNT],
                call.data["unit"],
                call.data.get("place") or "",
                call.data.get("best_before"),
            )
        except ValueError as err:
            raise ServiceValidationError(str(err)) from err
        for loaded in hass.config_entries.async_loaded_entries(DOMAIN):
            loaded.runtime_data.planner._notify()
        return {"name": item["name"], "amount": item["amount"], "unit": item["unit"]}

    hass.services.async_register(
        DOMAIN,
        SERVICE_ADD_TO_PANTRY,
        add_to_pantry,
        schema=PANTRY_SCHEMA,
        supports_response=SupportsResponse.OPTIONAL,
    )
