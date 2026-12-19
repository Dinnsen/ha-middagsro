"""fix-r6mad: the classes of r6mad's findings, as sets. Every kind of dinner is judged by
what it is made of; every word of a recipe's line is read; a free-from ingredient covers its
own whole word only; a product the family chose carries what they knew, whichever way it
comes back; and the family's rules are every shop's."""

from __future__ import annotations

import copy
from typing import Any

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.middagsro import allergens, safety
from custom_components.middagsro.bilka import BILKA_ID
from custom_components.middagsro.dishes import TEXT_TYPE
from homeassistant.core import HomeAssistant

from .test_store_selection import second_entry

__all__ = ["second_entry"]

NUTS = {"allergies": ["nuts"], "avoid": []}
CURRY = [{"name": "kyllingebryst", "amount": "600 g"}, {"name": "cashewnødder", "amount": "1 pose"}]


def _day(date: str, dish: str, ingredients: list[dict[str, Any]], **more: Any) -> dict[str, Any]:
    return {"date": date, "dish": dish, "type": "normal", "ingredients": ingredients,
            "steps": [{"text": "Steg det hele."}], "tip": "", "uses_leftovers_from": None,
            "makes_leftovers": False, **more}  # fmt: skip


def _plan(*days: dict[str, Any], **more: Any) -> dict[str, Any]:
    return {"id": "p", "shopping": [], "days": list(days), **more}


def _rest(date: str, source: str | None) -> dict[str, Any]:
    return _day(date, "Rester af kyllingekarry", [], type="rester", uses_leftovers_from=source)


# ------------------------------------------------------------------ every kind of day

COOKED = _day("2026-10-12", "Kyllingekarry", CURRY, makes_leftovers=True)


def _kinds() -> dict[str, tuple[dict[str, Any], dict[str, Any], list[dict[str, Any]]]]:
    """(plan, the day looked at, other plans) for each kind of dinner, all with nuts."""
    week = _plan(copy.deepcopy(COOKED), _rest("2026-10-14", "2026-10-12"))
    last_week = _plan(copy.deepcopy(COOKED))
    across = _plan(_rest("2026-10-13", "2026-10-12"))
    of_week = _plan(copy.deepcopy(COOKED), _rest("2026-10-15", None) | {"dish": "Rester fra ugen"})
    freezer = _plan(_day("2026-01-01", "Kyllingegryde", CURRY), kind="freezer")
    guests = _plan(_day("2026-12-24", "Karry til gæster", CURRY, people=8))
    past = _plan(_day("2020-01-01", "Kyllingekarry", CURRY))
    own = _plan(_day("2026-12-20", "Pasta med pesto", [], type=TEXT_TYPE))
    saved = _plan(_day("2026-12-20", "Mormors karry", CURRY, recipe_id="r1"))
    skipped = _plan(skipped=["2026-12-21"])
    skipped["skipped_days"] = {"2026-12-21": {"day": _day("2026-12-21", "Karry", CURRY)}}
    return {
        "leftovers": (week, week["days"][1], []),
        "leftovers of another plan": (across, across["days"][0], [last_week]),
        "leftovers of the week": (of_week, of_week["days"][1], []),
        "freezer dish": (freezer, freezer["days"][0], []),
        "guests": (guests, guests["days"][0], []),
        "past": (past, past["days"][0], []),
        "own words": (own, own["days"][0], []),
        "saved recipe": (saved, saved["days"][0], []),
        "skipped, kept aside": (skipped, skipped["skipped_days"]["2026-12-21"]["day"], []),
    }


@pytest.mark.parametrize("kind", list(_kinds()))
def test_every_kind_of_dinner_is_judged_by_what_it_is_made_of(kind: str) -> None:
    plan, day, others = _kinds()[kind]
    safety.mark_plan(plan, NUTS, others=others)
    assert day.get("unsafe"), (kind, day)


