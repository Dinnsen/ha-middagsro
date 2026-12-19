"""r5mad: 159 fresh product names with an allergen and 30 that are free of it (none in an
earlier set), written, labelled and hashed before the first run (tests/r5mad/names150.tsv,
/home/claude/bp/r5mad-hashes.txt). "has": must wait for a yes; "free": no question."""

from __future__ import annotations

from pathlib import Path

import pytest

from custom_components.middagsro import safety

HERE = Path(__file__).parent / "r5mad"


def _rows(name: str) -> list[tuple[str, ...]]:
    text = (HERE / name).read_text("utf-8")
    return [tuple(x.split("\t")[:3]) for x in text.splitlines() if x and not x.startswith("#")]


@pytest.mark.parametrize(("rule", "want", "name"), _rows("names150.tsv"))
def test_r5mad_named(rule: str, want: str, name: str) -> None:
    settings = {"allergies": [rule], "avoid": []}
    line = {"name": name.lower(), "product": {"id": 1, "name": name}}
    safety.mark_line(line, settings)
    assert bool(line.get("unsafe")) == (want == "has"), line
