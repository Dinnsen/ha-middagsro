"""A recipe from a site: found, planned, kept with its products, and not asked about again."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import replace
from datetime import date, timedelta
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker
from pytest_homeassistant_custom_component.typing import WebSocketGenerator

from custom_components.middagsro import kept_links as kl, recipes as rc, sites
from custom_components.middagsro.linking import links
from custom_components.middagsro.matching import needs_review
import homeassistant.components.ai_task as ai_task_component  # noqa: F401 - patched in the tests
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from .conftest import CATALOGUE, OFFERS, make_plan, make_product
from .site_pages import MADENSVERDEN, VALDEMARSRO, madensverden, valdemarsro
from .test_planedit import RECIPE

START = date(2026, 10, 25)
FILO = make_product(45001, "FILODEJ", 22.0, underline="250 GR.", department="Frost")
DEAR = make_product(
    30009, "KYLLINGEBRYSTFILET", 60.0, underline="500 GR. / DANSK", department="Kød"
)
CHICKEN = replace(OFFERS[0], id="o-9", heading="Kyllingebryst", price=35.0, quantity="600 g")
URL = f"{VALDEMARSRO}/kylling-i-fad-med-broccoli/"
PAGE = valdemarsro(
    "Kylling i fad med broccoli",
    ["600 g kyllingebryst, i tern", "1 broccoli, i små buketter", "1 dåse hakkede tomater",
     "2 spsk olivenolie", "4 plader filodej", "salt og peber"],
    ["Kom det hele i et fad.", "Bag det i 30 min."],
)  # fmt: skip


@pytest.fixture
def storage_contents() -> dict[str, Any]:
    """A plan from sunday 18/10."""
    return {"plans": [make_plan("p", start="2026-10-18")]}


@pytest.fixture
def shop(mock_client: MagicMock) -> dict[int, Any]:
    """The shop answers for products by id."""
    products = {p.id: p for p in [*CATALOGUE, FILO, DEAR]}

    async def get(ids: list[int], at: Any = None) -> list[Any]:
        return [products[i] for i in ids if i in products]

    mock_client.async_get_products = AsyncMock(side_effect=get)
    return products


@pytest.fixture
def web(aioclient_mock: AiohttpClientMocker) -> Iterator[AiohttpClientMocker]:
    """Two sites with a few pages."""
    pages = {
        VALDEMARSRO: {
            "kylling-i-fad-med-broccoli": PAGE,
            "kylling": "<h1>Alt om kylling</h1>",
            "kyllingesalat-til-madpakken": "<h1>Nej</h1>",
        },
        MADENSVERDEN: {
            "kylling-med-peanuts-i-fad": madensverden(
                "Kylling med peanuts",
                ["600 g kyllingebryst", "100 g peanuts (saltede)", "1 broccoli"],
                ["Steg det i 20 min."],
            ),
        },
    }
    for base, found in pages.items():
        aioclient_mock.get(
            f"{base}/robots.txt", text=f"User-agent: *\nSitemap: {base}/post-sitemap.xml"
        )
        locs = "".join(f"<url><loc>{base}/{slug}/</loc></url>" for slug in found)
        aioclient_mock.get(f"{base}/post-sitemap.xml", text=f"<urlset>{locs}</urlset>")
        for slug, page in found.items():
            aioclient_mock.get(f"{base}/{slug}/", text=page)

    async def public(hass: HomeAssistant, host: str) -> None:
        return None

    with patch.object(rc, "_check_public", new=public):
        yield aioclient_mock


def _read(web: AiohttpClientMocker) -> list[str]:
    """The pages that were read, without the sitemaps."""
    urls = [str(call[1]) for call in web.mock_calls]
    return [u.rstrip("/").rsplit("/", 1)[1] for u in urls if not u.endswith((".txt", ".xml"))]


@contextmanager
def _planned(planner: Any, dish: str) -> Iterator[None]:
    """The plan takes the sites' recipes as the plan track does, and the AI picks one."""

    async def ai(hass: HomeAssistant, **kwargs: Any) -> SimpleNamespace:
        if kwargs["task_name"] != "REMA 1000 madplan":
            return SimpleNamespace(data=RECIPE)
        rows = [line.split(" | ") for line in kwargs["instructions"].splitlines() if " | " in line]
        wanted = next(row[0] for row in rows if row[1] == dish)
        return SimpleNamespace(data={"days": [{"date": START.isoformat(), "id": wanted}]})

    planner._get_catalogs = lambda: (None, None)
    with (
        patch("homeassistant.components.ai_task.async_generate_data", new=ai),
        patch.object(planner, "_async_offers", AsyncMock(return_value=(None, [CHICKEN]))),
    ):
        yield


