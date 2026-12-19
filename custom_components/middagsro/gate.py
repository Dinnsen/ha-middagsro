"""May a product be bought without asking? The one place that says so.

:func:`settle` is called last, on the finished line, whatever put the product there: the
shared table, a choice from before, a recipe, an offer, a search, the AI or another shop.
Only there does a line's ``confidence`` become "high".

:func:`fits` compares the ingredient's own words with the product's, part by part
(lexicon.py takes them apart), and both ways round:

* every part and percentage the ingredient says must be on the product - unless it is
  something done at home ("finthakket" of an onion) or goes without saying;
* the product must not say anything that makes it another thing: GRÆSKARKERNER is no
  græskar, "OKSEKØD, 35% GRØNT" no oksekød - unless it is the usual kind of it
  (LETMÆLK for mælk) or says nothing about what it is (where from, who made it);
* the shelf must fit: fresh, frozen or from a jar, food and not a drink named by taste.

When in doubt the family is asked. What they said a product is, under exactly this name,
is right whatever the words say. The tables are reviewed by hand; a needless question or a
wrong product is fixed there. Everything is pure: no Home Assistant, no network.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from functools import lru_cache
import re
from typing import Any

from .ingredients import (
    CANNED,
    COLD_CUTS,
    FRUIT,
    HERB,
    NEVER_KINDS,
    NUTS,
    PASTA,
    VEG,
    made_of,
    product_kinds,
    spec_for,
)
from .lexicon import BRANDS, FORMS, HOME, PLAIN, THINGS, is_known, parts, split, words_of
from .words import ingredient_name

# ------------------------------------------------------------------ the reviewed tables


def _set(words: str) -> frozenset[str]:
    return frozenset(words.split())


_MEAT = _set("okse gris kalv lam kylling kalkun and høne gås vildsvin hjort dådyr kanin kød")
_FISH = _set(
    "laks ørred torsk sej mørksej rødspætte kuller kulmule helleflynder hellefisk havkat hoki pangasius "
    "fisk makrel tun"
)
_CHEESE = _set(
    "parmesan pecorino mozzarella feta cheddar emmentaler gouda havarti danbo samsøost gruyere brie "
    "camembert gorgonzola manchego halloumi gedeost flødeost hytteost smøreost grana rygeost skimmelost mascarpone ricotta burrata"
)
_BEANS = _set("bønne kidneybønne butterbønne hestebønne sojabønne kikært linse")
_NUTS = _set(
    "mandel cashew valnød hasselnød pistacie pekannød paranød pinjekerne solsikkekerne græskarkerne nød"
)
_SPICES = _set(
    "paprika karry garam masala spidskommen kommen kanel kardemomme nellike muskatnød allehånde anis "
    "stjerneanis gurkemeje ingefær koriander peber cayennepeber sennepsfrø fennikelfrø"
)
_FRESH_TOO = _set("ingefær koriander")  # a spice that is a root or a herb too, and mostly meant so
_HOW_MADE = frozenset({"pasteuriseret", "friland"})  # says how, not what: never another thing
_FRESH = frozenset({"frugt & grønt"})  # departments where a jar is not
_DRIED = _set("stødt pulver tørret krydderi")  # how one of those says it is the spice
_HERBS = _set(
    "persille basilikum koriander dild timian rosmarin oregano mynte salvie estragon merian purløg laurbær kørvel"
)
_VEG = _set(
    "løg rødløg hvidløg forårsløg skalotteløg porre purløg kartoffel bagekartoffel sødkartoffel gulerod minigulerod "
    "pastinak persillerod selleri rødbede jordskok majroe radise peberrod kålrabi glaskål hvidkål rødkål spidskål blomkål "
    "grønkål rosenkål savoykål kinakål palmekål kål pakchoi broccoli spinat rucola salat iceberg hjertesalat romaine agurk "
    "tomat cherrytomat blommetomat bøftomat peberfrugt snackpeber spidspeber chili squash aubergine græskar hokkaido "
    "butternut champignon portobello svamp majs ært sukkerært bønne avocado asparges fennikel ingefær citrongræs citron "
    "lime appelsin æble pære banan ananas mango melon drue blomme jordbær hindbær blåbær"
)
_BERRIES = _set("jordbær hindbær blåbær brombær solbær tranebær ribs kirsebær bær")
_WHEAT = _set(
    "pasta spaghetti penne skrue lasagne pita naan wrap brød rugbrød bolle tortilla pita toast baguette mel rasp dej tærte pizza burger "
    "nudel"
)
_COLD = _set(
    "skinke parma serrano prosciutto pancetta bresaola hamburgerryg spegepølse salami chorizo pepperoni rullepølse "
    "leverpostej postej pate pålæg landskinke sylte sandwich"
)
_ORIGINS = _set("italiensk græsk spansk fransk tysk mexicansk asiatisk japansk thai tyrkisk")

# A part of a label that says a broader one too: penne is pasta, RAPSOLIE olie.
_IS = {
    **dict.fromkeys(
        ["spaghetti", "penne", "skrue", "farfalle", "makaroni", "tagliatelle", "tagliolini", "fettuccine", "linguine", "pappardelle", "rigatoni", "orzo", "tortellini", "tortelloni", "ravioli", "lasagne", "gnocchi"], ("pasta",)),
    **dict.fromkeys(["rugbrød", "toast", "franskbrød", "hotdogbrød", "knækbrød", "madbrød", "fladbrød", "hvidløgsbrød"], ("brød",)),
    **dict.fromkeys(["iceberg", "hjertesalat", "romaine", "feldsalat", "rucola", "julesalat", "radicchio", "lollo"], ("salat",)),
    **dict.fromkeys(["rapsolie", "solsikkeolie", "vindruekerneolie", "olivenolie", "sesamolie", "majsolie", "kokosolie", "trøffelolie"], ("olie", "fedtstof")),
    **dict.fromkeys(["laks", "ørred", "torsk", "sej", "mørksej", "rødspætte", "kuller", "kulmule", "hoki", "helleflynder"], ("fisk",)),
    **dict.fromkeys(_CHEESE, ("ost",)),
    **dict.fromkeys(["champignon", "portobello", "østershat", "shiitake", "kantarel"], ("svamp",)),
    **dict.fromkeys(["jasmin", "basmati", "parboiled", "grødris", "sushi", "kogepose"], ("ris",)),
    **dict.fromkeys(_NUTS | {"peanut"}, ("nød",)),
    **dict.fromkeys(_HERBS, ("urt", "krydderurt")),
    "piskefløde": ("fløde",), "letmælk": ("mælk",), "sødmælk": ("mælk",), "skummetmælk": ("mælk",),
    "minimælk": ("mælk",), "cherrytomat": ("tomat",), "blommetomat": ("tomat",), "bøftomat": ("tomat",),
    "bagekartoffel": ("kartoffel",), "aspargeskartoffel": ("kartoffel",), "minigulerod": ("gulerod",),
    "kidneybønne": ("bønne",), "butterbønne": ("bønne",), "sojabønne": ("bønne",), "haricot": ("bønne", "grøn"), "ærteskud": ("salat",), "steak": ("bøf",), "bøf": ("steak",), "peberkorn": ("peber",),
    "margarine": ("fedtstof",), "smør": ("fedtstof",), "dijon": ("sennep",), "mørksej": ("sej", "fisk"),
    "risnudel": ("nudel",), "perlecouscous": ("couscous",), "medister": ("pølse",), "burger": ("bolle",),
    "varmrøget": ("røget",), "soltørret": ("tørret",), "lufttørret": ("tørret",), "cookies": ("kiks",), "splitlinse": ("linse",),
    "friland": ("skrabe",), "filet": ("udenben",), "inderfilet": ("filet",), "muscovado": ("sukker",), "farin": ("sukker",), "tørgær": ("gær",),
    "kærgården": ("smørbar",), "parma": ("skinke",), "serrano": ("skinke",), "prosciutto": ("skinke",),
    "hamburgerryg": (), "entrecote": ("bøf", "steak", "okse"), "culotte": ("okse",), "cuvette": ("okse",),
    **dict.fromkeys(["honningmelon", "cantaloupe", "galia"], ("melon",)),
    "hindbær": ("bær",), "blåbær": ("bær",), "jordbær": ("bær",), "minimozzarella": ("mozzarella",),
}  # fmt: skip

# What a label may add to a thing without making it another: the kind any cook would take
# for the plain word. Short on purpose: what is not here is asked about.
_USUAL_ROWS: tuple[tuple[str, str], ...] = (
    # milk, eggs, cheese
    ("mælk", "letmælk"),
    ("fløde", "piskefløde"),
    ("æg", "skrabe friland"),
    ("smør smørbar", "saltet blok"),
    ("yoghurt skyr flødeost kvark hytteost hummus tofu", "naturel"),
    ("ost", "skive hård mild lagret"),
    ("revet", "hård emmentaler"),
    ("pizzaost", "revet"),
    ("cheddar", "rød mild"),
    ("feta", "græsk"),
    ("brie camembert", "hvid"),
    # meat and fish
    ("bryst udenben", "filet"),
    ("lår kylling and kalkun", "hel"),
    ("mørbrad kotelet medister flæsk skinke spegepølse hamburgerryg frikadelle kødbolle bacon pepperoni salami chorizo", "gris"),
    ("entrecote bøf steak culotte cuvette højreb", "okse"),
    ("entrecote culotte cuvette", "bøf steak steg"),
    ("flæsk spegepølse hamburgerryg salami parma serrano prosciutto chorizo pepperoni bacon skinke", "skive"),
    ("hamburgerryg bacon", "røget"),
    ("skinke", "kogt"),
    ("parma serrano prosciutto", "lufttørret skinke"),
    ("chorizo", "spansk røget paprika pølse"),
    ("pølse", "hotdog wiener grill kylling frankfurter bayersk gris"),
    ("kødbolle", "middagsmad"),
    ("høne", "tern"),
    (" ".join(_FISH), "filet hel portion loin side skind"),
    ("reje", "vannamei kogt pillet stor grønlandsk"),
    ("tun", "vand olie lage"),
    ("sardin ansjos makrel", "olie filet"),
    ("musling", "blå kogt"),
    ("fiskebolle", "lage"),
    ("fars", "finthakket"),
    ("steg svær", "ovnklar gris"),
    # vegetables and fruit
    ("løg", "gul"),
    ("kartoffel", "skrælle løs"),
    ("champignon", "hvid hel"),
    ("svamp", "champignon mix blanding"),
    ("salat", "iceberg hjertesalat blanding grøn blad"),
    ("tomat", "løs"),
    ("cherrytomat", "blommetomat"),
    ("syltet", "burger skive"),
    ("jalapeno", "skive"),
    ("ananas", "ring skive stykke"),
    ("margarine", "rapsolie olie solsikkeolie"),
    ("varmrøget", "peber"),
    ("marcipan", "mandel"),
    ("peberrod", "revet"),
    ("bøf", "steak"),
    ("drik", "udensukker plantebaseret"),
    ("tofu hummus falafel plantefars", "plantebaseret vegansk"),
    ("bønne", "haricot"),
    ("peberfrugt", "rød gul grøn orange blanding"),
    ("chili", "blanding rød grøn stødt"),
    ("avocado mango banan", "moden"),
    ("ært", "fin grøn"),
    ("græskar", "hokkaido"),
    ("melon", "honningmelon cantaloupe galia"),
    ("majs", "sød super kerne"),
    ("selleri", "knold"),
    ("squash asparges", "grøn"),
    ("æble", "rød sød"),
    ("persille", "krus bredbladet"),
    ("bønne", "hel fin"),
    # dry goods
    ("pasta", "skrue penne farfalle"),
    ("fettuccine tagliatelle tagliolini gnocchi", "naturel fersk æg"),
    ("crouton", "hvidløg"),
    ("honning", "flydende"),
    ("asie", "udensukker"),
    ("tørret", "soltørret"),
    ("sauce", "stærk mild"),
    ("ris", "parboiled jasmin basmati kogepose løs lang"),
    ("risotto", "ris naturel"),
    ("sushi", "poke"),
    ("quinoa", "hvid"),
    ("guacamole", "dip"),
    ("bearnaise hollandaise bechamel", "sauce"),
    ("paneret", "ovnklar stegt"),
    ("salsa", "sauce mild"),
    ("baguette", "lys"),
    ("couscous", "fuldkorn"),
    ("nudel", "æg hvede"),
    ("bolle toast baguette mel tortilla", "hvede"),
    ("rugbrød", "mørk grov mild fuldkorn"),
    ("havregryn salt", "fin grov"),
    ("linse", "splitlinse"),
    ("olie", "rapsolie solsikkeolie vindruekerneolie"),
    ("fedtstof", "margarine flydende smør rapsolie olie"),
    ("rapsolie", "koldpresset"),
    ("sesamolie", "ristet"),
    ("eddike", "klar"),
    ("sukker", "hvid"),
    ("gær daddel", "fersk"),
    ("jævner", "mørk lys"),
    ("peanut chips", "saltet ristet"),
    ("chips", "salt havet"),
    ("salt", "havet"),
    ("valnød hasselnød", "kerne"),
    ("mandel cashew valnød hasselnød", "hel naturel"),
    # cans, jars and sauces
    ("kidneybønne", "rød"),
    (" ".join(_BEANS), "lage vand kogt"),
    ("oliven kapers artiskok cornichon asie", "lage"),
    ("oliven", "udenkerner"),
    ("soltørret", "olie"),
    ("passata ketchup", "tomat"),
    ("karrypasta", "rød"),
    ("pesto", "grøn basilikum"),
    ("dijon", "sennep"),
    ("spinat", "baby"),  # the fresh leaves REMA sells; "babyspinat" says baby itself
    ("sambal", "oelek"),
    ("sriracha", "stærk chili"),
    ("tahin", "sesam"),
    ("bouillon", "grøntsag pulver"),  # plain stock: of vegetables, which any dish can have
    # spices
    (" ".join(_SPICES - _FRESH_TOO), "stødt pulver krydderi tørret"),
    (" ".join(_FRESH_TOO), "krydderi"),
    (" ".join(_HERBS), "tørret krydderi"),
    ("karry", "madras mild"),
    ("paprika", "mild sød"),
    ("peber", "sort peberkorn hel"),
    ("peberkorn", "sort hel"),
    ("muskatnød", "hel"),
    ("birkes", "blå"),
)  # fmt: skip


def _usual() -> dict[str, frozenset[str]]:
    table: dict[str, frozenset[str]] = {}
    for names, words in _USUAL_ROWS:
        for part in names.split():
            table[part] = table.get(part, frozenset()) | frozenset(words.split())
    return table


_USUAL = _usual()

# What a cook does at home, and to which things: an onion is chopped, rice is boiled. Of
# anything else it must be on the label - diced beef, sliced cheese, broad noodles.
_ANYWAY = _set(
    "pasteuriseret blød kold moden løs fersk stykke portion neutral klar naturel skrælle varm"
)
_CUT = _set(
    "hakket finthakket snittet revet tern skive strimmel båd ring stang blad stilk halv kvart hel knust moset pillet "
    "skal hoved"
)
_COOKED = _set("kogt stegt ristet bagt rå")
# Sold whole or in parts, and a recipe that says whole means it.
_WHOLE = _FISH | _set("and gås kylling kalkun høne perlehøne")
_SIZE = _set("lille stor ny bred tynd tyk lang fin grov")
_LOAVES = _set(
    "brød rugbrød franskbrød toast madbrød fladbrød pita naan baguette ciabatta focaccia bolle"
)
_CUT_AT_HOME = (
    _VEG
    | _HERBS
    | _NUTS
    | _FISH
    | _LOAVES
    | _set(
        "æg æggehvide æggeblomme smør feta gedeost halloumi brie camembert skimmelost mozzarella parmesan pecorino flødeost "
        "chokolade marcipan pølse medister chorizo pepperoni salami grana tofu oliven kapers asie cornichon drueagurk champignon portobello svamp shiitake "
        "peanut sesam rosin daddel abrikos figen svesker perleløg jalapeno artiskok soltørret ananas urt krydderurt tortilla "
        "vaniljestang citronmelisse persillerod bambusskud mel kikært linse kidneybønne"
    )
)
_COOKED_AT_HOME = (
    _VEG
    | _NUTS
    | _BEANS
    | _LOAVES
    | _set(
        "æg ris jasmin basmati parboiled fuldkorn pasta spaghetti penne skrue nudel risnudel quinoa bulgur couscous perlebyg "
        "sesam peanut kokos rasp brødkrumme perleløg"
    )
)
_ANY_SIZE = (
    _VEG
    | _HERBS
    | _FISH
    | _LOAVES
    | _set(
        "æg reje tortilla wrap pølse kødbolle frikadelle perleløg kapers oliven champignon svamp drueagurk salt sukker "
        "parmesan mozzarella feta bryst kotelet mørbrad"
    )
)
_STRICT: tuple[tuple[frozenset[str], frozenset[str]], ...] = (
    # (things, the parts that do matter for them, whatever is said above)
    (_MEAT | {"skinke", "bacon", "flæsk"}, _CUT | _COOKED | {"stykke", "portion"}),
    (_SPICES, _set("hel stang")),
    (frozenset({"mozzarella"}), frozenset({"revet"})),
    (frozenset({"kartoffel"}), _set("lille ny revet moset")),
    (frozenset({"tomat"}), _set("hakket moset")),
    (frozenset({"reje"}), _set("rå kogt skal")),
    (_LOAVES | {"salt"}, frozenset({"grov"})),
    (_set("risnudel nudel"), _set("bred tynd")),
    (frozenset({"løg"}), frozenset({"ristet"})),
    (frozenset({"selleri"}), frozenset({"blad"})),  # two vegetables; the plain word is the root
)  # fmt: skip
# One of a pair goes without saying: "grønne asparges" are asparges that are not white.
_GOES_WITHOUT: dict[str, frozenset[str]] = {
    "rød": frozenset({"kidneybønne", "cherrytomat", "tomat", "ribs"}),
    "grøn": frozenset({"squash", "asparges", "ært", "broccoli", "lime", "agurk", "spinat", "salat"}),
    "gul": frozenset({"løg", "majs", "karry"}),  # Danish karry is the yellow powder
    "hvid": frozenset({"champignon", "sukker", "hvidkål"}),
    "sort": frozenset({"peber", "peberkorn"}),
    "grov": frozenset({"tern"}),  # "oksekød i grove tern": diced beef
    "saltet": frozenset({"peanut", "smør", "kapers"}),
    "ristet": _NUTS | {"peanut", "sesam", "brød", "bolle"},
    "filet": frozenset({"bryst"}) | _FISH,
    "røget": _set("bacon hamburgerryg"),
    "syltet": _set("jalapeno cornichon asie drueagurk kapers perleløg"),
    "marineret": _set("artiskok"),
    "portion": _FISH,
    "side": _FISH,
    "loin": _FISH,
    "udenben": _set("filet inderfilet"),
    "udenskind": _FISH | {"bryst"},
    "steg": _set("culotte cuvette"),
    "kogt": _set("skinke"),
    "krus": _set("persille"),
    "fuldfed": _set("kokosmælk"),
    "olie": _set("soltørret"),
    "kød": _MEAT - {"kød"},
    "asiatisk": _set("nudel sojasauce"),
    "japansk": _set("nudel sojasauce"),
    "sauce": _set("tikka tun makrel sardin bønne hoisin teriyaki worcestershire bearnaise hollandaise bechamel mornay sriracha tabasco sweetchili"),
    "dressing": frozenset({"sweetchili"}),
    "flydende": _set("honning"),
    "pulver": (_SPICES - _FRESH_TOO) | {"bagepulver", "bouillon", "kakao"},
    "krydderi": _SPICES | _HERBS,
    "stødt": _SPICES - _FRESH_TOO,
    "tørret": _set("pasta spaghetti penne svesker rosin daddel lasagne linse") | _NUTS,
        "knold": frozenset({"selleri"}),
    "græskar": _set("hokkaido butternut"),

    "græsk": frozenset({"feta"}),
    "spansk": frozenset({"chorizo"}),
    "kerne": _set("valnød hasselnød solsikkekerne granatæble majs"),
    "pølse": frozenset({"chorizo", "salami", "wiener", "medister"}),
    "mild": frozenset({"paprika", "karry", "krydderi"}),
    "hvede": frozenset({"mel", "tortilla"}),
    "lage": _BEANS | {"feta"},
    "fast": _set("tofu"),
    "frossen": _set("butterdej"),  # chilled or frozen, it is the same dough
    "let": _set("æg"),
    "hård": _set("tacoskal"),
    "lille": _set("skrue"),
    "ost": _CHEESE,
    "brød": _set("ciabatta focaccia baguette"),
    "skinke": frozenset({"gris"}),
    "gris": frozenset({"skinke", "bacon", "flæsk", "hamburgerryg"}),
    "saft": frozenset({"citron", "lime", "appelsin"}),  # the fruit is pressed at home
    "oelek": frozenset({"sambal"}),
    "klar": frozenset({"eddike"}),
}  # fmt: skip
# One part that another says in this company: green pesto is the one of basil.
_SAYS_TOO = {
    ("pesto", "grøn"): "basilikum",
    ("pesto", "rød"): "tomat",
    ("reje", "kogt"): "lage",
    ("tomat", "hakket"): "tern",
    # Out of season, small potatoes are the new ones; small ones are the waxy ones for brune.
    ("kartoffel", "ny"): "lille",
    ("kartoffel", "fast"): "lille",
}
# Too broad to buy on its own: one of many things, so the family says which.
_BROAD = _set(
    "ost frugt grøntsag krydderurt urt kød fisk bær nød kerne frø krydderi pålæg brød kage slik snack drik dessert sauce "
    "dressing suppe vin dej fars juice saft bar bund sirup te gryn kål marmelade dip flage"
)
# Two of one of these are two different things, also when the recipe itself links them.
_APART = (
    _MEAT - {"kød"},
    _FISH - {"fisk"},
    _set("rød gul grøn orange hvid sort brun blå"),
    _set("røget gravad syltet fersk frossen saltet usaltet"),
    _set("bryst lår overlår underlår vinge mørbrad kotelet nakke bov"),
    _set("piskefløde madlavning kokosfløde"),
    _set("letmælk sødmælk skummetmælk minimælk kærnemælk kokosmælk drik"),
    _set("hakket tern strimmel"),
    _set("mild stærk"),
)
_KINDS_OF = (_set("krus bredbladet"),)  # of persille: either is usual, unless one is asked
_DIETS = _set(
    "glutenfri laktosefri mælkefri æggefri nøddefri sukkerfri alkoholfri vegansk vegetarisk plantebaseret "
    "udensukker udensalt"
)
_MILKS = _set("letmælk sødmælk skummetmælk minimælk")
_LEAN = {"hakket": 12, "cremefraiche": 10}  # at most so much fat is lean
_NO_GLUTEN = frozenset({"majs", "ris", "boghvede", "kikært", "linse", "quinoa"})
_WHITE_FISH = _set("rødspætte torsk sej mørksej kuller kulmule hoki")
_FRESH_PASTA = frozenset({"tagliatelle", "tagliolini", "fettuccine", "naturel"})
_FROZEN_TOO = (
    _MEAT | _FISH | _BERRIES
    | _set("blomkålsris reje ært kødbolle pommesfrites rodfrugt is pizza gyoza fiskepind nugget forårsrulle falafel musling "
                "sojabønne haricot pita wok flødekartoffel frikadelle blæksprutte kammusling jomfruhummer hummer")
)  # fmt: skip

_PERCENT = re.compile(r"(\d+(?:[.,]\d+)?)(?:\s*(?:-|–|til)\s*(\d+(?:[.,]\d+)?))?\s*(?:%|\+|pct|procent)", re.IGNORECASE)  # fmt: skip
# A line named as a shop writes it, with its package: "PORRER 1 STK. / DANMARK KL.1".
_PACKAGE = re.compile(
    r"\s*\(?\b\d+(?:[.,]\d+)?\s*(?:kg|gr|g|stk|ltr|l|ml|cl|dl|bdt|pk|pose)\b\.?\s*(?:/.*)?\)?$",
    re.IGNORECASE,
)
_ORGANIC = re.compile(r"\b(?:øko\b|økolog|organic)", re.IGNORECASE)
_PURPOSE = re.compile(r"(?<=\w)\s+til\s+(?!gratin)[^()]*$", re.IGNORECASE)
# ... but for these it does: "ris til risotto" are another rice (lexicon.py reads them).
_MADE_FOR = re.compile(
    r"\b(?:ris(?:ene)? til (?:en )?(?:risotto|sushi|risengrød|grød)|(?:brød|boller\w*) til (?:en )?(?:burger|hotdog|pølse|sandwich|toast)"
    r"|ost til (?:en )?(?:pizza|gratin)|(?:sauce|sovs|dej) til (?:en )?(?:pizza|pasta|tærte))",
    re.IGNORECASE,
)
_EITHER = re.compile(r"\beller\b|(?<=[a-zæøå]{2})\s?/\s?(?=[a-zæøå]{2})", re.IGNORECASE)


def _percents(text: str) -> tuple[tuple[float, float], ...]:
    found = []
    for low, high in _PERCENT.findall(text):
        a = float(low.replace(",", "."))
        b = float((high or low).replace(",", "."))
        if a < 100:
            found.append((a, b))
    return tuple(found)


def _percent_fits(asked: tuple[tuple[float, float], ...], says: str) -> bool:
    """Is every percentage asked for on the label ("max 10 %" in "8-12%")? Whipping
    cream of 36 and of 38 % is the same cream."""
    has = _percents(says)
    return all(
        any((a <= high and low <= b) or (min(a, low) >= 35 and abs(a - low) <= 3) for low, high in has)
        for a, b in asked
    )  # fmt: skip


# ------------------------------------------------------------------ reading the two sides


@dataclass(frozen=True)
class Asked:
    """What an ingredient's own words say."""

    parts: frozenset[str]  # every part with a meaning
    things: frozenset[str]
    percents: tuple[tuple[float, float], ...]
    either: bool  # "ris eller pasta"
    organic: bool
    joined: frozenset[str] = frozenset()  # what it is written together with: "stangselleri"


