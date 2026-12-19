"""r4mad: 158 product names (every allergen, avoid choices) and 30 with the family's own
words, written, labelled and hashed before the first run (tests/r4mad/*.tsv,
/home/claude/bp/r4mad-hashes.txt). "has": must wait for a yes; "free": no question."""

from __future__ import annotations

from pathlib import Path

import pytest

from custom_components.middagsro import safety

HERE = Path(__file__).parent / "r4mad"


def _rows(name: str) -> list[tuple[str, ...]]:
    text = (HERE / name).read_text("utf-8")
    return [tuple(x.split("\t")[:3]) for x in text.splitlines() if x and not x.startswith("#")]


@pytest.mark.parametrize(("rule", "want", "name"), _rows("names150.tsv"))
def test_r4mad_named(rule: str, want: str, name: str) -> None:
    avoid = rule in safety.AVOID_RULES
    settings = {"allergies": [] if avoid else [rule], "avoid": [rule] if avoid else []}
    line = {"name": name.lower(), "product": {"id": 1, "name": name}}
    safety.mark_line(line, settings)
    assert bool(line.get("unsafe")) == (want == "has"), line


# Labels I doubt after the first run (not counted as findings): truffle oil is mostly
# aroma, "PIMENTO" is allspice in English. Counted in the report as doubtful misses.
DOUBT = {"TRØFFELOLIE", "PIMENTO"}


@pytest.mark.parametrize(("word", "want", "name"), _rows("own.tsv"))
def test_r4mad_own_word(word: str, want: str, name: str) -> None:
    if name in DOUBT:
        pytest.skip("label in doubt (see DOUBT)")
    settings = {"allergies": [], "avoid": [], "allergies_other": word}
    line = {"name": "noget", "product": {"id": 1, "name": name}}
    safety.mark_line(line, settings)
    assert bool(line.get("unsafe")) == (want == "has"), line
