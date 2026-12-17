"""The shop's own ingredient texts of the products the family meets, kept between restarts.

Only REMA 1000 gives them, one product at a time, so they are asked for only when somebody
in the family can't have something (or opens an item), a few at a time, and kept for two
weeks - less when the product has got another name. Everything works without them: what isn't
read is judged by its name (allergens.py).
"""

from __future__ import annotations

import asyncio
from collections.abc import Iterable, Mapping
from datetime import timedelta
import logging
from typing import TYPE_CHECKING, Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import DOMAIN

if TYPE_CHECKING:
    from .api import RemaClient

_LOGGER = logging.getLogger(__name__)

AT_ONCE = 60  # asked for while the family waits
SECONDS = 20  # ... and for so long at the most
SLOWLY = 10  # at a time afterwards, with a pause between
PAUSE = 15.0
DAYS = 14
KEPT = 4000


class Declarations:
    """What is in the products, as the shop writes it."""

    def __init__(self, hass: HomeAssistant, entry_id: str) -> None:
        """Initialize."""
        self.hass = hass
        # product id -> {name, at, text}; a text is empty for what has none (fruit).
        self.known: dict[str, dict[str, str]] = {}
        # What is gone by: product id -> text, only those with one.
        self.texts: dict[str, str] = {}
        self._store: Store[dict[str, Any]] = Store(hass, 1, f"{DOMAIN}.{entry_id}.declarations")
        self._filling: asyncio.Task[None] | None = None

    async def async_load(self) -> None:
        """Load what was read before."""
        data = await self._store.async_load()
        found = (data if isinstance(data, dict) else {}).get("products")
        self.known = {
            str(key): {k: str(said.get(k) or "") for k in ("name", "at", "text")}
            for key, said in (found if isinstance(found, dict) else {}).items()
            if isinstance(said, dict)
        }
        self._count()

    def _count(self) -> None:
        self.texts = {key: said["text"] for key, said in self.known.items() if said["text"]}

    def missing(self, products: Iterable[Mapping[str, Any]]) -> dict[int, str]:
        """Those not read, read too long ago, or called something else now: id -> name."""
        fresh = (dt_util.now() - timedelta(days=DAYS)).isoformat()
        out: dict[int, str] = {}
        for product in products:
            number, name = product.get("id"), str(product.get("name") or "")
            if not isinstance(number, int):
                continue
            said = self.known.get(str(number))
            if said is None or said["at"] < fresh or (name and said["name"] not in ("", name)):
                out.setdefault(number, name)
        return out

    async def async_read(
        self, client: RemaClient, products: Iterable[Mapping[str, Any]], most: int = AT_ONCE
    ) -> dict[int, str]:
        """Read the texts of products, as many as may be at once; returns those left."""
        wanted = self.missing(products)
        now = dict(list(wanted.items())[:most])
        if not now:
            return wanted
        try:
            async with asyncio.timeout(SECONDS):
                found = await client.async_get_declarations(list(now))
        except Exception as err:  # a plan is never stopped by what a product is made of
            _LOGGER.debug("The products' ingredient texts could not be read: %s", err)
            return wanted
        at = dt_util.now().isoformat()
        for number, text in found.items():
            self.known[str(number)] = {"name": now.get(number, ""), "at": at, "text": text}
        for old in sorted(self.known, key=lambda key: self.known[key]["at"])[:-KEPT]:
            del self.known[old]
        self._count()
        self._store.async_delay_save(lambda: {"products": self.known}, 5)
        return {number: name for number, name in wanted.items() if number not in found}

    def fill(self, client: RemaClient, left: Mapping[int, str]) -> None:
        """Read the rest of them slowly, so the next plan knows them."""
        if not left or (self._filling is not None and not self._filling.done()):
            return

        async def slowly() -> None:
            rest = [{"id": number, "name": name} for number, name in left.items()]
            while rest:
                await asyncio.sleep(PAUSE)
                if len(await self.async_read(client, rest[:SLOWLY], SLOWLY)) == len(rest[:SLOWLY]):
                    return  # the shop doesn't answer
                rest = rest[SLOWLY:]

        self._filling = self.hass.async_create_background_task(
            slowly(), f"{DOMAIN} ingredient texts"
        )

    def stop(self) -> None:
        """The account is unloaded."""
        if self._filling is not None:
            self._filling.cancel()
