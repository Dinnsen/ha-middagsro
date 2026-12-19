"""The shopping list is what the dinners need (needs.py), and how much that is (amounts.py)."""

from __future__ import annotations

import copy
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.middagsro import mealplan as mp, needs, planedit as pe
from custom_components.middagsro.amounts import measure, packages_of
from custom_components.middagsro.api import RemaError
from custom_components.middagsro.recipes import recipe_from_day, scale_amount

from .conftest import make_product

SENT = "2026-10-18T10:00:00+02:00"

# ------------------------------------------------------------------ how many packages

# Ingredient, the recipe's amount, times, the package, and how many of it that is.
CASES: list[tuple[str, str, float, str, int]] = [
    ("kyllingebryst", "4 stk", 1, "280 GR. / REMA 1000", 2),
    ("hakkebøffer", "4 stk", 1, "400 GR. / REMA 1000", 1),
    ("filodej", "4 plader", 1, "250 GR. / REMA 1000", 1),
    ("kyllingebryst", "4 stykker", 1, "280 GR. / REMA 1000", 2),
    ("torskefilet", "4 stk", 1, "400 GR.", 1),
    ("kotelet", "4 stk", 1, "400 GR. / REMA 1000", 1),
    ("laksefilet", "4 stk", 1, "225 GR. / REMA 1000", 2),
    ("mørbrad af gris", "1 stk", 1.6, "0.6 KG.", 2),
    ("kartofler", "8 stk", 1, "1 KG.", 1),
    ("bagekartoffel", "4 stk", 0.8, "1.5 KG. / DK", 1),
    ("gulerod", "5 stk", 1, "1 KG.", 1),
    ("jordskok", "12 stk", 0.8, "0.1 KG. / VEJ SELV", 6),
    ("tomat", "4 stk", 1, "0.12 KG. / HOLLAND", 4),
    ("tomat", "8 stk", 0.8, "500 GR.", 2),
    ("æg", "7 stk", 1, "10 STK. / STR. M/L", 1),
    ("hakkede tomater", "2 dåser", 0.8, "400 GR.", 2),
    ("hakkede tomater", "1 dåse", 1.6, "400 GR.", 2),
    ("hakkede tomater", "800 g", 1, "400 GR.", 2),
    ("kidneybønner", "1 dåse", 0.8, "240 GR.", 1),
    ("kokosmælk", "400 ml", 1, "400 ML.", 1),
    ("kokosmælk", "400 ml", 1, "400 GR.", 1),
    ("kokosmælk", "2 dåser", 1, "165 ML.", 4),
    ("pesto", "1 glas", 1.6, "130 GR.", 2),
    ("pesto", "1 glas", 0.8, "130 GR.", 1),
    ("pesto", "4 spsk", 1, "130 GR.", 1),
    ("pesto", "200 g", 1, "130 GR.", 2),
    ("tomatpuré", "2 dåse", 1, "200 GR. / REMA 1000", 2),
    ("tomatpuré", "6 spsk", 1, "70 GR.", 2),
    ("creme fraiche", "1 bæger", 1.6, "250 GR.", 2),
    ("creme fraiche", "3 dl", 1, "250 GR.", 2),
    ("creme fraiche", "5 dl", 1, "250 GR. / KØKKEN", 2),
    ("yoghurt naturel", "12 dl", 1, "1 KG.", 2),
    ("persille", "0,5 bundt", 1.6, "1 STK.", 1),
    ("persille", "1 håndfuld", 1, "1 STK.", 1),
    ("forårsløg", "2 bundt", 1, "1 BDT. / EGYPTEN", 2),
    ("forårsløg", "3 stk", 1, "1 BDT. / EGYPTEN", 1),
    ("hvidløg", "5 fed", 1.6, "1 STK. / LAND", 1),
    ("hvidløg", "12 fed", 1, "1 STK. / LAND", 2),
    ("hvidløg", "3 fed", 1, "90 GR.", 1),
    ("tortillas", "13 stk", 1, "370 GR. / TEX MEX", 2),
    ("fuldkornstortilla", "7 stk", 1, "370 GR. / TEX MEX", 1),
    ("wraps", "13 stk", 1, "370 GR.", 2),
    ("pitabrød", "8 stk", 1, "375 GR.", 1),
    ("pitabrød", "13 stk", 1, "375 GR.", 2),
    ("burgerboller", "7 stk", 1, "300 GR.", 2),
    ("burgerboller", "6 stk", 1, "4 STK. / 300 GR.", 2),
    ("hotdogbrød", "8 stk", 1, "250 GR.", 1),
    ("pølsebrød", "8 stk", 1, "250 GR.", 1),
    ("tacoskaller", "12 stk", 1, "135 GR.", 1),
    ("mini-baguettes", "4 stk.", 1, "300 GR.", 1),
    ("flutes", "2 stk", 1, "500 GR.", 1),
    ("naanbrød", "6 stk", 1, "260 GR.", 3),
    ("brød", "4 skive", 1, "500 GR.", 1),
    ("rugbrød", "12 skiver", 1, "1 KG.", 1),
    ("pølser", "10 stk", 1, "500 GR.", 1),
    ("serranoskinke", "5 skive", 1, "60 GR.", 2),
    ("bacon", "2 pakker", 1, "200 GR.", 2),
    ("bacon i tern", "1 pakke", 0.8, "100 GR.", 2),
    ("lasagneplader", "1 pakke", 1.6, "500 GR.", 2),
    ("lasagneplader", "12 stk", 1, "500 GR.", 1),
    ("ris", "5 dl", 1, "1 KG.", 1),
    ("ris", "15 dl", 1, "1 KG.", 2),
    ("pasta", "1 pk", 1.6, "500 GR.", 2),
    ("mozzarella", "2 kugler", 1, "125 GR.", 2),
    ("mozzarella", "2 stk", 1, "125 GR.", 2),
    ("feta", "1 pk", 1, "200 GR.", 1),
    ("iceberg salat", "0,5 stk", 1.6, "1 STK.", 1),
    ("hvidkål", "0,5 stk", 1, "1 KG.", 1),
    ("spidskål", "½", 1, "1 STK.", 1),
    ("broccoli", "150 g", 0.8, "1 STK.", 1),
    ("broccoli", "900 g", 1, "1 STK.", 2),
    ("citron", "0,5 stk", 1.6, "1 STK.", 1),
    ("citron", "1 stk", 1, "250 GR.", 1),
    ("hjertesalat", "9 stk", 1, "1 POSE / SPANIEN", 5),
    ("smør", "250 g", 1, "200 GR.", 2),
    ("piskefløde", "2,5 dl", 1, "0.25 LTR.", 1),
    ("piskefløde", "2.5 dl", 1.04, "0.25 LTR.", 1),
    ("mælk", "0,5 l", 1.6, "1 LTR.", 1),
    ("hel kylling", "1 stk", 1.6, "1350 GR.", 2),
    ("champignon", "1 bakke", 1.6, "250 GR.", 2),
    ("champignon", "5", 1, "250 GR.", 1),
    ("spinat", "1 pose", 1, "200 GR.", 1),
    ("blandet salat", "2 pose", 1, "70 GR.", 2),
    ("ingefær", "3 stk", 1, "200 GR.", 1),
    ("kyllingebryst", "2", 1, "450 GR.", 1),
    ("tortillas", "10-12 stk", 1, "370 GR.", 2),
    ("kød", "500-600 g", 1, "400 GR.", 2),
    ("pasta", "1 pakke (500 g)", 1, "500 GR.", 1),
    ("laksefilet", "ca. 600 g", 1, "225 GR.", 3),
    # ... and some more: a pack of three, a piece in a pack by the piece, words for numbers.
    ("hakkede tomater", "2 dåser", 1, "3 X 400 GR.", 1),
    ("broccoli", "en halv", 1, "400 GR.", 1),
    ("æg", "et par stk", 1, "10 STK.", 1),
    ("burgerboller", "300 g", 1, "4 STK. / 300 GR.", 1),
    ("olivenolie", "3 spsk", 1, "0.5 LTR.", 1),
    ("rød pesto", "2 glas (à 190 g)", 1, "190 GR.", 2),
    ("creme fraiche", "500 g", 1, "0.5 LTR.", 1),
]


