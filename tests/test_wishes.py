"""wishes.py: what the family wrote is read once, and nothing of it disappears."""

from __future__ import annotations

from datetime import date, timedelta
import pathlib

import pytest

from custom_components.middagsro.wishes import Want, read_note

DAYS = [date(2026, 10, 18) + timedelta(days=i) for i in range(7)]  # sunday to saturday
SHORT = ("søn", "man", "tir", "ons", "tor", "fre", "lør")
FOLDER = pathlib.Path(__file__).parent / "corpus"


def written(want: Want) -> str:
    """A want in the notation of the test files: "use:fløde<tir"."""
    out = want.kind + (
        f":{'+'.join(w.replace(' ', '_') for w in want.words)}" if want.words else ""
    )
    if want.day:
        out += f"@{SHORT[DAYS.index(want.day)]}"
    if want.before:
        out += f"<{SHORT[DAYS.index(want.before)]}"
    if want.after:
        out += f">{SHORT[DAYS.index(want.after)]}"
    return out + (f"={want.number:g}" if want.number else "")


def cases(name: str) -> list[tuple[str, frozenset[str]]]:
    rows = []
    for line in (FOLDER / name).read_text(encoding="utf-8").splitlines():
        if not line or line.startswith("#"):
            continue
        text, expected = line.split(" | ")
        for known in (
            "hakket oksekød",
            "creme fraiche",
            "grønne bønner",
            "røget laks",
            "søde kartofler",
            "hel kylling",
            "hakket svinekød",
            "hakkede tomater",
        ):
            expected = expected.replace(known, known.replace(" ", "_"))
        rows.append((text, frozenset(expected.split())))
    return rows


def wrong(name: str) -> list[str]:
    """The sentences of a file that are read as something else."""
    out = []
    for text, expected in cases(name):
        found = frozenset(written(w) for w in read_note(text, DAYS))
        if found != expected:
            out.append(
                f"{text!r}: {' '.join(sorted(found))} - expected {' '.join(sorted(expected))}"
            )
    return out


@pytest.mark.parametrize("name", ["wishes_1.tsv", "wishes_2.tsv"])
def test_every_sentence_is_read(name: str) -> None:
    assert not (found := wrong(name)), "\n".join(found)


def test_fresh_sentences() -> None:
    """wishes_3.tsv was labelled before the reader saw it: 44 of 60 on the first run, 48
    after the harmful misreadings were fixed ("fra fredag til søndag" skipped sunday,
    "ikke kylling to dage i træk" left chicken out). The rest are extra remarks."""
    assert len(wrong("wishes_3.tsv")) <= 12
