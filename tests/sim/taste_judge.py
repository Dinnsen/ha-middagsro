"""An independent judge of whole plans: dishes labelled by hand, wishes labelled by hand,
and nothing taken from the app's own words for them (no traits, no wishes.py, no taste.py).

Written by the attacker of round planer1 (its judge2), and made part of the simulation with
the checks it lacked: a third day of the same starch, wishes lost without a word, false
statements, and something to use up that is bought all the same.

    python -m tests.sim.taste_judge plans.json [...]
"""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date
import json
import re
import sys
from typing import Any

# name = main | starch | style | reheats well (1/0) | for small children (1/0) | hours it takes
_LABELS = """
Mørbradgryde=gris|-|dansk gryde|1|1|1
Lasagne=okse|pasta|ovn|1|1|1.5
Bagte kartofler med fyld=gris|kartoffel|ovn|0|1|1.3
Svensk pølseret=pølse|kartoffel|dansk gryde|1|1|.6
Andebryststeg med skysauce=and|-|steg|0|0|1.7
Mørbrad a la creme=gris|-|dansk gryde|1|1|.8
Chili con carne=okse|-|chili|1|1|.7
Kartoffelsuppe med porre og bacon=gris|kartoffel|suppe|1|1|.8
Helstegt mørbrad i baconsvøb=gris|-|steg|0|1|1
Drengerøvsgryde=gris|-|dansk gryde|1|1|.8
Grydesteg=okse|-|steg|1|1|2
Glutenfri fiskefilet=fisk|-|stegt|0|1|.6
Risotto med svampe=veg|ris|risotto|0|1|.8
Kokos/karry kylling=kylling|-|kokos-karry|1|1|.7
Gratineret pastapenne med skinketern=gris|pasta|ovn|1|1|.8
Entrecote med bagt kartoffel og chili/hvidløgssmør=okse|kartoffel|bøf|0|0|1.3
Kyllingefrikadeller=kylling|-|frikadelle|1|1|.8
Kyllingenudelret med peanuts=kylling|nudler|asiatisk|0|0|.5
Cremet feta med ristede gulerødder og marineret kylling=kylling|-|ovn|0|0|.8
Paneret flæsk med persillesauce=gris|kartoffel|dansk|0|1|.8
Cremet thaisuppe med kokosmælk og karry=kylling|-|kokos-karry|1|0|.6
Hamburgerryg med klassisk grønlangkål=gris|-|steg|1|1|1.3
Glutenfri frikadeller=gris|-|frikadelle|1|1|.8
Klassisk andesteg=and|-|steg|0|1|4
Medister med æble og rødkålssalat=pølse|-|dansk|0|1|.8
Glutenfri tortilla med and og gomadressing=and|brød|wrap|0|0|1
Cremet pasta med hakket grønt=veg|pasta|pasta|1|1|.5
Nudler i spicy peanutsauce med gyoza=veg|nudler|asiatisk|0|0|.5
Gryderet med cocktailpølser=pølse|-|dansk gryde|1|1|.7
Forloren hare=gris|-|farsbrød|1|1|1.3
Æggemuffins med hytteost og grønt=IKKE MIDDAG|-|snack|0|1|.6
Stegte ris med oksekød og champignon=okse|ris|asiatisk|1|1|.5
Krydret hakkebøf med bløde løg, grovmos og råmarinerede rødbeder=okse|kartoffel|hakkebøf|0|1|.8
Grønt i gryden=veg|nudler|kokos-karry|1|1|.5
Gnocchi med hvidløgsrejer og chiliolie=skaldyr|gnocchi|pasta|0|0|.4
Spaghetti med kødboller og soltørret tomat=gris|pasta|pasta|1|1|.5
Pasta med tomatsauce og friskrevet parmesan=veg|pasta|pasta|1|1|.3
Kylling i karry=kylling|-|kokos-karry|1|1|.8
Boller i karry=gris|ris|karry|1|1|1
Glutenfri bagt pasta med kylling=kylling|pasta|ovn|1|1|.9
Stegte ris med soya, kylling og broccoli=kylling|ris|asiatisk|1|1|.5
Oksekødsgryde=okse|kartoffel|dansk gryde|1|1|.8
Hummus med spicy oksekød og fladbrød=okse|brød|wrap|0|0|.5
Spicy kyllingesuppe med kokosmælk, nudler & æg=kylling|nudler|kokos-karry|0|0|.6
Medister i sennepssauce med grønkålssalat=pølse|-|dansk|0|1|.8
Kyllingebryst med hasselback kartofler=kylling|kartoffel|ovn|0|1|1.1
Indisk inspireret pastaret=okse|pasta|pasta|1|1|.7
Fladbrød med kebab, marinerede løg og tzatziki=kylling|brød|wrap|0|1|.5
Tomatsuppe med oksekød=okse|-|suppe|1|1|.7
Aspargessuppe=gris|-|suppe|1|1|.5
Andebryststeg med cremet pasta og spinat=and|pasta|steg|0|0|1.7
Gammeldags grydestegt kylling=kylling|-|steg|0|1|1.5
Æble-bacon frikadeller med bagte rodfrugter=gris|kartoffel|frikadelle|1|1|1
Wraps med oksekød=okse|brød|wrap|0|1|.6
Hel and med sauce og surt=and|-|steg|0|1|3.5
Ovnstegt kylling med honning, citron, bagte rodfrugter og agurkerelish=kylling|kartoffel|steg|0|1|1.5
Børnevenlige spinatpandekager med fyld=okse|pandekage|pandekage|0|1|1
Jordskokkerisotto=veg|ris|risotto|0|0|.8
Hot honey kylling med stegte nudler=kylling|nudler|asiatisk|0|1|.7
Ovnbagt laks med kartofler og broccoli=fisk|kartoffel|ovn|0|1|.6
Laksefrikadeller med dildsauce=fisk|kartoffel|frikadelle|0|1|.6
Torsk i fad med porrer=fisk|ris|ovn|0|1|.7
Fiskegryde med kokosmælk=fisk|ris|kokos-karry|0|1|.5
Rejewok med nudler=skaldyr|nudler|asiatisk|0|1|.4
Tunpasta med majs=fisk|pasta|pasta|0|1|.4
Fiskefilet med rugbrød og remoulade=fisk|brød|stegt|0|1|.4
Chili sin carne=veg|ris|chili|1|1|.6
Linsebolognese=veg|pasta|pasta|1|1|.6
Grøntsagslasagne med spinat=veg|pasta|ovn|1|1|1
Tærte med broccoli og feta=veg|tærte|tærte|1|1|1
Kikærtekarry med ris=veg|ris|kokos-karry|1|1|.5
Græskarsuppe med brød=veg|brød|suppe|1|1|.7
Omelet med kartofler og purløg=veg|kartoffel|æg|0|1|.4
Falafel i pitabrød med salat=veg|brød|wrap|0|1|.4
Pizza med champignon og mozzarella=veg|pizza|pizza|0|1|.8
Spaghetti med kødsovs=okse|pasta|pasta|1|1|.6
Tacos med oksekød=okse|brød|wrap|0|1|.4
Hakkebøffer med bløde løg=okse|kartoffel|hakkebøf|0|1|.6
Okse i wok med broccoli=okse|nudler|asiatisk|0|1|.4
Burger med coleslaw=okse|brød|burger|0|1|.5
Gullasch med kartoffelmos=okse|kartoffel|dansk gryde|1|1|1.5
Frikadeller med kartoffelsalat=gris|kartoffel|frikadelle|1|1|.7
Koteletter i fad=gris|ris|ovn|1|1|.8
Pølser med kartoffelmos=pølse|kartoffel|dansk|0|1|.5
Flæskesteg med brune kartofler=gris|kartoffel|steg|0|1|2
Skinkestroganoff med ris=gris|ris|dansk gryde|1|1|.5
Karbonader med ærter og gulerødder=gris|kartoffel|stegt|0|1|.6
Kylling i karry med ris og æble=kylling|ris|karry|1|1|.6
Kyllingewok med grønt=kylling|nudler|asiatisk|0|1|.4
Hel kylling med rodfrugter=kylling|kartoffel|steg|0|1|1.3
Kyllingelår med bagte kartofler=kylling|kartoffel|ovn|0|1|.9
Pitabrød med kylling og dressing=kylling|brød|wrap|0|1|.4
Pastasalat med kylling og pesto=kylling|pasta|salat|0|1|.4
Kyllingesuppe med nudler=kylling|nudler|suppe|1|1|.6
Tandoori kylling med naan=kylling|ris|indisk|1|0|.6
Kalkungryde med gulerødder=kylling|ris|dansk gryde|1|1|.7
Lammefrikadeller med tzatziki=lam|bulgur|frikadelle|1|1|.6
Risotto med ærter og parmesan=veg|ris|risotto|0|1|.6
Vegetarisk shepherd's pie=veg|kartoffel|ovn|1|1|1
Squashgryde med kikærter=veg|ris|grønt gryde|1|1|.5
Blomkålssuppe med kartofler=veg|kartoffel|suppe|1|1|.6
Tomatsuppe med linser=veg|brød|suppe|1|1|.5
Fyldte peberfrugter med ris=veg|ris|ovn|1|0|.8
Bønnetacos med guacamole=veg|brød|wrap|0|1|.4
Grøn pastasalat med ærter=veg|pasta|salat|0|1|.3
Aubergine i ovn med bulgur=veg|bulgur|ovn|1|0|.8
Stegte nudler med broccoli og peanuts=veg|nudler|asiatisk|0|1|.4
Svampepasta med spinat=veg|pasta|pasta|0|1|.4
Kartoffelkarry med spinat=veg|ris|kokos-karry|1|1|.6
Æggekage med bacon og purløg=gris|brød|æg|0|1|.4
Porretærte med ost=veg|tærte|tærte|1|1|.9
Risnudelsalat med tofu=veg|nudler|salat|0|0|.4
Græsk salat med brød=veg|brød|salat|0|1|.3
Ovnbagt torsk med rodfrugter=fisk|kartoffel|ovn|0|1|.7
Laks i karry med ris=fisk|ris|kokos-karry|0|1|.5
Svinemørbrad med champignon og ris=gris|ris|dansk gryde|1|1|.7
Skinkeschnitzel med ærter=gris|kartoffel|stegt|0|1|.5
Oksegryde med rødder=okse|kartoffel|dansk gryde|1|1|1.8
Bøf med kartofler og bønner=okse|kartoffel|bøf|0|1|.5
Kødboller i tomatsovs med ris=gris|ris|frikadelle|1|1|.7
Kyllingespyd med bulgursalat=kylling|bulgur|grill|0|1|.6
Kylling i kokos og lime=kylling|ris|kokos-karry|1|1|.5
Kalkunfrikadeller med ovnkartofler=kylling|kartoffel|frikadelle|1|1|.8
Lammekoteletter med bønner=lam|kartoffel|bøf|0|1|.6
Minestrone med bønner=veg|pasta|suppe|1|1|.6
"""


