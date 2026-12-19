"""week.py: what a recipe is, what the family wrote, and which dinner goes on which day."""

from __future__ import annotations

from datetime import date, timedelta
from itertools import pairwise
from typing import Any

import pytest

from custom_components.middagsro.week import (
    Answer,
    Dish,
    Slot,
    Solver,
    Week,
    in_season,
    minutes_of,
    packages_cost,
    rest_days,
    rule_extras,
    traits,
)
from custom_components.middagsro.wishes import Want, at_table, fits_want, read_note

SUNDAY = date(2026, 10, 18)
DAYS = [SUNDAY + timedelta(days=i) for i in range(7)]
MONDAY, TUESDAY, WEDNESDAY, THURSDAY, FRIDAY, SATURDAY = DAYS[1:]


def _items(text: str) -> list[dict[str, Any]]:
    """ "600 g laksefilet, 800 g kartofler" as a recipe's ingredients."""
    from custom_components.middagsro.recipes import split_ingredient  # noqa: PLC0415

    return [split_ingredient(part) for part in text.split(",") if part.strip()]


def dish(name: str, items: str = "", **fields: Any) -> Dish:
    recipe = {"name": name, "servings": 4, "ingredients": _items(items), "steps": []}
    out = Dish(fields.pop("id", name), name, recipe)
    out.active, out.total = 20, 40
    for key, value in fields.items():
        setattr(out, key, value)
    return out


@pytest.mark.parametrize(
    ("name", "items", "protein", "form", "main", "dinner"),
    [
        ("Ovnbagt laks med kartofler", "600 g laksefilet, 800 g kartofler", "fisk", None, "laksefilet", True),
        ("Mørbradgryde", "1 stk mørbrad af gris, 1 pakke cocktailpølse", "gris", "gryde", "mørbrad af gris", True),
        ("Kartoffelsuppe med bacon", "1 kg kartofler, 100 g bacon", "gris", "suppe", "bacon", True),
        ("Hamburgerryg med grønlangkål", "1 kg hamburgerryg, 500 g grønkål", "gris", "steg", "hamburgerryg", True),
        ("Chili sin carne", "2 dåser kidneybønner, 300 g ris", None, "gryde", "kidneybønner", True),
        ("Boller i karry", "500 g hakket grisekød, 3 dl mælk", "gris", "gryde", "hakket grisekød", True),
        ("Glutenfri tortilla med and og gomadressing", "400 g andebryst, 4 tortillas", "and", "brød", "andebryst", True),
        # Sides and snacks are no dinner.
        ("Rösti", "800 g kartofler", None, None, None, False),
        ("Bagte rodfrugter", "500 g gulerødder, 500 g pastinak", None, None, None, False),
        ("Ristede kartofler", "1 kg kartofler", None, None, None, False),
        ("Æggemuffins med hytteost", "8 æg, 200 g hytteost", None, None, "æg", False),
        ("Svesker-bar", "200 g svesker, 100 g mandler", None, None, None, False),
        ("Bagte kartofler med fyld", "4 stk bagekartofler, 150 g skinke i skiver", "gris", None, "skinke i skiver", True),
    ],
)  # fmt: skip
def test_what_a_recipe_is(
    name: str, items: str, protein: str | None, form: str | None, main: str | None, dinner: bool
) -> None:
    """The main item, the meat, the kind of dish, and whether it is a dinner at all."""
    kind = traits(name, _items(items))
    assert (kind.protein, kind.form, kind.main, kind.dinner) == (protein, form, main, dinner)


