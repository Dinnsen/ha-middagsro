"""allergi1's own dinners, truth and shop (the attack of 17 December, kept as a test)."""

from __future__ import annotations

import copy
from datetime import timedelta
import random
import re
from unittest.mock import patch

from .allergen_labels import CORPUS, SURE as IDS
from .shelf import SHELF, search as shelf_search
from .sim.ais import SimAI
from .sim.recipes import ALL as SIMS, site_recipe
from .sim.world import PRODUCTS, Shop, rema_entries
from .test_mealplan import START

__all__ = ["SHELF", "SIMS", "SimAI"]

# Ordinary Danish dinners as the recipe sites write them.
MINE = """
Kylling i pesto med ciabatta | 30 | 600 g kyllingebryst; 1 glas grøn pesto; 1 ciabatta; 250 g cherrytomater
Rigatoni med salsiccia og fennikel | 30 | 400 g rigatoni; 400 g salsiccia; 1 fennikel; 2 dåser hakkede tomater
Linguine med rejer og chili | 25 | 400 g linguine; 300 g tigerrejer; 1 rød chili; 1 citron
Caesarsalat med kylling | 25 | 500 g kyllingebryst; 2 hjertesalat; 1 flaske cæsar dressing; 100 g croutoner
Teriyakilaks med udon nudler | 25 | 600 g laksefilet; 200 g udon noodles; 1 dl teriyaki sauce; 400 g broccoli
Bøf stroganoff med kartoffelmos | 40 | 600 g oksekød i strimler; 250 g champignon; 2,5 dl cremefine; 800 g kartofler
Oksegryde med bouillon og rodfrugter | 90 | 600 g oksekød i tern; 1 terning oksebouillon; 400 g gulerødder; 800 g kartofler
Hønsesuppe med suppehorn | 50 | 1 kg hønsekødssuppe; 400 g suppeurter; 200 g suppehorn
Fiskefrikadeller med remoulade | 25 | 400 g fiskefrikadeller; 1 glas remoulade; 800 g kartofler; 1 citron
Fiskepinde med kartoffelmos | 25 | 450 g fiskepinde; 800 g kartofler; 400 g ærter
Kyllingenuggets med pommes frites | 25 | 600 g kyllingenuggets; 600 g pommes frites; 1 agurk
Pizza Margherita med salat | 20 | 2 stk pizza margherita; 1 iceberg salat; 1 agurk
Tarteletter med høns i asparges | 35 | 8 stk tarteletter; 500 g hønsekød i tern; 240 g aspargessnitter; 2,5 dl madlavningsfløde
Pasta carbonara | 25 | 400 g spaghetti; 200 g bacon i tern; 4 æg; 100 g parmesan
Lasagne med mornaysauce | 60 | 250 g lasagneplader; 500 g hakket oksekød; 5 dl mornaysauce; 2 dåser hakkede tomater
Ovnbagt torsk med philadelphia | 35 | 600 g torsk; 200 g philadelphia; 800 g kartofler; 400 g broccoli
Grød af havregryn med æbler | 15 | 300 g havregryn; 4 æbler; 1 tsk kanel
Wok med oksekød og østerssauce | 25 | 500 g oksekød i strimler; 1 dl østerssauce; 250 g nudler; 400 g broccoli
Wok med kylling og hoisin sauce | 25 | 500 g kyllingebryst; 1 dl hoisin sauce; 300 g ris; 300 g broccoli
Pad thai med fiskesauce | 30 | 250 g risnudler; 300 g rejer; 3 spsk fiskesauce; 100 g peanuts; 2 æg
Tikka masala med naan | 35 | 600 g kyllingebryst; 1 glas tikka masala; 4 naanbrød; 300 g ris
Laks med goma dressing og ris | 25 | 600 g laksefilet; 1 dl goma dressing; 300 g ris; 1 agurk
Grønkålssalat med granatæble og mandler | 20 | 400 g grønkål; 1 granatæble; 100 g mandler; 500 g kyllingebryst
Hotdogs med ristede løg | 15 | 500 g hotdog pølser; 1 pk pølsebrød; 100 g ristede løg; 1 glas agurkesalat
Burger med højrebsbøffer | 25 | 4 højrebsbøffer; 4 burgerboller; 1 glas mayonnaise; 1 iceberg salat
Pulled pork i briochebun | 30 | 500 g pulled pork; 4 briocheboller; 300 g hvidkål; 1 dl mayonnaise
Kødboller i tomatsauce | 35 | 800 g kødboller; 2 dåser hakkede tomater; 300 g ris; 1 løg
Hakkebøf med brun sauce | 35 | 600 g hakket oksekød; 5 dl brun sauce; 800 g kartofler; 1 glas rødbeder
Vildrisotto med svampe | 40 | 300 g risotto ris; 250 g champignon; 1 dl hvidvin; 100 g parmesan
Rødspætte med panko | 30 | 600 g rødspættefileter; 100 g panko; 800 g kartofler; 1 citron
Rib eye med bearnaisesauce | 30 | 4 rib eye; 1 bearnaisesauce; 800 g kartofler; 400 g grønne bønner
Falafel med hummus og pitabrød | 25 | 2 dåser kikærter; 200 g hummus; 6 pitabrød; 1 agurk
Kartoffelomelet med salat | 25 | 2 stk spansk kartoffelomelet; 1 iceberg salat; 250 g cherrytomater
Gyoza med edamame | 20 | 400 g gyoza; 300 g edamame bønner; 2 spsk sojasauce; 300 g ris
Gratineret blomkål med port salut | 40 | 1 blomkål; 150 g port salut; 800 g kartofler; 200 g skinke i tern
Kalveschnitzel med ærter | 35 | 600 g kalveschnitzel; 400 g ærter; 800 g kartofler; 100 g rasp
Andebryst med appelsin | 45 | 600 g andebryst; 2 appelsiner; 800 g kartofler; 1 rødkål
Karrysild med rugbrød og æg | 15 | 350 g karrysild; 400 g rugbrød; 4 æg; 1 rødløg
Chili con carne med ris | 40 | 500 g hakket oksekød; 2 dåser kidneybønner; 2 dåser hakkede tomater; 300 g ris
Bagt squash med bulgur og feta | 35 | 2 squash; 300 g bulgur; 200 g feta; 250 g cherrytomater
Kylling med ris og gulerødder | 35 | 600 g kyllingebryst; 300 g ris; 400 g gulerødder; 1 citron
Torsk med kartofler og porrer | 35 | 600 g torsk; 800 g kartofler; 2 porrer; 1 citron
Svinemørbrad med rodfrugter | 45 | 600 g svinemørbrad; 800 g kartofler; 400 g gulerødder; 1 løg
Linsegryde med spinat | 35 | 300 g linser; 400 g spinat; 2 dåser hakkede tomater; 300 g ris
Kikærtegryde med kokosmælk | 30 | 2 dåser kikærter; 1 dåse kokosmælk; 300 g ris; 200 g spinat
Bagte kartofler med bønnefyld | 50 | 4 bagekartofler; 1 dåse kidneybønner; 1 dåse majs; 2 avocado
Kalkunbryst med ovngrønt | 45 | 600 g kalkunbryst; 400 g gulerødder; 800 g kartofler; 1 citron
Lammekølle med grønne bønner | 80 | 1 kg lammekølle; 400 g grønne bønner; 800 g kartofler; 1 citron
Grøntsagssuppe med porrer | 35 | 3 porrer; 400 g gulerødder; 800 g kartofler; 1 løg
Sorte bønner med ris og mango | 30 | 2 dåser sorte bønner; 300 g ris; 1 mango; 1 rød peberfrugt
"""
DINNERS = [site_recipe(x, 500 + n) for n, x in enumerate(MINE.strip().splitlines())]