@dataclass(frozen=True, slots=True)
class Label:
    """What a person says a dish is."""

    main: str
    starch: str
    style: str
    reheats: bool
    kids: bool
    hours: float


LABELS: dict[str, Label] = {}
for _row in _LABELS.strip().splitlines():
    _name, _value = _row.rsplit("=", 1)
    _m, _s, _st, _r, _k, _h = _value.split("|")
    LABELS[_name] = Label(_m, _s, _st, _r == "1", _k == "1", float(_h))
LABELS["Pizza"] = LABELS["Pizza med champignon og mozzarella"]

WEEKDAYS = ("mandag", "tirsdag", "onsdag", "torsdag", "fredag", "lørdag", "søndag")
FISH = ("fisk", "skaldyr")
CREAM = re.compile(r"(?<!kokos)(?<!plante)(?<!havre)\b(?:piske|madlavnings)?fløde\b")


# ------------------------------------------------------------------ the wishes, by hand
# Each note of the families, as a person reads it: (what, weekday or None, last weekday or
# None, the test of a dinner). "use": the dinner uses it and it is not bought.


def _name_has(*words: str) -> Any:
    return lambda day, label: any(w in day["dish"].lower() for w in words)


def _uses(pattern: str) -> Any:
    rule = re.compile(pattern)
    return lambda day, label: any(rule.search(i["name"].lower()) for i in day["ingredients"])


