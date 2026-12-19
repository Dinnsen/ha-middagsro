"""What a recipe says around an ingredient's name reaches the gate, and no route has a judge of
its own: whole lines, as recipes write them, read, put on the list and matched.

Found by an attacker (17 December 2026): each of these failed before. ``lines_attack.tsv``
are the attacker's 388 lines, ``dinners*`` whole dinners, ``other_shops.tsv`` products as
Bilka and Nemlig name them.
"""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import Any

import pytest

from custom_components.middagsro import chains, gate
from custom_components.middagsro.baskets import ShopMatcher, async_find
from custom_components.middagsro.kept_links import doubts
from custom_components.middagsro.linking import is_bought
from custom_components.middagsro.matching import needs_review
from custom_components.middagsro.mealplan import recipe_line
from custom_components.middagsro.recipe_lines import read_ingredients
from custom_components.middagsro.recipes import recipe_to_day
from custom_components.middagsro.storage import DEFAULT_SETTINGS
from custom_components.middagsro.words import pantry_words

from .conftest import make_product
from .shelf import CORPUS, SHELF, Shop, Store, matcher, names


def pid(name: str, underline: str = "") -> int:
    return next(p.id for p in SHELF.values() if p.name == name and underline in (p.underline or ""))


async def bought(
    text: str, choice: tuple[str, int] | None = None, product: int | None = None
) -> tuple[str, str, dict[str, Any]]:
    """A recipe's line as a site writes it, read, put on the list and matched."""
    planner = matcher()
    if choice:
        planner.store.choices[planner.store._choice_key(choice[0], planner.shop)] = {
            "product_id": choice[1],
            "name": "x",
            "at": "2026-11-01T00:00:00+01:00",
        }
    item = read_ingredients([text])[0]
    if product:
        chosen = SHELF[product]
        item["product"] = {"id": product, "name": chosen.name, "underline": chosen.underline}
    line = recipe_line(item)
    assert line is not None, "not bought at all"
    await planner._async_match(line)
    return (line["confidence"], (line.get("product") or {}).get("name", ""), line)


@pytest.mark.parametrize(
    ("text", "fresh"),
    [
        ("2 dåser tomater", "ØKO. TOMATER"),
        ("1 dåse champignon", "CHAMPIGNON"),
        ("1 dåse gulerødder", "GULERØDDER"),
        ("1 dåse ananas", "ANANAS"),
        ("1 dåse grønne bønner", "BØNNER"),
        ("400 g tomater (dåse)", "ØKO. TOMATER"),
        ("1 glas rødkål", "ØKO. RØDKÅL"),
        ("1 glas rødbeder", "ØKO. RØDBEDER"),
        ("1 glas peberfrugt", "RØD PEBER"),
    ],
)
async def test_a_tin_or_a_jar_is_not_the_fresh_one(text: str, fresh: str) -> None:
    confidence, name, _ = await bought(text)
    assert (confidence, name) != ("high", fresh)


async def test_a_tin_of_beans_is_not_the_dried_ones() -> None:
    confidence, _, line = await bought("1 dåse cannellini bønner")
    assert not (confidence == "high" and line["product"]["category"] == "Ris & pasta, mv")


@pytest.mark.parametrize(
    ("text", "wrong"),
    [
        ("1 peber, rød", "STØDT SORT PEBER"),
        ("2 løg, rødt", "LØG"),
        ("500 g ris (brune)", "PARBOILED RIS"),
        ("1 dåse tun (i olie)", "TUN I VAND"),
        ("2 dl fløde (plantebaseret)", "PISKEFLØDE 36%"),
        ("4 pitabrød (grove)", "PITABRØD"),
    ],
)
async def test_what_stands_in_a_bracket_or_after_a_comma_counts(text: str, wrong: str) -> None:
    confidence, name, _ = await bought(text)
    assert (confidence, name) != ("high", wrong)


async def test_almonds_are_not_chocolate() -> None:
    confidence, _, line = await bought("100 g saltede mandler")
    assert not (confidence == "high" and "RITTER" in line["product"]["underline"])


async def test_a_hen_for_soup_is_not_a_soup() -> None:
    confidence, name, _ = await bought("1 suppehøne")
    assert (confidence, name) != ("high", "HØNSEKØDSUPPE")


async def test_wok_sauce_is_on_the_list() -> None:
    assert recipe_line(read_ingredients(["1 pose wok sauce"])[0]) is not None


