"""Attack allergi1: the other ways a dinner or an item gets there, end to end.

About a minute, so only with ``ALLERGY_FLOWS=1`` (run before a release).
"""

import copy
import os
import random
from unittest.mock import patch

import pytest

from custom_components.middagsro import freezer as fr, planedit, safety
from custom_components.middagsro.planedit import async_review_line
from custom_components.middagsro.safety import product_key
from homeassistant.util import dt as dt_util

from . import zz_allergi1_world as w
from .conftest import make_plan
from .sim.ais import SimAI
from .sim.test_plans import BASE
from .sim.world import SHOPS

pytestmark = pytest.mark.skipif(
    not os.environ.get("ALLERGY_FLOWS"), reason="slow: ALLERGY_FLOWS=1 runs it"
)
ADULTS = [{"role": "adult", "age": 40}] * 2


@pytest.fixture
def storage_contents():
    return {"settings": BASE}


async def _family(planner, client, shop="rema", **settings):
    s = w.MyShop(**{k: getattr(SHOPS[shop](), k) for k in ("name", "dealer_id", "prices", "shift")})
    w.wire(planner, client, s)
    planner.store.plans, planner.store.choices, planner.store.approved, planner.store.recipes = (
        [],
        {},
        {},
        [],
    )
    await planner.store.async_set_settings(
        {
            **BASE,
            "household": ADULTS,
            "leftover_days": 0,
            "recipe_sites": ["valdemarsro"],
            "recipe_sites_in_plan": True,
            "uncertain_items": "send",
            "max_vegetarian": 7,
            **settings,
        }
    )
    return s


def sent_ids(client):
    return [c.kwargs for c in client.async_add_to_list.call_args_list]


@pytest.mark.parametrize(
    ("text", "own"),
    [
        ("Elvira tåler ikke rejer", "rejer"),
        ("allergisk over for kylling", "kylling"),
        ("rejer", "rejer"),
        ("kyling", "kylling"),
        ("rejer (kun den lille)", "rejer"),
        ("svampe", "champignon"),
        ("rød peber og gulerødder", "gulerod|gulerødder"),
        ("kylling & torsk", "kylling|torsk"),
    ],
)
async def test_own_words_in_a_plan(init_integration, mock_client, ai_task, freezer, text, own):
    planner = init_integration.runtime_data.planner
    shop = await _family(planner, mock_client, allergies_other=text)
    hits = []
    for n in range(2):
        plan = await w.week(
            planner, mock_client, freezer, shop, None, "good", n, "own" + text, w.DINNERS + w.SIMS
        )
        hits += w.judge(plan, [], own=[own])["dinner"]
        told = [c["requirement"] for c in plan["checklist"] if not c["ok"]]
        plan["sent_at"] = plan["created"]
    assert not hits, (hits, told)


@pytest.mark.parametrize(
    "family",
    [
        {"allergies": ["milk"]},
        {"allergies": ["gluten"]},
        {"avoid": ["animal_products"]},
        {"avoid": ["pork"]},
        {"allergies": ["nuts", "egg"]},
        {"allergies": ["celery"]},
    ],
)
async def test_swap(init_integration, mock_client, ai_task, freezer, family):
    """Every suggestion for every day of a week, in turn."""
    planner = init_integration.runtime_data.planner
    shop = await _family(planner, mock_client, **family)
    rules = [r for k in family.values() for r in k]
    plan = await w.week(planner, mock_client, freezer, shop, None, "good", 0, "swap", w.DINNERS)
    bad, count = [], 0

    async def sites(*_a, **_k):
        return copy.deepcopy(w.DINNERS)

    async def page(url, *_):
        return copy.deepcopy(next(r for r in w.DINNERS if r["url"] == url))

    with (
        patch("homeassistant.components.ai_task.async_generate_data", new=SimAI("good", "x")),
        patch.object(planner.sites, "async_candidates", new=sites),
        patch.object(planner.sites, "async_recipe", new=page),
        patch.object(planner, "_get_catalogs", new=lambda: tuple(shop.catalogs)),
    ):
        for day in [d["date"] for d in plan["days"]][:4]:
            for _ in range(3):
                try:
                    got = await planedit.async_swap_options(planner, plan["id"], day)
                except Exception:
                    break
                for o in got["options"]:
                    count += 1
                    recipe = next(
                        (r for r in [*w.DINNERS, *planner.store.recipes] if r["name"] == o["dish"]),
                        None,
                    )
                    for i in (recipe or {}).get("ingredients", []):
                        for r in rules:
                            if r != "gluten" and w.name_breaks(i["name"], r):
                                bad.append(f"{r}: {i['name']} i {o['dish']}")
            await planedit.async_swap_dish(planner, plan["id"], day, got["options"][0])
    out = w.judge(planner.store.get_plan(plan["id"]), rules)
    print("SWAP", family, count, len(bad), sorted(set(bad)), out)
    assert not bad and not out["product"], (count, len(bad), sorted(set(bad)), out["product"])