def _main(*mains: str) -> Any:
    return lambda day, label: label is not None and label.main in mains


_SOUP = lambda d, label: label is not None and label.style == "suppe"  # noqa: E731
# note: [(what, weekday or None, last weekday or None, the test of a dinner, words of a line about it)]
WISHES: dict[str, list[tuple[str, int | None, int | None, Any, tuple[str, ...]]]] = {
    "noget med fisk tirsdag": [("dish", 1, None, _main(*FISH), ("fisk",))],
    "fisk tirsdag": [("dish", 1, None, _main(*FISH), ("fisk",))],
    "brug fløden": [("use", None, None, _uses(CREAM.pattern), ("fløde",))],
    "hurtig mad onsdag": [("quick", 2, None, lambda d, label: label is not None and label.hours <= 0.6, ("hurtig",))],
    "brug fløden inden onsdag": [("use", None, 1, _uses(CREAM.pattern), ("fløde",))],
    "pizza fredag": [("dish", 4, None, _name_has("pizza"), ("pizza",))],
    "suppe mandag": [("dish", 0, None, _SOUP, ("suppe",))],
    "brug spinaten": [("use", None, None, _uses(r"spinat"), ("spinat",))],
    "noget med linser": [("dish", None, None, _uses(r"\blinse"), ("linser",))],
    "kylling torsdag": [("dish", 3, None, _main("kylling"), ("kylling",))],
    "ingen pasta fredag": [("not", 4, None, lambda d, label: label is not None and label.starch in ("pasta", "gnocchi"), ("pasta",))],
    "gerne lam": [("dish", None, None, _main("lam"), ("lam",))],
    "noget med laks onsdag": [("dish", 2, None, _uses(r"laks"), ("laks",))],
    "bøf fredag": [("dish", 4, None, _name_has("bøf", "entrecote", "steak", "ribeye"), ("bøf",))],
    "brug gulerødderne": [("use", None, None, _uses(r"guler[oø]d"), ("gulerød",))],
    "6 gæster lørdag": [("guests", 5, None, None, ("gæster",))],
    "lasagne onsdag": [("dish", 2, None, _name_has("lasagne"), ("lasagne",))],
    "noget med fisk tirsdag og noget med kylling torsdag": [
        ("dish", 1, None, _main(*FISH), ("fisk",)), ("dish", 3, None, _main("kylling"), ("kylling",)),
    ],
    "Vi vil gerne have suppe en dag, og lørdag kommer mormor, så noget lækkert": [
        ("dish", None, None, _SOUP, ("suppe",)), ("remark", 5, None, None, ("mormor",)),
    ],
    "fløden skal bruges inden tirsdag": [("use", None, 0, _uses(CREAM.pattern), ("fløde",))],
}  # fmt: skip
USE_BOUGHT = {"fløde": CREAM.pattern, "spinat": r"spinat", "gulerød": r"guler[oø]d"}


