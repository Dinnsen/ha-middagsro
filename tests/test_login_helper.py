"""Middagsro's login helper app: found on the internal network, asked to log in."""

from __future__ import annotations

from unittest.mock import patch

import aiohttp
import pytest
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

from custom_components.middagsro.const import DOMAIN
from custom_components.middagsro.login_helper import ISSUE, browser_login, helper_url
from homeassistant.core import HomeAssistant
from homeassistant.helpers import issue_registry as ir

ADDONS = "custom_components.middagsro.login_helper._apps"
HASSIO = "custom_components.middagsro.login_helper._on_supervisor"
URL = "http://abc12345-middagsro-login:8099/login"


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
        assert helper_url(hass) == "http://abc12345-middagsro-login:8099"


async def test_browser_login(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, caplog: pytest.LogCaptureFixture
) -> None:
    login = browser_login(hass)
    with patch(HASSIO, return_value=False):
        assert await login("a", "b", "https://shop.rema1000.dk") is None
    assert "Middagsro login" in caplog.text
    assert ir.async_get(hass).async_get_issue(DOMAIN, ISSUE)  # told in Repairs
    with (
        patch(HASSIO, return_value=True),
        patch(ADDONS, return_value={"abc12345_middagsro_login": {}}),
    ):
        aioclient_mock.post(URL, json={"cookies": {"access_token": "t", "refresh_token": 5}})
        assert await login("a", "b", "https://shop.rema1000.dk") == {
            "access_token": "t",
            "refresh_token": "5",
        }
        assert not ir.async_get(hass).async_get_issue(DOMAIN, ISSUE)  # gone with the app there
        assert aioclient_mock.mock_calls[-1][2] == {
            "email": "a",
            "password": "b",
            "site": "https://shop.rema1000.dk",
        }
        aioclient_mock.clear_requests()
        aioclient_mock.post(URL, status=502, json={"error": "no e-mail field"})
        assert await login("a", "b", "https://shop.rema1000.dk") is None
        assert "no e-mail field" in caplog.text
        aioclient_mock.clear_requests()
        aioclient_mock.post(URL, json={"cookies": "nope"})
        assert await login("a", "b", "https://shop.rema1000.dk") is None
        aioclient_mock.clear_requests()
        aioclient_mock.post(URL, exc=aiohttp.ClientError("down"))
        assert await login("a", "b", "https://shop.rema1000.dk") is None
        assert "did not answer" in caplog.text