_SAYS_NOTHING = PLAIN | HOME | BRANDS


def _meaning(words: tuple[str, ...]) -> frozenset[str]:
    """The parts with a meaning; what it is without is one of them ("uden gris")."""
    while "uden" in words[:-1]:
        at = words.index("uden")
        words = (*words[:at], f"uden {words[at + 1]}", *words[at + 2 :])
    return frozenset(
        w for w in words if len(w) > 1 and (w in THINGS or w in FORMS or w not in _SAYS_NOTHING)
    )


@lru_cache(maxsize=8192)
def read(name: str) -> Asked:
    """An ingredient's name, as the family or a recipe writes it."""
    text = ingredient_name(_PACKAGE.sub("", name) or name)
    # What it is for says nothing of what it is: "jævner til sauce", "brød til servering".
    if (
        (purpose := _PURPOSE.search(text))
        and not _MADE_FOR.search(text)
        and "%" not in purpose.group(0)
        and all(w in _SAYS_NOTHING or is_known(w) for w in parts(purpose.group(0)))
    ):
        text = text[: purpose.start()] or text
    found = _meaning(parts(_PERCENT.sub(" ", text)))
    percents = _percents(text)
    if "mager" in found and (most := max((_LEAN[p] for p in found & _LEAN.keys()), default=0)):
        # "Magert hakket oksekød" is a percentage said in words.
        found, percents = found - {"mager"}, percents or ((0, most),)
    if found & _MILKS:
        percents = ()  # the word says it: letmælk is the one of 1,5 %
    # "Cherrytomater" are said by their own word, the broad one adds nothing.
    return Asked(
        parts=found,
        things=found & THINGS,
        percents=percents,
        either=bool(_EITHER.search(text)),
        organic=bool(_ORGANIC.search(name)),
        joined=frozenset(
            part
            for word in words_of(text)
            if len(pieces := split(word)) > 1 and pieces[-1] in THINGS
            for part in pieces[:-1]
        ),
    )


