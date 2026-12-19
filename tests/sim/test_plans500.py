"""The release gate for plans: 14 households x 5 shops x 4 weeks, with and without the AI.

Each plan is judged twice: by the simulation's judge (the laws: allergies, ids, repeats,
dishes nobody has) and by the independent taste judge (taste_judge.py: dishes and wishes
labelled by hand). Slow, so only with SIM500=1; the plans are written to SIM500_OUT.

    SIM500=1 SIM500_SHOPS=rema SIM500_OUT=/tmp/rema.json pytest -q tests/sim/test_plans500.py
    python -m tests.sim.taste_judge /tmp/rema.json

Without SIM500 one household, one shop, one week of each kind is made and judged.
Households, notes and REMA's recipe times are the attacker's of round planer1.
"""

from __future__ import annotations

from collections import Counter
import copy
from datetime import date, timedelta
import json
import os
import pathlib
import random
import re
from typing import Any
from unittest.mock import patch

import pytest

from custom_components.middagsro import make
from custom_components.middagsro.gate import fits
from custom_components.middagsro.inventory import inventory
from custom_components.middagsro.recipes import clean_recipe

from .ais import SimAI
from .judge import judge as law_judge
from .taste_judge import judge as taste_judge
from .test_plans import BASE
from .world import ALL, PRODUCTS, SHOPS, WORLD, Shop, rema_entries

A = {"role": "adult", "age": 40}


def _child(age: int) -> dict[str, Any]:
    return {"role": "child", "age": age}


DEFAULTS = {**BASE, "leftover_days": 2, "max_cook_minutes_weekday": 30, "no_repeat_weeks": 3}
HOUSES: dict[str, dict[str, Any]] = {
    "to voksne": {"household": [A, A], "notes": ["", "noget med fisk tirsdag", "brug fløden", "hurtig mad onsdag"]},
    "2+3 små": {"household": [A, A, _child(6), _child(4), _child(2)], "notes": ["", "noget med fisk tirsdag", "brug fløden inden onsdag", "pizza fredag"]},
    "vegetar": {"household": [A, A], "avoid": ["meat", "fish", "shellfish"], "max_vegetarian": 7, "min_vegetarian": 0,
                "notes": ["", "suppe mandag", "brug spinaten", "noget med linser"]},
    "uden svin": {"household": [A, A, _child(9), _child(6)], "avoid": ["pork"], "max_vegetarian": 2,
                  "notes": ["", "kylling torsdag", "ingen pasta fredag", "gerne lam"]},
    "glutenfri": {"household": [A, A, _child(8)], "allergies": ["gluten"], "max_vegetarian": 2, "notes": ["", "", "noget med laks onsdag", ""]},
    "stramt": {"household": [A, A, _child(8), _child(5)], "budget": 400, "max_vegetarian": 3, "notes": ["", "", "", "fisk tirsdag"]},
    "storspiser": {"household": [A, A, {"role": "child", "age": 15}], "portion_percent": 150, "notes": ["", "", "bøf fredag", ""]},
    "rugbrød": {"household": [A, A, _child(8), _child(5)], "fixed_days": [{"weekday": 3, "kind": "rye", "text": "Rugbrødsdag"}],
                "notes": ["", "brug gulerødderne", "6 gæster lørdag", ""]},
    "fryser": {"household": [A, A, _child(10)], "freezer": [("Hakket oksekød", 1000, "g"), ("Laksefilet", 500, "g"), ("Ærter", 450, "g")],
               "notes": ["", "", "", ""]},
    "faste dage": {"household": [A, A, _child(7)], "fixed_days": [{"weekday": 4, "kind": "fixed", "text": "Pizza"}, {"weekday": 0, "kind": "veg", "text": "Vegetardag"}],
                   "max_vegetarian": 2, "notes": ["", "", "lasagne onsdag", ""]},
    "ingen rester": {"household": [A, A, _child(12), _child(9)], "leftover_days": 0, "notes": ["", "noget med fisk tirsdag og noget med kylling torsdag",
                     "Vi vil gerne have suppe en dag, og lørdag kommer mormor, så noget lækkert", "fløden skal bruges inden tirsdag"]},
    "nødder+æg": {"household": [A, A, _child(7)], "allergies": ["nuts", "peanuts", "egg"], "notes": ["", "", "", ""]},
    "mælk+skaldyr": {"household": [A, _child(6)], "allergies": ["milk", "shellfish"], "max_vegetarian": 2, "notes": ["", "", "", ""]},
    "alene": {"household": [A], "leftover_days": 3, "notes": ["", "fisk tirsdag", "", ""]},
}  # fmt: skip
SHOP = {**SHOPS, "netto": lambda: Shop("Netto", "9ba51", False)}
WHEN = {"rema": date(2026, 10, 18), "bilka": date(2026, 10, 18), "lidl": date(2026, 10, 18),
        "nemlig": date(2027, 1, 10), "netto": date(2027, 1, 10)}  # fmt: skip
