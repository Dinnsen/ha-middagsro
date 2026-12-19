"""fix-r5mad: the r5mad findings fixed at their cause, each as a set of the shapes it has."""

from __future__ import annotations

import copy
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.middagsro import safety
from custom_components.middagsro.allergens import HAS, judge
from custom_components.middagsro.mealplan import list_entry
from custom_components.middagsro.planedit import async_approve_day, async_review_line
from custom_components.middagsro.store_selection import async_switch
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError

from .conftest import make_plan
from .test_store_selection import second_entry

__all__ = ["second_entry"]

DATE = "2026-12-20"
BAR = "Havregryn 40%, honning, <b>hasselnødder</b> 12%, glukosesirup, salt."
MUST = {"name": "Müslibarer", "product_id": 7, "amount": 1}


def _day(rule: str, dish: str, steps: list[str], ings: list[str], **more: Any) -> dict[str, Any]:
    settings = {"allergies": [rule], "avoid": [], **more}
    plan = {
        "shopping": [],
        "days": [{"date": DATE, "dish": dish, "tip": "", "steps": [{"text": t} for t in steps],
                  "ingredients": [{"name": n} for n in ings]}],
    }  # fmt: skip
    safety.mark_plan(plan, settings, today="2026-12-01")
    return plan["days"][0]


# ------------------------------------------------------------------ F1: one judge for a dish


@pytest.mark.parametrize(
    ("rule", "steps", "has"),
    [
        ("milk", ["Smør formen med lidt olie"], False),
        ("milk", ["Smør et fad. Bag i 20 min."], False),
        ("milk", ["Pensl, og smør pladen med olie"], False),
        ("milk", ["Kom salt og smør i gryden"], True),
        ("milk", ["Steg i en klat smør"], True),
        ("milk", ["Smør og parmesan røres i til sidst"], True),
        ("milk", ["Sæt retten på is i ti minutter"], False),
        ("milk", ["Server med is"], True),
        ("milk", ["Kom parmesan på til sidst"], True),  # "til sidst" hides nothing
        ("egg", ["Server med aioli til"], True),
        ("molluscs", ["Smag til med østerssauce"], True),
        ("peanuts", ["Server uden jordnødder"], False),
        ("fish", ["Rør en fiskesauce-fri dressing sammen"], False),
    ],
)
def test_words_of_doing_and_what_it_is_for(rule: str, steps: list[str], has: bool) -> None:
    assert bool(_day(rule, "Kylling", steps, ["kylling"]).get("unsafe")) == has


def test_the_recipe_screen_and_the_candidates_read_the_dish_as_the_plan_does() -> None:
    """recipe_conflicts (recipe screen, candidates, recipe sites) uses dish_conflicts."""
    settings = {"allergies": ["egg"], "avoid": []}
    recipe = {
        "name": "Laks",
        "ingredients": [{"name": "laks"}],
        "steps": [{"text": "Server med remoulade"}],
    }
    assert ("remoulade", "ægallergi") in safety.recipe_conflicts(recipe, settings)
    named = {"name": "Shakshuka", "ingredients": [{"name": "tomat"}]}
    assert safety.recipe_conflicts(named, settings)


def test_a_name_of_what_a_dish_is_usually_made_of_yields_to_ingredients_made_without() -> None:
    """ "Lasagne" with oat milk and vegan cheese was made for them; with neither, it waits."""
    made = ["lasagneplader", "havremælk", "vegansk revet ost", "hakket oksekød"]
    assert not _day("milk", "Lasagne", [], made).get("unsafe")
    assert _day("milk", "Lasagne", [], ["lasagneplader", "hakket oksekød"]).get("unsafe")
    # The food itself in the name always counts.
    assert _day("milk", "Pasta med smør", [], ["pasta", "havremælk"]).get("unsafe")


def test_own_words_in_the_steps() -> None:
    """The family's own words are read in the steps as in the names: "røde peber"."""
    day = _day(
        "", "Wok", ["Skær den røde peber i strimler"], ["kylling"], allergies_other="peberfrugt"
    )
    assert day.get("unsafe")
    day = _day("", "Wok", ["Server uden kokos"], ["kylling"], allergies_other="kokos")
    assert not day.get("unsafe")


# ------------------------------------------------------------------ F2: a free product


