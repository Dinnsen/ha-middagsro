"""What the family wrote for the week, read once.

"Fisk tirsdag og kylling torsdag, fredag er vi ikke hjemme, brug fløden" is four things:
a kind of dinner on two days, a day without one, and something to use. ``read_note`` makes
each of them a ``Want``, and everybody who needs to know (the choice of dishes, *Skift ret*,
the shopping list, the check of the finished plan) asks the same two questions here:
``fits_want`` (is this dish what they meant?) and ``is_food`` (is this the thing they
have?). Each with an idea of its own is how a family that wrote "brug fløden" was told to
buy cream.

Nothing the family wrote disappears: what can't be read is a "remark", which goes to the AI
as it stands and is mentioned on the plan. A dish, a food or a kind of dinner must be known
as one; "lørdag kommer mormor" is a remark and no dish.

Only words in here: no Home Assistant, no shop, no AI.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable
from dataclasses import dataclass, field, replace
from datetime import date, timedelta
from functools import lru_cache
from itertools import pairwise
import re
from typing import TYPE_CHECKING

from .dishes import dish_key
from .ingredients import spec_for
from .lexicon import THINGS
from .linking import kind_of
from .safety import has_food
from .words import _stem, _tokens

if TYPE_CHECKING:
    from .week import Dish

WEEKDAYS = ("mandag", "tirsdag", "onsdag", "torsdag", "fredag", "lørdag", "søndag")
QUICK = 35  # minutes from start to table, when the family only says it must be quick


@dataclass(frozen=True, slots=True)
class Want:
    """One thing the family wrote.

    kind: "dish" (a dish, a food or a kind of dinner), "not" (leave it out), "use" (use it
    up), "most" (no more often than ``number``), "extra" (cook for one meal more), "quick", "slow", "cheap", "new", "away"
    (no dinner), "rest", "norest" (leftovers or
    not), "people" (so many eat), "guests" (so many more), "off" (about a day that isn't on
    the plan) or "remark" (for the AI, and said on the plan).
    """

    kind: str
    text: str  # as they wrote it
    words: tuple[str, ...] = ()
    day: date | None = None
    before: date | None = None  # the last day it may be
    after: date | None = None  # the first day it may be
    number: float = 0  # people, guests, minutes, times, or how much there is of a thing
    unit: str = ""

    def on(self, day: date) -> bool:
        """May it be this day?"""
        return (
            (self.day is None or self.day == day)
            and (self.before is None or day <= self.before)
            and (self.after is None or day >= self.after)
        )


# ------------------------------------------------------------------ the words

# A word the family uses, and the kind of dinner it is.
_CATEGORIES: dict[str, tuple[str, ...]] = {
    "fisk": ("fisk", "fiskeret", "fiskemad"),
    "skaldyr": ("skaldyr",),
    "kød": ("kød", "kødret", "kødretter"),
    "vegetar": ("vegetar", "vegetarisk", "vegetariske", "vegetarret", "vegetarretter", "vegetarmad", "kødfri", "kødfrit", "kødfrie", "grønt", "grøn", "veggie", "vegansk", "plantebaseret"),
    "okse": ("okse", "oksekød"),
    "gris": ("svin", "svinekød", "gris", "grisekød", "flæskekød"),
    "kylling": ("kylling", "fjerkræ"),
    "lam": ("lam", "lammekød"),
    "and": ("and",),
    "suppe": ("suppe", "supper"),
    "pasta": ("pasta", "pastaret", "pastaretter"),
    "gryde": ("gryderet", "gryderetter", "gryde", "simremad", "simreret", "gryderetten"),
    "ris": ("ris",),
    "nudler": ("nudler", "nudelret"),
    "kartofler": ("kartofler", "kartoffel"),
    "salat": ("salat", "salater"),
    "wok": ("wok", "wokret"),
    "asiatisk": ("asiatisk", "asiatiske", "kinesisk", "thai", "thailandsk", "thaimad", "japansk", "koreansk", "vietnamesisk"),
    "indisk": ("indisk", "indiske"),
    "italiensk": ("italiensk", "italienske"),
    "mexicansk": ("mexicansk", "mexikansk", "mexicanske", "texmex"),
    "græsk": ("græsk", "græske"),
    "dansk": ("dansk", "danske", "gammeldags"),
    "stærk": ("stærkt", "stærk", "stærke", "spicy", "krydret"),
    "ovn": ("ovnret", "ovnretter"),
    "hakket": ("hakket", "hakkekød", "fars", "hakkekødsret"),
    "nødder": ("nødder", "nød"),
    "svampe": ("svampe", "svamp"),
}  # fmt: skip
_CATEGORY = {word: name for name, words in _CATEGORIES.items() for word in words}
_CUISINE = {
    "asiatisk": r"wok|nudl|nudel|soja|soya|teriyaki|hoisin|thai|kokos|sesam|ramen|gyoza|pad |stegte ris|kina|korea|asiatisk|østers",
    "indisk": r"tandoori|masala|korma|naan|karry|curry|indisk|dahl|\bdal\b",
    "italiensk": r"pasta|lasagne|risotto|pizza|gnocchi|bolognese|carbonara|parmesan|pesto|italiensk|minestrone|spaghetti",
    "mexicansk": r"taco|tortilla|burrito|fajita|quesadilla|chili con|chili sin|enchilada|mexi",
    "græsk": r"græsk|tzatziki|feta|moussaka|souvlaki|gyros",
    "dansk": r"frikadelle|karbonade|krebinet|medister|hakkebøf|flæsk|boller i karry|forloren hare|brun sovs|persille ?sovs|persillesauce|gammeldags|dansk|stegt sild|rødspætte|biksemad|mørbradgryde|mørbradbøf|millionbøf|gullasch|tarteletter|hamburgerryg|grønlangkål|gule ærter|skipperlabskovs|fiskefrikadelle",
    "stærk": r"chili(?!flager)|spicy|stærk|harissa|sriracha|jalape|tandoori|vindaloo|karrypasta|arrabbiata|sambal",
    "ovn": r"i fad|i ovn|ovnbagt|ovnstegt|lasagne|gratin|bagt",
}  # fmt: skip
_CUISINE_RE = {name: re.compile(words) for name, words in _CUISINE.items()}

# Dishes Danish families ask for by name, whether or not a recipe is at hand.
_DISHES = frozenset(
    [
        "pizza",
        "lasagne",
        "burger",
        "burgere",
        "hamburger",
        "taco",
        "tacos",
        "tortilla",
        "burrito",
        "burritos",
        "fajitas",
        "quesadilla",
        "quesadillas",
        "wrap",
        "wraps",
        "pita",
        "kebab",
        "falafel",
        "hotdog",
        "hotdogs",
        "toast",
        "sandwich",
        "frikadelle",
        "frikadeller",
        "fiskefrikadeller",
        "deller",
        "karbonader",
        "karbonade",
        "krebinetter",
        "krebinet",
        "hakkebøf",
        "hakkebøffer",
        "bøf",
        "bøffer",
        "pariserbøf",
        "millionbøf",
        "mørbradbøffer",
        "steak",
        "schnitzel",
        "wienerschnitzel",
        "cordon",
        "stroganoff",
        "gullasch",
        "gulasch",
        "goulash",
        "ragout",
        "chili",
        "carne",
        "sin",
        "con",
        "bolognese",
        "kødsovs",
        "carbonara",
        "spaghetti",
        "makaroni",
        "gnocchi",
        "ravioli",
        "risotto",
        "paella",
        "biryani",
        "karry",
        "curry",
        "korma",
        "masala",
        "tandoori",
        "butter",
        "tikka",
        "boller",
        "kødboller",
        "fiskeboller",
        "medister",
        "medisterpølse",
        "pølser",
        "pølse",
        "pølseret",
        "pølsemix",
        "tærte",
        "tærter",
        "quiche",
        "omelet",
        "æggekage",
        "frittata",
        "pandekager",
        "pandekage",
        "flæskesteg",
        "andesteg",
        "and",
        "gås",
        "steg",
        "grydesteg",
        "oksesteg",
        "kalvesteg",
        "nakkesteg",
        "hamburgerryg",
        "kotelet",
        "koteletter",
        "ribbensteg",
        "spareribs",
        "ribeye",
        "entrecote",
        "culotte",
        "roastbeef",
        "mørbrad",
        "mørbradgryde",
        "forloren",
        "hare",
        "farsbrød",
        "bixemad",
        "biksemad",
        "biks",
        "tarteletter",
        "hønsesalat",
        "hønsekødsuppe",
        "hønsesuppe",
        "tomatsuppe",
        "kartoffelsuppe",
        "græskarsuppe",
        "blomkålssuppe",
        "løgsuppe",
        "fiskesuppe",
        "aspargessuppe",
        "minestrone",
        "ramen",
        "pho",
        "gazpacho",
        "moussaka",
        "tzatziki",
        "souvlaki",
        "gyros",
        "pie",
        "shepherds",
        "fishcakes",
        "fiskefilet",
        "fiskefileter",
        "fishandchips",
        "chips",
        "rødspætte",
        "sushi",
        "poke",
        "bowl",
        "bowls",
        "nachos",
        "enchiladas",
        "enchilada",
        "teriyaki",
        "satay",
        "thaigryde",
        "nudelsuppe",
        "grønlangkål",
        "ærter",
        "skipperlabskovs",
        "labskovs",
        "stuvning",
        "brunkål",
        "kålrouletter",
        "rouletter",
        "paneret",
        "panerede",
        "nuggets",
        "wokret",
        "bourguignon",
        "coq",
        "vin",
        "au",
        "ossobuco",
        "osso",
        "buco",
        "pulled",
        "pork",
        "brisket",
        "rugbrødsmadder",
        "smørrebrød",
        "rugbrødsmad",
        "flæskesvær",
        "flæsk",
        "stegt",
        "dumplings",
        "gyoza",
        "forårsruller",
        "shawarma",
        "couscoussalat",
        "pastasalat",
        "kartoffelsalat",
        "caesar",
        "lammekølle",
        "lammekoteletter",
        "mos",
        "kartoffelmos",
        "fritter",
        "pommes",
        "grill",
        "grillmad",
        "røsti",
        "rösti",
        "tapas",
        "fondue",
        "raclette",
        "cannelloni",
        "pastaret",
        "grød",
        "risengrød",
        "boeuf",
    ]
)
# The same dinner under two names.
_ALSO = {
    "bolognese": ("kødsovs", "ragu"), "kødsovs": ("bolognese", "ragu"), "spaghetti": ("kødsovs", "bolognese"),
    "bøf": ("bøffer", "entrecote", "steak", "ribeye"), "bøffer": ("bøf", "entrecote"), "steak": ("bøf", "entrecote"),
    "karbonader": ("krebinetter",), "krebinetter": ("karbonader",), "taco": ("tacos",), "tacos": ("taco",),
    "tærte": ("quiche",), "wrap": ("tortilla", "fladbrød", "wraps"), "wraps": ("tortilla", "fladbrød", "wrap"),
    "tortilla": ("wraps", "tacos", "burrito", "fajita"), "burger": ("burgere",), "burgere": ("burger",),
    "gullasch": ("goulash", "gulasch"), "gulasch": ("gullasch", "goulash"), "goulash": ("gullasch",),
    "omelet": ("æggekage",), "æggekage": ("omelet", "frittata"), "steg": ("stege",), "hamburger": ("burger",),
    "medister": ("medisterpølse",), "medisterpølse": ("medister",), "deller": ("frikadeller",),
    "flæsk": ("flæskesteg",), "kebab": ("shawarma", "gyros"), "thaigryde": ("thai",), "biksemad": ("biks",),
}  # fmt: skip
# Words of those that say nothing alone ("boller i karry", "chili con carne").
_PART_OF_NAME = {"con", "sin", "carne", "au", "vin", "coq", "osso", "buco", "cordon", "stegt", "butter",
                 "boeuf", "paneret", "panerede", "forloren", "pulled", "fishandchips"}  # fmt: skip

_FILLER = frozenset(
    ["vi", "vil", "gerne", "have", "har", "på", "om", "til", "spise", "spiser", "skal", "der", "være", "er", "en", "et", "den", "det", "de", "lave", "laver", "lav", "laves", "aften", "aftenen", "aftensmad", "aftensmaden", "middag", "middagen", "dag", "dagen", "dage", "og", "så", "også", "ønsker", "ønske", "ønsket", "kunne", "godt", "lyst", "noget", "nogle", "nogen", "med", "ret", "retter", "retten", "fra", "i", "må", "måtte", "at", "som", "for", "mad", "maden", "uge", "ugen", "ugens", "denne", "her", "hver", "hverdag", "inden", "før", "senest", "efter", "kun", "lidt", "resten", "rest", "af", "altid", "helst", "måske", "os", "jer", "jeg", "mig", "min", "mit", "mine", "vores", "man", "når", "derhjemme", "hjemme", "bare", "blive", "bliver", "kan", "skulle", "ville", "tænke", "mig", "være", "bedst", "bedste", "gode", "god", "dejlig", "dejligt", "eventuelt", "evt", "gang", "gange", "par", "flere", "mindst", "enten", "eller", "ellers", "igen", "snart", "hvis", "nok", "nu", "da", "ad", "over", "under", "mellem", "uden", "ikke", "ingen", "intet", "undgå", "aldrig", "nul", "allerede", "ligger", "står", "brug", "bruge", "bruger", "bruges", "brugt", "opbruges", "opbrug", "opbruge", "få", "får", "fået", "tøm", "tømme", "holder", "udløber", "udløbe", "dato", "datoen", "gammel", "gamle", "væk", "køleskabet", "køleskab", "køleren", "køkkenet", "fryseren", "fryser", "frys", "skabet", "lager", "laget", "opskrift", "opskrifter", "menu", "menuen", "plan", "planen", "madplan", "madplanen", "næste", "kommende", "hele", "alle", "alt", "begge", "to", "tak", "please", "venligst", "hej", "kære", "mvh", "hilsen", "sammen", "serveret", "server", "servere", "lækker", "lækkert", "lækre", "denne", "dette", "disse", "meget", "mere", "mest", "mindre", "minutter", "minut", "min", "timer", "time", "kg", "g", "gram", "ml", "dl", "cl", "l", "liter", "stk", "styk", "pakke", "pakker", "pk", "pose", "poser", "dåse", "dåser", "bæger", "bægre", "glas", "bundt", "bøtte", "karton", "halv", "halvt", "halve", "hel", "helt", "rigtig", "rigtige", "almindelig", "almindelige", "selv", "tilbage", "overs", "tirsdags", "onsdags", "samme", "sådan", "ca", "cirka", "omkring", "først", "sidst", "start", "starten", "midt", "slutningen", "weekend", "weekenden", "hverdage", "hverdagene", "hverdagen", "hjemmelavet", "hjemmelavede", "serveres", "tilbehør", "spises", "evt.", "ekstra", "mangler", "elsker", "hverken", "heller", "men", "samt", "plus", "derfor", "fordi", "del", "dele", "d", "kl", "ske", "sker", "tid", "tage", "tager", "klassisk", "klassiske", "brun", "ny", "nye", "nyt", "nemlig", "jo", "vist", "vælg", "vælge", "husk", "huske", "and&"]
) - {"and&"}  # fmt: skip
_KEEP_FILLER = {"to"}

_NUMBERS = {
    "en": 1, "ene": 1, "én": 1, "et": 1, "ét": 1, "to": 2, "tre": 3, "fire": 4, "fem": 5, "seks": 6, "syv": 7, "otte": 8,
    "ni": 9, "ti": 10, "elleve": 11, "tolv": 12, "tretten": 13, "fjorten": 14, "femten": 15, "par": 2,
}  # fmt: skip
_UNITS = {
    "g": "g", "gram": "g", "gr": "g", "kg": "kg", "kilo": "kg", "ml": "ml", "cl": "cl", "dl": "dl", "l": "l",
    "liter": "l", "stk": "stk", "styk": "stk", "pakke": "pk", "pakker": "pk", "pose": "pk", "poser": "pk",
    "dåse": "pk", "dåser": "pk", "bæger": "pk", "bægre": "pk", "bundt": "pk", "karton": "pk",
}  # fmt: skip
_EMOJI = {"🍕": " pizza ", "🐟": " fisk ", "🌮": " tacos ", "🍔": " burger ", "🍝": " pasta ", "🍲": " suppe ",
          "🥗": " salat ", "🍗": " kylling ", "🍣": " sushi "}  # fmt: skip

_WISHES_FOR = re.compile(
    r"\b(?:vil (?:\w+ )?(?:gerne|godt)|gerne have|lyst til|ønsker|lav|laver|lave|kunne godt tænke|må gerne|en ret med)\b"
)
_NOT = re.compile(
    r"\b(?:ikke|ingen|intet|uden|undgå|aldrig|nul|træt(?:te)? af|kan ikke lide|gider ikke|dropper?|hverken|heller)\b"
)
_LESS = re.compile(
    r"\b(?:mindre|ikke (?:så|for|alt for) (?:meget|mange)|ikke kun|ikke (?:glemme|hver dag)|glem ikke|i træk|hver anden)\b"
)
_USE = re.compile(
    r"\b(?:brug|bruges?|bruger|opbruges?|opbrug|brugt|udløber|for gammel|for gamle|tøm(?:me)?|rest(?:en|erne)? af"
    r"|skal væk|skal (?:\w+ )?spises|spist op|har overs?|til overs|bliver dårlige?|holder (?:kun )?(?:til|indtil))\b"
)
_HAVE = re.compile(
    r"\b(?:vi har|har vi|har allerede|jeg har|i (?:\w+ )?(?:fryseren|køleskabet|fryser|køleskab|køleren)|på lager|ligger)\b"
)
_AWAY = re.compile(
    r"\bikke hjemme\b|\bspiser? ude\b|\bspise ude\b|\bude (?:og|at) spise\b|\b(?:er|alle) (?:vi )?(?:ude|væk|bortrejst)\b|\bvi væk\b"
    r"|\bpå (?:ferie|restaurant|tur|weekend)\b|\btake ?-?away\b|\bbestiller\b|\bhenter (?:vi )?\w*\b"
    r"|\bspiser? (?:vi )?(?:hos|ved)\b|\btil (?:middag|mad|spisning) hos\b|\binviteret\b"
    r"|\b(?:ingen|ikke|uden) (?:\w+ )?(?:aftensmad|madlavning|middag)\b|\bingen mad\b|\bikke (?:lave|laves|laver) (?:mad|noget)\b"
    r"|\blaver (?:vi )?ikke (?:aftens)?mad\b"
    r"|\bspring\w* (?:[\w§]+ )*over\b|\bskipp?\w*\b|\bskal ikke (?:laves|have|bruge) (?:aftens)?mad\b|\bspiser? på\b|\bfri for (?:at lave )?mad\w*"
)
_WE = re.compile(r"\b(?:vi|alle|hele familien|ingen)\b")
_REST = re.compile(r"\b(?:rester(?:ne)?|restedag|restemad|resteaften|restermad|genopvarmet)\b")
_QUICK = re.compile(
    r"\b(?:hurtig\w*|nemt?|nemme|lynhurtig\w*|gå(?:r)? stærkt|travlt?|travle|lidt tid|kort tid|ikke (?:\w+ )?(?:meget )?tid"
    r"|ikke (?:for |så )?(?:besværlig\w*|tidskrævende|lang tid)|hverdagsnem\w*)\b"
)
_MINUTES = re.compile(
    r"\b(?:højst|maks\w*|max\w*|under|på|ca|cirka|mindre end)\.? (\d{1,3}) ?min\w*|\b(\d{1,3}) ?min\w* (?:max|maks|højst)"
    r"|\b(?:ikke|ingen(?: \w+)?|aldrig) (?:over|mere end|længere end) (\d{1,3}) ?min\w*"
)
# Time said in words: "en halv time" is 30 minutes.
_TIME_WORDS = (
    (re.compile(r"\b(?:en )?halvanden time\b"), "90 min"),
    (re.compile(r"\b(?:en )?halv time\b"), "30 min"),
    (re.compile(r"\btre kvarter\b"), "45 min"),
    (re.compile(r"\b(?:et )?kvarter\b"), "15 min"),
    (re.compile(r"\b(?:en|1) time\b"), "60 min"),
)
# "Lav ekstra mandag": that dinner is cooked for one more meal (a lunch, a box for work).
_EXTRA = re.compile(
    r"\b(?:lav|lave|laver|kog|koge|koger|gerne|der skal være)\s+(?:ekstra|dobbelt|mere|nok til (?:to|2) dage)"
    r"(?:\s+(?:mad|portion(?:er)?|op))?\b(?=\s*(?:§|$|til\b|så\b|af\s+(?:aftensmaden|maden|retten)))"
)
_SLOW = re.compile(r"\b(?:god tid|masser af tid|bedre tid|rigelig tid|tid til at)\b")
_CHEAP = re.compile(
    r"\b(?:billig\w*|spare|sparer|økonomisk\w*|ikke (?:for |så )?dyrt?|stram uge|sidst på måneden)\b"
)
_NEW = re.compile(
    r"\b(?:noget (?:helt )?nyt|nye? (?:ret|retter|opskrift|opskrifter)|ikke har (?:prøvet|fået|smagt)|aldrig har (?:prøvet|fået|smagt)|noget andet end|anderledes)\b"
)
_NUMBER = r"(\d{1,2}|to|tre|fire|fem|seks|syv|otte|ni|ti|elleve|tolv)"
_GUESTS = re.compile(
    rf"\b{_NUMBER} (?:\w+ )?(?:spise)?gæst(?:er)?\b|\b{_NUMBER} (?:\w+ )?(?:ekstra|mere|flere)\b"
    rf"|\bbesøg af {_NUMBER}\b|\bekstra {_NUMBER}\b|\b{_NUMBER} (?:\w+ )?(?:kommer|venner|veninder)\b"
)
_PEOPLE = re.compile(
    rf"\b(?:er|bliver|spiser) (?:vi )?(?:kun |nok |i alt |bare |alle )*{_NUMBER}\b(?! (?:ekstra|mere|flere|gange|\w*gæst))"
    rf"|\b(?:til|for) {_NUMBER} (?:personer|mennesker|voksne|pers)\b|\b{_NUMBER} (?:personer|til bords|spisende|mennesker)\b"
)
_ALONE = re.compile(r"\b(?:jeg er alene|er jeg alene|kun mig|alene hjemme)\b(?! og)")
_ONE_MORE = re.compile(
    r"\b(?:mormor|morfar|farmor|farfar|svigermor|svigerfar|bedstemor|bedstefar|oldemor|onkel|moster|faster|tante"
    r"|naboen|kæresten|en ven|en veninde|en kammerat|en gæst)\s+(?:spiser|kommer|er)\s+med\b"
)
_BEFORE = re.compile(r"\b(?:inden|før)\b")
_LATEST = re.compile(
    r"\b(?:senest|til og med|holder (?:kun |sig )*(?:til|indtil)|udløber|indtil|sidste dato)\b"
)
_AFTER = re.compile(r"\b(?:efter|fra og med|tidligst|fra)\b")
_ANY_DAY = re.compile(
    r"\b(?:en (?:af )?dagen?e?|en gang|en af dagene|i løbet af ugen|denne uge|i ugen|en aften)\b"
)
_MOST = re.compile(
    rf"\b(?:højst|max\w*|maks\w*|ikke (?:mere|oftere|flere gange) end|kun) {_NUMBER}? ?(?:én|en|ét|et)? ?gang(?:e)?(?: om ugen| i ugen)?\b"
)
_TIMES = re.compile(
    rf"\b{_NUMBER} (?:gange|dage|aftener)(?: om ugen)?\b|\b(?:et )?(par) (?:gange|dage)\b"
)
# No food, though a compound or a slip of the pen may look like one.
_NO_FOOD = frozenset(
    [
        "mormor",
        "morfar",
        "farmor",
        "farfar",
        "mor",
        "far",
        "bedste",
        "oldemor",
        "søster",
        "bror",
        "fætter",
        "kusine",
        "familie",
        "familien",
        "børn",
        "børnene",
        "barnet",
        "datter",
        "søn",
        "venner",
        "veninder",
        "ven",
        "veninde",
        "naboen",
        "naboer",
        "gæst",
        "gæster",
        "gæsterne",
        "fest",
        "festen",
        "fødselsdag",
        "fødselsdage",
        "barnedåb",
        "konfirmation",
        "bryllup",
        "møde",
        "mødet",
        "arbejde",
        "arbejder",
        "job",
        "skole",
        "skolen",
        "skolefest",
        "børnehave",
        "fodbold",
        "håndbold",
        "svømning",
        "gymnastik",
        "træning",
        "træner",
        "spejder",
        "musik",
        "koncert",
        "teater",
        "biograf",
        "biografen",
        "bio",
        "tur",
        "turen",
        "ferie",
        "rejse",
        "rejser",
        "forældremøde",
        "julefrokost",
        "frokost",
        "morgenmad",
        "lægen",
        "tandlæge",
        "tandlægen",
        "kamp",
        "stævne",
        "sport",
        "ridning",
        "dans",
        "danser",
        "korsang",
        "besøg",
        "kommer",
        "sover",
        "overnatter",
        "cykler",
        "løber",
        "fri",
        "friaften",
        "tv",
        "film",
        "hygge",
        "hyggeligt",
        "hyggelig",
        "travl",
        "sent",
        "tidligt",
        "tidlig",
        "sen",
        "klokken",
        "jul",
        "juleaften",
        "nytår",
        "nytårsaften",
        "påske",
        "pinse",
        "helligdag",
        "regn",
        "sol",
        "vejret",
        "varme",
        "varmt",
        "kulde",
        "koldt",
        "vinter",
        "sommer",
        "dagligt",
        "planlagt",
        "helligt",
        "kold",
        "varm",
        "syg",
        "syge",
        "kage",
        "kager",
        "lagkage",
        "dessert",
        "desserten",
        "slik",
        "popcorn",
        "kaffe",
        "is",
        "bar",
        "hjerte",
        "skrue",
        "drik",
        "drikke",
        "vand",
        "salt",
        "olie",
    ]
)
# Said of a dinner, and never one: what stands beside it.
_BESIDE = frozenset({"sovs", "sovsen", "sauce", "dressing", "råkost", "flûtes", "flutes"})


def _close(one: str, other: str, most: int) -> bool:
    """Is a word another with a slip of the pen or two (a letter left out, too many,
    another, or two turned round)?"""
    if abs(len(one) - len(other)) > most:
        return False
    before2: list[int] = []
    before = list(range(len(other) + 1))
    for i, a in enumerate(one, 1):
        row = [i]
        for j, b in enumerate(other, 1):
            cost = min(before[j] + 1, row[j - 1] + 1, before[j - 1] + (a != b))
            if i > 1 and j > 1 and a == other[j - 2] and one[i - 2] == b:
                cost = min(cost, before2[j - 2] + 1)
            row.append(cost)
        before2, before = before, row
    return before[-1] <= most


@lru_cache(maxsize=4096)
def _weekday(word: str) -> int | None:
    """The weekday a word is: "tirsdag", "tirsdagen", "fredagsmad", "onsdg"."""
    if word in ("fridag", "middag", "hverdag", "forsdag"):
        return None
    for number, name in enumerate(WEEKDAYS):
        if word in (name, f"{name}en", f"{name}s", f"{name}saften", f"{name}aften", f"{name}smad"):
            return number
    short = {"tirs": 1, "tir": 1, "ons": 2, "tors": 3, "tor": 3, "fre": 4, "lør": 5}
    if word in short:
        return short[word]
    if (len(word) >= 5 and word[0] in "mtoflsø" and "d" in word) or word.endswith("ag"):
        near = [n for n, name in enumerate(WEEKDAYS) if _close(word, name, 1)]
        if len(near) == 1 and len(word) >= 5:
            return near[0]
    return None


_FORMS = (("erne", "er"), ("ene", "e"), ("ene", ""), ("en", "e"), ("et", "e"), ("en", ""), ("et", ""),
          ("n", ""), ("t", ""))  # fmt: skip


@lru_cache(maxsize=4096)
def bare(word: str) -> str:
    """ "Fløden" is fløde, "gulerødderne" gulerødder: as the catalogue writes it."""
    if word in _CATEGORY or word in _DISHES:
        return word
    known = ""
    for end, put in _FORMS:
        if word.endswith(end) and len(word) > len(end) + 2:
            short = word[: -len(end)] + put
            if short in _CATEGORY or short in _DISHES:
                return short
            if (entry := spec_for(short).entry) is None:
                known = known or (short if short in THINGS else "")
                continue
            if short in (entry.key, *entry.aliases):
                return short
            known = known or short
    return known if known and spec_for(word).entry is None else word


@lru_cache(maxsize=1)
def _vocabulary() -> tuple[str, ...]:
    """The words a slip of the pen may have been."""
    words = {*_CATEGORY, *(_DISHES - _PART_OF_NAME)}
    for thing in THINGS:
        words |= {w for w in _tokens(str(thing)) if len(w) > 4 and spec_for(w).entry is not None}
    return tuple(sorted(w for w in words if len(w) > 4))


@lru_cache(maxsize=4096)
def _known(word: str, names: frozenset[str] = frozenset()) -> str | None:
    """The food, dish or kind of dinner a word is, in its plain form; None for any other."""
    if word in _NO_FOOD or len(word) < 2:
        return None
    if word in _CATEGORY or word in _DISHES or word in names or word in _BESIDE:
        return word
    plain = bare(word)
    if (
        plain in _CATEGORY
        or plain in _DISHES
        or (plain in THINGS and spec_for(plain).entry is None and plain not in _FILLER)
    ):
        return plain
    if spec_for(plain).entry is not None:
        # The catalogue knows "lasange" too; the recipes don't.
        near = [d for d in _DISHES if len(d) > 5 and d[0] == plain[0] and _close(plain, d, 1)]
        return near[0] if len(near) == 1 else plain
    return _without_ending(word)


_DISH_ENDS = ("gryde", "gryderet", "suppe", "salat", "tærte", "frikadeller", "boller", "lasagne",
              "risotto", "karry", "curry", "pasta", "bøffer", "steg", "wok")  # fmt: skip


def _without_ending(word: str) -> str | None:
    """ "Fiskeaften", "pastaret", "pizzadag": the food before the ending; "linsegryde",
    "kyllingesuppe": a dish of a food, as it is."""
    for end in _DISH_ENDS:
        head = word.removesuffix(end)
        if head != word and len(head) > 2:
            for short in (head, head.removesuffix("s"), head.removesuffix("e"), head[:-1]):
                if len(short) > 2 and (short in _CATEGORY or spec_for(short).entry is not None):
                    return word
    for end in ("dag", "aften", "ret", "retter", "middag", "mad", "dagen"):
        if word.endswith(end) and len(word) > len(end) + 2:
            for short in (word[: -len(end)], word[: -len(end)].removesuffix("s").removesuffix("e")):
                if short in _CATEGORY or short in _DISHES or spec_for(short).entry is not None:
                    return short
    return None


@lru_cache(maxsize=4096)
def _corrected(word: str, names: frozenset[str] = frozenset()) -> str | None:
    """A misspelt food or dish, when it can only be one ("kyling", "lasange")."""
    if len(word) < 5 or word in _NO_FOOD or word in _FILLER:
        return None
    near = [w for w in _vocabulary() if w[0] == word[0] and _close(word, w, 1)]
    if not near and len(word) >= 8:
        near = [w for w in _vocabulary() if w[0] == word[0] and _close(word, w, 2)]
    plain = {bare(w) for w in near}
    if not plain:
        return None
    return min(plain, key=lambda w: (abs(len(w) - len(word)), w)) if len(plain) <= 3 else None


# ------------------------------------------------------------------ reading a sentence

_MONTHS = ("jan", "feb", "mar", "apr", "maj", "jun", "jul", "aug", "sep", "okt", "nov", "dec")
_DATE = re.compile(
    r"\b(?:d\.? ?|den )(\d{1,2})\b\.?(?: ?(?:jan|feb|mar|apr|maj|jun|jul|aug|sep|okt|nov|dec)\w*\.?)?"
    r"|\b(\d{1,2})/(\d{1,2})\b(?! ?(?:dl|l|kg|stk|tsk|spsk|time))"
    r"|\b(\d{1,2})\. ?(?:jan|feb|mar|apr|maj|jun|jul|aug|sep|okt|nov|dec)\w*"
)
_SPLIT = re.compile(
    r"\s*,\s*(?!\d)(?:og så |og |men |så )?|\s+(?:og så|og|men|samt|plus|eller|mens|fordi)\s+"
    r"|\s+så\s+(?!meget|mange|dyr|lang|besvær|tids|vidt|sent|tidlig)",
    re.IGNORECASE,
)
_DISH_DAY = re.compile(
    r"\b(taco|tacos|pizza|fiske?|burger|pasta|suppe|wok|grill|tapas|pandekage|nachos)"
    r"(mandag|tirsdag|onsdag|torsdag|fredag|lørdag|søndag)(?:en)?\b",
    re.IGNORECASE,
)
_ONE_WORD = (
    (re.compile(r"\btil og med\b", re.IGNORECASE), "indtil"),
    (re.compile(r"\bfra og med\b", re.IGNORECASE), "tidligst"),
    (re.compile(r"\bude og spise\b", re.IGNORECASE), "ude at spise"),
    (re.compile(r"\bfish (?:and|&|og|n) chips\b", re.IGNORECASE), "fishandchips"),
    (re.compile(r"\btake[ -]away\b", re.IGNORECASE), "takeaway"),
)
# A day in a normalised text: §d and its number on the plan (§d0 is the first), or §x when it
# isn't on it.
_DAY, _NTH = "§", "§d"


_POLITE = re.compile(
    r"\W*(?:hej|kære|(?:mange |på forhånd )*tak|hilsen|kh|mvh|venlig hilsen|knus)\b[^\d]{0,30}$", re.IGNORECASE
)  # fmt: skip


@dataclass(slots=True)
class _Part:
    """A piece of a sentence between two commas or "og"."""

    raw: str
    sep: str  # what stood before it
    low: str = ""
    days: list[date] = field(default_factory=list)
    off: bool = False  # about a day that isn't on the plan
    first: bool = False  # the day stands before what it is about
    before: date | None = None
    after: date | None = None
    words: list[str] = field(default_factory=list)  # food, dishes, kinds of dinner
    loose: list[str] = field(default_factory=list)  # words nobody knows
    amount: tuple[float, str] = (0, "")
    times: int = 0
    most: int = 0  # "pasta højst én gang": no more often than this
    less: bool = False  # "mindre pasta"
    neg: bool = False  # "ingen pasta"
    use: bool = False  # "brug pastaen"
    made: list[Want] = field(default_factory=list)


def _sentences(note: str) -> list[str]:
    """The note in sentences; "den 23.", "ca." and "ons." end none."""
    for emoji, word in _EMOJI.items():
        note = note.replace(emoji, word)
    found, start = [], 0
    for end in re.finditer(r"[\n;!?]+|\.(?=\s|$)", note):
        if end.group() == ".":
            before = re.search(r"(\w+)$", note[start : end.start()])
            follows = note[end.end() :].lstrip()
            word = before[1].lower() if before else ""
            short = word in ("ca", "evt", "fx", "max", "maks", "min", "pers", "stk", "d") or (
                word.isdigit() or (_weekday(word) is not None and len(word) < 5)
            )
            if short and follows and not follows[0].isupper():
                continue
        found.append(note[start : end.start()])
        start = end.end()
    return [" ".join(s.split()) for s in [*found, note[start:]] if re.search(r"\w", s)]


# The feast days that are dates: (day, month) of the one named.
# In this order: "lillejuleaften" before "juleaften", "anden juledag" before "juledag".
_FEASTS = (
    (re.compile(r"\blille ?juleaften(?:s\w*)?\b"), 23, 12),
    (re.compile(r"\bjuleaften(?:s\w*)?\b"), 24, 12),
    (re.compile(r"\banden ?juledag(?:s\w*)?\b"), 26, 12),
    (re.compile(r"\b(?:første ?)?juledag(?:s\w*)?\b"), 25, 12),
    (re.compile(r"\bnytårsaften(?:s\w*)?\b"), 31, 12),
    (re.compile(r"\bnytårsdag(?:s\w*)?\b"), 1, 1),
)


def _marks(text: str, days: list[date]) -> str:
    """A text in small letters with every day as a mark (§d0 for the plan's first)."""
    low = _DISH_DAY.sub(r"\1 \2", " ".join(text.lower().split()))  # "tacofredag"
    for rule, said in _TIME_WORDS:  # "en halv time"
        low = rule.sub(said, low)

    def mark(day: date | None) -> str:
        return f" {_NTH}{days.index(day)} " if day in days else f" {_DAY}x "

    def dated(found: re.Match[str]) -> str:
        number = int(found[1] or found[2] or found[4])
        month = int(found[3]) if found[3] else None
        same = [d for d in days if d.day == number and month in (None, d.month)]
        return mark(same[0] if same else None)

    # "2. juledag" is no 2 July.
    low = re.sub(
        r"\b([12])\. ?juledag", lambda f: "første juledag" if f[1] == "1" else "anden juledag", low
    )
    low = _DATE.sub(dated, low)

    def named(found: re.Match[str]) -> str:
        word = found[0].strip(".")
        if word == "søn" or (word == "man" and not found[0].endswith(".")):
            return found[0]
        if (number := _weekday(word)) is None:
            return found[0]
        return mark(next((d for d in days if d.weekday() == number), None))

    low = re.sub(r"[a-zæøå]+\.?", named, low)
    # "Juleaften er vi 8" is about the 24th, and no other day ("2. juledag" before "juledag").
    for pattern, number, month in _FEASTS:
        feast = next((d for d in days if d.day == number and d.month == month), None)
        low = pattern.sub(mark(feast), low)

    def group(wanted: Iterable[int]) -> str:
        return " ".join(mark(d) for d in days if d.weekday() in wanted) or f" {_DAY}x "

    low = re.sub(r"\b(?:i )?hverdage(?:ne)?\b", lambda _: group(range(5)), low)
    low = re.sub(r"\b(?:i )?weekend(?:en)?\b", lambda _: group((5, 6)), low)

    def span(found: re.Match[str]) -> str:
        first, last = int(found[1]), int(found[2])
        # "Fra fredag til søndag" on a plan from sunday: friday, saturday, and a sunday after it.
        end = last if first <= last else len(days) - 1
        return " ".join(f"{_NTH}{n}" for n in range(first, end + 1)) + (
            " " if first <= last else f" {_DAY}x "
        )

    low = re.sub(rf"(?:fra +)?{_NTH}(\d+) *(?:til|-|–) *{_NTH}(\d+)", span, low)
    # "Fredag den 23." is one day said twice.
    low = re.sub(rf"{_NTH}(\d+) +{_NTH}\1\b", rf"{_NTH}\1", " ".join(low.split()))
    return re.sub(rf"({_NTH}\d+) +{_DAY}x|{_DAY}x +({_NTH}\d+)", r"\1\2", low)


def _blank(text: str, found: re.Match[str]) -> str:
    """What was read is taken out, but the days in it."""
    kept = " ".join(re.findall(rf"{_DAY}\w+", found[0]))
    return f"{text[: found.start()]} {kept} {text[found.end() :]}"


def _number(found: re.Match[str]) -> int:
    text = next((g for g in found.groups() if g), "0")
    return int(text) if text.isdigit() else _NUMBERS.get(text, 0)


def _words(part: _Part, names: frozenset[str]) -> None:
    """The food, dishes and kinds of dinner in a part, how much of it, and what nobody knows."""
    tokens = re.findall(r"\d+(?:[.,]\d+)?|[a-zæøåäöüéè]+(?:-[a-zæøå]+)*", part.low)
    at = 0
    while at < len(tokens):
        word, after = tokens[at], tokens[at + 1] if at + 1 < len(tokens) else ""
        at += 1
        if word[0].isdigit() or (
            word in _NUMBERS and after and (word not in ("en", "et", "par") or after in _UNITS)
        ):
            number = float(word.replace(",", ".")) if word[0].isdigit() else float(_NUMBERS[word])
            unit = _UNITS.get(after, "stk")
            if not part.amount[0]:
                part.amount = number, unit
            continue
        pair = f"{word} {after}"
        entry = spec_for(pair).entry if after else None
        if entry is not None and pair in (entry.key, *entry.aliases):
            part.words.append(pair)
            at += 1
            continue
        if word in _FILLER or word in _UNITS:
            continue
        found = _known(word, names) or _corrected(word, names)
        if found and found not in part.words:
            part.words.append(found)
        elif not found and len(word) > 1:
            part.loose.append(word)
    if part.words and all(w in _PART_OF_NAME for w in part.words):
        part.loose, part.words = [*part.loose, *part.words], []


def _side(word: str) -> bool:
    """Is a food what is served beside a dinner, or put in it, and no dinner itself?"""
    from .week import protein_of  # noqa: PLC0415

    kind = _CATEGORY.get(word)
    if kind:
        return kind in ("ris", "nudler", "kartofler", "salat")
    return word in _BESIDE or (word not in _DISHES and protein_of(word) is None)


def _read_part(part: _Part, days: list[date], names: frozenset[str]) -> None:
    """The days and words of a part, and what it says besides food."""
    part.low = _marks(part.raw, days)
    if _REST.search(part.low):
        part.low = re.sub(rf"\bfra {_DAY}\w+", " ", part.low)  # "resterne fra lørdag"
    if found := re.search(rf"{_BEFORE.pattern}(?: \w+)? ((?:{_DAY}\w+ ?)+)", part.low):
        first = re.findall(rf"{_DAY}(\w+)", found[1])[0].lstrip("d")
        # Before the first day of the plan is before that day next week: any day here.
        if first != "x" and int(first):
            part.before = days[int(first)] - timedelta(days=1)
        part.low = part.low[: found.start()] + " " + part.low[found.end() :]
    elif (found := _LATEST.search(part.low)) and (
        marks := re.findall(rf"{_NTH}(\d+)", part.low[found.end() :])
    ):
        part.before = days[int(marks[-1])]
        part.low = re.sub(rf"{_DAY}\w+", " ", part.low)
        part.low = f"{part.low} bruges" if "senest" not in found[0] else part.low
    elif found := re.search(rf"(efter|tidligst|fra)(?: på)? {_NTH}(\d+)", part.low):
        day = days[int(found[2])]
        part.after = day + timedelta(days=1) if found[1] == "efter" else day
        part.low = _blank(part.low, found).replace(f"{_NTH}{found[2]}", " ")
    marks = re.findall(rf"{_DAY}(\w+)", part.low)
    part.days = list(dict.fromkeys(days[int(m[1:])] for m in marks if m != "x"))
    part.off = "x" in marks and not part.days


def _special(part: _Part) -> None:
    """What a part says besides food: guests, an evening out, leftovers, a busy day."""
    if part.off:
        return  # about another week: none of it is for these days
    days: list[date | None] = list(part.days) or [None]

    def add(kind: str, number: float = 0, each: list[date | None] | None = None) -> None:
        part.made += [
            Want(kind, part.raw, day=d, before=part.before, after=part.after, number=number)
            for d in each or days
        ]

    if (found := _AWAY.search(part.low)) and part.days:
        before = [
            w
            for w in re.findall(r"[a-zæøåéü]+", part.low[: found.start()])
            if w not in _FILLER and not _WE.fullmatch(w)
        ]
        if not before:
            add("away")
            part.low = " ".join(f"{_DAY}{n}" for n in re.findall(rf"{_DAY}(\w+)", part.low))
            return
    if (found := _ALONE.search(part.low)) and part.days:
        add("people", 1)
        part.low = _blank(part.low, found)
    elif (found := _GUESTS.search(part.low)) and part.days:
        add("guests", _number(found))
        part.low = _blank(part.low, found)
    elif (found := _ONE_MORE.search(part.low)) and part.days:
        add("guests", 1)  # "farmor spiser med torsdag"
        part.low = _blank(part.low, found)
    elif found := _PEOPLE.search(part.low):
        add("people", _number(found))
        part.low = _blank(part.low, found)
    if not _USE.search(part.low) and (found := _REST.search(part.low)):
        if _NOT.search(part.low):
            add("norest")
        elif part.days:
            add("rest")
        part.low = _blank(part.low, found)
        if part.made and part.made[-1].kind == "norest":
            part.low = _NOT.sub(" ", part.low)
    if (found := _EXTRA.search(part.low)) and part.days:
        add("extra")
        part.low = _blank(part.low, found)
    if found := _MINUTES.search(part.low):
        add("quick", float(next(g for g in found.groups() if g)))
        part.low = _blank(part.low, found)
    for kind, words in (("quick", _QUICK), ("slow", _SLOW), ("cheap", _CHEAP), ("new", _NEW)):
        if found := words.search(part.low):
            if not any(w.kind == kind for w in part.made):
                add(kind)
            while found := words.search(part.low):
                part.low = _blank(part.low, found)


def _split(sentence: str) -> list[_Part]:
    parts, at, sep = [], 0, ""
    for found in _SPLIT.finditer(sentence):
        if text := sentence[at : found.start()].strip():
            parts.append(_Part(text, sep))
        at, sep = found.end(), found[0].strip(" ").lower() or ","
    if text := sentence[at:].strip():
        parts.append(_Part(text, sep))
    return parts


def read_note(note: str, days: list[date], names: Collection[str] = ()) -> list[Want]:
    """Everything the family wrote for these days; what can't be read is a remark.

    ``names``: the dishes the family has recipes for, which are dishes whatever they are
    called ("Oskars livret")."""
    known = frozenset(
        word
        for name in names
        for word in _tokens(name)
        if len(word) > 3 and _stem(word) in dish_key(name) and word not in _FILLER | _NO_FOOD
    )
    wants: list[Want] = []
    for sentence in _sentences(note or ""):
        if not _POLITE.match(sentence):
            wants += _read_sentence(sentence, days, known)
    if not wants and re.search(r"\w", note or ""):
        wants = [Want("remark", " ".join(note.split()))]
    # "Noget nemt og hurtigt" is one wish said twice.
    out: dict[tuple[object, ...], Want] = {}
    for want in wants:
        key: tuple[object, ...] = (
            want.kind,
            want.words,
            want.day,
            want.before,
            want.after,
            want.number,
        )
        if want.words or want.kind in ("remark", "off"):
            key = (*key, want.text)
        if (same := out.get(key)) is not None and want.text not in same.text:
            out[key] = replace(same, text=f"{same.text} og {want.text}")
        else:
            out.setdefault(key, want)
    return list(out.values())


def _read_sentence(sentence: str, days: list[date], names: frozenset[str]) -> list[Want]:
    for rule, word in _ONE_WORD:
        sentence = rule.sub(word, sentence)
    sentence = re.sub(
        r"\b(\d{1,2}) voksne og (\d{1,2}) børn\b",
        lambda m: f"{int(m[1]) + int(m[2])} personer",
        sentence,
    )
    parts = _split(sentence)
    for part in parts:
        _read_part(part, days, names)
    parts = _days_of_a_list(parts)
    _one_day(parts, names)
    last: _Part | None = None
    for part in parts:
        if not part.days and not part.off and last is not None and part.sep.endswith("så"):
            part.days, part.off = list(last.days), last.off
            part.raw = f"{last.raw}, så {part.raw}" if last.days else part.raw
        _special(part)
        if found := _MOST.search(part.low):
            part.most = _number(found) or 1
            part.low = _blank(part.low, found)
        elif found := _TIMES.search(part.low):
            part.times = _number(found)
            part.low = _blank(part.low, found)
        part.less = bool(_LESS.search(part.low))
        part.use = bool(_USE.search(part.low) or _HAVE.search(part.low))
        part.neg = bool(_NOT.search(part.low))
        part.low = _ANY_DAY.sub(" ", part.low)
        if part.neg and not part.less:
            part.low = _NOT.sub(" ", part.low)
        low = re.sub(rf"{_DAY}\w+", " ", part.low)
        place = re.search(rf"{_DAY}\w+", part.low)
        part.low, marked = low, part.low
        _words(part, names)
        part.first = bool(place) and not _has_word(marked[: place.start()], names)  # type: ignore[union-attr]
        _meaning(part, last)
        if part.made and part.sep.endswith("så") and last is not None and not last.made:
            last.loose = []  # "fodbold tirsdag, så noget hurtigt": why, and it is in the wish
        if part.made or part.words or part.loose:
            last = part
    remarks = _loose_text(parts)
    out = [want for part in parts for want in part.made] + remarks
    if parts and not out:
        day = next((p.days[0] for p in parts if len(p.days) == 1), None)
        out.append(Want("remark", sentence, day=day))
    return out


def _one_day(parts: list[_Part], names: frozenset[str]) -> None:
    """A sentence that names one day is about that day all through: "Juleaften er vi 8, and
    og flæskesteg", "Mormor fylder 80 lørdag, vi bliver 10". How many eat and how much time
    there is go with the day always; food only when the day's own part names none."""
    dated = [p for p in parts if p.days or p.off]
    named = sorted({d for p in dated for d in p.days})
    off = any(p.off for p in dated)
    if len(named) + off != 1:
        return
    context = not any(_has_word(_undated(p), names) for p in dated if not _says(p.low))
    for part in parts:
        if part.days or part.off:
            continue
        if context or any(
            r.search(part.low) for r in (_PEOPLE, _GUESTS, _ONE_MORE, _SLOW, _QUICK, _MINUTES)
        ):
            part.days, part.off = list(named), off


def _has_word(text: str, names: frozenset[str]) -> bool:
    return any(w not in _FILLER for w in re.findall(r"[a-zæøåéü]+", text))


def _days_of_a_list(parts: list[_Part]) -> list[_Part]:
    """ "Mandag og tirsdag pasta" and "pasta mandag og onsdag": a part that is only a day
    belongs to the one after it when that begins with a day, else to the one before."""
    out: list[_Part] = []
    waiting: list[_Part] = []
    for number, part in enumerate(parts):
        bare_day = bool(part.days) and not _has_word(
            re.sub(rf"{_DAY}\w+", " ", part.low), frozenset()
        )
        if bare_day and not _says(part.low):
            after = next(
                (
                    p
                    for p in parts[number + 1 :]
                    if _says(p.low) or _has_word(_undated(p), frozenset())
                ),
                None,
            )
            following = after is not None and after.low.lstrip().startswith(_DAY)
            if following or not out:
                waiting.append(part)
                continue
            before = out[-1]
            if "men" in part.sep:
                part.low = (
                    f"{re.sub(rf'{_DAY}\w+', ' ', _NOT.sub(' ', before.low))} {part.low} gerne"
                )
                out.append(part)
                continue
            before.days += [d for d in part.days if d not in before.days]
            before.low += f" {part.low}"
            before.raw = f"{before.raw} {part.sep.strip(', ') or 'og'} {part.raw}"
            continue
        if waiting:
            part.days = list(dict.fromkeys([*(d for w in waiting for d in w.days), *part.days]))
            part.raw = " og ".join([*(w.raw for w in waiting), part.raw])
            part.low = " ".join([*(w.low for w in waiting), part.low])
            part.sep, waiting = waiting[0].sep, []
        out.append(part)
    return [*out, *waiting]


def _undated(part: _Part) -> str:
    return re.sub(rf"{_DAY}\w+", " ", part.low)


def _says(low: str) -> bool:
    """Does a text say something besides its day, though its words are ordinary ones?"""
    return any(
        rule.search(low)
        for rule in (
            _AWAY,
            _REST,
            _QUICK,
            _SLOW,
            _CHEAP,
            _NEW,
            _PEOPLE,
            _GUESTS,
            _MINUTES,
            _ALONE,
            _EXTRA,
        )
    )


def _meaning(part: _Part, last: _Part | None) -> None:
    """Make the food of a part wishes: to eat, to use up, or to leave out."""
    if part.off:
        part.made = [Want("off", part.raw, tuple(part.words))]
        part.loose = []
        return
    if part.less:
        part.loose = part.loose or ["mindre"]
        part.words = []
        return
    before = (
        next((w for w in reversed(last.made) if w.kind in ("dish", "use", "not")), None)
        if last
        else None
    )
    listed = part.sep.startswith((",", "og", "eller", "samt", "plus")) and not part.sep.endswith(
        ("så", "men")
    )
    if not part.words:
        return
    days: list[date | None] = list(part.days) or [None]
    if part.most:
        part.made += [Want("most", part.raw, (word,), number=part.most) for word in part.words]
        return
    kind = "dish"
    if part.neg:
        kind = "not"
    elif part.use:
        kind = "use"
    elif before is not None and listed and not _WISHES_FOR.search(part.low) and not part.days:
        kind = before.kind
    elif (
        before is not None and listed and before.kind != "dish" and "gerne" not in part.low
        and last is not None and not last.days and before.before is None
    ):  # fmt: skip
        kind = before.kind
    if kind == "dish":
        _dish(part, last, before, listed, days)
        return
    if last is not None and before is not None and before.kind == kind and listed:
        # "Brug spinaten og svampene inden tirsdag", "ingen ris eller pasta onsdag"
        last.made = [
            replace(w, day=w.day or (part.days[0] if part.days else None), before=w.before or part.before)
            if w.kind == kind and not last.days and not last.before else w
            for w in last.made
        ]  # fmt: skip
    if kind == "use" and before is not None and before.kind == "use" and listed and not part.before:
        part.before = (
            before.before if not part.days and part.sep.startswith(("og", "samt")) else None
        )
    if kind == "not" and not part.days and before is not None and before.kind == "not" and listed:
        days = [w.day for w in last.made if w.kind == "not"][:1] or [None] if last else [None]
    for word in part.words:
        for day in days:
            part.made.append(
                Want(kind, part.raw, (word,), day, part.before, part.after,
                     part.amount[0] if kind == "use" else 0, part.amount[1] if kind == "use" and part.amount[0] else "")
            )  # fmt: skip


def _dish(
    part: _Part, last: _Part | None, before: Want | None, listed: bool, days: list[date | None]
) -> None:
    """A dish, a food or a kind of dinner the family would like."""
    sides = all(_side(w) for w in part.words)
    together = last is not None and before is not None and before.kind == "dish" and listed
    if together and last is not None and before is not None and not part.sep.startswith("eller"):
        own = bool(_WISHES_FOR.search(part.low) or re.search(r"\bnoget\b|\ben\b", part.raw.lower()))
        if not part.days and sides and not own:
            # "Frikadeller med kartofler, rødkål og sovs": all of it is one dinner.
            last.made = [
                replace(w, words=(*w.words, *part.words), text=f"{w.text} {part.sep.strip(', ') or 'og'} {part.raw}")
                if w.kind == "dish" else w
                for w in last.made
            ]  # fmt: skip
            part.words, part.sep = [], part.sep
            part.made = []
            part.days = last.days
            return
        if not part.days and last.days and last.first and not own:
            days = list(last.days)
        if part.days and not last.days and sides and not own:
            # "Laks og kartofler onsdag"
            last.made = [w for w in last.made if w is not before]
            part.words = [*before.words, *part.words]
            part.raw = f"{last.raw} og {part.raw}"
    if (
        together
        and last is not None
        and before is not None
        and part.sep.startswith("eller")
        and not (last.days and part.days)
    ):
        both = f"{before.words[-1]}/{part.words[0]}"
        day = part.days[0] if part.days else before.day
        last.made = [w for w in last.made if w is not before]
        part.made.append(replace(before, words=(*before.words[:-1], both, *part.words[1:]), day=day,
                                 text=f"{last.raw} eller {part.raw}"))  # fmt: skip
        return
    if (
        last is not None and not part.days and last.days and not last.made and last.loose
        and part.sep in ("og", ", og") and " vi " not in f" {part.low} "
    ):  # fmt: skip
        days = list(last.days)  # "Villads har fødselsdag onsdag og ønsker sig lasagne"
    if part.loose and not part.days and not _WISHES_FOR.search(part.low) and "med" not in part.low:
        part.loose += part.words  # food in a sentence about something else
        part.words = []
        return
    part.made += [
        Want("dish", part.raw, tuple(part.words), day, part.before, part.after, part.times if part.times > 1 else 0)
        for day in days
    ]  # fmt: skip


def _loose_text(parts: list[_Part]) -> list[Want]:
    """What was said and not read, as the family wrote it; neighbours together."""
    for one, two in pairwise(parts):
        if two.loose and not two.days:
            two.days = list(one.days)
    out: list[Want] = []
    held: list[_Part] = []
    for part in [*parts, _Part("", "")]:
        wish = part.loose and not part.made and not part.words and _WISHES_FOR.search(part.low)
        if (
            wish
            and len(part.loose) <= 3
            and not set(part.loose) & _NO_FOOD
            and not _LESS.search(part.low)
        ):
            # "Vi vil gerne have bibimbap": a dish nobody here knows, but a dish.
            each: list[date | None] = list(part.days) or [None]
            part.made = [Want("dish", part.raw, tuple(part.loose), day, part.before, part.after)
                         for day in each]  # fmt: skip
        elif part.loose:
            held.append(part)
            continue
        if held:
            text = "".join(f"{p.sep.strip(' ') + ' ' if n else ''}{p.raw}" if n == 0 or p.sep.startswith(",") else f" {p.sep} {p.raw}" for n, p in enumerate(held))  # fmt: skip
            named = {d for p in held for d in p.days}
            out.append(Want("remark", text, day=next(iter(named)) if len(named) == 1 else None))
            held = []
    return out


# ------------------------------------------------------------------ is it what they meant?


@lru_cache(maxsize=32768)
def is_food(word: str, name: str) -> bool:
    """Is an ingredient (or a line of the list) the thing the family calls ``word``?

    "Fløde" is piskefløde and madlavningsfløde, not flødeost or kokosfløde; "kylling" is a
    breast too; "oksekød" is mince and steaks. "Piskefløde eller mælk" is either."""
    word = word.lower().strip()
    return any(
        _is_food(word, choice.strip())
        for choice in re.split(r"\beller\b|/", name.lower())
        if choice.strip()
    )


def _is_food(word: str, text: str) -> bool:
    if word in ("fløde", "piskefløde"):  # not kokosfløde, havrefløde or flødeost
        return bool(
            re.search(
                r"(?<!kokos)(?<!plante)(?<!havre)\b(?:piske|madlavnings|kaffe|øko)?fløde\b", text
            )
        )
    kind, other = kind_of(word), kind_of(text)
    if kind in _MANY and word not in _MANY[kind]:
        # Saithe and plaice are both white fish fillets, and neither is the other.
        return _form(word, text) and any(t.startswith(word) for t in _tokens(text))
    if kind and kind == other and _form(word, text):
        return True
    rule = _MEAT_RULE.get(_CATEGORY.get(word, word))
    if rule is not None:
        from .week import protein_of  # noqa: PLC0415

        return protein_of(text) == rule
    if word == "ost" and re.search(r"ost\b|mozzarella|parmesan|cheddar|feta", text):
        return not re.search(r"postej|rost|flødeost", text)
    return len(word) > 3 and (
        (
            " " not in word
            and any(
                t == word or (t.endswith(word) and _same_class(word, text)) for t in _tokens(text)
            )
        )
        or any(_stem(t) == _stem(word) for t in _tokens(text))
    )


# Kinds that are many things, and the words for all of them: "fisk" is any fish fillet,
# "sej" only saithe.
_MANY = {"fiskefilet": frozenset({"fiskefilet", "fiskefileter", "fisk", "hvid fisk"})}
_MEAT_RULE = {"okse": "okse", "gris": "gris", "kylling": "kylling", "lam": "lam", "and": "and"}


def _form(word: str, text: str) -> bool:
    """A tin, a jar or a powder is not the fresh thing, unless the family says so."""
    made = r"\b(?:glas|dåse|tørret|tørrede|stødt|pulver|syltet|syltede|frossen|frosne)\w*"
    return bool(re.search(made, word)) or not re.search(r"\b(?:glas|stødt|syltede?)\w*", text)


def _same_class(word: str, text: str) -> bool:
    """Does a compound that ends in the word stay that thing (cherrytomat), or is it
    another (hvidløg, kokosmælk)?"""
    one, other = spec_for(word), spec_for(text)
    if one.entry is None or other.entry is None:
        return True
    return bool(one.kinds & other.kinds) and word not in (
        "løg",
        "mælk",
        "ost",
        "peber",
        "kål",
        "olie",
    )


def _ingredients(dish: Dish) -> list[str]:
    return [str(i.get("name") or "") for i in dish.recipe.get("ingredients") or []]


def _in_name(dish: Dish, word: str) -> bool:
    """Is a word in a dish's name, or another name for the same dinner?"""
    for also in (word, *_ALSO.get(word, ())):
        stem = _stem(also)
        for token in _tokens(dish.name):
            if token == also or _stem(token) == stem:
                return True
            if len(also) > 3 and (token.startswith(also) or token.endswith(also) or (len(stem) > 4 and token.startswith(stem))):  # fmt: skip
                return True
            if also in ("bøf", "wok") and token.endswith(also):
                return True
    return False


def _is_kind(dish: Dish, kind: str, strict: bool) -> bool:
    """Is a dish a kind of dinner? ``strict``: for something to leave out, where a little of
    it counts too (bacon for "ingen svinekød")."""
    names = _ingredients(dish)
    low = [n.lower() for n in names]
    if kind in _MEAT_RULE:
        return dish.protein == _MEAT_RULE[kind] or (strict and any(is_food(kind, n) for n in names))
    if kind in ("pasta", "ris", "nudler", "kartofler"):
        from .taste import starches  # noqa: PLC0415

        return kind in starches(dish.name, names) or (
            kind in ("pasta", "ris") and dish.form == kind
        )
    if kind in _CUISINE_RE:
        text = " ".join([dish.name, *names]) if kind in ("stærk", "asiatisk") else dish.name
        return bool(_CUISINE_RE[kind].search(text.lower()))
    rules = {
        "fisk": lambda: dish.protein in ("fisk", "skaldyr") or (strict and any(has_food(n, "fish") for n in names)),
        "skaldyr": lambda: any(has_food(n, "shellfish") for n in names),
        "kød": lambda: dish.protein not in (None, "fisk", "skaldyr") or (strict and not dish.vegetarian),
        "vegetar": lambda: dish.vegetarian,
        "suppe": lambda: dish.form == kind or _in_name(dish, kind),
        "salat": lambda: dish.form == kind or _in_name(dish, kind),
        "wok": lambda: dish.form == kind or _in_name(dish, kind),
        "gryde": lambda: dish.form == "gryde",
        "hakket": lambda: any(re.search(r"hakket (?!tomat)|hakkekød|fars\b", n) for n in low),
        "nødder": lambda: any(has_food(n, "nuts") or has_food(n, "peanuts") for n in names),
        "svampe": lambda: any(re.search(r"svamp|champignon|kantarel|portobello", n) for n in low),
    }  # fmt: skip
    rule = rules.get(kind)
    return bool(rule()) if rule is not None else False


def _fits_word(dish: Dish, word: str, strict: bool) -> bool:
    if "/" in word:
        return any(_fits_word(dish, w, strict) for w in word.split("/"))
    if (kind := _CATEGORY.get(word)) is not None:
        return _is_kind(dish, kind, strict)
    if _in_name(dish, word):
        return True
    if word in _BESIDE:
        return any(re.search(r"sovs|sauce|dressing", n.lower()) for n in _ingredients(dish))
    # A dish, though there may also be something to buy by that name.
    named = (word in _DISHES and spec_for(word).entry is None) or word in (
        "taco", "tacos", "lasagne", "burger", "pizza", "risotto", "karry", "bøf", "bøffer", "steak",
    )  # fmt: skip
    return not named and any(is_food(word, name) for name in _ingredients(dish))


def fit(dish: Dish, want: Want) -> float:
    """How well a dish is what the family wrote: 1 all of it, 0.5 the dinner itself but not
    all that goes with it ("laks med kartofler" and laks med ris), 0 not."""
    if want.kind == "use":
        return float(any(is_food(w, name) for w in want.words for name in _ingredients(dish)))
    if not want.words:
        return 0.0
    hits = [_fits_word(dish, word, want.kind == "not") for word in want.words]
    if all(hits):
        return 1.0
    if want.kind == "not":
        return 0.0
    meant = [h for h, w in zip(hits, want.words, strict=True) if not _side(w)]
    return 0.5 if (all(meant) if meant else hits[0]) else 0.0


def fits_want(dish: Dish, want: Want) -> bool:
    """Is a dish what the family wrote ("fisk", "lasagne", "noget med laks")?"""
    return fit(dish, want) == 1.0


def named_dish(want: Want) -> bool:
    """Did the family name a dish or a food ("lasagne", "laks"), not only a kind of dinner
    ("fisk", "suppe")? Only that may come again from the last weeks, or be made up."""
    return any(
        part not in _CATEGORY for word in want.words for part in word.split("/") if part
    ) and not all(_side(word) and word in _CATEGORY for word in want.words)


def wish_reheats(want: Want) -> bool:
    """May a wished dinner be cooked double for the day after? Not fish, a wok, a salad, or
    a dish that is poor heated again (pizza, tacos, a steak)."""
    from .taste import poor_heated  # noqa: PLC0415
    from .week import protein_of  # noqa: PLC0415

    parts = [part for word in want.words for part in word.split("/") if part]
    return not any(
        _CATEGORY.get(part) in ("fisk", "skaldyr", "salat", "wok", "nudler")
        or (
            part not in _CATEGORY and (protein_of(part) in ("fisk", "skaldyr") or poor_heated(part))
        )
        for part in parts
    )


# ------------------------------------------------------------------ how many eat


def at_table(wants: Iterable[Want], days: Iterable[date], household: int) -> dict[date, int]:
    """How many eat on the days the family said something about it."""
    out: dict[date, int] = {}
    for want in wants:
        if want.kind not in ("people", "guests"):
            continue
        for day in days:
            if want.on(day):
                number = int(want.number) + (household if want.kind == "guests" else 0)
                out[day] = max(1, min(household + 30, number))
    return {day: number for day, number in out.items() if number != household}


def extra_portions(people: dict[date, int], household: int, portions: float) -> dict[date, float]:
    """The guests' portions each day, below 0 when some of the family are out. Guests are
    adults; when fewer eat, nobody knows who, so it is the family's own average."""
    return {
        day: float(number - household) if number > household
        else round(portions * number / max(1, household) - portions, 2)
        for day, number in people.items()
    }  # fmt: skip


__all__ = [
    "QUICK",
    "Want",
    "at_table",
    "bare",
    "extra_portions",
    "fit",
    "fits_want",
    "is_food",
    "named_dish",
    "read_note",
    "wish_reheats",
]
