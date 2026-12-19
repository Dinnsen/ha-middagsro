"""Tests for the stored settings, favourites and plans."""

from __future__ import annotations

from datetime import date
from typing import Any
from unittest.mock import patch

import pytest

from custom_components.middagsro.storage import (
    DEFAULT_SETTINGS,
    MAX_PLANS,
    RemaPlanStore,
    StoreLostError,
    clean_settings,
    plan_period,
)
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError

from .conftest import make_plan


def test_clean_settings_defaults() -> None:
    """Empty input gives the defaults."""
    assert clean_settings({}) == DEFAULT_SETTINGS


def test_clean_holidays() -> None:
    """Known days with their switch, days before and after and own date; birthdays with a name."""
    settings = clean_settings(
        {
            "holidays": {
                "jul": {"on": 0, "before": 99, "after": "x", "date": "2020-12-24"},
                "aarsdag": {"date": "2015-08-22", "on": True},
                "bryllup": {"date": "02-30"},
                "ukendt": {"on": False},
                "paaske": "slået fra",
                "nytaar": {"date": "12-31"},
            },
            "holiday_people": [
                {"name": " Emma ", "date": "03-12"},
                {"name": "Uden dato", "date": ""},
                {"name": "", "date": "2010-05-01"},
                {"name": "Far", "date": "1980-13-01"},
                "ikke en person",
            ],
        }
    )
    assert settings["holidays"] == {
        "jul": {"on": False, "before": 40, "after": 0},
        "aarsdag": {"on": True, "date": "2015-08-22"},
    }
    assert settings["holiday_people"] == [{"name": "Emma", "date": "03-12"}]
    assert clean_settings({"holidays": "x", "holiday_people": None})["holidays"] == {}


def test_clean_settings_limits_and_types() -> None:
    """Values are kept in range and wrong values fall back."""
    settings = clean_settings(
        {
            "start_weekday": 9,
            "days": "0",
            "budget": "abc",
            "organic": "sometimes",
            "organic_max_extra_pct": -5,
            "avoid": ["pork", "chocolate"],
            "allergies": ["nuts", "glitter"],
            "pantry": None,
            "wishes": "x" * 3000,
            "ai_task_entity": "",
            "auto_generate": 1,
            "egg_min": "golden",
            "milk_organic": "yes",
            "household": [
                {"role": "child", "age": 300, "sex": "female"},
                {"role": "pet", "age": "x", "sex": "?"},
                "not a member",
            ],
            "must_haves": [
                {"name": " Kaffe ", "product_id": "123", "amount": 200},
                {"name": " "},
                "x",
            ],
            "disliked_dishes": ["  Fiskefrikadeller ", "", None, "y" * 400] + ["a"] * 60,
            "fixed_days": [{"weekday": 3, "text": "Rugbrødsdag"}, {"weekday": 1, "text": " "}],
            "unknown_key": True,
        }
    )
    assert settings["start_weekday"] == 6
    assert settings["days"] == 1
    assert settings["budget"] == 500
    assert settings["organic"] == "prefer"
    assert settings["organic_max_extra_pct"] == 0
    assert settings["avoid"] == ["pork"]
    assert settings["allergies"] == ["nuts"]
    assert settings["pantry"] == ""
    assert len(settings["wishes"]) == 2000
    assert settings["ai_task_entity"] is None
    assert settings["auto_generate"] is True
    assert settings["egg_min"] == "caged"
    assert settings["milk_organic"] is True
    assert settings["household"] == [
        {"role": "child", "age": 120, "sex": "female"},
        {"role": "adult", "age": 30, "sex": "other"},
    ]
    assert settings["must_haves"] == [
        {"name": "Kaffe", "product_id": 123, "amount": 99, "group": "", "mode": "packs",
         "use": 0.0, "unit": "stk"}
    ]  # fmt: skip
    assert settings["disliked_dishes"][0] == "Fiskefrikadeller"
    assert len(settings["disliked_dishes"][1]) == 300
    assert len(settings["disliked_dishes"]) == 50
    assert settings["fixed_days"] == [{"weekday": 3, "kind": "rye", "text": "Rugbrødsdag"}]
    assert "unknown_key" not in settings


