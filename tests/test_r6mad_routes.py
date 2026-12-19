"""r6mad (fixed by fix-r6mad): routes where a dinner that breaks an allergy reaches the family's plan with no
mark on it (harm 1). Each proof has a guard that passes and shows the same food is told on
the ordinary route."""

from __future__ import annotations

import copy
from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.middagsro import planedit as pe, recipes as rc, safety
from custom_components.middagsro.recipe_lines import read_line
import homeassistant.components.ai_task as ai_task_component  # noqa: F401 - patched below
from homeassistant.core import HomeAssistant

from .conftest import make_plan
from .test_planedit import FakeAI
from .test_store_selection import second_entry

__all__ = ["second_entry"]

NUTS = {"allergies": ["nuts"]}
SESAME = {"allergies": ["sesame"]}
MILK = {"allergies": ["milk"], "avoid": []}


def _freezer_plan() -> dict[str, Any]:
    """A freezer plan made on Sunday 11/10 (freezer.async_generate dates its dishes from the
    day it is made: 11/10 ... 15/10), not cooked or bought yet."""
    plan = make_plan("frys", start="2026-10-11")
    plan.update(kind="freezer", title="Fryserplan · 11/10/2026", shopping=[])
    satay = {
        "dish": "Kyllingegryde med karry",
        "type": "normal",
        "ingredients": [{"name": "kyllingelår", "amount": "800 g"},
                        {"name": "kokosmælk", "amount": "4 dl"}],
        "steps": [{"text": "Rør cashewsmør i gryden og lad den simre.", "minutes": 20}],
        "tip": "Server med friskkogte ris.",
    }  # fmt: skip
    while len(plan["days"]) < 5:
        more = copy.deepcopy(plan["days"][-1])
        more["date"] = f"2026-10-{11 + len(plan['days'])}"
        plan["days"].append(more)
    for day in plan["days"]:
        day.update(copy.deepcopy(satay), uses_leftovers_from=None, makes_leftovers=False)
    plan["end_date"] = plan["days"][-1]["date"]
    return plan


def _leftover_plan() -> dict[str, Any]:
    """Monday 12/10 a cashew curry made for two days; Tuesday 13/10 its leftovers; Wednesday
    14/10 (today, conftest.NOW) the rest of it (mealplan._async_recipe: no ingredients, one
    step "Varm resten af ... op")."""
    plan = make_plan("p", start="2026-10-12")
    monday, tuesday, wednesday = plan["days"]
    monday.update(
        dish="Kyllingekarry", makes_leftovers=True, type="normal",
        ingredients=[{"name": "kyllingebryst", "amount": "600 g"},
                     {"name": "cashewnødder", "amount": "100 g"}, {"name": "ris", "amount": "4 dl"}],
        steps=[{"text": "Steg kyllingen og vend nødderne i.", "minutes": 15}],
    )  # fmt: skip
    for day in (tuesday, wednesday):
        day.update(
            dish="Rester af kyllingekarry", type="rester",
            uses_leftovers_from=monday["date"], makes_leftovers=False, ingredients=[],
            steps=[{"text": "Varm resten af Kyllingekarry op, og server den.", "minutes": 10}],
        )  # fmt: skip
    return plan


@pytest.fixture
def storage_contents() -> dict[str, Any]:
    """A plan in the past/today, and a freezer plan dated from the day it was made."""
    return {"plans": [_leftover_plan()], "freezer_plans": [_freezer_plan()], "held": True}


# ------------------------------------------------------------------ freezer plans


