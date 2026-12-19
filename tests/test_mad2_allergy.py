"""mad2, round 2: allergy findings on fresh names and REMA-shaped ingredient texts.

Each test is a reproduction; it fails on c02532b. Names and texts were written and labelled
before the app was run on them (tests/mad2/names.tsv, decls.py).
"""

from __future__ import annotations

import pytest

from custom_components.middagsro import safety
from custom_components.middagsro.allergens import HAS, declaration_text, judge

NUTS = {"allergies": ["nuts"], "avoid": []}


# --- harm 1: the shop's own text wins over the name, but bold half-words are not read ---
@pytest.mark.parametrize(
    ("product", "html", "rule"),
    [
        # REMA bolds the allergen inside a word; the text read loses the bold.
        (
            "ØSTERSSAUCE",
            "Vand, sukker, salt, <b>østers</b>ekstrakt (2%), majsstivelse.",
            "molluscs",
        ),
        ("BUTTERDEJ 6 PLADER", "<b>Hvede</b>mel, <b>smør</b>fedt (24%), vand, salt.", "milk"),
        ("FRIKADELLEFARS", "Svinekød, vand, <b>æg</b>pulver, salt, peber.", "egg"),
        # The number written with a space, as on many packages.
        ("TØRREDE ABRIKOSER", "Abrikoser, konserveringsmiddel (E 220).", "sulphites"),
        # Anything that isn't an ingredient list silences the name.
        ("LASAGNE BOLOGNESE", "Se ingredienslisten på emballagen.", "milk"),
    ],
)
def test_the_shops_text_never_hides_what_the_name_says(product: str, html: str, rule: str) -> None:
    """The name says it (østerssauce, butterdej, abrikoser, lasagne), the shop's text says
    it too in bold - and the family is told nothing."""
    text = declaration_text(html)
    line = {"name": product.lower(), "product": {"id": 7, "name": product}}
    looked = safety.look(line, {"allergies": [rule], "avoid": []}, {"7": text})
    assert looked.why, f"{rule} silent for {product}: {text!r}"


# --- harm 1: the Danish word written with its accent is not known as a word start ---
@pytest.mark.parametrize(
    ("name", "rule"),
    [
        ("Satésauce", "peanuts"),
        ("Satésauce (130 ml)", "nuts_family"),
        ("Spätzle 500 g", "gluten"),
    ],
)
def test_accented_words_are_known(name: str, rule: str) -> None:
    """The lexicon writes saté* and spätzle*, the text is read without accents."""
    if rule == "nuts_family":
        assert safety.look({"name": name}, NUTS).why, "nuts family isn't told of satésauce"
        return
    assert judge(name, rule, product=True)[0] == HAS


def test_a_satay_dinner_is_stopped_for_nuts() -> None:
    """Kylling satay med satésauce for a family with nut (and so peanut) allergy."""
    recipe = {
        "name": "Kylling satay med ris",
        "ingredients": [
            {"name": "kyllingebryst"},
            {"name": "satésauce"},
            {"name": "jasminris"},
        ],
    }
    assert safety.recipe_conflicts(recipe, NUTS)


# --- harm 1: everyday names that always have it, silent ---
@pytest.mark.parametrize(
    ("name", "rule"),
    [
        ("Thise smetana 20%", "milk"),  # sour cream; in stroganoff and borsjtj
        ("Mazariner 4 stk", "milk"),  # butter cake
        ("Springruller 6 stk", "gluten"),  # the shops' other word for forårsruller
        ("Julesylte", "pork"),  # the Christmas sylte; "sylte" alone is known
        ("KiMs chilinødder", "peanuts"),  # peanuts; read as tree nuts only
        ("Cocio Classic 600 ml", "milk"),  # Denmark's chocolate milk, by brand
    ],
)
def test_everyday_names(name: str, rule: str) -> None:
    assert judge(name, rule, product=True)[0] == HAS


# --- harm 5: needless stops of food that is fine ---
@pytest.mark.parametrize(
    ("name", "rule"),
    [
        ("Gammel Knas 45+ 1 kg", "gluten"),  # "gammel" ends in "mel"
        ("Fritgående høns æg 15 stk", "meat"),  # eggs for a vegetarian
        ("Harissa pasta", "gluten"),  # the paste, written apart
        ("Gyoza grøntsager", "meat"),  # vegetable gyoza
        ("Tarteletfyld høns i asparges", "pork"),  # chicken filling
    ],
)
def test_needless_stops(name: str, rule: str) -> None:
    assert judge(name, rule, product=True)[0] != HAS
