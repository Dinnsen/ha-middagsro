"""Questions per week from run_lines' JSON: python -m tests.mad2.weeks out.json

A week is a random set of 5, 6 or 7 of the dinners (fixed seed); an ingredient asked about
in two of its dinners is one question (one per ingredient per plan)."""

from __future__ import annotations

import json
import pathlib
import random
import re
import sys
from typing import Any


def asked(rows: list[dict[str, Any]]) -> dict[str, set[str]]:
    """Each dinner's questions, by the ingredient's name."""
    out: dict[str, set[str]] = {}
    for row in rows:
        out.setdefault(row["dinner"], set())
        if row.get("review"):
            out[row["dinner"]].add(str(row["name"]).lower())
    return out


def weeks(by_dinner: dict[str, set[str]], size: int, count: int = 20000) -> tuple[float, float]:
    """(share of weeks with at most 2 questions, mean questions a week)."""
    dinners = sorted(by_dinner)
    pick = random.Random(f"mad2-{size}")
    good = total = 0
    for _ in range(count):
        week = pick.sample(dinners, size)
        questions = len(set().union(*(by_dinner[d] for d in week)))
        good += questions <= 2
        total += questions
    return good / count, total / count


def _wrong(row: dict[str, Any]) -> bool:
    """Is a sure line against its label: A (must be asked), P (not bought), or a product
    the label's pattern doesn't fit?"""
    label = str(row.get("label") or "")
    if not label or row.get("state") != "high":
        return False
    if label in ("A", "P"):
        return True
    pattern = label.partition(":")[2]
    return bool(pattern) and not re.search(pattern, str(row.get("product") or ""), re.IGNORECASE)


def main() -> None:
    """Print the questions and the weeks."""
    rows = json.loads(pathlib.Path(sys.argv[1]).read_text(encoding="utf-8"))
    by_dinner = asked(rows)
    for row in rows:
        if row.get("review"):
            print(f"  {row['state']:6} {row['text']} -> {row.get('product')} | {row.get('why')}")
    print(f"{sum(len(q) for q in by_dinner.values())} questions in {len(by_dinner)} dinners")
    wrong = [row for row in rows if _wrong(row)]
    print(f"{len(wrong)} clearly wrong at high (by the labels):")
    for row in wrong:
        print(f"  {row['text']} -> {row.get('product')} (label {row['label']})")
    for size in (5, 6, 7):
        share, mean = weeks(by_dinner, size)
        print(f"{size} dinners: {share:.0%} of weeks with at most 2 questions, mean {mean:.1f}")


if __name__ == "__main__":
    main()