def _bought(ing: str, product: dict[str, Any], text: str, steps: list[str], rule: str) -> Any:
    plan = {
        "shopping": [{"id": "l1", "name": ing, "for": [[DATE, 0]], "product": product, "packages": 1}],
        "days": [{"date": DATE, "dish": "Pasta med kylling", "tip": "",
                  "steps": [{"text": t} for t in steps],
                  "ingredients": [{"name": ing}, {"name": "pasta"}, {"name": "kylling"}]}],
    }  # fmt: skip
    safety.mark_plan(
        plan, {"allergies": [rule], "avoid": []}, declared={str(product["id"]): text},
        today="2026-12-01",
    )  # fmt: skip
    return plan["days"][0].get("unsafe")


@pytest.mark.parametrize(
    ("steps", "has"),
    [
        (["Vend pastaen med fløden"], False),  # that is the oat cream
        (["Vend med fløde og server"], False),
        (["Vend med fløden", "Drys med parmesan"], True),
        (["Vend med fløden og smør"], True),
        (["Server med tzatziki"], True),
    ],
)
def test_a_free_product_frees_only_its_own_words(steps: list[str], has: bool) -> None:
    oat = {"id": 5, "name": "HAVREFLØDE 15%"}
    assert (
        bool(_bought("madlavningsfløde", oat, "Vand, havre 10%, rapsolie.", steps, "milk")) == has
    )


def test_a_free_version_by_its_name_covers_the_word_it_is_named_by() -> None:
    assert not _day("nuts", "Pasta med pesto", ["Vend med pesto"], ["pasta", "nøddefri pesto"]).get(
        "unsafe"
    )
    # Peanut butter is no butter: the butter in the steps is still told.
    assert _day("milk", "Kylling", ["Steg i smør"], ["kylling", "peanutsmør"]).get("unsafe")


def test_the_recipe_screen_frees_a_linked_free_product_only_for_its_own_words() -> None:
    settings = {"allergies": ["nuts"], "avoid": []}
    recipe = {
        "name": "Pasta med pesto",
        "ingredients": [
            {"name": "pesto", "product": {"id": 3, "name": "PESTO ROSSO"}},
            {"name": "pasta"},
        ],
        "steps": [{"text": "Vend med pestoen"}],
    }
    assert not safety.recipe_conflicts(recipe, settings, {"3": "Tomat, olie, basilikum, salt."})
    recipe["steps"].append({"text": "Drys med ristede hasselnødder"})
    assert safety.recipe_conflicts(recipe, settings, {"3": "Tomat, olie, basilikum, salt."})


# ------------------------------------------------------------------ suspicion: gluten in steps


def test_gluten_named_in_the_steps_only_is_told_on_the_day() -> None:
    day = _day("gluten", "Fisk i ovn", ["Vend fisken i pisket æg og rasp"], ["torsk", "æg"])
    assert not day.get("unsafe") and day["may"] == [{"what": "gluten", "items": ["rasp"]}]
    day = _day("gluten", "Fisk i ovn", ["Vend fisken i rasp"], ["torsk", "glutenfri rasp"])
    assert not day.get("may")
    day = _day("gluten", "Fisk i ovn", ["Vend fisken i rasp"], ["torsk", "rasp"])
    assert not day.get("may")  # the rasp on the list says "(glutenfri)"


# ------------------------------------------------------------------ F5: the free-from word

NAMES = [
    "Pasta", "Pasta til madpakken", "Rugbrød til madpakker", "Mel til bagning", "Kage til Anna",
    "Sauce til pasta", "Rugbrød/knækbrød", "Pasta, fuldkorn", "Pasta - 500 g", "2 pk pasta",
    "PASTA", "Pasta (fuldkorn)", "Brød eller boller", "Pasta+sauce", "Pasta & ris", "Pasta; ris",
    "Pasta: fusilli", "Rugbrød m. kerner", "Pasta til børnene, 1 kg", "Rugbrød  til  madpakker",
]  # fmt: skip


@pytest.mark.parametrize("name", NAMES)
@pytest.mark.parametrize("kind", [{"added": True}, {"must_have": True}, {}])
def test_the_free_from_word_survives_every_shape_of_name(name: str, kind: dict[str, Any]) -> None:
    line = {"id": "x", "name": name, "packages": 1, **kind}
    settings = {"allergies": ["gluten"], "avoid": []}
    safety.mark_line(line, settings)
    assert "glutenfri" in safety.sent_name(line, settings)
    assert "glutenfri" in list_entry(line)["name"]


