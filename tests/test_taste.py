"""A week that tastes of something different each day, and says what it does.

Each test is a finding of round planer1 (its number) or of the night's 500 plans."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from custom_components.middagsro.dishes import check_plan, minced_for_pieces
from custom_components.middagsro.make import mark_have, needs_a_side, told
from custom_components.middagsro.matching import needs_review
from custom_components.middagsro.needs import summary
from custom_components.middagsro.taste import cold, reheats, starch
from custom_components.middagsro.week import Slot, Solver, Week, rest_days
from custom_components.middagsro.wishes import read_note

from .test_week import DAYS, dish

SUNDAY, MONDAY, TUESDAY, WEDNESDAY, THURSDAY, FRIDAY, SATURDAY = DAYS


def _solve(days: list[date], pool: list[Any], **week: Any) -> list[str | None]:
    slots = [Slot(d) for d in days if d not in week.get("rests", {})]
    chosen = Solver(Week(slots, max_veg=7, seed="s", **week), pool).solve()
    return [d.name if d else None for d in chosen]


def test_a_roast_is_not_for_a_tuesday() -> None:
    """No. 13: an offer on the main item weighs less than an afternoon in the kitchen."""
    quick = dish("Hakkebøffer med bløde løg", "600 g hakket oksekød")
    roast = dish("Grydesteg med sovs", "1 kg grydesteg", total=210, main_offer=True)
    assert _solve([TUESDAY], [quick, roast]) == ["Hakkebøffer med bløde løg"]
    assert _solve([SATURDAY], [quick, roast]) == ["Grydesteg med sovs"]
    # Asked for by name on that day it may; a kind of dinner ("okse") asks for no afternoon.
    named = read_note("grydesteg tirsdag", [TUESDAY])
    assert _solve([TUESDAY], [quick, roast], wants=named) == ["Grydesteg med sovs"]
    kind = read_note("oksekød tirsdag", [TUESDAY])
    assert _solve([TUESDAY], [quick, roast], wants=kind) == ["Hakkebøffer med bløde løg"]
    # The name tells when the page doesn't: a whole roast duck is never 40 minutes.
    assert dish("Hel and med sauce og surt").minutes > 75


def test_fish_once_a_week() -> None:
    """No fish in 169 of 260 weeks without AI: a week without any costs, where there is fish
    and the family eats it."""
    meats = [
        dish("Frikadeller", "500 g hakket svinekød"),
        dish("Kylling i karry", "500 g kyllingebryst"),
    ]
    laks = dish("Ovnbagt laks", "600 g laksefilet")
    slots = [Slot(d) for d in DAYS[1:4]]
    solver = Solver(Week(slots, seed="s"), [*meats, laks])
    assert solver.taste([*meats, laks]) == 0
    assert solver.taste([*meats, None]) == Solver.NO_FISH
    assert Solver(Week(slots, seed="s", fish=False), [*meats, laks]).taste([*meats, None]) == 0
    assert Solver(Week(slots, seed="s"), meats).taste([*meats, None]) == 0  # no fish to have


def test_no_third_day_of_potatoes() -> None:
    """205 of 560 weeks had the same starch three days in a row; leftovers count."""
    potatoes = [dish(f"Kartoffelret {n}", "1 kg kartofler, 500 g svinekød", id=n) for n in "abcd"]
    rice = dish("Kylling med ris", "300 g ris, 500 g kyllingebryst", id="r", per_person=30.0)
    assert {d.starch for d in potatoes} == {"kartofler"}
    chosen = _solve([SUNDAY, MONDAY, TUESDAY], [*potatoes, rice])
    assert chosen[1] == "Kylling med ris"  # potatoes, rice, potatoes
    # Sunday cooks double for monday: tuesday is the third day.
    chosen = _solve([SUNDAY, MONDAY, TUESDAY], [*potatoes, rice], rests={MONDAY: SUNDAY})
    assert "Kylling med ris" in chosen


def test_leftovers_are_of_a_dish_that_heats() -> None:
    """No. 20 and 14: a wok or fish is not cooked double; a cold dish's rest is served."""
    wok = dish("Kyllingewok med grønt", "500 g kyllingebryst, 300 g nudler", per_person=5.0)
    stew = dish("Oksegryde", "600 g oksekød i tern", per_person=30.0)
    slots = [Slot(SUNDAY, keeps=True)]
    chosen = Solver(Week(slots, max_veg=7, seed="s", rests={MONDAY: SUNDAY}), [wok, stew]).solve()
    assert chosen[0] is stew
    assert not reheats("Ovnbagt laks", None, "fisk") and reheats(
        "Kylling i cremet svampesauce", None, "kylling"
    )
    assert cold("Pastasalat med kylling", "pasta") and not cold("Lasagne", "pasta")
    rests = rest_days(DAYS, 2, fixed=set(), taken={WEDNESDAY}, banned=set(), poor={WEDNESDAY})
    assert WEDNESDAY not in rests.values()