def test_minutes_and_season() -> None:
    """Time is read from the steps when a recipe doesn't say; a roast duck is for winter."""
    recipe = {
        "steps": [
            {"text": "Skær grøntsagerne.", "minutes": 10},
            {"text": "Bag i ovnen i 50-60 minutter.", "minutes": 5},
            {"text": "Lad det hvile i 1 time i køleskabet.", "minutes": 0},
        ]
    }
    assert minutes_of(recipe) == (15, 145)  # 10 of work, 120 waiting, 15 to get going
    assert minutes_of({**recipe, "total_minutes": 60, "active_minutes": 25}) == (25, 60)
    assert minutes_of({"steps": ["Server."]}) == (0, 0)
    assert not in_season("Klassisk andesteg", date(2026, 7, 1))
    assert in_season("Klassisk andesteg", date(2026, 12, 20))
    assert in_season("Lasagne", date(2026, 7, 1))


def test_what_the_family_wrote() -> None:
    """Everything the family wrote is read (wishes.py); what isn't understood is a remark.
    "Inden torsdag" ends on wednesday; two days, guests and "nemt og hurtigt" are read too."""

    def read(text: str) -> list[tuple[str, tuple[str, ...], date | None, date | None]]:
        return [(w.kind, w.words, w.day, w.before) for w in read_note(text, DAYS)]

    assert read("fisk tirsdag") == [("dish", ("fisk",), TUESDAY, None)]
    assert read("Fløden skal bruges inden torsdag") == [("use", ("fløde",), None, WEDNESDAY)]
    assert read("brug gulerødderne") == [("use", ("gulerødder",), None, None)]
    assert read("ingen pasta fredag, vi vil gerne have lasagne") == [
        ("not", ("pasta",), FRIDAY, None),
        ("dish", ("lasagne",), None, None),
    ]
    assert read("Fredag er altid pizzadag") == [("dish", ("pizza",), FRIDAY, None)]
    assert read("Noget nemt og hurtigt") == [("quick", (), None, None)]
    assert read("mandag og tirsdag pasta") == [
        ("dish", ("pasta",), MONDAY, None),
        ("dish", ("pasta",), TUESDAY, None),
    ]
    assert read("6 gæster lørdag") == [("guests", (), SATURDAY, None)]
    assert [w.kind for w in read_note("pizza fredag", DAYS[:3])] == ["off"]  # not on this plan
    wants = read_note("6 gæster lørdag. Vi er 8 på fredag. Vi er 2 på søndag", DAYS)
    assert at_table(wants, DAYS, 3) == {SATURDAY: 9, FRIDAY: 8, SUNDAY: 2}


def test_a_dish_is_what_was_asked_for() -> None:
    laks = dish("Ovnbagt laks med ris", "600 g laksefilet, 300 g ris")
    kage = dish("Æggekage", "8 æg, 2 dl fløde")
    assert fits_want(laks, Want("dish", "", ("fisk",)))
    assert fits_want(laks, Want("dish", "", ("laks",)))
    assert not fits_want(kage, Want("dish", "", ("laks",)))
    assert fits_want(kage, Want("dish", "", ("vegetar",)))
    assert fits_want(kage, Want("use", "", ("fløde",)))
    assert not fits_want(laks, Want("use", "", ("fløde",)))


def test_standing_rules_put_things_on_a_dish() -> None:
    """ "Altid frisk broccoli til laks": on the salmon, and only when it isn't there."""
    rules = ["Altid frisk broccoli til laks", "Aldrig svampe"]
    laks = {"ingredients": _items("600 g laksefilet"), "servings": 4}
    assert rule_extras(rules, "Ovnbagt laks", laks) == [
        {"name": "frisk broccoli", "amount": "400 g", "rule": True}
    ]
    has = {"ingredients": _items("600 g laksefilet, 1 broccoli"), "servings": 4}
    assert rule_extras(rules, "Ovnbagt laks", has) == []
    assert rule_extras(rules, "Lasagne", {"ingredients": _items("500 g hakket oksekød")}) == []


