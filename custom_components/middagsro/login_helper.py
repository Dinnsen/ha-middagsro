"""Middagsro's login helper: a real browser for REMA 1000's login.

Since December 2026 REMA 1000's login answers a program with a bot check that only a
browser can run. The helper is a small headless browser (in this repository, folder
middagsro_login). On Home Assistant OS it is an app; on Home Assistant Container it is
a Docker container of its own (ghcr.io/dinnsen/middagsro-login). Middagsro asks it to
log in only when the login without a browser is stopped, and keeps the session
afterwards, so it is seldom needed. E-mail and password go to the helper for each login
and are not stored there.

Where the helper is: an address given in the REMA login form; else the app on Home
Assistant OS; else, on Container, a container on the same machine (127.0.0.1) or on the
same Docker network (middagsro-login).
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
import logging
import re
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
HEALTH_TIMEOUT = 5
# Where a Docker container of the helper answers on Container: published on the same
# machine (Home Assistant with host networking), or by name on the same Docker network.
CONTAINER_URLS = (f"http://127.0.0.1:{PORT}", f"http://middagsro-login:{PORT}")
# The oldest helper that can log in. Raised when REMA changes its login so that only a
# newer helper gets through; older ones get a repair telling how to update.
MIN_VERSION = "1.2.0"
OLD_VERSION = "1.0.2"  # helpers before 1.1.0 do not say their version
ISSUE = "login_helper_missing"  # Repairs: REMA wants a browser and the helper is not there
ISSUE_OUTDATED = "login_helper_outdated"
REPOSITORY = "https://github.com/Dinnsen/ha-middagsro"
DOCS_URL = f"{REPOSITORY}#rema-1000s-bot-check-the-middagsro-login-app"
IMAGE = "ghcr.io/dinnsen/middagsro-login"

type BrowserLogin = Callable[[str, str, str], Awaitable[dict[str, str] | None]]
type BrowserAppCode = Callable[[str, str, str], Awaitable[str | None]]
APP_SITE = "https://shop.rema1000.dk"  # the site the helper logs in at before the app
APP_CODE_VERSION = "1.2.0"  # the first helper that signs in to the REMA app (receipts)


def _on_supervisor(hass: HomeAssistant) -> bool:
    """Home Assistant OS or Supervised: apps exist."""
    try:
        from homeassistant.helpers.hassio import is_hassio  # noqa: PLC0415
    except ImportError:  # pragma: no cover - older Home Assistant
        return False
    return bool(is_hassio(hass))


def on_supervisor(hass: HomeAssistant) -> bool:
    """Whether the helper is an app here (else a Docker container of its own)."""
    return _on_supervisor(hass)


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


def clean_url(url: str | None) -> str | None:
    """An address as typed in the form, without spaces and a trailing slash; None if empty."""
    url = (url or "").strip().rstrip("/")
    if not url:
        return None
    if not re.match(r"^https?://", url, re.IGNORECASE):
        url = f"http://{url}"
    return url


def _version(text: Any) -> tuple[int, ...]:
    """A version as numbers ("1.1.0" -> (1, 1, 0)); nothing readable is (0,)."""
    numbers = tuple(int(part) for part in re.findall(r"\d+", str(text or ""))[:3])
    return numbers or (0,)


async def async_health(hass: HomeAssistant, url: str) -> str | None:
    """The helper's version if it answers at this address, else None."""
    try:
        async with async_get_clientsession(hass).get(
            f"{url}/health", timeout=aiohttp.ClientTimeout(total=HEALTH_TIMEOUT)
        ) as resp:
            if resp.status != 200:
                return None
            data: Any = await resp.json(content_type=None)
    except (aiohttp.ClientError, TimeoutError, ValueError):
        return None
    if not isinstance(data, dict) or data.get("ok") is not True:
        return None
    return str(data.get("version") or OLD_VERSION)


async def async_find(hass: HomeAssistant, configured: str | None = None) -> tuple[str, str | None]:
    """(address, version) of the helper; ("", None) when there is none.

    The version is None when the app is installed but does not answer (stopped): it is
    still the helper to use, and the login says that it did not answer.
    """
    if configured := clean_url(configured):
        version = await async_health(hass, configured)
        return (configured, version) if version else ("", None)
    if _on_supervisor(hass):
        url = helper_url(hass)
        return (url, await async_health(hass, url)) if url else ("", None)
    for url in CONTAINER_URLS:
        if version := await async_health(hass, url):
            return url, version
    return "", None