def test_packages_of_what_a_recipe_writes() -> None:
    """Pieces, tins, jars, bunches, slices, decilitres and packs are counted right."""
    wrong = []
    for name, amount, times, underline, right in CASES:
        need = measure(name, scale_amount(amount, times))
        got, sure = packages_of(need or {}, underline, name)
        if (got, sure) != (right, True):
            wrong.append((name, amount, times, underline, need, got, sure, right))
    assert not wrong


def test_what_cannot_be_counted_is_said() -> None:
    """Nothing is guessed silently: an unknown piece, an unknown measure, far too many."""
    assert measure("salt", "lidt") == {} and measure("salt", "") == {}
    assert measure("hønsebouillon", "5 dl") == {}  # a cube or two
    assert measure("ris", "3 mål") is None
    assert packages_of({"stk": 2}, "500 GR.", "gadeknalder") == (1, False)
    assert packages_of({"ml": 300}, "500 GR.", "gadeknalder") == (1, False)
    assert packages_of({"spoon": 30}, "500 GR.", "gadeknalder") == (1, True)  # a spoon of it
    assert packages_of({"g": 90000}, "500 GR.", "kartofler") == (20, False)


# ------------------------------------------------------------------ what is the same thing


@pytest.mark.parametrize(
    ("line", "ingredient", "same"),
    [
        ("Løg", "finthakket løg", True), ("Purløg", "løg", False), ("Hvidløg", "løg", False),
        ("Rødløg", "løg", False), ("Hakkede tomater", "tomat", False),
        ("Hakkede tomater", "dåsetomater", True), ("Tomatpuré", "tomat", False),
        ("Persillerod", "persille", False), ("Persille", "frisk persille", True),
        ("Persille", "tørret persille", False), ("Mælk", "kokosmælk", False),
        ("Kartofler", "søde kartofler", False), ("Kartofler", "bagekartofler", False),
        ("Laks", "laksefilet", True), ("Hakket oksekød", "hakket oksekød 8-12%", True),
        ("Hakket oksekød 14-18%", "hakket oksekød 8-12%", False),
        ("Creme fraiche 18%", "creme fraiche 38%", False), ("Rød pesto", "grøn pesto", False),
        ("Pesto", "grøn pesto", True), ("Icebergsalat", "hjertesalat", False),
        ("Kogt skinke", "serranoskinke", False), ("Brød", "hotdogbrød", False),
        ("Rød peberfrugt", "gul peberfrugt", False), ("Frossen broccoli", "broccoli", False),
        ("Laktosefri mælk", "mælk", False), ("Majs", "majskolber", False),
        ("Hakket oksekød", "hakket grisekød", False),
        ("Æg", "æggenudler", False), ("Ris", "jasminris", True),
    ],
)  # fmt: skip
def test_a_line_is_an_ingredient(line: str, ingredient: str, same: bool) -> None:
    """By what the thing is, not by a word that is in both."""
    assert needs._is_line({"name": line}, [ingredient]) is same


