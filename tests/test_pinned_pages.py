"""Recipe pages are only read on the internet: names, addresses, redirects (recipes.py)."""

from __future__ import annotations

from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import aiohttp
import pytest

from custom_components.middagsro import recipes as rc
from homeassistant.core import HomeAssistant


def _found(*addresses: str) -> list[dict[str, Any]]:
    return [
        {"hostname": "x", "host": a, "port": 443, "family": 2, "proto": 6, "flags": 0}
        for a in addresses
    ]


@pytest.mark.parametrize(
    ("addresses", "ok"),
    [
        (("93.184.216.34",), True),
        (("127.0.0.1",), False),
        (("192.168.1.10",), False),
        (("93.184.216.34", "10.0.0.2"), False),  # one of them at home: none
        (("::1",), False),
        ((), False),
    ],
)
async def test_resolver(addresses: tuple[str, ...], ok: bool) -> None:
    """The address that is checked is the one connected to (no second lookup)."""
    resolver = rc.PublicResolver()
    with patch.object(resolver._system, "resolve", AsyncMock(return_value=_found(*addresses))):
        if ok:
            assert await resolver.resolve("opskrift.dk", 443) == _found(*addresses)
        else:
            with pytest.raises(OSError):
                await resolver.resolve("opskrift.dk", 443)
    await resolver.close()


@pytest.mark.parametrize(
    ("url", "ok"),
    [
        ("https://93.184.216.34/side", True),
        ("http://192.168.1.1/admin", False),
        ("http://127.0.0.1:8123/api", False),
        ("http://[::1]/", False),
        ("https://opskrift.dk/karry", True),  # a name: the resolver looks
    ],
)
async def test_numbers_in_the_address(url: str, ok: bool) -> None:
    """Each request, redirects too, passes the middleware."""
    request = MagicMock(url=aiohttp.client.URL(url))
    handler = AsyncMock(return_value="svar")
    if ok:
        assert await rc._public_only(request, handler) == "svar"
    else:
        with pytest.raises(aiohttp.ClientConnectionError):
            await rc._public_only(request, handler)
        handler.assert_not_called()


async def test_the_session(hass: HomeAssistant) -> None:
    """The real session uses both, and is closed with Home Assistant."""
    session = rc.page_session(hass)
    assert isinstance(session.connector, aiohttp.TCPConnector)
    assert isinstance(session.connector._resolver, rc.PublicResolver)
    assert rc.page_session(hass) is session
    await session.close()
