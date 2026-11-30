"""Middagsro never orders, pays, or chooses a delivery time: those calls are not in the code.

The family finishes every purchase in the shop's own app or website. A change that
brings one of these endpoints into the integration (or its panel) makes this fail.
"""

from __future__ import annotations

from pathlib import Path
import re

import pytest

ROOT = Path(__file__).parent.parent / "custom_components" / "middagsro"

# Ordering, payment, saved cards and choosing a delivery time in each shop.
FORBIDDEN = [
    # Nemlig.com
    r"PlaceOrder",
    r"UpdateDeliveryTime",  # also TryUpdateDeliveryTime
    r"GetCreditCards",
    r"GetCardsFees",
    r"Checkout/",
    # BilkaToGo
    r"shop/v\d+/Checkout",
    r"PlaceOrderV\d",
    r"SetDeliveryDate",
    r"/payment",
    # REMA 1000 (its webshop cart, payment jobs and order callback)
    r"v3/cart",
    r"v3/jobs",
    r"vendor-baskets",
    r"checkoutCallback",
]


def _sources() -> list[Path]:
    return sorted(
        path
        for path in ROOT.rglob("*")
        if path.is_file() and path.suffix in {".py", ".js", ".json", ".yaml"}
    )


def test_sources_are_found() -> None:
    names = {path.name for path in _sources()}
    assert {"nemlig.py", "bilka_cart.py", "api.py", "middagsro-panel.js"} <= names


@pytest.mark.parametrize("pattern", FORBIDDEN)
def test_no_order_or_payment_calls(pattern: str) -> None:
    found = [
        f"{path.relative_to(ROOT)}:{number}"
        for path in _sources()
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
        if re.search(pattern, line)
    ]
    assert not found, f"{pattern} is not allowed in Middagsro: {found}"