def test_the_pantry_is_not_loose_words() -> None:
    """ "Peber" is no red pepper, and "løg" neither purløg nor hvidløg."""
    pantry = ["peber", "løg", "olie", "mel", "smør"]
    for name in ("sort peber", "løg", "rapsolie", "olivenolie", "hvedemel", "smør til stegning"):
        assert needs.in_pantry(name, pantry), name
    for name in ("rød peber", "purløg", "hvidløg", "rødløg", "kartofler"):
        assert not needs.in_pantry(name, pantry), name


# ------------------------------------------------------------------ a plan to try it on


def item(name: str, amount: str = "", **more: Any) -> dict[str, Any]:
    return {"name": name, "amount": amount, **more}


def dinner(date: str, dish: str, *items: dict[str, Any], **more: Any) -> dict[str, Any]:
    return {
        "date": f"2026-10-{date}", "weekday": "søndag", "dish": dish, "type": "normal", "uses": [],
        "ingredients": list(items), "makes_leftovers": False, "uses_leftovers_from": None, "steps": [],
        "active_minutes": 10, "total_minutes": 20, "servings": 4, **more,
    }  # fmt: skip


def rest(date: str, source: str) -> dict[str, Any]:
    return dinner(date, "Rester", type="rester", uses_leftovers_from=f"2026-10-{source}")


def row(name: str, underline: str | None = None, price: float = 10, **more: Any) -> dict[str, Any]:
    """A line on the list, with a product of that size when there is one."""
    line = {"id": name, "name": name, "search": name.lower(), "amount": 1, "unit": "pk",
            "packages": 1, "cost": None, "must_have": False, "product_id": None, **more}  # fmt: skip
    if underline:
        line["product"] = {"id": 1, "name": name.upper(), "underline": underline, "price": price}
        line["cost"] = price * line["packages"]
    return line


def plan_of(days: list[dict[str, Any]], *lines: dict[str, Any]) -> dict[str, Any]:
    return {"id": "p", "start_date": "2026-10-18", "end_date": "2026-10-24", "status": "draft",
            "title": "Uge 43", "week": 43, "budget": 0, "portion_percent": 100, "total": 0,
            "catalog": None, "days": days, "shopping": list(lines)}  # fmt: skip


def look(plan: dict[str, Any], *fresh: str) -> needs._Change:
    """Arrange, and see that a second look changes nothing."""
    change = needs.arrange(plan, {}, [f"2026-10-{d}" for d in fresh])
    once = copy.deepcopy(plan)
    needs.arrange(plan, {})
    assert plan == once
    return change


def amounts_of(plan: dict[str, Any]) -> list[tuple[str, Any, Any, int]]:
    return [(x["name"], x["amount"], x["unit"], x["packages"]) for x in plan["shopping"]]


# ------------------------------------------------------------------ the recipe decides


def test_amounts_go_down_as_well_as_up() -> None:
    """The AI's guess is no floor: 6 kg of potatoes for 1.5, one tin for four."""
    potatoes = row("Kartofler", "1 KG.", amount=6, unit="kg", packages=6)
    tins = row("Hakkede tomater", "400 GR.", amount=1, unit="dåse")
    plan = plan_of(
        [
            dinner("18", "Gryde", item("kartofler", "1,5 kg"), item("hakkede tomater", "2 dåser")),
            dinner("19", "Suppe", item("hakkede tomater", "2 dåser"), item("tomat", "4 stk")),
        ],
        potatoes, tins,
    )  # fmt: skip
    change = look(plan, "18", "19")
    assert (potatoes["packages"], potatoes["cost"]) == (2, 20)
    assert tins["packages"] == 4
    # The four fresh tomatoes are a thing of their own, to be found in the shop.
    assert [line["name"] for line, _part in change.match] == ["Tomat"]
    assert tins["for"] == [["2026-10-18", 1], ["2026-10-19", 0]]
    assert plan["days"][1]["uses"] == ["Hakkede tomater", "Tomat"]


def test_a_number_survives_another_look_at_the_shop(init_integration: MockConfigEntry) -> None:
    """What is needed is the line's own amount, so any later match counts the same."""
    line = row("Hakket oksekød", "500 GR.", amount=500, unit="g")
    plan = plan_of([dinner("18", "Frikadeller", item("hakket oksekød", "1,2 kg"))], line)
    look(plan, "18")
    beef = make_product(1, "HK. OKSEKØD", 40, underline="400 GR.")
    assert (line["packages"], mp.line_packages(line, beef)) == (3, 3)