async def _settings(store: Any, **more: Any) -> None:
    await store.async_set_settings(
        {
            "days": 1, "recipe_sites": ["valdemarsro", "madensverden"], "recipe_sites_in_plan": True,
            "no_repeat_weeks": 0, "pantry": "salt, peber, olie", **more,
        }
    )  # fmt: skip


def _products(recipe: dict[str, Any]) -> dict[str, int | None]:
    return {i["name"]: (i.get("product") or {}).get("id") for i in recipe["ingredients"]}


async def test_the_whole_life(
    hass: HomeAssistant,
    init_integration: MockConfigEntry,
    hass_ws_client: WebSocketGenerator,
    ai_task: str,
    shop: dict[int, Any],
    web: AiohttpClientMocker,
) -> None:
    """Searched for, planned, saved; the family answers once; the next plan asks nothing."""
    planner = init_integration.runtime_data.planner
    store = planner.store
    await _settings(store)
    with _planned(planner, "Kylling i fad med broccoli"):
        plan = await planner.async_generate(START)

    # Saved in the collection with where it is from, and its sure products.
    (recipe,) = [r for r in store.recipes if r["source"] == "web"]
    assert plan["days"][0]["recipe_id"] == recipe["id"]
    assert (recipe["name"], recipe["site"], recipe["url"]) == (
        "Kylling i fad med broccoli", "Valdemarsro", URL,
    )  # fmt: skip
    assert _products(recipe) == {
        "kyllingebryst": 30002, "broccoli": 50002, "hakkede tomater": 60001, "olivenolie": None,
        "filodej": None, "salt": None, "peber": None,
    }  # fmt: skip
    assert recipe["ingredients"][0]["link"] == {
        "by": "auto", "at": dt_util.now().date().isoformat(), "shop": "REMA 1000",
    }  # fmt: skip
    status = links(recipe, store.settings["pantry"])
    assert [row["home"] for row in status["ingredients"]] == [False] * 3 + [True, False, True, True]
    # Only the filo pastry is asked about, on the list's normal check.
    asked = [line["name"] for line in plan["shopping"] if needs_review(line)]
    assert asked in (["Filodej"], [])
    open_line = next(line for line in plan["shopping"] if line["name"] == "Filodej")
    # The category page, the lunch and nothing twice: not read.
    assert sorted(_read(web)) == ["kylling-i-fad-med-broccoli", "kylling-med-peanuts-i-fad"]

    # The family answers in the panel; the recipe keeps it and says so.
    client = await hass_ws_client(hass)
    await client.send_json({"id": 1, "type": "middagsro/plan/line", "plan_id": plan["id"],
                            "line_id": open_line["id"], "product_id": FILO.id})  # fmt: skip
    result = (await client.receive_json())["result"]
    line = next(item for item in result["shopping"] if item["id"] == open_line["id"])
    assert [k["name"] for k in line["kept"]] == ["Kylling i fad med broccoli"]
    assert _products(recipe)["filodej"] == FILO.id
    assert links(recipe, store.settings["pantry"])["ready"]

    # Next time: it is one of the family's ready recipes, with the same products. Nothing
    # is asked, and no page is read.
    await store.async_delete_plan(plan["id"])
    before = len(web.mock_calls)
    with _planned(planner, recipe["name"]):
        again = await planner.async_generate(START)
    assert again["days"][0]["recipe_id"] == recipe["id"]
    bought = {li["name"]: li["product"]["id"] for li in again["shopping"]}
    assert bought == {"Kyllingebryst": 30002, "Broccoli": 50002, "Hakkede tomater": 60001,
                      "Filodej": FILO.id}  # fmt: skip
    assert [li["name"] for li in again["shopping"] if needs_review(li)] == []
    assert len(web.mock_calls) == before


