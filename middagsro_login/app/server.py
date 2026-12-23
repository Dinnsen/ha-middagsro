"""Middagsro login: a headless browser that logs in to REMA 1000 for Middagsro.

POST /login {"email", "password", "site"} -> {"cookies": {...}} for the site, after the
same steps a person takes in a browser. GET /health -> {"ok": true, "version": ...}.

With "authorize" (the REMA app's sign-in address, made by Middagsro with its own
PKCE challenge), the same browser then signs in to the app too and the answer also
holds "code": the one-time code Middagsro exchanges for the app's tokens (digital
receipts). The code is only good with Middagsro's verifier, which never comes here.
Nothing is stored. The log names the steps and addresses (without query), never the
e-mail, password, cookies or codes.

The same program runs as a Home Assistant app (Home Assistant OS) and as a Docker
container of its own (ghcr.io/dinnsen/middagsro-login, for Home Assistant Container).
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import re
import time
from urllib.parse import parse_qs, urljoin, urlsplit

from aiohttp import web
from playwright.async_api import (
    Browser,
    BrowserContext,
    Error as PlaywrightError,
    Page,
    Playwright,
    Response,
    async_playwright,
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
LOG = logging.getLogger("middagsro_login")

VERSION = "1.2.0"  # also in config.yaml; Middagsro asks for it to tell when to update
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
# The REMA app's sign-in (Scan Selv, digital receipts): where it starts, and the app
# address it ends at with the code.
AUTHORIZE = "https://api.digital.rema1000.dk/api/oauth2/authorize?"
APP_CALLBACK = "dk.rema1000.app://"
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


def callback_code(location: str | None) -> str | None:
    """The code in the app address a sign-in ends at; None for any other address."""
    if not location or not location.startswith(APP_CALLBACK):
        return None
    found = parse_qs(urlsplit(location).query).get("code") or [None]
    return found[0]


async def app_code(
    context: BrowserContext, page: Page, url: str, email: str, password: str
) -> str | None:
    """Sign in to the REMA app in the logged-in browser and return its code.

    First as a program follows the addresses (the login just made is remembered, so
    REMA goes straight on to the app address). If REMA shows its login form instead,
    the form is filled in the page, as for the site.
    """
    current = url
    for _ in range(20):
        resp = await context.request.get(current, max_redirects=0, timeout=30000)
        location = resp.headers.get("location")
        if code := callback_code(location):
            LOG.info("Signed in to the REMA app too")
            return code
        if resp.status in (301, 302, 303, 307, 308) and location:
            current = urljoin(current, location)
            continue
        break
    # The login form: fill it in the page and catch the app address on the way.
    found: asyncio.Future[str] = asyncio.get_running_loop().create_future()

    def on_response(response: Response) -> None:
        code = callback_code(response.headers.get("location"))
        if code and not found.done():
            found.set_result(code)

    page.on("response", on_response)
    try:
        # Going on to the app address is no page: the code is caught on the way.
        with contextlib.suppress(PlaywrightError):
            await page.goto(url, wait_until="domcontentloaded", timeout=45000)
        if not found.done():
            await consent(page)
            try:
                await page.wait_for_selector(EMAIL, state="visible", timeout=20000)
                await page.locator(EMAIL).first.fill(email)
                if not await page.locator(PASSWORD).first.is_visible():
                    await page.get_by_role("button", name=NEXT).first.click(timeout=5000)
                await page.wait_for_selector(PASSWORD, state="visible", timeout=20000)
                await page.locator(PASSWORD).first.fill(password)
                await page.locator(PASSWORD).first.press("Enter")
                LOG.info("Sent the app's login form at %s", where(page))
            except (PlaywrightError, TimeoutError):
                if not found.done():
                    LOG.warning("The REMA app's sign-in showed no login form at %s", where(page))
                    return None
        try:
            code = await asyncio.wait_for(asyncio.shield(found), 60)
        except TimeoutError:
            LOG.warning("The REMA app's sign-in gave no code (ended at %s)", where(page))
            return None
        LOG.info("Signed in to the REMA app too")
        return code
    finally:
        page.remove_listener("response", on_response)


async def login(
    email: str, password: str, site: str, authorize: str | None = None
) -> tuple[dict[str, str], str | None]:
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
                code = None
                if authorize:
                    try:
                        code = await app_code(context, page, authorize, email, password)
                    except Exception as err:  # the site's login is still good
                        LOG.warning(
                            "The REMA app's sign-in stopped: %s",
                            re.sub(r"\?\S*", "", str(err))[:300],
                        )
                return cookies, code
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
    authorize = str(body.get("authorize") or "") or None
    if authorize and not authorize.startswith(AUTHORIZE):
        return web.json_response({"error": "only the REMA app's sign-in"}, status=400)
    async with LOCK:
        try:
            cookies, code = await asyncio.wait_for(
                login(email, password, site, authorize), LOGIN_TIMEOUT + 120
            )
        except LoginFailed as err:
            LOG.warning("The login did not work: %s", err)
            return web.json_response({"error": str(err)}, status=502)
        except Exception as err:
            # the message without addresses' queries (they can hold codes)
            LOG.warning("The login stopped: %s", re.sub(r"\?\S*", "", str(err))[:300])
            return web.json_response(
                {"error": f"the browser stopped ({type(err).__name__})"}, status=502
            )
    return web.json_response({"cookies": cookies, "code": code})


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