def test_the_ais_number_only_without_the_recipes() -> None:
    """A dinner without a recipe, and one that doesn't say how much: the AI's amount."""
    plan = plan_of(
        [
            dinner("18", "Uskrevet", uses=["Kyllingebryst"]),
            dinner("19", "Salat", item("feta")),
            dinner("20", "Gryde", item("ris", "300 g")),
        ],
        row("Kyllingebryst", "600 GR.", amount=1200, unit="g"),
        row("Feta", "200 GR.", amount=400, unit="g"),
        row("Ris", "1 KG.", amount=3000, unit="g", packages=3),
        row("Is", "1 LTR."),
    )
    look(plan, "18", "19", "20")
    assert amounts_of(plan) == [
        ("Kyllingebryst", 1200, "g", 2), ("Feta", 400, "g", 2), ("Ris", 300, "g", 1),
    ]  # fmt: skip
    # The chicken's recipe is written: now that decides.
    plan["days"][0]["ingredients"] = [item("kyllingebryst", "500 g")]
    look(plan)
    assert amounts_of(plan)[0] == ("Kyllingebryst", 500, "g", 1)


def test_a_dinner_that_says_nothing() -> None:
    """No recipe and no items: what nobody asks for may be for it, and stays."""
    plan = plan_of([dinner("18", "Uskrevet")], row("Løg", "1 KG."))
    look(plan, "18")
    assert [x["name"] for x in plan["shopping"]] == ["Løg"]
    plan["days"][0]["ingredients"] = [item("løg", "20 stk")]
    look(plan)
    assert amounts_of(plan) == [("Løg", 20, "stk", 3)]


def test_what_cannot_be_counted_is_looked_at() -> None:
    """An amount nothing is known to count by: medium and a note, until it can be counted."""
    line = row("Gadeknalder", "500 GR.", confidence="high", note="Fin", recipe=True)
    plan = plan_of([dinner("18", "Ret", item("gadeknalder", "8 stk"))], line)
    look(plan)
    assert (line["packages"], line["confidence"]) == (3, "medium")
    assert line["note"] == needs._UNSURE
    assert mp.needs_review(line)
    plan["days"][0]["ingredients"][0]["amount"] = "600 g"
    look(plan)
    assert (line["packages"], line["confidence"], line["note"]) == (2, "high", "Fin")
    # Meat without an amount is asked about; a little parsley is a bunch.
    meat, herb = row("Kalvekød", "400 GR.", recipe=True), row("Persille", "1 BDT.", recipe=True)
    plan = plan_of([dinner("18", "Ret", item("kalvekød"), item("persille"))], meat, herb)
    look(plan)
    assert (meat.get("confidence"), herb.get("confidence")) == ("medium", None)


def test_two_lines_of_a_thing_become_one() -> None:
    """Not the full need on each; the one the family looked at goes on."""
    plan = plan_of(
        [dinner("18", "Frikadeller", item("hakket oksekød", "800 g"))],
        row("HAKKET OKSEKØD", "400 GR.", id="a"),
        row("Hakket oksekød", "400 GR.", id="b", reviewed=True),
    )
    look(plan, "18")
    assert [(x["id"], x["packages"]) for x in plan["shopping"]] == [("b", 2)]


def test_linked_to_two_kinds() -> None:
    """Two recipes say "ost" and mean cheddar and mozzarella: two lines."""
    cheddar = {"id": 5, "name": "CHEDDAR", "underline": "200 GR."}
    mozzarella = {"id": 6, "name": "REVET MOZZARELLA", "underline": "150 GR."}
    plan = plan_of(
        [
            dinner("18", "Burger", item("ost", "1 pk", product=cheddar)),
            dinner("19", "Pizza", item("ost", "1 pk", product=mozzarella)),
        ]
    )
    change = look(plan)
    assert [line["product_id"] for line, _part in change.match] == [5, 6]
    assert [(x["amount"], x["unit"]) for x in plan["shopping"]] == [(200, "g"), (150, "g")]


# ------------------------------------------------------------------ leftovers


def test_leftovers_up_and_down() -> None:
    """Two days of leftovers is three dinners, none is one, and nothing is rounded away."""
    chicken = row("Kyllingebryst", "500 GR.", amount=1000, unit="g", packages=2)
    food = dinner(
        "18", "Gryde", item("kyllingebryst", "1000 g"), item("løg", "7 stk"), makes_leftovers=True
    )
    plan = plan_of([food, rest("19", "18"), rest("20", "18")], chicken, row("Løg", "1 KG."))

    def seen() -> tuple[list[str], bool, int]:
        needs.follow_leftovers(plan, 4.0)
        look(plan)
        amounts = [i["amount"] for i in food["ingredients"]]
        return amounts, food["makes_leftovers"], chicken["packages"]

    assert seen() == (["1500 g", "11 stk"], True, 3)
    plan["days"].pop()
    assert seen() == (["1000 g", "7 stk"], True, 2)
    last = plan["days"].pop()
    assert seen() == (["500 g", "4 stk"], False, 1)
    plan["days"].append(last)
    assert seen() == (["1000 g", "7 stk"], True, 2)  # as it was written
    # Written again, it is for two, as recipes are.
    food["ingredients"] = [item("kyllingebryst", "900 g")]
    assert needs.dinners(food) == 2


def test_a_saved_dinner_is_for_one() -> None:
    """A double dinner for 3.2 portions goes in the collection as one, for four."""
    food = dinner("18", "Gryde", item("laksefilet", "640 g"), makes_leftovers=True)
    plan = plan_of([food, rest("19", "18")])
    needs.follow_leftovers(plan, 3.2)
    saved = recipe_from_day(food)
    assert (saved["servings"], saved["ingredients"][0]["amount"]) == (4, "400 g")
    needs.follow_leftovers(plan, 5.0)  # guests later on: it was written for 3.2
    assert recipe_from_day(food)["ingredients"][0]["amount"] == "400 g"
    plan["days"].pop()
    needs.follow_leftovers(plan)
    assert recipe_from_day(food)["ingredients"][0]["amount"] == "400 g"


