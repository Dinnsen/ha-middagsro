"""Meat and dough by the name of the cut or the dish: 167 names written and labelled before
the first run (tests/r3mad/names150.tsv; the misses of that run are in the report)."""

from __future__ import annotations

from pathlib import Path

import pytest

from custom_components.middagsro import safety

ROWS = [
    line.split("\t")
    for line in (Path(__file__).parent / "r3mad" / "names150.tsv").read_text("utf-8").splitlines()
    if line and not line.startswith("#")
]


@pytest.mark.parametrize(("rule", "want", "name"), [tuple(row[:3]) for row in ROWS])
def test_named_by_its_cut_or_dish(rule: str, want: str, name: str) -> None:
    settings = {
        "allergies": [rule] if rule == "milk" else [],
        "avoid": [] if rule == "milk" else [rule],
    }
    line = {"name": name.lower(), "product": {"id": 1, "name": name}}
    safety.mark_line(line, settings)
    assert bool(line.get("unsafe")) == (want == "has"), line
