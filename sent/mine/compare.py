"""My program and the module, on cases worked out by hand and drawn homes."""

import collections
import random
import sys
import time
import traceback

import numpy as np
import pandas as pd

from cases import CASES, RATE, person, worker
from draw import between, by_chance, by_law, homes, partners
from frames import differences, module_step, plain, shuffled, to_frame, to_rows
from ref import step

QUICK = "quick" in sys.argv
bad = 0


def tell(name, found, show=8):
    global bad
    bad += bool(found)
    print("ok " if not found else "BAD", name, f"({len(found)})" if found else "")
    for line in found[:show]:
        print("     ", line)


def tried(name, work):
    """Runs work(), which returns a list of what's wrong."""
    try:
        tell(name, work())
    except Exception as error:
        tell(name, [f"{type(error).__name__}: {str(error)[:300]}"] + traceback.format_exc().splitlines()[-5:-1])


# The hand cases ----------------------------------------------------------
def hand(name, year, rows, answers, expected, changes):
    ask = lambda row: answers[row["person_id"]]
    out, log, calls, *_ = module_step(rows, year, RATE[year], ask)
    found, by_id = [], {r["person_id"]: r for r in out}
    for number, cells in expected.items():
        for name, want in cells.items():
            got = by_id[number][name]
            number_ = isinstance(want, (int, float)) and isinstance(got, (int, float))
            if not (abs(got - want) < 1e-6 if number_ else got == want):
                found.append(f"{number} {name}: got {got}, by hand {want}")
    got = sorted((p, k, r, round(b, 5), round(a, 5)) for p, _, k, r, b, a in log)
    want = sorted((p, k, r, round(float(b), 5), round(float(a), 5)) for p, k, r, b, a in changes)
    if got != want:
        found.append(f"changes: got {got}, by hand {want}")
    if {c["person_id"] for c in calls} != set(answers):
        found.append("asked about others")
    return found


for one in CASES:
    tried("by hand: " + one[0], lambda one=one: hand(*one))


# Drawn homes -------------------------------------------------------------
def drawn(ask, n, seed, text):
    found, rows, rng = [], homes(n, seed), random.Random(seed + 1)
    seen, asked, people = collections.Counter(), 0, 0
    for year in RATE:
        rows = between(rows, year, rng)
        mine = step(rows, year, RATE[year], ask)
        module = module_step(rows, year, RATE[year], ask, text=text)
        found += [f"{year}: {x}" for x in differences(mine, module)]
        seen.update((k, w) for _, _, k, w, _, _ in module[1])
        asked, people = asked + len(mine[2]), people + len(rows)
        rows = partners(mine[0])
    print(f"   {ask.__name__}, {n} homes, {people} rows, {asked} asked;",
          "; ".join(f"{k} {w} {c}" for (k, w), c in sorted(seen.items())))  # fmt: skip
    return found


for ask in (by_law, by_chance):
    for text in ("object",) if QUICK else ("object", "str"):
        n = 500 if QUICK else 1500
        tried(f"drawn, {ask.__name__}, {text}", lambda: drawn(ask, n, 20261224, text))
if QUICK:
    sys.exit(bool(bad))


# Order, index, neighbours ------------------------------------------------
def first_year(n=400, seed=5):
    return between(homes(n, seed), 2025, random.Random(6))


def in_any_order():
    rows, found = first_year(), []
    base = module_step(rows, 2025, 0.02, by_chance)
    for seed in range(3):
        mixed = shuffled(rows, seed)
        other = module_step(mixed, 2025, 0.02, by_chance)
        if [r["person_id"] for r in other[0]] != [r["person_id"] for r in mixed]:
            found.append("another order came back")
        a, b = ({r["person_id"]: r for r in x[0]} for x in (base, other))
        found += [f"{n}" for n in a if a[n] != b[n]]
        if sorted(base[1]) != sorted(other[1]):
            found.append("other changes")
    return found


def index_kept():
    rows, found = first_year(100), []
    base = module_step(rows, 2025, 0.02, by_chance)
    n = len(rows)
    for index in (pd.Index(range(n - 1, -1, -1)), pd.Index([7] * n),
                  pd.Index([f"r{i}" for i in range(n)]), pd.RangeIndex(5, 5 + n)):  # fmt: skip
        other = module_step(rows, 2025, 0.02, by_chance, index=index)
        if base[0] != other[0] or base[1] != other[1]:
            found.append(str(index)[:60])
    return found


def neighbours():
    rows = first_year(200, 9)
    base = {r["person_id"]: r for r in module_step(rows, 2025, 0.02, by_chance)[0]}
    more = [r | {"person_id": r["person_id"] + 10**17, "household_id": r["household_id"] + 10**17}
            | {c: r[c] + 10**17 for c in ("spouse_person_id", "late_spouse_person_id", "care_child_person_id") if r[c]}
            for r in first_year(200, 11)]  # fmt: skip
    mine = step(more + rows, 2025, 0.02, by_law)
    theirs = module_step(more + rows, 2025, 0.02, by_law)
    found = differences(mine, theirs)
    both = module_step(more + rows, 2025, 0.02, by_chance)[0]
    return found + [str(r["person_id"]) for r in both if r["person_id"] in base and base[r["person_id"]] != r]


tried("another order of rows changes nobody", in_any_order)
tried("the index comes back, repeated labels too", index_kept)
tried("more homes, with numbers above 2**53, change nobody", neighbours)


