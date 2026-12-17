"""Everyday recipes as a recipe site has them: names and amounts for four, no products.

Written for the simulation, so it has enough fish, vegetables and weekday dinners to choose
from besides REMA's recorded recipes; each line is "name | minutes | ingredients".
"""

from __future__ import annotations

from typing import Any

SITE_RECIPES = """
Ovnbagt laks med kartofler og broccoli | 35 | 600 g laksefilet; 800 g kartofler; 400 g broccoli; 1 citron; 2 dl creme fraiche
Laksefrikadeller med dildsauce | 35 | 600 g laksefilet; 1 æg; 1 bundt dild; 2 dl yoghurt naturel; 800 g kartofler
Torsk i fad med porrer | 40 | 600 g torsk; 2 porrer; 2,5 dl madlavningsfløde; 400 g gulerødder; 300 g ris
Fiskegryde med kokosmælk | 30 | 500 g torsk; 1 dåse kokosmælk; 2 gulerødder; 1 rød peberfrugt; 300 g ris; 1 lime
Rejewok med nudler | 20 | 400 g rejer; 250 g nudler; 300 g broccoli; 1 rød peberfrugt; 1 spsk sojasauce
Tunpasta med majs | 20 | 400 g pasta; 2 dåser tun; 1 dåse majs; 2 dl creme fraiche; 1 løg
Fiskefilet med rugbrød og remoulade | 20 | 500 g fiskefilet; 400 g rugbrød; 1 glas remoulade; 1 agurk
Chili sin carne | 35 | 2 dåser kidneybønner; 2 dåser hakkede tomater; 1 dåse majs; 1 rød peberfrugt; 300 g ris
Linsebolognese | 35 | 300 g linser; 2 dåser hakkede tomater; 2 gulerødder; 400 g spaghetti; 1 løg
Grøntsagslasagne med spinat | 60 | 250 g lasagneplader; 400 g spinat; 2 dåser hakkede tomater; 200 g revet ost; 5 dl mælk
Tærte med broccoli og feta | 55 | 1 tærtedej; 300 g broccoli; 200 g feta; 4 æg; 2 dl mælk
Kikærtekarry med ris | 30 | 2 dåser kikærter; 1 dåse kokosmælk; 200 g spinat; 300 g ris; 2 spsk karrypasta
Græskarsuppe med brød | 40 | 800 g hokkaido; 400 g kartofler; 1 dåse kokosmælk; 1 brød; 1 løg
Omelet med kartofler og purløg | 25 | 8 æg; 500 g kartofler; 1 bundt purløg; 1 dl mælk
Falafel i pitabrød med salat | 25 | 2 dåser kikærter; 6 stk pitabrød; 1 hjertesalat; 1 agurk; 2 dl yoghurt naturel
Pizza med champignon og mozzarella | 45 | 400 g pizzadej; 250 g champignon; 250 g mozzarella; 1 dåse hakkede tomater
Spaghetti med kødsovs | 35 | 500 g hakket oksekød; 2 dåser hakkede tomater; 2 gulerødder; 400 g spaghetti; 1 løg
Tacos med oksekød | 25 | 500 g hakket oksekød; 12 stk tortilla; 1 iceberg salat; 1 dåse majs; 2 dl creme fraiche
Hakkebøffer med bløde løg | 35 | 600 g hakket oksekød; 4 løg; 800 g kartofler; 400 g gulerødder
Okse i wok med broccoli | 25 | 500 g oksekød i strimler; 400 g broccoli; 250 g nudler; 2 spsk sojasauce
Burger med coleslaw | 30 | 600 g hakket oksekød; 4 burgerboller; 300 g hvidkål; 2 gulerødder; 1 dl mayonnaise
Gullasch med kartoffelmos | 90 | 600 g oksekød i tern; 2 løg; 2 spsk paprika; 800 g kartofler; 2 dl mælk
Frikadeller med kartoffelsalat | 40 | 500 g hakket svinekød; 1 æg; 800 g kartofler; 2 dl creme fraiche; 1 bundt purløg
Koteletter i fad | 50 | 4 stk svinekoteletter; 250 g champignon; 2,5 dl piskefløde; 300 g ris; 1 løg
Pølser med kartoffelmos | 30 | 400 g pølser; 800 g kartofler; 2 dl mælk; 400 g ærter
Flæskesteg med brune kartofler | 120 | 1,2 kg flæskesteg; 1 kg kartofler; 1 rødkål; 2 dl piskefløde
Skinkestroganoff med ris | 30 | 500 g svinekød i strimler; 250 g champignon; 2,5 dl madlavningsfløde; 300 g ris
Karbonader med ærter og gulerødder | 35 | 500 g hakket svinekød; 1 æg; 400 g ærter; 400 g gulerødder; 800 g kartofler
Kylling i karry med ris og æble | 35 | 600 g kyllingebryst; 1 æble; 2,5 dl madlavningsfløde; 300 g ris; 2 tsk karry
Kyllingewok med grønt | 25 | 500 g kyllingebryst; 300 g broccoli; 2 gulerødder; 250 g nudler; 2 spsk sojasauce
Hel kylling med rodfrugter | 80 | 1 hel kylling; 400 g gulerødder; 800 g kartofler; 1 citron
Kyllingelår med bagte kartofler | 55 | 1 kg kyllingelår; 800 g kartofler; 400 g grønne bønner; 2 dl creme fraiche
Pitabrød med kylling og dressing | 25 | 500 g kyllingebryst; 6 stk pitabrød; 1 agurk; 2 tomater; 2 dl yoghurt naturel
Pastasalat med kylling og pesto | 25 | 400 g pasta; 400 g kyllingebryst; 1 glas pesto; 250 g cherrytomater
Kyllingesuppe med nudler | 35 | 500 g kyllingebryst; 3 gulerødder; 2 porrer; 250 g nudler; 1 terning hønsebouillon
Tandoori kylling med naan | 35 | 600 g kyllingelår; 4 naanbrød; 2 dl yoghurt naturel; 1 agurk; 300 g ris
Kalkungryde med gulerødder | 40 | 500 g kalkun; 3 gulerødder; 250 g champignon; 2,5 dl madlavningsfløde; 300 g ris
Lammefrikadeller med tzatziki | 35 | 500 g hakket lam; 1 æg; 2 dl græsk yoghurt; 1 agurk; 300 g bulgur
Risotto med ærter og parmesan | 35 | 300 g risotto ris; 300 g ærter; 100 g parmesan; 1 løg; 1 citron
Vegetarisk shepherd's pie | 60 | 300 g linser; 800 g kartofler; 2 gulerødder; 1 dåse hakkede tomater; 1 løg
Squashgryde med kikærter | 30 | 2 squash; 1 dåse kikærter; 1 dåse hakkede tomater; 300 g ris; 1 løg
Blomkålssuppe med kartofler | 35 | 1 blomkål; 400 g kartofler; 1 dåse kokosmælk; 1 løg
Tomatsuppe med linser | 30 | 200 g linser; 2 dåser hakkede tomater; 2 gulerødder; 1 løg; 1 brød
Fyldte peberfrugter med ris | 45 | 4 stk peberfrugt; 300 g ris; 1 dåse sorte bønner; 1 dåse majs; 1 løg
Bønnetacos med guacamole | 25 | 2 dåser sorte bønner; 12 stk tortilla; 2 avocado; 1 dåse majs; 1 lime
Grøn pastasalat med ærter | 20 | 400 g pasta; 300 g ærter; 1 agurk; 250 g cherrytomater; 1 citron
Aubergine i ovn med bulgur | 45 | 2 auberginer; 300 g bulgur; 1 dåse kikærter; 250 g cherrytomater; 1 citron
Stegte nudler med broccoli og peanuts | 25 | 250 g nudler; 400 g broccoli; 100 g peanuts; 2 gulerødder; 2 spsk sojasauce
Svampepasta med spinat | 25 | 400 g pasta; 400 g champignon; 200 g spinat; 1 løg; 1 citron
Kartoffelkarry med spinat | 35 | 800 g kartofler; 200 g spinat; 1 dåse kokosmælk; 2 spsk karrypasta; 300 g ris
Æggekage med bacon og purløg | 25 | 8 æg; 200 g bacon; 1 bundt purløg; 400 g rugbrød
Porretærte med ost | 55 | 1 tærtedej; 3 porrer; 4 æg; 200 g revet ost
Risnudelsalat med tofu | 25 | 250 g risnudler; 300 g tofu; 1 agurk; 2 gulerødder; 1 lime
Græsk salat med brød | 20 | 200 g feta; 1 agurk; 500 g tomater; 1 rødløg; 1 brød
Ovnbagt torsk med rodfrugter | 40 | 600 g torsk; 400 g gulerødder; 800 g kartofler; 1 citron
Laks i karry med ris | 30 | 600 g laksefilet; 1 dåse kokosmælk; 300 g ris; 200 g spinat
Svinemørbrad med champignon og ris | 40 | 600 g svinemørbrad; 250 g champignon; 300 g ris; 1 løg
Skinkeschnitzel med ærter | 30 | 600 g svinekød; 400 g ærter; 800 g kartofler; 1 citron
Oksegryde med rødder | 110 | 600 g oksekød i tern; 400 g gulerødder; 800 g kartofler; 1 dåse hakkede tomater; 1 løg
Bøf med kartofler og bønner | 30 | 4 stk entrecote; 800 g kartofler; 400 g grønne bønner; 1 løg
Kødboller i tomatsovs med ris | 40 | 500 g hakket svinekød; 2 dåser hakkede tomater; 300 g ris; 1 løg
Kyllingespyd med bulgursalat | 35 | 600 g kyllingebryst; 300 g bulgur; 1 agurk; 250 g cherrytomater; 1 citron
Kylling i kokos og lime | 30 | 600 g kyllingebryst; 1 dåse kokosmælk; 300 g ris; 1 lime; 200 g spinat
Kalkunfrikadeller med ovnkartofler | 45 | 500 g hakket kalkun; 1 æg; 800 g kartofler; 400 g gulerødder
Lammekoteletter med bønner | 35 | 600 g lammekød; 400 g grønne bønner; 800 g kartofler; 1 citron
Minestrone med bønner | 35 | 1 dåse hvide bønner; 2 gulerødder; 2 dåser hakkede tomater; 200 g pasta; 1 squash
"""


def site_recipe(line: str, number: int) -> dict[str, Any]:
    """One of the lines as a recipe read from a site."""
    from custom_components.middagsro.recipes import split_ingredient  # noqa: PLC0415

    name, minutes, items = (part.strip() for part in line.split("|"))
    return {
        "name": name,
        "servings": 4,
        "type": "normal",
        "active_minutes": min(25, int(minutes)),
        "total_minutes": int(minutes),
        "ingredients": [split_ingredient(item) for item in items.split(";")],
        "steps": [
            {"text": "Gør alle ingredienserne klar.", "minutes": 10},
            {"text": "Tilbered retten, og server den.", "minutes": max(5, int(minutes) - 10)},
        ],
        "tip": "",
        "source": "web",
        "site": "Madside",
        "url": f"https://madside.example/{number}",
    }


ALL = [site_recipe(line, n) for n, line in enumerate(SITE_RECIPES.strip().splitlines(), 1)]
