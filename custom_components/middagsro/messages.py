"""Errors in Danish for the panel (Home Assistant and the shops word them in English)."""

from __future__ import annotations

import logging
import re

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import translation

from .api import NO_LIST_MESSAGE, RemaAuthError, RemaError, RemaNoListError
from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)

# Who a technical message is about ("Could not reach Bilka ToGo: Cannot connect to host").
_WHO = (("bilka", "BilkaToGo"), ("salling", "BilkaToGo"), ("nemlig", "Nemlig.com"), ("tjek", "Tilbudsaviserne"),
        ("mealie", "Mealie"), ("rema", "REMA 1000"))  # fmt: skip
_ENGLISH = re.compile(
    r"\b(?:could not|cannot|returned|answered|did not|was not|were not|needs a|requires|expired|rejected"
    r"|invalid|unexpected|too many|came back|ha[sd] no|have no|no access|not logged in|gave no|unable"
    r"|failed|timeout|timed out|sign-in|refused)\b",
    re.IGNORECASE,
)
_LOGIN = re.compile(r"\blog ?in\b|logged in|password|authentication|token|sign-in", re.IGNORECASE)


# What only a machine says: a web page, an address, a status, a path.
_TECHNICAL = re.compile(r"<[a-z!/]|https?://|\bHTTP\b|\b[45]\d\d\b|/v\d+/|\{\s*\"", re.IGNORECASE)
_DANISH = re.compile(
    r"[æøå]|\b(?:ikke|igen|prøv|vælg|log ind|og|på|til|med|eller)\b", re.IGNORECASE
)


def plain_danish(text: str, login: bool = False) -> str:
    """A technical English message as the family can use it; a Danish one as it is."""
    if not text or not (_ENGLISH.search(text) or _TECHNICAL.search(text)):
        return text
    low = text.lower()
    who = next((name for word, name in _WHO if word in low), "Butikken")
    if login or _LOGIN.search(text):
        return f"{who} vil have et nyt login. Log ind igen under Enheder og tjenester"
    return f"{who} svarer ikke lige nu. Prøv igen om lidt"


def shop_danish(err: RemaError) -> str:
    """A shop's error (any of them) as a Danish sentence; what it said is in the log."""
    text = str(err)
    if isinstance(err, RemaNoListError):
        return NO_LIST_MESSAGE
    if text and _DANISH.search(text) and not _ENGLISH.search(text) and not _TECHNICAL.search(text):
        return text  # written for the family already
    low = text.lower()
    who = next((name for word, name in _WHO if word in low), "Butikken")
    status = getattr(err, "status", None)
    if isinstance(err, RemaAuthError) or (status in (401, 403) and _LOGIN.search(text)):
        return f"{who} vil have et nyt login. Log ind igen under Enheder og tjenester"
    if isinstance(status, int) and 400 <= status < 500 and status not in (401, 408, 429):
        return f"{who} tog ikke imod det. Prøv igen om lidt, eller ret det i butikkens app"
    return f"{who} svarer ikke lige nu. Prøv igen om lidt"


async def async_danish(hass: HomeAssistant, err: Exception) -> str:
    """The error in Danish, as the panel is."""
    if isinstance(err, RemaError):
        danish = shop_danish(err)
        if danish != str(err):
            _LOGGER.info("%s: %s", type(err).__name__, str(err)[:500])
        return danish
    plain = plain_danish(str(err), isinstance(err, RemaAuthError))
    if plain != str(err):
        _LOGGER.info("%s: %s", type(err).__name__, str(err)[:500])
    key = getattr(err, "translation_key", None)
    if not isinstance(err, HomeAssistantError) or err.translation_domain != DOMAIN or not key:
        return plain
    messages = await translation.async_get_translations(hass, "da", "exceptions", [DOMAIN])
    message = messages.get(f"component.{DOMAIN}.exceptions.{key}.message")
    if not message:
        return plain
    words = {k: plain_danish(str(v)) for k, v in (err.translation_placeholders or {}).items()}
    try:
        return message.format(**words).rstrip(".")
    except (KeyError, IndexError, ValueError):
        return plain
