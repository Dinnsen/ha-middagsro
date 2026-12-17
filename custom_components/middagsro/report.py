"""Which products were wrong, counted from what the family changed. Kept in the house.

When a plan is made it notes what each item was bought as (``plan["first"]``). Compared with
the list as it is now, that tells which products the family chose another for or left out as
wrong, and how sure Middagsro had been. Nothing is sent anywhere: the panel can show it, and
the family can tell about it themselves.
"""

from __future__ import annotations

from typing import Any


def wrong_products(plan: dict[str, Any]) -> list[dict[str, Any]]:
    """The items the family put right: {item, was, now, sure}. Not what they have at home,
    nor what the offers changed by themselves."""
    first = plan.get("first") if isinstance(plan.get("first"), dict) else {}
    wrong: list[dict[str, Any]] = []
    for line in plan.get("shopping") or []:
        was = (first or {}).get(str(line.get("name")))
        if not isinstance(was, list) or len(was) != 3 or line.get("have"):
            continue
        if not line.get("reviewed"):
            continue  # nobody looked at it
        number, name, confidence = was
        product = line.get("product") or {}
        left_out = bool(line.get("skipped"))
        if not left_out and int(product.get("id") or 0) == number:
            continue  # kept as it was
        if left_out and not number:
            continue
        wrong.append(
            {
                "item": str(line["name"]),
                "was": name or None,
                "now": None if left_out else str(product.get("name") or "") or None,
                "sure": confidence == "high" and bool(number),
            }
        )
    return wrong


def report(plans: list[dict[str, Any]]) -> dict[str, Any]:
    """Every plan's count of items and of wrong products, newest first, and the sums."""
    rows = []
    for plan in plans:
        if not plan.get("first"):
            continue  # made before this was noted
        wrong = wrong_products(plan)
        rows.append(
            {
                "plan_id": plan["id"],
                "start_date": plan["start_date"],
                "made": (plan.get("made") or {}).get("by"),
                "items": len(plan["first"]),
                "wrong": wrong,
            }
        )
    return {
        "plans": rows,
        "items": sum(row["items"] for row in rows),
        "wrong": sum(len(row["wrong"]) for row in rows),
        "wrong_and_sure": sum(item["sure"] for row in rows for item in row["wrong"]),
    }