def test_leftovers_of_a_free_dinner_are_free() -> None:
    plan = _plan(_day("2026-10-12", "Kyllingekarry", CURRY[:1]), _rest("2026-10-13", "2026-10-12"))
    safety.mark_plan(plan, NUTS)
    assert not any(day.get("unsafe") for day in plan["days"])


def test_leftovers_keep_the_yes_given_to_their_dinner() -> None:
    """The family said yes to the curry: its rest needs no second yes."""
    plan = _plan(copy.deepcopy(COOKED), _rest("2026-10-13", "2026-10-12"))
    safety.mark_plan(plan, NUTS)
    safety.keep_day(plan, plan["days"][0], ["nøddeallergi"])
    safety.mark_plan(plan, NUTS)
    assert not any(day.get("unsafe") for day in plan["days"])


# ------------------------------------------------------------------ every word of a line


@pytest.mark.parametrize(
    "item",
    [
        {"name": "olie", "amount": "2 spsk", "note": "gerne sesamolie"},
        {"name": "olie", "amount": "2 spsk sesamolie"},
        {"name": "drys", "amount": "1 spsk", "note": "fx sesamfrø; ristede"},
        {"name": "olie", "amount": "2 spsk", "product": {"id": 7, "name": "SESAMOLIE RISTET"}},
    ],
)
def test_every_word_of_a_recipe_line_is_read_on_the_plan_and_the_recipe(
    item: dict[str, Any],
) -> None:
    settings = {"allergies": ["sesame"], "avoid": []}
    plan = _plan(_day("2026-12-20", "Wok", [item]))
    shopping = {"id": "l", "name": item["name"], "for": [["2026-12-20", 0]]}
    if product := item.get("product"):
        plan["shopping"] = [shopping | {"product": product}]
    safety.mark_plan(plan, settings)
    assert plan["days"][0].get("unsafe"), plan["days"][0]
    assert safety.recipe_conflicts({"name": "Wok", "ingredients": [item]}, settings)


@pytest.mark.parametrize(
    "item",
    [
        {"name": "olie", "amount": "2 spsk", "note": "neutral"},
        {"name": "salt", "amount": "1 knsp", "note": "efter smag"},
        {"name": "kokosmælk", "amount": "1 dåse"},
    ],
)
def test_words_without_the_food_are_no_alarm(item: dict[str, Any]) -> None:
    plan = _plan(_day("2026-12-20", "Wok", [item]))
    safety.mark_plan(plan, {"allergies": ["sesame", "milk"], "avoid": []})
    assert not plan["days"][0].get("unsafe"), plan["days"][0]


# ------------------------------------------------------------------ a free-from word


@pytest.mark.parametrize(
    ("free", "step", "told"),
    [
        ("vegansk flødeost", "Drys med revet ost", True),
        ("kokosfløde", "Top med fløde", True),
        ("kokosmælk", "Mos kartoflerne med mælk", True),
        ("havremælk", "Tilsæt en sjat mælk", True),
        ("plantebaseret smør", "Steg i smør", False),  # its own whole word: it is that
        ("havrefløde", "Server med cremefraiche", True),
        ("vegansk flødeost", "Rør flødeosten i", False),
        ("kokosfløde", "Vend kokosfløden i", False),
        ("kokosmælk", "Hæld kokosmælken i", False),
        ("havremælk", "Varm havremælken", False),
    ],
)
def test_a_free_from_ingredient_covers_its_own_whole_word_only(
    free: str, step: str, told: bool
) -> None:
    plan = _plan(_day("2026-12-20", "Pasta med laks", [{"name": "laks"}, {"name": free}]))
    plan["days"][0]["steps"] = [{"text": step}]
    safety.mark_plan(plan, {"allergies": ["milk"], "avoid": []})
    assert bool(plan["days"][0].get("unsafe")) == told, plan["days"][0].get("unsafe")