@dataclass(frozen=True)
class Label:
    """What a product's name, small print and shelf say."""

    name: frozenset[str]
    print: frozenset[str]  # of the underline: only words the lexicon knows
    shelf: frozenset[str]  # what the shelf says of everything on it
    text: str
    kinds: frozenset[str] | None
    frozen: bool
    department: str
    organic: bool
    aisle: str = ""


# Aisles where a plain name is the taste or the filling: "MYNTE" among the teas, "MANDLER"
# in the sweets. What is asked for must say one of these itself.
_DRINKS = _set(
    "vin hvidvin rødvin portvin øl cider sodavand vand juice saft drik mælk kakao yoghurt kaffe te smoothie sirup"
)
_SWEETS = _set("slik chokolade marcipan lakrids nougat vingummi karamel skum kage kiks")
_ICE = _set("is sorbet dessert kage pandekage lagkagebund flødebolle")
_AISLES: tuple[tuple[re.Pattern[str], frozenset[str]], ...] = (
    (re.compile(r"\bdyr|kæledyr|\bhunde|\bkatte|foder"), frozenset()),
    (re.compile(r"\bte\b"), frozenset({"te", "kaffe"})),
    (re.compile(r"\bbaby|småbørn"), frozenset({"grød"})),
    (re.compile(r"juice|\bsaft|sodavand|drikkevarer|plantedrik|smoothie"), _DRINKS),
    (re.compile(r"\bis\b"), _ICE),
    (re.compile(r"\bslik\b|konfekt"), _SWEETS),
)
# The same told by who makes it, for a shop that does not say the aisle (Nemlig's offers).
_MAKERS = re.compile(
    r"\b(?:pickwick|lipton|twinings|ritter sport|m&m'?s?|haribo|toms|marabou|anthon berg|sheba|whiskas|pedigree|purina"
    r"|felix|cesar|hipp|ella'?s kitchen|semper|rynkeby|sodastream|ajax|premier is|hansens|ben & jerry'?s?|coca|fanta"
    r"|schweppes|harboe|faxe kondi|pepsi)\b",
    re.IGNORECASE,
)
_PRESERVES = re.compile(
    r"\b(?:beauvais|bonduelle|mutti|cirio|santa maria|knorr|samsø syltefabrik)\b", re.IGNORECASE
)
_LITRES = re.compile(r"\d\s*(?:l|ltr|liter|ml|cl)\b", re.IGNORECASE)
_SODA = re.compile(
    r"\b(?:coca|cola|fanta|schweppes|pepsi|sodavand|øl|vin|juice|saft)\b", re.IGNORECASE
)