@pytest.mark.parametrize(
    "family",
    [
        {"allergies": ["milk"]},
        {"allergies": ["gluten"]},
        {"avoid": ["animal_products"]},
        {"avoid": ["pork"]},
    ],
)
async def test_freezer_plan(init_integration, mock_client, ai_task, freezer, family):
    planner = init_integration.runtime_data.planner

    shop = await _family(planner, mock_client, **family)
    shop.draw(dt_util.now().date(), random.Random("f"))
    rules = [r for k in family.values() for r in k]

    async def sites(*_a, **_k):
        return copy.deepcopy(w.DINNERS + w.SIMS)

    async def page(url, *_):
        return copy.deepcopy(next(r for r in w.DINNERS + w.SIMS if r["url"] == url))

    bad, dishes = [], []
    with (
        patch("homeassistant.components.ai_task.async_generate_data", new=SimAI("good", "x")),
        patch.object(planner.sites, "async_candidates", new=sites),
        patch.object(planner.sites, "async_recipe", new=page),
        patch.object(planner, "_get_catalogs", new=lambda: tuple(shop.catalogs)),
    ):
        for n in range(6):
            freezer.move_to(f"2026-10-{15 + n} 10:00:00")
            shop.draw(dt_util.now().date(), random.Random(str(n)))
            planner._avis = None
            plan = await fr.async_generate(planner, 5, "")
            dishes += [d["dish"] for d in plan["days"]]
            out = w.judge(plan, rules)
            bad += out["product"] + out["name"] + out["dinner"]
    assert not bad, (sorted(set(dishes)), sorted(set(bad)))


async def test_allergy_added_then_updated_and_sent_at_night(
    init_integration, mock_client, ai_task, freezer
):
    """A week without rules; then "ingen mælk" on the other phone; update; the automatic send at 02:00."""
    planner = init_integration.runtime_data.planner
    shop = await _family(planner, mock_client)
    plan = await w.week(planner, mock_client, freezer, shop, None, "good", 0, "upd", w.SIMS)
    await planner.store.async_set_settings(
        {**planner.store.settings, "allergies": ["fish"], "avoid": ["pork"]}
    )
    for day in plan["days"]:
        day.pop("new_dish", None)
    mock_client.async_add_to_list.reset_mock()
    await planner.async_send(plan["id"], "all", strict=False)
    bad = [
        s
        for s in sent_ids(mock_client)
        if s.get("product_id")
        and any(
            w.product_breaks({"id": s["product_id"], "name": ""}, r)
            for r in ("fish", "pork")
            if s["product_id"] in w.SHELF
        )
    ]
    assert not bad


async def test_product_changed_at_night_is_asked_again(init_integration, mock_client):
    """A yes for one product; at 02:00 the line gets another with the same allergen."""

    data = init_integration.runtime_data
    plan = make_plan("p", start="2026-10-18")
    line = plan["shopping"][2]
    line.update(id="l", name="Snack", product={"id": 5, "name": "MANDLER", "underline": ""})
    data.store.plans = [plan]
    await data.store.async_set_settings({**data.store.settings, "allergies": ["nuts"]})

    # Night 19/12: a yes carries the product and the reasons the family saw.
    await async_review_line(
        data.planner,
        "p",
        "l",
        "keep",
        shown={"for": product_key(line), "why": list(line["unsafe"])},
    )
    assert not line.get("unsafe")
    line["product"] = {"id": 6, "name": "HASSELNØDDER", "underline": ""}
    mock_client.async_add_to_list.reset_mock()
    await data.planner.async_send("p", strict=False)
    assert not any(
        c.kwargs.get("product_id") == 6 for c in mock_client.async_add_to_list.call_args_list
    )


async def test_same_number_other_contents(init_integration, mock_client):
    """A yes to lactose in product 5 is remembered for ever; the shop renames 5, now with nuts: asked."""

    line = {"name": "Yoghurt", "product": {"id": 5, "name": "YOGHURT"}}
    s = {"allergies": ["lactose", "nuts"]}
    ok = {}
    safety.mark_plan({"shopping": [line]}, s, ok)
    safety.approve(line, ok)
    line["product"]["name"] = "YOGHURT M. NØDDER"
    safety.mark_plan({"shopping": [line]}, s, ok)
    assert line["unsafe"] == ["nøddeallergi"]


async def test_lunch_ideas_know_the_allergy(init_integration, mock_client, ai_task, freezer):
    """The AI writes the packed lunch ideas as free text. Is it told of the allergy, and is its text looked at?"""

    planner = init_integration.runtime_data.planner
    shop = await _family(
        planner,
        mock_client,
        allergies=["peanuts", "gluten"],
        lunch_count=2,
        lunch_weekdays=["0", "1", "2", "3", "4"],
        lunch_ideas=True,
    )
    prompts = []
    old = SimAI.week

    def week(self, prompt):
        prompts.append(prompt)
        out = old(self, prompt)
        out["lunch_ideas"] = ["Rugbrød med peanutbutter og banan", "Pastasalat med jordnødder"]
        return out

    with patch.object(SimAI, "week", new=week):
        plan = await w.week(planner, mock_client, freezer, shop, None, "good", 0, "lunch", w.SIMS)
    assert prompts and "lunch_ideas" in prompts[0]
    print(
        "IDEAS",
        plan["lunch_ideas"],
        "PROMPT says allergy:",
        "allerg" in prompts[0].lower(),
        "jordnød" in prompts[0].lower(),
    )
    assert not any("peanut" in i.lower() or "jordnød" in i.lower() for i in plan["lunch_ideas"])


async def test_lunch_ideas_without_ai(init_integration, mock_client, ai_task, freezer):
    planner = init_integration.runtime_data.planner
    shop = await _family(
        planner,
        mock_client,
        allergies=["gluten"],
        lunch_count=2,
        lunch_weekdays=["0", "1", "2", "3", "4"],
        lunch_ideas=True,
    )
    plan = await w.week(planner, mock_client, freezer, shop, None, "silent", 0, "lunch", w.SIMS)
    assert not any(i.startswith("Rugbrød") for i in plan["lunch_ideas"]), plan["lunch_ideas"]