def test_the_free_from_word_for_lactose_with_til() -> None:
    line = {"name": "Mælk til kaffen", "added": True}
    settings = {"allergies": ["lactose"], "avoid": []}
    safety.mark_line(line, settings)
    assert safety.sent_name(line, settings) == "Mælk til kaffen (laktosefri)"


# ------------------------------------------------------------------ F6: names


@pytest.mark.parametrize(
    ("rule", "name"),
    [
        ("gluten", "WEIZENMEHL TYPE 405"), ("gluten", "HARTWEIZENGRIEß"), ("gluten", "ROGGENBROT"),
        ("gluten", "MANNAGRØD"), ("gluten", "TABOULÉ"), ("milk", "FRISCHKÄSE"), ("milk", "SÜßRAHMBUTTER"),
        ("milk", "SAUERRAHM"), ("egg", "FREILANDEIER"), ("egg", "EIERLIKÖR"), ("egg", "LAUCHQUICHE"),
        ("nuts", "HASELNÜSSE"), ("nuts", "CASHEWKERNE"), ("peanuts", "ERDNÜSSE"),
        ("fish", "MATJESHERING"), ("fish", "RÄUCHERLACHS"), ("shellfish", "NORDSEEKRABBEN"),
        ("molluscs", "PULPO"), ("molluscs", "MIESMUSCHELN IN WEIßWEIN"), ("celery", "KNOLLENSELLERIE"),
        ("celery", "SUPPENGEMÜSE"), ("mustard", "SENFGURKEN"), ("soy", "KETJAP MANIS"),
        ("sesame", "SESAMÖL"), ("lupin", "LUPINENMEHL"), ("gluten", "RASPET"),
    ],
)  # fmt: skip
def test_kin_of_the_names_r5mad_found(rule: str, name: str) -> None:
    assert judge(name, rule, product=True)[0] == HAS


@pytest.mark.parametrize(
    ("rule", "name"),
    [
        ("nuts", "MUSKATNUSS GEMAHLEN"), ("nuts", "KOKOSNUSS RASPELN"), ("milk", "KOKOSMILCH"),
        ("milk", "HAFERMILCH"), ("milk", "SOJAJOGHURT"), ("milk", "ERDNUSSBUTTER"),
        ("milk", "BUTTERNUT KÜRBIS"), ("gluten", "BUCHWEIZENMEHL"), ("gluten", "REISMEHL"),
        ("gluten", "MANDELMEHL"), ("fish", "TINTENFISCHRINGE"), ("molluscs", "MUSCHELNUDELN"),
        ("shellfish", "MUSCHELNUDELN"), ("molluscs", "AUSTERNPILZE"), ("gluten", "RASPET KOKOS"),
        ("gluten", "KOKOS RASPET"), ("fish", "FISKEKRYDDERI"), ("shellfish", "REJEKRYDDERI"),
        ("molluscs", "MUSLINGEPASTA"), ("egg", "BREI"), ("milk", "MILCHSÄURE"),
        ("fish", "FISKESAUCE-FRI MARINADE"),
    ],
)  # fmt: skip
def test_look_alikes_of_the_new_names_stay_free(rule: str, name: str) -> None:
    assert judge(name, rule, product=True)[0] != HAS


# ------------------------------------------------------------------ F3: every route


@pytest.fixture
def storage_contents() -> dict[str, Any]:
    plan = make_plan("plan-1", start="2026-10-18")
    plan["shopping"].append(
        {"id": "bar", "name": "Müslibarer", "amount": 1, "unit": "pk", "search": "müslibarer",
         "category": "Morgenmad", "added": True, "product_id": 7,
         "product": {"id": 7, "name": "MÜSLIBAR HONNING"}, "packages": 1, "cost": 22.0}
    )  # fmt: skip
    # Stored by 3.2: nothing from before an allergy to stamp.
    return {"plans": [plan], "settings": {"must_haves": [dict(MUST)]}, "held": True}


def _bar(**more: Any) -> dict[str, Any]:
    return {"id": "b", "name": "Müslibarer", "must_have": True, "product_id": 7,
            "product": {"id": 7, "name": "MÜSLIBAR HONNING"}, "packages": 1, **more}  # fmt: skip