def is_drink(heading: str, small_print: str = "") -> bool:
    """Is an offer for something to drink ("Tuborg Squash" is no squash)? It says so, or is
    sold with a deposit."""
    return bool(re.search(r"\bpant\b", small_print, re.IGNORECASE) or _SODA.search(heading))


_NOT_PRINT = frozenset({"hjerte", "topping", "frugt", "madlavning", "pulver"})
_SHELF_SAYS: tuple[tuple[str, str], ...] = (
    ("gris", "gris"), ("oksekød", "okse"), ("kylling", "kylling"), ("hakket", "hakket"), ("skiveskåret", "skive"),
    ("krydderi", "tørret krydderi"), ("tørret frugt", "tørret"), ("konserves", "dåse glas syltet"), ("survarer", "dåse glas syltet"),
    ("dåse", "dåse"), ("ris & pasta", "tørret"), ("pålæg", "skive pålæg"), ("revet ost", "revet"), ("pølser", "pølse"),
    ("frisk pasta", "fersk pasta"), ("mozzarella", "mozzarella"),
)  # fmt: skip


# Who makes only dried spices, for a shop that does not say the shelf (Nemlig).
_SPICE_MAKERS = re.compile(r"krydderi|\bsanta maria\b|\bpure garden\b|\bdava\b", re.IGNORECASE)
# What a label says of how it is sold, not what it is: "SKYLLET OG KLAR TIL BRUG".
_NOT_SAID = re.compile(
    r"frugten er overf\w*\.?|(?:skyllet og )?klar til (?:brug|servering)", re.IGNORECASE
)


