"""r4mad: what the one door tells the family must reach the screen (read in the panel's code).

safety.async_clear_items lets a product the family tapped through ("told, not stopped") and
returns what to tell ("PESTO GENOVESE har nødder i"); middagsro/list/add sends it as
``note``. The panel calls list/add in five places and shows its own fixed toast
("PESTO er sat på listen.") every time: the note is never read."""

from __future__ import annotations

from pathlib import Path
import re

PANEL = (
    Path(__file__).parent.parent
    / "custom_components"
    / "middagsro"
    / "frontend"
    / "middagsro-panel.js"
).read_text("utf-8")


def test_the_note_of_list_add_is_shown() -> None:
    calls = [m.start() for m in re.finditer(r'"middagsro/list/add"', PANEL)]
    assert calls
    blind = []
    for at in calls:
        line = PANEL[PANEL.rfind("\n", 0, at) : PANEL.find("\n", at)]
        if ".note" not in line and "note" not in line.split("list/add", 1)[1]:
            blind.append(line.strip()[:110])
    assert not blind, "\n".join(blind)