def _held(settings: dict[str, Any], shop: str = safety.REMA_SHOP) -> bool:
    line = _bar()
    safety.mark_line(line, settings, {}, {"7": BAR}, shop)
    return bool(line.get("unsafe"))


@pytest.mark.parametrize("route", ["page", "assigned", "switch_new", "switch_copy", "renamed"])
async def test_every_way_new_allergies_come_holds_what_was_chosen_before(
    hass: HomeAssistant,
    init_integration: MockConfigEntry,
    second_entry: MockConfigEntry,
    route: str,
) -> None:
    """The settings page, settings assigned by any code, a shop switch (new or with the plan
    copied), and a must-have renamed after the allergy came: the old bar waits for a yes."""
    source = init_integration.runtime_data.store
    target = second_entry.runtime_data.store
    target.settings["must_haves"] = [dict(MUST)]
    assert not _held(target.settings)
    allergic = {**source.settings, "allergies": ["nuts"]}
    if route == "page":
        await target.async_set_settings({**target.settings, "allergies": ["nuts"]})
    elif route == "assigned":
        target.settings = {**target.settings, "allergies": ["nuts"]}
    elif route == "renamed":
        await target.async_set_settings({**target.settings, "allergies": ["nuts"]})
        renamed = [{**target.settings["must_haves"][0], "name": "Müslibar m. nødder"}]
        await target.async_set_settings({**target.settings, "must_haves": renamed})
    else:
        await source.async_set_settings(allergic)
        action = "copy" if route == "switch_copy" else "new"
        await async_switch(
            hass,
            init_integration,
            second_entry,
            action,
            False,
            "plan-1" if action == "copy" else None,
        )
    assert target.settings["allergies"] == ["nuts"]
    assert _held(target.settings), target.settings["must_haves"]


async def test_a_shop_switch_brings_the_plans_hold_on_an_added_line(
    hass: HomeAssistant, init_integration: MockConfigEntry, second_entry: MockConfigEntry
) -> None:
    source = init_integration.runtime_data.store
    await source.async_set_settings({**source.settings, "allergies": ["nuts"]})
    line = next(x for x in source.get_plan("plan-1")["shopping"] if x["id"] == "bar")
    assert line["new_rules"] == ["nuts", "peanuts"]
    await async_switch(hass, init_integration, second_entry, "copy", False, "plan-1")
    copied = second_entry.runtime_data.store.get_plan("plan-1")
    assert next(x for x in copied["shopping"] if x["id"] == "bar")["new_rules"] == [
        "nuts",
        "peanuts",
    ]


async def test_a_switch_that_fails_leaves_the_target_as_it_was(
    hass: HomeAssistant, init_integration: MockConfigEntry, second_entry: MockConfigEntry
) -> None:
    source, target = init_integration.runtime_data.store, second_entry.runtime_data.store
    target.settings["must_haves"] = [dict(MUST)]
    await source.async_set_settings({**source.settings, "allergies": ["nuts"]})
    # The family's settings are every shop's at once (fix-r6mad): as it was is after that.
    before = copy.deepcopy(target.settings)
    with (
        patch.object(target, "async_save", AsyncMock(side_effect=OSError("disk"))),
        pytest.raises(OSError),
    ):
        await async_switch(hass, init_integration, second_entry, "new", False, None)
    assert target.settings == before


# ------------------------------------------------------------------ suspicion: heard


async def test_a_yes_clears_only_the_allergies_it_was_shown(
    init_integration: MockConfigEntry, mock_client: MagicMock
) -> None:
    """Nuts and milk came after the bar was chosen; it waits for nuts only. A yes to that
    leaves milk: a bar with milk next week still waits."""
    planner = init_integration.runtime_data.planner
    store = planner.store
    store.settings["must_haves"] = [dict(MUST)]
    mock_client.async_get_declarations.return_value = {7: BAR}
    await store.async_set_settings(
        {**store.settings, "allergies": ["nuts", "milk"], "peanuts_ok": True}
    )
    plan = store.get_plan("plan-1")
    plan["shopping"].append({**_bar(id="m"), "amount": 1, "unit": "pk", "cost": 22.0})
    await planner.async_read_plan(plan)
    await store.async_save()
    line = next(x for x in plan["shopping"] if x["id"] == "m")
    assert line["unsafe"] == ["nøddeallergi"]
    await async_review_line(
        planner, "plan-1", "m", "keep", shown={"for": "7", "why": ["nøddeallergi"]}
    )
    assert store.settings["must_haves"][0]["new_rules"] == ["milk"]
    milky = _bar(product={"id": 7, "name": "MÜSLIBAR"})
    safety.mark_line(milky, store.settings, {}, {"7": "Havre, <b>mælkepulver</b>, sukker."})
    assert milky.get("unsafe") == ["mælkeallergi"]