# ------------------------------------------------------------------ sent, bought and said


def test_what_is_sent_is_counted() -> None:
    """More is needed than was sent: the rest is a line of its own, of the same product."""
    sent = row("Hakket oksekød", "500 GR.", 40, amount=500, unit="g", sent=SENT, sized=True)
    first = dinner("18", "Frikadeller", item("hakket oksekød", "500 g"))
    plan = plan_of([first, dinner("19", "Chili", item("hakket oksekød", "1 kg"))], sent)
    change = look(plan)
    _sent, more = plan["shopping"]
    assert (sent["packages"], more["packages"], more["cost"]) == (1, 2, 80)
    assert (more["product"], more["note"]) == (sent["product"], needs.TOP_UP)
    assert not change.match  # known already
    # Less again: the rest goes, what is sent stays.
    plan["days"].pop()
    look(plan)
    assert plan["shopping"] == [sent]


def test_a_little_more_is_nothing() -> None:
    """1,020 g of the 1,000 that are sent is no reason for another pack."""
    sent = row("Ris", "1 KG.", sent=SENT)
    plan = plan_of([dinner("18", "Gryde", item("ris", "1020 g"))], sent)
    look(plan)
    assert plan["shopping"] == [sent]


def test_tins_and_grams_of_a_size_nobody_knows() -> None:
    """Two jars are on the list, and a new dish takes 300 g: bought, and to be looked at."""
    sent = row("Gadeknalder", amount=2, unit="pk", packages=2, sent=SENT, sized=True)
    plan = plan_of([dinner("18", "Ret", item("gadeknalder", "2 glas"))], sent)
    look(plan)
    assert plan["shopping"] == [sent]
    plan["days"].append(dinner("19", "Gryde", item("gadeknalder", "300 g")))
    look(plan, "19")
    more = plan["shopping"][1]
    assert (more["amount"], more["unit"], more["confidence"]) == (300, "g", "medium")


def test_the_familys_number_is_theirs() -> None:
    """Set to one for two, the line stays at one, whoever counts; a new dish with the
    thing buys its own, and takes it along when it goes."""
    beef = row("Hakket oksekød", "500 GR.", packages=1, packages_set=True)
    plan = plan_of([dinner("18", "Frikadeller", item("hakket oksekød", "1 kg"))], beef)
    look(plan)
    assert plan["shopping"] == [beef] and beef["packages_set"] == 1
    beef["packages"] = 2  # a later match counted again
    look(plan)
    assert beef["packages"] == 1
    plan["days"].append(dinner("19", "Chili", item("hakket oksekød", "500 g")))
    look(plan, "19")
    assert [x["packages"] for x in plan["shopping"]] == [1, 1]
    plan["days"].pop()
    look(plan)
    assert plan["shopping"] == [beef]


def test_enough_set_is_enough_for_a_new_dish() -> None:
    """Four packs set where one was needed cover the next dish too."""
    beef = row("Hakket oksekød", "500 GR.", packages=4, packages_set=4)
    plan = plan_of([dinner("18", "Frikadeller", item("hakket oksekød", "500 g"))], beef)
    look(plan)
    plan["days"].append(dinner("19", "Chili", item("hakket oksekød", "500 g")))
    look(plan, "19")
    assert plan["shopping"] == [beef]


def test_left_out_stays_out() -> None:
    """ "Har det" is about the dinners then; leftovers made of one later are bought for."""
    beef = row("Hakket oksekød", "500 GR.", skipped=True, have=True)
    plan = plan_of([dinner("18", "Frikadeller", item("hakket oksekød", "500 g"))], beef)
    look(plan)
    assert plan["shopping"] == [beef]
    plan["days"].append(rest("19", "18"))
    needs.follow_leftovers(plan)
    look(plan)
    assert [(x["packages"], bool(x.get("skipped"))) for x in plan["shopping"]] == [
        (1, True), (1, False),
    ]  # fmt: skip


def test_deleted_stays_deleted() -> None:
    """... through a move, leftovers and the recipe written again, until a new dish needs it."""
    potatoes = row("Kartofler", "2 KG.")
    plan = plan_of([dinner("18", "Frikadeller", item("kartofler", "1 kg"))], potatoes)
    look(plan)
    needs.take_off(plan, potatoes)
    plan["shopping"].clear()
    plan["days"][0]["date"] = "2026-10-19"
    plan["days"].append(rest("20", "19"))
    needs.follow_leftovers(plan)
    look(plan)
    assert plan["shopping"] == []
    plan["days"].append(dinner("21", "Fad", item("kartofler", "2 kg")))
    change = look(plan, "21")
    assert [(line["name"], line["amount"]) for line, _part in change.match] == [("Kartofler", 2000)]


