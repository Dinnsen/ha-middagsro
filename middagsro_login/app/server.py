"""Middagsro login: a headless browser that logs in to REMA 1000 for Middagsro.

POST /login {"email", "password", "site"} -> {"cookies": {...}} for the site, after the
same steps a person takes in a browser. GET /health -> {"ok": true, "version": ...}.
Nothing is stored. The log names the steps and addresses (without query), never the
e-mail, password, cookies or codes.

The same program runs as a Home Assistant app (Home Assistant OS) and as a Docker
container of its own (ghcr.io/dinnsen/middagsro-login, for Home Assistant Container).
"""

from __future__ import annotations

import asyncio
import logging
import re
import time
from urllib.parse import urlsplit

from aiohttp import web
from playwright.async_api import (
    Browser,
    Error as PlaywrightError,
    Page,
    Playwright,
    async_playwright,
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
LOG = logging.getLogger("middagsro_login")

VERSION = "1.1.0"  # also in config.yaml; Middagsro asks for it to tell when to update
PORT = 8099
SITES = ("https://shop.rema1000.dk", "https://rema1000.dk")
LOGIN_TIMEOUT = 120  # seconds for the whole login
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
EMAIL = "input[type=email], input[name=email], input[autocomplete=username], input[id*=email i]"
PASSWORD = "input[type=password]"
# Cookie banners: the most private choice first.
CONSENT = re.compile(
    r"^(afvis alle|afvis|kun nødvendige|tillad kun nødvendige|tillad nødvendige|"
    r"accepter alle|tillad alle|ok)$",
    re.IGNORECASE,
)
NEXT = re.compile(r"^(log ind|login|fortsæt|næste|videre)$", re.IGNORECASE)

LOCK = asyncio.Lock()  # one login at a time
STATE: dict[str, Playwright | Browser | None] = {"pw": None, "browser": None}


def where(page: Page) -> str:
    """The page's address without the query (it can hold codes)."""
    url = urlsplit(page.url)
    return f"{url.scheme}://{url.netloc}{url.path}"


class LoginFailed(Exception):
    """A step did not work; the message says which."""


async def browser() -> Browser:
    found = STATE["browser"]
    if isinstance(found, Browser) and found.is_connected():
        return found
    if STATE["pw"] is None:
        STATE["pw"] = await async_playwright().start()
    pw = STATE["pw"]
    assert isinstance(pw, Playwright)
    started = await pw.chromium.launch(
        headless=True,
        # Docker gives /dev/shm only 64 MB, too little for Chromium: use /tmp instead.
        args=[
            "--disable-blink-features=AutomationControlled",
            "--no-sandbox",
            "--disable-dev-shm-usage",
        ],
    )
    STATE["browser"] = started
    return started


async def consent(page: Page) -> None:
    """Close a cookie banner if there is one (the most private choice)."""
    try:
        button = page.get_by_role("button", name=CONSENT).first
        if await button.is_visible(timeout=1500):
            await button.click(timeout=3000)
            LOG.info("Closed the cookie banner")
    except Exception:
        return


async def login(email: str, password: str, site: str) -> dict[str, str]:
    context = await (await browser()).new_context(
        locale="da-DK",
        timezone_id="Europe/Copenhagen",
        user_agent=USER_AGENT,
        viewport={"width": 1280, "height": 900},
    )
    await context.add_init_script(
        "Object.defineProperty(navigator, 'webdriver', {get: () => undefined})"
    )
    page = await context.new_page()
    try:
        LOG.info("Opening the login from %s", site)
        await page.goto(
            f"{site}/konto/auth?redirect_uri=/konto", wait_until="domcontentloaded", timeout=45000
        )
        await consent(page)
        try:
            await page.wait_for_selector(EMAIL, state="visible", timeout=30000)
        except Exception as err:
            raise LoginFailed(f"no e-mail field at {where(page)} ({await page.title()!r})") from err
        await page.locator(EMAIL).first.fill(email)
        if not await page.locator(PASSWORD).first.is_visible():
            # a form in two steps: the e-mail first
            await page.get_by_role("button", name=NEXT).first.click(timeout=5000)
        try:
            await page.wait_for_selector(PASSWORD, state="visible", timeout=20000)
        except Exception as err:
            raise LoginFailed(f"no password field at {where(page)}") from err
        await page.locator(PASSWORD).first.fill(password)
        await page.locator(PASSWORD).first.press("Enter")
        LOG.info("Sent the login form at %s", where(page))
        # Logged in when the site has its access token cookie.
        ends = time.monotonic() + LOGIN_TIMEOUT
        while time.monotonic() < ends:
            cookies = {c["name"]: c["value"] for c in await context.cookies(site)}
            if cookies.get("access_token"):
                LOG.info("Logged in (%d cookies for %s)", len(cookies), site)
                return cookies
            try:
                text = (await page.content()).lower()
            except PlaywrightError:  # the page is moving on (the login goes through)
                await asyncio.sleep(1)
                continue
            if "captcha" in text and "awswaf" not in text:
                raise LoginFailed(f"REMA 1000 asks for a picture check at {where(page)}")
            if re.search(r"forkert (e-?mail|adgangskode)|wrong (e-?mail|password)", text):
                raise LoginFailed("REMA 1000 says the e-mail or password is wrong")
            await asyncio.sleep(1)
        raise LoginFailed(
            f"no session after the login, ended at {where(page)} ({await page.title()!r})"
        )
    finally:
        await context.close()


async def handle_login(request: web.Request) -> web.Response:
    try:
        body = await request.json()
    except ValueError:
        return web.json_response({"error": "not JSON"}, status=400)
    email, password, site = (str(body.get(k) or "") for k in ("email", "password", "site"))
    if not email or not password or site not in SITES:
        return web.json_response(
            {"error": "e-mail, password and a REMA 1000 site are needed"}, status=400
        )
    async with LOCK:
        try:
            cookies = await asyncio.wait_for(login(email, password, site), LOGIN_TIMEOUT + 60)
        except LoginFailed as err:
            LOG.warning("The login did not work: %s", err)
            return web.json_response({"error": str(err)}, status=502)
        except Exception as err:
            # the message without addresses' queries (they can hold codes)
            LOG.warning("The login stopped: %s", re.sub(r"\?\S*", "", str(err))[:300])
            return web.json_response(
                {"error": f"the browser stopped ({type(err).__name__})"}, status=502
            )
    return web.json_response({"cookies": cookies})


async def handle_health(request: web.Request) -> web.Response:
    return web.json_response({"ok": True, "version": VERSION})


def main() -> None:
    app = web.Application()
    app.router.add_post("/login", handle_login)
    app.router.add_get("/health", handle_health)
    LOG.info("Middagsro login %s is ready on port %s", VERSION, PORT)
    web.run_app(app, port=PORT, print=None)


if __name__ == "__main__":
    main()