@lru_cache(maxsize=16384)
def _label(
    name: str, underline: str, department: str, category: str, labels: tuple[str, ...]
) -> Label:
    kinds = product_kinds(department or None, category or None, name, underline or None)
    named = _meaning(parts(name))
    small = _meaning(parts(_NOT_SAID.sub(" ", underline)))
    small = frozenset(p for p in small if p in THINGS or p in FORMS) - _NOT_PRINT
    small -= {p for p in small & THINGS if p in BRANDS}
    wine = (
        category.lower() or underline.rsplit("/", 1)[-1].strip().lower()
    )  # Nemlig: ".../ HVIDVIN"
    if wine in ("hvidvin", "rødvin"):
        named, small = frozenset({wine}), small & {"alkoholfri"}  # the rest is a grape
    if kinds is not None and kinds <= {VEG, FRUIT, HERB} and "peber" in named and "sort" not in named:  # fmt: skip
        named = (named - {"peber"}) | {"peberfrugt"}  # "ØKO. PEBER" among the vegetables
    shelf: set[str] = set()
    if kinds is not None and kinds <= {VEG, FRUIT, HERB} and "bønne" in named:
        shelf.add("grøn")  # fresh ones are the green ones
    low = category.lower()
    if _SPICE_MAKERS.search(underline):
        shelf.update(("tørret", "krydderi"))  # "OREGANO / 30 G / KRYDDERISPECIALISTEN"
    for word, says in _SHELF_SAYS:
        if word in low:
            shelf.update(says.split())
    frozen = department.lower() == "frost" or "frost" in low or "frossen" in named | small
    if frozen:
        shelf.add("frossen")
    percents = _percents(f"{name} {underline}")
    if percents and max(high for _, high in percents) <= 13 and "cremefraiche" in named:
        shelf.add("let")  # FRAICHE 9%
    if _ORGANIC.search(f"{name} {underline} {' '.join(labels)}"):
        shelf.add("ubehandlet")  # nothing sprayed on the peel
    for label in labels:
        shelf |= _meaning(parts(label)) & _DIETS
    if (named | small) & _NO_GLUTEN and not (named | small) & {"hvede", "byg", "rug"}:
        shelf.add("glutenfri")  # MAJSPASTA, RASP AF RISMEL
    return Label(
        name=named,
        print=small,
        shelf=frozenset(shelf),
        text=f"{name} {underline}",
        kinds=kinds,
        frozen=frozen,
        department=department.lower(),
        organic=bool(_ORGANIC.search(f"{name} {underline} {' '.join(labels)}")),
        aisle=f"{department} {category}".lower(),
    )


def _field(product: Any, key: str) -> Any:
    """A field of a product of the API, or of one stored on a line."""
    return product.get(key) if isinstance(product, dict) else getattr(product, key, None)


def label_of(product: Any) -> Label:
    """What a product says."""
    return _label(
        str(_field(product, "name") or ""),
        str(_field(product, "underline") or ""),
        str(_field(product, "department") or ""),
        str(_field(product, "category") or ""),
        tuple(str(x) for x in _field(product, "labels") or ()),
    )


# ------------------------------------------------------------------ the comparison


def _needed(part: str, asked: Asked) -> bool:
    """Must the product say this part of the ingredient's name?"""
    if asked.parts & _GOES_WITHOUT.get(part, frozenset()):
        return False
    if part in asked.joined:  # one word is a name, not what to do: "stang" of "stangbønner"
        return True
    things = asked.parts
    if part == "hel" and things & _WHOLE:
        return True  # a whole cod, to boil with head and bones, is no fillet

    for strict_of, strict in _STRICT:
        if part in strict and things & strict_of:
            # A whole breast or tenderloin is cut at home; diced beef is bought diced.
            big = things & {"bryst", "mørbrad", "filet", "lår"}
            return not (big and part in {"tern", "skive", "strimmel", "hel", "stykke"})
    at_home = (
        part in _ANYWAY
        or (part in _CUT and things & _CUT_AT_HOME)
        or (part in _COOKED and things & _COOKED_AT_HOME)
        or (part in _SIZE and things & _ANY_SIZE)
    )
    return not (at_home and asked.things)


def _missing(asked: Asked, label: Label) -> list[str]:
    """The parts of the ingredient that the product does not say."""
    said = _widened(label.name | label.print | label.shelf)
    out = []
    for part in sorted(asked.parts):
        if part in said or not _needed(part, asked):
            continue
        if any(
            part == says and company in asked.parts and other in said
            for (company, says), other in _SAYS_TOO.items()
        ):
            continue
        if part in {"skrabe", "friland"} and label.organic:
            continue  # organic hens go out too
        if part in {"dåse", "glas"} and (
            CANNED in (label.kinds or ())
            or (label.kinds is None and not (asked.things <= _VEG and label.department in _FRESH))
        ):
            continue  # a vegetable from the fresh shelf is no jar
        if part in _DRIED and asked.things & _FRESH_TOO and said & _DRIED:
            continue  # GURKEMEJE among the spices is ground
        out.append(part)
    return out


# Words a name may repeat from the shelf it stands on: "KARRY KRYDDERI" among the spices.
_SAID_AGAIN = _set("krydderi pasta dåse glas pålæg frossen")


def _may_say(asked: Asked, label: Label) -> set[str]:
    """The parts a product may say and still be the ingredient: its own, and the usual."""
    fine = set(asked.parts)
    for part in asked.parts:
        fine |= _USUAL.get(part, frozenset())
        fine.update(_IS.get(part, ()))
    for group in _KINDS_OF:  # what is usual of persille is not, of kruspersille
        if asked.parts & group:
            fine -= group - asked.parts
    fine.add("kød")
    fine |= _HOW_MADE
    if asked.things & _FRESH_TOO and asked.parts & _DRIED:
        fine |= _DRIED
    if not asked.parts & {"yoghurt", "skinke", "salat"} or asked.parts & {"lufttørret", "kogt"}:
        fine |= _ORIGINS
    fine.add("laktosefri")
    if not asked.parts & _WHEAT:
        fine.add("glutenfri")
    if "fløde" in asked.parts and any(high < 30 for _, high in asked.percents):
        fine.add("madlavning")
    if "glutenfri" in asked.parts:
        fine |= _NO_GLUTEN | {"mel"}
    if {"pasta", "fersk"} <= asked.parts:
        fine |= _FRESH_PASTA
    if "kylling" in asked.parts and asked.parts & {"tern", "strimmel"}:
        fine |= {"bryst", "inderfilet", "filet"}
    if {"hakket", "tomat"} <= asked.parts:
        fine.add("tern")
    if {"frossen", "spinat"} <= asked.parts:
        fine |= {"hakket", "hel", "blad"}  # how all of it is sold
    if {"kartoffel", "salat"} <= asked.parts:
        fine.add("purløg")
    if {"fisk", "filet"} <= asked.parts:
        fine |= _WHITE_FISH
    if label.frozen:
        fine.add("frossen")  # weighed by the shelf below
    if not label.frozen:
        fine.add("fersk")
    if label.kinds and label.kinds & {CANNED}:
        fine.update(("dåse", "glas"))
    return fine