def test_leftover_days() -> None:
    """Never the first day, never two in a row, not on banned days; the family's own stand."""
    kwargs: dict[str, Any] = {"fixed": set(), "taken": set(), "banned": set()}
    rests = rest_days(DAYS, 2, **kwargs)
    assert len(rests) == 2 and SUNDAY not in rests
    assert all(day - source == timedelta(days=1) for day, source in rests.items())
    assert all(day.weekday() <= 3 for day in rests)  # the weekend is for cooking
    assert rest_days(DAYS, 2, **kwargs, asked={FRIDAY, WEDNESDAY}) == {
        WEDNESDAY: TUESDAY,
        FRIDAY: THURSDAY,
    }
    assert rest_days(DAYS, 1, **{**kwargs, "asked": {MONDAY}, "banned": {0}}) != {MONDAY: SUNDAY}
    own = rest_days(DAYS, 1, **{**kwargs, "fixed": {THURSDAY, FRIDAY}})
    assert own == {THURSDAY: WEDNESDAY, FRIDAY: WEDNESDAY}  # two in a row, as they want it
    assert rest_days([SUNDAY], 1, **kwargs) == {}
    full = rest_days(DAYS, 2, **{**kwargs, "taken": set(DAYS[1:-1])})
    assert full == {SATURDAY: FRIDAY}  # as many as there is room for


def _week(days: int = 5, **fields: Any) -> Week:
    slots = fields.pop("slots", None) or [
        Slot(d, weekday_limit=30 if d.weekday() < 5 else 0) for d in DAYS[:days]
    ]
    return Week(slots, **{"max_veg": 1, "seed": "x", **fields})


POOL = [
    dish("Frikadeller", "500 g hakket svinekød", per_person=12.0),
    dish("Krebinetter", "500 g hakket svinekød", per_person=11.0),
    dish("Medister med rødkål", "500 g medister", per_person=10.0),
    dish("Lasagne", "500 g hakket oksekød", per_person=25.0),
    dish("Tacos med oksekød", "500 g hakket oksekød", per_person=26.0),
    dish("Ovnbagt laks", "600 g laksefilet", per_person=35.0),
    dish("Kylling i karry", "500 g kyllingebryst", per_person=24.0),
    dish("Kyllingesuppe", "500 g kyllingebryst", per_person=22.0),
    dish("Linsesuppe", "300 g linser", per_person=8.0),
    dish("Pastasalat med bønner", "400 g pasta, 1 dåse hvide bønner", per_person=9.0),
]  # fmt: skip


def _names(chosen: list[Dish | None]) -> list[str | None]:
    return [d.name if d else None for d in chosen]


def test_a_week_is_varied_not_the_cheapest() -> None:
    """The same meat at most twice, no two of a kind in a row, one vegetarian dinner."""
    chosen = Solver(_week(6), POOL).solve()
    assert None not in chosen
    meats = [d.protein for d in chosen if d]
    assert max(meats.count(m) for m in meats) <= 2
    assert meats.count(None) <= 1
    forms = [d.form for d in chosen if d]
    assert all(a != b or a is None for a, b in pairwise(forms))
    assert len(set(_names(chosen))) == 6
    # The same week again gives the same plan; another week another one.
    assert _names(Solver(_week(6), POOL).solve()) == _names(chosen)


def test_half_of_the_main_items_are_on_offer() -> None:
    """Dishes whose main item is on offer fill half of the week, dear ones too."""
    pool = [dish(d.name, "", recipe=d.recipe, per_person=d.per_person) for d in POOL]
    for d, old in zip(pool, POOL, strict=True):
        d.main, d.protein, d.form, d.vegetarian = old.main, old.protein, old.form, old.vegetarian
    by_name = {d.name: d for d in pool}
    for name in ("Ovnbagt laks", "Lasagne", "Kylling i karry"):
        by_name[name].main_offer = True
    assert {"Ovnbagt laks", "Lasagne", "Kylling i karry"} <= set(
        _names(Solver(_week(5), pool).solve())
    )
    # An offer from thursday is no use on sunday.
    by_name["Ovnbagt laks"].offer_from = THURSDAY
    chosen = _names(Solver(_week(5), pool).solve())
    assert chosen.index("Ovnbagt laks") == 4


