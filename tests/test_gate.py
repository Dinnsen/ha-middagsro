"""No wrong product is bought without asking (gate.py), whatever put it on the line.

The names are judged on REMA's shelf (shelf.py), against labels written before they were
run. The sets differ: ``names_attack`` was made to mislead, ``heldout_*`` is how recipes
write, ``plans`` the planner's own lists. All of them: never a wrong product at "high".
"""

from __future__ import annotations

import ast
import pathlib
from typing import Any

import pytest

from custom_components.middagsro import gate, links
from custom_components.middagsro.api import Offer, RemaError
from custom_components.middagsro.matching import needs_review
from custom_components.middagsro.words import _uses_item, ingredient_name

from .conftest import make_product
from .shelf import CORPUS, SHELF, match, matcher, names

COMPONENT = pathlib.Path(__file__).parent.parent / "custom_components" / "middagsro"


# ------------------------------------------------------------------ the name sets


@pytest.mark.parametrize("table", [True, False], ids=["with_table", "text_only"])
@pytest.mark.parametrize(
    ("file", "asked_at_most"),
    [
        ("names_attack.tsv", 0.06),
        ("heldout_1.tsv", 0.05),
        ("heldout_2.tsv", 0.05),
        ("heldout_3.tsv", 0.05),
        ("heldout_4.tsv", 0.08),
    ],
)
async def test_never_sure_and_wrong(
    file: str, asked_at_most: float, table: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Every name gets the right product, or a question; few right ones are asked about."""
    if not table:
        monkeypatch.setattr(links, "LINKS", {})
    planner = matcher()
    wrong, asked, right = [], [], 0
    for name in names(file):
        line = await match(planner, name.name)
        product = (line or {}).get("product")
        if line is None or not product:
            assert line is None or line["confidence"] != "high", name.name
            continue
        sure = line["confidence"] == "high"
        if name.is_right(product):
            right += 1
            if not sure:
                asked.append(name.name)
        elif sure:
            wrong.append(f"{name.name}: {product['name']} / {product['underline']}")
    assert not wrong, "\n".join(wrong)
    assert len(asked) <= asked_at_most * right, "\n".join(asked)


def _plans() -> list[list[str]]:
    rows = (CORPUS / "plans.tsv").read_text(encoding="utf-8").splitlines()
    return [row.split("\t") for row in rows if not row.startswith("#")]


@pytest.mark.parametrize("plan", _plans(), ids=lambda plan: plan[0])
async def test_a_plan_asks_two_questions_at_most(plan: list[str]) -> None:
    planner = matcher()
    asked = []
    for name in plan:
        line = await match(planner, name, recipe=None)
        assert line is not None
        if needs_review(line):
            asked.append(name)
    assert len(asked) <= 2, asked
    # One search for most, none for what the shared table knows: never more than a few each.
    assert len(planner.client.searches) <= 1.5 * len(plan)


def test_the_recipes_own_products() -> None:
    """What REMA's recipe pages name themselves is asked about only when it really is
    something else (BRØD for pitabrød), one in fifteen at most."""
    rows = [
        row.split("\t")
        for row in (CORPUS / "rema_links.tsv").read_text(encoding="utf-8").splitlines()
        if not row.startswith("#")
    ]
    no = [
        (name, SHELF[int(number)].name)
        for name, number in rows
        if not gate.fits(name, SHELF[int(number)], chosen=True)[0]
    ]
    assert ("pitabrød", "BRØD") in no
    assert len(no) <= len(rows) / 15, no


def test_the_shared_table_passes_the_gate() -> None:
    """What the table says a name is, its words say too - or the family is asked."""
    by_name = links.LINKS["rema"]
    asked = [
        name
        for name, ids in by_name.items()
        if not any(i in SHELF and gate.fits(name, SHELF[i])[0] for i in ids)
    ]
    assert set(asked) <= {
        "ost",
        "pizza",
        "rød chili",
        "salt og peber",
        "frossen spinat",
        "chiliflager",
    }


# ------------------------------------------------------------------ the rules, one by one


def product(name: str, underline: str = "", shelf: str = "", **extra: Any) -> dict[str, Any]:
    department, _, category = shelf.partition(": ")
    return {
        "name": name, "underline": underline, "department": department, "category": category, **extra,
    }  # fmt: skip


VEG = "Frugt & grønt: Grov grønt"
JAR = "Kolonial: Konserves & survarer"
MEAT = "Kød, fisk & fjerkræ: Hakket kød"


@pytest.mark.parametrize(
    ("name", "bought"),
    [
        ("ymer", product("YMERDRYS", "375 GR. / STRUER")),
        ("græskar", product("GRÆSKARKERNER", "90 GR.")),
        ("jordbær", product("JORDBÆRMARMELADE", "800 GR. / REMA 1000")),
        ("hakket oksekød", product("HK. OKSEKØD, 35% GRØNT", "400 GR. / REMA 1000", MEAT)),
        ("hakket oksekød 4-7%", product("HK. OKSEKØD 8-12%", "400 GR. / REMA 1000", MEAT)),
        ("hakket oksekød 8-12%", product("HK. OKSEKØD", "400 GR. / REMA 1000", MEAT)),
        ("hakket oksekød", product("ØKO HK. GRIS & OKSE", "400 GR. / FRILAND", MEAT)),
        ("fløde", product("MADLAVNINGSFLØDE 8%", "250 ML.", "Mejeri: Fløde m.v.")),
        ("kyllingebryst", product("KYLLINGEBRYST I TERN", "250 GR. / REMA 1000")),
        ("kyllingebryst", product("KYLLINGEBRYST", "120 GR. / REMA 1000", "Køl: Pålæg")),
        ("parmaskinke", product("KOGT SKINKE", "140 GR. / REMA 1000", "Køl: Pålæg")),
        ("rucola", product("COCA COLA", "1.5 LTR.", "Drikkevarer: Sodavand")),
        ("fuldkornstortilla", product("TORTILLAS HVEDE", "370 GR. / TEX MEX")),
        ("pasta", product("SPAGHETTI FULDKORN", "500 GR. / REMA 1000")),
        ("rødbeder", product("RØDBEDER", "480 GR. / REMA 1000", JAR)),
        ("friske ærter", product("ÆRTER", "400 GR.", "Frost: Grøntsager, frugt & bær")),
        ("frosne ærter", product("ÆRTER", "265 GR. / BONDUELLE", JAR)),
        ("citron", product("CITRON", "1 LTR. / CHEASY, YOGHURT", "Mejeri: Yoghurt m.v.")),
        ("blåbær", product("BLÅBÆR", "750 GR. / ALPRO SOYA", "Mejeri: Yoghurt m.v.")),
        ("mandler", product("MANDLER", "150 GR. / REMA 1000 RISTET&SALTET")),
        ("hakkede tomater", product("HAKKEDE TOMATER", "400 GR. / REMA 1000 M/HVIDLØG", JAR)),
        ("rød peberfrugt", product("GUL/ORANGE PEBER", "2 STK.", VEG)),
        ("kokosyoghurt", product("NATUREL YOGHURT", "1 KG. / KLØVER")),
        ("kalkunbacon", product("BACON I SKIVER", "150 GR. / REMA 1000")),
        ("glutenfri pasta", product("PASTA SKRUER", "500 GR. / REMA 1000")),
        ("pølser uden svinekød", product("HOTDOG PØLSER", "375 GR. / FRILANDSGRIS")),
        ("økologiske æg", product("FRILANDSÆG", "6 STK. / STR. M/L", "Mejeri: Æg")),
        ("ris eller pasta", product("PARBOILED RIS", "1 KG. / REMA 1000")),
        ("ost", product("ML SKIVEOST 45+", "300 GR. / REMA 1000", "Ost m.v.: Skiveskåret")),
        ("pillet kylling", product("HEL KYLLING", "1350 GR. / REMA 1000")),
        ("halve kyllinger", product("HEL KYLLING", "1350 GR. / REMA 1000")),
        ("fløde til madlavning 8%", product("PISKEFLØDE 36% FEDT", "0.5 LTR.")),
        ("hele spidskommen", product("STØDT SPIDSKOMMEN", "35 GR. / REMA 1000")),
        ("brede risnudler", product("RISNUDLER", "400 GR.")),
        ("mangotern", product("TØRRET MANGO", "100 GR.")),
        ("røget bacon i tern", product("BACON I SKIVER", "150 GR. / REMA 1000")),
        ("mandelis", product("MANDLER", "200 GR. / REMA 1000")),
        ("chokolademælk", product("MÆLKECHOKOLADE", "100 GR. / REMA 1000")),
        ("frisk pasta", product("PASTA SKRUER", "500 GR. / REMA 1000")),
        ("bladselleri", product("DANSKE SELLERI", "1 KG. / DANMARK KL. 1", VEG)),
        ("selleri", product("BLADSELLERI", "1 STK. / DANMARK KL. 1", VEG)),
        ("cremefraichedressing", product("CREME FRAICHE 18%", "500 ML.")),
        ("ananas", product("ANANASRINGE", "340 GR. / REMA 1000", JAR)),
        ("tacosauce medium", product("TACOSAUCE, HOT", "230 GR. / TEX MEX")),
        ("stangselleri", product("ØKO. SELLERI", "1 STK. / DANMARK KL. 1", VEG)),
        ("chiliflager", product("STØDT CHILI", "70 GR. / REMA 1000")),
        ("frisk pasta", product("PASTA PENNE", "500 GR.")),
        ("1 grøn chili", product("CHILI MIX", "70 GR.", VEG)),
        ("ris til risotto", product("PARBOILED RIS", "1 KG. / REMA 1000")),
        ("revet skæreost", product("REVET HÅRD OST", "100 GR. / AMBROSI, ITALIENSK")),
        ("flade bønner", product("BØNNER", "250 GR.", VEG)),
        ("udblødte kikærter", product("KIKÆRTER", "240 GR. / REMA 1000", JAR)),
        ("grove wraps", product("TORTILLAS HVEDE", "370 GR. / TEX MEX")),
        ("kæmperejer", product("EKSTRA STORE REJER", "200 GR. / REMA 1000, GRØNLANDSKE")),
        ("glasnudler", product("RISNUDLER", "200 GR. / REMA 1000")),
        ("parmesan", product("GRANA PADANO", "200 GR. / AMBROSI")),
        ("bouillon", product("HØNSEBOUILLON", "100 GR. / REMA 1000")),
        ("røde pølser", product("HOTDOG PØLSER", "500 GR. / REMA 1000")),
        ("honningmelon", product("CANTALOUPE MELON", "1 STK.", VEG)),
        ("durumbrød", product("BRØD", "500 GR. / NAPOLI", "Brød & Bavinchi: Brød")),
        ("havsalt", product("SALT M/ JOD", "1 KG. / SALINA, FINT")),
        ("magert hakket oksekød", product("HK. OKSEKØD 15-18%", "400 GR. / REMA 1000", MEAT)),
        ("smørbar", product("SMØRBAR", "200 GR. / NATURLI', ØKOLOGISK")),
        # Fresh set dinners_3 and planer1 (19 December 2026)
        ("stødt ingefær", product("ØKO. INGEFÆR", "200 GR. / LAND/KL.: SE VAREN", VEG)),
        ("ingefær", product("INGEFÆR STØDT", "30 GR. / SANTA MARIA", "Kolonial: Krydderier")),
        ("frisk gurkemeje", product("STØDT GURKEMEJE", "40 GR. / REMA 1000", "Kolonial: Krydderier")),
        ("frisk oregano", product("Oregano", "30 G / KRYDDERISPECIALISTEN")),
        ("glaskartofler", product("KARTOFLER", "2 KG. / DANMARK", "Frugt & grønt")),
        ("kruspersille", product("Persille bredbladet", "1 BDT")),
        ("babyspinat", product("Spinat", "250 G")),
        ("tacosauce medium", product("TACOSAUCE, HOT", "230 GR. / TEX MEX")),
        ("rødvin", product("Faina Vinho Blanco", "PORTUGAL / 1 L BRIK / HVIDVIN")),
    ],
)  # fmt: skip
def test_is_not_it(name: str, bought: dict[str, Any]) -> None:
    sure, why = gate.fits(name, bought)
    assert not sure
    assert why


@pytest.mark.parametrize(
    ("name", "bought"),
    [
        ("hakket oksekød", product("HK. OKSEKØD 8-12%", "400 GR. / REMA 1000", MEAT)),
        ("Oksekød, hakket ca. 10% fedt", product("HK. OKSEKØD 8-12%", "400 GR.", MEAT)),
        ("fløde 38%", product("PISKEFLØDE 36%", "0.5 LTR. / KAROLINES KØKKEN")),
        ("kyllingebryst i strimler", product("KYLLINGEBRYSTFILET", "450 GR. / REMA 1000")),
        ("løg, i både", product("ØKO. LØG GRAM SLOT", "750 GR. / DANMARK KL. 1", VEG)),
        ("2 fed presset hvidløg", product("HVIDLØG I NET", "90 GR.", VEG)),
        ("rød peberfrugt", product("RØD PEBER", "1 STK. / SPANIEN KL. 1", VEG)),
        ("peberfrugt", product("ØKO. PEBER", "1 STK.", VEG)),
        ("svinemørbrad", product("MØRBRAD 500-700G", "500 GR. / FRILANDSGRIS")),
        ("svinekoteletter", product("KOTELETTER", "400 GR.", "Kød, fisk & fjerkræ: Gris")),
        ("creme fraiche 9%", product("FRAICHE 9%", "500 GR. / REMA 1000")),
        ("magert hakket oksekød", product("HK. OKSEKØD 4-7%", "350 GR. / REMA 1000", MEAT)),
        ("ris til servering", product("PARBOILED RIS", "1 KG. / REMA 1000")),
        ("udbenede kyllingelår", product("KYLLINGELÅRFILET", "400 GR. / REMA 1000")),
        ("skrabeæg", product("FRILANDSÆG", "6 STK. / STR. M/L")),
        ("frilandsæg", product("ØKOLOGISKE ÆG", "8 STK. / REMA 1000 STR. M/L")),
        ("parmesan", product("PARMIGIANO REGGIANO", "200 GR. / AMBROSI, PARMESAN")),
        ("bouillon", product("GRØNTSAGSBOUILLON", "100 GR. / REMA 1000")),
        ("melon", product("CANTALOUPE MELON", "1 STK.", VEG)),
        ("wraps", product("TORTILLAS HVEDE", "370 GR. / TEX MEX")),
        ("grove pitabrød", product("FULDKORNS PITABRØD", "375 GR. / REMA 1000")),
        ("kylling i tern", product("KYLLINGEBRYST I TERN", "250 GR. / REMA 1000")),
        ("plantesmør", product("SMØRBAR BLOK", "200 GR. / NATURLI', ØKOLOGISK")),
        ("champingon", product("CHAMPIGNON", "250 GR. / DANMARK. KL. 1", VEG)),
        ("tomat pasta", product("TOMATPURÉ", "200 GR. / REMA 1000", JAR)),
        ("glutenfri rasp", product("RASP", "250 GR. / AF RISMEL")),
        ("laktosefri mælk", product("LETMÆLK 1,5%", "1 LTR.", labels=["Laktose fri"])),
        ("chorizo i skiver", product("SPANSK CHORIZO", "80 GR. / TAGA, SLICE", "Køl: Pålæg")),
        ("stødt ingefær", product("INGEFÆR STØDT", "30 GR.", "Kolonial: Krydderier")),
        ("gurkemeje", product("STØDT GURKEMEJE", "40 GR. / REMA 1000", "Kolonial: Krydderier")),
        ("tørret oregano", product("Oregano", "30 G / KRYDDERISPECIALISTEN")),
        ("spinat", product("BABYSPINAT", "100 GR. / REMA 1000")),
        ("babyspinat", product("Babyspinat øko.", "100 G / SKYLLET OG KLAR TIL BRUG")),
        ("løg", product("Løg Zittauer", "1 KG")),
        ("æggeblommer", product("Æggeblommer", "150 G / PASTEURISEREDE / DANÆG")),
        ("oksekød i grove tern", product("Oksekød i tern", "475-525 G / IRISH NATURE")),
        ("hvidvin", product("Faina Vinho Blanco", "PORTUGAL / 1 L BRIK / HVIDVIN")),
        ("gul karry", product("KARRY PULVER", "90 GR. / REMA 1000")),
    ],
)
def test_is_it(name: str, bought: dict[str, Any]) -> None:
    assert gate.fits(name, bought) == (True, "")


def test_only_the_gate_says_high() -> None:
    """No other module makes a line sure."""
    for path in COMPONENT.glob("*.py"):
        if path.name == "gate.py":
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            made: list[ast.AST] = []
            if isinstance(node, ast.Assign):
                made = [
                    node.value
                    for target in node.targets
                    if isinstance(target, ast.Subscript) and "confidence" in ast.unparse(target)
                ]
            elif isinstance(node, ast.keyword) and node.arg == "confidence":
                made = [node.value]
            assert not any("'high'" in ast.unparse(value) for value in made), path.name


# ------------------------------------------------------------------ every route


async def test_a_recipes_own_product() -> None:
    """Taken as it is, unless it is another thing or breaks the family's rules."""
    bread = make_product(60130, "BRØD", 16.79, underline="500 GR. / NAPOLI")
    pita = make_product(46340, "PITABRØD", 12.0, underline="375 GR. / REMA 1000")
    line = await match(matcher([bread, pita]), "Pitabrød", product_id=60130)
    assert line is not None
    assert (line["product"]["id"], line["confidence"]) == (46340, "high")
    line = await match(matcher([bread]), "Pitabrød", product_id=60130)
    assert line is not None
    assert (line["product"]["id"], line["confidence"]) == (60130, "medium")

    milk = make_product(1, "LETMÆLK 1,5%", 11.0, underline="1 LTR.", department="Mejeri")
    organic = make_product(2, "LETMÆLK 1,5%", 14.0, underline="1 LTR. / ØKOLOGISK", is_organic=True,
                           department="Mejeri")  # fmt: skip
    for shelf, bought, sure in (([milk, organic], 2, "high"), ([milk], 1, "low")):
        line = await match(matcher(shelf, milk_organic=True), "Mælk", product_id=1)
        assert line is not None
        assert (line["product"]["id"], line["confidence"]) == (bought, sure)
    line = await match(matcher([milk, organic]), "Mælk", product_id=1)
    assert line is not None
    assert (line["product"]["id"], line["confidence"]) == (1, "high")


async def test_what_the_family_said_is_for_that_name() -> None:
    """Chosen for "hakket oksekød 8-12%": that, whatever its words; no other name."""
    mixed = make_product(400466, "HK. OKSEKØD, 35% GRØNT", 29.95, underline="400 GR.")
    lean = make_product(400167, "HK. OKSEKØD 4-7%", 49.95, underline="400 GR.")
    plain = make_product(400171, "HK. OKSEKØD 8-12%", 39.95, underline="400 GR.")
    planner = matcher([mixed, lean, plain])
    await planner.store.async_remember_choice(
        "hakket oksekød 8-12%", planner.shop, 400466, mixed.name
    )
    line = await match(planner, "Hakket oksekød 8-12%", recipe=None)
    assert line is not None
    assert (line["product"]["id"], line["confidence"], line["remembered"]) == (400466, "high", True)
    for name, bought in (("Hakket oksekød 4-7%", 400167), ("Hakket oksekød", 400171)):
        line = await match(planner, name, recipe=None)
        assert line is not None
        assert (line["product"]["id"], line["confidence"]) == (bought, "high")
        assert "remembered" not in line


async def test_old_choices_for_the_whole_kind() -> None:
    """Choices from before names had their %: used where they fit, else asked about once,
    the old choice first; never dropped without a word."""
    mixed = make_product(400466, "HK. OKSEKØD, 35% GRØNT", 29.95, underline="400 GR.")
    plain = make_product(400176, "HK. OKSEKØD 15-18%", 39.95, underline="400 GR.")
    key = "REMA 1000|hakket oksekød"
    planner = matcher([mixed, plain])
    planner.store.choices[key] = {"product_id": 400176, "name": plain.name, "rejected": [400466]}
    line = await match(planner, "Hakket oksekød 15-18%", recipe=None)
    assert line is not None
    assert (line["product"]["id"], line["confidence"]) == (400176, "high")
    # The other way round: the mix was chosen once, the plain one replaced.
    planner.store.choices[key] = {"product_id": 400466, "name": mixed.name, "rejected": [400176]}
    line = await match(planner, "Hakket oksekød 15-18%", recipe=None)
    assert line is not None
    assert (line["product"]["id"], line["confidence"]) == (400466, "medium")
    assert line["note"].startswith("I plejer")
    assert [a["id"] for a in line["alternatives"]] == [400176]
    await planner.store.async_remember_choice(
        "hakket oksekød 15-18%", planner.shop, 400176, plain.name
    )
    line = await match(planner, "Hakket oksekød 15-18%", recipe=None)
    assert line is not None
    assert (line["product"]["id"], line["confidence"]) == (400176, "high")  # and never again
    planner = matcher([mixed])
    planner.store.choices[key] = {"product_id": 400466, "name": mixed.name, "rejected": []}
    line = await match(planner, "Hakket oksekød", recipe=None)
    assert line is not None
    assert line["confidence"] != "high"
    # Answered for the name itself: that counts from then on, and the old one is gone.
    await planner.store.async_remember_choice("hakket oksekød", planner.shop, 400466, mixed.name)
    assert planner.store.choices[key]["exact"] is True
    line = await match(planner, "Hakket oksekød", recipe=None)
    assert line is not None
    assert line["confidence"] == "high"


async def test_either_offers_both() -> None:
    line = await match(matcher(), "Rød eller gul peberfrugt", recipe=None)
    assert line is not None
    assert line["confidence"] == "medium"
    assert needs_review(line)
    offered = [line["product"]["name"], *(a["name"] for a in line["alternatives"])]
    assert any("RØD" in n for n in offered)
    assert any("GUL" in n for n in offered)
    assert gate.options("hakket okse- eller svinekød") == ["hakket oksekød", "hakket svinekød"]
    assert gate.options("kyllinge- eller grøntsagsbouillon")[0].startswith("kyllinge")
    assert gate.options("pasta") == ["pasta"]


async def test_a_failed_search_is_not_sure() -> None:
    planner = matcher()

    async def down(*_: Any, **__: Any) -> Any:
        raise RemaError("nede")

    planner.client.async_search_products = down
    line = await match(planner, "Galangarod", recipe=None)
    assert line is not None
    assert (line["product"], line["confidence"]) == (None, "low")
    assert line["note"].endswith("svarede ikke")


async def test_a_weekly_item_is_what_it_is_called() -> None:
    """Without its own product: the one called so, never just the first hit."""
    filter_ = make_product(1, "KAFFEFILTRE", 10.0, underline="100 STK.", department="Husholdning")
    coffee = make_product(2, "KAFFE", 40.0, underline="400 GR.", department="Drikkevarer")
    for shelf, bought in (([filter_, coffee], 2), ([filter_], None)):
        line = await match(matcher(shelf), "Kaffe", must_have=True, amount=2, recipe=None)
        assert line is not None
        assert (line["product"] or {}).get("id") == bought
    assert line["note"] == "Ingen vare fundet – skrives på listen, som den står"


async def test_the_family_must_have_it_gluten_free() -> None:
    """The plain name, in a family without gluten: only a free one is sure."""
    pasta = make_product(1, "PASTA SKRUER", 6.0, underline="500 GR. / REMA 1000")
    free = make_product(2, "GLUTENFRI PASTA SKRUER", 20.0, underline="400 GR.")
    for shelf, sure in (([pasta, free], True), ([pasta], False)):
        line = await match(matcher(shelf, allergies=["gluten"]), "Pasta", recipe=None)
        assert line is not None
        assert (line["confidence"] == "high") is sure
        assert not sure or line["product"]["id"] == 2
    line = await match(matcher([free, pasta]), "Pasta", recipe=None)
    assert line is not None
    assert line["product"]["id"] == 1  # not for those who don't need it


# ------------------------------------------------------------------ offers


@pytest.mark.parametrize(
    ("name", "heading", "bought", "fits"),
    [
        ("hakket oksekød", "REMA 1000 Hakket dansk oksekød med grønt", "", False),
        ("hakket oksekød", "REMA 1000 Hakket oksekød 15-18%", "HK. OKSEKØD 8-12%", False),
        ("hakket oksekød", "REMA 1000 Hakket oksekød 8-12%", "HK. OKSEKØD 8-12%", True),
        ("hakket svinekød", "Hakket grise- og kalvekød", "HK. GRISEKØD 8-12%", False),
        ("fløde", "Karolines Køkken madlavningsfløde 8%", "PISKEFLØDE 36%", False),
        ("cocktailpølser", "REMA 1000 Leverpostej eller spegepølse", "COCKTAILPØLSER", False),
        ("rejer", "Grønlandske rejer i lage", "VANNAMEI REJER RÅ", False),
        ("syltede rødløg", "Rødløg", "Z SYLTEDE RØDLØG", False),
        ("rødkål", "Beauvais rødkål", "RØDKÅL", False),
        ("laks", "Fersk eller røget laks", "LAKSEFILETER", True),
        ("kyllingebryst", "Kyllingebrystfilet eller hakket oksekød 8-12%", "KYLLINGEBRYSTFILET", True),
    ],
)  # fmt: skip
def test_an_offer_is_the_same_thing(name: str, heading: str, bought: str, fits: bool) -> None:
    assert (gate.in_offer(name, heading, "400 g", bought) is not None) is fits


async def test_an_offers_product_must_be_the_line() -> None:
    """The offer's heading fits, what it covers does not: the line's own thing is bought."""
    diced = make_product(404926, "KYLLINGEBRYST I TERN", 34.95, underline="250 GR. / REMA 1000")
    filet = make_product(404995, "KYLLINGEBRYSTFILET", 39.95, underline="450 GR. / REMA 1000")
    offer = Offer(
        id="o", heading="REMA 1000 Kyllingebrystfilet", description=None, price=25.0,
        pre_price=None, quantity="280 g", valid_from=None, valid_to=None, product_ids=(404926,),
    )  # fmt: skip
    planner = matcher([diced, filet])
    line = planner_line("Kyllingebryst")
    await planner._async_match_on_day(line, None, offer)
    assert (line["product"]["id"], line["confidence"]) == (404995, "high")
    assert line["offer_missed"] is True


def planner_line(name: str) -> dict[str, Any]:
    return {"name": name, "search": name.lower(), "amount": 400, "unit": "g", "category": "Kød"}


# ------------------------------------------------------------------ in the house


@pytest.mark.parametrize(
    ("item", "name", "is_it"),
    [
        ("peber", "rød peber", False), ("peber", "citronpeber", False), ("peber", "friskkværnet peber", True),
        ("smør", "jordnøddesmør", False), ("smør", "laktosefrit smør", False), ("smør", "smør til stegning", True),
        ("mel", "majsmel", False), ("mel", "glutenfrit mel", False), ("mel", "hvedemel", True),
        ("olie", "soltørrede tomater i olie", False), ("olie", "chiliolie", False), ("olie", "neutral olie", True),
        ("salt", "bacon med mindre salt", False), ("salt", "salt og friskkværnet peber", True),
        ("eddike", "rødvin", False), ("eddike", "risvineddike", True), ("sukker", "ketchup uden sukker", False),
    ],
)  # fmt: skip
def test_basic_items_by_their_exact_name(item: str, name: str, is_it: bool) -> None:
    assert _uses_item(item, name) is is_it


def test_a_recipes_note_says_which_one() -> None:
    assert ingredient_name("pasta (gerne glutenfri)") == "pasta (glutenfri)"
    assert ingredient_name("rejer (pillede, i lage)") == "rejer (i lage)"
    assert ingredient_name("fløde (gerne 38%)") == "fløde (38%)"
    assert ingredient_name("Oksekød (i strimler)") == "Oksekød (i strimler)"
    assert ingredient_name("lime, saften herfra (eller citron)") == "lime"
    assert ingredient_name("kolde, kogte ris").endswith("ris")