@pytest.mark.parametrize(
    ("free", "step", "told"),
    [
        ("glutenfri rasp", "Vend i rasp", False),
        ("glutenfri rasp", "Vend i raspen", False),
        ("majsmel", "Vend i rasp", True),
        ("majsrasp", "Drys med hvederasp", True),
    ],
)
def test_a_free_from_gluten_word_is_read_the_same(free: str, step: str, told: bool) -> None:
    day = _day("2026-12-20", "Fiskefilet", [{"name": "rødspætte"}, {"name": free}])
    day["steps"] = [{"text": step}]
    words = safety.dish_free_words(day, {"allergies": ["gluten"], "avoid": []})
    assert bool(words) == told, words


# ------------------------------------------------------------------ a choice from before

SPREAD = {"id": "spread", "name": "Nøddepålæg", "amount": 1, "unit": "pk", "search": "nutella",
          "category": "Tilføjet", "added": True, "must_have": False, "product_id": 4711,
          "product": {"id": 4711, "name": "NUTELLA 400 G"}, "packages": 1, "cost": 32.0}  # fmt: skip


def test_a_choice_carries_what_the_family_knew_into_every_copy() -> None:
    """Fortryd, a day taken back, a plan copied to another shop, a dish moved or swapped
    back: each brings back a copy of the line from before. The copy says what was known."""
    line = dict(SPREAD)
    safety.mark_line(line, {"allergies": [], "avoid": []})
    assert line["knew"] == []
    for _route in ("undo", "restore day", "copy plan", "move back", "swap back"):
        copied = copy.deepcopy(line)
        safety.mark_line(copied, NUTS)
        assert copied.get("unsafe"), copied


def test_a_yes_to_the_copy_is_kept_and_an_allergy_taken_off_is_forgotten() -> None:
    line = dict(SPREAD)
    safety.mark_line(line, {"allergies": [], "avoid": []})
    settings = dict(NUTS)
    safety.mark_line(line, settings)
    said = safety.heard(line, settings)
    assert said == ["nuts"]
    safety.approve(line, {})
    safety.mark_line(line, settings)
    assert not line.get("unsafe")
    safety.mark_line(line, {"allergies": [], "avoid": []})  # taken off ...
    safety.mark_line(line, settings)  # ... and ticked again: asked again
    line.pop("unsafe_ok", None)
    safety.mark_line(line, settings)
    assert line.get("unsafe")


def test_a_choice_made_knowing_the_allergy_is_only_told() -> None:
    line = dict(SPREAD)
    safety.mark_line(line, NUTS)
    assert not line.get("unsafe") and line.get("has")


async def test_a_plan_copied_to_another_shop_keeps_its_holds(
    hass: HomeAssistant, init_integration: MockConfigEntry, second_entry: MockConfigEntry
) -> None:
    from custom_components.middagsro.store_selection import async_switch  # noqa: PLC0415

    from .conftest import make_plan  # noqa: PLC0415

    bilka = second_entry.runtime_data.store
    plan = make_plan("c", start="2026-10-18")
    plan["shopping"].append(dict(SPREAD))
    bilka.plans.insert(0, plan)
    await bilka.async_save()
    await bilka.async_set_settings({**bilka.settings, **NUTS})
    await async_switch(hass, second_entry, init_integration, "copy", False, "c")
    rema = init_integration.runtime_data.store
    line = next(i for i in rema.get_plan("c")["shopping"] if i.get("id") == "spread")
    assert line.get("unsafe"), line


# ------------------------------------------------------------------ one family, every shop


async def test_the_family_is_every_shops(
    hass: HomeAssistant, init_integration: MockConfigEntry, second_entry: MockConfigEntry
) -> None:
    rema, bilka = init_integration.runtime_data.store, second_entry.runtime_data.store
    await bilka.async_set_settings(
        {**bilka.settings, "allergies": ["sesame"], "allergies_other": "kiwi"}
    )
    assert rema.settings["allergies"] == ["sesame"] and rema.settings["allergies_other"] == "kiwi"
    await rema.async_set_settings({**rema.settings, **NUTS, "monthly_budget": 4000})
    assert bilka.settings["allergies"] == ["nuts"]
    assert bilka.settings["monthly_budget"] != 4000  # the shop's own stays its own


