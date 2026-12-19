"""Fifty ordinary Danish dinners picked for what hides in them: pesto, remoulade, bouillon,
fiskepinde, tarteletter. Invented for the allergy tests, as a recipe site writes them; each
line is "name | minutes | ingredients".
"""

from __future__ import annotations

from .recipes import site_recipe

_LINES = """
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

HARD = [site_recipe(line, 500 + n) for n, line in enumerate(_LINES.strip().splitlines())]