async def test_allergies_are_checked_before_it_is_offered(
    hass: HomeAssistant,
    init_integration: MockConfigEntry,
    ai_task: str,
    shop: dict[int, Any],
    web: AiohttpClientMocker,
) -> None:
    """With a peanut allergy the peanut chicken is never offered; without, both are."""
    planner = init_integration.runtime_data.planner
    await _settings(planner.store)
    found = await sites.async_candidates(planner, START, avis=(None, [CHICKEN]))
    assert sorted(r["name"] for r in found) == ["Kylling i fad med broccoli", "Kylling med peanuts"]
    await _settings(planner.store, allergies=["peanuts"])
    found = await sites.async_candidates(planner, START, avis=(None, [CHICKEN]))
    assert [r["name"] for r in found] == ["Kylling i fad med broccoli"]
    # Switched off: nothing is read.
    await _settings(planner.store, recipe_sites_in_plan=False)
    assert await sites.async_candidates(planner, START, avis=(None, [CHICKEN])) == []


@pytest.mark.parametrize(
    ("settings", "ingredient", "step", "stopped"),
    [
        ({"allergies": ["milk"]}, "2 dl piskefløde (eller kokosmælk)", "Kog.", True),
        ({"allergies": ["milk"]}, "2 dl kokosmælk (eller piskefløde)", "Kog.", True),
        ({"allergies": ["milk"]}, "2 dl kokosmælk eller fløde", "Kog.", True),
        ({"allergies": ["milk"]}, "smør, eller kokosolie til stegning", "Kog.", True),
        ({"allergies": ["milk"]}, "2 dl kokosmælk", "Smør fadet med olie.", False),
        ({"allergies": ["nuts"]}, "50 g cashewnødder eller peanuts", "Kog.", True),
        ({"allergies": ["peanuts"]}, "50 g cashewnødder eller peanuts", "Kog.", True),
        ({"allergies": ["peanuts"]}, "1 løg", "Server med ristede peanuts.", True),
        ({"allergies": ["fish"]}, "1 spsk østerssauce, eller fiskesauce", "Kog.", True),
        ({"allergies": ["shellfish"]}, "200 g rejer (kan udelades)", "Kog.", True),
        ({"avoid": ["pork"]}, "8 skiver kalkunbacon (eller bacon)", "Kog.", True),
        ({"avoid": ["pork"]}, "500 g hakket svine- eller kalvekød", "Kog.", True),
        ({"avoid": ["beef"]}, "500 g hakket svine- eller kalvekød", "Kog.", True),
        ({"avoid": ["pork"]}, "8 skiver kalkunbacon", "Kog.", False),
        ({"allergies_other": "kiwi"}, "2 æbler (eller kiwi)", "Kog.", True),
        ({"avoid_other": "koriander"}, "1 bundt persille (eller koriander)", "Kog.", True),
    ],
)  # fmt: skip
def test_every_choice_is_checked(
    settings: dict[str, Any], ingredient: str, step: str, stopped: bool
) -> None:
    """Each side of "eller", each bracket and the steps; not only the thing that is bought."""
    found = rc.parse_recipe_page(valdemarsro("Ret", ["1 løg", ingredient], [step]))
    assert found is not None
    assert bool(kl.conflicts(found, settings)) is stopped


async def test_a_forbidden_product_is_not_linked(
    hass: HomeAssistant, init_integration: MockConfigEntry, shop: dict[int, Any]
) -> None:
    """The recipe is fine, the shop's product isn't: it is left open, not put on it."""
    planner = init_integration.runtime_data.planner
    await planner.store.async_set_settings({"allergies_other": "broccoli"})
    recipe = rc.clean_recipe({"name": "X", "ingredients": ["1 broccoli", "600 g kyllingebryst"]})
    result = await kl.async_link(planner, recipe)
    assert result == {"linked": 1, "open": ["broccoli"]}


def _tied(line: dict[str, Any], ingredients: list[dict[str, Any]], **recipe: Any) -> Any:
    """A store with one recipe on a plan's day, and the plan with a line for its first."""
    found = {"id": "r", "name": "R", "ingredients": ingredients, "steps": [], **recipe}
    store = SimpleNamespace(recipes=[found], settings={"pantry": ""}, shop="REMA 1000")
    day = {"date": "2026-10-25", "recipe_id": "r", "uses": [line["name"]],
           "ingredients": [dict(i) for i in ingredients]}  # fmt: skip
    return store, {"days": [day], "shopping": [line]}, found


