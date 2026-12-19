"""The family's shared shopping list in eTilbudsavis: items over, ticks and changes back.

A list in eTilbudsavis can be shared with people who don't use Home Assistant. The
family logs in with a code sent by e-mail and picks one list. From then on a plan's
items can be sent there, each under its shop and with its offer, and what happens to
them there (ticked, another amount) is read back.

Every item Middagsro adds carries an id of its own (``line["etilbud"]["id"]``, the
list's ``clientId``). It is made before the item is sent and looked for before it is
sent again, so a lost answer never puts an item on the list twice. The last state both
sides agreed on is kept next to it, so the side that changed since is the one followed.
Only items Middagsro added itself are ever changed or taken off; the family's own are
only ticked, and only when somebody ticks them here.

eTilbudsavis has no public API for this: these are the calls its own website makes, and
they can change. Nothing here runs until the family has logged in.
"""

from __future__ import annotations

import asyncio
import base64
from collections.abc import Coroutine, Iterable, Iterator
from contextlib import AsyncExitStack, suppress
from datetime import UTC, datetime, timedelta
import json
import logging
import time
from typing import TYPE_CHECKING, Any
from urllib.parse import quote, unquote
import uuid

import aiohttp

from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.aiohttp_client import async_create_clientsession
from homeassistant.helpers.debounce import Debouncer
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.event import async_call_later, async_track_time_interval
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .amounts import to_base
from .api import RemaError, parse_time
from .chains import SHOPS, ChainError, as_offer, query_words, runs_on, text_has
from .const import DOMAIN
from .errors import _invalid
from .safety import async_clear, async_clear_items, sent_name
from .store_selection import selected_entry

if TYPE_CHECKING:
    from collections.abc import Mapping

    from .coordinator import RemaConfigEntry
    from .mealplan import MealPlanner

_LOGGER = logging.getLogger(__name__)

BASE = "https://etilbudsavis.dk"
# The website's own key: the same for everybody, and not a login.
WEB_KEY = "152000596c6e45d9983eab0c14afebea"
COOKIE = "tjek-session"
TIMEOUT = aiohttp.ClientTimeout(total=20)
STORAGE_KEY = f"{DOMAIN}.etilbud"
POLL_SECONDS = 300
FIRST_SECONDS = 5
FRESH_SECONDS = 30  # opening the page again within this doesn't read the list again
DEBOUNCE = 2.0
NOTE_SEP = " · "
MAX_NAME = 250
MAX_COUNT = 99
_KEEP_MOVES = 200  # moves to eTilbudsavis remembered, for a new try
MAX_LOOKUPS = 20  # offers whose products are looked up for one item
_KEY = f"{DOMAIN}_etilbud"

# Where a line's item is once it has left the list here (``leave``).
SHOP = "shop"  # moved to the shop's own list or basket: still sent, and followed there
NOWHERE = "nowhere"  # taken off because the plan doesn't want it: not sent any more
# The family took it off here itself, or it stays on a list Middagsro doesn't follow any
# more: it still counts as sent, but Middagsro never takes it off a shop's list
# (``etilbud_left``): what is there now is the family's own.
FAMILY = "family"
_NOTED = {"taken": SHOP, "off": NOWHERE}  # ``removing`` as 3.2's betas noted it


class EtilbudError(HomeAssistantError):
    """eTilbudsavis could not be reached, or answered something else than expected."""


class EtilbudAuthError(EtilbudError):
    """The login is wrong or has run out."""


class EtilbudRejectedError(EtilbudError):
    """eTilbudsavis said no to the request itself (so nothing was changed)."""


# ------------------------------------------------------------------ the website's calls


class EtilbudClient:
    """The calls eTilbudsavis' website makes for a login and its shopping lists."""

    def __init__(self, session: aiohttp.ClientSession, token: str | None = None) -> None:
        """Initialize, with the token of an earlier login if there is one."""
        self._session = session
        self.token = token

    async def async_send_code(self, email: str) -> str:
        """Have a one-time code sent by e-mail; returns the id to confirm it with."""
        data = await self._async_post("/api/auth-otp-initialize", {"email": email}, login=True)
        otp_id = data.get("otpId") if isinstance(data, dict) else None
        if not otp_id:
            raise EtilbudError("eTilbudsavis sendte ingen kode. Prøv igen om lidt.")
        return str(otp_id)

    async def async_confirm_code(self, otp_id: str, code: str) -> None:
        """Log in with the code from the e-mail."""
        try:
            data = await self._async_post(
                "/api/auth-otp-finalize", {"otpId": otp_id, "otp": code}, login=True
            )
        except EtilbudRejectedError as err:
            raise EtilbudAuthError("Koden passer ikke. Prøv igen, eller få en ny kode.") from err
        token = data.get("token") if isinstance(data, dict) else None
        if not token:
            raise EtilbudAuthError("Koden passer ikke. Prøv igen, eller få en ny kode.")
        self.token = str(token)

    async def async_lists(self) -> list[dict[str, Any]]:
        """The account's lists, also those others shared with it, as {id, name}."""
        return [
            {"id": int(row["id"]), "name": str(row.get("name") or "Indkøbsliste")}
            for row in await self._async_query("shoppingLists", {})
            if _is_int(row.get("id"))
        ]

    async def async_items(self, list_id: int) -> list[dict[str, Any]]:
        """What is on a list."""
        rows = await self._async_query("shoppingListItems", {"shoppingListId": list_id})
        return [item for row in rows if (item := _item(row)) is not None]

    async def async_add(self, list_id: int, item: dict[str, Any]) -> None:
        """Put an item on a list."""
        await self._async_post(
            "/api/shopping-list-add-item", {"shoppingListId": list_id, "item": item}
        )

    async def async_update(self, list_id: int, client_id: str, ticked: bool, count: int) -> None:
        """Tick an item on or off, and set how many."""
        now = datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")
        item = {"clientId": client_id, "ticked": ticked, "count": count, "updatedAt": now}
        await self._async_post(
            "/api/shopping-list-update-item", {"shoppingListId": list_id, "item": item}
        )

    async def async_remove(self, list_id: int, item_id: int) -> None:
        """Take an item off a list."""
        await self._async_post(
            "/api/shopping-list-remove-item", {"shoppingListId": list_id, "itemId": item_id}
        )

    async def _async_query(self, name: str, params: dict[str, Any]) -> list[dict[str, Any]]:
        query = json.dumps([name, params], separators=(",", ":")).encode()
        data = await self._async_post("/", {"data": [base64.b64encode(query).decode()]})
        first = data[0] if isinstance(data, list) and data else data
        rows = first.get("value") if isinstance(first, dict) else None
        if not isinstance(rows, list):
            # Never read as an empty list: that would look as if the family had cleared it.
            raise EtilbudError("eTilbudsavis svarede på en anden måde end ventet.")
        return [row for row in rows if isinstance(row, dict)]

    async def _async_post(self, path: str, payload: dict[str, Any], login: bool = False) -> Any:
        headers = {
            "Accept": "application/json",
            "Origin": BASE,
            "Referer": f"{BASE}/indkoebslister/aktiv",
            "x-api-key": WEB_KEY,
        }
        if login:
            payload = {"apiKey": WEB_KEY, **payload}
        elif not self.token:
            raise EtilbudAuthError("Log ind på eTilbudsavis igen under Indstillinger.")
        else:
            session = json.dumps({"token": self.token}, separators=(",", ":"))
            headers["Cookie"] = f"{COOKIE}={quote(session)}"
        try:
            async with self._session.post(
                f"{BASE}{path}", json=payload, headers=headers, timeout=TIMEOUT
            ) as resp:
                if resp.status in (401, 403):
                    raise EtilbudAuthError("Log ind på eTilbudsavis igen under Indstillinger.")
                if resp.status == 429 or resp.status >= 500:
                    raise EtilbudError("eTilbudsavis svarer ikke lige nu. Prøv igen om lidt.")
                if resp.status >= 400:
                    _LOGGER.debug("%s answered %s", path, resp.status)
                    raise EtilbudRejectedError("eTilbudsavis tog ikke imod varen.")
                self._renew(resp)
                try:
                    return json.loads(await resp.text() or "null")
                except ValueError as err:
                    raise EtilbudError("eTilbudsavis svarede på en anden måde end ventet.") from err
        except (aiohttp.ClientError, TimeoutError) as err:
            raise EtilbudError("Kunne ikke få forbindelse til eTilbudsavis.") from err

    def _renew(self, resp: aiohttp.ClientResponse) -> None:
        """Keep the new token when the website renews the login by itself."""
        cookie = resp.cookies.get(COOKIE)
        if cookie is None:
            return
        with suppress(ValueError, AttributeError):
            if token := json.loads(unquote(cookie.value)).get("token"):
                self.token = str(token)