# Small and odd tables ----------------------------------------------------
def small():
    found = []
    alone = person(1, 2025, 40)
    for name, rows in (
        ("nobody", []), ("one without amounts", [alone]),
        ("one retired", [alone | worker("retired_worker", 100, 0.8)]),
        ("one child at home alone", [alone | dict(age=10, birth_year=2015, monthly_dependents=5.0, family_role="child")]),
    ):  # fmt: skip
        try:
            theirs = module_step(rows, 2025, 0.02, by_law)
            mine = step(rows, 2025, 0.02, by_law)
            found += [f"{name}: {x}" for x in differences(mine, theirs)]
            log = theirs[4]
            print("   ", name, "changes", len(log), dict(log.dtypes.astype(str)))
        except Exception as error:
            found.append(f"{name}: {type(error).__name__}: {error}")
    return found


def nothing_rises():
    rows = first_year(200, 13)
    mine = step(rows, 2025, 0.0, by_law)
    return differences(mine, module_step(rows, 2025, 0.0, by_law))


def missing_amounts():
    """A missing amount has to stay missing, so that the table is refused."""
    found = []
    for col in ("monthly_retirement", "monthly_disability", "monthly_survivors", "monthly_dependents"):
        for role, extra in (("adult", {}), ("carer", {"care_child_person_id": 2}), ("child", {"age": 12, "birth_year": 2013})):
            for event in ({}, {"di_recovery_year": 2025}, {"di_conversion_year": 2025}, {"partner_died_year": 2025, "survivor_outcome": "waiting"}):
                row = person(1, 2025, 65) | dict(
                    monthly_disability=100.0, monthly_survivors=50.0, monthly_dependents=20.0,
                    family_role=role, claim_state="paid", worker_type="disabled_worker",
                    full_benefit=100.0, claim_factor=1.0) | extra | event | {col: None}  # fmt: skip
                try:
                    out, log, *_ = module_step([row, person(2, 2025, 9)], 2025, 0.02, by_chance)
                except Exception as error:
                    print("    stops:", col, role, event, type(error).__name__, str(error)[:80])
                    continue
                out = out[0]
                if all(out["monthly_" + k] is not None for k in ("retirement", "disability", "survivors", "dependents")):
                    print("    filled:", col, role, event, "->", out[col])
    return found


def bad_answers():
    """What does the step do with an answer that isn't allowed?"""
    row = person(1, 2025, 65, survivor_outcome="waiting", partner_died_year=2025, marital_status="widowed")
    for answer in ((None, "waiting"), (float("nan"), "started"), (-5.0, "started"), (5.0, None), (5.0,)):
        try:
            out, log, *_ = module_step([row], 2025, 0.02, lambda r: answer)
            print("    answer", answer, "->", out[0]["monthly_survivors"], out[0]["survivor_outcome"], out[0]["family_role"], log)
        except Exception as error:
            print("    answer", answer, "->", type(error).__name__, str(error)[:80])
    for rate in (0.0, 0.2, 2.0, -0.01, None, float("nan")):
        try:
            module_step([row], 2025, rate, by_law)
            print("    increase", rate, "goes through")
        except Exception as error:
            print("    increase", rate, "->", type(error).__name__, str(error)[:80])
    return []


tried("small tables", small)
tried("an increase of zero", nothing_rises)
tried("missing amounts", missing_amounts)
tried("answers and increases that aren't allowed", bad_answers)


# With the table's rules and the widow's benefit as they stand now --------
def together():
    import table_rules as t
    import widow_rules as w
    from populace_dynamics.ss.params import SSAParameters

    law = SSAParameters(
        nawi={y: 2800 * 1.04 ** (y - 1951) for y in range(1951, 2061)},
        wage_base={1951: 1e9}, pia_factors=(0.9, 0.32, 0.15),
        fra_months_by_birth_year=[(1900, 780), (1943, 792), (1960, 804)],
        early_monthly_rates=(5 / 900, 5 / 1200), early_first_bracket_months=36,
        delayed_credit_by_birth_year=[(1900, 0.08)], pe_us_revision="INVENTED",
    )  # fmt: skip
    found, rows, rng, asked = [], homes(1500, 77), random.Random(78), 0
    last = t.as_table(to_frame(rows))
    t.check_table(t.copy_partners(last))
    for year in RATE:
        rows = between(rows, year, rng)
        mine = step(rows, year, RATE[year], by_law)
        theirs = module_step(rows, year, RATE[year], None, raw=lambda r: w.new_widow(r, params=law))
        found += [f"{year}: {x}" for x in differences(mine, theirs)]
        now = t.copy_partners(t.as_table(theirs[3]))
        t.check_table(now)
        t.check_changes(last, now, RATE[year], theirs[4])
        last, asked = now, asked + len(theirs[2])
        rows = [{n: r[n] for n in rows[0]} for r in to_rows(now)]
    print("   ", asked, "asked")
    return found


tried("with the present check_table, check_changes and new_widow", together)


# How long a year takes ----------------------------------------------------
def speed():
    one = to_frame(first_year(2000, 21))
    many = []
    for i in range(50):
        part = one.copy()
        for c in ("person_id", "household_id", "spouse_person_id", "late_spouse_person_id", "care_child_person_id"):
            part[c] += i * 1_000_000
        many.append(part)
    table = pd.concat(many, ignore_index=True)
    from populace_dynamics.engine.loop import PeriodContext
    from populace_dynamics.from_2024.in_payment import pay

    start = time.time()
    changes = {}
    pay(table, PeriodContext(0, 2025, 0, {}), None, increase=lambda y: 0.02, changes=changes,
        new_widow=lambda r: (r["monthly_survivors"], "own_is_larger"))  # fmt: skip
    asked = int(table["survivor_outcome"].notna().sum())
    print(f"    {len(table)} people, {asked} asked, {len(changes[2025])} changes: {time.time() - start:.1f} s")
    return []


tried("a year for 100,000 homes", speed)
print(bad, "of the checks failed")
sys.exit(bool(bad))
