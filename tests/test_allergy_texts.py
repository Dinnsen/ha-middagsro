"""Allergies by the shop's own ingredient texts, the family's own words and the panel's
routes (allergens.py, declarations.py, safety.py). Every ingredient text here is made up in
the shape REMA writes them: HTML, the allergens in <b>, what it may have traces of last."""

from __future__ import annotations

from datetime import timedelta
from typing import Any
from unittest.mock import AsyncMock, MagicMock

from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.typing import WebSocketGenerator

from custom_components.middagsro import safety
from custom_components.middagsro.allergens import (
    HAS,
    MAY,
    NOTHING,
    declaration_text,
    judge,
    judge_declaration,
    label_parts,
)
from custom_components.middagsro.api import parse_declaration
from custom_components.middagsro.declarations import DAYS, Declarations
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from .conftest import make_plan

PESTO = (
    "Basilikum (35%), solsikkeolie, <b>cashewnødder</b>, <b>PARMESANOST</b> (<b>mælk</b>), "
    "hvidløg, salt.<br>Kan indeholde spor af andre <b>nødder</b> og <b>jordnødder</b>."
)
SAUCE = "Tomat (80%), løg, olivenolie, <b>selleri</b>, salt, sukker, oregano."
BREAD = (
    "<b>Hvede</b>mel, vand, <b>rug</b>kerner, gær, salt, glukosesirup (<b>hvede</b>)."
    "<br>Kan indeholde spor af <b>sesam</b>."
)


def test_reading_the_shops_html() -> None:
    """Bold stays as "**", a line for each <br>; nothing is no text."""
    text = declaration_text(PESTO)
    assert text.splitlines()[1] == "Kan indeholde spor af andre **nødder** og **jordnødder**."
    assert "**cashewnødder**" in text and "<" not in text
    assert declaration_text("") == declaration_text(None) == declaration_text("<br> ") == ""
    assert parse_declaration({"declaration": SAUCE}).startswith("Tomat (80%)")
    assert parse_declaration({"declaration": 5}) == parse_declaration("x") == ""


def test_what_the_text_says() -> None:
    """In it, maybe in it (traces), not named; and no whole text to go by."""
    pesto = declaration_text(PESTO)
    assert judge_declaration(pesto, "nuts") == (HAS, "cashewnødder")
    assert judge_declaration(pesto, "milk")[0] == HAS
    assert judge_declaration(pesto, "peanuts") == (MAY, "jordnødder")
    assert judge_declaration(pesto, "gluten") == (NOTHING, "")
    assert judge_declaration(pesto, "spicy") is None  # not an ingredient
    assert judge_declaration("Tomat, løg, salt …", "celery") is None  # cut short
    bread = declaration_text(BREAD)
    assert judge_declaration(bread, "gluten")[0] == HAS
    assert judge_declaration(bread, "sesame")[0] == MAY
    # The sugar made of wheat is no gluten; the wheat itself is.
    sugar = declaration_text("Glukosesirup (<b>hvede</b>), sukker.")
    assert judge_declaration(sugar, "gluten") == (NOTHING, "")


def test_pieces_for_the_panel() -> None:
    """The family's own are marked, the shop's bold kept."""
    parts = label_parts(declaration_text(PESTO), ["nuts"], ["hvidløg"])
    mine = [p["text"] for p in parts if p.get("mine")]
    assert "cashewnødder" in mine and "hvidløg" in " ".join(mine)
    assert parts[0]["text"].startswith("Basilikum (35%)") and not parts[0].get("mine")
    assert any(p.get("bold") and not p.get("mine") for p in parts)  # PARMESANOST: not theirs


def test_contents_for_a_family() -> None:
    """What the item sheet shows: has, may, not named; nothing for a product without."""
    settings = {"allergies": ["nuts", "gluten"], "allergies_other": "hvidløg"}
    said = safety.contents(declaration_text(PESTO), settings)
    assert said["has"] == ["nødder", "hvidløg"]
    assert said["no"] == ["gluten"]
    assert safety.contents("", settings) == {"parts": []}


def test_the_text_goes_before_the_name() -> None:
    """A pizza without cheese is one, by REMA's text; what the product is stays (LETMÆLK)."""
    settings = {"allergies": ["milk"]}
    pizza = {"name": "pizza", "product": {"id": 1, "name": "PIZZA MARINARA", "underline": ""}}
    declared = {"1": declaration_text("<b>Hvede</b>mel, tomat, olivenolie, oregano, salt.")}
    assert safety.look(pizza, settings, declared).why == ()
    assert safety.look(pizza, settings).why == ("mælkeallergi",)
    milk = {"name": "mælk", "product": {"id": 2, "name": "LETMÆLK 1,5%", "underline": ""}}
    assert safety.look(milk, settings, {"2": "Vand."}).why == ("mælkeallergi",)


def test_what_they_named_themselves_is_told_not_stopped() -> None:
    """Pesto added by the family itself: "Har nødder i", and nothing waits for a yes."""
    line: dict[str, Any] = {
        "name": "GRØN PESTO",
        "added": True,
        "product": {"id": 3, "name": "GRØN PESTO", "underline": "130 GR."},
    }
    safety.mark_line(line, {"allergies": ["nuts"]})
    assert not line.get("unsafe")
    assert line["has"] == ["nødder"]