def _missing(hass: HomeAssistant) -> None:
    """Tell in Repairs that REMA wants a browser and the helper is not there."""
    supervisor = _on_supervisor(hass)
    if supervisor:
        _LOGGER.warning(
            "REMA 1000 wants a browser to log in. Install the app 'Middagsro login' "
            "(Settings > Apps, add the repository %s)",
            REPOSITORY,
        )
    else:
        _LOGGER.warning(
            "REMA 1000 wants a browser to log in. Start the Docker container %s "
            "(see %s), or give its address in Middagsro's REMA login",
            IMAGE,
            DOCS_URL,
        )
    ir.async_create_issue(
        hass,
        DOMAIN,
        ISSUE,
        is_fixable=False,
        severity=ir.IssueSeverity.ERROR,
        translation_key=ISSUE if supervisor else f"{ISSUE}_container",
        translation_placeholders={"repository": REPOSITORY, "image": IMAGE, "docs": DOCS_URL},
        learn_more_url=DOCS_URL,
    )


def _check_version(hass: HomeAssistant, version: str) -> None:
    """A repair when the helper is older than Middagsro needs; gone when it is not."""
    if _version(version) >= _version(MIN_VERSION):
        ir.async_delete_issue(hass, DOMAIN, ISSUE_OUTDATED)
        return
    supervisor = _on_supervisor(hass)
    _LOGGER.warning(
        "Middagsro's login helper is version %s; Middagsro needs %s or newer", version, MIN_VERSION
    )
    ir.async_create_issue(
        hass,
        DOMAIN,
        ISSUE_OUTDATED,
        is_fixable=False,
        severity=ir.IssueSeverity.ERROR,
        translation_key=ISSUE_OUTDATED if supervisor else f"{ISSUE_OUTDATED}_container",
        translation_placeholders={"version": version, "needed": MIN_VERSION, "image": IMAGE},
        learn_more_url=DOCS_URL,
    )


async def _async_post_login(
    hass: HomeAssistant, configured: str | None, payload: dict[str, str]
) -> dict[str, Any] | None:
    """Ask the helper to log in; its answer, or None (the log and Repairs say why)."""
    url, version = await async_find(hass, configured)
    if not url:
        _missing(hass)
        return None
    ir.async_delete_issue(hass, DOMAIN, ISSUE)  # the helper is there now
    if version:
        _check_version(hass, version)  # an old helper is still tried
    try:
        async with async_get_clientsession(hass).post(
            f"{url}/login", json=payload, timeout=aiohttp.ClientTimeout(total=TIMEOUT)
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
    return data if isinstance(data, dict) else None


def browser_login(hass: HomeAssistant, configured: str | None = None) -> BrowserLogin:
    """A function that logs in to REMA 1000 with the helper's browser.

    ``configured``: the helper's address from the REMA login form, if one was given.
    """

    async def login(email: str, password: str, site: str) -> dict[str, str] | None:
        data = await _async_post_login(
            hass, configured, {"email": email, "password": password, "site": site}
        )
        cookies = (data or {}).get("cookies")
        if not isinstance(cookies, dict):
            return None
        return {str(name): str(value) for name, value in cookies.items()}

    return login


def browser_app_code(hass: HomeAssistant, configured: str | None = None) -> BrowserAppCode:
    """A function that signs in to the REMA app (digital receipts) with the helper's browser.

    It gets e-mail, password and the app's sign-in address (with Middagsro's own PKCE
    challenge) and gives the one-time code, which only Middagsro's verifier can use.
    Helpers before 1.2.0 cannot do this; they answer without a code.
    """

    async def sign_in(email: str, password: str, authorize: str) -> str | None:
        data = await _async_post_login(
            hass,
            configured,
            {"email": email, "password": password, "site": APP_SITE, "authorize": authorize},
        )
        code = (data or {}).get("code")
        if not code:
            if data is not None:
                _LOGGER.warning(
                    "Middagsro's login helper did not sign in to the REMA app "
                    "(digital receipts); version %s or newer can",
                    APP_CODE_VERSION,
                )
            return None
        return str(code)

    return sign_in
