"""Which ingredients each step uses, for the recipe table."""

from __future__ import annotations

from custom_components.middagsro import steplinks as sl


def test_index_map_follows_dropped_ingredients() -> None:
    """Ingredients that are dropped while cleaning shift the ones after them."""
    assert sl.index_map([True, False, True, True]) == [0, None, 1, 2]
    assert sl.index_map([]) == []


def test_clean_uses() -> None:
    """Only whole numbers that point at a kept ingredient, once each, in order."""
    index = [0, None, 1, 2]
    assert sl.clean_uses([3, 0, 0, 1, "2", 2.5, -1, 9, True], index) == [0, 2]
    assert sl.clean_uses("0,1", index) == []
    assert sl.clean_uses(None, index) == []


def test_clean_short() -> None:
    """A short label: one line, at most 80 characters."""
    assert sl.clean_short("  bland\n godt ") == "bland godt"
    assert sl.clean_short("x" * 100) == "x" * 80
    assert sl.clean_short(None) == ""
    assert sl.clean_short(5) == ""


def test_link_fields() -> None:
    """The extra fields are only added when there is something in them."""
    index = [0, 1]
    assert sl.link_fields({"uses": [1], "short": "steg"}, index) == {"uses": [1], "short": "steg"}
    assert sl.link_fields({"uses": [], "short": ""}, index) == {}
    assert sl.link_fields({"uses": [7]}, index) == {}
    assert sl.link_fields({"short": "bag 200 °C"}, index) == {"short": "bag 200 °C"}
    assert sl.link_fields("Kog.", index) == {}


def test_every_recipe_prompt_asks_for_links() -> None:
    """The AI is asked for uses and short wherever it writes a recipe."""
    from custom_components.middagsro import freezer, mealplan as mp, recipes as rc  # noqa: PLC0415
    from custom_components.middagsro.storage import clean_settings  # noqa: PLC0415

    from .conftest import make_plan  # noqa: PLC0415

    plan = make_plan(start="2026-10-12")
    prompts = [
        mp.build_recipe_prompt(settings=clean_settings({}), day=plan["days"][0], plan=plan),
        rc.build_extract_prompt("tekst"),
        rc.build_scan_prompt(1),
        freezer.build_prompt(clean_settings({}), 4, ""),
    ]
    for prompt in prompts:
        assert sl.PROMPT_RULE in prompt
        assert '"uses": [' in prompt
        assert '"short": "' in prompt


def test_recipe_structure_takes_links() -> None:
    """The AI's structured answer may carry uses and short."""
    from custom_components.middagsro import structures  # noqa: PLC0415

    lib = structures.schema_library()
    recipe = structures.recipe_structure(lib)
    step = {"text": "Hak.", "minutes": 2, "uses": [0], "short": "hak"}
    assert recipe({"ingredients": [{"name": "løg", "amount": "1"}], "steps": [step]})