async def test_a_shop_set_up_later_takes_the_chosen_shops_family(
    hass: HomeAssistant, init_integration: MockConfigEntry, mock_client: Any
) -> None:
    from unittest.mock import patch  # noqa: PLC0415

    from custom_components.middagsro.const import DOMAIN  # noqa: PLC0415

    rema = init_integration.runtime_data.store
    await rema.async_set_settings({**rema.settings, **NUTS})
    entry = MockConfigEntry(domain=DOMAIN, title="Bilka", unique_id="b2", data={"store": BILKA_ID})
    entry.add_to_hass(hass)
    with patch("custom_components.middagsro.BilkaStoreClient", return_value=mock_client):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    assert "nuts" in safety.rules_of(entry.runtime_data.store.settings)


# ------------------------------------------------------------------ a day's yes


def test_a_days_yes_is_for_the_dish_as_written() -> None:
    plan = _plan(copy.deepcopy(COOKED))
    day = plan["days"][0]
    safety.mark_plan(plan, NUTS)
    safety.keep_day(plan, day, ["nøddeallergi"])
    safety.mark_plan(plan, NUTS)
    assert not day.get("unsafe")
    day["ingredients"][0]["amount"] = "900 g"  # the household follows: the same dish
    safety.mark_plan(plan, NUTS)
    assert not day.get("unsafe")
    day["ingredients"].append({"name": "peanutbutter", "amount": "2 spsk"})  # written again
    safety.mark_plan(plan, NUTS)
    assert day.get("unsafe")


def test_a_days_yes_does_not_go_to_another_recipe_of_the_same_name() -> None:
    plan = _plan(copy.deepcopy(COOKED))
    day = plan["days"][0]
    safety.keep_day(plan, day, ["nøddeallergi"])
    day.update(ingredients=[{"name": "kylling"}, {"name": "mandler"}], steps=[{"text": "Rist."}])
    safety.mark_plan(plan, NUTS)
    assert day.get("unsafe")


# ------------------------------------------------------------------ names and their kin


@pytest.mark.parametrize(
    ("rule", "name", "held"),
    [
        ("egg", "KOKOSTOPPE", True),
        ("egg", "KOKOSTOPPER M. CHOKOLADE", True),
        ("egg", "KOKOSMAKRONER", True),
        ("gluten", "SPINATTORTELLONI", True),
        ("gluten", "OSTETORTELLINI", True),
        ("gluten", "SVAMPECAPPELLETTI", True),
        ("fish", "SKREIFILET", True),
        ("fish", "SKREI LOINS", True),
        ("fish", "BROSMEFILET", True),
        ("fish", "HVILLINGFILET", True),
        ("fish", "RØDFISKFILET", True),
        ("gluten", "MAJSPASTA PENNE", False),
        ("gluten", "RISPASTA FUSILLI", False),
        ("gluten", "KIKÆRTEPASTA SPAGHETTI", False),
        ("gluten", "HVEDEPASTA PENNE", True),
        ("gluten", "PENNE RIGATE", True),
        ("shellfish", "REJEFRI ASIATISK SUPPE", False),
        ("shellfish", "SKALDYRSFRI FISKESUPPE", False),
        ("shellfish", "REJEFRI SUPPE MED KRABBE", True),
        ("fish", "FISKEFRI SUSHI-RIS", False),
        ("gluten", "POMFRITTER PANEREDE", True),
        ("mustard", "SENNEPSKÅL BABYLEAF", True),
    ],
)
def test_names_and_their_kin(rule: str, name: str, held: bool) -> None:
    line = {"name": name.lower(), "product": {"id": 1, "name": name}}
    safety.mark_line(line, {"allergies": [rule], "avoid": []})
    assert bool(line.get("unsafe")) == held, line


def test_a_word_that_only_ends_in_fri_is_no_claim() -> None:
    assert allergens.judge("pomfritter med paneret skorpe", "gluten")[0] == allergens.HAS