def test_the_familys_words_come_first() -> None:
    """Wishes, favourites that are due, vegetarian days and minutes beat price and offers."""
    slow = dish("Gullasch", "600 g oksekød i tern", active=60, total=120)
    pool = [*POOL, slow]
    slots = [Slot(d, weekday_limit=30 if d.weekday() < 5 else 0) for d in DAYS[:5]]
    slots[3].veg = True
    week = _week(slots=slots, wants=read_note("fisk tirsdag, gerne gullasch", DAYS))
    chosen = _names(Solver(week, pool).solve())
    assert chosen[2] == "Ovnbagt laks"
    assert chosen[0] == "Gullasch"  # sunday: there is time
    assert chosen[3] in ("Linsesuppe", "Pastasalat med bønner")
    due = dish("Tacos med fars", "500 g hakket oksekød", due=True, per_person=99.0)
    assert "Tacos med fars" in _names(Solver(_week(5), [*POOL, due]).solve())


def test_the_ais_choice_holds_unless_it_breaks_a_rule() -> None:
    """Its dishes stay on their days; a third pork dinner or a dish twice is changed."""
    good = {DAYS[0]: "Lasagne", DAYS[1]: "Kyllingesuppe", DAYS[2]: "Ovnbagt laks", DAYS[3]: "Frikadeller"}  # fmt: skip
    chosen = Solver(_week(4), POOL, Answer(picks=good)).solve()
    assert _names(chosen) == list(good.values())
    bad = {DAYS[0]: "Frikadeller", DAYS[1]: "Krebinetter", DAYS[2]: "Medister med rødkål"}
    chosen = Solver(_week(3), POOL, Answer(picks=bad)).solve()
    assert [d.protein for d in chosen if d].count("gris") <= 2
    unknown = Solver(_week(3), POOL, Answer(picks={DAYS[0]: "findes ikke"})).solve()
    assert None not in unknown


def test_too_few_dishes() -> None:
    """No dish is made twice in a week; one from the last weeks only instead of none."""
    two = [
        dish("Lasagne", "500 g hakket oksekød"),
        dish("Lasagne med salat", "500 g hakket oksekød"),
    ]
    assert _names(Solver(_week(3), two).solve()).count(None) == 2
    again = dish("Ovnbagt laks", "600 g laksefilet", again=3)
    assert sorted(map(str, _names(Solver(_week(2), [two[0], again]).solve()))) == ["Lasagne", "Ovnbagt laks"]  # fmt: skip
    assert "Ovnbagt laks" not in _names(Solver(_week(2), [*POOL[:4], again]).solve())
    own = dish("Pizza", "")
    slots = [Slot(DAYS[0], own), Slot(DAYS[1])]
    assert _names(Solver(_week(slots=slots), []).solve()) == ["Pizza", None]


def test_a_package_is_used_again() -> None:
    """Half a cream for one dinner is the other half for the next."""
    one = dish("Boller i karry", "", basket=[("fløde", 0.5, 20.0), ("kød", 1.0, 30.0)])
    two = dish("Flødekartofler", "", basket=[("fløde", 0.5, 20.0)])
    other = dish("Suppe", "", basket=[("porre", 0.5, 20.0)])
    assert packages_cost([one, two]) == 50.0
    assert packages_cost([one, other]) == 70.0
    # A budget is kept by taking cheaper dishes.
    dear = [dish(f"{n} steg", "", id=n, protein=n, basket=[(n, 1.0, 200.0)]) for n in ("okse", "lam")]  # fmt: skip
    cheap = [dish(n, "", basket=[(n, 1.0, 30.0)]) for n in ("Æggekage", "Grøntsagsgryde")]
    picks = {DAYS[0]: "okse", DAYS[1]: "lam"}
    week = _week(2, budget=100, max_veg=4)
    assert sorted(map(str, _names(Solver(week, [*dear, *cheap], Answer(picks=picks)).solve()))) == ["Grøntsagsgryde", "Æggekage"]  # fmt: skip