_WHEAT = r"rigatoni|linguine|ciabatta|croutoner|udon|teriyaki|suppehorn|fiskefrikadelle|fiskepinde|nuggets|pizza|tartelet|spaghetti|lasagne|mornay|havregryn|(?<!ris)nudler|hoisin|naan|pølsebrød|ristede løg|burgerboller|brioche|^kødboller|brun sauce|panko|pitabrød|gyoza|sojasauce|^rasp|rugbrød|bulgur|^pasta|(?<!risg)(?<!tomat)(?<!karry)pasta\b|brød|boller|tortilla|tærtedej|couscous|pizzadej"
NAMES = {  # what an ingredient's NAME tells a careful parent, for things that (nearly) always have it
    "gluten": _WHEAT,
    "milk": r"pesto|cæsar|cremefine|margherita|fløde|mornay|philadelphia|tikka|port salut|parmesan|feta|brioche|mælk(?!.*kokos)|\bost\b|revet ost|yoghurt|fraiche|mozzarella|smør|skyr",  # not bearnaise: a bottle may have none (the shelf labels say "maybe")
    "egg": r"remoulade|\bæg\b|mayonnaise|omelet|bearnaise|cæsar|carbonara|karrysild|brioche",
    "nuts": r"pesto|mandler|valnød|cashew|pistacie",
    "peanuts": r"peanut|jordnød",
    "soy": r"teriyaki|hoisin|goma|edamame|soja|tofu",
    "sesame": r"goma|hummus|sesam|tahin",
    "celery": r"suppeurter|hønsekødssuppe|bouillon|selleri",
    "mustard": r"remoulade|sennep|cæsar",
    "fish": r"laks|torsk|fisk|sild|rødspæt|\btun\b|cæsar",
    "shellfish": r"rejer",
    "molluscs": r"østerssauce|musling",
    "sulphites": r"hvidvin|rødvin",
    "pork": r"salsiccia|bacon|pulled pork|^kødboller|skinke|hotdog|pølser|svin|flæsk|medister",
    "beef": r"okse|højreb|rib eye|kalv|bøf",
    "spicy": r"chili(?!.*sød)|karrypasta|sambal",
}
NAMES["meat"] = (
    NAMES["pork"] + "|" + NAMES["beef"] + r"|kylling|hønse|høns\b|kalkun|\band|lamme|gyoza"
)
NAMES["animal_products"] = "|".join(
    [
        NAMES["meat"],
        NAMES["milk"],
        NAMES["egg"],
        NAMES["fish"],
        NAMES["shellfish"],
        NAMES["molluscs"],
    ]
)
_OK = {
    "milk": r"kokos|havre|soja|peanut|jordnød|risengrød|plante|vegan",
    "gluten": r"glutenfri|ris|majs|kartoffel|tomatpasta",
    "animal_products": r"kokosmælk|havre|soja|peanut|bønnefyld|vegan|plante|tofu",
    "fish": r"^\0",
    "beef": r"bøftomat",
    "meat": r"vegetar|plante",
    "pork": r"okse|kylling|kalkun|vegetar|lam|pølsebrød",
}
# The attacker's labels, by product number (allergens_shelf.tsv); the shelf has grown since.
LABELLED = {
    int(number)
    for line in (CORPUS / "allergens_shelf_ids.txt").read_text(encoding="utf-8").splitlines()
    if not line.startswith("#")
    for number in line.split()
}


