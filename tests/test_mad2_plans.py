"""mad2, round 2: 10 fresh households x 2 shops x with/without AI x 4 December weeks
(6/12-2/1, so juleaften and nytårsaften are in), with 30 fresh wishes and 2 feast notes
(tests/mad2/wishes.py). Writes the plans to MAD2_PLANS_OUT; MAD2_FLOWS=1 to run."""

from __future__ import annotations

from datetime import date
import json
import os
import pathlib
from typing import Any

import pytest

from .mad2 import dinners as D
from .mad2.wishes import FEAST, WISHES
from .sim import test_plans500 as p5
from .sim.recipes import site_recipe

pytestmark = pytest.mark.skipif(not os.environ.get("MAD2_FLOWS"), reason="MAD2_FLOWS=1")

A = {"role": "adult", "age": 42}


def kid(age: int) -> dict[str, Any]:
    return {"role": "child", "age": age}


HOUSES: dict[str, tuple[dict[str, Any], tuple[str, str]]] = {
    "par": ({"household": [A, A]}, ("rema", "nemlig")),
    "småbørn": ({"household": [A, A, kid(5), kid(3)], "max_vegetarian": 2}, ("rema", "lidl")),
    "teenagere": ({"household": [A, A, kid(15), kid(17)], "portion_percent": 130}, ("rema", "bilka")),
    "far og datter": ({"household": [A, kid(8)], "leftover_days": 1}, ("lidl", "netto")),
    "vegetarer": ({"household": [A, A, kid(10)], "avoid": ["meat", "fish", "shellfish"], "max_vegetarian": 7}, ("rema", "netto")),
    "glutenfri": ({"household": [A, A, kid(7)], "allergies": ["gluten"]}, ("rema", "bilka")),
    "mælkeallergi": ({"household": [A, A, kid(2)], "allergies": ["milk"]}, ("rema", "lidl")),
    "seks": ({"household": [A, A, kid(13), kid(11), kid(8), kid(4)], "budget": 900}, ("rema", "netto")),
    "pensionister": ({"household": [{"role": "adult", "age": 76}, {"role": "adult", "age": 74}], "leftover_days": 1}, ("rema", "nemlig")),
    "studerende": ({"household": [{"role": "adult", "age": 22}], "budget": 250, "leftover_days": 3}, ("lidl", "rema")),
}  # fmt: skip
START = date(2026, 12, 6)
MINE = [site_recipe(line, 900 + n) for n, (line, _l) in enumerate(D.lines())]


@pytest.fixture
def storage_contents() -> dict[str, Any]:
    return {"settings": p5.BASE}


async def test_mad2_december(
    hass: Any, init_integration: Any, mock_client: Any, ai_task: Any, freezer: Any, monkeypatch: Any
) -> None:
    monkeypatch.setattr(p5, "ALL", [*p5.ALL, *MINE])
    planner = init_integration.runtime_data.planner
    rows: list[dict[str, Any]] = []
    only = os.environ.get("MAD2_HOUSES")
    modes = os.environ.get("MAD2_MODES", "sane,silent").split(",")
    for number, (name, (family, shops)) in enumerate(HOUSES.items()):
        if only and name not in only.split("|"):
            continue
        for s, shop in enumerate(shops):
            notes = [WISHES[(number * 4 + s * 2 + w) % len(WISHES)][0] for w in range(2)]
            notes += [FEAST[0][0], FEAST[1][0]]
            house = {**family, "notes": notes}
            for mode in modes:
                found = await p5._weeks(
                    hass, planner, mock_client, freezer, p5.SHOP[shop](), house, mode,
                    START, int(os.environ.get("MAD2_WEEKS", "4")), f"mad2{shop}{name}",
                )  # fmt: skip
                for row in found:
                    row["house"] = name
                rows += found
                if out := os.environ.get("MAD2_PLANS_OUT"):
                    text = json.dumps(rows, ensure_ascii=False, default=str)
                    await hass.async_add_executor_job(pathlib.Path(out).write_text, text)
    assert rows


async def test_guests_do_not_share_one_leftover_portion(
    hass: Any, init_integration: Any, mock_client: Any, ai_task: Any, freezer: Any, monkeypatch: Any
) -> None:
    """A student (1 person, leftovers 3 days) writes "Lørdag kommer 4 gæster": saturday is
    "Rester af koteletter i fad" made for 1, people 5, and the plan says ✓ "mad til 5"."""
    monkeypatch.setattr(p5, "ALL", [*p5.ALL, *MINE])
    planner = init_integration.runtime_data.planner
    family, _shops = HOUSES["studerende"]
    house = {**family, "notes": [WISHES[(9 * 4 + 0 * 2 + w) % len(WISHES)][0] for w in range(2)]}
    rows = await p5._weeks(
        hass, planner, mock_client, freezer, p5.SHOP["lidl"](), house, "sane", START, 2,
        "mad2lidlstuderende",
    )  # fmt: skip
    plan = rows[1]["plan"]
    assert rows[1]["note"] == "Lørdag kommer 4 gæster"
    saturday = next(d for d in plan["days"] if d["weekday"] == "lørdag")
    assert not (saturday["type"] == "rester" and saturday.get("servings", 0) < 5), saturday["dish"]


async def test_one_product_is_one_line(
    hass: Any, init_integration: Any, mock_client: Any, ai_task: Any, freezer: Any, monkeypatch: Any
) -> None:
    """Vegetarians, REMA, week of 27/12: "Parmesan ost" (no amount, REMA's pasta) and "140 g
    parmesan" (risotto) are two lines, each one PARMIGIANO REGGIANO 200 GR: two bought."""
    monkeypatch.setattr(p5, "ALL", [*p5.ALL, *MINE])
    planner = init_integration.runtime_data.planner
    family, _shops = HOUSES["vegetarer"]
    notes = [WISHES[(4 * 4 + 0 * 2 + w) % len(WISHES)][0] for w in range(2)]
    house = {**family, "notes": [*notes, FEAST[0][0], FEAST[1][0]]}
    rows = await p5._weeks(
        hass, planner, mock_client, freezer, p5.SHOP["rema"](), house, "sane", START, 4,
        "mad2remavegetarer",
    )  # fmt: skip
    twice = []
    for row in rows:
        seen: dict[Any, str] = {}
        for line in row["plan"]["shopping"]:
            pid = (line.get("product") or {}).get("id")
            if pid and not line.get("skipped"):
                if pid in seen:
                    twice.append((row["week"], seen[pid], line["name"]))
                seen[pid] = line["name"]
    assert not twice, twice