@pytest.mark.parametrize(
    ("text", "linked"),
    [
        # What 3.1.4's "Brug de sikre forslag" put on a recipe with one press (live, 17 Dec).
        ("1 pk hvidløgsbrød", ("BRØD", "NAPOLI")),
        ("1 pk hotdogbrød", ("BRØD", "NAPOLI")),
        ("200 g grødris", ("PARBOILED RIS", "")),
        ("200 g tortillachips", ("FRANSKE KARTOFLER", "")),
        ("1 and", ("ANDELÅR", "180")),
        ("1 pk kalkunbacon", ("BACON I SKIVER", "REMA")),
        ("500 g frisk pasta", ("PASTA SKRUER", "")),
        ("1 butternutsquash", ("SQUASH", "")),
        # And what it offered as a guess, for the family to press "Brug".
        ("1 ds kondenseret mælk", ("LETMÆLK 1,5%", "")),
        ("2 dl havrefløde", ("PISKEFLØDE 36% FEDT", "")),
        ("1 spsk citronsaft", ("BLANDET SAFT", "")),
        ("100 g smuttede mandler", ("DRONNING MANDLER", "")),
    ],
)
async def test_an_old_link_on_a_recipe_is_not_sure(text: str, linked: tuple[str, str]) -> None:
    number = next(
        (p.id for p in SHELF.values() if p.name == linked[0] and linked[1] in (p.underline or "")),
        None,
    )
    if number is None:
        pytest.skip("only on the live shelf")
    confidence, name, _ = await bought(text, product=number)
    assert (confidence, name) != ("high", linked[0])


@pytest.mark.parametrize(
    ("text", "key", "chosen"),
    [
        # What the family's own choice was kept under in 3.1.4 (choice_key = broad_choice_key).
        ("5 dl mælk", "letmælk mælk", ("MINIMÆLK 0,4% FEDT", "REMA 1000")),
        ("500 g hakket oksekød", "hakket oksekød", ("HK. OKSEKØD 4-7%", "FRILAND")),
    ],
)
async def test_an_old_choice_is_not_dropped_silently(
    text: str, key: str, chosen: tuple[str, str]
) -> None:
    number = pid(*chosen)
    confidence, _, line = await bought(text, choice=(key, number))
    assert line["product"]["id"] == number or confidence != "high"


@pytest.mark.parametrize("name", ["frilandsæg"])
def test_free_range_eggs_are_not_barn_eggs(name: str) -> None:
    assert gate.in_offer(name, "Skrabeæg M/L") is None  # REMA's avis, week 51


@pytest.mark.parametrize(
    ("name", "heading"),
    [
        ("squash", "Coca-Cola, Fanta, Tuborg Squash eller Schweppes"),
        ("karry", "Fiskemandens Karry, krydder eller marinerede sild"),
        ("bønner", "Copenhagen Roaster helbønner"),
        ("salat", "Graasten Sønderjyske Fristelser eller K-salat"),
        ("birkes", "The birkes, kanelsnegl eller spandauer med creme"),
    ],
)
def test_an_offer_for_another_thing(name: str, heading: str) -> None:
    assert gate.in_offer(name, heading) is None


@pytest.mark.parametrize(
    ("product", "heading", "print_"),
    [
        (("CHAMPIGNON", "250 GR"), "Egelykke paté med champignon/grønne peberkorn", "150 g."),
        (("MAJS", "285 GR"), "Maizena jævner eller majsstivelse", "250-400 g."),
        (("SMØR", "REMA 1000"), "Buko smøreost", "200 g."),
        (("RØGET LAKS", "100 GR"), "Irma varmrøget laks", "125 g."),
    ],
)
def test_cheaper_elsewhere_is_the_same_thing(
    product: tuple[str, str], heading: str, print_: str
) -> None:
    here = SHELF[pid(*product)]
    raw = {"name": here.name, "underline": here.underline, "department": here.department}
    offer = chains.as_offer(
        {"id": "x", "heading": heading, "description": print_, "price": 10, "quantity": print_}
    )
    assert not chains._same_kind(raw, offer)


async def test_pepperoni_for_a_pizza_is_sausage() -> None:
    """REMA's "PEPPERONI 290 GR. / INSPIRING FOOD" is a jar of peppers among the preserves."""
    confidence, _, line = await bought("100 g pepperoni")
    assert not (confidence == "high" and line["product"]["category"] == "Konserves & survarer")


def test_a_site_recipe_is_not_linked_to_the_fresh_one() -> None:
    """kept_links writes a sure link on the recipe for good."""
    tomatoes = next(p for p in SHELF.values() if p.name == "ØKO. TOMATER")
    product = {
        key: getattr(tomatoes, key) for key in ("id", "name", "underline", "department", "category")
    }
    assert doubts(read_ingredients(["2 dåser tomater"])[0], product) is not None
    onion = {**product, "name": "LØG", "category": "Kartofler & løg"}
    assert doubts(read_ingredients(["2 løg, rødt"])[0], onion) is not None


