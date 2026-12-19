"""Round 5, r5drift: random families that also tell allergies, say yes (and take it back),
keep must-haves, add food themselves and change the household, in all four shops; every
rule of the family sim is checked after each step, and three more:

HELD_SENT  a line that waited for a yes is on a list after a step that was no yes for it
STUCK      a yes was given and the line still waits, or no allergy is left and a line waits
KEY        a yes kept without its shop

    R5_SEEDS=0-199 pytest tests/test_zz_r5drift_random.py -s
"""

# ruff: noqa: F811
from __future__ import annotations

import os
import random
from typing import Any

from custom_components.middagsro import mealplan as mp
from custom_components.middagsro.safety import is_bare_key, product_key, shop_of
from tests.sim import family as fs
from tests.sim.test_family import october, world  # noqa: F401
from tests.test_etilbud import site  # noqa: F401

RULES = os.environ.get("R5_RULES", "milk,shellfish,fish,gluten").split(",")
OWN = ["", "fløde", "rejer"]
MUSTS = [
    [{"name": "Kaffe", "product_id": 2004, "amount": 1}],
    [{"name": "Kaffe", "product_id": 2004, "amount": 1},
     {"name": "Piskefløde", "product_id": 1013, "amount": 2}],
    [{"name": "Rejer", "product_id": None, "amount": 1}],
    [{"name": "Piskefløde", "product_id": 1013, "amount": 1},
     {"name": "Laksefilet", "product_id": 1003, "amount": 1}],
]  # fmt: skip
# (Not a product of the sim's by number or name: the judge counts those as the dinners'.)
FOOD = [{"product_id": 1013, "amount": 2}, {"product_id": 1003, "amount": 1},
        {"name": "Mælk", "amount": 1}, {"name": "Rugbrød", "amount": 1}]  # fmt: skip
# Known (test_zz_r5drift_chain.py): chains/move puts a waiting line on Lister.
SKIP_KINDS = set(filter(None, os.environ.get("R5_SKIP", "").split(",")))


def on_a_list(line: dict[str, Any]) -> bool:
    ref = line.get("etilbud") or {}
    return bool(
        line.get("sent") or ref.get("on") or line.get("cart") or line.get("listed")
        or line.get("sending")
    )  # fmt: skip


class Allergic(fs.World):
    """The sim's family, who also tell allergies and say yes."""

    async def reset(self) -> None:
        await super().reset()
        self.yes_for: str | None = None

    def _settings(self, **change: Any) -> dict[str, Any]:
        return {**self.store.settings, **change}

    async def do_allergy(self, a: int, b: int) -> None:
        """Tick or untick an allergy, write one of their own, or clear them all."""
        now = list(self.store.settings.get("allergies") or [])
        if b % 5 == 0:
            settings = self._settings(allergies=[], allergies_other="")
        elif b % 5 == 1:
            settings = self._settings(allergies_other=OWN[a % len(OWN)])
        else:
            rule = RULES[a % len(RULES)]
            now = [r for r in now if r != rule] if rule in now else [*now, rule]
            settings = self._settings(allergies=now)
        await self.call("settings", settings=settings)

    async def do_must(self, a: int, b: int) -> None:
        await self.call("settings", settings=self._settings(must_haves=MUSTS[a % len(MUSTS)]))

    async def do_food(self, a: int, b: int) -> None:
        """The family adds food themselves (it may be something they can't have)."""
        if self.plan():
            what = FOOD[a % len(FOOD)]
            got = await self.call("plan/add", plan_id=self.plan()["id"], listed=b % 4 == 1, **what)  # type: ignore[index]
            if got["success"]:
                self.added[got["result"]["id"]] = self.plan()["id"]  # type: ignore[index]

    async def do_yes(self, a: int, b: int) -> None:
        """Yes to a line that waits (as the screen shows it), or the yes taken back."""
        plan = self.plan()
        if not plan:
            return
        if b % 4 == 3:
            line = self.line(a, lambda x: x.get("unsafe_ok"))
            if line:
                await self.call(
                    "plan/review", plan_id=plan["id"], line_id=line["id"], action="unkeep"
                )
            return
        line = self.line(a, lambda x: x.get("unsafe"))
        if not line:
            return
        shown = {"for": product_key(line, shop_of(self.planner)), "why": list(line["unsafe"])}
        got = await self.call(
            "plan/review", plan_id=plan["id"], line_id=line["id"], action="keep", shown=shown
        )
        STATS["yes"] += bool(got["success"])
        if got["success"]:
            self.yes_for = line["id"]
            self.skipped.discard(line["id"])

    # ---------------------------------------------------------------- the three new rules

    def waiting(self) -> dict[str, tuple[Any, tuple[str, ...]]]:
        return {
            line["id"]: ((line.get("product") or {}).get("id"), tuple(line["unsafe"]))
            for plan in self.store.plans
            for line in plan["shopping"]
            if line.get("unsafe") and not on_a_list(line)
        }

    def check_holds(self, before: dict[str, Any], kind: str) -> None:
        settings = self.store.settings
        for plan in self.store.plans:
            for line in plan["shopping"]:
                was = before.get(line["id"])
                if (
                    was
                    and kind not in ("allergy", "must", "yes", *SKIP_KINDS)
                    and on_a_list(line)
                    and (line.get("product") or {}).get("id") == was[0]
                    and not line.get("unsafe_ok")
                ):
                    self.broken(
                        "HELD_SENT", f"{line['name']} waited for a yes ({was[1]}), {kind} sent it"
                    )
                if kind == "yes" and line["id"] == self.yes_for and line.get("unsafe"):
                    self.broken("STUCK", f"{line['name']}: yes said, still waits {line['unsafe']}")
                if (
                    line.get("unsafe")
                    and not settings.get("allergies")
                    and not settings.get("allergies_other")
                    and not settings.get("avoid")
                    and not settings.get("avoid_other")
                ):
                    self.broken("STUCK", f"{line['name']} waits {line['unsafe']}, no allergy left")
        for key in self.store.approved:
            if is_bare_key(key):
                self.broken("KEY", f"a yes kept without its shop: {key}")