def _line(**more: Any) -> dict[str, Any]:
    return {
        "name": "Broccoli", "confidence": "high", "for": [["2026-10-25", 0]], "reviewed": True,
        "product": {"id": 50001, "name": "BROCCOLI", "underline": "1 STK."}, **more,
    }  # fmt: skip


@pytest.mark.parametrize(
    "odd",
    [{"swapped_from": "X"}, {"buy_at": "bilka"}, {"avis_item": {"name": "x"}}, {"must_have": True},
     {"confidence": "medium"}, {"product": None}, {"added": True}, {"unsafe": ["mælkeallergi"]},
     {"for": [["2026-10-26", 0]]}, {"for": [["2026-10-25", 7]]}, {"for": ["rod"]}],
)  # fmt: skip
def test_not_kept_unasked(odd: dict[str, Any]) -> None:
    """An offer's stand-in, another shop's product, an unsure or unsafe one, the family's
    own items and a broken tie: not on the recipe."""
    store, plan, recipe = _tied(_line(**odd), [{"name": "broccoli", "amount": "1"}])
    assert kl.keep_used(store, plan)["linked"] == 0
    assert "product" not in recipe["ingredients"][0]


def test_the_family_answers() -> None:
    """Keep, choose and wrong are kept; "Har det" and an exact item are not; undo."""
    other = {"id": 50002, "name": "ØKO. BROCCOLI", "underline": "1 STK."}
    item = {"name": "broccoli", "amount": "1", "product": dict(other)}

    line = _line()
    store, plan, recipe = _tied(line, [dict(item)])
    assert kl.note_used(store, plan, line) == ["R"]
    first = recipe["ingredients"][0]
    assert (first["product"]["id"], first["link"]["by"]) == (50001, "family")
    assert kl.undo(store, line) == ["R"]
    assert recipe["ingredients"][0] == item
    assert kl.undo(store, line) == []  # once

    # The same product kept: the link is theirs from now on.
    line = _line(product=dict(other))
    store, plan, recipe = _tied(line, [dict(item)])
    assert kl.note_used(store, plan, line) == ["R"]
    assert recipe["ingredients"][0]["link"]["by"] == "family"
    assert kl.note_used(store, plan, line) == []  # nothing new

    # The wrong one: open again, and not linked by itself any more.
    line = _line(product=dict(other), skipped=True)
    store, plan, recipe = _tied(line, [dict(item)])
    assert kl.note_used(store, plan, line) == ["R"]
    first = recipe["ingredients"][0]
    assert "product" not in first
    assert first["link"]["wrong"] == [50002]
    assert not kl.is_sure(first, other, "high")
    assert kl.is_sure(first, _line()["product"], "high")
    # ... but another product than the recipe's was wrong: the recipe's stands.
    line = _line(skipped=True)
    store, plan, recipe = _tied(line, [dict(item)])
    assert kl.note_used(store, plan, line) == []
    assert recipe["ingredients"][0] == item

    for untouched, kwargs in (
        (_line(have=True, skipped=True), {}), (_line(reviewed=False), {}),
        (_line(swapped_from="X"), {}), (_line(buy_at="bilka"), {"chosen": True}),
        (_line(unsafe_ok={"why": ["x"]}), {}), (_line(product=None), {}),
    ):  # fmt: skip
        store, plan, recipe = _tied(untouched, [dict(item)])
        assert kl.note_used(store, plan, untouched, **kwargs) == []
        assert recipe["ingredients"][0] == item
    # Chosen by hand in place of an offer counts.
    line = _line(swapped_from="X")
    store, plan, recipe = _tied(line, [dict(item)])
    assert kl.note_used(store, plan, line, chosen=True) == ["R"]
    # "Altid præcis denne" is changed on the recipe, not by one week's plan.
    line = _line()
    store, plan, recipe = _tied(line, [{**item, "exact": True}])
    assert kl.note_used(store, plan, line, chosen=True) == []


def test_a_line_without_ties() -> None:
    """Plans from before lines knew what they are for: only exactly the same name."""
    line = _line(name="Løg")
    del line["for"]
    store, plan, _recipe = _tied(line, [{"name": "løg", "amount": "1"}, {"name": "rødløg"}])
    assert [i["name"] for _, i in kl._tied(store, plan, line)] == ["løg"]
    line["name"] = "Rød løg"
    assert kl._tied(store, plan, line) == []
    plan["days"][0]["uses"] = []
    line["name"] = "Løg"
    assert kl._tied(store, plan, line) == []  # the dish doesn't use it