async def test_a_freezer_dish_loses_its_mark_the_day_after_its_made_up_date(
    hass: HomeAssistant, init_integration: MockConfigEntry
) -> None:
    """Nut allergy ticked on Wednesday 14/10. The freezer plan of Sunday has five cashew
    dishes, not cooked or bought yet; the panel shows them by name, not by date. Only the
    dishes dated 14/10 and later get "Har nødder i"; the ones dated 11/10-13/10 show nothing.

    Cause: freezer.async_generate gives each dish a date (today + n, freezer.py:216-220), and
    safety._mark_days skips and *clears* every day before today (safety.py:1002-1005), as for
    a week plan's dinners that were eaten. A freezer plan's dates mean nothing: it is cooked
    on one day, whenever, and eaten for weeks. Fix: in _mark_days, never skip a day of a
    plan with kind == "freezer" (or skip by ``cooked`` instead of by date)."""
    store = init_integration.runtime_data.store
    await store.async_set_settings({**store.settings, **NUTS})
    plan = store.freezer_plans[0]
    marked = {day["date"]: bool(day.get("unsafe")) for day in plan["days"]}
    assert marked["2026-10-15"], marked  # guard: a dish dated later is told
    assert all(marked.values()), marked


# ------------------------------------------------------------------ leftovers


async def test_leftovers_of_a_past_dish_are_not_told_after_the_allergy(
    hass: HomeAssistant, init_integration: MockConfigEntry
) -> None:
    """The child reacted on Monday; on Wednesday a nut allergy is ticked. Tonight's dinner
    is the rest of Monday's cashew curry ("Rester af kyllingekarry"): no mark on it, and
    Monday's own mark is gone (it is past). Nothing on the screen says tonight has nuts.

    Cause: a leftovers day has no ingredients (mealplan._async_recipe l.1392-1409) and
    _mark_days reads only the day itself (safety.py:1008-1031). Fix: judge a leftovers day
    (``uses_leftovers_from``) by its source day's ingredients, steps and tip as well."""
    store = init_integration.runtime_data.store
    await store.async_set_settings({**store.settings, **NUTS})
    wednesday = next(d for d in store.plans[0]["days"] if d["date"] == "2026-10-14")
    assert wednesday["uses_leftovers_from"] == "2026-10-12"
    assert wednesday.get("unsafe"), wednesday.get("unsafe")


async def test_guard_the_same_curry_cooked_tonight_is_told(
    hass: HomeAssistant, init_integration: MockConfigEntry
) -> None:
    """Guard (passes): the curry itself, dated today, is marked."""
    store = init_integration.runtime_data.store
    monday = store.plans[0]["days"][0]
    monday["date"] = "2026-10-14"
    await store.async_set_settings({**store.settings, **NUTS})
    assert monday.get("unsafe")


# ------------------------------------------------------------------ an imported recipe's notes

SITE = ["400 g kyllingebryst", "2 spsk olie (gerne sesamolie)", "1 peberfrugt", "4 dl ris"]


async def test_a_recipe_from_a_site_put_on_a_day_hides_what_its_notes_say(
    hass: HomeAssistant, init_integration: MockConfigEntry, mock_client: MagicMock, ai_task: str
) -> None:
    """Sesame allergy. The family imported a wok recipe from a recipe site; one line says
    "2 spsk olie (gerne sesamolie)". recipe_lines.read_line keeps "olie" as the name and
    "gerne sesamolie" as the note. They put the recipe on Thursday (Opskrifter -> "Sæt på
    madplanen": recipes/plan -> planedit.async_swap_dish). The recipe screen says it doesn't
    suit them (safety.recipe_conflicts reads notes), but the plan's day has no mark.

    Cause: safety._mark_days judges a day's ingredients by name (look(), l.1013-1020) and
    never reads ``note``, which recipes.recipe_to_day keeps on the day (recipes.py:527).
    Fix: read the note in _mark_days as recipe_conflicts does (tell it, at least as "may")."""
    planner = init_integration.runtime_data.planner
    store = planner.store
    await store.async_set_settings({**store.settings, **SESAME})
    lines = [item for text in SITE for item in read_line(text)]
    assert {"name": "olie", "amount": "2 spsk", "note": "gerne sesamolie"} in lines
    recipe = rc.clean_recipe(
        {"name": "Hurtig wok med kylling", "ingredients": lines,
         "steps": ["Steg kyllingen i olien.", "Server med risen."], "rating": "like"}
    ) | {"id": "wok"}  # fmt: skip
    store.recipes.insert(0, recipe)
    assert safety.recipe_conflicts(recipe, store.settings)  # the recipe screen tells it
    plan = make_plan("q", start="2026-10-14")
    store.plans.insert(0, plan)
    option = {"dish": recipe["name"], "type": "normal", "active_minutes": 15,
              "total_minutes": 20, "recipe_id": "wok"}  # fmt: skip
    with patch(
        "homeassistant.components.ai_task.async_generate_data",
        new=FakeAI(items={"add": [], "uses": []}),
    ):
        plan = await pe.async_swap_dish(planner, "q", "2026-10-15", option)
    day = next(d for d in plan["days"] if d["date"] == "2026-10-15")
    assert day["recipe_id"] == "wok"
    assert any(i.get("note") == "gerne sesamolie" for i in day["ingredients"])
    told = [
        i for mark in (*(day.get("unsafe") or []), *(day.get("may") or [])) for i in mark["items"]
    ]
    assert any("olie" in item for item in told), {k: day.get(k) for k in ("unsafe", "may")}


