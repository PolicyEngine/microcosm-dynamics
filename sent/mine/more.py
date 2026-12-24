"""More drawn homes with other seeds, and what the small change touches."""

import importlib.util
import random
import sys

from cases import RATE
from draw import between, by_chance, by_law, homes, partners
from fix import CODE, fixed
from frames import differences, module_step
from populace_dynamics.from_2024 import in_payment
from ref import step

wrong = rows_seen = asked = touched = children = ends = 0
others = []
spec = importlib.util.spec_from_loader("changed", loader=None)
changed = importlib.util.module_from_spec(spec)
sys.modules["changed"] = changed
exec(compile(fixed(CODE.read_text()), "changed", "exec"), changed.__dict__)
plain_pay = in_payment.pay
for seed in range(100, 106):
    for ask in (by_law, by_chance):
        rows, rng = homes(700, seed), random.Random(seed)
        for year in RATE:
            rows = between(rows, year, rng)
            mine = step(rows, year, RATE[year], ask)
            theirs = module_step(rows, year, RATE[year], ask)
            found = differences(mine, theirs)
            wrong += len(found)
            for line in found[:3]:
                print(seed, year, line)
            in_payment.pay = changed.pay
            after = module_step(rows, year, RATE[year], ask)
            in_payment.pay = plain_pay
            widowed = {r["household_id"] for r in rows if r["partner_died_year"]}
            by_id = {r["person_id"]: r for r in rows}
            ends += sum(c[3] == "worker_not_paid" and by_id[c[0]]["family_role"] in ("child", "adult_child") for c in theirs[1])
            for a, b in zip(theirs[0], after[0], strict=True):
                if a != b:
                    who = by_id[a["person_id"]]
                    good = (who["family_role"] in ("child", "adult_child") and who["household_id"] in widowed
                            and a["monthly_dependents"] == 0 < b["monthly_dependents"])  # fmt: skip
                    touched += good
                    if not good:
                        others.append(a["person_id"])
            rows_seen, asked = rows_seen + len(rows), asked + len(mine[2])
            rows = partners(mine[0])
print(rows_seen, "rows,", asked, "asked,", wrong, "differences")
print("children's amounts ended as worker_not_paid:", ends, "- of these with a widowed person at home:", touched, "- anybody else touched:", len(others))
sys.exit(bool(wrong or others))