def _added(asked: Asked, label: Label) -> list[str]:
    """The parts the product says that make it another thing than the ingredient."""
    fine = _may_say(asked, label)
    fine |= label.shelf & _SAID_AGAIN
    if "fersk" in asked.parts:
        fine -= _DRIED  # fresh turmeric is no ground one
    out = [*sorted(label.name - fine), *sorted(label.print - label.name - fine)]
    ordinary = asked.parts & _WHEAT and not asked.parts & (_NO_GLUTEN | {"glutenfri"})
    if "glutenfri" in label.shelf and ordinary:
        out.append("glutenfri")  # only its label says it: not the ordinary pita
    return out


def _wrong_aisle(asked: Asked, label: Label) -> Iterator[str]:
    """Why a product by the ingredient's name is tea, sweets, a drink or for the cat."""
    for aisle, said in _AISLES:
        if aisle.search(label.aisle) and not asked.parts & said:
            yield "det er en anden slags vare"
            return
    if asked.parts & (_DRINKS | _SWEETS | _ICE):
        return
    solid = asked.things <= _VEG | _BERRIES | _NUTS | _HERBS | _MEAT | _FISH
    jar = (label.kinds or frozenset()) & {CANNED} or asked.parts & {"hakket", "flået", "moset"}
    if _MAKERS.search(label.text) or (solid and not jar and _LITRES.search(label.text)):
        yield "det er en anden slags vare"
    elif (
        solid
        and not (label.department or jar or asked.parts & _JAR_TOO)
        and asked.things <= _VEG
        and _PRESERVES.search(label.text)
    ):
        yield "den er på dåse eller glas"


def _wrong_shelf(asked: Asked, name: str, label: Label) -> Iterator[str]:
    """Why the shop's shelf says the product is another kind of thing."""
    said, kinds = asked.parts, label.kinds
    if "frossen" in said:
        if label.department and not label.frozen and not said & {"butterdej"}:
            yield "den er ikke frossen"
        return
    unsaid = not label.department and "pasta" in said and "fersk" not in label.name
    dried = "tørret" in label.shelf and asked.things <= _HERBS | _SPICES
    if "fersk" in said and (label.frozen or label.department == "kolonial" or unsaid or dried):
        yield "den er ikke fersk"
    if label.frozen and not said & _FROZEN_TOO:
        yield "den er frossen"
    if kinds is None:
        return
    if (
        kinds <= {CANNED}
        and said & (_MEAT | _COLD - {"leverpostej", "postej", "pate"})
        and not said & _set("dåse glas lage")
    ):
        yield "den er på dåse eller glas"  # "PEPPERONI" among the preserves are peppers
    sliced = said & (_COLD | {"skive", "røget", "kogt", "bacon"})
    if kinds <= {COLD_CUTS} and said & _MEAT and not sliced:
        yield "det er pålæg"
    if (
        "ananas" in asked.things
        and kinds <= {CANNED}
        and not said & _set("dåse ring stykke skive lage")
    ):
        yield "den er på dåse eller glas"
    spec = spec_for(name)
    needed = frozenset(part for part in said if _needed(part, asked))
    entry = spec.entry or made_of(needed)
    if entry is not None and needed <= _entry_parts(entry.key, entry.aliases):
        # The catalogue knows just this thing, and so where it stands.
        if not (
            kinds & (spec.kinds if spec.entry else entry.kinds)
            or (label.frozen and said & _FROZEN_TOO)
            or (COLD_CUTS in kinds and sliced)
            or ("tørret" in said and said & _BEANS and PASTA in kinds)  # no spice, but dried
        ):
            yield "den står et andet sted i butikken"
        return
    dry = "bønne" in said and said & {"sort", "hvid", "brun", "rød"}
    fresh = asked.things <= _VEG and not dry and not said & _JAR_TOO
    if kinds & {CANNED} and said & _VEG and fresh:
        yield "den er på dåse eller glas"
    if kinds <= {NUTS} and said & _VEG and "tørret" not in said:
        yield "den er tørret"
    if kinds & NEVER_KINDS and not label.name <= _may_say(asked, label):
        yield "det er en anden slags vare"


# A vegetable that is asked for in a can or a jar, or comes in one as often as not.
_JAR_TOO = _set(
    "dåse glas syltet marineret lage olie soltørret hakket flået grill majs ært ring tørret ristetløg babymajs"
)


@lru_cache(maxsize=1024)
def _entry_parts(key: str, aliases: tuple[str, ...]) -> frozenset[str]:
    return frozenset(p for text in (key, *aliases) for p in _meaning(parts(text)))


def fits(name: str, product: Any, *, chosen: bool = False) -> tuple[bool, str]:
    """Is a product the ingredient, so surely that it may be bought without asking?

    Returns (yes, "") or (no, why - in words for the family). ``chosen``: a recipe's own
    product for the ingredient. The recipe may know better than the words which pasta it
    is, so only what contradicts them counts; never another thing, % or colour.
    """
    if chosen and read(name).either:  # the recipe says which of them it is made with
        sure = any(fits(one, product, chosen=True)[0] for one in options(name))
        return sure, "" if sure else "der står “eller”"
    why = next(_doubts(name, product, chosen), None)
    return why is None, why or ""


def _doubts(name: str, product: Any, chosen: bool) -> Iterator[str]:
    """Everything that speaks against a product being an ingredient, the gravest first."""
    asked, label = read(name), label_of(product)
    if asked.either:
        yield "der står “eller”"
    if not asked.parts:
        yield "navnet siger ikke, hvad det er"
    if not label.name:
        yield "varen siger ikke, hvad den er"
    if not _percent_fits(asked.percents, label.text):
        yield "procenten passer ikke"
    missing, added = _missing(asked, label), _added(asked, label)
    yield from (f"den er ikke {part}" for part in missing if part in _DIETS)
    yield from _wrong_aisle(asked, label)
    if _is_spice(name) and not _is_spice(
        f"{_field(product, 'name') or ''} {_field(product, 'category') or ''}"
    ):
        yield "varen er ikke et krydderi"  # "tikka masala krydderi" is no jar of sauce
    if chosen:
        yield from _contradictions(asked, label, added)
        return
    if asked.organic and not label.organic and not _field(product, "is_organic"):
        yield "den er ikke økologisk"
    if len(asked.parts) == 1 and asked.parts <= _BROAD and asked.parts != label.name:
        yield "det kan være flere ting"
    elif (
        asked.things == {"ost"}
        and label.name - asked.parts - THINGS
        and not str(_field(product, "category") or "").startswith("Madlavningsost")
    ):
        # "Revet ost" is cheese for cooking, any of it; REVET HÅRD OST is one special one.
        yield "det kan være flere ting"
    yield from (f"varen siger ikke “{part}”" for part in missing)
    yield from (f"varen er med “{part}”" for part in added)
    if _turned_round(name, str(_field(product, "name") or "")):
        yield "det er det omvendte"
    yield from _wrong_shelf(asked, name, label)


_SPICE = re.compile(r"krydderi|kryddermix|krydderblanding|spice|seasoning", re.IGNORECASE)


def _is_spice(text: str) -> bool:
    """Is it a spice or a mix of them (by its name, or its shelf: "Krydderier")?"""
    return bool(_SPICE.search(text))


def _turned_round(name: str, label: str) -> bool:
    """Chokolademælk is milk and mælkechokolade chocolate, though made of the same parts."""
    one, other = parts(name), parts(label)
    single = " " not in name.strip() and " " not in label.strip()
    return single and len(one) == 2 and one != other and one == other[::-1]


def _contradictions(asked: Asked, label: Label, added: list[str]) -> Iterator[str]:
    """What a recipe's own product can't be, whatever the recipe says."""
    said = _widened(label.name | label.print)
    wide = _widened(asked.parts)
    if not (wide & said & THINGS or wide & said - FORMS):
        yield "varen hedder noget andet"
    if apart := _apart(asked, said):
        yield f"varen er “{apart}”"
    for part in added:
        if part in THINGS and not set(_IS.get(part, ())) & asked.parts:
            yield f"varen er med “{part}”"