WEIGHTS = {**fs.WEIGHTS, "allergy": 6, "must": 3, "food": 5, "yes": 8, "guests": 4}


def sequence(seed: int, length: int) -> list[tuple[str, int, int]]:
    rng = random.Random(seed * 7919 + 5)
    kinds, odds = list(WEIGHTS), list(WEIGHTS.values())

    def step(kind: str) -> tuple[str, int, int]:
        return kind, rng.randrange(1000), rng.randrange(1000)

    return [
        step("must"),
        step("gen"),
        *(step(rng.choices(kinds, odds)[0]) for _ in range(length)),
    ]


async def play(world: Allergic, actions: list[tuple[str, int, int]]) -> tuple[Any, int]:
    await world.reset()
    for n, action in enumerate(actions):
        try:
            before = world.waiting()
            STATS["held"] += bool(before)
            STATS["steps"] += 1
            world.yes_for = None
            await world.act(action)
            world.check()
            world.check_holds(before, action[0])
        except fs.Broken as err:
            return err, n
        except Exception as err:
            return fs.Broken("CRASH", f"{action}: {type(err).__name__}: {err}"), n
    return None, len(actions)


STATS = {"held": 0, "steps": 0, "yes": 0}


def _seeds() -> range:
    first, _, last = os.environ.get("R5_SEEDS", "0-5").partition("-")
    return range(int(first), int(last or first) + 1)


async def test_random_allergic_families(world: fs.World) -> None:
    world.__class__ = Allergic
    steps = int(os.environ.get("R5_STEPS", "25"))
    found: dict[str, str] = {}
    for seed in _seeds():
        actions = sequence(seed, steps)
        err, at = await play(world, actions)  # type: ignore[arg-type]
        if err is None:
            continue
        cut = actions[: at + 1]
        # shorten: take steps out while the same rule breaks
        changed = True
        while changed:
            changed = False
            for n in range(len(cut) - 1, 0, -1):
                trial = cut[:n] + cut[n + 1 :]
                got, at2 = await play(world, trial)  # type: ignore[arg-type]
                if got is not None and got.code == err.code:
                    cut, err, changed = trial[: at2 + 1], got, True
                    break
        found[f"{seed}"] = f"{err.code}: {err.detail}\n    {cut}"
        print(f"\nseed {seed}: {found[str(seed)]}")
    print("STATS", STATS)
    assert not found, "\n".join(f"{k}: {v}" for k, v in found.items())


_ = mp  # the sim's list entries
