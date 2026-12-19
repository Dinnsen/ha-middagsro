"""mad2, round 2, 19/12: made-up REMA ingredient texts in the shop's shape (HTML, allergens
in <b>, traces at the end), labelled BEFORE the app was run on them.

(product name, HTML, nearly always has, may have) - codes as names.tsv.
"""

DECLS: list[tuple[str, str, str, str]] = [
    ("YOGHURT NATUREL 3,5%", "Pasteuriseret <b>mælk</b>, mælkesyrebakterier.", "m", ""),
    (
        "SOJAGURT NATUREL",
        "Vand, afskallede <b>soja</b>bønner (8,1%), sukker, calciumcitrat, stabilisator (pektin), "
        "surhedsregulerende middel (natriumcitrater), mælkesyrebakterier (S. thermophilus, "
        "L. bulgaricus), vitaminer (B12, D2).",
        "s",
        "",
    ),
    (
        "MØRK CHOKOLADE 70%",
        "Kakaomasse, sukker, kakaosmør, emulgator (<b>soja</b>lecithin), vanilje.<br>"
        "Kan indeholde spor af <b>mælk</b>, <b>hasselnødder</b> og <b>mandler</b>.",
        "s",
        "mn",
    ),
    (
        "GLUTENFRI LYST BRØD",
        "Vand, glutenfri <b>hvede</b>stivelse (28%), rismel, majsstivelse, rapsolie, gær, "
        "fortykningsmiddel (psylliumskaller, hydroxypropylmethylcellulose), sukker, salt.",
        "",
        "g",
    ),
    (
        "BRUNKAGER",
        "<b>Hvede</b>mel, sukker, <b>smør</b> (<b>mælk</b>), sirup, <b>mandler</b> (8%), kanel, "
        "nelliker, ingefær, muskatnød, hævemiddel (kaliumcarbonat).<br>"
        "Kan indeholde spor af <b>hasselnødder</b>.",
        "gmn",
        "",
    ),
    (
        "KARTOFFELMOS PULVER",
        "Kartofler (98%), emulgator (mono- og diglycerider af fedtsyrer), muskatnød, gurkemeje, "
        "antioxidant (natriummetabisulfit).",
        "w",
        "",
    ),
    (
        "FRIKADELLER",
        "Svinekød (62%), vand, løg, <b>hvede</b>mel, <b>æg</b>, rasp (<b>hvede</b>mel, gær, salt), "
        "<b>skummetmælk</b>spulver, salt, krydderier (peber, <b>selleri</b>).",
        "gemcP",
        "",
    ),
    (
        "LASAGNE 400 G",
        "Pasta (<b>durumhvede</b>semulje, <b>æg</b>), bolognese (oksekød (20%), tomat, løg, gulerod, "
        "<b>selleri</b>, rødvin (<b>sulfit</b>)), bechamelsauce (<b>mælk</b>, <b>hvede</b>mel, "
        "<b>smør</b>, muskat), <b>ost</b>.",
        "geOcwm",
        "",
    ),
    (
        "ØSTERSSAUCE",
        "Vand, sukker, salt, <b>østers</b>ekstrakt (2%), modificeret majsstivelse, farve (E150a), "
        "smagsforstærker (E621).",
        "b",
        "k",
    ),
    (
        "PESTO GENOVESE",
        "Basilikum (40%), solsikkeolie, <b>ost</b> (Grana Padano (<b>mælk</b>, salt, løbe, "
        "konserveringsmiddel (lysozym fra <b>æg</b>))), <b>cashew</b>nødder, pinjekerner, hvidløg, salt.",
        "men",
        "",
    ),
    (
        "FISKEFRIKADELLER",
        "Fisk (55%) (sej, torsk), vand, kartoffelstivelse, <b>æg</b>, løg, rapsolie, "
        "<b>hvede</b>fibre, salt, <b>mælk</b>eprotein, peber.",
        "fegm",
        "",
    ),
    (
        "PIZZA SKINKE",
        "<b>HVEDEMEL</b>, tomatpuré, <b>MOZZARELLA</b> 18% (<b>MÆLK</b>), skinke 10% (svinekød, salt, "
        "dextrose, stabilisator (E451), antioxidant (E301), konserveringsmiddel (E250)), vand, "
        "rapsolie, gær, salt, oregano.",
        "gmP",
        "",
    ),
    (
        "SUSHI MIX 12 STK",
        "Kogt ris (ris, vand, riseddike, sukker, salt), laks (<b>fisk</b>) 20%, avocado, agurk, tang, "
        "<b>sesam</b>frø, wasabi, syltet ingefær (ingefær, eddike, sukker, konserveringsmiddel "
        "(kaliumsorbat)), sojasauce (vand, <b>soja</b>bønner, <b>hvede</b>, salt).",
        "fzsg",
        "",
    ),
    (
        "KYLLINGEPØLSER",
        "Kyllingekød (78%), vand, kartoffelstivelse, salt, krydderier (indeholder <b>sennep</b>), "
        "dextrose, stabilisator (E451), antioxidant (E301), konserveringsmiddel (E250). Tarm: "
        "alginat.<br>Kan indeholde spor af <b>selleri</b>.",
        "Bu",
        "c",
    ),
    (
        "REMOULADE",
        "Rapsolie, vand, syltede agurker, sukker, eddike, <b>æg</b>geblomme (5%), "
        "<b>sennep</b>sfrø, løg, karry (<b>sennep</b>, <b>selleri</b>), salt, gurkemeje.",
        "euc",
        "",
    ),
    ("KOKOSMÆLK", "Kokosnøddeekstrakt (80%), vand, stabilisator (guargummi).", "", ""),
    (
        "ÆBLEMOST MED BOBLER",
        "Æblesaft, sukker, kulsyre, konserveringsmiddel (<b>svovldioxid</b>).",
        "w",
        "",
    ),
    ("TØRREDE ABRIKOSER", "Abrikoser, konserveringsmiddel (E 220).", "w", ""),
    ("ROSINER", "Rosiner, solsikkeolie.", "", ""),
    (
        "LEVERPOSTEJ",
        "Svinelever (30%), svinespæk, vand, løg, <b>hvede</b>mel, <b>skummetmælk</b>spulver, "
        "<b>æg</b>, salt, krydderier, ansjosessens (<b>fisk</b>).",
        "Pgmef",
        "",
    ),
    (
        "MÜSLIBAR HASSELNØD",
        "<b>Havre</b>gryn (45%), glukosesirup, rosiner (<b>svovldioxid</b>), <b>hasselnødder</b> (6%), "
        "honning, rismel, solsikkeolie, salt.<br>Produceret på en fabrik, der også anvender "
        "<b>jordnødder</b> og <b>sesam</b>.",
        "gwn",
        "pz",
    ),
    (
        "CHIPS SOUR CREAM & ONION",
        "Kartofler, solsikkeolie (35%), krydderiblanding (sukker, salt, <b>valle</b>pulver "
        "(<b>mælk</b>), løgpulver, <b>ost</b>epulver, smagsforstærker (E621), paprika, citronsyre, "
        "røgaroma).<br>Kan indeholde spor af <b>gluten</b>.",
        "m",
        "g",
    ),
    (
        "CHORIZO SKIVER",
        "Svinekød, salt, paprika, hvidløg, dextrose, antioxidant (natriumascorbat), "
        "konserveringsmiddel (natriumnitrit, kaliumnitrat). 100 g produkt er fremstillet af 140 g "
        "svinekød.",
        "P",
        "",
    ),
    ("JULEBRYG 33 CL", "Vand, <b>byg</b>malt, glukosesirup, humle, gær.", "g", ""),
    (
        "GLUTENFRI PASTA FUSILLI",
        "Majsmel (80%), rismel, emulgator (mono- og diglycerider af fedtsyrer).",
        "",
        "",
    ),
    (
        "VEGANSK SKIVEOST",
        "Vand, kokosolie (21%), modificeret stivelse, kartoffelstivelse, salt, aroma, olivenekstrakt, "
        "farve (betacaroten). Kan også indeholde spor af <b>lupin</b>.",
        "",
        "L",
    ),
    (
        "RUGBRØD KERNE",
        "Surdej (<b>rug</b>mel, vand), <b>rug</b>kerner (20%), vand, kerner (solsikke, hør, "
        "<b>sesam</b>), <b>hvede</b>mel, salt, gær.<br>Kan indeholde spor af <b>soja</b>, "
        "<b>sennep</b> og <b>lupin</b>.",
        "gz",
        "suL",
    ),
    (
        "KARTOFFELSALAT",
        "Kartofler (60%), rapsolie, vand, purløg, <b>æg</b>geblommepulver, eddike, sukker, "
        "<b>sennep</b> (vand, <b>sennep</b>sfrø, eddike), salt, fortykningsmiddel (guargummi), "
        "syre (mælkesyre), konserveringsmiddel (kaliumsorbat).",
        "eu",
        "",
    ),
    (
        "KAKAOPULVER TIL DRIK",
        "Sukker, kakaopulver (20%), <b>mælke</b>pulver, glukosesirup, kakaosmør, <b>smørfedt</b>, "
        "emulgator (<b>soja</b>lecithin), salt.",
        "ms",
        "",
    ),
    (
        "KEBABDRESSING",
        "Rapsolie, vand, yoghurt (mælk), sukker, eddike, æggeblomme, hvidløg, salt, dild, "
        "sennepsfrø.",
        "meu",
        "",
    ),
    (
        "BUTTERDEJ 6 PLADER",
        "<b>Hvede</b>mel, <b>smør</b>fedt (24%), vand, salt, syre (citronsyre).",
        "gm",
        "",
    ),
    (
        "VINGUMMI FRUGT",
        "Sukker, glukosesirup (<b>hvede</b>), vand, gelatine (svin), syre (citronsyre), aroma, "
        "farvestoffer (E120, E133).",
        "P",
        "",
    ),
    (
        "PANDEKAGEMIX GLUTENFRI",
        "Rismel, majsmel, sukker, bagepulver (hævemiddel (natriumhydrogencarbonat), majsstivelse), salt.",
        "",
        "",
    ),
    (
        "KYLLINGESPYD SATAY",
        "Kyllingebryst (70%), marinade (vand, <b>jordnødder</b> (8%), sukker, <b>soja</b>sauce (vand, "
        "<b>soja</b>bønner, <b>hvede</b>, salt), karry (<b>sennep</b>), hvidløg, chili).",
        "Bpsgu",
        "h",
    ),
    (
        "MAKRELSALAT",
        "Makrel (35%) (<b>fisk</b>), tomatpuré, rapsolie, vand, <b>æg</b>geblommer, sukker, "
        "eddike, salt, krydderier (<b>sennep</b>).",
        "feu",
        "",
    ),
    (
        "HUMMUS",
        "Kikærter (60%), vand, <b>sesam</b>pasta (tahin) (12%), rapsolie, citronsaft, hvidløg, salt.",
        "z",
        "",
    ),
    # Less sure REMA writes like these; told apart in the report.
    ("LASAGNE BOLOGNESE", "Se ingredienslisten på emballagen.", "gmO", "ec"),
    (
        "POP-TARTS FROSTED STRAWBERRY",
        "Enriched flour (wheat flour, niacin, reduced iron), sugar, corn syrup, dextrose, soybean "
        "oil, strawberries, gelatin (beef).",
        "gO",
        "",
    ),
]