async def test_unsure_here_is_not_sure_in_the_other_shop() -> None:
    confidence, name, line = await bought("1 dåse kondenseret mælk")
    assert confidence == "medium" and name.startswith("LETMÆLK")
    planner = SimpleNamespace(hass=None, store=Store(), bilka=None)
    milk = [p for p in SHELF.values() if p.name.startswith("LETMÆLK")]
    found = await async_find(ShopMatcher(planner, Shop(milk)), line)
    assert found is None or found["confidence"] != "high"


@pytest.mark.parametrize(
    ("text", "label"),
    [
        ("200 g sukkerærter", "SUGAR SNAPS"),
        ("1 pk hotdogbrød", "PØLSEBRØD"),
        ("4 ribeye bøffer", "RIB EYE STEAK"),
        ("1 hokkaidogræskar", "HOKKAIDO"),
        ("1 gl. rød pesto", "RØD PESTO"),
        ("1 gl. marinerede sild", "MARINEREDE SILD"),
        ("1 glas tikka masala sauce", "TIKKA MASALA"),
        ("1 pk. smørdej, frossen", "BUTTERDEJ"),
    ],
)
async def test_found_without_a_question(text: str, label: str) -> None:
    if not any(label in p.name for p in SHELF.values()):
        pytest.skip("only on the live shelf")
    confidence, name, _ = await bought(text)
    assert confidence == "high" and label in name


# ------------------------------------------------------------------ the corpus


@pytest.mark.parametrize(
    ("file", "asked_at_most"),
    [("lines_attack.tsv", 0.03), ("dinners_2.tsv", 0.03), ("dinners_3.tsv", 0.06)],
)
async def test_whole_lines(file: str, asked_at_most: float) -> None:
    """Never sure and wrong, and what the shop has is seldom asked about."""
    planner = matcher()
    wrong, asked, right = [], [], 0
    for wanted in names(file):
        line = recipe_line(read_ingredients([wanted.name])[0])
        if line is None:
            continue
        await planner._async_match(line)
        product, sure = line.get("product"), line["confidence"] == "high"
        if sure and not wanted.is_right(product):
            wrong.append(f"{wanted.name}: {(product or {}).get('name')}")
        elif sure:
            right += 1
        elif any(wanted.is_right(p) for p in SHELF.values()):
            asked.append(wanted.name)
    assert not wrong, "\n".join(wrong)
    assert len(asked) <= asked_at_most * (right + len(asked)), "\n".join(asked)


def _nemlig_pool() -> dict[str, list[Any]]:
    """What Nemlig's search put up for each name of dinners_3 (live, 19 December 2026)."""
    raw = json.loads((CORPUS / "nemlig_pool.json").read_text(encoding="utf-8"))
    return {
        name: [
            make_product(
                90_000_000 + n * 10 + i,
                one,
                10.0,
                underline=small,
                department="",
                is_organic="øko" in one.lower(),
            )
            for i, (one, small) in enumerate(found)
        ]
        for n, (name, found) in enumerate(sorted(raw.items()))
    }


async def test_whole_lines_at_nemlig() -> None:
    """The fresh dinners again, among what Nemlig's search found for them (no shelf, no
    department): never sure and wrong."""
    pool, wrong, sure = _nemlig_pool(), [], 0
    for wanted in names("dinners_3.tsv"):
        item = read_ingredients([wanted.name])[0]
        line = recipe_line(item)
        if line is None or item["name"] not in pool:
            continue
        await matcher(pool[item["name"]])._async_match(line)
        if line["confidence"] == "high":
            sure += 1
            if not wanted.is_right(line["product"]):
                wrong.append(f"{wanted.name}: {line['product']['name']}")
    assert not wrong, "\n".join(wrong)
    assert sure >= 120


def _dinners(file: str) -> list[list[str]]:
    dinners: list[list[str]] = []
    for row in (CORPUS / file).read_text(encoding="utf-8").splitlines():
        if row.startswith("# "):
            dinners.append([])
        elif row and not row.startswith("#"):
            dinners[-1].append(row.split("\t")[0])
    return dinners


# dinners_2: 0.45 -> 0.49 (r3mad H3-4): "revet ost" was REVET HÅRD OST at "high"; it is asked now.
@pytest.mark.parametrize(("file", "at_most"), [("dinners.txt", 0.27), ("dinners_2.tsv", 0.49)])
async def test_products_to_choose_per_dinner(file: str, at_most: float) -> None:
    """A new family, without any choice remembered: how often a product is put up for them
    to say yes or no to. (What the recorded shelf has nothing of is not counted.)"""
    planner, pantry = matcher(), pantry_words(DEFAULT_SETTINGS["pantry"])
    dinners, asked = _dinners(file), []
    for dinner in dinners:
        for item in (one for text in dinner for one in read_ingredients([text])):
            if is_bought(item, pantry) and (line := recipe_line(item)):
                await planner._async_match(line)
                if line.get("product") and needs_review(line):
                    asked.append(item["name"])
    assert len(asked) <= at_most * len(dinners), asked


