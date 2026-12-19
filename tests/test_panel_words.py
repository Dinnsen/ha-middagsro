"""The panel's pure functions (amounts, errors, holidays), run in Node without a browser."""

from __future__ import annotations

from datetime import date, timedelta
import json
from pathlib import Path
import re
import shutil
import subprocess
from typing import Any

import pytest

from custom_components.middagsro.dishes import feast, plan_day_kinds

PANEL = Path(__file__).parents[1] / "custom_components/middagsro/frontend/middagsro-panel.js"
NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(NODE is None, reason="Node runs the panel's functions")


def run(calls: str) -> Any:
    """What an expression of the panel's pure functions is."""
    found = re.search(
        r"/\* pure: start.*?/\* pure: end \*/", PANEL.read_text(encoding="utf-8"), re.DOTALL
    )
    assert found
    code = f"{found[0]}\nprocess.stdout.write(JSON.stringify({calls}));"
    done = subprocess.run([str(NODE), "-e", code], capture_output=True, check=True, timeout=20)
    return json.loads(done.stdout)


def test_kitchen_amounts() -> None:
    """A dinner's amounts as one measures them; what isn't an amount is left alone."""
    wanted = {
        "363 g": "360 g", "182 ml": "1¾ dl", "2,25 tsk": "2¼ tsk", "2.25 tsk": "2¼ tsk",
        "47 g": "45 g", "8 g": "8 g", "1234 g": "1,25 kg", "0.5 kg": "500 g", "ca. 363 g": "ca. 360 g",
        "725 g hakket": "730 g hakket", "15 ml": "1 spsk", "5 ml": "1 tsk", "1250 ml": "1,3 l", "3 dl": "3 dl",
        "1,8 dl": "1¾ dl", "4,5 tsk": "1½ spsk", "0.1 tsk": "1 knivspids", "1,6 spsk": "1½ spsk",
        "1,6": "1½", "2": "2", "7,3 stk": "7 stk", "0,45 stk.": "½ stk.", "1,8 dåse": "2 dåse",
        "2-3 fed": "2-3 fed", "1/2 tsk": "1/2 tsk", "½ tsk": "½ tsk", "lidt": "lidt", "": "", "0.9 fed": "1 fed",
        "1 bundt": "1 bundt",
    }  # fmt: skip
    got = run(f"{json.dumps(list(wanted))}.map(kitchen)")
    assert dict(zip(wanted, got, strict=True)) == wanted


def test_what_rice_without_an_amount_is() -> None:
    """ "Ris" for four is said about how much; a thing that isn't a side dish isn't."""
    asked = [["ris", 4], ["kogte kartofler", 3.2], ["fuldkornspasta", 4], ["rismel", 4], ["løg", 4]]
    assert run(f"{json.dumps(asked)}.map(([n, p]) => usualAmount(n, p))") == [
        "ca. 280 g", "ca. 720 g", "ca. 360 g", "", "",
    ]  # fmt: skip


def test_every_error_is_in_danish() -> None:
    """Home Assistant's numbers and English words; a Danish message is as it is."""
    errors = [
        {"code": 3, "message": "Connection lost"}, {"code": "unknown_error", "message": "Unknown error"},
        {"code": "timeout", "message": ""}, None, {"message": "Vælg en ret"}, "Kun tre dage", {},
        {"code": "invalid_format", "message": "extra keys not allowed @ data['people']"},
    ]  # fmt: skip
    got = run(f"{json.dumps(errors)}.map(dansk)")
    assert got[0].startswith("Ingen forbindelse")
    assert got[4:6] == ["Vælg en ret", "Kun tre dage"]
    assert got[1] == got[3] == got[6] == got[7] == "Noget gik galt. Prøv igen om lidt"
    assert got[2].startswith("Det tog for lang tid")


def test_the_same_holidays_as_the_planner() -> None:
    """The days the panel suggests are those the planner makes, every day of three years."""
    days = [date(2026, 1, 1) + timedelta(days=n) for n in range(1100)]
    isos = json.dumps([d.isoformat() for d in days])
    assert run(f"{isos}.map(feastName)") == [feast(d) for d in days]
    for kind in ("ai", "rye", "rest", "veg"):
        settings = {"fixed_days": [{"weekday": n, "kind": kind} for n in range(7)]}
        if kind == "ai":
            settings = {"fixed_days": []}
        mine = run(f"{isos}.map((d) => feastKind(d, {{kind: '{kind}', text: ''}}).kind)")
        assert mine == [plan_day_kinds(settings, [d])[d.isoformat()]["kind"] for d in days]


def test_days_said_as_one_says_them() -> None:
    """Near days by their word, the week's days by name, farther ones with the date."""
    today = "2026-12-21"  # a Monday
    asked = [
        "2026-12-20",
        "2026-12-21",
        "2026-12-22",
        "2026-12-24",
        "2026-12-27",
        "2026-12-28",
        "2027-01-02",
    ]
    assert run(f"{json.dumps(asked)}.map((d) => dayWord(d, '{today}'))") == [
        "i går", "i dag", "i morgen", "torsdag", "søndag", "mandag 28/12", "lørdag 2/1",
    ]  # fmt: skip


def test_leftovers_say_how_many_evenings() -> None:
    """Amounts doubled for leftovers say so, with the days: never "i morgen" for two days on."""
    one = run("restNote('2026-12-21', ['2026-12-22'], '2026-12-21')")
    assert one == "Mængderne er til 2 aftener: i dag og i morgen."
    two = run("restNote('2026-12-23', ['2026-12-25', '2026-12-26'], '2026-12-21')")
    assert two == "Mængderne er til 3 aftener: onsdag, fredag og lørdag."
