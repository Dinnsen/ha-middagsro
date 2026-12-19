"""One way to write a word, on both sides of every comparison (letters.fold)."""

from __future__ import annotations

import pytest

from custom_components.middagsro import safety
from custom_components.middagsro.allergens import HAS, declaration_text, judge, judge_declaration
from custom_components.middagsro.ingredients import lookup
from custom_components.middagsro.letters import fold
from custom_components.middagsro.lexicon import parts


def test_fold() -> None:
    assert fold("Satésauce") == "satesauce"
    assert fold("SPÄTZLE") == "spætzle"
    assert fold("Rösti") == "røsti"
    assert fold("Crème fraîche") == "creme fraiche"
    assert fold("jord\u00adnødder") == "jordnødder"


@pytest.mark.parametrize(
    ("name", "rule"),
    [
        ("Satésauce", "peanuts"),
        ("SATÉSAUCE", "peanuts"),
        ("satesauce", "peanuts"),
        ("Spätzle", "gluten"),
        ("Spætzle", "gluten"),
        ("Filmjölk naturel", "milk"),
        ("Filmjølk naturel", "milk"),
        ("Döner kebab", "meat"),
        ("Béarnaisesauce", "egg"),
        ("Müslibar", "gluten"),
        ("Vælling", "gluten"),
        ("Välling", "gluten"),
    ],
)
def test_an_accent_never_hides_a_word(name: str, rule: str) -> None:
    """The list and the name are read the same way, with or without the accent."""
    assert judge(name, rule, product=True)[0] == HAS, name


def test_muesli_is_not_mussels() -> None:
    """ "müsli*" folded is "musli*": it must not take "muslinger" for cereal."""
    assert judge("500 g muslinger", "gluten")[0] != HAS


def test_things_are_read_with_or_without_accents() -> None:
    assert parts("Tomatpuré") == parts("tomatpure")
    assert lookup("1 spsk tomatpuré") is not None
    assert lookup("1 spsk tomatpuré") == lookup("1 spsk tomatpure")
    assert parts("Crème fraîche 18%") == parts("creme fraiche 18%")


@pytest.mark.parametrize(
    ("html", "rule"),
    [
        ("Vand, <b>østers</b>ekstrakt (2%), salt.", "molluscs"),
        ("<b>Hvede</b>mel, <b>smør</b>fedt, vand.", "milk"),
        ("Svinekød, vand, <strong>æg</strong>pulver, salt.", "egg"),
        ("Abrikoser, konserveringsmiddel (E 220).", "sulphites"),
        ("Abrikoser, konserveringsmiddel (E-220).", "sulphites"),
        ("Abrikoser, konserveringsmiddel (E220).", "sulphites"),
    ],
)
def test_the_shops_text_is_read_to_the_letter(html: str, rule: str) -> None:
    said = judge_declaration(declaration_text(html), rule)
    assert said is not None
    assert said[0] == HAS, said


@pytest.mark.parametrize(
    "text",
    [
        "Se ingredienslisten på emballagen.",
        "Se pakningen",
        "Ingredienser: se emballage",
        "Oplysninger kommer snart",
        "Ingredienser",
    ],
)
def test_a_text_that_is_no_list_says_nothing(text: str) -> None:
    """Then the name decides: a lasagne is milk and wheat."""
    assert judge_declaration(declaration_text(text), "milk") is None
    line = {"name": "lasagne", "product": {"id": 7, "name": "LASAGNE BOLOGNESE"}}
    looked = safety.look(line, {"allergies": ["milk"], "avoid": []}, {"7": declaration_text(text)})
    assert looked.why


def test_a_short_real_list_is_still_a_list() -> None:
    """ "Abrikoser." is a whole list: no sulphite named, so none (the shop's word)."""
    assert judge_declaration("Abrikoser.", "sulphites") == ("", "")
    assert judge_declaration("Kikærter, vand, salt.", "milk") == ("", "")


@pytest.mark.parametrize(
    ("text", "rule"),
    [
        ("Enriched flour (wheat flour, niacin), sugar, salt.", "gluten"),
        ("Water, mussels (40%), salt.", "molluscs"),
        ("Sugar, soybean oil, salt.", "soy"),
    ],
)
def test_an_english_text_is_read_too(text: str, rule: str) -> None:
    """Imported goods may come with the English text: wheat is wheat."""
    said = judge_declaration(text, rule)
    assert said is not None
    assert said[0] == HAS