def _widened(words: frozenset[str]) -> frozenset[str]:
    """Parts and the broader ones they say too."""
    return words | {broad for part in words for broad in _IS.get(part, ())}


def _apart(asked: Asked, said: frozenset[str]) -> str | None:
    """The word on a label that makes it the other of two ("gul" for a red pepper)."""
    for group in _APART:
        if asked.parts & group and said & group and not asked.parts & said & group:
            return min(said & group)
    return None


def lacks(name: str, product: Any) -> int:
    """How much of what an ingredient says a product doesn't (the fewest is nearest)."""
    return len(_missing(read(name), label_of(product)))


def near(name: str, product: Any) -> bool:
    """Is a product near enough to be shown as a line's, with the question whether it is
    it: the same thing, though not quite the one asked for (SOLSIKKERUGBRØD for rugbrød),
    and nothing that contradicts it?"""
    asked, label = read(name), label_of(product)
    said = _widened(label.name | label.print)
    named = label.name | (_widened(label.name) - _MEAT)
    if not asked.things & named and not asked.parts & named - FORMS - THINGS:
        return False  # "citrongræs & chili" is only what the tofu tastes of
    # Garlic is nothing like "flutes med hvidløg", nor brown sauce like Worcestershire.
    itself = read(re.split(r"\bmed\b", name, maxsplit=1)[0]).parts or asked.parts
    if not (itself - _BROAD - FORMS or itself) & named:
        return False
    if _apart(asked, said):
        return False
    other = {p for p in _added(asked, label) if p in THINGS}
    if other & _MEAT and asked.parts & _MEAT:
        return False  # beef and pork mixed is neither
    return not other or asked.things <= said


def brand_of(name: str) -> frozenset[str]:
    """The makers an ingredient names: theirs is taken first when the shop has it."""
    return frozenset(w for w in words_of(name) if w in BRANDS and not is_known(w))


def search_words(name: str) -> str:
    """An ingredient by what a label must say of it, for a search: "persillerod" for
    "persillerødder, skåret i stave", "svinekotelet" by its cut."""
    asked = read(name)
    needed = [p for p in parts(name) if p in asked.parts and _needed(p, asked)]
    return " ".join(dict.fromkeys(needed))


# What the shops call it, where a search for the recipe's word finds nothing.
_SHOPS_SAY = {
    "sukkerært": "sugar snaps", "hotdogbrød": "pølsebrød", "entrecote": "rib eye", "butterdej": "butterdej",
    "tacoskal": "taco shells", "sweetchili": "sød chili sauce", "haricot": "haricots verts", "parmesan": "parmigiano",
    "cremefraiche": "fraiche", "farin": "brun farin", "skimmelost": "blå ost", "peanut": "peanuts",
}  # fmt: skip


def shop_words(name: str) -> list[str]:
    """Other words to search an ingredient by: as the shops name it."""
    asked = read(name).parts
    out = [_SHOPS_SAY[p] for p in sorted(asked) if p in _SHOPS_SAY]
    return [*out, "majspasta"] if {"glutenfri", "pasta"} <= asked else out


def says_more(name: str, search: str) -> bool:
    """Does an ingredient's name say something a search term for it leaves out, so that
    the search finds the wrong ones ("parmaskinke" searched as "skinke")?"""
    asked, searched = read(name), read(search)
    there = searched.parts | {b for p in searched.parts for b in _IS.get(p, ())}
    return any(_needed(part, asked) for part in asked.parts - there)


_CUTS = _set("kotelet mørbrad bryst lår filet culotte cuvette entrecote steak bøf")


def options(name: str) -> list[str]:
    """The things an "eller" names, each written out: "rød eller gul peberfrugt" is rød
    peberfrugt and gul peberfrugt. Just the name itself when there is no "eller"."""
    if not read(name).either:
        return [name]
    pieces = [p.strip(" ,;()") for p in _EITHER.split(ingredient_name(name))]
    pieces = [re.sub(r"^(?:anden|andet|andre|evt\.?)\s+", "", p) for p in pieces if p]
    if len(pieces) < 2:
        return [name]
    last = pieces[-1]
    tail = last.split()[-1]
    out = []
    for piece in pieces[:-1]:
        if piece.endswith("-"):  # "kyllinge- eller grøntsagsbouillon"
            ends = [p for p in parts(tail) if p in THINGS or p in FORMS]
            piece = f"{piece[:-1]}{ends[-1] if ends else tail}"  # noqa: PLW2901
        elif not read(piece).parts & (THINGS | _CUTS):  # "rød eller gul peberfrugt"
            piece = f"{piece} {tail}"  # noqa: PLW2901
        out.append(piece)
    first = pieces[0].split()
    if pieces[0].endswith("-") and len(first) > 1 and not read(last).parts & {first[0]}:
        last = f"{first[0]} {last}"  # "hakket okse- eller svinekød"
    return [*out, last]


# ------------------------------------------------------------------ the week's offers

_FROM = re.compile(r"^REMA 1000\s+", re.IGNORECASE)


def _pieces(heading: str) -> list[str]:
    """An avis heading's things as written. "Tun i vand, olie eller tomat" is tuna: the rest
    is what it lies in. "Karry, krydder eller marinerede sild" share the last word."""
    text = _FROM.sub("", heading.strip())
    first, _, rest = text.partition(",")
    if rest and re.search(r"\bi\b", first):
        text = first
    pieces = options(re.sub(r"\s*,\s*", " eller ", text))
    if re.search(r",\s*krydder\s+eller\b", text, re.IGNORECASE):
        pieces[0] = f"{pieces[0]} {pieces[-1].split()[-1]}"
    return pieces


def offered(heading: str) -> list[str]:
    """The things an avis heading is for, each by its name: "REMA 1000 Laksefileter eller
    mørksejfilet" is laksefileter and mørksejfilet, "Fersk eller røget laks" two salmons."""
    out = []
    for piece in _pieces(heading):
        words = piece.split()
        # Whoever makes it comes first ("Kilmeaden Cheddar"), known to us or not.
        while len(words) > 1 and not any(
            is_known(p) or p in _SAYS_NOTHING for p in parts(words[0])
        ):
            words = words[1:]
        out.append(" ".join(words))
    return out


def _hens(text: str) -> int:
    """How well the hens of some eggs live: organic, free-range, or in a barn. Not eggs: 0."""
    said = parts(text)
    return 0 if "æg" not in said else 2 if _ORGANIC.search(text) else int("friland" in said)


def in_offer(name: str, heading: str, small_print: str = "", instead_of: str = "") -> str | None:
    """The thing in an avis heading that surely is an ingredient, or None: the same cut,
    fat and kind, not "med grønt", from a jar or frozen. ``instead_of``: the product it
    would take the place of, which it must not contradict either (8 % cream for 38 %)."""
    if is_drink(heading, small_print) and not read(name).parts & _DRINKS:
        return None
    for piece in dict.fromkeys((*offered(heading), *_pieces(heading))):
        product = {"name": piece, "underline": small_print}
        if instead_of and _hens(instead_of) > _hens(f"{piece} {small_print}"):
            continue
        if fits(name, product)[0] and (not instead_of or fits(instead_of, product, chosen=True)[0]):
            return piece
    return None


def may_be(product: Any, heading: str) -> bool:
    """Can an avis offer be for this very product? By the words alone it may be
    (a maker's whole range: "Schulstad Det Gode brød"), unless it is for another thing.
    Size, percentages and organic are weighed by who asks (matching.avis_match)."""
    here = label_of(product)
    own = here.name | here.print
    asked = Asked(own, own & THINGS, (), either=False, organic=False)
    for piece in (*offered(heading), heading):
        label = label_of({"name": piece})
        if not asked.parts or not label.name:
            return True
        if next(_contradictions(asked, label, _added(asked, label)), None) is None:
            return True
    return False


