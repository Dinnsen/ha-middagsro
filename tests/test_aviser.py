"""Tests for 3.1.4b2: every avis that runs on the shopping day, and offers on the right line."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch
from zoneinfo import ZoneInfo

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.middagsro import mealplan as mp
from custom_components.middagsro.api import (
    Catalog,
    Offer,
    RemaClient,
    RemaError,
    is_insert,
    is_week_avis,
    merge_catalogs,
)
from custom_components.middagsro.etilbud import _heading
from custom_components.middagsro.matching import avis_packages, offer_fits
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError

from .conftest import make_product
from .test_mealplan import SHOPPING, START, FakeAI, _generate, ai_answer

DK = ZoneInfo("Europe/Copenhagen")


def avis(label: str, first: str, last: str, count: int) -> Catalog:
    """An avis from the first day to the last, as REMA runs them (danish days)."""
    return Catalog(
        id=label.removeprefix("Uge ").lower(),
        label=label,
        valid_from=datetime.fromisoformat(f"{first}T00:00").replace(tzinfo=DK),
        valid_to=datetime.fromisoformat(f"{last}T23:59:59").replace(tzinfo=DK),
        offer_count=count,
    )


# REMA 1000's real aviser of Christmas 2026.
XMAS = [
    avis("Uge 51A", "2026-12-13", "2026-12-19", 65),
    avis("Uge 51B", "2026-12-17", "2026-12-23", 39),
    avis("Uge 52", "2026-12-20", "2026-12-23", 29),
]


def offer(heading: str, price: float | None = 20.0, **more: Any) -> Offer:
    """An offer of an avis."""
    return Offer(
        **{
            "id": heading,
            "heading": heading,
            "description": None,
            "price": price,
            "pre_price": None,
            "quantity": None,
            "valid_from": None,
            "valid_to": None,
            **more,
        }
    )


def test_a_weeks_own_avis_is_no_insert() -> None:
    """Uge 52 runs inside Uge 51B, but is not a part of it; Uge 42 Indstik is."""
    assert [c.label for c in XMAS if is_week_avis(c, XMAS)] == ["Uge 51A", "Uge 51B", "Uge 52"]
    week = avis("Uge 42", "2026-10-11", "2026-10-17", 120)
    insert = avis("Uge 42 Indstik", "2026-10-15", "2026-10-17", 12)
    assert is_insert(insert, [week, insert])
    unnamed = avis("Torsdagstilbud", "2026-10-15", "2026-10-17", 12)
    assert is_insert(unnamed, [week, unnamed])
    assert merge_catalogs([]) is None
    assert merge_catalogs([week]) is week


@pytest.mark.parametrize(
    ("now", "start", "read"),
    [
        ("2026-12-16", "2026-12-20", "51b,52"),
        ("2026-12-17", "2026-12-20", "51b,52"),  # was refused: "avis not out"
        ("2026-12-19", "2026-12-20", "51b,52"),
        ("2026-12-16", "2026-12-16", "51a"),  # 51B starts the day after
        ("2026-12-17", "2026-12-18", "51a,51b"),
        ("2026-12-21", "2026-12-23", "51b,52"),
    ],
)
async def test_all_aviser_of_the_day(
    hass: HomeAssistant,
    mock_client: MagicMock,
    mock_panel: Any,
    config_entry: MockConfigEntry,
    freezer: Any,
    now: str,
    start: str,
    read: str,
) -> None:
    """A plan sees every avis that runs on its shopping day, and can be made."""
    await hass.config.async_set_time_zone("Europe/Copenhagen")
    freezer.move_to(f"{now}T10:00:00+01:00")
    mock_client.async_get_catalogs.return_value = XMAS
    config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    planner = config_entry.runtime_data.planner
    day = date.fromisoformat(start)
    planner.avis_end(day)
    catalog, _ = await planner._async_offers(day)
    assert catalog is not None
    assert catalog.id == read
    assert mock_client.async_get_offers.call_args.args == (read,)
    with pytest.raises(ServiceValidationError):
        planner.avis_end(date(2026, 12, 24))
    assert await planner._async_offers(date(2026, 12, 24)) == (None, [])


async def test_offers_of_several_aviser(hass: HomeAssistant) -> None:
    """Read from each, and one that is in both only once."""
    rows = {
        "a": [{"id": "1", "heading": "Løg", "pricing": {"price": 6}}],
        "b": [
            {"id": "2", "heading": "LØG", "pricing": {"price": 6}},
            {"id": "3", "heading": "Løg", "pricing": {"price": 9}},
        ],
    }
    client = RemaClient.__new__(RemaClient)
    tjek = AsyncMock(side_effect=lambda _path, params: rows[params["catalog_ids"]])
    with patch.object(client, "_async_tjek", tjek):
        assert [o.id for o in await client.async_get_offers("a,b")] == ["1", "3"]


LINES = {
    "Laks": ("laks", "Fisk"),
    "Hakket oksekød": ("hakket oksekød", "Kød"),
    "Kartofler": ("kartofler", "Frugt & grønt"),
    "Kyllingebryst": ("kyllingebryst", "Kød"),
}


@pytest.mark.parametrize(
    ("line", "heading", "fits"),
    [
        ("Laks", "Røget eller gravad laks", False),
        ("Laks", "REMA 1000 Fersk laksefilet", True),
        ("Laks", "Fersk eller røget laks", True),
        ("Hakket oksekød", "REMA 1000 Hakket dansk oksekød med grønt", False),
        (
            "Hakket oksekød",
            "REMA 1000 Dansk kyllingebrystfilet eller hakket oksekød 15-18%",
            True,
        ),
        ("Kartofler", "Danske brune kartofler", False),
        ("Kartofler", "REMA 1000 Kartofler i glas", False),
        ("Kartofler", "Sanderumgaard Kartofler", True),
        ("Kyllingebryst", "Hatting Burgerboller", False),
        ("Kyllingebryst", "REMA 1000 Kyllingebrystfilet", True),
    ],
)
async def test_is_the_offer_for_the_line(
    init_integration: MockConfigEntry, line: str, heading: str, fits: bool
) -> None:
    """The offers families' plans had on these lines, right and wrong."""
    search, category = LINES[line]
    row = mp.MealPlanner._clean_line({"name": line, "search": search, "category": category})
    assert row is not None
    assert offer_fits(row, offer(heading)) is fits
    # As the AI gave it: the wrong one is taken off.
    planner = init_integration.runtime_data.planner
    row["offer"] = "o0"
    with patch.object(planner, "_async_match_on_day", AsyncMock()):
        await planner._async_price_lines([row], [offer(heading)])
    assert (row["offer"], row["offer_name"]) == (("o0", heading) if fits else (None, None))