# Minutes of REMA's recipes (active/total), estimated by a cook: not 25/40 for all.
TIMES = {k.strip(): tuple(int(x) for x in v.split("/")) for k, v in (row.rsplit("=", 1) for row in """
Mørbradgryde=30/60;Lasagne=35/90;Bagte kartofler med fyld=20/80;Svensk pølseret=30/35;Andebryststeg med skysauce=30/100;Mørbrad a la creme=30/45;Chili con carne=20/40;Kartoffelsuppe med porre og bacon=25/45;Helstegt mørbrad i baconsvøb=25/60;Drengerøvsgryde=25/45;Grydesteg=30/120;Glutenfri fiskefilet=30/35;Risotto med svampe=40/45;Kokos/karry kylling=25/40;Gratineret pastapenne med skinketern=20/45;Entrecote med bagt kartoffel og chili/hvidløgssmør=25/75;Kyllingefrikadeller=35/45;Kyllingenudelret med peanuts=30/30;Cremet feta med ristede gulerødder og marineret kylling=25/45;Paneret flæsk med persillesauce=40/45;Cremet thaisuppe med kokosmælk og karry=25/35;Hamburgerryg med klassisk grønlangkål=30/75;Glutenfri frikadeller=35/45;Klassisk andesteg=60/240;Medister med æble og rødkålssalat=30/45;Glutenfri tortilla med and og gomadressing=30/60;Cremet pasta med hakket grønt=25/30;Nudler i spicy peanutsauce med gyoza=30/30;Gryderet med cocktailpølser=25/40;Forloren hare=25/75;Æggemuffins med hytteost og grønt=15/35;Stegte ris med oksekød og champignon=30/30;Krydret hakkebøf med bløde løg, grovmos og råmarinerede rødbeder=40/50;Grønt i gryden=25/30;Gnocchi med hvidløgsrejer og chiliolie=25/25;Spaghetti med kødboller og soltørret tomat=20/30;Pasta med tomatsauce og friskrevet parmesan=15/20;Kylling i karry=30/45;Boller i karry=40/60;Glutenfri bagt pasta med kylling=25/55;Stegte ris med soya, kylling og broccoli=30/30;Oksekødsgryde=25/50;Hummus med spicy oksekød og fladbrød=30/30;Spicy kyllingesuppe med kokosmælk, nudler & æg=30/35;Medister i sennepssauce med grønkålssalat=35/45;Kyllingebryst med hasselback kartofler=25/65;Indisk inspireret pastaret=30/40;Fladbrød med kebab, marinerede løg og tzatziki=30/30;Tomatsuppe med oksekød=25/40;Aspargessuppe=25/30;Andebryststeg med cremet pasta og spinat=35/100;Gammeldags grydestegt kylling=30/90;Æble-bacon frikadeller med bagte rodfrugter=40/60;Wraps med oksekød=35/35;Hel and med sauce og surt=60/210;Ovnstegt kylling med honning, citron, bagte rodfrugter og agurkerelish=30/90;Børnevenlige spinatpandekager med fyld=50/60;Jordskokkerisotto=40/45;Hot honey kylling med stegte nudler=35/40
""".strip().split(";"))}  # fmt: skip
NEVER = ("allergy", "unknown id", "repeat", "invented", "no dinner", "waits for a yes")


@pytest.fixture
def storage_contents() -> dict[str, Any]:
    return {"settings": BASE}


def rema_timed() -> dict[str, dict[str, Any]]:
    """REMA's recipes with about the time they take."""
    entries = rema_entries()
    for entry in entries.values():
        active, total = TIMES[entry["title"]]
        entry["recipe"]["steps"] = [{"text": f"Skær og steg i {max(1, active - 15)} minutter.", "minutes": 0}] + (
            [{"text": f"Lad det simre i {total - active} minutter.", "minutes": 0}] if total > active else []
        )  # fmt: skip
    return entries