async def test_unkeep(
    hass: HomeAssistant,
    init_integration: MockConfigEntry,
    hass_ws_client: WebSocketGenerator,
    shop: dict[int, Any],
) -> None:
    """Fortryd: the recipe is as before, the line keeps its product; one of REMA's
    recipes has the family's product too."""
    planner = init_integration.runtime_data.planner
    store = planner.store
    recipe = await rc.async_save_recipe(
        store, {"name": "Kødsovs", "source": "rema", "rema_slug": "kodsovs",
                "ingredients": [{"name": "Hakket oksekød", "amount": "500 g",
                                 "product": {"id": 1, "name": "X"}}]},
    )  # fmt: skip
    plan = store.get_plan("p")
    day, line = plan["days"][0], plan["shopping"][0]
    day.update(recipe_id=recipe["id"], uses=[line["name"]], ingredients=recipe["ingredients"])
    line.update(id="L", product={"id": 30001, "name": "HK. OKSEKØD 8-12%", "underline": "500 GR."})
    line["for"] = [[day["date"], 0]]
    client = await hass_ws_client(hass)

    async def ws(msg_id: int, **msg: Any) -> dict[str, Any]:
        await client.send_json({"id": msg_id, "plan_id": "p", "line_id": "L", **msg})
        answer: dict[str, Any] = await client.receive_json()
        return answer

    with patch.object(planner.rema_catalog, "async_save_links", AsyncMock()) as shared:
        msg = await ws(1, type="middagsro/plan/review", action="keep")
        assert msg["success"], msg
        assert recipe["ingredients"][0]["product"]["id"] == 30001
        assert shared.call_args.args[0] == "kodsovs"
        msg = await ws(2, type="middagsro/recipes/unkeep")
        assert msg["result"] == {"recipes": ["Kødsovs"]}
        assert recipe["ingredients"][0]["product"]["id"] == 1
        assert line["product"]["id"] == 30001
        assert (await ws(3, type="middagsro/recipes/unkeep"))["result"] == {"recipes": []}
        assert not (await ws(4, type="middagsro/recipes/unkeep", line_id="x"))["success"]
        await ws(5, type="middagsro/plan/review", action="have")
        assert recipe["ingredients"][0]["product"]["id"] == 1


def test_products_change() -> None:
    """Gone needs two looks three days apart; another size is taken over."""
    recipe = {
        "name": "R",
        "ingredients": [
            {"name": "filodej", "product": {"id": 45001, "name": "FILODEJ", "underline": "270 GR."}},
            {"name": "salt"},
            {"name": "broccoli", "exact": True, "link": {"by": "family", "at": "2026-09-01"},
             "product": {"id": 1, "name": "BROCCOLI", "underline": "1 STK."}},
        ],
    }  # fmt: skip
    day = date(2026, 10, 1)
    assert kl.check_links(recipe, [FILO], day) == []
    assert recipe["ingredients"][0]["product"]["underline"] == "250 GR."
    assert kl.check_links(recipe, [FILO], day + timedelta(days=1)) == []  # too soon to say
    assert recipe["ingredients"][2]["product"]["id"] == 1
    back = make_product(1, "BROCCOLI", 10.0, underline="1 STK.")
    assert kl.check_links(recipe, [FILO, back], day + timedelta(days=2)) == []
    assert recipe["ingredients"][2]["link"] == {"by": "family", "at": "2026-09-01"}  # only sold out
    assert kl.check_links(recipe, [FILO], day + timedelta(days=3)) == []
    assert kl.check_links(recipe, [FILO], day + timedelta(days=6)) == ["broccoli"]
    gone = recipe["ingredients"][2]
    assert "product" not in gone
    assert "exact" not in gone
    assert gone["link"]["was"]["id"] == 1
    assert "link" not in recipe["ingredients"][0]


async def test_a_shop_that_does_not_answer_changes_nothing(
    hass: HomeAssistant, init_integration: MockConfigEntry, mock_client: MagicMock
) -> None:
    """No products at all is no answer, not that everything is gone."""
    planner = init_integration.runtime_data.planner
    recipe = {"name": "R", "ingredients": [{"name": "x", "product": {"id": 7, "name": "X"}}]}
    assert await kl.async_check(planner, [recipe], None) == []
    assert "link" not in recipe["ingredients"][0]