async def test_store_round_trip(hass: HomeAssistant, hass_storage: dict[str, Any]) -> None:
    """Settings, favourites and plans survive a restart."""
    store = RemaPlanStore(hass, "entry")
    await store.async_load()
    assert store.latest_plan is None
    await store.async_set_settings({"budget": 700})
    fav = await store.async_save_favorite({"text": "Lasagne", "frequency": "weekly"})
    await store.async_add_plan(make_plan())

    again = RemaPlanStore(hass, "entry")
    await again.async_load()
    assert again.settings["budget"] == 700
    assert again.favorites[0]["id"] == fav["id"]
    assert again.latest_plan is not None
    assert again.latest_plan["id"] == "plan-1"


async def test_favorites(hass: HomeAssistant, hass_storage: dict[str, Any]) -> None:
    """Favourites are due by their frequency."""
    store = RemaPlanStore(hass, "entry")
    weekly = await store.async_save_favorite({"text": "Tacos", "frequency": "weekly"})
    monthly = await store.async_save_favorite({"text": "Lasagne", "frequency": "monthly"})
    offer = await store.async_save_favorite({"text": "Laks", "frequency": "on_offer"})
    unknown = await store.async_save_favorite({"text": "Suppe", "frequency": "daily"})
    assert unknown["frequency"] == "inspiration"
    with pytest.raises(ServiceValidationError):
        await store.async_save_favorite({"text": "  "})

    next(r for r in store.recipes if r["name"] == "Lasagne")["last_used"] = "2026-10-01"
    due, optional = store.favorites_due(date(2026, 10, 18))
    assert [f["id"] for f in due] == [weekly["id"]]
    assert {f["id"] for f in optional} == {monthly["id"], offer["id"], unknown["id"]}

    due, _ = store.favorites_due(date(2026, 11, 1))
    assert monthly["id"] in [f["id"] for f in due]

    changed = await store.async_save_favorite({"id": weekly["id"], "text": "Fisketacos"})
    assert changed["text"] == "Fisketacos"
    await store.async_delete_favorite(weekly["id"])
    assert weekly["id"] not in [f["id"] for f in store.favorites]


async def test_plans(hass: HomeAssistant, hass_storage: dict[str, Any]) -> None:
    """Plans: newest first, at most MAX_PLANS, sent and deleted."""
    store = RemaPlanStore(hass, "entry")
    fav = await store.async_save_favorite({"text": "Spaghetti", "frequency": "weekly"})
    plan = make_plan("p0", start="2026-10-04")
    plan["days"][0]["favorite_id"] = fav["id"]
    await store.async_add_plan(plan)
    assert store.favorites[0]["last_used"] == "2026-10-04"

    for week in range(MAX_PLANS + 2):
        await store.async_add_plan(make_plan(f"p{week + 1}", start="2026-10-11"))
    assert len(store.plans) == MAX_PLANS
    assert store.latest_plan is not None
    assert store.latest_plan["id"] == f"p{MAX_PLANS + 2}"
    assert store.get_plan("p0") is None
    assert store.plan_for_start(date(2026, 10, 11)) is store.latest_plan
    assert store.plan_for_start(date(2026, 1, 1)) is None

    await store.async_mark_sent("p5")
    sent = store.get_plan("p5")
    assert sent is not None
    assert sent["status"] == "sent"
    assert sent["sent_at"]
    await store.async_mark_sent("missing")
    await store.async_delete_plan("p5")
    assert store.get_plan("p5") is None


async def test_recent_dishes(hass: HomeAssistant, hass_storage: dict[str, Any]) -> None:
    """Dishes from the weeks before a plan are not repeated."""
    store = RemaPlanStore(hass, "entry")
    await store.async_add_plan(make_plan("old", start="2026-09-01"))
    await store.async_add_plan(make_plan("last", start="2026-10-11"))
    recent = store.recent_dishes(date(2026, 10, 18), 3)
    # Newest first, no leftover days, each dish once; "old" is too long ago.
    assert recent == ["Kyllingewok med broccoli", "Spaghetti bolognese"]
    assert store.recent_dishes(date(2026, 10, 18), 0) == []
    # A plan whose list was sent is the one the family cooked, not a newer draft.
    draft = make_plan("draft", start="2026-10-11")
    draft["days"][0]["dish"] = "Pizza"
    await store.async_add_plan(draft)
    assert store.recent_dishes(date(2026, 10, 18), 3)[1] == "Pizza"
    await store.async_mark_sent("last")
    assert store.recent_dishes(date(2026, 10, 18), 3)[1] == "Spaghetti bolognese"
    # A favourite the family had lately is no inspiration; a due one is.
    store.favorites = [
        {"id": "a", "text": "Spaghetti bolognese", "frequency": "inspiration", "last_used": None},
        {"id": "b", "text": "Tacos", "frequency": "inspiration", "last_used": None},
        {"id": "c", "text": "Kyllingewok", "frequency": "weekly", "last_used": None},
    ]
    due, optional = store.favorites_due(date(2026, 10, 18), ["Spaghetti bolognese", "Wok"])
    assert [f["id"] for f in due] == ["c"]
    assert [f["id"] for f in optional] == ["b"]