def _is_int(value: Any) -> bool:
    return str(value or "").isdigit()


def _item(row: dict[str, Any]) -> dict[str, Any] | None:
    """An item on the list as Middagsro uses it (None: not one, or deleted)."""
    name = str(row.get("name") or "").strip()
    if row.get("isActive") is False or not _is_int(row.get("id")) or not name:
        return None
    business = row.get("business") if isinstance(row.get("business"), dict) else {}
    offer = row.get("offer") if isinstance(row.get("offer"), dict) else {}
    assert business is not None and offer is not None
    shop = row.get("businessPublicId") or business.get("publicId") or offer.get("businessPublicId")
    price = offer.get("price")
    count = row.get("count")
    return {
        "id": int(row["id"]),
        "client_id": str(row.get("clientId") or ""),
        "name": name,
        "note": str(row.get("shortDescription") or "").strip(),
        "count": int(str(count)) if _is_int(count) else 1,
        "ticked": bool(row.get("ticked")),
        "shop": str(shop) if shop else None,
        "shop_name": str(business.get("name") or SHOPS.get(str(shop), "")) or None,
        "price": float(price) if isinstance(price, int | float) else None,
        "image": offer.get("image") if isinstance(offer.get("image"), str) else None,
        "offer": offer or None,
    }


# ------------------------------------------------------------------ a line as an item


def _plain(text: Any) -> str:
    return " ".join(str(text or "").split()).casefold()


def _heading(line: dict[str, Any]) -> str:
    """What the offer a line was made from is called, if it was made from one.

    What the family put on the list itself has the offer's own name. Not a dish's
    ingredient: "Broccoli" in a recipe is not the week's offer on broccoli for sure.
    """
    own = "" if line.get("id") and not line.get("added") else line.get("name")
    if line.get("free"):
        return ""  # "Spaghetti (glutenfri)": no offer's name says that for it
    if line.get("buy_at"):
        return str(line.get("chain_heading") or own or "")
    if line.get("offer_name") and not line.get("offer_missed"):
        return str(line["offer_name"])
    if line.get("product_id"):
        return ""  # looked up by its product
    return str((line.get("avis_item") or {}).get("name") or own or "")


def _on_offer(product: dict[str, Any]) -> bool:
    """Can a product be on offer? Yes, unless the shop says it isn't."""
    said = [product[k] for k in ("is_advertised", "is_campaign", "is_on_discount") if k in product]
    return any(said) or not said


def find_offer(
    offers: list[dict[str, Any]], heading: str, price: float | None, now: datetime
) -> dict[str, Any] | None:
    """The offer a line was made from: by its heading, the same price first, then the soonest."""
    wanted = _plain(heading)
    found = [
        offer
        for offer in offers
        if wanted
        and _plain(offer.get("heading")) == wanted
        and ((end := parse_time(offer.get("valid_to"))) is None or end >= now)
    ]
    late = datetime.max.replace(tzinfo=UTC)
    found.sort(
        key=lambda o: (
            price is not None and o.get("price") != price,
            parse_time(o.get("valid_from")) or late,
        )
    )
    return found[0] if found else None


def _count(line: dict[str, Any]) -> int:
    return max(1, min(MAX_COUNT, int(line.get("packages") or 1)))


def _waiting(plan: dict[str, Any]) -> bool:
    """Is there still something for the family's own shop that isn't sent?"""
    return any(
        not any(line.get(key) for key in ("sent", "skipped", "bought", "buy_at"))
        for line in plan["shopping"]
    )


def _size(line: dict[str, Any]) -> str | None:
    """What one of the packages holds ("225 g"), or without a product how much is needed."""
    product = line.get("product") or line.get("avis_item") or {}
    if not line.get("buy_at") and product.get("underline"):
        # REMA writes "225 GR. / REMA 1000".
        text = str(product["underline"]).split("/")[0].strip().rstrip(".").lower()
        for written, unit in (("gr", "g"), ("ltr", "l")):
            text = text.removesuffix(written) + unit if text.endswith(written) else text
        return text.replace(".", ",") or None
    if line.get("buy_at") and line.get("chain_price") is not None:
        return None  # another shop's own item: its heading says what it is
    if not line.get("amount") or line.get("unit") in (None, "", "pk"):
        return None
    need = f"{line['amount']:g} {line['unit']}".replace(".", ",")
    if _count(line) == 1:
        return need
    # Two packages for 800 g: not two of 800 g. Two pieces say so themselves.
    return f"i alt {need}" if (to_base(1, line["unit"]) or ("",))[0] in ("g", "ml") else None


