"""Tests for the digital receipts (kvitteringer) client."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from yarl import URL

from custom_components.middagsro import api
from custom_components.middagsro.api import (
    Receipt,
    ReceiptItem,
    RemaApiError,
    RemaAuthError,
    RemaClient,
)
from custom_components.middagsro.groups import GROUPS, group_of
from custom_components.middagsro.receipts import (
    aggregate_items,
    line_total,
    receipt_groups,
    receipt_summary,
    spending_overview,
)
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError

from .test_api import FakeResponse, FakeSession, logged_in, login_routes, token

RECEIPTS_URL = api.RECEIPTS_URL


def _sample(**over: object) -> dict:
    """A receipt as the backend returns it (reverse-engineered field names)."""
    raw = {
        "id": "r-100",
        "displayId": "2026-0001",
        "paymentDate": 1_760_000_000_000,  # epoch milliseconds
        "totalPrice": 14995,  # øre -> 149.95 kr
        "totalPriceString": "149,95",
        "totalDiscount": 500,
        "totalVat": 2999,
        "paymentSource": "mobilepay",
        "paymentProvider": {"cardType": "VISA", "maskedPan": "**** 4417"},
        "store": {
            "storeNumber": "123",
            "name": "REMA 1000 Kolding",
            "zip": "6000",
            "city": "Kolding",
        },
        "items": [
            {
                "shelfText1": "LETMÆLK",
                "shelfText2": "1 LTR",
                "price": 1095,
                "quantity": 2,
                "vat": 100,
            },
            {"shelfText1": "RUGBRØD", "price": 2500},
        ],
    }
    raw.update(over)
    return raw


# --------------------------------------------------------------- parsing


def test_kroner_from_ore_and_strings() -> None:
    """Øre integers become kroner; decimal strings are read as kroner."""
    assert api._kroner(14995) == 149.95
    assert api._kroner(0) == 0.0
    assert api._kroner("1095") == 10.95  # a bare integer string is øre
    assert api._kroner("149,95") == 149.95
    assert api._kroner("149.95") == 149.95
    assert api._kroner(None) is None
    assert api._kroner("") is None
    assert api._kroner(True) is None


def test_receipt_time() -> None:
    """Receipt timestamps come as epoch millis, epoch seconds or ISO strings."""
    assert api._receipt_time(1_760_000_000_000) == datetime.fromtimestamp(1_760_000_000, UTC)
    assert api._receipt_time(1_760_000_000) == datetime.fromtimestamp(1_760_000_000, UTC)
    assert api._receipt_time("2026-01-02T03:04:05Z") == datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC)
    assert api._receipt_time(None) is None
    assert api._receipt_time("nonsense") is None


def test_receipt_from_api() -> None:
    """A full receipt is read, with øre turned to kroner and lines parsed."""
    receipt = Receipt.from_api(_sample())
    assert receipt.id == "r-100"
    assert receipt.display_id == "2026-0001"
    assert receipt.date == datetime.fromtimestamp(1_760_000_000, UTC)
    assert receipt.total == 149.95
    assert receipt.total_string == "149,95"
    assert receipt.total_discount == 5.0
    assert receipt.card_type == "VISA"
    assert receipt.masked_pan == "**** 4417"
    assert receipt.store is not None
    assert receipt.store.name == "REMA 1000 Kolding"
    assert receipt.store.city == "Kolding"
    assert [item.name for item in receipt.items] == ["LETMÆLK 1 LTR", "RUGBRØD"]
    assert receipt.items[0].price == 10.95
    assert receipt.items[0].quantity == 2
    assert receipt.items[1].price == 25.0


def test_receipt_skips_bad_lines_but_keeps_receipt() -> None:
    """A line that cannot be read is dropped; the receipt is still returned."""
    receipt = Receipt.from_api(
        _sample(items=["not-an-object", {"shelfText1": "ÆG", "price": 2000}])
    )
    assert [item.name for item in receipt.items] == ["ÆG"]
    assert receipt.items[0].price == 20.0


def test_receipt_requires_an_id() -> None:
    """A receipt without any id is rejected (the caller skips it)."""
    with pytest.raises(ValueError):
        Receipt.from_api({"totalPrice": 100})


def test_receipt_as_dict_round_trips() -> None:
    """The service response shape is JSON-friendly."""
    data = Receipt.from_api(_sample()).as_dict()
    assert data["total"] == 149.95
    assert data["store"]["name"] == "REMA 1000 Kolding"
    assert data["items"][0] == {
        "name": "LETMÆLK 1 LTR",
        "quantity": 2,
        "price": 10.95,
        "deposit": None,
        "discount": None,
        "vat": 1.0,
    }
    assert data["date"] == datetime.fromtimestamp(1_760_000_000, UTC).isoformat()


def test_receipt_item_from_api_minimal() -> None:
    """A line with only a price still parses, with a fallback name."""
    item = ReceiptItem.from_api({"price": 999})
    assert item.name == "Vare"
    assert item.price == 9.99


def test_store_nested_address() -> None:
    """The store's address can be a nested object, not just flat keys."""
    store = api.ReceiptStore.from_api(
        {
            "name": "Kolding",
            "storeNumber": "446",
            "address": {
                "address1": "Drejensvej 2",
                "address2": "v/ Rasmus Brødsgaard Christensen",
                "zip": "6000",
                "city": "Kolding",
            },
            "phone": "88526993",
            "cvr": "25519485",
        }
    )
    assert store is not None
    assert store.address == "Drejensvej 2"
    assert store.address2 == "v/ Rasmus Brødsgaard Christensen"
    assert store.zip == "6000"
    assert store.city == "Kolding"
    assert store.phone == "88526993"
    assert store.cvr == "25519485"


