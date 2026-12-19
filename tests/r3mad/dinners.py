"""r3mad: 28 dinners as a site writes them (name | minutes | ingredients), and r3mad's own
judge of what a product name surely has. Written and labelled before any run."""

DINNERS = """
Pad thai med kylling | 30 | 400 g risnudler; 500 g kyllingebryst; 2 spsk fiskesauce; 100 g peanuts; 2 æg; 200 g bønnespirer; 1 lime
Satay spyd med agurkesalat | 35 | 600 g kyllingelårfilet; 1 glas satay sauce; 1 agurk; 300 g jasminris
Kartoffelsalat med pølser | 25 | 1 kg kartofler; 2 dl mayonnaise; 1 tsk dijonsennep; 8 grillpølser; 1 bundt purløg
Fiskefilet med persillesovs | 30 | 600 g torskefilet; 3 dl mælk; 30 g smør; 2 spsk hvedemel; 1 bundt persille; 1 kg kartofler
Sushi bowl med laks | 30 | 300 g sushiris; 400 g laks; 2 spsk sojasauce; 1 avocado; 2 spsk sesamfrø; 1 agurk
Moules frites | 30 | 2 kg blåmuslinger; 3 dl hvidvin; 2 skalotteløg; 1 pose pommes frites; 1 dl fløde
Rejer i hvidløg med brød | 20 | 500 g rejer; 6 fed hvidløg; 1 dl olivenolie; 1 flute; 1 chili
Waldorfsalat med kylling | 25 | 500 g kyllingebryst; 1 knoldselleri; 2 æbler; 100 g valnødder; 2 dl mayonnaise
Falafel med hummus og pita | 30 | 1 pakke falafel; 1 bæger hummus; 8 pitabrød; 1 dl tahin; 1 rødkål
Burger med bacon og cheddar | 30 | 500 g hakket oksekød; 4 burgerboller; 8 skiver bacon; 4 skiver cheddar; 1 dl burgerdressing
Tofu wok med cashewnødder | 25 | 400 g tofu; 100 g cashewnødder; 2 spsk østerssauce; 1 pose wokgrøntsager; 300 g ris
Kyllingesuppe med boller | 60 | 1 kg kyllingelår; 2 porrer; 4 gulerødder; 1 knoldselleri; 500 g melboller
Pasta med pesto og pinjekerner | 20 | 500 g pasta; 1 glas pesto; 50 g pinjekerner; 100 g parmesan
Fish and chips med remoulade | 30 | 600 g torsk; 2 dl øl; 150 g hvedemel; 1 kg kartofler; 1 glas remoulade
Kalkun med waldorfsalat | 120 | 1 kalkunbryst; 1 bladselleri; 100 g valnødder; 2 dl piskefløde
Spaghetti bolognese | 40 | 500 g spaghetti; 500 g hakket oksekød; 1 dåse hakkede tomater; 1 bladselleri; 1 dl rødvin
Grøntsagslasagne | 60 | 12 lasagneplader; 1 aubergine; 2 squash; 5 dl mælk; 200 g revet ost
Chili sin carne | 40 | 2 dåser kidneybønner; 1 dåse sorte bønner; 2 dåser hakkede tomater; 2 tsk chilipulver; 300 g ris
Laksefrikadeller med rugbrød | 25 | 500 g laksefars; 1 æg; 1 rugbrød; 1 glas remoulade
Tortillas med kyllingestrimler | 25 | 8 tortillas; 600 g kyllingestrimler; 1 bæger creme fraiche; 1 glas salsa; 100 g revet ost
Ostesuppe med flutes | 30 | 400 g smelteost; 500 g hakket svinekød; 2 porrer; 2 flutes
Kokos karry med kikærter | 35 | 2 dåser kikærter; 1 dåse kokosmælk; 2 spsk rød karrypasta; 1 blomkål; 300 g ris
Wienerschnitzel med brasekartofler | 40 | 4 kalveschnitzler; 2 æg; 1 dl rasp; 1 kg kartofler; 50 g smør
Pizza med skinke og champignon | 30 | 2 pizzadej; 1 dåse pizzatomater; 200 g skinke; 250 g champignon; 200 g mozzarella
Thai fiskekager | 25 | 500 g torskefars; 2 spsk rød karrypasta; 1 æg; 1 flaske sweet chili sauce; 300 g jasminris
Svensk pølseret | 25 | 8 knækpølser; 2 dl madlavningsfløde; 1 dåse hakkede tomater; 1 tsk sennep; 300 g ris
Æggekage med bacon og purløg | 25 | 8 æg; 2 dl mælk; 200 g bacon; 1 bundt purløg; 1 rugbrød
Linsesuppe med selleri | 40 | 300 g røde linser; 1 knoldselleri; 2 gulerødder; 1 l grøntsagsbouillon; 1 dåse kokosmælk
"""

# What a product's name and underline surely say it has (lower case): r3mad's own judge.
JUDGE = {
    "gluten": r"hvede|rug(?!er)|byg(?!g)|spelt|\bmel\b|melbolle|brød|boller|flute|pasta|spaghetti|lasagne|tortilla|pita|rasp|panko|\bøl\b|pilsner|udon|nudler(?! ris)|pizzadej|croutoner|soja ?sauce|soy sauce",
    "milk": r"mælk(?!e?fri)|fløde|smør(?!bar plante)|ost\b|oste|cheddar|mozzarella|parmesan|creme fraiche|cremefraiche|skyr|yoghurt|smelteost|valle|kærne",
    "egg": r"\bæg\b|æggeblomme|mayonnaise|remoulade|aioli|bearnaise|æggenudl",
    "nuts": r"valnød|cashew|hasselnød|mandel|mandler|pistacie|pekan|macadamia|paranød|nougat|marcipan",
    "peanuts": r"peanut|jordnød|satay",
    "soy": r"\bsoja|\bsoya|tofu|edamame|miso|tempeh|sojasauce|soy sauce",
    "sesame": r"sesam|tahin|tahini|hummus",
    "celery": r"selleri",
    "mustard": r"sennep|dijon",
    "fish": r"fisk|laks|torsk|tun\b|makrel|sild|ansjos|sej\b|rødspætte|kuller",
    "shellfish": r"reje|krebs|hummer|krabbe|scampi",
    "molluscs": r"musling|østers|blæksprut|calamar|kammusl",
    "pork": r"svin|gris|bacon|skinke|pølse|flæsk|chorizo|salami|medister|pancetta|serrano",
}