def _weekday(day: dict[str, Any]) -> int:
    return date.fromisoformat(day["date"]).weekday()


def _source(plan: dict[str, Any], day: dict[str, Any]) -> dict[str, Any]:
    if day["type"] != "rester":
        return day
    return next((d for d in plan["days"] if d["date"] == day.get("uses_leftovers_from")), day)


def _told(plan: dict[str, Any], words: tuple[str, ...]) -> list[dict[str, Any]]:
    """The checklist lines about a wish: they name its words."""
    return [
        c for c in plan.get("checklist") or [] if all(w in c["requirement"].lower() for w in words)
    ]


def _bought(plan: dict[str, Any], pattern: str) -> list[str]:
    rule = re.compile(pattern)
    return [
        f"{line['name']} -> {(line.get('product') or {}).get('name')}"
        for line in plan["shopping"]
        if not line.get("skipped")
        and not line.get("must_have")
        and (rule.search(line["name"].lower()) or rule.search(str((line.get("product") or {}).get("name") or "").lower()))
    ]  # fmt: skip


# ------------------------------------------------------------------ one plan


def judge_plan(row: dict[str, Any], hit: Any) -> None:
    """Everything wrong with one plan, said to ``hit(what, text, weight)``."""
    plan = row["plan"]
    cooked = [d for d in plan["days"] if d["type"] not in ("rester", "egen", "tom")]
    eaten: list[tuple[dict[str, Any], Label | None]] = []
    for day in plan["days"]:
        if day["type"] in ("egen", "tom"):
            if day["type"] == "tom":
                hit("tom dag", day["weekday"], 3)
            eaten.append((day, None))
            continue
        source = _source(plan, day)
        label = LABELS.get(source["dish"])
        if label is None and day["type"] != "rester":
            hit("ukendt ret (ikke dømt)", day["dish"], 0)
        eaten.append((day, label))
        if day["type"] == "rester":
            if label is not None and not label.reheats:
                hit("rester der ikke egner sig", source["dish"], 1)
            if label is not None and label.style == "salat" and "Varm" in str(day.get("steps")):
                hit("FALSK: varm en kold ret op", day["dish"], 3)
            continue
        if label is None:
            continue
        weekday = _weekday(day) < 5
        if label.main == "IKKE MIDDAG":
            hit("ikke aftensmad", day["dish"], 3)
        if weekday and label.hours > 1.25 and not _asked_for_time(row, day):
            hit("over 75 min. på en hverdag", f"{day['weekday']} {day['dish']} {label.hours} t", 3)
        tip = str(day.get("tip") or "")
        if "intet tilbehør" in tip and label.starch not in ("-",):
            hit("FALSK: siger intet tilbehør", f"{day['dish']} ({label.starch})", 3)
    # A third day in a row of the same starch (leftovers count as their dinner).
    run, last, last_date = 0, None, None
    for day, label in eaten:
        when = date.fromisoformat(day["date"])
        kind = label.starch if label is not None and label.starch != "-" else None
        follows = last_date is not None and (when - last_date).days == 1
        run = run + 1 if kind and follows and kind == last else (1 if kind else 0)
        if run == 3:
            hit("samme stivelse 3 dage i træk", f"{kind} til og med {day['weekday']}", 2)
        last, last_date = kind, when
    # Fish, where the week could have had it.
    eats_fish = not ({"fish", "shellfish"} & {*row.get("allergies", []), *row.get("avoid", [])})
    possible = [
        p[1] for p in row.get("pool") or []
        if p[11] is None and (lab := LABELS.get(p[1])) is not None and lab.main in FISH and not p[12]
    ]  # fmt: skip
    has_fish = any(
        label is not None and label.main in FISH for d, label in eaten if d["type"] != "rester"
    )
    if eats_fish and possible and not has_fish:
        hit("uge uden fisk, hvor der var fisk", ", ".join(possible[:3]), 2)
    _statements(row, cooked, hit)
    _wishes(row, eaten, hit)