def test_an_open_day_is_worse_than_one_more_vegetarian_dinner() -> None:
    """test_update_with_an_empty_answer: five vegetarian dinners of the family's own and a
    rule of one: the fifth was dropped for an empty day."""
    names = ("Linsesuppe", "Chili sin carne", "Grøntsagslasagne", "Porretærte", "Falafel i pita")
    vegs = [dish(n, "300 g linser") for n in names]
    solver = Solver(Week([Slot(d) for d in DAYS[:5]], max_veg=1, update=True), vegs)
    assert None not in solver.solve()


def test_every_wish_has_a_line() -> None:
    """No. 7, 8: a remark is no dish, two wishes in a sentence are two, and none is lost."""
    laks = dish("Ovnbagt laks", "600 g laksefilet", total=30)
    gryde = dish("Oksegryde", "600 g oksekød i tern", total=90)
    chosen = {TUESDAY: laks, THURSDAY: gryde}
    plan = {"days": [{"date": d.isoformat(), "type": "normal"} for d in DAYS]}
    wants = read_note(
        "fisk tirsdag og kylling torsdag. Lørdag kommer mormor. Hurtig mad torsdag", DAYS
    )
    lines = {c["requirement"]: c["ok"] for c in told(wants, chosen, plan, by_ai=False)}
    assert lines == {
        'Ønsket "fisk tirsdag": tirsdag Ovnbagt laks': True,
        'Ønsket "kylling torsdag" kunne ikke opfyldes med de opskrifter, der er': False,
        '"Lørdag kommer mormor" kunne ikke læses, for planen er lavet uden AI. Tjek selv': False,
        'Ønsket "Hurtig mad torsdag" er ikke holdt: torsdag Oksegryde (90 min.)': False,
    }
    ai = told(read_note("lørdag kommer mormor", DAYS), chosen, plan, by_ai=True)
    assert ai == [{"requirement": '"lørdag kommer mormor" er givet videre til AI\'en', "ok": True}]


def test_use_the_cream_buys_no_cream() -> None:
    """No. 3: "brug fløden" and a recipe's piskefløde: the same question decides both."""
    plan = {
        "shopping": [
            {"name": "Piskefløde eller mælk"},
            {"name": "Kokosfløde"},
            {"name": "Flødeost"},
        ]
    }
    mark_have(plan, read_note("brug fløden", DAYS))
    assert [bool(line.get("have")) for line in plan["shopping"]] == [True, False, False]


def test_a_stew_without_a_side_says_so() -> None:
    """No. 17: chili without rice, untold."""
    assert needs_a_side(dish("Chili con carne", "500 g hakket oksekød, 1 dåse kidneybønner"))
    assert not needs_a_side(dish("Kylling i karry med ris", "500 g kyllingebryst, 300 g ris"))
    assert not needs_a_side(dish("Tomatsuppe", "1 kg tomater"))
    assert starch("Boller i karry", ["hakket svinekød", "ris"]) == "ris"