def test_store_flat_and_string_address() -> None:
    """Flat keys and a plain-string address both still work."""
    flat = api.ReceiptStore.from_api(
        {"storeName": "Valby", "address1": "Gl. Køge Landevej 1", "zip": "2500", "city": "Valby"}
    )
    assert flat is not None and flat.address == "Gl. Køge Landevej 1" and flat.city == "Valby"
    plain = api.ReceiptStore.from_api({"name": "X", "address": "Hovedgaden 3"})
    assert plain is not None and plain.address == "Hovedgaden 3" and plain.zip is None


def test_receipt_gross_computed_and_explicit() -> None:
    """Gross is the paid total plus discounts, or read straight when provided."""
    receipt = Receipt.from_api(
        _sample(totalPrice=16875, totalDiscount=3395, store={"name": "Kolding"})
    )
    assert receipt.total == 168.75
    assert receipt.gross == 202.70  # 168.75 + 33.95
    explicit = Receipt.from_api(_sample(grossSubtotal=20000))
    assert explicit.gross == 200.0


def test_receipt_from_dict_round_trip() -> None:
    """A persisted receipt rebuilds with its lines, store and amounts."""
    original = Receipt.from_api(
        _sample(
            grossSubtotal=16000,
            store={
                "name": "Kolding",
                "storeNumber": "446",
                "address": {"address1": "Drejensvej 2", "zip": "6000", "city": "Kolding"},
            },
        )
    )
    rebuilt = Receipt.from_dict(original.as_dict())
    assert rebuilt.id == original.id
    assert rebuilt.total == original.total
    assert rebuilt.gross == original.gross
    assert rebuilt.store is not None and rebuilt.store.city == "Kolding"
    assert rebuilt.store.address == "Drejensvej 2"
    assert [i.name for i in rebuilt.items] == [i.name for i in original.items]
    assert rebuilt.items[0].quantity == 2 and rebuilt.items[0].price == 10.95


def test_receipt_from_dict_requires_id() -> None:
    """A stored receipt without an id is rejected."""
    with pytest.raises(ValueError):
        Receipt.from_dict({"total": 10})


# --------------------------------------------------------------- aggregation


def _rc(date_ms: str, items: list[dict], rid: str) -> Receipt:
    return Receipt.from_api({"id": rid, "paymentDate": date_ms, "totalPrice": 1000, "items": items})