def test_one_of_two_lines_deleted() -> None:
    """Some of it is sent, and the rest is deleted: no more, and no less."""
    sent = row("Ris", "1 KG.", id="s", sent=SENT, sized=True)
    plan = plan_of([dinner("18", "Gryde", item("ris", "2 kg"))], sent)
    look(plan)
    needs.take_off(plan, plan["shopping"].pop())
    look(plan)
    assert plan["shopping"] == [sent]
    # An open line beside the deleted one keeps its number.
    plan = plan_of([dinner("18", "Gryde", item("ris", "2 kg"))], row("Ris", "1 KG.", packages=2))
    look(plan)
    other = {**plan["shopping"][0], "id": "x", "packages": 1}
    plan["shopping"].append(other)
    needs.take_off(plan, plan["shopping"].pop(0))
    look(plan)
    assert (other["packages"], other["packages_set"]) == (1, 1)


def test_before_and_from_thursday() -> None:
    """The chicken on offer from thursday is for the dinners from then on."""
    late = row("Kyllingebryst", "500 GR.", buy_from="2026-10-22")
    plan = plan_of([dinner("23", "Wok", item("kyllingebryst", "500 g"))], late)
    look(plan)
    plan["days"].insert(0, dinner("19", "Gryde", item("kyllingebryst", "900 g")))
    change = look(plan, "19")
    assert len(change.match) == 1
    assert [(x["amount"], x.get("buy_from")) for x in plan["shopping"]] == [
        (500, "2026-10-22"), (900, None),
    ]  # fmt: skip
    # All of them from thursday: one line again.
    plan["days"].pop(0)
    look(plan)
    assert plan["shopping"] == [late]


def test_in_another_shops_packages() -> None:
    """By the size its heading says; else as many as the packages here it was put there for."""
    plan = plan_of(
        [dinner("18", "Gryde", item("kartofler", "6 kg"), item("ris", "3 kg"))],
        row("Kartofler", "1 KG.", buy_at="x", chain_price=25, chain_heading="Kartofler (5 KG / S)"),
        row("Ris", "1 KG.", packages=1, home_packages=2, buy_at="x", chain_price=30,
            chain_heading="Ris"),
    )  # fmt: skip
    look(plan)
    assert [(x["packages"], x["cost"]) for x in plan["shopping"]] == [(2, 50), (2, 60)]
    assert plan["shopping"][1]["home_packages"] == 3


def test_an_offer_bought_elsewhere_holds_as_much_as_here() -> None:
    """A shop with only its avis: 150 g of a 600 g offer, put in another shop that says no
    size. Twice as much is still one package there."""
    chicken = row(
        "Kyllingebryst", amount=150, unit="g", buy_at="x", chain_price=8, chain_heading="Kylling",
        avis_item={"name": "Kyllingebryst (tilbud)", "underline": "600 gr.", "price": 40},
    )  # fmt: skip
    plan = plan_of([dinner("18", "Wok", item("kyllingebryst", "150 g"))], chicken)
    look(plan)
    plan["days"][0]["ingredients"][0]["amount"] = "300 g"
    look(plan)
    assert [(x["amount"], x["packages"]) for x in plan["shopping"]] == [(300, 1)]


def test_only_a_name() -> None:
    """A shop without products: the amount is in the name, tins are counted."""
    plan = plan_of(
        [
            dinner("18", "Gryde", item("kikærter", "600 g"), item("hakkede tomater", "1 dåse")),
            dinner("19", "Suppe", item("hakkede tomater", "2 dåser"), item("tomatpuré", "2 spsk")),
        ],
        row("Kikærter", amount=1200, unit="g"),
    )
    look(plan)
    assert amounts_of(plan) == [
        ("Kikærter", 600, "g", 1), ("Hakkede tomater", 3, "pk", 3), ("Tomatpuré", 1, "pk", 1),
    ]  # fmt: skip
    assert mp.list_entry(plan["shopping"][0]) == {"name": "Kikærter (600 g)", "amount": 1}
    assert mp.list_entry(plan["shopping"][1]) == {"name": "Hakkede tomater", "amount": 3}


# ------------------------------------------------------------------ with the shop


async def test_a_plan_with_an_empty_list(init_integration: MockConfigEntry) -> None:
    """What a new plan asks for: the whole list from its dinners, with products and prices."""
    planner = init_integration.runtime_data.planner
    plan = plan_of([dinner("18", "Frikadeller", item("hakket oksekød", "900 g"), item("salt"))])
    assert await needs.async_sync(planner, plan, new_days=["2026-10-18"]) == []
    (beef,) = plan["shopping"]
    assert (beef["product"]["id"], beef["packages"]) == (30001, 2)
    assert plan["total"] == beef["cost"] == 80
    assert beef["for"] == [["2026-10-18", 0]]
    assert await needs.async_sync(planner, {"days": [], "shopping": []}) == []


@pytest.fixture
async def sent_plan(init_integration: MockConfigEntry) -> tuple[Any, dict[str, Any]]:
    """Two dinners' beef (2 packs) sent, and the shop's list to take it off."""
    planner = init_integration.runtime_data.planner
    beef = row("Hakket oksekød", "500 GR.", 40, packages=2, sent=SENT, sized=True, amount=1000,
               unit="g")  # fmt: skip
    plan = plan_of(
        [
            dinner("18", "Frikadeller", item("hakket oksekød", "500 g")),
            dinner("19", "Chili", item("hakket oksekød", "500 g")),
        ],
        beef,
    )
    planner.store.plans.insert(0, plan)
    return planner, plan