def leave(line: dict[str, Any], now: str) -> None:
    """The one way a line lets go of its item here. ``now``: where the item is now
    (SHOP, NOWHERE or FAMILY); every way an item leaves this list says which."""
    line.pop("etilbud", None)
    if now == FAMILY:
        if line.get("sent") and not line.get("buy_at"):
            line["etilbud_left"] = True
        return
    line.pop("etilbud_left", None)
    if now == NOWHERE and not line.get("buy_at"):
        line.pop("sent", None)


def last_day(plan: dict[str, Any]) -> str:
    """The last day a plan is for."""
    days = [str(day["date"]) for day in plan.get("days") or [] if day.get("date")]
    return str(plan.get("end_date") or max(days, default=plan.get("start_date") or ""))


def came_from(plan: dict[str, Any], line: dict[str, Any]) -> dict[str, Any]:
    """Which plan an item on a list came from, and what the panel shows of its line."""
    product = line.get("product") or line.get("avis_item") or {}
    return {
        "plan_id": plan["id"],
        "start": plan.get("start_date"),
        "end": last_day(plan),
        "line_id": line.get("id"),
        "name": line["name"],
        "category": line.get("category"),
        "product": {key: product.get(key) for key in ("id", "name", "underline", "image", "price")}
        if product
        else None,
        **{key: True for key in ("must_have", "added", "chain_only", "pantry") if line.get(key)},
    }