def test_brown_potatoes_when_asked_for() -> None:
    """What makes an offer another thing is fine when the line says it too."""
    row = mp.MealPlanner._clean_line({"name": "Brune kartofler", "category": "Frugt & grønt"})
    assert row is not None
    assert offer_fits(row, offer("Danske brune kartofler"))


async def test_the_offers_change_places(init_integration: MockConfigEntry) -> None:
    """A line priced before keeps its offer by name, whatever its number is now."""
    planner = init_integration.runtime_data.planner
    line = {"name": "Kyllingebryst", "search": "kyllingebryst", "offer": "o0"}
    chicken, buns = offer("REMA 1000 Kyllingebrystfilet"), offer("Hatting Burgerboller")
    with patch.object(planner, "_async_match_on_day", AsyncMock()) as match:
        await planner._async_price_lines([line], [chicken, buns])
        await planner._async_price_lines([line], [buns, chicken])
        assert (line["offer"], line["offer_name"]) == ("o1", "REMA 1000 Kyllingebrystfilet")
        await planner._async_price_lines([line], [])  # not read this time
        assert line["offer_name"] == "REMA 1000 Kyllingebrystfilet"
        assert match.call_args.args[2] is None
        await planner._async_price_lines([line], [buns])  # no longer in the avis
        assert (line["offer"], line["offer_name"]) == (None, None)