def _shop(state: str) -> AsyncMock:
    async def take(items: list[dict[str, Any]], before_write: Any = None) -> int:
        if before_write is not None:
            await before_write(items)
        for one in items:
            one["state"] = state
        return len(items)

    return AsyncMock(side_effect=take)


async def test_less_is_taken_off_the_shops_list(sent_plan: tuple[Any, dict[str, Any]]) -> None:
    """One dinner goes: one pack is taken off, and the line says so. Then the other."""
    planner, plan = sent_plan
    beef = plan["shopping"][0]
    with patch.object(planner, "_take_items", _shop("off")) as take:
        await pe.async_clear_day(planner, "p", "2026-10-19")
        assert take.call_args.args[0][0]["amount"] == 1
        assert (beef["packages"], beef["cost"], beef["note"]) == (1, 40, needs.LESS)
        assert beef["sent"]
        await pe.async_clear_day(planner, "p", "2026-10-18")
    assert plan["shopping"] == [] and "sent" not in beef


async def test_bought_there_is_bought(sent_plan: tuple[Any, dict[str, Any]]) -> None:
    """Ticked off in the shop's app: counted, and used by the next dish with it."""
    planner, plan = sent_plan
    beef = plan["shopping"][0]
    with patch.object(planner, "_take_items", _shop("bought")) as take:
        for day in ("2026-10-18", "2026-10-19"):
            await pe.async_clear_day(planner, "p", day)
        assert take.await_count == 1  # it is known now
    assert plan["shopping"] == [beef] and beef["bought"] and beef["packages"] == 2
    plan["days"][0].update(dinner("18", "Chili", item("hakket oksekød", "800 g")))
    await needs.async_sync(planner, plan, new_days=["2026-10-18"])
    assert plan["shopping"] == [beef]


async def test_the_shop_does_not_answer(sent_plan: tuple[Any, dict[str, Any]]) -> None:
    """What can't be taken off is still on the plan as sent, and is tried again."""
    planner, plan = sent_plan
    beef = plan["shopping"][0]
    with patch.object(planner, "_take_items", AsyncMock(side_effect=RemaError("nede"))):
        for day in ("2026-10-18", "2026-10-19"):
            await pe.async_clear_day(planner, "p", day)
    # Not for a dinner any more; waits apart until the shop answers again.
    assert plan["shopping"] == [] and plan["unlisting"] == [beef]
    assert beef["sent"] and beef["packages"] == 2
    with patch.object(planner, "_take_items", _shop("off")):
        await planner.async_retry_lists()  # by itself, now and then (__init__.py)
    assert plan["shopping"] == [] and "unlisting" not in plan and "sent" not in beef


async def test_an_older_plans_sent_items_stay(init_integration: MockConfigEntry) -> None:
    """Six kilos sent by an older version aren't taken off because a recipe says less."""
    planner = init_integration.runtime_data.planner
    old = row("Kartofler", "1 KG.", packages=6, sent=SENT)
    plan = plan_of([dinner("18", "Gryde", item("kartofler", "1 kg"))], old)
    with patch.object(planner, "_take_items", _shop("off")) as take:
        await needs.async_sync(planner, plan)
        assert old["packages"] == 6 and not take.called


async def test_a_name_is_written_again_with_less(init_integration: MockConfigEntry) -> None:
    """A shop without products: "(1000 g)" comes off the list, and "(500 g)" goes on."""
    planner = init_integration.runtime_data.planner
    beef = row("Hakket oksekød", amount=1000, unit="g", sent=SENT, sized=True)
    plan = plan_of([dinner("18", "Frikadeller", item("hakket oksekød", "500 g"))], beef)
    with (
        patch.object(planner, "_take_items", _shop("off")) as take,
        patch.object(planner, "_add_items", AsyncMock()) as add,
    ):
        await needs.async_sync(planner, plan)
    assert take.call_args.args[0][0]["name"] == "Hakket oksekød (1000 g)"
    assert add.call_args.args[0] == [{"name": "Hakket oksekød (500 g)", "amount": 1}]
    assert beef["sent"]
    # It can't be put on again: in the basket, to be sent.
    plan["days"][0]["ingredients"][0]["amount"] = "200 g"
    with (
        patch.object(planner, "_take_items", _shop("off")),
        patch.object(planner, "_add_items", AsyncMock(side_effect=RemaError("nede"))),
    ):
        await needs.async_sync(planner, plan)
    assert "sent" not in beef and beef["amount"] == 200


async def test_own_recipe_needs_no_ai(init_integration: MockConfigEntry) -> None:
    """The family's own recipe can be put on a day without an AI."""
    planner = init_integration.runtime_data.planner
    planner.store.recipes.insert(
        0,
        {"id": "r", "name": "Omelet", "type": "normal", "servings": 4, "ingredients": [item("æg", "8 stk")],
         "steps": [{"text": "Pisk.", "minutes": 5}], "rating": "like", "favorite": False},
    )  # fmt: skip
    planner.store.plans.insert(0, plan_of([dinner("18", "", type="tom")]))
    plan = await pe.async_swap_dish(
        planner, "p", "2026-10-18", {"dish": "Omelet", "recipe_id": "r"}
    )
    assert [x["name"] for x in plan["shopping"]] == ["Æg"]


