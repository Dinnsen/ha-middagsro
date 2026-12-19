"""mad2, round 2, 19/12: 50 dinners as a site writes them, every line labelled with what it
nearly always has ({codes}, as names.tsv), written BEFORE the app was run on them."""

from __future__ import annotations

import re

LINES = """
Kylling satay med ris | 35 | 600 g kyllingebryst {B}; 2 dl satésauce {p}; 300 g jasminris; 1 agurk
Boller i karry | 60 | 500 g hakket svinekød {P}; 1 æg {e}; 2 spsk hvedemel {g}; 2 spsk karry; 5 dl mælk {m}; 300 g ris
Stegt flæsk med persillesovs | 45 | 800 g stegeflæsk {P}; 1 kg kartofler; 50 g smør {m}; 3 spsk hvedemel {g}; 5 dl mælk {m}; 1 bundt persille
Biksemad med spejlæg | 30 | 500 g kogt oksesteg {O}; 800 g kartofler; 2 løg; 4 æg {e}; 1 flaske worcestershire sauce {fg}
Mørbradgryde med smetana | 40 | 600 g svinemørbrad {P}; 250 g champignon; 2 dl smetana {m}; 300 g ris; 1 spsk dijonsennep {u}
Rødspætte med smørsauce | 30 | 600 g rødspættefileter {f}; 1 dl rasp {g}; 100 g smør {m}; 800 g nye kartofler; 1 citron
Torsk med sennepssauce | 35 | 800 g torskefilet {f}; 2 spsk grov sennep {u}; 2,5 dl piskefløde {m}; 800 g kartofler; 2 æg {e}
Laks med teriyaki og nudler | 25 | 600 g laks {f}; 1 dl teriyakisauce {sg}; 250 g æggenudler {ge}; 300 g sugarsnaps
Moules frites | 40 | 2 kg blåmuslinger {b}; 2 dl hvidvin {w}; 2 skalotteløg; 800 g pommes frites; 50 g smør {m}
Paella med rejer og blæksprutte | 50 | 300 g paellaris; 300 g tigerrejer {k}; 200 g blæksprutteringe {b}; 1 kylling i stykker {B}; 1 l hønsefond
Pasta puttanesca | 25 | 400 g spaghetti {g}; 1 dåse ansjoser {f}; 100 g sorte oliven; 2 spsk kapers; 2 dåser hakkede tomater
Thai grøn karry med kylling | 30 | 600 g kyllingebryst {B}; 2 spsk grøn karrypasta; 1 dåse kokosmælk; 2 spsk fiskesauce {f}; 300 g jasminris
Bibimbap med oksekød | 35 | 400 g hakket oksekød {O}; 4 æg {e}; 2 spsk gochujang; 2 spsk sesamolie {z}; 300 g sushiris; 200 g spinat
Hummus bowl med falafel | 25 | 400 g hummus {z}; 12 falafler; 4 pitabrød {g}; 1 agurk; 2 dl tahinsauce {z}
Waldorfsalat med kylling | 25 | 1 knoldselleri {c}; 100 g valnødder {n}; 2 dl mayonnaise {e}; 600 g kyllingebryst {B}; 2 æbler
Sellerisuppe med brød | 40 | 1 knoldselleri {c}; 2 kartofler; 1 l grøntsagsbouillon; 1 dl fløde {m}; 1 flûte {g}
Pølser med kartoffelsalat | 30 | 8 grillpølser {P}; 1 kg kartofler; 2 dl creme fraiche {m}; 1 spsk dijonsennep {u}; 1 bundt purløg
Stjerneskud | 30 | 4 rødspættefileter {f}; 1 dl rasp {g}; 200 g rejer i lage {k}; 1 dåse asparges; 2 dl mayonnaise {e}; 4 skiver franskbrød {g}
Hamburgerryg med flødekartofler | 60 | 1 kg hamburgerryg {P}; 1 kg kartofler; 3 dl piskefløde {m}; 100 g revet ost {m}; 1 spsk sennep {u}
Kalvefrikassé | 70 | 800 g kalvebryst {O}; 1 knoldselleri {c}; 3 gulerødder; 4 dl fløde {m}; 2 spsk hvedemel {g}; 2 æggeblommer {e}
Mac and cheese | 30 | 400 g makaroni {g}; 200 g cheddar {m}; 5 dl mælk {m}; 50 g smør {m}; 1 spsk dijonsennep {u}
Quesadillas med bønner | 25 | 8 hvedetortillas {g}; 1 dåse sorte bønner; 200 g revet mozzarella {m}; 1 dåse majs; 2 dl salsa
Kyllingeshawarma med tahin | 35 | 800 g kyllingelårkød {B}; 2 dl tahin {z}; 6 pitabrød {g}; 1 rødkål; 2 dl græsk yoghurt {m}
Tofu med cashew og broccoli | 25 | 400 g tofu {s}; 100 g cashewnødder {n}; 3 spsk sojasovs {sg}; 300 g broccoli; 300 g ris
Pastasalat med pesto og pinjekerner | 20 | 400 g fusilli {g}; 1 glas pesto {m}; 50 g pinjekerner; 250 g cherrytomater; 100 g parmesan {m}
Shakshuka med brød | 30 | 8 æg {e}; 2 dåser hakkede tomater; 2 røde peberfrugter; 1 tsk harissa {h}; 1 surdejsbrød {g}
Lasagne med ricotta og spinat | 60 | 12 lasagneplader {g}; 500 g ricotta {m}; 400 g spinat; 2 dåser hakkede tomater; 100 g parmesan {m}
Rejer med hvidløg og flutes | 20 | 500 g rejer {k}; 4 fed hvidløg; 1 flute {g}; 50 g smør {m}; 1 rød chili {h}
Hønsesuppe med melboller | 60 | 1 suppehøne {B}; 1 knoldselleri {c}; 3 gulerødder; 1 porre; 200 g hvedemel {g}; 2 æg {e}
Pølseret med tomat og sennep | 25 | 400 g medisterpølse {P}; 1 dåse hakkede tomater; 2 dl madlavningsfløde {m}; 1 spsk sennep {u}; 300 g ris
Burritos med oksekød | 30 | 500 g hakket oksekød {O}; 8 tortillas {g}; 1 dåse kidneybønner; 200 g revet cheddar {m}; 2 dl creme fraiche {m}
Ramen med svinekød og æg | 40 | 600 g svinebryst {P}; 4 æg {e}; 400 g ramennudler {g}; 2 spsk misopasta {s}; 1 l hønsebouillon
Sushibowl med laks | 30 | 400 g laks {f}; 300 g sushiris; 1 avocado; 2 spsk sesamfrø {z}; 3 spsk sojasauce {sg}
Coq au vin | 90 | 1,5 kg kyllingelår {B}; 5 dl rødvin {w}; 150 g bacon {P}; 250 g champignon; 2 spsk hvedemel {g}
Dahl med naan | 35 | 300 g røde linser; 1 dåse kokosmælk; 2 spsk karry; 4 naanbrød {g}; 1 dl yoghurt {m}
Gnocchi med salvie og smør | 20 | 800 g gnocchi {g}; 100 g smør {m}; 1 bundt salvie; 100 g parmesan {m}
Juleand med brune kartofler | 180 | 1 and {B}; 1 kg kartofler; 1 kg små kartofler; 1 glas rødkål; 100 g svesker; 2 æbler; 2,5 dl piskefløde {m}
Flæskesteg med rødkål | 180 | 1,5 kg flæskesteg {P}; 1 kg kartofler; 1 glas rødkål; 2 dl piskefløde {m}; 1 spsk ribsgelé
Laksetærte | 60 | 1 tærtedej {gm}; 300 g røget laks {f}; 4 æg {e}; 2 dl piskefløde {m}; 100 g revet ost {m}
Fiskefilet med panko og ærter | 30 | 600 g sejfilet {f}; 1 dl panko {g}; 1 æg {e}; 400 g ærter; 800 g kartofler
Linsefrikadeller med tzatziki | 40 | 300 g røde linser; 1 æg {e}; 1 dl rasp {g}; 2 dl tzatziki {m}; 300 g bulgur {g}
Kikærtekarry med spinat | 30 | 2 dåser kikærter; 1 dåse kokosmælk; 2 spsk rød karrypasta; 300 g basmatiris; 200 g spinat
Ratatouille med ris | 45 | 1 aubergine; 2 squash; 2 peberfrugter; 2 dåser hakkede tomater; 300 g ris
Bagte søde kartofler med bønner | 45 | 4 søde kartofler; 1 dåse sorte bønner; 1 avocado; 1 lime; 1 dåse majs
Kartoffelsuppe med porrer | 40 | 1 kg kartofler; 3 porrer; 1 l grøntsagsbouillon; 1 bundt purløg
Kylling med ris og ærter | 35 | 600 g kyllingeinderfilet {B}; 300 g ris; 400 g ærter; 1 citron
Oksekød med broccoli og østerssauce | 25 | 500 g oksekød i strimler {O}; 400 g broccoli; 300 g ris; 2 spsk østerssauce {b}
Fiskesuppe med safran | 40 | 400 g torsk {f}; 200 g rejer {k}; 1 fennikel; 1 dåse hakkede tomater; 1 dl hvidvin {w}
Lammegryde med abrikoser | 90 | 800 g lammeskulder {B}; 150 g tørrede abrikoser {w}; 2 dåser hakkede tomater; 300 g couscous {g}
Kartoffeltortilla med chorizo | 35 | 8 æg {e}; 800 g kartofler; 150 g chorizo {P}; 1 løg
"""

LABEL = re.compile(r"\s*\{(\w+)\}")


def lines() -> list[tuple[str, str]]:
    """(site line without labels, {ingredient text: codes})."""
    return [(LABEL.sub("", line), line) for line in LINES.strip().splitlines()]


def labels() -> dict[str, str]:
    """Ingredient name as written (without amount) -> codes, for every labelled one."""
    out: dict[str, str] = {}
    for line in LINES.strip().splitlines():
        for item in line.split("|")[2].split(";"):
            if found := LABEL.search(item):
                out[LABEL.sub("", item).strip()] = found[1]
    return out