def test_aggregate_items_counts_prices_and_frequent() -> None:
    """Items roll up across receipts: quantities, unit price range, last buy, flag."""
    receipts = [
        _rc("2026-11-01T10:00:00Z", [{"shelfText1": "Mælk", "price": 1095, "quantity": 1}], "a"),
        _rc(
            "2026-11-10T10:00:00Z",
            [
                {"shelfText1": "Mælk", "price": 995, "quantity": 2},
                {"shelfText1": "Æg", "price": 2000},
            ],
            "b",
        ),
        _rc("2026-11-13T10:00:00Z", [{"shelfText1": "Mælk", "price": 1195, "quantity": 1}], "c"),
    ]
    agg = aggregate_items(receipts)
    assert agg[0]["name"] == "Mælk"  # most bought first
    milk = agg[0]
    assert milk["count"] == 4  # 1 + 2 + 1 quantities
    assert milk["times"] == 3  # three receipts
    assert milk["min_price"] == 9.95  # the price of one piece, not the line's
    assert milk["max_price"] == 11.95
    assert milk["total_spent"] == 42.80  # 10.95 + 2 x 9.95 + 11.95
    assert milk["group"] == "mejeri"
    assert milk["last_date"] == "2026-11-13T10:00:00+00:00"
    assert milk["last_price"] == 11.95
    assert milk["frequent"] is False
    eggs = next(i for i in agg if i["name"] == "Æg")
    assert eggs["count"] == 1 and eggs["frequent"] is False


def test_aggregate_items_flags_frequent_over_five() -> None:
    """An item bought more than five times is flagged."""
    receipts = [
        _rc(f"2026-11-{d:02d}T10:00:00Z", [{"shelfText1": "Kaffe", "price": 3000}], f"r{d}")
        for d in range(1, 8)
    ]
    agg = aggregate_items(receipts)
    assert agg[0]["name"] == "Kaffe"
    assert agg[0]["count"] == 7
    assert agg[0]["frequent"] is True


def test_spending_overview_groups_and_summarises() -> None:
    """Receipts roll up by week/month/year with high, low, average and saved."""
    receipts = [
        Receipt.from_api(
            {
                "id": "s1",
                "paymentDate": "2026-09-10T10:00:00Z",
                "totalPrice": 5000,
                "totalDiscount": 500,
            }
        ),
        Receipt.from_api(
            {
                "id": "s2",
                "paymentDate": "2026-10-05T10:00:00Z",
                "totalPrice": 10000,
                "totalDiscount": 1000,
            }
        ),
        Receipt.from_api(
            {
                "id": "s3",
                "paymentDate": "2026-10-20T10:00:00Z",
                "totalPrice": 20000,
                "totalDiscount": 2000,
            }
        ),
    ]
    overview = spending_overview(receipts)
    assert set(overview) == {"week", "month", "year", "rhythm"}
    month = overview["month"]
    # Two months: sep (50) and oct (100 + 200 = 300).
    assert {b["key"]: b["spent"] for b in month["buckets"]} == {"2026-09": 50.0, "2026-10": 300.0}
    assert month["high"] == {"key": "2026-10", "spent": 300.0}
    assert month["low"] == {"key": "2026-09", "spent": 50.0}
    assert month["avg"] == 175.0  # (50 + 300) / 2
    assert month["saved_total"] == 35.0  # 5 + 10 + 20
    assert month["total"] == 350.0
    year = overview["year"]
    assert {b["key"]: b["spent"] for b in year["buckets"]} == {"2026": 350.0}
    assert year["saved_total"] == 35.0


def test_spending_overview_empty() -> None:
    """No receipts gives empty buckets and zeroed stats."""
    overview = spending_overview([])
    assert overview["week"]["buckets"] == []
    assert overview["rhythm"]["weekdays"] == [[0, 0.0]] * 7
    assert overview["week"]["high"] is None
    assert overview["week"]["avg"] == 0.0


def test_receipt_summary_is_compact() -> None:
    """The list summary carries the amounts and store but not the lines."""
    summary = receipt_summary(
        Receipt.from_api(
            _sample(
                totalPrice=16875, totalDiscount=3395, store={"name": "Kolding", "city": "Kolding"}
            )
        )
    )
    assert summary["total"] == 168.75
    assert summary["gross"] == 202.70
    assert summary["total_discount"] == 33.95
    assert summary["items"] == 2
    assert summary["store"] == "Kolding"
    assert summary["city"] == "Kolding"
    assert "items" in summary and isinstance(summary["items"], int)