def test_what_the_plan_says_is_true() -> None:
    """No. 9, 10, 11: the offers counted, tomatoes are no meat, a fixed pizza is no repeat."""
    plan: dict[str, Any] = {
        "days": [
            {"date": "2026-10-23", "weekday": "fredag", "dish": "Pizza", "type": "fast", "ingredients": []},
            {"date": "2026-10-24", "weekday": "lørdag", "dish": "Oksegryde med rødder", "type": "normal",
             "ingredients": [], "uses": ["Hakkede tomater", "Oksekød i tern"]},
        ],
        "shopping": [
            {"name": "Hakkede tomater", "product": {"is_advertised": True}},
            {"name": "Oksekød i tern", "offer_name": "Oksekød"},
            {"name": "Mel", "product": {"is_advertised": True}, "skipped": True},
        ],
    }  # fmt: skip
    assert summary(plan) == "2 retter, 2 varer på tilbud."
    assert minced_for_pieces(plan, plan["days"][1]) is None
    problems = check_plan(plan, {"fixed_days": []}, recent=["Pizza"], due_ids=set())
    assert not [p for p in problems if "Pizza" in p], problems


def test_a_product_the_shop_does_not_sell_is_no_question() -> None:
    """REMA has no ricotta: on the list as written, with a note, and not asked about."""
    line = {"name": "Ricotta", "product": None, "confidence": "low", "not_sold": True,
            "note": "Ikke fundet hos REMA 1000"}  # fmt: skip
    assert not needs_review(line)
    assert needs_review({**line, "not_sold": False})


def test_two_weeks_in_a_row() -> None:
    """The days before the plan count: friday and saturday potatoes, sunday not again."""
    potatoes = dish("Kartoffelret", "1 kg kartofler, 500 g svinekød", per_person=1.0)
    rice = dish("Kylling med ris", "300 g ris, 500 g kyllingebryst", per_person=30.0)
    before = [
        (SUNDAY - timedelta(days=2), "kartofler", None),
        (SUNDAY - timedelta(days=1), "kartofler", None),
    ]
    assert _solve([SUNDAY], [potatoes, rice], before=before) == ["Kylling med ris"]


def test_too_few_recipes_is_said_once() -> None:
    """planer1: one red line per repeated dish plus one; now one line that counts them."""
    from custom_components.middagsro.dish_words import search_words  # noqa: PLC0415
    from custom_components.middagsro.make import few_recipes  # noqa: PLC0415

    assert few_recipes(9, 3) == (
        "Kun 9 nye opskrifter passer til planen, så 3 retter har I fået for nylig. "
        "Vælg madsider under Indstillinger, eller gem flere opskrifter, så bliver den næste bedre"
    )
    # The sites are searched with the family's diet too, not only the avis.
    words = search_words(["Laks", "Hakket oksekød"], {"allergies": ["gluten"], "avoid": []}, SUNDAY)
    assert words[0] == "glutenfri"


def test_naan_and_rice_are_both_counted() -> None:
    """Night run: tandoori with naan and rice monday, its rest tuesday, then rice again."""
    tandoori = dish("Tandoori kylling med naan", "500 g kyllingelår, 4 naanbrød, 300 g ris")
    assert tandoori.starches == {"brød", "ris"}
    stroganoff = dish("Skinkestroganoff med ris", "500 g skinke, 300 g ris")
    pasta = dish("Tunpasta med majs", "400 g pasta, 2 dåser tun")
    chosen = _solve(
        [MONDAY, TUESDAY, WEDNESDAY], [tandoori, stroganoff, pasta], rests={TUESDAY: MONDAY}
    )
    assert "Skinkestroganoff med ris" not in chosen[1:] or chosen[0] != "Tandoori kylling med naan"
