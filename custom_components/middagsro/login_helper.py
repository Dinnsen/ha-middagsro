"""Middagsro's login helper app: a real browser for REMA 1000's login.

Since December 2026 REMA 1000's login answers a program with a bot check that only a
browser can run. The helper is a small Home Assistant app (in this repository, folder
middagsro_login) with a headless browser. Middagsro asks it to log in only when the
login without a browser is stopped, and keeps the session afterwards, so it is seldom
needed. E-mail and password go to the helper over Home Assistant's internal network
and are not stored there.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
import logging
from typing import Any

import aiohttp

from homeassistant.core import HomeAssistant
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)

HELPER_SLUG = "middagsro_login"
PORT = 8099
TIMEOUT = 150  # a browser login with a bot check takes a while
ISSUE = "login_helper_missing"  # Repairs: REMA wants a browser and the app is not there
DOCS_URL = "https://github.com/Dinnsen/ha-middagsro#rema-1000s-bot-check-the-middagsro-login-app"

type BrowserLogin = Callable[[str, str, str], Awaitable[dict[str, str] | None]]


def _on_supervisor(hass: HomeAssistant) -> bool:
    """Home Assistant OS or Supervised: apps exist."""
    try:
        from homeassistant.helpers.hassio import is_hassio  # noqa: PLC0415
    except ImportError:  # pragma: no cover - older Home Assistant
        return False
    return bool(is_hassio(hass))


def _apps(hass: HomeAssistant) -> dict[str, Any]:
    """The installed apps, by slug."""
    try:
        from homeassistant.components.hassio import get_addons_info  # noqa: PLC0415
    except ImportError:  # pragma: no cover - the Supervisor integration is not there
        return {}
    return dict(get_addons_info(hass) or {})


def helper_url(hass: HomeAssistant) -> str | None:
    """The helper app's address on Home Assistant's internal network, if it is installed."""
    if not _on_supervisor(hass):
        return None
    for slug in _apps(hass):
        if slug == HELPER_SLUG or slug.endswith(f"_{HELPER_SLUG}"):
            return f"http://{slug.replace('_', '-')}:{PORT}"
    return None


def browser_login(hass: HomeAssistant) -> BrowserLogin:
    """A function that logs in to REMA 1000 with the helper's browser."""

    async def login(email: str, password: str, site: str) -> dict[str, str] | None:
        url = helper_url(hass)
        if not url:
            _LOGGER.warning(
                "REMA 1000 wants a browser to log in. Install the app 'Middagsro login' "
                "(Settings > Apps, add the repository https://github.com/Dinnsen/ha-middagsro)"
            )
            ir.async_create_issue(
                hass,
                DOMAIN,
                ISSUE,
                is_fixable=False,
                severity=ir.IssueSeverity.ERROR,
                translation_key=ISSUE,
                translation_placeholders={"repository": "https://github.com/Dinnsen/ha-middagsro"},
                learn_more_url=DOCS_URL,
            )
            return None
        ir.async_delete_issue(hass, DOMAIN, ISSUE)  # the app is there now
        try:
            async with async_get_clientsession(hass).post(
                f"{url}/login",
                json={"email": email, "password": password, "site": site},
                timeout=aiohttp.ClientTimeout(total=TIMEOUT),
            ) as resp:
                data: Any = await resp.json(content_type=None)
                if resp.status != 200:
                    reason = data.get("error") if isinstance(data, dict) else None
                    _LOGGER.warning(
                        "Middagsro's login helper could not log in to REMA 1000: %s",
                        reason or f"HTTP {resp.status}",
                    )
                    return None
        except (aiohttp.ClientError, TimeoutError, ValueError) as err:
            _LOGGER.warning("Middagsro's login helper did not answer: %s", err)
            return None
        cookies = data.get("cookies") if isinstance(data, dict) else None
        if not isinstance(cookies, dict):
            return None
        return {str(name): str(value) for name, value in cookies.items()}

    return login