def test_line_total_multiplies_the_piece_price() -> None:
    """A line's price is one piece's: two at 9,95 cost 19,90."""
    assert line_total(ReceiptItem(name="Mælk", quantity=2, price=9.95)) == 19.90
    assert line_total(ReceiptItem(name="Mælk", price=9.95)) == 9.95
    assert line_total(ReceiptItem(name="Pose")) is None


def test_group_of_names() -> None:
    """The name decides the varegruppe; what matches nothing is "hjem"."""
    assert group_of("LETMÆLK 1,5% ARLA, ØKOLOGISK") == "mejeri"
    assert group_of("HEL LAKSEFILET REMA 1000") == "kod"
    assert group_of("X-LARGE BLEER REMA 1000, 15-30 KG") == "hjem"
    assert group_of("VEJ SELV SLIK") == "snacks"
    assert group_of("ØKO. BANANER FAIRTRADE LAND/KL.: SE VAREN") == "frugt"
    assert group_of("CHOKO MYSLI REMA 1000") == "brod"
    assert group_of("PEPSI MAX 24 PAK") == "drikke"
    assert group_of("BASMATI RIS REMA 1000") == "kolonial"
    assert group_of("POLITIBIL SPEEDCAR") == "hjem"
    assert group_of(None) == "hjem"
    assert len(GROUPS) == 8


def test_receipt_groups_scale_to_the_total() -> None:
    """The groups keep their shares and add up to what was paid."""
    receipt = Receipt.from_api(
        {
            "id": "g1",
            "paymentDate": "2026-11-15T14:00:00Z",
            "totalPrice": 4000,
            "items": [
                {"shelfText1": "LETMÆLK", "price": 1000, "quantity": 2},
                {"shelfText1": "HAVSALT CHIPS", "price": 1000},
                {"shelfText1": "PANT", "price": 0},
            ],
        }
    )
    groups = receipt_groups(receipt)
    assert groups == {"mejeri": 26.67, "snacks": 13.33}
    assert receipt_summary(receipt)["groups"] == groups
    assert receipt_groups(Receipt.from_api({"id": "g2", "totalPrice": 100})) == {}


def test_spending_overview_weeks_start_on_sunday_and_keep_a_year() -> None:
    """Weeks run Sunday to Saturday, in local time, 52 of them, with groups and days."""
    cph = timezone(timedelta(hours=1))
    receipts = [
        # Saturday 23.30 UTC is Sunday 00.30 in Copenhagen: the next week.
        Receipt.from_api(
            {
                "id": "w1",
                "paymentDate": "2026-11-14T23:30:00Z",
                "totalPrice": 10000,
                "totalDiscount": 1000,
                "items": [{"shelfText1": "HAKKET OKSEKØD", "price": 10000}],
            }
        ),
        Receipt.from_api(
            {"id": "w2", "paymentDate": "2026-11-13T15:00:00Z", "totalPrice": 5000, "items": []}
        ),
    ]
    overview = spending_overview(receipts, cph, date(2026, 11, 19))
    weeks = {b["key"]: b for b in overview["week"]["buckets"]}
    assert len(overview["week"]["buckets"]) == 52
    assert weeks["2026-11-15"]["spent"] == 100.0
    assert weeks["2026-11-15"]["groups"] == {"kod": 100.0}
    assert weeks["2026-11-15"]["days"][0] == 100.0  # Sunday
    assert weeks["2026-11-08"]["days"][5] == 50.0  # Friday
    assert weeks["2026-11-01"]["count"] == 0  # a week without trips is still there
    rhythm = overview["rhythm"]
    assert rhythm["weekdays"][0] == [1, 100.0] and rhythm["weekdays"][5] == [1, 50.0]
    assert rhythm["sunday_hours"][0] == 1 and rhythm["hours"][16] == 1
    assert overview["month"]["buckets"][0]["groups"] == {"kod": 100.0}


# --------------------------------------------------------------- client (scan sign-in)

CALLBACK = "dk.rema1000.app://logincallback?code=THE-CODE"
LOGIN_PAGE = "https://login.rema1000.dk/login"
CONTINUE = "https://login.rema1000.dk/continue"


