"""r6mad: 100 fresh shelf names (none in an earlier set) and 40 ordinary weekday dinners,
written, labelled and hashed before the first run (tests/r6mad/, /home/claude/bp/r6mad-hashes.txt).

names100.tsv: "has" must wait for a yes; "free": no question. dinners40.txt: every dinner is
free of the family's allergy, so a mark on the day is a false alarm (harm 5)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from custom_components.middagsro import safety

HERE = Path(__file__).parent / "r6mad"
DATE = "2026-12-20"


def _rows(name: str, sep: str, width: int) -> list[tuple[str, ...]]:
    text = (HERE / name).read_text("utf-8")
    rows = [x for x in text.splitlines() if x and not x.startswith("#")]
    return [tuple([*x.split(sep), *[""] * width][:width]) for x in rows]


# Kept safe on purpose (fix-r6mad): "sennepskål" is mustard greens, the leaves of the
# mustard plant (Brassica juncea). Allergy UK's mustard factsheet names mustard leaves among
# the parts that can cause reactions ("safest to avoid mustard in all its forms"), so for a
# mustard allergy it waits for a yes, though the label said "free".
SAFE_INSTEAD = {("mustard", "SENNEPSKÅL BABYLEAF")}


@pytest.mark.parametrize(("rule", "want", "name"), _rows("names100.tsv", "\t", 3))
def test_r6mad_named(rule: str, want: str, name: str) -> None:
    settings = {"allergies": [rule], "avoid": []}
    line = {"name": name.lower(), "product": {"id": 1, "name": name}}
    safety.mark_line(line, settings)
    want_held = want == "has" or (rule, name) in SAFE_INSTEAD
    assert bool(line.get("unsafe")) == want_held, line


@pytest.mark.parametrize(
    ("rule", "want", "dish", "steps", "tip", "ings", "own"), _rows("dinners40.txt", "|", 7)
)
def test_r6mad_ordinary_dinner(
    rule: str, want: str, dish: str, steps: str, tip: str, ings: str, own: str
) -> None:
    settings: dict[str, Any] = {"allergies": [rule], "avoid": [], "allergies_other": own}
    plan = {
        "shopping": [],
        "days": [{"date": DATE, "dish": dish, "tip": tip,
                  "steps": [{"text": t} for t in steps.split(";") if t],
                  "ingredients": [{"name": n} for n in ings.split(";") if n]}],
    }  # fmt: skip
    safety.mark_plan(plan, settings, today="2026-12-01")
    assert bool(plan["days"][0].get("unsafe")) == (want == "has"), plan["days"][0].get("unsafe")
