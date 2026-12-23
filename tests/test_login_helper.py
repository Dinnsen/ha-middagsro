"""Middagsro's login helper: found (app, Docker container or a given address), asked to log in."""

from __future__ import annotations

from pathlib import Path
import re
from unittest.mock import patch

import aiohttp
import pytest
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

from custom_components.middagsro.const import DOMAIN
from custom_components.middagsro.login_helper import (
    ISSUE,
    ISSUE_OUTDATED,
    MIN_VERSION,
    async_find,
    async_health,
    browser_login,
    clean_url,
    helper_url,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers import issue_registry as ir

ADDONS = "custom_components.middagsro.login_helper._apps"
HASSIO = "custom_components.middagsro.login_helper._on_supervisor"
APP = "http://abc12345-middagsro-login:8099"
URL = f"{APP}/login"
LOCAL = "http://127.0.0.1:8099"
NAMED = "http://middagsro-login:8099"
SITE = "https://shop.rema1000.dk"
ROOT = Path(__file__).parent.parent


def _issue(hass: HomeAssistant, issue: str) -> ir.IssueEntry | None:
    return ir.async_get(hass).async_get_issue(DOMAIN, issue)


async def test_helper_url(hass: HomeAssistant) -> None:
    from custom_components.middagsro.login_helper import _on_supervisor  # noqa: PLC0415

    assert _on_supervisor(hass) is False  # not on Home Assistant OS in the tests
    with patch(HASSIO, return_value=False):
        assert helper_url(hass) is None
    with patch(HASSIO, return_value=True), patch(ADDONS, return_value={"core_ssh": {}}):
        assert helper_url(hass) is None
    with (
        patch(HASSIO, return_value=True),
        patch(ADDONS, return_value={"core_ssh": {}, "abc12345_middagsro_login": {}}),
    ):
        assert helper_url(hass) == APP


def test_clean_url() -> None:
    assert clean_url(None) is None
    assert clean_url("  ") is None
    assert clean_url(" 192.168.1.20:8099/ ") == "http://192.168.1.20:8099"
    assert clean_url("https://nas.local:8099") == "https://nas.local:8099"


async def test_health(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    aioclient_mock.get(f"{LOCAL}/health", json={"ok": True, "version": "1.1.0"})
    assert await async_health(hass, LOCAL) == "1.1.0"
    aioclient_mock.clear_requests()
    aioclient_mock.get(f"{LOCAL}/health", json={"ok": True})  # 1.0.x says no version
    assert await async_health(hass, LOCAL) == "1.0.2"
    for answer in (
        {"status": 404},
        {"json": {"ok": False}},
        {"json": ["ok"]},
        {"text": "<html>"},
        {"exc": aiohttp.ClientError("refused")},
        {"exc": TimeoutError()},
    ):
        aioclient_mock.clear_requests()
        aioclient_mock.get(f"{LOCAL}/health", **answer)
        assert await async_health(hass, LOCAL) is None, answer


async def test_find(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """A given address first, else the app on HA OS, else a container on Container."""
    # Container: the same machine first, then the name on a shared Docker network.
    aioclient_mock.get(f"{LOCAL}/health", exc=aiohttp.ClientError("refused"))
    aioclient_mock.get(f"{NAMED}/health", json={"ok": True, "version": "1.1.0"})
    assert await async_find(hass) == (NAMED, "1.1.0")
    aioclient_mock.clear_requests()
    aioclient_mock.get(f"{LOCAL}/health", json={"ok": True, "version": "1.1.0"})
    assert await async_find(hass) == (LOCAL, "1.1.0")
    aioclient_mock.clear_requests()
    aioclient_mock.get(f"{LOCAL}/health", status=404)
    aioclient_mock.get(f"{NAMED}/health", exc=aiohttp.ClientError("no such host"))
    assert await async_find(hass) == ("", None)
    # A given address: only that one, and it must answer.
    aioclient_mock.clear_requests()
    aioclient_mock.get("http://nas:8099/health", json={"ok": True, "version": "1.1.0"})
    assert await async_find(hass, "nas:8099/") == ("http://nas:8099", "1.1.0")
    aioclient_mock.clear_requests()
    aioclient_mock.get("http://nas:8099/health", status=500)
    assert await async_find(hass, "http://nas:8099") == ("", None)
    # HA OS: the app, also when it is stopped (the login then says it did not answer).
    aioclient_mock.clear_requests()
    aioclient_mock.get(f"{APP}/health", exc=aiohttp.ClientError("stopped"))
    with patch(HASSIO, return_value=True), patch(ADDONS, return_value={}):
        assert await async_find(hass) == ("", None)
    with (
        patch(HASSIO, return_value=True),
        patch(ADDONS, return_value={"abc12345_middagsro_login": {}}),
    ):
        assert await async_find(hass) == (APP, None)
    assert not any(str(call[1]).startswith(LOCAL) for call in aioclient_mock.mock_calls)


async def test_browser_login(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, caplog: pytest.LogCaptureFixture
) -> None:
    login = browser_login(hass)
    with patch(HASSIO, return_value=True), patch(ADDONS, return_value={}):
        assert await login("a", "b", SITE) is None
    assert "Middagsro login" in caplog.text
    issue = _issue(hass, ISSUE)
    assert issue is not None
    assert issue.translation_key == ISSUE  # told in Repairs: install the app
    with (
        patch(HASSIO, return_value=True),
        patch(ADDONS, return_value={"abc12345_middagsro_login": {}}),
    ):
        aioclient_mock.get(f"{APP}/health", json={"ok": True, "version": "1.1.0"})
        aioclient_mock.post(URL, json={"cookies": {"access_token": "t", "refresh_token": 5}})
        assert await login("a", "b", SITE) == {"access_token": "t", "refresh_token": "5"}
        assert not _issue(hass, ISSUE)  # gone with the app there
        assert aioclient_mock.mock_calls[-1][2] == {"email": "a", "password": "b", "site": SITE}
        aioclient_mock.clear_requests()
        aioclient_mock.get(f"{APP}/health", json={"ok": True})
        aioclient_mock.post(URL, status=502, json={"error": "no e-mail field"})
        assert await login("a", "b", SITE) is None
        assert "no e-mail field" in caplog.text
        aioclient_mock.clear_requests()
        aioclient_mock.get(f"{APP}/health", json={"ok": True})
        aioclient_mock.post(URL, json={"cookies": "nope"})
        assert await login("a", "b", SITE) is None
        aioclient_mock.clear_requests()
        aioclient_mock.get(f"{APP}/health", exc=aiohttp.ClientError("stopped"))
        aioclient_mock.post(URL, exc=aiohttp.ClientError("down"))
        assert await login("a", "b", SITE) is None
        assert "did not answer" in caplog.text


async def test_browser_login_on_container(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, caplog: pytest.LogCaptureFixture
) -> None:
    """On Container: the Docker container is found by itself, or at the given address."""
    login = browser_login(hass)
    aioclient_mock.get(f"{LOCAL}/health", exc=aiohttp.ClientError("refused"))
    aioclient_mock.get(f"{NAMED}/health", exc=aiohttp.ClientError("no such host"))
    assert await login("a", "b", SITE) is None
    issue = _issue(hass, ISSUE)
    assert issue is not None
    assert issue.translation_key == f"{ISSUE}_container"  # told how to start the container
    assert issue.translation_placeholders is not None
    assert issue.translation_placeholders["image"] == "ghcr.io/dinnsen/middagsro-login"
    assert "ghcr.io/dinnsen/middagsro-login" in caplog.text

    aioclient_mock.clear_requests()
    aioclient_mock.get(f"{LOCAL}/health", json={"ok": True, "version": "1.1.0"})
    aioclient_mock.post(f"{LOCAL}/login", json={"cookies": {"access_token": "t"}})
    assert await login("a", "b", SITE) == {"access_token": "t"}
    assert not _issue(hass, ISSUE)

    given = browser_login(hass, "http://nas:8099")
    aioclient_mock.clear_requests()
    aioclient_mock.get("http://nas:8099/health", json={"ok": True, "version": "1.1.0"})
    aioclient_mock.post("http://nas:8099/login", json={"cookies": {"access_token": "n"}})
    assert await given("a", "b", SITE) == {"access_token": "n"}


@pytest.mark.parametrize("supervisor", [True, False])
async def test_outdated_helper(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, supervisor: bool
) -> None:
    """A helper older than Middagsro needs gets a repair, and is still tried."""
    url = APP if supervisor else LOCAL
    login = browser_login(hass)
    aioclient_mock.get(f"{url}/health", json={"ok": True, "version": "1.0.2"})
    aioclient_mock.post(f"{url}/login", json={"cookies": {"access_token": "t"}})
    with (
        patch(HASSIO, return_value=supervisor),
        patch(ADDONS, return_value={"abc12345_middagsro_login": {}}),
        patch("custom_components.middagsro.login_helper.MIN_VERSION", "1.2.0"),
    ):
        assert await login("a", "b", SITE) == {"access_token": "t"}
    issue = _issue(hass, ISSUE_OUTDATED)
    assert issue is not None
    assert issue.translation_key == (
        ISSUE_OUTDATED if supervisor else f"{ISSUE_OUTDATED}_container"
    )
    assert issue.translation_placeholders is not None
    assert issue.translation_placeholders["needed"] == "1.2.0"
    aioclient_mock.clear_requests()
    aioclient_mock.get(f"{url}/health", json={"ok": True, "version": MIN_VERSION})
    aioclient_mock.post(f"{url}/login", json={"cookies": {"access_token": "t"}})
    with (
        patch(HASSIO, return_value=supervisor),
        patch(ADDONS, return_value={"abc12345_middagsro_login": {}}),
    ):
        assert await login("a", "b", SITE) == {"access_token": "t"}
    assert not _issue(hass, ISSUE_OUTDATED)  # gone once it is new enough


def test_versions_agree() -> None:
    """The app's version (config.yaml) is the one its /health tells, and not too old."""
    config = (ROOT / "middagsro_login" / "config.yaml").read_text(encoding="utf-8")
    server = (ROOT / "middagsro_login" / "app" / "server.py").read_text(encoding="utf-8")
    changes = (ROOT / "middagsro_login" / "CHANGELOG.md").read_text(encoding="utf-8")
    app = re.search(r'^version: "([^"]+)"', config, re.M)
    code = re.search(r'^VERSION = "([^"]+)"', server, re.M)
    assert app
    assert code
    assert app.group(1) == code.group(1)
    assert f"## {app.group(1)}" in changes
    assert tuple(map(int, app.group(1).split("."))) >= tuple(map(int, MIN_VERSION.split(".")))


def test_translations_have_the_repairs() -> None:
    """Every repair the helper can raise has a text in both languages."""
    import json  # noqa: PLC0415

    for language in ("en", "da"):
        path = ROOT / "custom_components" / "middagsro" / "translations" / f"{language}.json"
        issues = json.loads(path.read_text(encoding="utf-8"))["issues"]
        for key in (ISSUE, f"{ISSUE}_container", ISSUE_OUTDATED, f"{ISSUE_OUTDATED}_container"):
            assert issues[key]["title"]
            assert issues[key]["description"]


async def test_browser_app_code(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, caplog: pytest.LogCaptureFixture
) -> None:
    """The helper signs in to the REMA app and gives the code (receipts)."""
    from custom_components.middagsro.login_helper import APP_SITE, browser_app_code  # noqa: PLC0415

    sign_in = browser_app_code(hass)
    authorize = "https://api.digital.rema1000.dk/api/oauth2/authorize?client_id=scan-and-pay"
    aioclient_mock.get(f"{LOCAL}/health", json={"ok": True, "version": "1.2.0"})
    aioclient_mock.post(f"{LOCAL}/login", json={"cookies": {"access_token": "t"}, "code": "C"})
    assert await sign_in("a", "b", authorize) == "C"
    assert aioclient_mock.mock_calls[-1][2] == {
        "email": "a",
        "password": "b",
        "site": APP_SITE,
        "authorize": authorize,
    }
    # An older helper answers without a code: told in the log.
    aioclient_mock.clear_requests()
    aioclient_mock.get(f"{LOCAL}/health", json={"ok": True, "version": "1.1.0"})
    aioclient_mock.post(f"{LOCAL}/login", json={"cookies": {"access_token": "t"}})
    assert await sign_in("a", "b", authorize) is None
    assert "did not sign in to the REMA app" in caplog.text
    # No helper at all: nothing, and Repairs says so.
    aioclient_mock.clear_requests()
    aioclient_mock.get(f"{LOCAL}/health", exc=aiohttp.ClientError("refused"))
    aioclient_mock.get(f"{NAMED}/health", exc=aiohttp.ClientError("no such host"))
    assert await sign_in("a", "b", authorize) is None
    assert _issue(hass, ISSUE) is not None
