"""r3mad: 20 invented REMA ingredient texts (HTML as REMA sends it), labelled by hand
before any run: (product name, html, surely has, may have)."""

DECLS: list[tuple[str, str, set[str], set[str]]] = [
    (
        "KRYDDERBOLLER",
        "<p><b>Hvede</b>mel, vand, rapsolie, gær, salt, <b>rug</b>mel, <b>byg</b>maltekstrakt.</p>"
        "<p>Kan indeholde spor af <b>sesam</b> og <b>soja</b>.</p>",
        {"gluten"},
        {"sesame", "soy"},
    ),
    (
        "KARTOFFELGRATIN",
        "Kartofler 70%, <b>fløde</b> 15%, <b>ost</b> (<b>mælk</b>, salt, osteløbe), løg, "
        "modificeret stivelse, salt, peber, muskatnød.",
        {"milk", "lactose"},
        set(),
    ),
    (
        "MILD KYLLINGEPÅLÆG",
        "Kyllingekød 85%, vand, salt, dextrose, stabilisator (E451), antioxidant (E301), "
        "konserveringsmiddel (E250). Produceret på en fabrik, der også håndterer <b>selleri</b> og <b>sennep</b>.",
        {"meat", "animal_products"},
        {"celery", "mustard"},
    ),
    (
        "SUPPEBASE GRØNTSAG",
        "Vand, <b>selleri</b>rod, gulerødder, porrer, salt, <b>sennep</b>sfrø, sukker, "
        "<b>persille</b>, gærekstrakt, laurbærblade.",
        {"celery", "mustard"},
        set(),
    ),
    (
        "CHOKOLADEKAGE",
        "Sukker, <b>æg</b>, <b>hvede</b>mel, <b>smør</b>, kakao 6%, mørk chokolade "
        "(kakaomasse, sukker, emulgator (<b>soja</b>lecithin)), hævemiddel (E450, E500), salt.<br>"
        "Kan indeholde spor af <b>nødder</b>.",
        {"egg", "gluten", "milk", "lactose", "soy", "animal_products"},
        {"nuts"},
    ),
    (
        "THAI GRØN KARRY",
        "Grøn chili 25%, citrongræs, hvidløg, skalotteløg, salt, galanga, <b>rejepasta</b> "
        "(<b>rejer</b>, salt), limeblade, spidskommen, koriander.",
        {"shellfish", "animal_products", "spicy"},
        set(),
    ),
    (
        "FISKEBOLLER",
        "<b>Fisk</b> 55% (<b>sej</b>, <b>torsk</b>), vand, kartoffelstivelse, rapsolie, "
        "<b>æggehvide</b>, <b>mælkeprotein</b>, salt, løg, krydderier.",
        {"fish", "egg", "milk", "animal_products"},
        set(),
    ),
    (
        "KAMMUSLINGESALAT",
        "<strong>Kammuslinger</strong> 40%, mayonnaise (rapsolie, <strong>æggeblomme</strong>, "
        "eddike, <strong>sennep</strong>), dild, citronsaft, salt.",
        {"molluscs", "egg", "mustard", "animal_products"},
        set(),
    ),
    (
        "MÜSLIBAR",
        "<b>Havre</b>gryn 40%, glukosesirup, <b>hasselnødder</b> 12%, <b>mandler</b> 8%, honning, "
        "<b>jordnødder</b>, palmefedt, salt.<br/>Kan indeholde spor af andre nødder og <b>mælk</b>.",
        {"gluten", "nuts", "peanuts", "animal_products"},
        {"milk"},
    ),
    (
        "TØRREDE ABRIKOSER",
        "Abrikoser, konserveringsmiddel (<b>svovldioxid</b>).",
        {"sulphites"},
        set(),
    ),
    (
        "LUPINBØF",
        "Vand, <b>lupin</b>protein 18%, rapsolie, løg, <b>hvede</b>gluten, salt, krydderier.",
        {"lupin", "gluten"},
        set(),
    ),
    (
        "SPEGEPØLSE",
        "Svinekød, oksekød, salt, druesukker, krydderier, antioxidant (E301), "
        "konserveringsmiddel (E250), røg. Tarm: oksetarm.",
        {"meat", "pork", "beef", "animal_products"},
        set(),
    ),
    (
        "VINGUMMI",
        "Glukosesirup, sukker, gelatine (svin), syre (citronsyre), aroma, farvestof (E120), "
        "glansmiddel (bivoks).",
        {"meat", "pork", "animal_products"},
        set(),
    ),
    (
        "SESAMBOLLER",
        "<b>HVEDEMEL</b>, vand, <b>SESAM</b> 6%, rapsolie, gær, salt, sukker, melbehandlingsmiddel (E300).",
        {"gluten", "sesame"},
        set(),
    ),
    (
        "VALNØDDEBRØD",
        "HVEDEMEL, vand, VALNØDDER 8%, RUGMEL, salt, gær. Kan indeholde: mælk, æg.",
        {"gluten", "nuts"},
        {"milk", "egg"},
    ),
    (
        "PAD THAI SAUCE",
        "Vand, sukker, <b>fiskesauce</b> (ansjos, salt), tamarind, <b>sojasauce</b> (<b>soja</b>bønner, "
        "<b>hvede</b>, salt), <b>jordnødder</b> 4%, chili.",
        {"fish", "soy", "gluten", "peanuts", "animal_products"},
        set(),
    ),
    (
        "PAELLA MIX",
        "Ris 50%, <b>blæksprutte</b> 15%, <b>blåmuslinger</b> 10%, <b>rejer</b> 10%, ærter, peberfrugt, "
        "safran, salt.",
        {"molluscs", "shellfish", "animal_products"},
        set(),
    ),
    (
        "OSTESAUCE",
        "Vand, <b>cheddar</b> 20%, <b>valle</b>pulver, rapsolie, modificeret stivelse, emulgerende "
        "salte (E339, E452), <b>laktose</b>, salt.",
        {"milk", "lactose", "animal_products"},
        set(),
    ),
    (
        "PIZZABUND",
        "<p>Ingredienser: <b>durum</b>hvedemel, vand, olivenolie, gær, salt.</p>"
        "<p>Allergener: se fed skrift. Fremstillet i en virksomhed, der også bruger <b>mælk</b>, "
        "<b>æg</b> og <b>sennep</b>.</p>",
        {"gluten"},
        {"milk", "egg", "mustard"},
    ),
    (
        "HVIDVINSSAUCE",
        "Fløde (<b>mælk</b>), hvidvin 10% (indeholder <b>sulfitter</b>), fiskefond (<b>fisk</b>), "
        "smør (<b>mælk</b>), skalotteløg, salt.",
        {"milk", "lactose", "sulphites", "fish", "animal_products"},
        set(),
    ),
]