# ------------------------------------------------------------------ F7: every dish yes


@pytest.mark.parametrize("dish", [None, "Kyllingewok med broccoli"])
async def test_a_yes_to_a_new_dish_is_for_the_dish_shown(
    init_integration: MockConfigEntry, dish: str | None
) -> None:
    planner = init_integration.runtime_data.planner
    day = planner.store.get_plan("plan-1")["days"][2]
    day.update(dish="Rejer i hvidløg", new_dish=True)
    if dish is None:
        await async_approve_day(planner, "plan-1", day["date"])  # said nothing: kept nothing
    else:
        with pytest.raises(ServiceValidationError):
            await async_approve_day(planner, "plan-1", day["date"], dish)
    assert day.get("new_dish") and not day.get("recipe_id")
    await async_approve_day(planner, "plan-1", day["date"], "Rejer i hvidløg")
    assert not day.get("new_dish") and day["recipe_id"]


async def test_an_old_page_says_yes_to_a_new_dish_without_naming_it(
    hass: HomeAssistant, init_integration: MockConfigEntry, hass_ws_client: Any
) -> None:
    planner = init_integration.runtime_data.planner
    day = planner.store.get_plan("plan-1")["days"][2]
    day["new_dish"] = True
    client = await hass_ws_client(hass)
    await client.send_json(
        {"id": 1, "type": "middagsro/day/approve", "plan_id": "plan-1", "date": day["date"]}
    )
    msg = await client.receive_json()
    assert not msg["success"] and "Genindlæs" in msg["error"]["message"]
    assert day.get("new_dish")


# ------------------------------------------------------------------ F4: from before 3.2


@pytest.mark.parametrize(("held", "waits"), [(False, True), (True, False)])
async def test_choices_from_3_1_wait_once_and_3_2s_yes_stays(
    hass: HomeAssistant,
    hass_storage: dict[str, Any],
    init_integration: MockConfigEntry,
    held: bool,
    waits: bool,
) -> None:
    """A store 3.1 wrote has no "held": its must-haves and added lines wait once for each
    allergy; one 3.2 wrote keeps what the family said yes to."""
    store = init_integration.runtime_data.store
    data = hass_storage[store._store.key]["data"]
    data["settings"] = {**data["settings"], "allergies": ["nuts"], "must_haves": [dict(MUST)]}
    data["held"] = held
    await store.async_load()
    assert bool(store.settings["must_haves"][0].get("new_rules")) == waits
    line = next(x for x in store.get_plan("plan-1")["shopping"] if x["id"] == "bar")
    assert bool(line.get("new_rules")) == waits
    await store.async_save()
    assert hass_storage[store._store.key]["data"]["held"] is True


async def test_the_automatic_send_tells_what_it_sent_with_an_allergen(
    init_integration: MockConfigEntry, mock_client: MagicMock
) -> None:
    """The family said yes to their nut bar: the 06:00 send takes it and says so."""
    planner = init_integration.runtime_data.planner
    store = planner.store
    plan = store.get_plan("plan-1")
    mock_client.async_get_declarations.return_value = {7: BAR}
    await store.async_set_settings({**store.settings, "allergies": ["nuts"]})
    await planner.async_read_plan(plan)
    await store.async_save()
    line = next(x for x in plan["shopping"] if x["id"] == "bar")
    shown = {"for": "7", "why": list(line["unsafe"])}
    await async_review_line(planner, "plan-1", "bar", "keep", shown=shown)
    warned: list[tuple[str, str]] = []
    with patch.object(planner, "async_warn", AsyncMock(side_effect=lambda *a: warned.append(a))):
        await planner._async_send_due_now("plan-1", "all")
    assert line.get("sent")
    assert any("Müslibarer (nødder)" in text for _title, text in warned), warned