async def test_note_and_plan_covering(hass: HomeAssistant, hass_storage: dict[str, Any]) -> None:
    """The wishes for the next plan are saved; the plan with a day's dinner is found."""
    store = RemaPlanStore(hass, "entry")
    note = await store.async_set_note("  Pizza fredag  " + "x" * 2000)
    assert note.startswith("Pizza fredag")
    assert len(note) == 1000
    other = RemaPlanStore(hass, "entry")
    await other.async_load()
    assert other.note == store.note
    assert await store.async_set_note("") == ""

    await store.async_add_plan(make_plan("week42", start="2026-10-15"))  # 15-17 Oct
    await store.async_add_plan(make_plan("week43", start="2026-10-18"))
    covering = store.plan_covering(date(2026, 10, 17))
    assert covering is not None
    assert covering["id"] == "week42"
    covering = store.plan_covering(date(2026, 10, 18))
    assert covering is not None
    assert covering["id"] == "week43"
    assert store.plan_covering(date(2026, 10, 1)) is None
    # Tonight skipped: the plan still counts, so the rest of its days are shown.
    week42 = store.get_plan("week42")
    assert week42 is not None
    week42["days"] = [d for d in week42["days"] if d["date"] != "2026-10-16"]
    covering = store.plan_covering(date(2026, 10, 16))
    assert covering is not None
    assert covering["id"] == "week42"


async def test_timeline(hass: HomeAssistant, hass_storage: dict[str, Any]) -> None:
    """This week and the coming days as one plan: the newest plan covering a date decides."""
    store = RemaPlanStore(hass, "entry")
    assert store.timeline(date(2026, 10, 19), 6) == []
    await store.async_add_plan(make_plan("old", start="2026-10-18"))  # 18-20 Oct
    newer = make_plan("new", start="2026-10-19")  # 19-21 Oct, no dinner the 20th
    newer["days"] = [d for d in newer["days"] if d["date"] != "2026-10-20"]
    await store.async_add_plan(newer)
    timeline = store.timeline(date(2026, 10, 19), 6)  # a monday; the week starts sunday
    assert [(e["date"], e["plan_id"], e["skipped"]) for e in timeline] == [
        ("2026-10-18", "old", False),
        ("2026-10-19", "new", False),
        ("2026-10-20", "new", True),
        ("2026-10-21", "new", False),
    ]
    assert {e["week"] for e in timeline} == {43}
    plan, day = store.dinner(date(2026, 10, 20))
    assert plan is not None and plan["id"] == "new"
    assert day is None
    assert store.dinner(date(2026, 10, 30)) == (None, None)
    # A plan into next week: its days there are in the next week.
    await store.async_add_plan(make_plan("next", start="2026-10-24"))  # 24-26 Oct
    weeks = {e["date"]: e["week"] for e in store.timeline(date(2026, 10, 19), 6)}
    assert (weeks["2026-10-24"], weeks["2026-10-25"]) == (43, 44)
    # Everything has ended.
    assert store.timeline(date(2026, 11, 2), 6) == []

    # Days skipped before a plan's first dinner are its own: no dinner there.
    late = make_plan("late", start="2026-10-21")  # 21-23 Oct
    late["skipped"] = ["2026-10-18", "2026-10-19", "2026-10-20"]
    await store.async_add_plan(late)
    assert plan_period(late) == ("2026-10-18", "2026-10-23")
    first = store.timeline(date(2026, 10, 19), 6)[:3]
    assert [(e["plan_id"], e["skipped"]) for e in first] == [("late", True)] * 3


# ------------------------------------------------------------------ a store that is broken


def _stored(hass_storage: dict[str, Any], **data: Any) -> None:
    key = "middagsro.e.mealplans"
    hass_storage[key] = {"version": 1, "minor_version": 1, "key": key, "data": data}


