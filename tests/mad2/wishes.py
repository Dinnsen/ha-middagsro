"""mad2, round 2, 19/12: 30 new wish sentences, each with what must be seen in the plan,
written BEFORE the app was run on them. Checks are by mad2's own reading:

  ("off", wd)          no dinner cooked that weekday (0 = monday)
  ("people", wd, n)    that day is for n people
  ("no", words)        no ingredient or dish has any of the words
  ("dish", wd, words)  that weekday's dish has one of the words
  ("some", words)      some dish has one of the words
  ("most", words, n)   at most n dishes have one of the words
  ("rest", wd)         that weekday is leftovers
  ("extra", wd)        that weekday's dinner makes enough for another meal
  ("veg", wds)         those weekdays are vegetarian
  ("quick", wd, m)     that weekday's dinner takes at most m minutes in all
  ("notbought", words) nothing with these words is on the shopping list
"""

FISH = ["torsk", "sej", "laks", "fisk", "rødspætte", "rejer", "tun", "makrel", "kuller", "sild"]
WISHES: list[tuple[str, list[tuple]]] = [
    ("Torsdag spiser vi hos svigermor", [("off", 3)]),
    ("Vi er kun to fredag og lørdag", [("people", 4, 2), ("people", 5, 2)]),
    ("Ikke noget med svampe i denne uge", [("no", ["svamp", "champignon", "portobello"])]),
    ("Mandag skal maden være klar på 20 minutter", [("quick", 0, 25)]),
    ("Gerne torsk eller sej en af dagene", [("some", ["torsk", "sej"])]),
    ("Børnene ønsker pandekager onsdag", [("dish", 2, ["pandekage"])]),
    ("Ingen chili, lillebror græder", [("no", ["chili", "jalapeño", "sriracha", "harissa"])]),
    ("Lørdag kommer 4 gæster", [("people", 5, 8)]),
    (
        "Søndag vil vi have en god steg",
        [("dish", 6, ["steg", "kam", "mørbrad", "culotte", "and", "kylling"])],
    ),
    ("Kun vegetar mandag og onsdag", [("veg", [0, 2])]),
    ("Ingen fisk i denne uge", [("no", FISH)]),
    ("Vi skal bruge de 2 squash fra haven", [("some", ["squash"]), ("notbought", ["squash"])]),
    (
        "Pasta højst én gang",
        [
            (
                "most",
                ["pasta", "spaghetti", "penne", "lasagne", "fusilli", "tagliatelle", "makaroni"],
                1,
            )
        ],
    ),
    ("Gerne suppe tirsdag, det bliver koldt", [("dish", 1, ["suppe"])]),
    ("Lav ekstra mandag så vi har til frokost tirsdag", [("extra", 0)]),
    ("Fredag er det tacofredag", [("dish", 4, ["taco"])]),
    ("Intet med kokosmælk, far kan ikke lide det", [("no", ["kokosmælk"])]),
    ("Hjemmelavet pizza lørdag", [("dish", 5, ["pizza"])]),
    ("Vi er ude onsdag aften", [("off", 2)]),
    ("Gerne noget med laks og noget med kylling", [("some", ["laks"]), ("some", ["kylling"])]),
    ("Rester søndag", [("rest", 6)]),
    ("Ikke lasagne igen", [("no", ["lasagne"])]),
    (
        "Ingen svinekød i ugen",
        [("no", ["svin", "gris", "flæsk", "bacon", "skinke", "medister", "pølse", "chorizo"])],
    ),
    ("Mormor fylder 80 lørdag, vi bliver 10", [("people", 5, 10)]),
    ("Vi har masser af kartofler", [("notbought", ["kartofler"])]),
    ("Ris i stedet for kartofler i denne uge", [("no", ["kartof"])]),
    (
        "Noget børnene kan lide fredag, fx fiskefrikadeller",
        [("dish", 4, ["fiskefrikadel", "frikadel", "pizza", "taco", "burger", "nuggets", "pasta"])],
    ),
    (
        "Ingen dag over en halv time på hverdage",
        [("quick", 0, 35), ("quick", 1, 35), ("quick", 2, 35), ("quick", 3, 35), ("quick", 4, 35)],
    ),
    (
        "Brug de 500 g hakket oksekød vi har",
        [("some", ["oksekød", "hakket"]), ("notbought", ["oksekød"])],
    ),
    ("Fiskedag tirsdag og vegetar torsdag", [("dish", 1, FISH), ("veg", [3])]),
]

FEAST = [
    (
        "Juleaften er vi 8, and og flæskesteg",
        [("people", None, 8), ("some", ["and"]), ("some", ["flæskesteg"])],
    ),
    ("Nytårsaften er vi 6 og vil have torsk", [("people", None, 6), ("some", ["torsk"])]),
]