def test_what_comes_with_it_is_no_size() -> None:
    """Salmon "600 g + 100 g" smoke dust is 600 g, not six of 100 g."""
    salmon = offer("Fersk laksefilet", 89.0, description="Med bøgesmuld\n600 g + 100 g")
    assert avis_packages(600, "g", salmon) == 1
    assert avis_packages(1200, "g", salmon) == 2
    assert avis_packages(600, "g", offer("Laks", description="200-300 g")) == 3


async def test_an_offers_product_without_a_price_yet(
    init_integration: MockConfigEntry, mock_client: MagicMock
) -> None:
    """REMA has no price for a product between the normal one and the offer: it is
    bought at the avis's price, not swapped for a dearer one."""
    planner = init_integration.runtime_data.planner
    filet = make_product(
        1, "KYLLINGEBRYSTFILET", None, underline="280 GR. / REMA 1000", department="Kød"
    )
    diced = make_product(
        2, "KYLLINGEBRYST I TERN", 34.95, underline="250 GR. / REMA 1000", department="Kød"
    )
    mock_client.async_search_products = AsyncMock(return_value=[diced, filet])
    mock_client.async_get_products = AsyncMock(return_value=[filet])
    on_offer = offer("REMA 1000 Kyllingebrystfilet", 25.0, product_ids=(1,))
    mock_client.async_get_offer_products = AsyncMock(return_value=[on_offer])

    def row() -> dict[str, Any]:
        line = planner._clean_line(
            {"name": "Kyllingebryst", "amount": 560, "unit": "g", "offer": "o0", "category": "Kød"}
        )
        assert line is not None
        return line

    line = row()
    await planner._async_price_lines([line], [on_offer])
    assert (line["product"]["id"], line["product"]["price"], line["packages"]) == (1, 25.0, 2)
    assert line["cost"] == 50.0
    assert "offer_missed" not in line
    assert _heading({**line, "id": "x"}) == "REMA 1000 Kyllingebrystfilet"

    # Without a price in the avis either: another product, and not called the offer's.
    unpriced = offer("REMA 1000 Kyllingebrystfilet", None, product_ids=(1,))
    mock_client.async_get_offer_products = AsyncMock(return_value=[unpriced])
    line = row()
    await planner._async_price_lines([line], [unpriced])
    assert line["product"]["id"] == 2
    assert line["offer_missed"] is True
    assert _heading({**line, "id": "x"}) == ""


async def test_the_familys_choice_beats_the_offer(
    init_integration: MockConfigEntry, mock_client: MagicMock
) -> None:
    """The salmon the family always buys, also when another one is on offer."""
    planner = init_integration.runtime_data.planner
    usual = make_product(5, "LAKSEFILET", 69.95, underline="400 GR. / REMA 1000", department="Kød")
    mock_client.async_get_products = AsyncMock(return_value=[usual])
    on_offer = offer("REMA 1000 Laksefileter", 39.0, product_ids=(6,))
    mock_client.async_get_offer_products = AsyncMock(return_value=[on_offer])
    line = planner._clean_line({"name": "Laks", "amount": 400, "unit": "g", "offer": "o0"})
    assert line is not None
    with patch.object(planner.store, "choice_for", return_value={"product_id": 5}):
        await planner._async_price_lines([line], [on_offer])
    assert (line["product"]["id"], line["remembered"], line["offer_missed"]) == (5, True, True)


async def test_told_when_offers_are_not_read(
    hass: HomeAssistant, init_integration: MockConfigEntry, mock_client: MagicMock, ai_task: str
) -> None:
    """A plan made without the week's offers says so."""
    mock_client.async_get_offers.side_effect = RemaError("Tjek is down")
    planner = init_integration.runtime_data.planner
    await _generate(planner, FakeAI(ai_answer(mp.plan_dates(START, 7), SHOPPING)))
    plan = planner.store.latest_plan
    assert {"requirement": mp.NO_OFFERS, "ok": False} in plan["checklist"]