def _asked_for_time(row: dict[str, Any], day: dict[str, Any]) -> bool:
    """They have time that day, or named the dish for it ("lasagne onsdag")."""
    note = str(row.get("note") or "").lower()
    named = any(
        w in day["dish"].lower()
        for w in re.findall(r"[a-zæøå]{4,}", note)
        if w not in ("noget", "gerne")
    )
    return WEEKDAYS[_weekday(day)] in note and ("god tid" in note or named)


def _statements(row: dict[str, Any], cooked: list[dict[str, Any]], hit: Any) -> None:
    """What the plan says about itself, checked."""
    plan = row["plan"]
    offers = sum(
        not line.get("skipped")
        and (
            bool((line.get("product") or {}).get("is_advertised"))
            or (bool(line.get("offer_name")) and not line.get("offer_missed"))
        )
        for line in plan["shopping"]
    )
    said = re.search(r"(\d+) varer? på tilbud", str(plan.get("summary") or ""))
    if (int(said[1]) if said else 0) != offers:
        hit("FALSK: antal tilbud", f"{plan.get('summary')} (rigtigt: {offers})", 3)
    if said and int(said[1]) == 1 and "1 varer" in str(plan.get("summary")):
        hit("FALSK: 1 varer", str(plan.get("summary")), 1)
    for check in plan.get("checklist") or []:
        text = check["requirement"]
        found = re.search(r'laves af kød i tern, ikke af "([^"]+)"', text)
        if found and not re.search(r"kød|flæsk|fars|kylling|kalv|lam", found[1].lower()):
            hit("FALSK: ikke kød", text, 3)
        if "har I fået" in text and any(
            d["type"] == "fast" and d["dish"] in text for d in plan["days"]
        ):
            hit("FALSK: egen fast ret kaldt en gentagelse", text, 3)
    for day in plan["days"]:
        if day["type"] == "rester":
            source = _source(plan, day)
            if source is day or source["dish"][:6].lower() not in day["dish"].lower():
                hit("FALSK: rester af noget andet", f"{day['dish']} / {source['dish']}", 3)