def test_rema_copies_are_refreshed() -> None:
    """REMA put another product on its recipe: the copy follows, not what the family chose."""

    def item(name: str, pid: int, **more: Any) -> dict[str, Any]:
        return {"name": name, "product": {"id": pid, "name": "P"}, **more}

    mine = {"rema_slug": "a", "ingredients": [
        item("løg", 1), item("ost", 2, link={"by": "family"}), item("mel", 3, exact=True),
    ]}  # fmt: skip
    edited = {"rema_slug": "a", "edited": True, "ingredients": [item("løg", 1)]}
    store = SimpleNamespace(recipes=[mine, edited, {"ingredients": []}])
    fresh = {"a": {"ingredients": [item("Løg", 11), item("Ost", 12), item("Mel", 13)]}}
    assert kl.refresh_rema(store, fresh) == 1
    assert [i["product"]["id"] for i in mine["ingredients"]] == [11, 2, 3]
    assert edited["ingredients"][0]["product"]["id"] == 1
    assert kl.refresh_rema(store, fresh) == 0


def test_prepare_old_data() -> None:
    """What was stored before: names on one line, a time for REMA's, links of this shop only."""
    recipe = {
        "name": "Suppe\n- x", "source": "rema", "total_minutes": 0,
        "ingredients": [
            {"name": "løg\nhakket", "amount": None, "product": {"id": 1}, "link": {"shop": "Nemlig"}},
            {"name": "ost", "amount": "1", "product": {"id": 2}},
        ],
        "steps": [{"text": "Kog i 30 min.", "minutes": 0}],
    }  # fmt: skip
    odd = {"name": "Tom", "ingredients": None}
    kl.prepare(SimpleNamespace(recipes=[recipe, odd]), "REMA 1000")
    assert recipe["name"] == "Suppe - x"
    assert recipe["ingredients"][0] == {"name": "løg hakket", "amount": ""}
    assert recipe["ingredients"][1]["product"] == {"id": 2}
    assert (recipe["total_minutes"], recipe["time_about"]) == (40, True)
    assert odd["ingredients"] == []


async def test_price(
    hass: HomeAssistant, init_integration: MockConfigEntry, shop: dict[int, Any]
) -> None:
    """Whole packages for the household; an unpriced item is named and is never 0 kr."""
    from custom_components.middagsro.candidates import offer_kinds  # noqa: PLC0415

    planner = init_integration.runtime_data.planner
    settings = {**planner.store.settings, "household": [{"role": "adult"}] * 4, "pantry": "salt"}
    recipe = rc.clean_recipe(
        {"name": "R", "servings": 2,
         "ingredients": ["600 g kyllingebryst", "1 broccoli", "salt", "månestøv"]}
    )  # fmt: skip
    recipe["ingredients"][0]["product"] = {
        "id": 30002,
        "name": "KYLLINGEBRYST",
        "underline": "600 GR. / DANSK",
    }
    recipe["ingredients"][1]["product"] = {"id": 50002, "name": "ØKO. BROCCOLI"}
    products = list(shop.values())
    plain = kl.price(recipe, products, {}, settings)
    assert plain["packages"] == {"kyllingebryst": 2, "broccoli": 2}  # made twice for four
    assert plain["cost"] == 2 * 45 + 2 * 14
    assert plain["per_person"] == round(118 / 4, 2)
    assert plain["unpriced"] == ["månestøv"]
    offered = kl.price(recipe, products, offer_kinds([CHICKEN]), settings)
    assert offered["cost"] == 2 * 35 + 2 * 14
    assert (offered["on_offer"], offered["saving"]) == (["kyllingebryst"], 20.0)
    # A shop with only its avis: the offer itself, and the rest without a price.
    for item in recipe["ingredients"]:
        item.pop("product", None)
    netto = kl.price(recipe, [], offer_kinds([CHICKEN]), settings)
    assert (netto["cost"], netto["unpriced"]) == (70.0, ["broccoli", "månestøv"])


