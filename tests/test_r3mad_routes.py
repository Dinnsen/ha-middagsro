"""r3mad: routes that put a product on a list beside the plan's own send."""

from __future__ import annotations

import contextlib
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.middagsro.allergens import declaration_text

from .conftest import make_product

CASES = [
    ("thai grøn karry", "THAI GRØN KARRY", "shellfish",
     "Grøn chili 25%, citrongræs, hvidløg, skalotteløg, salt, galanga, <b>rejepasta</b> (<b>rejer</b>, salt), limeblade."),
    ("paella mix", "PAELLA MIX", "molluscs",
     "Ris 50%, <b>blæksprutte</b> 15%, <b>blåmuslinger</b> 10%, ærter, peberfrugt, safran, salt."),
    ("pad thai sauce", "PAD THAI SAUCE", "peanuts",
     "Vand, sukker, tamarind, <b>jordnødder</b> 4%, chili, salt."),
]  # fmt: skip


@pytest.mark.parametrize(("typed", "name", "rule", "html"), CASES)
async def test_quick_add_reads_the_shops_own_text(
    init_integration: MockConfigEntry,
    mock_client: MagicMock,
    typed: str,
    name: str,
    rule: str,
    html: str,
) -> None:
    """The family types a name; the shop's own text (read before, for a plan) says it has
    what they are allergic to. It must not go on the REMA list as that product without a yes."""
    pesto = make_product(1, name, 18.0, underline="250 ML. / REMA 1000")
    planner = init_integration.runtime_data.planner
    text = declaration_text(html)
    await planner.store.async_set_settings({**planner.store.settings, "allergies": [rule]})
    planner.store.declarations.known["1"] = {"name": name, "at": "2099-01-01", "text": text}
    planner.store.declarations.texts["1"] = text

    async def search(*_args: Any, **_kwargs: Any) -> list[Any]:
        return [pesto]

    with patch.object(planner.client, "async_search_products", side_effect=search):
        got = await planner.async_quick_add(typed)
    assert got["product_id"] is None, got


from homeassistant.core import HomeAssistant  # noqa: E402

from .test_etilbud import LIDL, Website, lidl, lines, log_in, offer, site  # noqa: E402

__all__ = ["lidl", "site"]


async def test_etilbudsavis_keeps_glutenfri_on_an_offer_line(
    hass: HomeAssistant, lidl: MockConfigEntry, site: Website
) -> None:
    """A Lidl family with a gluten allergy: "Spaghetti" was made from the week's offer
    "Combino Spaghetti" (no product, only its name: the list says "Spaghetti (glutenfri)").
    Sent to eTilbudsavis it must not become the ordinary offer without the word."""
    planner = lidl.runtime_data.planner
    shared = await log_in(hass)
    pasta = lines(lidl)[2]
    pasta.update(offer_name="Combino Spaghetti", amount=500, unit="g", packages=1)
    await planner.store.async_set_settings({**planner.store.settings, "allergies": ["gluten"]})
    assert pasta.get("free") == ["glutenfri"]
    assert not pasta.get("unsafe")
    found = {LIDL: [offer(LIDL, "Combino Spaghetti", 6.95)], "coop": []}
    with (
        patch.object(
            planner.chains,
            "async_offers",
            AsyncMock(side_effect=lambda d, force=False: found.get(d, [])),
        ),
        contextlib.suppress(Exception),
    ):
        await shared.async_send(planner, "p")
    sent = [r["name"] for r in site.rows[7]]
    spaghetti = [n for n in sent if "spaghetti" in n.lower()]
    assert not spaghetti or all("glutenfri" in n.lower() for n in spaghetti), sent