def _wishes(
    row: dict[str, Any], eaten: list[tuple[dict[str, Any], Label | None]], hit: Any
) -> None:
    """Each wish is kept, or the plan says it isn't; a line saying it is must be true."""
    plan, note = row["plan"], str(row.get("note") or "")
    if not note:
        return
    wishes = WISHES.get(note)
    if wishes is None:
        hit("note uden etiket (ikke dømt)", note, 0)
        return
    first = date.fromisoformat(plan["days"][0]["date"])
    for kind, day, last, test, words in wishes:
        days = [(d, label) for d, label in eaten if d["type"] not in ("egen", "tom")]
        if day is not None:
            days = [(d, label) for d, label in days if _weekday(d) == day]
        if last is not None:
            end = (last - first.weekday()) % 7
            days = [
                (d, label)
                for d, label in days
                if (date.fromisoformat(d["date"]) - first).days <= end
            ]
        cooked = [(d, label) for d, label in days if d["type"] != "rester"]
        if kind in ("dish", "quick"):
            kept = any(test(d, label) for d, label in cooked)
        elif kind == "not":
            kept = not any(test(d, label) for d, label in cooked)
        elif kind == "use":
            kept = any(test(d, label) for d, label in cooked)
            if bought := _bought(plan, USE_BOUGHT[words[0]]):
                hit("købt, skulle bruges op", f"{note}: {bought[:2]}", 3)
        elif kind == "guests":
            kept = bool(cooked) and all(
                int(d.get("people") or 0) >= 6 + int(row.get("size") or 0) for d, _label in cooked
            )
        else:  # a remark: told is all there is
            kept = False
        lines = _told(plan, words)
        if kept:
            if lines and not any(c["ok"] for c in lines):
                hit("FALSK: siger ønsket ikke er holdt", f"{note} / {lines[0]['requirement']}", 1)
            continue
        if any(c["ok"] for c in lines) and kind != "remark":
            hit("FALSK: siger ønsket er holdt", f"{note} / {[c['requirement'] for c in lines]}", 3)
        elif not lines:
            hit(
                "ønske tabt uden et ord",
                f"{note} ({kind} {WEEKDAYS[day] if day is not None else ''})",
                3,
            )


# ------------------------------------------------------------------ many plans


def judge(
    rows: list[dict[str, Any]],
) -> tuple[Counter[str], dict[str, list[str]], list[tuple[int, str]]]:
    """Counts of what is wrong, examples, and the worst plans."""
    total: Counter[str] = Counter()
    examples: dict[str, list[str]] = defaultdict(list)
    worst: list[tuple[int, str]] = []
    for row in rows:
        tag = f"{row['house']}/{row['shop']}/{row['mode']}/uge {row['week'] + 1}"
        total["plans"] += 1
        if "failed" in row:
            total["FAILED"] += 1
            examples["FAILED"].append(f"{tag}: {row['failed']}")
            continue
        bad = 0

        def hit(what: str, text: str, weight: int = 1, tag: str = tag) -> None:
            nonlocal bad
            total[what] += 1
            examples[what].append(f"{tag}: {text}")
            bad += weight

        judge_plan(row, hit)
        worst.append((bad, tag))
    return total, examples, sorted(worst, reverse=True)


def main(paths: list[str]) -> None:
    """Print the judgement of dumped plans."""
    rows = [row for path in paths for row in json.load(open(path, encoding="utf-8"))]  # noqa: SIM115
    total, examples, worst = judge(rows)
    print(f"## {total['plans']} plans")
    for what, count in total.most_common():
        print(
            f"  {what}: {count}   e.g. " + " ;; ".join(examples[what][:3])
            if what in examples
            else f"  {what}: {count}"
        )
    print("  worst", worst[:8])


if __name__ == "__main__":
    main(sys.argv[1:])


def show(row: dict[str, Any]) -> str:
    """A plan as the family sees it: days, what it says, and the list in short."""
    plan = row["plan"]
    out = [f"{row['house']}, {row['shop']}, {'AI' if row['mode'] == 'sane' else 'uden AI'}, uge {row['week'] + 1}"
           + (f', note "{row["note"]}"' if row.get("note") else "")]  # fmt: skip
    for day in plan["days"]:
        minutes = (
            f" ({day['total_minutes']} min.)"
            if day.get("total_minutes") and day["type"] != "rester"
            else ""
        )
        people = f" [{day['people']} pers.]" if day.get("people") else ""
        out.append(f"  {day['weekday'][:3]} {day['dish']}{minutes}{people}")
    out.append(f"  {plan.get('summary')} I alt {plan.get('total')} kr.")
    out += [f"  {'✓' if c['ok'] else '✗'} {c['requirement']}" for c in plan.get("checklist") or []]
    asked = [x["name"] for x in plan["shopping"] if x.get("confidence") in ("medium", "low") and not x.get("not_sold") and not x.get("skipped") and not x.get("must_have")]  # fmt: skip
    out.append(
        f"  Listen: {len(plan['shopping'])} linjer, spørgsmål: {', '.join(asked) or 'ingen'}"
    )
    return "\n".join(out)
