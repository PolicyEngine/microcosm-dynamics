"""Many homes with an event: the run passes, and what else would pass."""

import importlib.util
import sys
import time
from collections import Counter

import numpy as np
import pandas as pd

sys.path.insert(0, "mine")
import same  # noqa: E402
from test_from_2024_reviewed_cases import cells, opening  # noqa: E402

from populace_dynamics.from_2024 import columns  # noqa: E402

spec = importlib.util.spec_from_file_location("old_columns", "old_columns.py")
old_columns = importlib.util.module_from_spec(spec)
sys.modules["old_columns"] = old_columns
spec.loader.exec_module(old_columns)
KINDS = list(columns.REASONS)


def homes(count, seed):
    rng, rows = np.random.default_rng(seed), []

    def money(chance, low=5, high=1500):
        return float(rng.integers(low, high)) * (rng.random() < chance)

    for home in range(1, count + 1):
        n, at = len(rows) + 1, {"household_id": home}
        own = {"disability": money(0.7, *((5, 120), (300, 900))[home % 2])}
        hers = {"age": int(rng.integers(50, 64)), "code": 1, "spouse": n + 1}
        if rng.random() < 0.3:
            hers["age"] = int(rng.integers(30, 50))
        hers |= {"dependents": money(0.4), "survivors": money(0.2)}
        hers["disabled"] = bool(rng.random() < 0.5)
        kind = "disability" if rng.random() < 0.5 else "retirement"
        age = int(rng.integers(*((40, 65), (66, 80))[kind == "retirement"]))
        his = {"age": age, "code": 1, "spouse": n, "female": False}
        his[kind] = money(0.85, 600, 2600)
        if home % 5 == 0:
            hers, his = hers | {"code": 4}, his | {"code": 4}
            del hers["spouse"], his["spouse"]
        rows += [at | hers | own, at | his]
        for _ in range(int(rng.integers(1, 4))):
            child = {"age": int(rng.integers(8, 19)), "dependents": money(0.8)}
            if rng.random() < 0.2:
                child = {"age": child["age"], "survivors": money(0.8)}
            child["disabled"] = bool(rng.random() < 0.15)
            rows.append(at | child)
    first = opening(*rows)
    both = first["monthly_disability"].gt(0) & first["age"].ge(40)
    for number in first.loc[both, "person_id"].iloc[::4]:
        cells(
            first,
            number,
            monthly_retirement=300.0,
            worker_type="two_worker_amounts",
            full_benefit=np.nan,
            claim_factor=np.nan,
        )
    return first


def others(before, after, changes, up):
    """The same rows with other amounts and reasons, and the right ones."""
    was = before.set_index("person_id")
    rows = []
    for x in changes.itertuples():
        own = was.at[x.person_id, "monthly_disability"] * up
        wife = was.at[x.person_id, "monthly_dependents"] * up
        amounts = {0.0, x.before / 2, x.before + own, wife, wife + own}
        amounts |= {x.before + own + 0.01, x.before + own + 5}
        for amount in amounts:
            if min(abs(amount - x.after), abs(amount - x.before)) < 0.005:
                continue
            for reason in columns.REASONS[x.kind]:
                cell = [x.person_id, x.year, x.kind, reason, x.before, amount]
                rows.append([*cell, x.reason, x.after])
    names = [*list(changes), "right_reason", "right"]
    return pd.DataFrame(rows, columns=names)


def main():
    begun, people, years = time.time(), 0, 0
    reasons, stopped = Counter(), Counter()
    passed = {"old": Counter(), "new": Counter()}
    invented = 0
    for seed in range(1, 200):
        if time.time() - begun > 330:
            break
        share = (0.1, 0.25, 0.45)[seed % 3]
        try:
            done = same.project(homes(250, seed), 0, seed, share)
        except ValueError as error:
            stopped[str(error)[:150]] += 1
            continue
        people += len(done.tables[2024])
        for year in (2025, 2026, 2027):
            years += 1
            before, after = done.tables[year - 1], done.tables[year]
            changes = done.changes[year]
            reasons.update(zip(changes["kind"], changes["reason"]))
            if seed > 45:
                continue
            up = 1 + {2025: 0.025, 2026: 0.028, 2027: 0.036}[year]
            wrong = others(before, after, changes, up)
            invented += len(wrong)
            tables = [t.set_index("person_id") for t in (before, after)]
            for name, module in (("old", old_columns), ("new", columns)):
                out = module._not_borne_out(wrong, *tables, up)
                for x in wrong[~out].itertuples():
                    zero = "0" if x.right == 0 else "more"
                    way = "up" if x.after > x.before else "down"
                    if x.after == 0:
                        way = "to 0"
                    key = (x.kind, x.right_reason, zero, x.reason, way)
                    passed[name][key] += 1
    print(seed, "seeds", people, "people", years, "years; stopped:", stopped)
    print(dict(reasons))
    print(invented, "made-up rows; passed by the old and the new check:")
    for key in sorted(passed["old"] | passed["new"]):
        print(passed["old"][key], passed["new"][key], *key)


main()