_MADE_WITH = re.compile(r"\b(?:m/|m\.|med|i tomat)\s*(\S.*)", re.IGNORECASE)


def same(product: Any, heading: str, small_print: str = "") -> bool:
    """Is an avis offer for the same thing as a product, so that its price can be compared
    with the product's? The heading is judged as an ingredient of the product's name would
    be, and what its small print says it is made with ("M/HVIDLØG") must be there too."""
    name = str(_field(product, "name") or "")
    if (piece := in_offer(name, heading, small_print)) is None:
        return False
    underline = str(_field(product, "underline") or "")
    if "usaltet" in parts(underline) and "usaltet" not in parts(f"{piece} {small_print}"):
        return False
    made_with = _MADE_WITH.search(underline)
    if made_with is None:
        return True
    there = label_of({"name": piece, "underline": small_print})
    return _meaning(parts(made_with[1])) & THINGS <= _widened(there.name | there.print)


# ------------------------------------------------------------------ the line


# What a recipe's note may say of which one it is, beside how it is cut and cooked.
_WHICH = _set(
    "rød gul grøn orange hvid sort brun blå mørk lys fuldkorn grov stærk mild sød marineret syltet røget gravad "
    "varmrøget koldrøget saltet usaltet tørret soltørret fersk frossen silke hvede majs rug spelt havre soja kokos "
    "mandel ris knold blad hoved ubehandlet let bred fast"
)
_PACKED = re.compile(r"\b(?:dåser?|ds|glas|gl)\b", re.IGNORECASE)
_LIES_IN = re.compile(
    r"^i (?:egen )?(?:olie|olivenolie|vand|lage|saltlage|tomat\w*|juice|eddike)\b", re.IGNORECASE
)
_WITHOUT = re.compile(
    r"^uden (?:tilsat )?(?:sukker|mælk|nødder|gluten|laktose|salt|alkohol|æg|sødemiddel)\b",
    re.IGNORECASE,
)
_NOT_WHICH = re.compile(
    r"^(?:eller|fx|f\.? ?eks|til|\+|\d|[½¼¾⅓⅔])|\b(?:og|eller|del|delen)\b", re.IGNORECASE
)
_WISH = re.compile(r"^(?:gerne|evt\.?|eventuelt|helst)\s+", re.IGNORECASE)


def container(amount: str, note: str = "") -> str | None:
    """Is an ingredient in a can ("dåse") or a jar ("glas")? Its amount says so ("2 dåser"),
    or its note ("400 g tomater (dåse)")."""
    for text in (re.sub(r"^[\d\s½¼¾⅓⅔⅛/.,x-]+", "", amount), *re.split(r"[;,]", note)):
        if (found := _PACKED.search(text)) and len(text.split()) <= 3:
            return "dåse" if found.group(0).lower().startswith("d") else "glas"
    return None


def said(ingredient: dict[str, Any]) -> str:
    """A recipe's ingredient by everything it says of which one to buy: the name with the
    colour, kind and diet of its note ("peber", "rød": rød peber), what it lies in ("tun",
    "i olie") and its can or jar where the bare name is the fresh thing ("1 dåse
    champignon"). How it is cut and cooked stays in the note."""
    name = " ".join(str(ingredient.get("name") or "").split())
    note, amount = str(ingredient.get("note") or ""), str(ingredient.get("amount") or "")
    if not name or not (note or amount):
        return name
    front: list[str] = []
    back: list[str] = []
    there = read(name)
    for piece in (p.strip(" .") for p in re.split(r"[;,]", note)):
        wish = _WISH.match(piece)
        text = piece[wish.end() :] if wish else piece
        if _WITHOUT.match(text):
            back.append(text)
        elif not text or text.lower() in name.lower() or _NOT_WHICH.search(text):
            continue
        elif _LIES_IN.match(text):
            back.append("" if read(f"{name} {text}").parts == there.parts else text)
        elif len(words := text.split()) <= 2 and (meant := read(text).parts):
            if not wish and any(there.things & set(_IS.get(p, ())) for p in meant):
                front += words  # "ost (cheddar)": which of them it is
                continue
            # "Gerne røde" is a wish, "gerne glutenfri" is what someone at the table needs.
            if meant <= _DIETS or (meant <= _WHICH and not wish):
                front += words if not meant <= there.parts else []
        elif not wish and (more := read(f"{name} {text}").parts - there.parts) and more <= _WHICH:
            back.append(text)  # "tacosauce", "medium": the mild one, said with the name
    full = " ".join([*front, name, *(b for b in back if b)])
    asked = read(full)
    packed = container(amount, note)
    as_is = asked.parts & (_JAR_TOO | {"sauce"})
    if "bønne" in asked.parts and asked.parts & _set("sort hvid brun rød"):
        as_is |= {"bønne"}  # no fresh ones of these
    if packed and asked.things and asked.things <= _VEG and not as_is:
        return f"{full} på {packed}"
    return full


def meant(ingredient: dict[str, Any]) -> str:
    """The same, for judging a product: in a can or a jar whatever it is ("1 dåse bønner")."""
    name = said(ingredient)
    packed = container(str(ingredient.get("amount") or ""), str(ingredient.get("note") or ""))
    return asked_for({"name": name, "tin": packed}) if packed else name


def asked_for(line: dict[str, Any], free: Iterable[str] = ()) -> str:
    """A line's own words, with the diet words its name lost on the way and those the
    family needs said ("glutenfri")."""
    name = str(line.get("name") or "")
    tin = line.get("tin") or str(line.get("unit") or "").lower().startswith("dåse")
    parts_said = read(name).parts if tin else frozenset()
    if parts_said & (_VEG | _BEANS) and not parts_said & {"dåse", "glas", "sauce", "pesto"}:
        # "Bønner, 1 dåse" are no fresh ones, nor dried.
        name = f"{name} på {tin if tin == 'glas' else 'dåse'}"
    low = name.lower()
    return " ".join([name, *(w for w in (*(line.get("diet") or ()), *free) if w not in low)])


def settle(
    line: dict[str, Any], product: Any = None, *, prices: bool = True, free: Iterable[str] = ()
) -> None:
    """Say how sure a line is, now that it is as it will be bought.

    The only place a ``confidence`` becomes "high". A route that already knows the
    product is doubtful leaves "low" on the line, and that stays. ``product``: the one
    of another shop, for a line bought there. ``prices``: False in a shop without
    products online, where a line is just its own words on a list. ``free``: what the
    family must have said on it as well ("glutenfri").
    """
    bought = product or line.get("product")
    if not bought and (item := line.get("avis_item")):
        # As the avis has it, put there because its heading is the line.
        heading = str(item.get("name") or "").removesuffix("(tilbud)")
        line["confidence"] = "high" if in_offer(asked_for(line, free), heading) else "medium"
        return
    if not bought:
        # Its own words on the list can't be wrong, but a shop with products has none.
        line["confidence"] = "low" if prices and not line.get("must_have") else "high"
        return
    if line.get("must_have") or line.get("reviewed") or line.get("remembered"):
        line["confidence"] = "high"  # the family's own: just this product for just this
        return
    if line.get("confidence") == "low":
        if not line.get("note"):
            line["note"] = f"Tjek varen: {fits(asked_for(line, free), bought)[1]}".rstrip(": ")
        return
    if unread := line.get("amount_unread"):
        # The recipe's amount can't be read ("1/0 dl"): one package, and they are told.
        line["confidence"] = "medium"
        line["note"] = f"Mængden kan ikke læses: “{unread}”"
        return
    own = bool(line.get("trusted") and line.get("product_id") == _field(bought, "id"))
    sure, why = fits(asked_for(line, free), bought, chosen=own)
    # The right thing, but nobody knows how many (needs.py): that is asked too.
    line["confidence"] = "high" if sure and not line.get("count_unsure") else "medium"
    if not sure and not line.get("note"):
        line["note"] = f"Tjek varen: {why}"
