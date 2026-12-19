"""What a plan must be, judged from the recipes and the shelves - not by the app's own checks."""

from __future__ import annotations

from collections import Counter, defaultdict
from datetime import date
from itertools import pairwise
import math
import re
from typing import Any

from custom_components.middagsro.amounts import package_size, parse_amount, to_base
from custom_components.middagsro.dishes import on_day, same_dish
from custom_components.middagsro.ingredients import spec_for
from custom_components.middagsro.mealplan import NO_DISH
from custom_components.middagsro.taste import starch
from custom_components.middagsro.week import everyday, in_season, traits

from ..allergen_labels import name_has, product_has

PANTRY = ("salt", "peber", "olie", "smør", "mel", "sukker", "eddike")


def portions(family: dict[str, Any]) -> float:
    """Adult portions of a dinner: a child under 12 eats 0.6, a small one 0.3."""
    eats = sum(
        1.0 if m["role"] == "adult" or m["age"] >= 12 else 0.6 if m["age"] > 5 else 0.3
        for m in family["household"]
    )
    return round(eats, 1) * family.get("portion_percent", 100) / 100


def forbidden(text: str, rules: list[str]) -> str | None:
    """The rule an ingredient's name breaks, by people's labels and not the app's words."""
    return next((rule for rule in rules if name_has(text, rule)), None)


def _cooked(plan: dict[str, Any]) -> list[dict[str, Any]]:
    return [d for d in plan["days"] if d["type"] not in ("rester", "egen", "tom")]


def _in_pantry(name: str) -> bool:
    words = re.findall(r"[a-zæøå]+", name.lower())
    return any(
        w == p or (len(p) > 2 and w.endswith(p) and len(w) > len(p) + 2)
        for w in words
        for p in PANTRY
    )


def judge(
    plan: dict[str, Any],
    family: dict[str, Any],
    *,
    names: set[str],
    recipe_ids: set[str],
    product_ids: set[int],
    earlier: list[str],
    sources: dict[str, dict[str, Any]],
    prices: bool,
) -> tuple[Counter[str], list[str]]:
    """Counts of what is wrong, and examples."""
    out: Counter[str] = Counter()
    examples: list[str] = []
    rules = [*family.get("allergies", []), *family.get("avoid", [])]

    def wrong(what: str, text: str) -> None:
        out[what] += 1
        examples.append(f"{what}: {text}")

    cooked = _cooked(plan)
    out["plans"] = 1
    out["dinners"] = len(cooked)
    for day in plan["days"]:
        if day["dish"] == NO_DISH or day["type"] == "tom":
            wrong("no dinner", day["date"])
        if day.get("recipe_id") and day["recipe_id"] not in recipe_ids:
            wrong("unknown id", f"{day['dish']} {day['recipe_id']}")
        if day["type"] == "rester" and (day.get("recipe_id") or day["ingredients"]):
            wrong("leftovers with a recipe", day["dish"])
        if day["type"] == "rester":
            source = next(
                (d for d in plan["days"] if d["date"] == day["uses_leftovers_from"]), None
            )
            if source is None or not source["makes_leftovers"]:
                wrong("leftovers of nothing", day["dish"])
    for day in cooked:
        if day["dish"] not in names and not day.get("new_dish"):
            wrong("invented", day["dish"])
        if not day["ingredients"]:
            wrong("no recipe", day["dish"])
        for item in day["ingredients"]:
            if rule := forbidden(item["name"], [r for r in rules if r != "gluten"]):
                wrong("allergy", f"{rule}: {item['name']} i {day['dish']}")
    for line in plan["shopping"]:
        product = line.get("product") or {}
        if product.get("id") and product["id"] not in product_ids:
            wrong("unknown id", f"{line['name']} {product['id']}")
        if line.get("skipped"):
            continue
        bought = product.get("name") or line["name"]
        rule = (
            next((r for r in rules if product_has(product, r)), None)
            if product
            else forbidden(bought, rules)
        )
        if rule:
            says = any(w in str(line.get("free") or "") for w in ("glutenfri", "laktosefri"))
            if not (rule == "gluten" and not product and says):
                wrong("allergy", f"{rule}: {line['name']} -> {bought}")
        if line.get("unsafe"):
            wrong("waits for a yes", f"{line['name']} {line['unsafe']}")
        if line.get("confidence") in ("medium", "low") and product:
            out["asked"] += 1
    # Repeats, in the week and in the weeks before.
    for index, day in enumerate(cooked):
        for other in [d["dish"] for d in cooked[:index]] + earlier:
            if day["dish"] == other or same_dish(day["dish"], other):
                told = any(
                    (c["requirement"].startswith(on_day(day)) and "I " in c["requirement"])
                    or "har I fået for nylig" in c["requirement"]  # said once, for the week
                    for c in plan["checklist"]
                )
                wrong("repeat, told" if told else "repeat", f"{day['dish']} = {other}")
    _needs(plan, cooked, sources, portions(family), wrong, out, prices)
    _variety(plan, cooked, family, wrong, out)
    return out, examples


