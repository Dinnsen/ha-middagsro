"""Writing to Home Assistant's disk, and saying so when it can't be done."""

from __future__ import annotations

from typing import Any

from homeassistant.helpers.storage import Store

from .errors import _failed


class TellingStore(Store[dict[str, Any]]):
    """A store that remembers why its last write failed (a full disk). Home Assistant
    only logs that, and the family would be told all was well."""

    failed: str | None = None

    async def _async_write_data(self, data: dict[str, Any]) -> None:
        try:
            await super()._async_write_data(data)
        except Exception as err:
            self.failed = str(err) or type(err).__name__
            raise
        self.failed = None

    def check(self) -> None:
        """Raise the family's error if the last write failed."""
        if self.failed is not None:
            raise _failed("not_saved", error=self.failed[:200])