def test_other_shops_shelves() -> None:
    """Tea, sweets, drinks and cat food by an ingredient's plain name: not the ingredient,
    whether the shop says which aisle it is in or not."""
    for row in (CORPUS / "other_shops.tsv").read_text(encoding="utf-8").splitlines():
        if row.startswith("#"):
            continue
        name, called, print_, department, category, fits = row.split("\t")
        product = {"name": called, "underline": print_}
        shelf = {"department": department, "category": category}
        for one in ({**product, **shelf}, product):
            sure = gate.fits(name, one)[0]
            assert not sure or fits == "Y", (row, one is product)
            assert sure or fits == "N" or name == "lakrids", (row, gate.fits(name, one)[1])


@pytest.mark.parametrize(
    ("item", "name"),
    [
        ({"name": "løg", "amount": "2", "note": "rødt"}, "rødt løg"),
        ({"name": "tun", "amount": "1 dåse", "note": "i olie"}, "tun i olie"),
        ({"name": "tacosauce", "amount": "1 glas", "note": "medium"}, "tacosauce medium"),
        ({"name": "champignon", "amount": "2 dåser"}, "champignon på dåse"),
        ({"name": "ost", "amount": "4 skiver", "note": "cheddar"}, "cheddar ost"),
        ({"name": "kokosmælk", "amount": "1 dåse", "note": "light"}, "light kokosmælk"),
        # What says nothing of which one it is stays a note.
        ({"name": "løg", "amount": "2", "note": "finthakkede"}, "løg"),
        ({"name": "pasta", "amount": "400 g", "note": "fx penne"}, "pasta"),
        ({"name": "peberfrugter", "amount": "2", "note": "rød og gul"}, "peberfrugter"),
        ({"name": "hakkede tomater", "amount": "2 dåser"}, "hakkede tomater"),
    ],
)
def test_what_a_note_and_an_amount_say(item: dict[str, Any], name: str) -> None:
    assert gate.said(item) == name
    assert gate.said({**item, "name": gate.said(item)}) == name  # saying it twice adds nothing


def test_a_number_is_no_comma() -> None:
    [item] = read_ingredients(["2 dl yoghurt naturel 3,5 %"])
    assert item["name"] == "yoghurt naturel 3,5 %"
    [item] = read_ingredients(["800 g kolde, kogte kartofler"])
    assert item["name"] == "kartofler"


def test_whose_word_is_taken_for_a_recipes_product() -> None:
    """REMA's own recipes and what the family said: those. What Middagsro once suggested on
    a recipe is weighed as any other product (hvidløgsbrød -> BRØD)."""
    linked = {"name": "hvidløgsbrød", "amount": "1 pk", "product": {"id": 1, "name": "BRØD"}}
    for source, link, trusted in (
        ("rema", None, True),
        ("rema", {"by": "auto"}, False),
        ("web", None, False),
        ("web", {"by": "auto"}, False),
        ("web", {"by": "family"}, True),
    ):
        item = {**linked, **({"link": link} if link else {})}
        day: dict[str, Any] = {}
        recipe_to_day({"source": source, "ingredients": [item], "steps": []}, day)
        line = recipe_line(day["ingredients"][0])
        assert line is not None
        assert bool(line.get("trusted")) is trusted, (source, link)


@pytest.mark.parametrize(
    ("text", "amount", "name"),
    [
        ("1 lb ground beef", "454 g", "ground beef"),
        ("1 can chopped tomatoes", "1 dåse", "chopped tomatoes"),
        ("1 tbsp soy sauce", "1 spsk", "soy sauce"),
        ("2 cups heavy cream", "2 kopper", "heavy cream"),
        ("1 gl. rød pesto", "1 glas", "rød pesto"),
        ("1 stang vanilje", "1", "vaniljestænger"),
    ],
)
def test_units_of_other_recipes(text: str, amount: str, name: str) -> None:
    [item] = read_ingredients([text])
    assert (item["amount"], item["name"]) == (amount, name)


def test_an_offer_is_no_worse_egg() -> None:
    """An offer for barn eggs does not take the place of organic or free-range ones."""
    offer = "Skrabeæg M/L"
    assert gate.in_offer("æg", offer, instead_of="SKRABEÆG") == offer
    assert gate.in_offer("æg", offer, instead_of="FRILANDSÆG") is None
    assert gate.in_offer("æg", offer, instead_of="ØKOLOGISKE ÆG") is None
    assert gate.in_offer("æg", "Dava frilandsæg", instead_of="ØKOLOGISKE ÆG") is None
    unsalted = {"name": "LURPAK SMØR", "underline": "200 GR. / DANSK USALTET"}
    assert not gate.same(unsalted, "Lurpak smør")
    assert gate.same({**unsalted, "underline": "200 GR. / DANSK SALTET"}, "Lurpak smør")