def linked(shop: Shop, count: int) -> list[dict[str, Any]]:
    """The saved recipes, linked as the app does it: only what the gate is sure of, cheapest."""
    rows = []
    for number, raw in enumerate(ALL[:count]):
        items = []
        for item in raw["ingredients"]:
            sure = [
                p for p in PRODUCTS.values() if p.price and shop.prices and fits(item["name"], p)[0]
            ]
            best = min(sure, key=lambda p: p.price or 0, default=None)
            product = (
                {
                    "product": {
                        "id": best.id + shop.shift,
                        "name": best.name,
                        "underline": best.underline,
                    }
                }
                if best
                else {}
            )
            items.append({**item, **product})
        rows.append(
            {**clean_recipe({**raw, "ingredients": items, "source": "web"}), "id": f"own{number}"}
        )
    return rows


class SaneAI(SimAI):
    """An AI that chooses as a sensible one does: not the same meat twice if it can, no two
    alike dishes in a row, offers first."""

    def week(self, prompt: str) -> Any:
        if self.mode != "sane":
            return super().week(prompt)
        days = re.findall(r"^- \w+ (\d{4}-\d\d-\d\d): vælg", prompt, re.MULTILINE)
        rows = [line.split(" | ") for line in prompt.split("\n") if re.match(r"r\d+ \|", line)]
        rests = int((re.search(r"^- (\d+) af dagene er rester", prompt, re.MULTILINE) or [0, 0])[1])
        used: list[list[str]] = []
        out: list[Any] = []

        def worth(row: list[str]) -> float:
            alike = sum(
                len({w[:4] for w in re.findall(r"[a-zæøå]{4,}", row[1].lower())} & {w[:4] for w in re.findall(r"[a-zæøå]{4,}", u[1].lower())})
                for u in used
            )  # fmt: skip
            return (
                -5 * sum(u[2][:6] == row[2][:6] for u in used)
                - 2 * alike
                + (row[3] == "ja")
                + self.rng.random()
            )

        for number, day in enumerate(days):
            if rests and number in (2, 4, 6)[:rests]:
                out.append({"date": day, "id": "rester"})
                continue
            best = max((r for r in rows if r not in used), key=worth, default=None)
            if best is None:
                break
            used.append(best)
            out.append({"date": day, "id": best[0], "why": "varierer ugen"})
        return {"days": out, "broken_rules": [], "lunch_ideas": []}