# ------------------------------------------------------------------ a free-from ingredient


def _day(ings: list[str], steps: list[str]) -> dict[str, Any]:
    plan = {
        "shopping": [],
        "days": [{"date": "2026-12-20", "dish": "Pasta med laks", "tip": "",
                  "steps": [{"text": t} for t in steps],
                  "ingredients": [{"name": n} for n in ings]}],
    }  # fmt: skip
    safety.mark_plan(plan, MILK, today="2026-12-01")
    return plan["days"][0]


@pytest.mark.parametrize(
    ("free", "steps"),
    [
        ("vegansk flødeost", ["Rør flødeosten i saucen", "Drys med revet ost og server"]),
        ("kokosfløde", ["Vend kokosfløden i", "Server med en skefuld fløde på toppen"]),
        ("kokosmælk", ["Kog laksen i kokosmælk", "Mos kartoflerne med mælk og salt"]),
    ],
)
def test_a_free_from_ingredient_hides_the_real_food_in_the_steps(
    free: str, steps: list[str]
) -> None:
    """Milk allergy. The dish has a milk-free ingredient ("vegansk flødeost", "kokosfløde",
    "kokosmælk") and its steps also use the real food ("Drys med revet ost", "en skefuld
    fløde", "mos ... med mælk"). The day is not marked.

    Cause: safety._covers / _named_by (l.658-681): a step word is "this ingredient" when any
    ingredient's word *ends with* it, and a free-from version covers it - so a bare "ost",
    "fløde" or "mælk" is taken for the vegan cream cheese, the coconut cream, the coconut
    milk. Fix: a free-from ingredient covers only a step word that is its own whole word
    ("flødeosten", "kokosfløden"); a bare head word stays told."""
    assert _day(["pasta", "laks", free], steps).get("unsafe")


def test_guard_without_the_free_from_ingredient_the_step_is_told() -> None:
    """Guard (passes): the same steps without it mark the day."""
    assert _day(["pasta", "laks"], ["Drys med revet ost og server"]).get("unsafe")


# ------------------------------------------------------------------ Fortryd after an allergy

SPREAD = {"id": "spread", "name": "Nøddepålæg", "amount": 1, "unit": "pk", "search": "nutella",
          "category": "Tilføjet", "added": True, "must_have": False, "product_id": 4711,
          "product": {"id": 4711, "name": "NUTELLA 400 G"}, "packages": 1, "cost": 32.0}  # fmt: skip