def _needs(
    plan: dict[str, Any], cooked: list[dict[str, Any]], sources: dict[str, dict[str, Any]],
    eats: float, wrong: Any, out: Counter[str], prices: bool,
) -> None:  # fmt: skip
    """Every item of the recipes is bought, or shown; and in the amount the recipes say."""
    home = {row["name"] for row in plan.get("check_home") or []}
    need: dict[int, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    most: Counter[int] = Counter()  # ... with whole peppers for each dinner, and what a rule adds
    asked: dict[int, set[str]] = defaultdict(set)
    lines = {id(line): line for line in plan["shopping"]}
    tied = {
        (d, i): line
        for line in plan["shopping"]
        for d, i in (tuple(x) for x in line.get("for") or [])
    }
    for day in cooked:
        source = sources.get(day["dish"])
        for index, item in enumerate(day["ingredients"]):
            kind = spec_for(item["name"]).key
            if _in_pantry(item["name"]) or item["name"].strip().lower() in ("vand", "kogende vand"):
                continue
            line = tied.get((day["date"], index))
            if line is None:
                if item.get("basic") and (kind in home or item["name"].lower() in home):
                    continue
                if spec_for(item["name"]).skip or kind is None:
                    continue
                wrong("not bought or shown", f"{item['name']} i {day['dish']}")
                continue
            out["needs"] += 1
            if item.get("rule") and (parsed := parse_amount(str(item["amount"]))):
                most[id(line)] += to_base(*parsed)[1]  # type: ignore[index]
            if source is None or index >= len(source["ingredients"]):
                continue
            # The truth is the recipe itself, scaled here.
            raw = source["ingredients"][index]
            parsed = parse_amount(str(raw.get("amount") or ""))
            base = to_base(parsed[0], parsed[1] or "stk") if parsed else None
            factor = eats * (2 if day["makes_leftovers"] else 1) / (source.get("servings") or 4)
            if base:
                amount = base[1] * max(0.25, factor)
                need[id(line)][base[0]] += amount
                most[id(line)] += math.ceil(amount) if base[0] == "stk" else amount
                asked[id(line)].add(day["dish"])
            else:
                need[id(line)]["?"] += 1
    if not prices:
        return
    for key, wanted in need.items():
        line = lines[key]
        size = package_size((line.get("product") or {}).get("underline"))
        if len(wanted) != 1 or not size or size[0] not in wanted or line.get("buy_at"):
            continue
        out["amounts"] += 1
        amount, packs = wanted[size[0]], int(line.get("packages") or 1)
        text = f"{line['name']}: {packs} x {size[1]:g} for {amount:.0f} {size[0]}"
        if size[1] * packs < amount * 0.9:
            wrong("too little", text)
        elif packs > math.ceil(most[key] / size[1]) + 1:
            wrong("too much", text)


def _variety(
    plan: dict[str, Any], cooked: list[dict[str, Any]], family: dict[str, Any], wrong: Any,
    out: Counter[str],
) -> None:  # fmt: skip
    """The same meat at most twice, no two of a kind in a row, vegetarian days, minutes."""
    kinds = [(day, traits(day["dish"], day["ingredients"])) for day in cooked]
    first = date.fromisoformat(plan["days"][0]["date"])
    meats = Counter(
        ((date.fromisoformat(d["date"]) - first).days // 7, t.protein)
        for d, t in kinds
        if t.protein
    )
    few = any("passer til planen" in c["requirement"] for c in plan["checklist"])
    for (_week, meat), count in meats.items():
        if count > 2:
            wrong(
                "same meat, told" if few else "same meat",
                f"{meat} {count} gange: "
                + ", ".join(d["dish"] for d, t in kinds if t.protein == meat),
            )
    for (one, a), (two, b) in pairwise(kinds):
        if a.form and a.form == b.form:
            wrong("two of a kind", f"{one['dish']} / {two['dish']}")
    veg = sum(d["type"] == "vegetar" for d in cooked)
    if not family.get("min_vegetarian", 0) <= veg <= family.get("max_vegetarian", 1):
        wrong("vegetarian days, told" if few else "vegetarian days", str(veg))
    for day, kind in kinds:
        if not kind.dinner and not day.get("new_dish"):
            wrong("a side for dinner", day["dish"])
        when = date.fromisoformat(day["date"]).weekday()
        if when < 5 and (day["active_minutes"] or 0) > 30:
            wrong("too long on a weekday", f"{day['dish']} {day['active_minutes']}")
    offered = {
        line["name"]
        for line in plan["shopping"]
        if (line.get("offer_name") and not line.get("offer_missed"))
        or (line.get("product") or {}).get("is_advertised")
        or line.get("buy_at")
    }
    hits = 0
    for day, kind in kinds:
        if not kind.main or everyday(kind.main):
            continue
        index = next(
            (i for i, item in enumerate(day["ingredients"]) if item["name"] == kind.main), None
        )
        line = next(
            (
                found
                for found in plan["shopping"]
                if [day["date"], index] in [list(x) for x in found.get("for") or []]
            ),
            None,
        )
        hits += line is not None and line["name"] in offered
    out["main on offer"] += hits
    out["weeks half on offer"] += hits >= math.ceil(len(cooked) / 2)


def _third_starch(plan: dict[str, Any], day: dict[str, Any], dish: Any) -> bool:
    """Would a dish on a day be the third day in a row of the same starch (leftovers count)?"""
    if not dish.starch:
        return False
    eaten = []
    for other in plan["days"]:
        source = next(
            (d for d in plan["days"] if d["date"] == other.get("uses_leftovers_from")), other
        )
        if source is day:
            eaten.append((other["date"], dish.starch))
        elif other["type"] in ("tom", "egen") or not source.get("ingredients"):
            eaten.append((other["date"], None))
        else:
            names = [str(i["name"]) for i in source["ingredients"]]
            eaten.append((other["date"], starch(str(source["dish"]), names)))
    run = 0
    for (_when, kind), previous in zip(eaten, [(None, None), *eaten], strict=False):
        run = run + 1 if kind and kind == previous[1] else 1
        if run >= 3 and kind == dish.starch:
            return True
    return False


def better_offers(plan: dict[str, Any], dishes: list[Any], family: dict[str, Any]) -> str | None:
    """A dinner whose main item is on offer that could have been on a day instead of one whose
    isn't, with every other rule kept; None when the avis had no more to give."""
    cooked = _cooked(plan)
    kinds = [traits(d["dish"], d["ingredients"]) for d in cooked]
    meats = Counter(k.protein for k in kinds if k.protein)
    limit = max(
        2,
        math.ceil(
            (len(cooked) - family.get("max_vegetarian", 1))
            / max(1, len({d.protein for d in dishes if d.protein}))
        ),
    )
    by_name = {d.name: d for d in dishes}
    veg = sum(d["type"] == "vegetar" for d in cooked)
    for index, day in enumerate(cooked):
        now = by_name.get(day["dish"])
        when = date.fromisoformat(day["date"])
        if (
            now is None
            or now.main_offer
            or now.due
            or (day["type"] == "vegetar" and veg <= family.get("min_vegetarian", 0))
        ):
            continue
        if any(f.get("weekday") == when.weekday() for f in family.get("fixed_days", [])):
            continue
        if family.get("note") and now.protein in ("fisk", "skaldyr"):
            continue  # asked for
        for dish in dishes:
            if (
                not dish.offer_on(when)
                or dish.unlinked
                or dish.risky
                or dish is now
                or dish.again is not None
            ):
                continue
            others = [d["dish"] for i, d in enumerate(cooked) if i != index]
            if any(same_dish(dish.name, o) or dish.name == o for o in others):
                continue
            if (
                dish.protein
                and meats[dish.protein] - (kinds[index].protein == dish.protein) >= limit
            ):
                continue
            if dish.form and dish.form in [
                k.form for i, k in enumerate(kinds) if abs(i - index) == 1
            ]:
                continue
            if when.weekday() < 5 and dish.active > 30:
                continue
            if day["makes_leftovers"] and (
                dish.form in ("brød", "salat", "wok") or dish.fish or not dish.reheats
            ):
                continue
            if (
                now.fish
                and sum(by_name[d["dish"]].fish for d in cooked if d["dish"] in by_name) == 1
            ):
                continue  # the week's only fish
            if _third_starch(plan, day, dish):
                continue
            if (
                dish.vegetarian
                and day["type"] != "vegetar"
                and veg >= family.get("max_vegetarian", 1)
            ):
                continue
            if (when.weekday() < 5 and dish.total > 75) or not in_season(dish.name, when):
                continue
            return f"{dish.name} i stedet for {day['dish']}"
    return None