def _authorize_url() -> str:
    """The exact authorize URL the client builds (PKCE pinned by the test)."""
    return str(
        URL(api.AUTHORIZE_URL).with_query(
            {
                "client_id": api.SCAN_CLIENT_ID,
                "response_type": "code",
                "code_challenge_method": "S256",
                "code_challenge": "CHAL",
                "redirect_uri": api.SCAN_REDIRECT_URI,
                "screen": "login",
                "lang": "da",
            }
        )
    )


def _pin_pkce(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(api, "_pkce_pair", lambda: ("VERIFIER", "CHAL"))


def _route_scan_login(session: object, *, tokens: dict | None = None) -> None:
    """Mock the authorize -> credentials -> code -> token-exchange happy path."""
    session.on("GET", _authorize_url(), FakeResponse(status=200, url=LOGIN_PAGE))
    session.on("POST", api.LOGIN_API_URL, FakeResponse(data={"redirect_uri": CONTINUE}))
    session.on("GET", CONTINUE, FakeResponse(status=302, headers={"Location": CALLBACK}))
    session.on(
        "POST",
        api.TOKEN_NEW_URL,
        FakeResponse(data=tokens or {"accessToken": token(), "refreshToken": "refresh-1"}),
    )


async def test_get_receipts_signs_in_and_reads(monkeypatch: pytest.MonkeyPatch) -> None:
    """A full Scan Selv sign-in yields the receipts, newest first, with a Bearer."""
    _pin_pkce(monkeypatch)
    client, session = await logged_in()
    _route_scan_login(session)
    older = _sample(id="old", paymentDate=1_700_000_000_000)
    newer = _sample(id="new", paymentDate=1_760_000_000_000)
    session.on("GET", RECEIPTS_URL, FakeResponse(data={"data": [older, newer]}))

    receipts = await client.async_get_receipts(limit=10)

    assert [r.id for r in receipts] == ["new", "old"]
    # The code was exchanged with the matching PKCE verifier.
    _m, _u, kwargs = next(c for c in session.calls if c[1] == api.TOKEN_NEW_URL)
    assert kwargs["json"] == {
        "codeVerifier": "VERIFIER",
        "code": "THE-CODE",
        "redirectUri": api.SCAN_REDIRECT_URI,
    }
    # Receipts were read with the Scan Selv Bearer token.
    _m, _u, kwargs = next(c for c in session.calls if c[1] == RECEIPTS_URL)
    assert kwargs["headers"]["Authorization"].startswith("Bearer ")


async def test_get_receipts_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    """``limit`` keeps only the newest few."""
    _pin_pkce(monkeypatch)
    client, session = await logged_in()
    _route_scan_login(session)
    data = {"data": [_sample(id=f"r{i}", paymentDate=1_700_000_000_000 + i) for i in range(5)]}
    session.on("GET", RECEIPTS_URL, FakeResponse(data=data))
    assert len(await client.async_get_receipts(limit=2)) == 2


async def test_get_receipts_handles_bare_list(monkeypatch: pytest.MonkeyPatch) -> None:
    """A plain list (no envelope) is accepted too."""
    _pin_pkce(monkeypatch)
    client, session = await logged_in()
    _route_scan_login(session)
    session.on("GET", RECEIPTS_URL, FakeResponse(data=[_sample()]))
    assert len(await client.async_get_receipts()) == 1


async def test_get_receipts_renews_token() -> None:
    """With a refresh token held, it renews instead of signing in again."""
    client, session = await logged_in()
    client._scan_token = "old-token"
    client._scan_refresh = "refresh-1"
    client._scan_expires_at = 0  # expired
    session.on("POST", api.TOKEN_RENEW_URL, FakeResponse(data={"accessToken": token()}))
    session.on("GET", RECEIPTS_URL, FakeResponse(data=[_sample()]))

    receipts = await client.async_get_receipts()

    assert len(receipts) == 1
    # It renewed; it did not run a full sign-in (no token/new exchange).
    assert all(c[1] != api.TOKEN_NEW_URL for c in session.calls)
    _m, _u, kwargs = next(c for c in session.calls if c[1] == api.TOKEN_RENEW_URL)
    assert kwargs["json"] == {"refreshToken": "refresh-1"}


async def test_get_receipts_renews_on_401(monkeypatch: pytest.MonkeyPatch) -> None:
    """A 401 from the backend forces a renew and one retry."""
    _pin_pkce(monkeypatch)
    client, session = await logged_in()
    _route_scan_login(session)
    client._scan_refresh = "refresh-1"
    session.on("POST", api.TOKEN_RENEW_URL, FakeResponse(data={"accessToken": token()}))
    session.on(
        "GET",
        RECEIPTS_URL,
        FakeResponse(status=401),
        FakeResponse(data=[_sample()]),
    )
    assert len(await client.async_get_receipts()) == 1


async def test_get_receipts_bad_password(monkeypatch: pytest.MonkeyPatch) -> None:
    """A rejected password surfaces as an auth error, not a soft failure."""
    _pin_pkce(monkeypatch)
    client, session = await logged_in()
    session.on("GET", _authorize_url(), FakeResponse(status=200, url=LOGIN_PAGE))
    session.on("POST", api.LOGIN_API_URL, FakeResponse(status=401))
    with pytest.raises(RemaAuthError):
        await client.async_get_receipts()


async def test_get_receipts_server_error(monkeypatch: pytest.MonkeyPatch) -> None:
    """A backend 500 surfaces as a RemaApiError."""
    _pin_pkce(monkeypatch)
    client, session = await logged_in()
    _route_scan_login(session)
    session.on("GET", RECEIPTS_URL, FakeResponse(status=500, text="boom"))
    with pytest.raises(RemaApiError):
        await client.async_get_receipts()


# ------------------------------------------------- live wiring (coordinator, sensors, panel)


def _live_receipts() -> list[Receipt]:
    """Two parsed receipts, newest last so sorting is exercised."""
    return [
        Receipt.from_api(
            {
                "id": "r-2",
                "paymentDate": "2026-10-10T09:00:00Z",
                "totalPrice": 7970,
                "store": {"name": "Kolding", "city": "Kolding"},
                "items": [{"shelfText1": "KAFFE", "price": 3000}],
            }
        ),
        Receipt.from_api(
            {
                "id": "r-1",
                "paymentDate": "2026-10-13T15:21:13Z",
                "totalPrice": 16875,
                "totalDiscount": 3395,
                "store": {
                    "name": "Kolding",
                    "storeNumber": "446",
                    "address": {"address1": "Drejensvej 2", "zip": "6000", "city": "Kolding"},
                },
                "items": [
                    {"shelfText1": "KAFFE", "price": 3000},
                    {"shelfText1": "CHOKOLADEKNAS", "price": 2000, "discount": 200},
                ],
            }
        ),
    ]


async def test_receipts_drive_coordinator_sensors_and_panel(
    hass: object,
    init_integration: object,
    mock_client: object,
    hass_ws_client: object,
) -> None:
    """Fetched receipts populate the store, the sensors, the item stats and the panel."""
    assert isinstance(hass, HomeAssistant)
    mock_client.async_get_receipts.return_value = _live_receipts()
    coordinator = init_integration.runtime_data.receipts
    await coordinator.async_refresh()
    await hass.async_block_till_done()

    # Newest first, and the per-item stats are built.
    assert [r.id for r in coordinator.data] == ["r-1", "r-2"]
    kaffe = next(i for i in coordinator.items if i["name"] == "KAFFE")
    assert kaffe["count"] == 2 and kaffe["times"] == 2
    # The spend overview is built too.
    assert set(coordinator.overview) == {"week", "month", "year", "rhythm"}
    assert coordinator.overview["month"]["total"] == round(168.75 + 79.70, 2)

    # The latest-purchase sensors read the newest receipt.
    total = hass.states.get("sensor.middagsro_latest_purchase")
    gross = hass.states.get("sensor.middagsro_latest_purchase_before_discounts")
    assert total is not None and float(total.state) == 168.75
    assert gross is not None and float(gross.state) == 202.70
    assert total.attributes["discount"] == 33.95

    # The panel state carries the compact list + item stats.
    client = await hass_ws_client(hass)
    await client.send_json({"id": 1, "type": "middagsro/state"})
    state = (await client.receive_json())["result"]
    assert state["receipts"]["count"] == 2
    assert state["receipts"]["list"][0]["id"] == "r-1"
    assert state["receipts"]["list"][0]["gross"] == 202.70

    # One full receipt, with its lines, on demand.
    await client.send_json({"id": 2, "type": "middagsro/receipt", "receipt_id": "r-1"})
    full = await client.receive_json()
    assert full["success"]
    assert full["result"]["store"]["city"] == "Kolding"
    assert len(full["result"]["items"]) == 2

    # An unknown receipt id is a clean error.
    await client.send_json({"id": 3, "type": "middagsro/receipt", "receipt_id": "nope"})
    missing = await client.receive_json()
    assert not missing["success"]


async def test_receipts_booked_into_budget_on_refresh(
    hass: object,
    init_integration: object,
    mock_client: object,
) -> None:
    """With booking on, a refresh turns receipts into budget purchases."""
    store = init_integration.runtime_data.store
    await store.async_set_settings(
        {**store.settings, "monthly_budget": 3000, "book_receipts": True}
    )
    # Book from before the sample receipts so they are included.
    store.settings["book_receipts_since"] = "2026-01-01"
    mock_client.async_get_receipts.return_value = _live_receipts()
    await init_integration.runtime_data.receipts.async_request_refresh()
    await hass.async_block_till_done()
    booked = {p["id"] for p in store.purchases}
    assert {"rcpt_r-1", "rcpt_r-2"} <= booked
    amount = next(p["amount"] for p in store.purchases if p["id"] == "rcpt_r-1")
    assert amount == 168.75


async def test_extra_receipt_logins(
    hass: object,
    init_integration: object,
    mock_client: object,
) -> None:
    """An extra login's receipts are merged, booked and removable."""
    assert isinstance(hass, HomeAssistant)
    coordinator = init_integration.runtime_data.receipts
    mock_client.async_get_receipts.return_value = [
        Receipt.from_api({"id": "mine", "paymentDate": "2026-10-13T10:00:00Z", "totalPrice": 10000})
    ]
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    assert {r.id for r in coordinator.data} == {"mine"}

    # Adding a login builds a fresh client; patch it to a fake member account.
    member = MagicMock()
    member.async_get_receipts = AsyncMock(
        return_value=[
            Receipt.from_api(
                {"id": "hers", "paymentDate": "2026-10-12T10:00:00Z", "totalPrice": 5000}
            )
        ]
    )
    with (
        patch("custom_components.middagsro.coordinator.RemaClient", return_value=member),
        patch("custom_components.middagsro.coordinator.async_create_clientsession"),
    ):
        added = await coordinator.async_add_login("anna@example.dk", "pw", "Anna")
        await hass.async_block_till_done()

    assert added["label"] == "Anna"
    assert {r.id for r in coordinator.data} == {"mine", "hers"}
    public = coordinator.logins_public()
    assert public[0]["email"] == "anna@example.dk"
    assert public[0]["count"] == 1  # one receipt tagged to this login
    assert "password" not in public[0]

    # Removing the login drops its receipt and reports it (for un-booking).
    removed = await coordinator.async_remove_login(added["id"])
    assert removed == ["hers"]
    assert {r.id for r in coordinator.data} == {"mine"}
    assert coordinator.logins_public() == []


async def test_add_login_rejects_bad_credentials(
    hass: object,
    init_integration: object,
) -> None:
    """A login that cannot sign in is refused and not stored."""
    coordinator = init_integration.runtime_data.receipts
    bad = MagicMock()
    bad.async_get_receipts = AsyncMock(side_effect=RemaAuthError("no"))
    with (
        patch("custom_components.middagsro.coordinator.RemaClient", return_value=bad),
        patch("custom_components.middagsro.coordinator.async_create_clientsession"),
        pytest.raises(ServiceValidationError),
    ):
        await coordinator.async_add_login("bad@example.dk", "wrong", "")
    assert coordinator.logins_public() == []


async def test_scan_sign_in_through_the_login_helper(monkeypatch: pytest.MonkeyPatch) -> None:
    """REMA's bot check on the app sign-in: the login helper signs in and gives the code."""
    _pin_pkce(monkeypatch)
    client, session = await logged_in()
    session.on("GET", _authorize_url(), FakeResponse(status=200, url=LOGIN_PAGE))
    session.on(
        "POST",
        api.LOGIN_API_URL,
        FakeResponse(status=202, text="", headers={"x-amzn-waf-action": "challenge"}),
    )
    session.on(
        "POST",
        api.TOKEN_NEW_URL,
        FakeResponse(data={"accessToken": token(), "refreshToken": "refresh-9"}),
    )
    session.on("GET", RECEIPTS_URL, FakeResponse(data=[_sample()]))
    asked: list[tuple[str, str, str]] = []

    async def app_code(email: str, password: str, authorize: str) -> str | None:
        asked.append((email, password, authorize))
        return "HELPER-CODE"

    client._app_code = app_code
    kept: list[dict] = []
    client._keep = kept.append
    session.cookie_jar.update_cookies({"refresh_token": "r"}, URL(api.SITES[0]))
    assert len(await client.async_get_receipts()) == 1
    assert asked == [("family@example.com", "pw", _authorize_url())]
    _m, _u, kwargs = next(c for c in session.calls if c[1] == api.TOKEN_NEW_URL)
    assert kwargs["json"]["code"] == "HELPER-CODE"
    assert kwargs["json"]["codeVerifier"] == "VERIFIER"  # never sent to the helper
    # The app's sign-in is kept, so a restart renews instead of signing in again.
    assert kept[-1]["scan_refresh"] == "refresh-9"
    assert kept[-1]["device_id"] == client._device_id


async def test_scan_bot_check_without_helper(monkeypatch: pytest.MonkeyPatch) -> None:
    """Without the helper (or when it cannot), the bot check is said as such."""
    _pin_pkce(monkeypatch)
    client, session = await logged_in()
    session.on("GET", _authorize_url(), FakeResponse(status=200, url=LOGIN_PAGE))
    session.on(
        "POST",
        api.LOGIN_API_URL,
        FakeResponse(status=202, text="<html>", headers={"Content-Type": "text/html"}),
    )
    with pytest.raises(api.RemaBotCheckError):
        await client.async_get_receipts()

    async def no_code(email: str, password: str, authorize: str) -> str | None:
        return None

    client._app_code = no_code
    with pytest.raises(api.RemaBotCheckError):
        await client.async_get_receipts()


async def test_scan_sign_in_kept_across_restarts() -> None:
    """A kept app sign-in (refresh token and device id) is renewed, not signed in again."""
    session = FakeSession()
    login_routes(session)
    client = RemaClient(
        session,  # type: ignore[arg-type]
        "family@example.com",
        "pw",
        {
            "site": "https://shop.rema1000.dk",
            "cookies": {"refresh_token": "r"},
            "scan_refresh": "refresh-1",
            "device_id": "device-1",
        },
    )
    assert client._scan_refresh == "refresh-1"
    assert client._device_id == "device-1"
    session.on(
        "POST",
        f"{api.SITES[0]}/api/auth/refresh",
        FakeResponse(data={"tokens": {"access_token": token()}}),
    )
    session.on("POST", api.TOKEN_RENEW_URL, FakeResponse(data={"accessToken": token()}))
    session.on("GET", RECEIPTS_URL, FakeResponse(data=[_sample()]))
    await client.async_login()
    assert len(await client.async_get_receipts()) == 1
    assert all(c[1] != api.TOKEN_NEW_URL for c in session.calls)
    _m, _u, kwargs = next(c for c in session.calls if c[1] == RECEIPTS_URL)
    assert kwargs["headers"]["X-App-DeviceId"] == "device-1"


def test_scan_refresh_token_found_nested(caplog: pytest.LogCaptureFixture) -> None:
    """The app's refresh token is found one level down too; without one the field names
    (never values) are logged."""
    client = RemaClient(MagicMock(), "a", "b")
    client._set_scan_token({"accessToken": token(), "tokens": {"refreshToken": "deep"}})
    assert client._scan_refresh == "deep"
    other = RemaClient(MagicMock(), "a", "b")
    with caplog.at_level("DEBUG", logger="custom_components.middagsro.api"):
        other._set_scan_token({"accessToken": token(), "secret": "s3cret"})
    assert other._scan_refresh is None
    assert "fields: accessToken, secret" in caplog.text
    assert "s3cret" not in caplog.text