def test_own_words() -> None:
    """Sentences, names in brackets and one letter wrong are read; a word not known is
    looked for as it is written, and the field says so."""
    own = safety.read_own("Allergisk over for kylling, kiwi (Mia) og rejer (kun den lille)")
    assert {"kylling", "kiwi", "rejer"} <= {*own.foods, *own.words}
    slip = safety.read_own("kyling")
    assert "kylling" in {*slip.foods, *slip.words}
    told = safety.told({"allergies_other": "kyling og blabla"})["allergies_other"]
    assert told["slips"] and told["slips"][0]["read"] == "kylling"
    assert told["words"] == ["blabla"]


def test_names_misspelt_and_written_apart() -> None:
    """One letter wrong, two words for one, and a cheese by its fat."""
    assert judge("Parmasan revet", "milk", product=True)[0] == HAS
    assert judge("spagetti", "gluten")[0] == HAS
    assert judge("Karry sauce Knorr", "gluten", product=True)[0] == HAS
    assert judge("Riberhus skiver 45+", "milk", product=True)[0] == HAS
    # Real words that only begin nearly like one: no.
    for word, rule in [("champignon", "sulphites"), ("cherrytomater", "sulphites"),
                       ("sandwich spread zesty cooking", "gluten"), ("pillede rejer", "meat"),
                       ("mørk øl", "fish"), ("Usvovlede tørrede abrikoser", "sulphites")]:  # fmt: skip
        assert judge(word, rule, product=True)[0] != HAS, word
    assert judge("mørk øl", "gluten")[0] == HAS


async def test_texts_kept_and_read_again(hass: HomeAssistant) -> None:
    """Read once, kept for two weeks, read again when the product is renamed."""
    known = Declarations(hass, "e")
    client = MagicMock()
    client.async_get_declarations = AsyncMock(return_value={1: declaration_text(PESTO), 2: ""})
    left = await known.async_read(client, [{"id": 1, "name": "PESTO"}, {"id": 2, "name": "ÆBLE"}])
    assert left == {} and set(known.texts) == {"1"}  # an apple has no text
    assert known.missing([{"id": 1, "name": "PESTO"}, {"id": 2, "name": "ÆBLE"}]) == {}
    assert known.missing([{"id": 1, "name": "PESTO M. NØDDER"}]) == {1: "PESTO M. NØDDER"}
    known.known["2"]["at"] = (dt_util.now() - timedelta(days=DAYS + 1)).isoformat()
    assert known.missing([{"id": 2, "name": "ÆBLE"}]) == {2: "ÆBLE"}
    client.async_get_declarations = AsyncMock(side_effect=TimeoutError)
    assert await known.async_read(client, [{"id": 4, "name": "X"}]) == {4: "X"}  # never stops


async def test_routes(
    hass: HomeAssistant,
    init_integration: MockConfigEntry,
    hass_ws_client: WebSocketGenerator,
    mock_client: MagicMock,
) -> None:
    """allergies/read, product/contents and day/keep, as the panel calls them."""
    client = await hass_ws_client(hass)
    asked = 0

    async def send(**msg: Any) -> Any:
        nonlocal asked
        asked += 1
        await client.send_json({"id": asked, **msg})
        answer: dict[str, Any] = await client.receive_json()
        return answer["result"] if answer["success"] else answer["error"]

    read = await send(type="middagsro/allergies/read", allergies=["nuts"], allergies_other="kyling")
    assert "nødder" in read["checks"] and read["allergies_other"]["slips"]
    mock_client.async_get_declarations = AsyncMock(return_value={7: declaration_text(PESTO)})
    data = init_integration.runtime_data
    await data.store.async_set_settings({**data.store.settings, "allergies": ["nuts"]})
    said = await send(type="middagsro/product/contents", product_id=7, name="PESTO")
    assert said["has"] == ["nødder"] and said["parts"]
    mock_client.async_get_declarations = AsyncMock(return_value={})
    assert await send(type="middagsro/product/contents", product_id=8) == {"parts": []}
    plan = make_plan("p", start=dt_util.now().date().isoformat())
    plan["days"][0]["ingredients"].append({"name": "pesto", "amount": "1 glas"})
    data.store.plans = [plan]
    await data.store.async_save()
    assert plan["days"][0]["unsafe"][0]["why"] == "nøddeallergi"
    date = plan["days"][0]["date"]
    dish = plan["days"][0]["dish"]
    # r4mad S5: a yes names the dish it was given to (an old page, or another dish: refused).
    old = await send(type="middagsro/day/keep", plan_id="p", date=date, why=["nøddeallergi"])
    assert "Genindlæs" in old["message"], old
    other = await send(
        type="middagsro/day/keep", plan_id="p", date=date, why=["nøddeallergi"], dish="Lasagne"
    )
    assert "Lasagne" in other["message"] and plan["days"][0].get("unsafe"), other
    kept = await send(
        type="middagsro/day/keep", plan_id="p", date=date, why=["nøddeallergi"], dish=dish
    )
    assert "unsafe" not in kept["days"][0]
    back = await send(type="middagsro/day/keep", plan_id="p", date=date, why=[])
    assert back["days"][0]["unsafe"][0]["why"] == "nøddeallergi"