@pytest.mark.parametrize(
    ("name", "amount", "note", "product", "underline", "why_not"),
    [
        ("hakket oksekød", "500 g", "", "HAKKET OKSEKØD 7-10% 35% GRØNT", "400 GR.", "grønt"),
        ("citron", "1", "saft og skal", "CITRON", "1 STK. / FRUGTEN ER OVERFLADEBEH.", "økologisk"),
        ("citron", "1", "saften", "CITRON", "1 STK. / KL. 1", None),
        ("øko citron", "1", "", "ØKO. CITRON", "1 STK. / KL. 1", None),
        ("frisk pasta", "500 g", "", "PASTA PENNE", "500 GR.", "frisk"),
        ("soltørrede tomater", "100 g", "", "HAKKEDE TOMATER", "400 GR.", "soltørrede"),
        ("hakket oksekød 8-12%", "500 g", "", "HK. OKSEKØD 14-18%", "500 GR.", "fedtprocent"),
        ("hakket oksekød 10%", "500 g", "", "HK. OKSEKØD 8-12%", "500 GR.", None),
        ("glutenfri pasta", "300 g", "", "PASTA SKRUER", "500 GR.", "glutenfri"),
        ("parmaskinke", "100 g", "", "SKINKE", "120 GR.", "navn"),
        ("hakket svine- eller kalvekød", "500 g", "", "HK. GRISEKØD", "500 GR.", "valg"),
        ("bønner", "1 dåse", "", "KIDNEYBØNNER", "400 GR.", "hvilken"),
        ("majs", "1 dåse", "", "MAJSKOLBER", "2 STK. / KL. 1", "dåse"),
        ("tomater", "4", "", "HAKKEDE TOMATER", "400 GR.", "dåsetomater"),
        ("rød peberfrugt", "1", "", "GUL PEBERFRUGT", "1 STK.", "slags"),
        ("kyllingebryst", "600 g", "i tern", "KYLLINGEBRYST", "600 GR. / DANSK", None),
        ("laksefilet", "600 g", "", "LAKSEFILET", "400 GR.", None),
        ("mozzarella", "1", "", "REVET MOZZARELLA", "200 GR.", "revet"),
        ("revet mozzarella", "200 g", "", "REVET MOZZARELLA", "200 GR.", None),
    ],
)  # fmt: skip
def test_the_gate(
    name: str, amount: str, note: str, product: str, underline: str, why_not: str | None
) -> None:
    """What the recipe says must be on the product, and the product may say no more."""
    item = {"name": name, "amount": amount, "note": note}
    found = {"id": 1, "name": product, "underline": underline}
    assert kl.is_sure(item, found, "high") is (why_not is None), kl.doubts(item, found)
    assert not kl.is_sure(item, found, "medium")
    assert not kl.is_sure(item, None, "high")


# ------------------------------------------------------------------ the collection


def _collection(count: int, **more: Any) -> list[dict[str, Any]]:
    return [
        {"id": f"r{i}", "name": f"Ret {i}", "ingredients": [], "source": "web", "rating": None,
         "favorite": False, "created": f"2026-01-{i + 1:02d}T10:00:00+01:00", "times_planned": 0,
         "last_planned": None, **more}
        for i in range(count)
    ]  # fmt: skip


async def test_a_full_collection_makes_room(
    hass: HomeAssistant, init_integration: MockConfigEntry
) -> None:
    """The sites' recipes nobody used leave first, the oldest of them; never the family's."""
    store = init_integration.runtime_data.planner.store
    recipes = _collection(10)
    recipes[0]["rating"] = "like"
    recipes[1]["source"] = "manual"
    recipes[2]["edited"] = True
    recipes[3]["ingredients"] = [{"name": "x", "link": {"by": "family"}}]
    recipes[4]["times_planned"] = 3
    recipes[5]["rating"] = "dislike"  # or it would be planned again
    recipes[6]["id"] = "planlagt"
    store.recipes = recipes
    plan = store.get_plan("p")
    assert plan is not None
    plan["days"][0]["recipe_id"] = "planlagt"
    with patch.object(rc, "MAX_RECIPES", 10):
        for gone in ("r7", "r8", "r9", "r4"):
            await rc.async_save_recipe(store, {"name": f"Efter {gone}", "source": "manual"})
            assert len(store.recipes) == 10
            assert gone not in {r["id"] for r in store.recipes}
        # Only the family's own are left: they are told, and a plan's recipe is still saved.
        with pytest.raises(Exception, match=r"(?i)recipes|opskrift"):
            await rc.async_save_recipe(store, {"name": "En til", "source": "manual"})
        saved = await rc.async_save_recipe(store, {"name": "Fra nettet", "source": "web"})
        assert saved in store.recipes
        assert len(store.recipes) == 11


