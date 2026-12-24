"""Drawn people through the module and through by_row.py, and the time."""

import resource
import sys
import time

import numpy as np
import pandas as pd

sys.path[:0] = ["mine", "tests/from_2024"]
import by_row
import test_in_payment as tests
from populace_dynamics.engine.loop import PeriodContext
from populace_dynamics.from_2024 import in_payment

OUTCOMES = ("started", "own_is_larger", "earlier_is_larger", "waiting", "no_link")


class Answers(dict):
    """An answer for anybody and any year, always the same one."""

    def __missing__(self, asked):
        rng = np.random.default_rng([int(x) for x in asked])
        outcome = OUTCOMES[rng.integers(5)]
        amount = float(rng.integers(50, 1500)) if outcome == "started" else None
        return amount, outcome


homes = written = asked = 0
for seed in range(6):
    people, events = tests.draw_people(np.random.default_rng(100 + seed), 200)
    events["answers"] = Answers()
    both = []
    for pay in (in_payment.pay, by_row.pay2):
        tests.pay = pay
        both.append(tests.run(people, **events))
    tests.check_every_amount(both[0])
    tests.check_states(both[0])
    for year in tests.YEARS:
        pd.testing.assert_frame_equal(both[0].tables[year], both[1].tables[year])
        rows = [
            h.changes[year].sort_values(["person_id", "kind"], ignore_index=True)
            for h in both
        ]
        pd.testing.assert_frame_equal(*rows, check_dtype=False)
        written += len(rows[0])
    homes += 200
    asked += len(both[0].asked)
print(homes, "drawn homes to 2027:", written, "changes,", asked, "questions, all the same")

# 100,000 homes: 5,000 drawn ones, twenty times over, with one year's events.
people, events = tests.draw_people(np.random.default_rng(7), 5000)
one = pd.DataFrame(people).astype(dict.fromkeys(tests.NULLABLE, "Int64"))
links = ["person_id", "spouse_person_id", "care_child_person_id"]
copies = []
for n in range(20):
    copy = one.copy()
    copy[links] += n * len(one)
    copy["household_id"] += n * 5000
    copies.append(copy)
table = pd.concat(copies, ignore_index=True)
table["age"] += 1
table["year"] = 2025
pick = np.random.default_rng(8).random(len(table))
paid = table["monthly_disability"] > 0
table.loc[paid & (pick < 0.03), "di_recovery_year"] = 2025
table.loc[paid & (pick > 0.97), "di_conversion_year"] = 2025
new = table["spouse_person_id"].notna() & (table["person_id"] % 50 == 0)
table.loc[new, ["survivor_outcome", "marital_status"]] = ["waiting", "widowed"]
table.loc[new, "partner_died_year"] = 2025
table.loc[new, "spouse_person_id"] = pd.NA
print(len(table), "people in", table["household_id"].nunique(), "homes,", int(new.sum()), "new widows and widowers")
base = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
for _ in range(2):
    changes, start = {}, time.time()
    in_payment.pay(
        table,
        PeriodContext(0, 2025, 0, {}),
        None,
        increase=tests.RISE.__getitem__,
        new_widow=lambda row: (row["monthly_survivors"] + 500.0, "started"),
        changes=changes,
    )
    print(round(time.time() - start, 2), "s for the year,", len(changes[2025]), "changes")
top = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
print("highest memory", round(top / 1024), "MB, of which", round(base / 1024), "MB before the first call")