async def test_broken_records_leave_one_by_one(
    hass: HomeAssistant, hass_storage: dict[str, Any]
) -> None:
    """A null plan, a day without a date, a line that is text: the rest is kept, and so is a
    copy of what could not be used."""
    good, odd = make_plan("good"), make_plan("odd")
    odd["days"] = [odd["days"][0], None, {"dish": "Tacos"}, {**odd["days"][1], "steps": "kog"}]
    odd["shopping"] = [odd["shopping"][0], None, "løg", {"name": None}]
    lasagne = {"id": "r1", "name": "Lasagne", "ingredients": None, "rating": "like"}
    _stored(
        hass_storage,
        settings={"allergies": ["nuts"], "days": 5, "household": 7, "budget": "mange"},
        plans=[None, good, odd, {**make_plan("bad"), "end_date": "snart"}, {"id": "x"}, 4],
        freezer_plans={"a": 1},
        choices=["x"],
        holds={"1": {"g": 400, "stk": float("inf")}, "2": 5},
        approved="ja",
        watch=3,
        recipes=[lasagne, {"id": "r2"}, "Tacos", {"id": "r3", "name": "X", "ingredients": [None]}],
        making={"start": "2026-10-18"},
        answers=[None, {"plan_id": "good"}],
    )
    store = RemaPlanStore(hass, "e")
    await store.async_load()
    assert store.settings["allergies"] == ["nuts"] and store.settings["days"] == 5
    assert store.settings["household"] == DEFAULT_SETTINGS["household"]
    assert [p["id"] for p in store.plans] == ["good", "odd"]
    assert (len(store.plans[1]["days"]), len(store.plans[1]["shopping"])) == (1, 1)
    assert [r["name"] for r in store.recipes] == ["Lasagne"]
    assert store.making == {"start": "2026-10-18"} and len(store.answers) == 1
    assert (store.choices, store.approved, store.watch) == ({}, {}, [])
    assert store.holds == {"1": {"g": 400.0}}
    kept = hass_storage["middagsro.e.broken"]["data"]["records"]
    assert {"setting": "household", "value": 7} in kept
    assert len(kept) >= 10
    await store.async_save()  # ... and it can be written again


@pytest.mark.parametrize("raw", [{"allergies": 1}, {"avoid": "svin"}, ["x"]])
async def test_never_guess_that_there_are_no_allergies(
    hass: HomeAssistant, hass_storage: dict[str, Any], raw: Any
) -> None:
    _stored(hass_storage, settings=raw)
    with pytest.raises(StoreLostError):
        await RemaPlanStore(hass, "e").async_load()


async def test_a_store_that_is_gone_is_not_a_new_family(
    hass: HomeAssistant, hass_storage: dict[str, Any]
) -> None:
    """Home Assistant sets a broken file aside and hands over nothing: it stops, instead of
    planning for a family without allergies."""
    store = RemaPlanStore(hass, "e")
    await store.async_load()  # a new family: nothing there, and nothing wrong
    await store.async_save()
    await RemaPlanStore(hass, "e").async_load()
    del hass_storage["middagsro.e.mealplans"]
    with pytest.raises(StoreLostError):
        await RemaPlanStore(hass, "e").async_load()


async def test_set_aside_at_the_first_start_after_the_update(
    hass: HomeAssistant, hass_storage: dict[str, Any], tmp_path: Any
) -> None:
    """No ".known" note yet (it came with 3.2), but Home Assistant set the old file aside as
    unreadable: not a new family either."""
    store = RemaPlanStore(hass, "e")
    path = tmp_path / "middagsro.e.mealplans"
    (tmp_path / "middagsro.e.mealplans.corrupt.2026-12-19T03:00:00").write_text("{")
    with patch.object(type(store._store), "path", str(path)), pytest.raises(StoreLostError):
        await store.async_load()
    await RemaPlanStore(hass, "e").async_load()  # nothing set aside: a new family


async def test_setup_stops_and_says_why(
    hass: HomeAssistant, hass_storage: dict[str, Any], config_entry: Any, mock_client: Any,
    mock_panel: Any,
) -> None:  # fmt: skip
    key = f"middagsro.{config_entry.entry_id}.known"
    hass_storage[key] = {"version": 1, "minor_version": 1, "key": key, "data": {"since": "x"}}
    config_entry.add_to_hass(hass)
    assert not await hass.config_entries.async_setup(config_entry.entry_id)
    assert config_entry.state is ConfigEntryState.SETUP_ERROR
    assert config_entry.error_reason_translation_key == "store_lost"