async def test_saved_again_keeps_what_the_family_did(
    hass: HomeAssistant, init_integration: MockConfigEntry
) -> None:
    """A site's recipe saved once more: their products stay; all of it when they edited it."""
    store = init_integration.runtime_data.planner.store
    raw = {"name": "Suppe", "source": "web", "url": "https://madensverden.dk/suppe-x/",
           "ingredients": [{"name": "porrer", "amount": "3"}, {"name": "løg", "amount": "1"}]}  # fmt: skip
    saved = await rc.async_save_recipe(store, raw)
    kl.put(saved["ingredients"][0], {"id": 5, "name": "PORRER"}, "family", "REMA 1000")
    kl.put(saved["ingredients"][1], {"id": 6, "name": "LØG"}, "auto", "REMA 1000")
    again = await rc.async_save_recipe(store, {**raw, "rating": None, "name": "Porresuppe"})
    assert again is saved
    assert again["name"] == "Porresuppe"
    assert _products(again) == {"porrer": 5, "løg": None}
    assert again["ingredients"][0]["link"]["by"] == "family"
    await rc.async_save_recipe(store, {**again, "name": "Mors suppe"})
    last = await rc.async_save_recipe(store, {**raw, "rating": "like"})
    assert (last["name"], last["rating"], last["edited"]) == ("Mors suppe", "like", True)


def test_a_recipe_on_a_day() -> None:
    """Scaled for the household; "cirka", and what the steps are written for, follow along."""
    recipe = rc.clean_recipe(
        {"name": "R", "servings": 4, "total_minutes": 45, "time_about": True, "ahead": True,
         "ingredients": [{"name": "laksefileter", "amount": "500 g", "note": "4 stk; med skind",
                          "link": {"by": "auto"}}],
         "steps": [{"text": "Læg 500 g laks i et fad.", "minutes": 0}]}
    )  # fmt: skip
    day: dict[str, Any] = {}
    rc.recipe_to_day(recipe, day, 1.5)
    assert day["ingredients"] == [{"name": "laksefileter", "amount": "750 g", "note": "med skind"}]
    assert (day["time_about"], day["ahead"], day["steps_for"], day["servings"]) == (
        True,
        True,
        4,
        6,
    )
    rc.recipe_to_day({**recipe, "time_about": False, "ahead": False}, day)
    assert day["ingredients"][0]["note"] == "4 stk; med skind"
    assert not {"time_about", "ahead", "steps_for"} & set(day)
    # One of REMA's, without a time: worked out.
    rc.recipe_to_day(
        {"ingredients": [], "steps": [{"text": "Bag i 40 min.", "minutes": 0}]}, day, 1.0
    )
    assert (day["total_minutes"], day["time_about"]) == (45, True)


def test_an_old_plan_keeps_its_recipes_products() -> None:
    """REMA's own "mozzarella" is the grated one: not asked about after the update, but a
    product Middagsro once suggested is weighed again."""
    cheese, bread = {"id": 1, "name": "MOZZARELLA"}, {"id": 2, "name": "BRØD"}
    recipe = {
        "id": "r", "name": "Pizza", "source": "rema", "total_minutes": 30, "ingredients": [
            {"name": "mozzarella", "amount": "200 g", "product": cheese},
            {"name": "hvidløgsbrød", "amount": "1", "product": bread, "link": {"by": "auto"}},
        ],
    }  # fmt: skip
    plan = {
        "days": [{"date": "2026-12-20", "recipe_id": "r", "ingredients": [
            {"name": "mozzarella", "product": cheese}, {"name": "hvidløgsbrød", "product": bread},
        ]}],
        "shopping": [
            {"name": "Mozzarella", "recipe": True, "product_id": 1},
            {"name": "Hvidløgsbrød", "recipe": True, "product_id": 2},
            {"name": "Mozzarella", "recipe": True, "product_id": 1, "for": [["2026-12-21", 0]]},
        ],
    }  # fmt: skip
    kl.prepare(SimpleNamespace(recipes=[recipe], plans=[plan]), "REMA 1000")
    assert [bool(i.get("trusted")) for i in plan["days"][0]["ingredients"]] == [True, False]
    assert [bool(line.get("trusted")) for line in plan["shopping"]] == [True, False, False]
