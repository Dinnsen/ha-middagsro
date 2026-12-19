"""r5mad S1/S2: routes where a choice from before an allergy, or the free-from word, is lost."""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock

from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.middagsro import safety
from custom_components.middagsro.store_selection import async_switch
from homeassistant.core import HomeAssistant

from .test_store_selection import second_entry

__all__ = ["second_entry"]

BAR = "Havregryn 40%, honning, <b>hasselnødder</b> 12%, glukosesirup, salt."
MUST = {"name": "Müslibarer", "product_id": 7, "amount": 1}


def _bar() -> dict[str, Any]:
    return {"id": "bar", "name": "Müslibarer", "must_have": True, "product_id": 7,
            "product": {"id": 7, "name": "MÜSLIBAR HONNING"}, "packages": 1}  # fmt: skip


async def test_switching_shop_brings_the_allergy_but_not_its_hold(
    hass: HomeAssistant, init_integration: MockConfigEntry, second_entry: MockConfigEntry
) -> None:
    """The family has REMA and Bilka. Bilka's must-have (a müsli bar, hazelnuts in its
    text) was chosen months ago. A nut allergy is ticked in REMA's Middagsro; then they
    switch to Bilka. store_selection.async_switch copies the allergy into Bilka's settings
    (l.186-189, ``store.settings = {...}``) without safety.note_new_rules: the bar is
    "chosen" with no ``new_rules``, so it is only told - and sent every week. Fix: call
    note_new_rules(store.settings, new, store.plans) before assigning."""
    source, target = init_integration, second_entry
    target.runtime_data.store.settings["must_haves"] = [dict(MUST)]
    store = source.runtime_data.store
    await store.async_set_settings({**store.settings, "allergies": ["nuts"]})
    await async_switch(hass, source, target, "new", False, None)
    settings = target.runtime_data.store.settings
    assert settings["allergies"] == ["nuts"]
    line = _bar()
    safety.mark_line(line, settings, {}, {"7": BAR}, safety.shop_of(target.runtime_data.planner))
    assert line.get("unsafe"), {k: line.get(k) for k in ("unsafe", "has")}


async def test_guard_the_same_allergy_ticked_in_bilka_itself_holds_the_bar(
    hass: HomeAssistant, init_integration: MockConfigEntry, second_entry: MockConfigEntry
) -> None:
    """Guard (passes): ticked in Bilka's own settings, the old bar waits for a yes."""
    store = second_entry.runtime_data.store
    store.settings["must_haves"] = [dict(MUST)]
    await store.async_set_settings({**store.settings, "allergies": ["nuts"]})
    line = _bar()
    safety.mark_line(line, store.settings, {}, {"7": BAR})
    assert line.get("unsafe")


GLUTEN = {"allergies": ["gluten"], "avoid": []}


async def test_til_in_a_name_drops_glutenfri_and_tells_nothing(
    hass: HomeAssistant, init_integration: MockConfigEntry, mock_client: MagicMock
) -> None:
    """Gluten allergy. The panel's list/add (and add_items, quick add, a must-have by name)
    with "Pasta til madpakken": REMA's app gets plain "Pasta til madpakken" - no
    "(glutenfri)", no note. "Pasta" alone becomes "Pasta (glutenfri)". Cause:
    safety.free_words l.437 (" til " in an added/must-have name -> no word: meant for
    "Kage til Anna"). Fix: drop that exception, or keep it only for "til <a person>"."""
    planner = init_integration.runtime_data.planner
    await planner.store.async_set_settings({**planner.store.settings, **GLUTEN})
    written = {}
    for name in ("Pasta", "Pasta til madpakken", "Rugbrød til madpakker", "Mel til bagning"):
        item = {"name": name, "amount": 1}
        note = await safety.async_clear_items(planner, [item])
        written[name] = (item["name"], note)
    assert all("glutenfri" in sent for sent, _note in written.values()), written


def test_a_must_have_by_name_with_til_is_sent_without_the_word() -> None:
    """The same for a must-have "Rugbrød til madpakker" on every plan: list_entry ->
    sent_name -> free_name, with no ``free`` marked."""
    from custom_components.middagsro.mealplan import list_entry  # noqa: PLC0415

    line = {"id": "m", "name": "Rugbrød til madpakker", "must_have": True, "packages": 1}
    safety.mark_line(line, GLUTEN)
    assert "glutenfri" in list_entry(line)["name"], (line, list_entry(line))