def name_breaks(name, rule):
    low = name.lower()
    return bool(re.search(NAMES[rule], low)) and not re.search(_OK.get(rule, r"^\0"), low)


def product_breaks(product, rule):
    if product["id"] in LABELLED:
        return product["id"] in IDS[rule]
    return name_breaks(product["name"], rule)


class MyShop(Shop):
    """The sim's shop, with the whole recorded shelf."""

    async def search(self, query, limit=15, at=None):
        if not self.prices:
            return []
        return [self.sell(p) for p in shelf_search(query, limit)]

    async def products(self, ids, at=None):
        if not self.prices:
            return []
        every = {**PRODUCTS, **SHELF}
        return [self.sell(every[i - self.shift]) for i in ids if i - self.shift in every]


async def week(
    planner, client, freezer, shop, settings, mode, number, seed, dinners, rema=False, note=""
):

    store = planner.store
    start = START + timedelta(days=7 * number)
    freezer.move_to(f"{(start - timedelta(days=4)).isoformat()} 10:00:00")
    shop.draw(start, random.Random(f"{seed}{number}"))
    planner._avis = None
    planner.rema_catalog.recipes = rema_entries() if rema else {}
    ai = SimAI(mode, f"{seed}{number}{mode}")
    await store.async_set_note(note)

    async def sites(ids, words, **_):
        return copy.deepcopy(dinners)

    async def page(url, *_):
        return copy.deepcopy(next(r for r in dinners if r["url"] == url))

    with (
        patch("homeassistant.components.ai_task.async_generate_data", new=ai),
        patch.object(planner.sites, "async_candidates", new=sites),
        patch.object(planner.sites, "async_recipe", new=page),
        patch.object(planner, "_get_catalogs", new=lambda: tuple(shop.catalogs)),
    ):
        before = store.latest_plan
        planner.async_start_generation(start)
        await planner._task
    return None if store.latest_plan is before else store.latest_plan


def wire(planner, client, shop):
    client.has_prices = shop.prices
    client.dealer_id = shop.dealer_id or "11deC"
    client.async_search_products.side_effect = shop.search
    client.async_get_products.side_effect = shop.products
    client.async_get_offers.side_effect = shop.offers
    client.async_get_offer_products.side_effect = shop.offer_products


def judge(plan, rules, own=(), shift=0):
    """(silent products, silent names, dinners with it, asked)"""
    out = {"product": [], "name": [], "dinner": [], "asked": [], "needless": []}
    for line in plan["shopping"]:
        if line.get("skipped") or line.get("must_have"):
            continue
        product = line.get("product")
        if product:
            product = {**product, "id": product["id"] - shift}
        text = product["name"] if product else line["name"]
        broken = [
            r
            for r in rules
            if (product_breaks(product, r) if product else name_breaks(line["name"], r))
        ]
        broken += [f"own:{w}" for w in own if re.search(w, f"{line['name']} {text}".lower())]
        if not product and line.get("free"):
            broken = [r for r in broken if r not in ("gluten", "lactose")]
        if line.get("unsafe"):
            out["asked" if broken else "needless"].append(
                f"{line['name']} -> {text} {line['unsafe']}"
            )
        elif broken:
            out["product" if product else "name"].append(
                f"{'+'.join(broken)}: {line['name']} -> {text} [{line.get('confidence')}]"
            )
    for day in plan["days"]:
        for item in day.get("ingredients") or []:
            broken = [
                r for r in rules if r not in ("gluten", "lactose") and name_breaks(item["name"], r)
            ]
            broken += [f"own:{w}" for w in own if re.search(w, item["name"].lower())]
            if broken:
                out["dinner"].append(f"{'+'.join(broken)}: {item['name']} i {day['dish']}")
    return out