def line_item(
    line: dict[str, Any],
    dealer_id: str | None,
    offer: dict[str, Any] | None,
    settings: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """A shopping line as it goes on the list: under its shop, and as its offer if it is one.
    ``settings``: the family's, for the word a name can't be without (safety.sent_name)."""
    own = str(line.get("name") or "").strip()
    if line.get("free"):
        offer = None  # the word the family can't do without is never lost to an offer's name
    if offer is not None:
        name = " ".join(str(offer["heading"]).split())
    else:
        name = sent_name(line, settings)
    note = []
    if own and own.casefold() not in name.casefold():
        note.append(own)
    if size := _size(line):
        note.append(size)
    if line.get("buy_from"):
        day = datetime.fromisoformat(str(line["buy_from"]))
        note.append(f"fra {day.day}/{day.month}")
    # In the name: the website has a field for a note, but the list doesn't keep it.
    item: dict[str, Any] = {
        "clientId": line["etilbud"]["id"],
        "name": NOTE_SEP.join([(name or own)[:200], *note])[:MAX_NAME],
        "count": _count(line),
    }
    if dealer_id in SHOPS:
        item["businessPublicId"] = dealer_id
    if offer is not None:
        price = offer.get("price")
        if isinstance(price, float) and price.is_integer():
            price = int(price)
        fields = {
            "publicOfferId": offer["id"],
            "businessPublicId": dealer_id,
            "name": item["name"],
            "description": offer.get("description"),
            "price": price,
            "currencyCode": "DKK",
            "validFrom": offer.get("valid_from"),
            "validUntil": offer.get("valid_to"),
            "image": offer.get("image"),
        }
        item["offer"] = {key: value for key, value in fields.items() if value is not None}
    return item


# ------------------------------------------------------------------ the list


class EtilbudList:
    """One list for the household, whichever shops Middagsro is set up for."""

    def __init__(self, hass: HomeAssistant) -> None:
        """Initialize."""
        self.hass = hass
        self._store: Store[dict[str, Any]] = Store(hass, 1, STORAGE_KEY, private=True)
        # email, token, list_id, list_name, and refs: item id -> the plan it was sent from.
        self.data: dict[str, Any] = {}
        self.lists: list[dict[str, Any]] = []
        self.items: list[dict[str, Any]] = []
        self.error: str | None = None
        self._loaded = False
        self._read_at: float | None = None
        self._read_time: str | None = None
        self._otp: tuple[str, str] | None = None
        self._client: EtilbudClient | None = None
        self._lock = asyncio.Lock()
        self._jobs = 0  # how many times the list or the login was used (async_refresh)
        self._entries: dict[str, CALLBACK_TYPE] = {}
        self._stop_poll: CALLBACK_TYPE | None = None
        self._debounce = Debouncer(
            hass, _LOGGER, cooldown=DEBOUNCE, immediate=False, function=self._async_local_change
        )

    # -------------------------------------------------------------- lifecycle

    async def async_load(self) -> None:
        """Read the login and the chosen list."""
        if not self._loaded:
            self.data = await self._store.async_load() or {}
            self._loaded = True

    @callback
    def async_attach(self, entry_id: str, signal: str) -> CALLBACK_TYPE:
        """Follow an entry's plans while it is loaded."""

        @callback
        def changed() -> None:
            if self.ready:
                self._debounce.async_schedule_call()

        self._entries[entry_id] = async_dispatcher_connect(self.hass, signal, changed)
        if self._stop_poll is None:
            # Soon after a start too: what is on the list is only known once it is read.
            first = async_call_later(self.hass, FIRST_SECONDS, self._async_poll)
            every = async_track_time_interval(
                self.hass, self._async_poll, timedelta(seconds=POLL_SECONDS)
            )

            def stop() -> None:
                first()
                every()

            self._stop_poll = stop

        @callback
        def detach() -> None:
            self._entries.pop(entry_id)()
            if not self._entries:
                self._debounce.async_cancel()
                if self._stop_poll is not None:
                    self._stop_poll()
                    self._stop_poll = None

        return detach

    async def async_remove(self) -> None:
        """Forget the login (Middagsro is removed)."""
        self._forget()
        await self._store.async_remove()

    # -------------------------------------------------------------- state

    @property
    def ready(self) -> bool:
        """Logged in, with a list chosen."""
        return bool(self.data.get("token") and self.data.get("list_id"))

    def public(self) -> dict[str, Any]:
        """What the panel shows (never the token)."""
        return {
            "email": self.data.get("email") or (self._otp[0] if self._otp else None),
            "code_sent": self._otp is not None,
            "logged_in": bool(self.data.get("token")),
            "ready": self.ready,
            "expired": bool(self.data.get("email") and not self.data.get("token")),
            "list_id": self.data.get("list_id"),
            "list_name": self.data.get("list_name"),
            "lists": self.lists,
            "items": self._shown() if self.ready else [],
            "read": self._read_at is not None,
            "read_at": self._read_time,
            "error": self.error,
        }

    def _shown(self) -> list[dict[str, Any]]:
        """The items, each with the plan's line it came from (none: the family's own)."""
        from .shoplist import is_replaced  # noqa: PLC0415

        came = {
            line["etilbud"]["id"]: {
                **came_from(plan, line),
                "replaced": is_replaced(planner, plan),
            }
            for planner, plan, line in self._lines()
        }
        return [
            {
                **{key: value for key, value in item.items() if key != "offer"},
                "came": came.get(item["client_id"]),
            }
            for item in self.items
        ]

    def _api(self) -> EtilbudClient:
        if self._client is None:
            # A session of its own: no cookies shared with anything else in Home Assistant.
            session = async_create_clientsession(self.hass, cookie_jar=aiohttp.DummyCookieJar())
            self._client = EtilbudClient(session, self.data.get("token"))
        return self._client

    def _forget(self) -> None:
        self.data, self.lists, self.items = {}, [], []
        self.error = self._otp = self._read_at = self._read_time = None
        if self._client is not None:
            self._client.token = None

    # -------------------------------------------------------------- login

    async def async_send_code(self, email: str) -> None:
        """Have a code sent to an e-mail address."""
        email = email.strip()
        if "@" not in email:
            raise EtilbudError("Skriv den e-mail, I bruger i eTilbudsavis.")
        self._otp = (email, await self._api().async_send_code(email))

    async def async_confirm_code(self, code: str) -> None:
        """Log in with the code; the only list is chosen right away."""
        if self._otp is None:
            raise EtilbudError("Få først en kode på e-mail.")
        email, otp_id = self._otp
        async with self._lock:
            client = self._api()
            await client.async_confirm_code(otp_id, "".join(code.split()))
            same = str(self.data.get("email") or "").casefold() == email.casefold()
            self.data = {**(self.data if same else {}), "email": email, "token": client.token}
            self._otp, self.error = None, None
            await self._store.async_save(self.data)
            self.lists = await client.async_lists()
        if self.ready and any(row["id"] == self.data["list_id"] for row in self.lists):
            await self.async_refresh(force=True)
        elif len(self.lists) == 1:
            await self.async_choose(self.lists[0]["id"])

    async def async_load_lists(self) -> None:
        """Read the account's lists again (to choose another)."""
        async with self._lock:
            await self._async_guard(self._async_read_lists(), lists=True)

    async def _async_read_lists(self) -> None:
        self.lists = await self._api().async_lists()

    async def async_choose(self, list_id: int) -> None:
        """Use one of the account's lists. Items on another list are left there."""
        chosen = next((row for row in self.lists if row["id"] == list_id), None)
        if chosen is None:
            raise EtilbudError("Listen findes ikke længere i eTilbudsavis.")
        async with self._lock:
            if self.data.get("list_id") not in (None, list_id):
                await self._async_drop_refs()
            self.data.update(list_id=list_id, list_name=chosen["name"])
            self.items = []
            await self._store.async_save(self.data)
        await self.async_refresh(force=True)

    async def async_remove_list(self) -> None:
        """Take the list out of Middagsro: not shown, sent to or followed any more.

        The login is kept, so a list can be picked again. The list there is left as it is.
        """
        async with self._lock:
            await self._async_drop_refs()
            self.data.pop("list_id", None)
            self.data.pop("list_name", None)
            self.items, self.error = [], None
            await self._store.async_save(self.data)

    async def async_logout(self) -> None:
        """Stop using eTilbudsavis. The list there is left as it is."""
        async with self._lock:
            await self._async_drop_refs()
            self._forget()
            await self._store.async_save({})

    async def _async_drop_refs(self) -> None:
        """Let go of the items that were sent: they stay on the list, and aren't followed
        (FAMILY)."""
        planners = {}
        self._jobs += 1  # a refresh that read the list before this doesn't apply it
        for planner, _plan, line in list(self._lines()):
            leave(line, FAMILY)
            planners[planner.entry_id] = planner
        for planner, plan in self._plans():
            for line in plan.get("shopping") or []:
                if line.get("put_again") == "etilbud":
                    del line["put_again"]  # to go back on there: in the basket, for the shop
                    planners[planner.entry_id] = planner
        self.data.pop("refs", None)
        for planner in planners.values():
            await planner.store.async_save()

    # -------------------------------------------------------------- plans

    def _plans(self) -> Iterator[tuple[MealPlanner, dict[str, Any]]]:
        """Every plan once. A plan copied to another shop: the shop's that is used now."""
        entries: list[RemaConfigEntry] = self.hass.config_entries.async_loaded_entries(DOMAIN)
        if not entries:
            return
        first = selected_entry(self.hass, entries)
        seen: set[str] = set()
        for entry in [first, *(e for e in entries if e is not first)]:
            planner = entry.runtime_data.planner
            for plan in [*planner.store.plans, *planner.store.freezer_plans]:
                if plan["id"] not in seen:
                    seen.add(plan["id"])
                    yield planner, plan

    def _lines(self) -> Iterator[tuple[MealPlanner, dict[str, Any], dict[str, Any]]]:
        for planner, plan in self._plans():
            for line in plan.get("shopping") or []:
                if line.get("etilbud"):
                    yield planner, plan, line

    def _orphans(self) -> list[str]:
        """Items Middagsro sent whose line has left its plan since (the plan is still there)."""
        plans = {plan["id"]: planner for planner, plan in self._plans()}
        held = {line["etilbud"]["id"] for _planner, _plan, line in self._lines()}
        return [
            client_id
            for client_id, plan_id in (self.data.get("refs") or {}).items()
            if client_id not in held and plan_id in plans and not plans[plan_id].generating
        ]

    def _behind(self) -> bool:
        """Something was changed here that the list doesn't know yet."""
        return bool(self._orphans()) or any(
            line.get("buy_at")
            and line["etilbud"].get("on")
            and (
                bool(line.get("bought")) != line["etilbud"]["ticked"]
                or _count(line) != line["etilbud"]["count"]
            )
            for _planner, _plan, line in self._lines()
        )

    # -------------------------------------------------------------- both ways

    async def _async_poll(self, _now: datetime) -> None:
        if self.ready:
            with suppress(EtilbudError):  # shown in the panel; tried again next time
                await self.async_refresh(force=True)

    async def _async_local_change(self) -> None:
        if self.ready and self._behind():
            with suppress(EtilbudError):
                await self.async_refresh(force=True)

    async def async_refresh(self, force: bool = False) -> None:
        """Read the list, and bring the plans and the list in step.

        The list is read before the plans are locked (lock.py, rule 2), and what was read is
        applied only if nothing used the list meanwhile; else it is read again (three times
        at most, then the next time)."""
        if not self.ready:
            return
        if not force and self._read_at and time.monotonic() - self._read_at < FRESH_SECONDS:
            return
        for _ in range(3):
            async with self._lock:
                if not self._seen()[1]:
                    return  # logged out, or the list taken out, meanwhile
                remote = await self._async_guard(self._async_read())
                seen = self._seen()
            async with AsyncExitStack() as stack:
                await self._async_lock_plans(stack)
                async with self._lock:
                    if self._seen() == seen and self.ready:
                        await self._async_guard(self._async_apply(remote))
                        return

    def _seen(self) -> tuple[Any, ...]:
        """What tells whether the list was used, or another one chosen, since a read."""
        return (self._jobs, self.ready and self.data["list_id"], self.data.get("email"))

    async def _async_lock_plans(self, stack: AsyncExitStack) -> None:
        """Following the list changes plans: not while a command changes them (lock.py).
        In the shops' one order; a command that refreshes holds its own already."""
        entries: list[RemaConfigEntry] = self.hass.config_entries.async_loaded_entries(DOMAIN)
        locks = [entry.runtime_data.planner._send_lock for entry in entries]
        if any(lock.held_here() for lock in locks):
            return
        for entry in sorted(entries, key=lambda entry: entry.entry_id):
            await stack.enter_async_context(entry.runtime_data.planner._send_lock)

    async def _async_guard[T](self, job: Coroutine[Any, Any, T], *, lists: bool = False) -> T:
        """Run a job; remember what went wrong, and a login that has run out. Without a
        login and a list (logged out, or the list taken out meanwhile) no job runs; one that
        reads the account's ``lists`` needs the login only."""
        if not (self.data.get("token") if lists else self.ready):
            job.close()
            raise EtilbudError("Forbind først eTilbudsavis under Indstillinger.")
        self._jobs += 1
        try:
            result = await job
        except EtilbudAuthError as err:
            self.error = str(err)
            self.data.pop("token", None)
            await self._store.async_save(self.data)
            raise
        except EtilbudError as err:
            self.error = str(err)
            raise
        self.error = None
        token = self._api().token
        if token and token != self.data.get("token"):
            self.data["token"] = token
            await self._store.async_save(self.data)
        return result

    async def _async_read(self) -> dict[str, dict[str, Any]]:
        self.items = await self._api().async_items(self.data["list_id"])
        self._read_at = time.monotonic()
        self._read_time = dt_util.utcnow().isoformat()
        return {item["client_id"]: item for item in self.items if item["client_id"]}

    async def _async_sync(self) -> None:
        await self._async_apply(await self._async_read())

    async def _async_apply(self, remote: dict[str, dict[str, Any]]) -> None:
        """Bring the plans and the list as it was read in step."""
        # Taken off before, and only the answer was lost.
        changed = self._let_go({c for c in self.data.get("removing") or {} if c not in remote})
        changed |= await self._async_settle(remote)
        await self._async_take_orphans(remote)
        await self._async_saved(changed)

    async def _async_settle(self, remote: dict[str, dict[str, Any]]) -> dict[str, MealPlanner]:
        """Each line that is on the list: follow the side that changed since last time.

        An item the family took off the list itself is not put back.
        """
        changed: dict[str, MealPlanner] = {}
        for planner, plan, line in list(self._lines()):
            ref = line["etilbud"]
            item = remote.get(ref["id"])
            if item is None and not ref.get("on"):
                # On its way there when the answer (or the power) was lost, and it never
                # got there: in the basket again, to be sent anywhere.
                del line["etilbud"]
                changed[planner.entry_id] = planner
                continue
            if item is None:
                continue
            if not ref.get("on"):  # sent before, but the answer was lost
                self._arrived(plan, line, item)
                changed[planner.entry_id] = planner
            if not line.get("buy_at"):
                continue  # like REMA's list: a line that was sent has left the basket here
            here, there = bool(line.get("bought")), item["ticked"]
            ticked = there if there != ref["ticked"] else here
            count = item["count"] if item["count"] != ref["count"] else _count(line)
            if (ticked, count) != (there, item["count"]):
                await self._api().async_update(
                    self.data["list_id"], item["client_id"], ticked, count
                )
                item.update(ticked=ticked, count=count)
            if (ticked, count) != (here, _count(line)):
                line["bought"] = ticked
                self._set_count(plan, line, count)
            if (ticked, count) != (ref["ticked"], ref["count"]):
                ref.update(ticked=ticked, count=count)
                changed[planner.entry_id] = planner
        return changed

    @staticmethod
    def _set_count(plan: dict[str, Any], line: dict[str, Any], count: int) -> None:
        from .planedit import update_total  # noqa: PLC0415

        if count != _count(line):
            line["packages"] = max(1, min(MAX_COUNT, count))
            line["packages_set"] = line["packages"]  # the family's own number, set there
            line.pop("covers", None)
            price = line.get("chain_price")
            if price is None:
                price = (line.get("product") or {}).get("price")
            line["cost"] = round((price or 0) * line["packages"], 2)
            update_total(plan)

    def _arrived(self, plan: dict[str, Any], line: dict[str, Any], item: dict[str, Any]) -> None:
        """The item is on the list: from now on its line is followed."""
        line["etilbud"].update(on=True, ticked=item["ticked"], count=item["count"])
        line.pop("etilbud_left", None)  # followed here again
        if not line.get("buy_at"):
            line["sent"] = dt_util.now().isoformat()
        self.data.setdefault("refs", {})[item["client_id"]] = plan["id"]

    async def _async_take_orphans(self, remote: dict[str, dict[str, Any]]) -> None:
        """Take what left a plan off the list too, unless it is bought already."""
        refs = self.data.get("refs") or {}
        for client_id in self._orphans():
            item = remote.get(client_id)
            if item is not None and not item["ticked"]:
                await self._api().async_remove(self.data["list_id"], item["id"])
                self.items.remove(item)
            refs.pop(client_id, None)
        for client_id in set(self.data.get("products") or {}) - set(remote):
            del self.data["products"][client_id]
        plans = {plan["id"] for _planner, plan in self._plans()}
        for client_id, plan_id in list(refs.items()):
            if plan_id not in plans and client_id not in remote:
                del refs[client_id]

    async def _async_saved(self, changed: dict[str, MealPlanner]) -> None:
        # The plans first: what this list still notes (``removing``) is found again after a
        # power cut between the two.
        for planner in changed.values():
            await planner.store.async_save()
            planner._notify()
        await self._store.async_save(self.data)

    # -------------------------------------------------------------- one item, and emptying

    async def async_put(
        self,
        name: str,
        shop: str | None = None,
        offer: dict[str, Any] | None = None,
        planner: MealPlanner | None = None,
    ) -> None:
        """Put something on the list that is in no plan (for a shop, or for none).

        Without ``offer`` the shop's offer of exactly that name is looked for (``planner``).
        """
        name = " ".join(name.split())
        if not name:
            raise _invalid("empty_quick_add")
        if planner is not None:
            # Through the one door: their own words keep the word they can't do without
            # ("pasta (glutenfri)"); an offer they tapped is theirs, as it is called.
            said = [{"name": name}]
            await async_clear_items(planner, said)
            name = name if offer is not None else said[0]["name"]
        line = {"name": name, "etilbud": {"id": str(uuid.uuid4())}, "packages": 1}
        if offer is not None and not str(offer.get("id") or "").startswith("bilka-"):
            item = line_item(line, shop, {**offer, "heading": name})
        elif offer is None and planner is not None and shop in SHOPS:
            where = {**line, "buy_at": shop}
            offers = await self._async_offers(planner, [where])
            item = line_item(line, shop, await self._async_offer_of(planner, where, offers))
        else:
            item = line_item(line, shop, None)
        async with self._lock:
            await self._async_guard(self._async_put([item]))

    async def _async_put(self, items: list[dict[str, Any]]) -> None:
        for item in items:
            await self._async_add(item)
        remote = await self._async_read()
        if any(item["clientId"] not in remote for item in items):
            raise EtilbudError("Varen kom ikke på listen i eTilbudsavis. Prøv igen.")

    async def async_change(
        self, client_id: str, *, count: int | None = None, delete: bool = False
    ) -> None:
        """Change how many of an item, or take it off the list."""
        async with self._lock:
            await self._async_guard(self._async_change(client_id, count, delete))

    async def _async_change(self, client_id: str, count: int | None, delete: bool) -> None:
        remote = await self._async_read()
        item = remote.get(client_id)
        if item is None and delete:
            # Gone already: the answer was lost.
            await self._async_saved(self._let_go({client_id}, FAMILY))
            return
        if item is None:
            raise EtilbudError("Varen er ikke længere på listen i eTilbudsavis.")
        if delete:
            await self._async_take([item], FAMILY)
        elif count is not None and count != item["count"]:
            count = max(1, min(MAX_COUNT, count))
            await self._api().async_update(self.data["list_id"], client_id, item["ticked"], count)
            item["count"] = count
            await self._async_saved(await self._async_settle(remote))

    async def _async_take(self, items: list[dict[str, Any]], now: str) -> None:
        """Take items off the list, and let go of the lines they came from; ``now``: where
        the items are then (``leave``)."""
        gone: set[str] = set()
        if not items:
            return
        # Noted first: if the answers are lost (or the power goes), the next read of the
        # list tells which of them went (_async_sync).
        removing: dict[str, str] = self.data.setdefault("removing", {})
        for item in items:
            removing.setdefault(item["client_id"], now)
        await self._store.async_save(self.data)
        try:
            for item in items:
                await self._api().async_remove(self.data["list_id"], item["id"])
                gone.add(item["client_id"])
        except EtilbudError:
            # The answer may be lost, and the item gone all the same: look.
            with suppress(EtilbudError):
                remote = await self._async_read()
                gone |= {item["client_id"] for item in items if item["client_id"] not in remote}
            raise
        finally:
            await self._async_saved(self._let_go(gone, now))

    def _let_go(self, gone: set[str], now: str | None = None) -> dict[str, MealPlanner]:
        """Items that are off the list: their lines let go of them (``leave``). Where each
        is now: as noted before it was taken off (``removing``), else ``now``."""
        removing: dict[str, str] = self.data.get("removing") or {}
        self.items = [item for item in self.items if item["client_id"] not in gone]
        changed = {}
        for planner, _plan, line in list(self._lines()):
            if (ref := line["etilbud"])["id"] in gone:
                noted = removing.get(ref["id"])
                where = NOWHERE if ref.get("off") else _NOTED.get(noted or "", noted) or now
                leave(line, where or SHOP)
                changed[planner.entry_id] = planner
        for client_id in gone:
            (self.data.get("refs") or {}).pop(client_id, None)
            (self.data.get("products") or {}).pop(client_id, None)
            removing.pop(client_id, None)
        return changed

    def product_of(self, client_id: str, dealer_id: str) -> int | None:
        """The product an own item was on the shop's list, before it was moved here."""
        known = (self.data.get("products") or {}).get(client_id) or {}
        return int(known["id"]) if known.get("shop") == dealer_id else None

    async def async_items(self, client_ids: Iterable[str]) -> list[dict[str, Any]]:
        """Read the list: those of the items that are still on it, and not bought."""
        if not self.ready:
            raise EtilbudError("Forbind først eTilbudsavis under Indstillinger.")
        async with self._lock:
            await self._async_guard(self._async_sync())
        wanted = set(client_ids)
        return [i for i in self.items if i["client_id"] in wanted and not i["ticked"]]

    async def async_take(self, client_ids: Iterable[str]) -> None:
        """Take items off the list that are on a shop's list now (SHOP)."""
        wanted = set(client_ids)

        async def take() -> None:
            remote = await self._async_read()
            items = [item for cid, item in remote.items() if cid in wanted]
            await self._async_take(items, SHOP)

        if wanted:
            async with self._lock:
                await self._async_guard(take())

    async def async_off(self, line: dict[str, Any]) -> str:
        """Take a line's item off the list: "off", or "bought" (it stays, ticked), or "stuck"
        when the list can't be reached."""
        ref, state = line["etilbud"], "off"

        async def off() -> None:
            nonlocal state
            item = (await self._async_read()).get(ref["id"])
            if item is not None and item["ticked"]:
                state = "bought"
            elif item is not None:
                await self._async_take([item], NOWHERE)

        if not self.ready:
            return "stuck"
        try:
            async with self._lock:
                await self._async_guard(off())
        except EtilbudError as err:
            _LOGGER.warning("Could not take %s off the list: %s", line.get("name"), err)
            if "etilbud" in line:
                line["etilbud"]["off"] = True  # wanted off: when it is found gone, it is
                return "stuck"
            # It is off all the same (the answer was lost): _async_take looked.
        if state == "off":
            leave(line, NOWHERE)
            line.pop("sent", None)
        return state

    async def async_again(
        self, planner: MealPlanner, plan: dict[str, Any], line: dict[str, Any]
    ) -> bool:
        """Put a line that was on the list on it again, as it is now. If that fails (False)
        it is in the basket; the caller tries again later. Without eTilbudsavis (logged out,
        or the list taken out) it is in the basket for the shop's own list (True)."""
        if not self.ready:
            return True
        last = plan.get("last_sent")
        done = True
        try:
            async with self._lock:
                await self._async_guard(self._async_send(planner, plan, [line["id"]]))
        except (HomeAssistantError, RemaError) as err:
            _LOGGER.warning("Could not put %s on the list again: %s", line["name"], err)
            done = bool((line.get("etilbud") or {}).get("on"))
        if last is not None:
            plan["last_sent"] = last
        return done

    async def async_bring(
        self,
        planner: MealPlanner,
        dealer_id: str,
        rows: list[tuple[dict[str, Any] | None, dict[str, Any]]],
        counts: list[int],
        keys: list[str],
    ) -> list[int]:
        """Put items from a shop's own list on this one: (the plan, its line or an own item).

        ``keys``: what each row is in the shop, the same in a new try. The items' ids are
        saved under them before the first is written, so a try after a lost answer (or
        one whose last step failed) finds them instead of putting them on twice; they
        are forgotten with ``async_brought`` once the move is done.
        Returns the numbers of the rows that can be read back from the list.
        """
        if not self.ready:
            raise EtilbudError("Forbind først eTilbudsavis under Indstillinger.")
        there: list[int] = []
        bringing: dict[str, str] = self.data.setdefault("bringing", {})
        for key in keys:
            bringing[key] = bringing.get(key) or str(uuid.uuid4())
        for key in list(bringing)[: max(0, len(bringing) - _KEEP_MOVES)]:
            del bringing[key]
        new = [
            {**line, "packages": count, "etilbud": {"id": bringing[key]}}
            for (_plan, line), count, key in zip(rows, counts, keys, strict=True)
        ]
        await self._store.async_save(self.data)

        async def bring() -> None:
            offers = await self._async_offers(planner, new)
            failure: EtilbudError | None = None
            already = await self._async_read()
            for line in new:
                if line["etilbud"]["id"] in already:
                    continue  # it got there the last time
                offer = await self._async_offer_of(planner, line, offers)
                try:
                    await self._async_add(line_item(line, dealer_id, offer, planner.store.settings))
                except EtilbudError as err:
                    failure = err
                    break
            try:
                remote = await self._async_read()
            except EtilbudError as err:
                raise failure or err from err
            for n, ((plan, line), sent) in enumerate(zip(rows, new, strict=True)):
                if (item := remote.get(sent["etilbud"]["id"])) is None:
                    continue
                there.append(n)
                if plan is not None:
                    line["etilbud"] = sent["etilbud"]
                    self._arrived(plan, line, item)
                elif line.get("product_id"):  # to find the same one when it is moved back
                    self.data.setdefault("products", {})[item["client_id"]] = {
                        "shop": dealer_id,
                        "id": line["product_id"],
                    }
            await self._store.async_save(self.data)
            await planner.store.async_save()
            if failure is not None and not there:
                raise failure

        async with self._lock:
            await self._async_guard(bring())
        return there

    async def async_moved(self, client_ids: Iterable[str]) -> None:
        """Items that were moved to a shop's list and are off this one now."""
        if changed := self._let_go(set(client_ids), SHOP):
            await self._async_saved(changed)

    async def async_save(self) -> None:
        """Save what is kept about the list (``data``)."""
        await self._store.async_save(self.data)

    async def async_brought(self, keys: Iterable[str]) -> None:
        """A move (``async_bring``) is done: its rows are forgotten."""
        bringing = self.data.get("bringing") or {}
        if any(bringing.pop(key, None) for key in keys):
            await self._store.async_save(self.data)

    async def async_empty(
        self,
        ticked_only: bool,
        shop: str | None,
        client_ids: set[str] | None = None,
        taken: list[dict[str, Any]] | None = None,
    ) -> list[dict[str, Any]]:
        """Take the ticked items, or all, off the list; a shop's only (\"\": in no shop).
        The family's own doing: their lines' items are FAMILY.

        Returns the items, so they can be put back; ``taken`` gets them too when the
        website stops answering halfway.
        """
        taken = [] if taken is None else taken

        async def empty() -> None:
            await self._async_read()
            wanted = [
                item
                for item in self.items
                if (item["ticked"] or not ticked_only)
                and (shop is None or (item["shop"] or "") == shop)
                and (client_ids is None or item["client_id"] in client_ids)
            ]
            try:
                await self._async_take(wanted, FAMILY)
            finally:
                left = {item["client_id"] for item in self.items}
                taken.extend(item for item in wanted if item["client_id"] not in left)

        async with self._lock:
            await self._async_guard(empty())
        return taken

    async def async_put_back(
        self, items: list[dict[str, Any]], ids: dict[str, str] | None = None
    ) -> dict[str, str]:
        """Put items back that were just taken off. Returns each item's new id.

        Those that are back leave ``items``, and ``ids`` knows them: after an error the
        rest can be put back in a new try."""
        ids = {} if ids is None else ids

        async def put_back() -> None:
            for item in list(items):
                new_id = str(uuid.uuid4())
                new: dict[str, Any] = {
                    "clientId": new_id,
                    "name": item["name"],
                    "count": item["count"],
                }
                if item["shop"]:
                    new["businessPublicId"] = item["shop"]
                if (item.get("offer") or {}).get("publicOfferId"):
                    new["offer"] = item["offer"]
                await self._async_add(new)
                ids[item["client_id"]] = new_id
                items.remove(item)
                if item["ticked"]:
                    await self._api().async_update(
                        self.data["list_id"], new_id, True, item["count"]
                    )
            await self._async_read()

        async with self._lock:
            await self._async_guard(put_back())
        return ids

    def follow(self, plan_id: str, ids: Iterable[str], lines: list[dict[str, Any]]) -> None:
        """Know again which items came from a plan's lines, after they were put back."""
        held = {(line.get("etilbud") or {}).get("id") for line in lines}
        for client_id in ids:
            if client_id in held:
                self.data.setdefault("refs", {})[client_id] = plan_id

    # -------------------------------------------------------------- send

    async def async_send(
        self, planner: MealPlanner, plan_id: str, line_ids: list[str] | None = None
    ) -> dict[str, Any]:
        """Put what on a plan's lists isn't bought or sent yet on the list (or some of it)."""
        from .mealplan import waiting_dishes  # noqa: PLC0415

        if not self.ready:
            raise EtilbudError("Forbind først eTilbudsavis under Indstillinger.")
        async with planner._send_lock:
            plan = planner.store.get_plan(plan_id)
            if plan is None:
                raise _invalid("plan_not_found")
            if waiting := waiting_dishes(plan):
                raise _invalid("new_dishes_waiting", dishes=", ".join(waiting))
            await planner.async_follow([plan])  # a household saved before a power cut
            async with self._lock:
                await self._async_guard(self._async_send(planner, plan, line_ids))
            planner._notify()
            return plan

    async def _async_send(
        self, planner: MealPlanner, plan: dict[str, Any], line_ids: list[str] | None = None
    ) -> None:
        # What an earlier send got there without an answer is found here, not sent again.
        await self._async_sync()
        lines = [
            line
            for line in plan["shopping"]
            if not any(line.get(key) for key in ("sent", "skipped", "bought", "cart"))
            and not (line.get("etilbud") or {}).get("on")
            and (line_ids is None or line.get("id") in line_ids)
        ]
        if not lines:
            raise EtilbudError("Der er ikke flere varer at sende – de er sendt i forvejen.")
        lines = await async_clear(planner, lines, plan=plan)
        offers = await self._async_offers(planner, lines)
        for line in lines:
            line["etilbud"] = {"id": str(uuid.uuid4())}
        await planner.store.async_save()  # the ids first, so nothing can be sent twice
        failure: EtilbudError | None = None
        for line in lines:
            dealer_id = line.get("buy_at") or planner.dealer_id
            offer = await self._async_offer_of(planner, line, offers)
            try:
                await self._async_add(line_item(line, dealer_id, offer, planner.store.settings))
            except EtilbudError as err:
                failure = err
                break
        # Only what can be read back from the list counts as sent.
        try:
            remote = await self._async_read()
        except EtilbudError as err:
            raise failure or err from err
        there = [line for line in lines if line["etilbud"]["id"] in remote]
        for line in lines:
            if line in there:
                self._arrived(plan, line, remote[line["etilbud"]["id"]])
            else:
                del line["etilbud"]  # never got there: in the basket, for any list
        if basket := [line["id"] for line in there if not line.get("buy_at")]:
            plan["last_sent"] = {"at": dt_util.now().isoformat(), "ids": basket}
        await self._store.async_save(self.data)
        if failure is None and len(there) == len(lines) and not _waiting(plan):
            for key in ("send_at", "late_send_at"):
                plan.pop(key, None)  # nothing left to send by itself
                planner._cancel_send(plan["id"], key)
            if basket:
                await planner.store.async_mark_sent(plan["id"], "all")
        await planner.store.async_save()
        planner._notify()
        if failure is not None:
            raise failure
        if missing := len(lines) - len(there):
            raise EtilbudError(
                f"{missing} af {len(lines)} varer kom ikke på listen i eTilbudsavis. "
                "De er stadig her – prøv at sende dem igen."
            )

    async def _async_add(self, item: dict[str, Any]) -> None:
        """Put an item on the list; without its offer if the offer isn't accepted."""
        client, list_id = self._api(), self.data["list_id"]
        try:
            await client.async_add(list_id, item)
        except EtilbudRejectedError:
            if "offer" not in item:
                raise
            _LOGGER.debug("eTilbudsavis did not take the offer; sent as a plain item")
            plain = {key: value for key, value in item.items() if key != "offer"}
            if (price := item["offer"].get("price")) is not None:
                cost = f"{price:.2f}".removesuffix(".00").replace(".", ",") + " kr."
                plain["name"] = f"{plain['name']}{NOTE_SEP}{cost}"[:MAX_NAME]
            await client.async_add(list_id, plain)

    async def _async_offers(
        self, planner: MealPlanner, lines: list[dict[str, Any]]
    ) -> dict[str, list[dict[str, Any]]]:
        """The offers of the shops the lines are bought in."""
        dealers = {
            str(line.get("buy_at") or planner.dealer_id)
            for line in lines
            if _heading(line) or self._product_of(line)
        }
        found: dict[str, list[dict[str, Any]]] = {}
        for dealer_id in sorted(dealers & set(SHOPS)):
            try:
                found[dealer_id] = await planner.chains.async_offers(dealer_id)
            except ChainError as err:
                _LOGGER.debug("Offers of %s not read: %s", dealer_id, err)
        return found

    @staticmethod
    def _product_of(line: dict[str, Any]) -> int | None:
        """The product of a line for the family's own shop, if it can be on offer."""
        if line.get("buy_at") or not line.get("product_id"):
            return None
        return int(line["product_id"]) if _on_offer(line.get("product") or {}) else None

    async def _async_offer_of(
        self,
        planner: MealPlanner,
        line: dict[str, Any],
        offers: dict[str, list[dict[str, Any]]],
    ) -> dict[str, Any] | None:
        """The offer to link a line to: the one it was made from, or one with its product."""
        found = offers.get(str(line.get("buy_at") or planner.dealer_id), [])
        price = line.get("chain_price") if line.get("buy_at") else None
        if offer := find_offer(found, _heading(line), price, dt_util.utcnow()):
            return offer
        if (product_id := self._product_of(line)) is None:
            return None
        product = line.get("product") or {}
        words = [w for w in query_words(str(product.get("name") or line["name"])) if len(w) > 2]
        today, price = dt_util.now().date(), product.get("price")
        near = [
            offer
            for offer in found
            if (runs_on(offer, today) or (price and offer.get("price") == price))
            and any(
                text_has([w], f"{offer['heading']} {offer.get('description') or ''}") for w in words
            )
        ]
        near.sort(key=lambda o: (not runs_on(o, today), str(o.get("valid_from") or "")))
        near = near[:MAX_LOOKUPS]
        known = await planner.client.async_get_offer_products([as_offer(o) for o in near])
        return next(
            (
                offer
                for offer, full in zip(near, known, strict=True)
                if product_id in (full.product_ids or ())
            ),
            None,
        )

    async def async_tick(self, client_id: str, ticked: bool) -> None:
        """Tick an item on or off from Middagsro (also one the family added itself)."""
        async with self._lock:
            await self._async_guard(self._async_tick(client_id, ticked))

    async def _async_tick(self, client_id: str, ticked: bool) -> None:
        remote = await self._async_read()
        item = remote.get(client_id)
        if item is None:
            raise EtilbudError("Varen er ikke længere på listen i eTilbudsavis.")
        if item["ticked"] != ticked:
            await self._api().async_update(self.data["list_id"], client_id, ticked, item["count"])
            item["ticked"] = ticked
        await self._async_saved(await self._async_settle(remote))


def etilbud_list(hass: HomeAssistant) -> EtilbudList:
    """The household's one list, shared by every shop Middagsro is set up for."""
    if _KEY not in hass.data:
        hass.data[_KEY] = EtilbudList(hass)
    result: EtilbudList = hass.data[_KEY]
    return result