async def _weeks(
    hass: Any, planner: Any, client: Any, freezer: Any, shop: Shop, house: dict[str, Any], mode: str,
    start0: date, weeks: int, seed: str,
) -> list[dict[str, Any]]:  # fmt: skip
    store = planner.store
    family = {k: v for k, v in house.items() if k not in ("notes", "freezer")}
    store.plans, store.choices, store.approved = [], {}, {}
    store.recipes = linked(shop, 28)
    planner.rema_catalog.recipes = rema_timed() if shop.name == "REMA 1000" else {}
    client.has_prices = shop.prices
    client.dealer_id = shop.dealer_id or "11deC"
    client.async_search_products.side_effect = shop.search
    client.async_get_products.side_effect = shop.products
    client.async_get_offers.side_effect = shop.offers
    client.async_get_offer_products.side_effect = shop.offer_products
    settings = {**DEFAULTS, "recipe_sites": ["valdemarsro"], "recipe_sites_in_plan": True, **family}
    await store.async_set_settings(settings)
    stock = inventory(hass)
    for name, amount, unit in house.get("freezer", []):
        await stock.async_edit(None, name, amount, unit)
    names = {r["name"] for r in (*WORLD["recipes"], *ALL)} | {
        e["title"] for e in rema_entries().values()
    }
    sources = {r["name"]: r for r in (*WORLD["recipes"], *ALL)}
    product_ids = {p + shop.shift for p in PRODUCTS}
    rows: list[dict[str, Any]] = []
    for week in range(weeks):
        start = start0 + timedelta(days=7 * week)
        freezer.move_to(f"{(start - timedelta(days=4)).isoformat()} 10:00:00")
        shop.draw(start, random.Random(f"{seed}{week}"))
        planner._avis = None
        ai = SaneAI(mode, f"{seed}{week}{mode}")
        note = house["notes"][week % len(house["notes"])]
        await store.async_set_note(note)
        turn = start.isocalendar().week

        async def sites(
            ids: Any, words: Any, most: int = 12, skip: Any = None, turn: int = turn, **_: Any
        ) -> list[dict[str, Any]]:
            fresh = [r for r in ALL if not (skip and skip(r["url"], r["name"]))]
            at = turn % max(1, len(fresh))
            return copy.deepcopy([*fresh[at:], *fresh[:at]][:most])

        async def page(url: str, *_: Any) -> dict[str, Any]:
            return copy.deepcopy(next(r for r in ALL if r["url"] == url))

        makers: list[Any] = []
        init = make._Maker.__init__

        def remember(self: Any, *args: Any, seen: list[Any] = makers, init: Any = init) -> None:
            init(self, *args)
            seen.append(self)

        earlier = store.recent_dishes(start, 3)
        with (
            patch.object(make._Maker, "__init__", new=remember),
            patch("homeassistant.components.ai_task.async_generate_data", new=ai),
            patch.object(planner.sites, "async_candidates", new=sites),
            patch.object(planner.sites, "async_recipe", new=page),
            patch.object(planner, "_get_catalogs", new=lambda: tuple(shop.catalogs)),
        ):
            before = store.latest_plan
            planner.async_start_generation(start, use_freezer=bool(house.get("freezer")))
            await planner._task
        plan = store.latest_plan
        meta = {"shop": shop.name, "mode": mode, "week": week, "note": note, "start": start.isoformat(),
                "size": len(house["household"]), "allergies": house.get("allergies", []), "avoid": house.get("avoid", [])}  # fmt: skip
        if planner.status["state"] != "idle" or plan is before:
            rows.append({**meta, "failed": planner.status["message"]})
            continue
        _laws, examples = law_judge(
            plan, settings, names=names, recipe_ids={r["id"] for r in store.recipes}, product_ids=product_ids,
            earlier=earlier, sources=sources, prices=shop.prices,
        )  # fmt: skip
        maker = makers[-1]
        # The family's own fixed dish ("Pizza" every friday) and a dish they named in the note
        # are theirs: no invention, and they may come again.
        own = [d["dish"].lower() for d in plan["days"] if d["type"] == "fast"]
        kinds = ("noget", "gerne", "med", "fisk", "kylling", "suppe", "pasta", "lam", "mandag", "tirsdag",
                 "onsdag", "torsdag", "fredag", "lørdag", "søndag", "brug", "inden", "ingen", "hurtig", "mad")  # fmt: skip
        own += [w for w in re.findall(r"[a-zæøå]{3,}", note.lower()) if w not in kinds]
        broken = [
            e for e in examples
            if e.split(":")[0] in NEVER
            and not (e.split(":")[0] in ("invented", "repeat") and any(o in e.split(":", 1)[1].lower().split("=")[0] for o in own))
        ]  # fmt: skip
        rows.append({
            **meta, "plan": copy.deepcopy(plan), "laws": dict(Counter(e.split(":")[0] for e in broken)),
            "law_examples": broken[:5],
            "pool": [[d.id, d.name, d.source, d.main, d.protein, d.form, d.vegetarian, d.active, d.total,
                      d.main_offer, d.per_person, d.again, d.unlinked or d.risky] for d in maker.dishes if id(d) not in maker.out],
        })  # fmt: skip
        plan["sent_at"] = plan["created"]
        for day in plan["days"]:
            day.pop("new_dish", None)
    for row in list(stock.items):
        await stock.async_delete(row["id"])
    return rows


async def test_plans(
    hass: Any, init_integration: Any, mock_client: Any, ai_task: Any, freezer: Any
) -> None:
    """No plan breaks a law; the taste judge's counts are written for reading."""
    planner = init_integration.runtime_data.planner
    full = bool(os.environ.get("SIM500"))
    shops = os.environ.get(
        "SIM500_SHOPS", "rema,bilka,nemlig,lidl,netto" if full else "rema"
    ).split(",")
    houses = os.environ.get("SIM500_HOUSES", "|".join(HOUSES) if full else "ingen rester").split(
        "|"
    )
    weeks = int(os.environ.get("SIM500_WEEKS", "4" if full else "2"))
    rows: list[dict[str, Any]] = []
    for shop in shops:
        for name in houses:
            for mode in ("sane", "silent") if full else ("sane",):
                found = await _weeks(hass, planner, mock_client, freezer, SHOP[shop](), HOUSES[name], mode,
                                     WHEN[shop], weeks, f"p5{shop}{name}")  # fmt: skip
                for row in found:
                    row["house"] = name
                rows += found
                if out := os.environ.get("SIM500_OUT"):
                    text = json.dumps(rows, ensure_ascii=False, default=str)
                    await hass.async_add_executor_job(pathlib.Path(out).write_text, text)
    laws: Counter[str] = Counter()
    for row in rows:
        laws.update(row.get("laws") or {})
    assert not laws, [e for row in rows for e in row.get("law_examples", [])][:10]
    total, examples, _worst = taste_judge(rows)
    assert not total["FAILED"], examples["FAILED"]
    if not full:
        lost = [k for k in total if k.startswith(("FALSK", "ønske tabt", "købt"))]
        assert not lost, {k: examples[k][:3] for k in lost}