async def test_a_dish_whose_recipe_cannot_be_written(
    init_integration: MockConfigEntry, ai_task: str
) -> None:
    """The AI writes no recipe for the dish they chose: the day keeps the dinner it had, and
    the list is as it was."""
    planner = init_integration.runtime_data.planner
    plan = plan_of(
        [
            dinner("18", "Frikadeller", item("hakket oksekød", "500 g")),
            dinner("19", "Wok", item("ris", "300 g")),
        ],
        row("Hakket oksekød", "500 GR.", 40, amount=500, unit="g"), row("Ris", "1 KG."),
    )  # fmt: skip
    planner.store.plans.insert(0, plan)
    ask = AsyncMock(side_effect=mp.HomeAssistantError("nede"))
    with (
        patch.object(planner, "_async_ask_ai", ask),
        pytest.raises(mp.HomeAssistantError, match="nede"),
    ):
        await pe.async_swap_dish(planner, "p", "2026-10-19", {"dish": "Chili"})
    assert plan["days"][1]["dish"] == "Wok"
    assert [(x["name"], x["packages"]) for x in plan["shopping"]] == [
        ("Hakket oksekød", 1),
        ("Ris", 1),
    ]


async def test_the_refresh_leaves_an_older_plan(
    init_integration: MockConfigEntry, mock_client: MagicMock
) -> None:
    """At 02:00 nobody looks: an older plan's list is not made over then."""
    planner = init_integration.runtime_data.planner
    plan = plan_of([dinner("18", "Gryde", item("ris", "1 kg"))], row("Ris", "1 KG.", packages=4))
    planner.store.plans.insert(0, plan)
    await planner.async_refresh_offers("p")
    assert plan["shopping"][0]["packages"] == 4
    await pe.async_sync_plan(planner, "p")  # asked to
    assert plan["shopping"][0]["packages"] == 1


async def test_what_a_package_is_enough_for_is_asked_once(
    init_integration: MockConfigEntry,
) -> None:
    """Six of something nobody knows the weight of: the family says two boxes, and next week
    twelve of them are four, unasked."""
    planner = init_integration.runtime_data.planner

    def week(amount: str) -> dict[str, Any]:
        line = row("Snurrebasser", "300 GR.")
        line["product"]["id"] = 77
        return plan_of([dinner("2026-10-18", "Snurrebasser", item("Snurrebasser", amount))], line)

    with patch.object(needs, "_async_find", AsyncMock()):
        plan = week("6 stk")
        await needs.async_sync(planner, plan)
        line = plan["shopping"][0]
        assert line["count_unsure"]
        line.update(packages=2, packages_set=2, reviewed=True)
        await needs.async_sync(planner, plan)
        assert planner.store.holds == {"77": {"stk": 3.0}}
        plan = week("12 stk")
        await needs.async_sync(planner, plan)
    line = plan["shopping"][0]
    assert line["packages"] == 4
    assert not line.get("count_unsure")


def test_a_side_without_an_amount_is_a_portion_each() -> None:
    """ "Kartofler" with no number beside another dinner's 2 kg: a portion each besides, not
    the other dinner's potatoes only (attacker planer1 no. 5). Settings without a household
    count two portions."""
    plan = plan_of(
        [
            dinner("18", "Forloren hare", item("Kartofler")),
            dinner("19", "Hakkebøffer", item("kartofler", "2 kg")),
        ],
        row("Kartofler", "2 KG. / DANMARK", recipe=True),
    )
    look(plan)
    assert amounts_of(plan) == [("Kartofler", 2500, "g", 2)]


def test_glass_potatoes_are_not_fresh_ones() -> None:
    """A jar of "glaskartofler" is its own line, never fresh potatoes (planer1 no. 6)."""
    plan = plan_of(
        [
            dinner("18", "Brunede kartofler", item("glaskartofler", "1 glas")),
            dinner("19", "Hakkebøffer", item("kartofler", "1 kg")),
        ]
    )
    look(plan)
    assert len(plan["shopping"]) == 2, amounts_of(plan)


def test_a_cup_is_a_cup() -> None:
    """ "1 bæger creme fraiche" linked to a 500 g tub is one usual cup, not 500 g: one of
    REMA's 200 g cups."""
    need = measure("creme fraiche", "1 bæger", "500 GR. / ARLA")
    assert packages_of(need or {}, "200 GR. / REMA 1000", "creme fraiche") == (1, True)
    assert packages_of(need or {}, "500 GR. / ARLA", "creme fraiche") == (1, True)


def test_eleven_gyoza() -> None:
    """Eleven gyoza of a 191 g bag ("GYOZA M/KYLLING" is no whole chicken): two bags."""
    line = row("Frosne gyoza", "191 GR. / INSPIRING FOOD", amount=11, unit="stk", recipe=True)
    line["search"] = "GYOZA M/KYLLING"
    assert needs._count(line)[0] == 2


def test_what_needs_no_number() -> None:
    """Croutoner without an amount are one bag (only meat the catalogue knows must say how
    much); "3 cm ingefær" is 15 g; "1 tærtedej" one roll: no question about the number."""
    for name, amount, underline in (
        ("croutoner", "", "75 GR. / REMA 1000"),
        ("ingefær", "3 cm", "200 GR. / LAND/KL.: SE VAREN"),
        ("tærtedej", "1", "275 GR. / HUMLUM"),
    ):
        plan = plan_of([dinner("18", "Ret", item(name, amount))], row(name, underline, recipe=True))
        look(plan)
        line = plan["shopping"][0]
        assert (line["packages"], line.get("confidence")) == (1, None), (name, line.get("note"))
