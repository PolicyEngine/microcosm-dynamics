"""More drawn homes with new seeds: the module against the program that goes
person by person, and whom the change since before.py touches."""

import importlib.util
import random
import sys

from cases import RATE
from draw import between, by_chance, by_law, homes, partners
from frames import differences, module_step
from populace_dynamics.from_2024 import in_payment
from ref import step

spec = importlib.util.spec_from_file_location("before", "mine/before.py")
before = importlib.util.module_from_spec(spec)
sys.modules["before"] = before
spec.loader.exec_module(before)
now_pay = in_payment.pay
wrong = rows_seen = asked = ends = kept = others = 0
for seed in range(300, 305):
    for ask in (by_law, by_chance):
        rows, rng = homes(700, seed), random.Random(seed)
        for year in RATE:
            rows = between(rows, year, rng)
            mine = step(rows, year, RATE[year], ask)
            now = module_step(rows, year, RATE[year], ask)
            found = differences(mine, now)
            wrong += len(found)
            for line in found[:3]:
                print(seed, year, line)
            in_payment.pay = before.pay
            old = module_step(rows, year, RATE[year], ask)
            in_payment.pay = now_pay
            given = {r["person_id"]: r for r in rows}
            widowed = {r["household_id"] for r in rows if r["partner_died_year"]}
            ended = {(c[0], c[2]) for c in now[1]}
            for a, b in zip(old[0], now[0], strict=True):
                who = given[a["person_id"]]
                child = who["family_role"] in ("child", "adult_child")
                raised = who["monthly_dependents"] * (1 + RATE[year])
                ends += child and (a["person_id"], "dependents") in ended and b["age"] < 18
                if a != b:
                    good = (
                        child
                        and who["household_id"] in widowed
                        and a["monthly_dependents"] == 0
                        and abs(b["monthly_dependents"] - raised) < 1e-9
                        and (a["person_id"], "dependents") not in ended
                    )
                    kept += good
                    others += not good
            rows_seen, asked = rows_seen + len(rows), asked + len(mine[2])
            rows = partners(mine[0])
print(rows_seen, "rows,", asked, "asked,", wrong, "differences")
print("children under 18 whose amount still ends after a recovery:", ends)
print("children who now keep the raised amount:", kept, "- anybody else touched:", others)
sys.exit(bool(wrong or others or not kept or not ends))