async def test_fortryd_brings_back_a_product_chosen_before_the_allergy_without_its_hold(
    hass: HomeAssistant, init_integration: MockConfigEntry
) -> None:
    """The family put NUTELLA on the plan's list themselves, then took it off ("Fjern",
    which can be undone). A nut allergy is ticked. Then "Fortryd": the jar is back on the
    list, only told ("har nødder i"), and goes with the next send.

    The same jar left on the list through the allergy waits for a yes (note_new_rules
    stamps it). Cause: undo._lines_back (undo.py:166-173) restores the line as it was before
    the command, from before the allergy, so without ``new_rules``; safety.stamp_lines ran
    on the plans as they were then. Fix: on undo, stamp restored ``added`` lines with the
    allergies that are not in the settings of the picture (or keep the settings' allergy
    keys in the Change and call stamp_lines with the difference)."""
    from custom_components.middagsro import undo  # noqa: PLC0415

    planner = init_integration.runtime_data.planner
    store = planner.store
    plan = make_plan("u", start="2026-10-18")
    plan["shopping"].append(dict(SPREAD))
    store.plans.insert(0, plan)
    await store.async_save()
    async with undo.undoable(planner, "u"):
        await pe.async_remove_line(planner, "u", "spread")
    token = planner.last_change.token  # type: ignore[union-attr]
    await store.async_set_settings({**store.settings, **NUTS})
    plan, _ = await undo.async_undo(planner, "u", token)
    line = next(item for item in plan["shopping"] if item.get("id") == "spread")
    assert line.get("unsafe"), {k: line.get(k) for k in ("unsafe", "has", "new_rules")}


async def test_guard_the_jar_left_on_the_list_waits_for_a_yes(
    hass: HomeAssistant, init_integration: MockConfigEntry
) -> None:
    """Guard (passes): not taken off, the jar waits for a yes after the allergy."""
    store = init_integration.runtime_data.store
    plan = make_plan("u", start="2026-10-18")
    plan["shopping"].append(dict(SPREAD))
    store.plans.insert(0, plan)
    await store.async_save()
    await store.async_set_settings({**store.settings, **NUTS})
    line = next(item for item in store.plans[0]["shopping"] if item.get("id") == "spread")
    assert line.get("unsafe")


# ------------------------------------------------------------------ the shop left behind


async def test_the_shop_left_behind_keeps_planning_and_sending_without_the_allergy(
    hass: HomeAssistant, init_integration: MockConfigEntry, second_entry: MockConfigEntry
) -> None:
    """The family used Bilka with automatic plans and sends, then moved to REMA (the
    switch copies their allergies to REMA). Later a nut allergy is ticked - in REMA's
    settings, the only ones the panel shows. Bilka's Middagsro still has no allergy and still
    makes and sends a plan when the new avis comes out (async_check_auto_generate runs for
    every entry): nothing in it is held or told.

    Cause: allergies are copied between shops only on a switch (store_selection.py:186-189);
    MealPlanner.async_check_auto_generate (mealplan.py:2698) does not look at which shop is
    chosen. Fix: copy the family keys (_FAMILY) to every entry when settings are saved, or
    let only the chosen entry plan and send on its own."""
    from datetime import timedelta  # noqa: PLC0415
    from types import SimpleNamespace  # noqa: PLC0415

    from custom_components.middagsro.store_selection import async_switch  # noqa: PLC0415
    from homeassistant.util import dt as dt_util  # noqa: PLC0415

    rema, bilka = init_integration, second_entry
    left = bilka.runtime_data.store
    await left.async_set_settings({**left.settings, "auto_generate": True, "auto_send": True})
    await async_switch(hass, bilka, rema, "new", False, None)  # Bilka -> REMA
    store = rema.runtime_data.store
    await store.async_set_settings({**store.settings, **NUTS})
    now = dt_util.now()
    avis = SimpleNamespace(valid_from=now - timedelta(days=1), valid_to=now + timedelta(days=20))
    planner = bilka.runtime_data.planner
    with patch.object(planner, "async_start_generation") as start:
        planner.async_check_auto_generate(avis)  # type: ignore[arg-type]
    made = start.called
    assert not made or "nuts" in safety.rules_of(left.settings), (
        made,
        start.call_args,
        left.settings["allergies"],
    )
