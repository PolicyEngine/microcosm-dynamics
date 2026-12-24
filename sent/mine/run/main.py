"""All comparisons. Usage: main.py PART (each prints its differences)."""

import collections
import json
import math
import sys
import time
from dataclasses import replace
from functools import partial
from types import SimpleNamespace

import numpy as np
import pandas as pd

import homes
import own
import trial
from populace_dynamics.from_2024.runner import LEFT_OUT
from populace_dynamics.from_2024.yearly_tables import YearlyTables

DATA = "data/external/tr2026/tr2026_death_probabilities.json"
Q, F0 = own.published(DATA)
OFFICIAL = {2024: 2.5, 2025: 2.8, 2026: 3.6}
CLOCK = time.perf_counter
KEEP = {}


def official(year, age, sex):
    if (year, age, sex) not in KEEP:
        KEEP[year, age, sex] = own.half_year_chance(
            Q[sex, year], F0[sex, year], min(age, 119))
    return KEEP[year, age, sex]


def many(year, age, sex, times=6):
    """Many more deaths: six times the report's probabilities, at most 0.6."""
    key = (year, age, sex, times)
    if key not in KEEP:
        q = [min(0.6, times * v) for v in Q[sex, year]]
        KEEP[key] = own.half_year_chance(q, 0.5, min(age, 119))
    return KEEP[key]


def many_tables(times=6):
    return YearlyTables.invented(increase=OFFICIAL, death_probability={
        (y, s): [min(0.6, times * v) for v in Q[s, y]]
        for y in trial.YEARS for s in trial.SEXES})


def published_tables():
    return YearlyTables.published(
        SimpleNamespace(wage_base={}, pe_us_revision="none"))


def quick(rates, times):
    return replace(rates, recovery_attained=np.minimum(
        1.0, np.asarray(rates.recovery_attained) * times + 0.1))


def chances():
    """The chances and increases against the report's file."""
    tables, off, cells = published_tables(), 0.0, 0
    for year in trial.YEARS:
        for sex in trial.SEXES:
            for age in range(121):
                off = max(off, abs(tables.death_rate(year, age, sex)
                                   - official(year, age, sex)))
                cells += 1
    rise = {y: tables.increase(y) for y in OFFICIAL}
    print(f"chances: {cells} cells, largest difference {off:.2e}; increases",
          rise, "as announced" if rise == OFFICIAL else "DIFFER")
    return off > 1e-12 or rise != OFFICIAL


def both(first, tables, chance, rates, seed, order=None, tally=None):
    done, said = trial.package(
        homes.table(first, trial.COLUMNS, order), tables=tables,
        death_step=trial.step(tables, rates), di_rates=rates, seed=seed)
    years, log = trial.foretell(first, chance=chance, rise=OFFICIAL,
                                seed=seed, rates=rates, tally=tally)
    return done, years, log, said


def drawn_homes():
    bad, tally = 0, collections.defaultdict(lambda: [0.0, 0.0, 0, 0])
    reasons = collections.Counter()
    for what, n, start, seed, order, fast in (
        ("published chances", 2000, 11, 0, None, False),
        ("published chances, rows in another order", 2000, 12, 7, 5, False),
        ("many deaths and recoveries", 1500, 13, 1, None, True),
        ("many deaths and recoveries, another order", 1500, 14, 2, 9, True),
        ("many deaths and recoveries", 1500, 15, 3, None, True),
    ):
        tables = many_tables() if fast else published_tables()
        rates = quick(trial.RATES, 5) if fast else trial.RATES
        chance = many if fast else official
        done, years, log, _ = both(homes.drawn(n, start), tables, chance,
                                   rates, seed, order, tally)
        cells, changes, wrong = trial.compare(done, years, log)
        lines, off = trial.compare_counts(done, years)
        reasons.update((k[2], v[0]) for k, v in log.items())
        print(f"{what}: {n} homes, people {[len(y) for y in years.values()]},"
              f" {cells} cells, {changes} changes, {lines} counts; "
              f"differences {wrong} and {off}", flush=True)
        bad += wrong + off
    print("reasons met:", dict(sorted(reasons.items(), key=str)))
    print("deaths by sex, age from, once disabled: expected, drawn, z")
    for key, (mean, spread, got, n) in sorted(tally.items()):
        z = (got - mean) / math.sqrt(spread) if spread else 0.0
        print("  ", key, f"{mean:.1f} {got} {z:+.2f} of {n}")
    return bad


def invented_file():
    from populace_dynamics.from_2024.start_invented import invented_start

    first, dropped = invented_start(12000, 77, trial.LAW)
    people = homes.people(first)
    tally = collections.defaultdict(lambda: [0.0, 0.0, 0, 0])
    since = CLOCK()
    done, years, log, _ = both(people, published_tables(), official,
                               trial.RATES, 4, tally=tally)
    cells, changes, wrong = trial.compare(done, years, log)
    lines, off = trial.compare_counts(done, years)
    mean, spread, got, n = (sum(t[k] for t in tally.values())
                            for k in range(4))
    print(f"the project's invented file: 12000 homes, people "
          f"{[len(y) for y in years.values()]}, {cells} cells, {changes} "
          f"changes, {lines} counts; differences {wrong} and {off}; deaths "
          f"expected {mean:.1f}, drawn {got}, "
          f"z {(got - mean) / math.sqrt(spread):+.2f}; "
          f"{CLOCK() - since:.0f} s", flush=True)
    return wrong + off


def fates(done):
    """Who is alive, widowed and entitled in each year."""
    return {
        (year, n): (r["marital_status"], r["di_entitled"], r["retirement"],
                    r["survivors"], r["dependents"], r["disability"])
        for year, t in done.tables.items()
        for n, r in homes.people(t).items()}


def moved(one, other, without):
    a = {k: v for k, v in fates(one).items() if k[1] != without}
    b = {k: v for k, v in fates(other).items() if k[1] != without}
    return len({k[1] for k in a.keys() | b.keys() if a.get(k) != b.get(k)})


def one_more():
    """What one more person does to the others."""
    bad, tables = 0, many_tables()
    rates = quick(trial.RATES, 5)
    crowd = homes.drawn(400, 21)
    plain = {}
    homes_out = {r["household_id"] for r in crowd.values()
                 if r["di_entitled"]}
    for n, r in crowd.items():
        if r["household_id"] not in homes_out:
            plain[n] = r
    luck = homes.random.Random(2)

    def go(people, seed=6, step=None, rates=rates):
        return trial.package(
            homes.table(people, trial.COLUMNS), tables=tables,
            death_step=step or trial.step(tables, rates), di_rates=rates,
            seed=seed)[0]

    def extra(number, **cells):
        return {number: homes.person(luck, cells.pop("age", 58), **{
            "person_id": number, "household_id": 10 ** 6, "weight": 1000.5,
            "marital_status": "divorced", "sex": "female"} | cells)}

    ill = dict(di_entitled=True, disability=900.0, full_benefit=900.0,
               claim_factor=1.0, claim_state="paid",
               worker_type="disabled_worker", weight=60000.0)
    base, mixed = go(plain), go(crowd)
    top = max(crowd) + 1
    middle = sorted(plain)[len(plain) // 2] + 1
    while middle in crowd:
        middle += 1
    above = sum(n > middle for n in plain)
    for what, was, people, number, want in (
        ("nobody disabled, the highest number", base,
         plain | extra(top), top, 0),
        ("nobody disabled, the highest number, married without a link", base,
         plain | extra(top, marital_status="married",
                       no_link_reason="separated"), top, 0),
        ("nobody disabled, number 0", base, plain | extra(0), 0, None),
        ("nobody disabled, a middle number", base,
         plain | extra(middle), middle, None),
        ("nobody else disabled, one disabled of 58 with the highest number",
         base, plain | extra(top, **ill), top, None),
        ("some disabled, the highest number, not disabled", mixed,
         crowd | extra(top, weight=60000.0), top, None),
    ):
        now = go(people)
        n = moved(was, now, number)
        print(f"one more, {what}: {n} of {len(was.tables[2024])} others "
              "have another fate" + ("" if want is None else
                                     f" (wanted {want})"))
        if want is not None:
            bad += n != want
    low = moved(base, go(plain | extra(middle)), middle)
    one = {n for n in plain if n < middle}
    print(f"   of them with a higher number at most {above}; with a middle "
          f"number {low} moved, lower ones", len([
              n for n in one if any(
                  fates(base).get((y, n)) != fates(go_middle).get((y, n))
                  for y in trial.YEARS)]) if (
                      go_middle := go(plain | extra(middle))) else "")
    # The clean case: 300 single women of 58 and one disabled one.
    row = {n: homes.person(luck, 58, person_id=n, household_id=n,
                           sex="female", weight=1.0,
                           marital_status="divorced")
           for n in range(1, 301)}
    alone = go(row)
    more = go(row | {301: homes.person(
        luck, 58, person_id=301, household_id=301, sex="female",
        marital_status="divorced", **(ill | dict(weight=300.0)))})
    print("300 single women of 58:",
          [len(t) for t in alone.tables.values()], "| with a disabled one "
          "numbered 301, who weighs as much as they:",
          [int((t["person_id"] <= 300).sum()) for t in more.tables.values()],
          "|", moved(alone, more, 301), "of the 300 have another fate")
    # Seeds, a repeat, shorter runs and other orders of rows.
    again, other = go(crowd), go(crowd, seed=8)
    print("one seed twice:", moved(mixed, again, None), "differ; two seeds:",
          moved(mixed, other, None), "differ")
    bad += moved(mixed, again, None) != 0 or moved(mixed, other, None) == 0
    for last in (2025, 2026):
        short = trial.package(
            homes.table(crowd, trial.COLUMNS, order=last), tables=tables,
            death_step=trial.step(tables, rates), di_rates=rates, seed=6,
            last=last)[0]
        same = all(short.tables[y].equals(mixed.tables[y])
                   for y in short.tables)
        print(f"to {last}, rows in another order: the same start {same}")
        bad += not same
    return bad


def edges():
    """Everybody dies, one person alone, a weight of zero, separation."""
    from ten import RISE, listed

    bad, luck = 0, homes.random.Random(4)
    crowd = homes.drawn(60, 31)
    for when in trial.YEARS:
        done, _ = trial.package(
            homes.table(crowd, trial.COLUMNS), tables=trial.Figures(RISE),
            death_step=partial(listed, dead={when: list(crowd)}))
        sizes = [len(t) for t in done.tables.values()]
        good = sizes == [len(crowd)] * (when - 2024) + [0] * (2028 - when)
        print("everybody dies in", when, sizes, "" if good else "DIFFERS")
        bad += not good
    sure = YearlyTables.invented(increase=RISE, death_probability={
        (y, s): [1.0] * 120 for y in trial.YEARS for s in trial.SEXES})
    done, _ = trial.package(homes.table(crowd, trial.COLUMNS), tables=sure,
                            death_step=trial.step(sure, trial.RATES))
    print("a chance of one for all:", [len(t) for t in done.tables.values()])

    def one(n, home, age, **cells):
        return {n: homes.person(luck, age, person_id=n, household_id=home,
                                earnings=0.0, reports_disability=False,
                                source_year=2024, weight=1.0, **cells)}

    paid = dict(retirement=1500.0, full_benefit=1500.0, claim_factor=1.0,
                claim_state="paid", worker_type="retired_worker")
    apart = dict(marital_status="married", no_link_reason="separated")
    two = one(1, 1, 76, sex="female", dependents=650.0,
              family_role="adult", **apart) | one(
                  2, 2, 78, sex="male", **apart, **paid)
    print("separated, two homes, no link; he dies in 2025 by his own row")
    done, _ = trial.package(
        homes.table(two, trial.COLUMNS), tables=trial.Figures(RISE),
        death_step=partial(listed, dead={2025: [2]}))
    for year, t in done.tables.items():
        r = homes.people(t)[1]
        print("  ", year, 2 in set(t["person_id"]), r["marital_status"],
              r["survivor_outcome"], round(r["dependents"], 2),
              round(r["survivors"], 2))
    print("a paid worker who earns 90,000 a year")
    busy = one(1, 1, 67, sex="male", marital_status="divorced", **paid)
    busy[1]["earnings"] = 90000.0
    done, _ = trial.package(
        homes.table(busy, trial.COLUMNS), tables=trial.Figures(RISE),
        death_step=partial(listed, dead={}))
    print("  ", [round(float(t["monthly_retirement"].iloc[0]), 2)
                 for t in done.tables.values()],
          [round(float(t["full_benefit"].iloc[0]), 2)
           for t in done.tables.values()])
    print("a widow of 60: from the first chance on, or later")
    pair = one(1, 1, 60, sex="female", marital_status="married",
               spouse_person_id=2) | one(
                   2, 1, 70, sex="male", marital_status="married",
                   spouse_person_id=1, **paid)
    done, _ = trial.package(
        homes.table(pair, trial.COLUMNS), tables=trial.Figures(RISE),
        death_step=partial(listed, dead={2025: [2]}))
    for year, t in done.tables.items():
        r = homes.people(t)[1]
        print("  ", year, r["age"], r["survivor_outcome"],
              round(r["survivors"], 2), "of", r["partner_full_benefit"])
    print("a wife whose husband isn't paid")
    pair[2].update(retirement=0.0, full_benefit=None, claim_factor=None,
                   claim_state="never", worker_type="none")
    pair[1].update(dependents=300.0, family_role="adult")
    done, _ = trial.package(
        homes.table(pair, trial.COLUMNS), tables=trial.Figures(RISE),
        death_step=partial(listed, dead={}))
    print("  ", [round(float(t["monthly_dependents"].max()), 2)
                 for t in done.tables.values()])
    print("a disabled widow of 52, paid as one, who recovers in 2025")
    ill = one(1, 1, 52, sex="female", marital_status="widowed",
              disability=900.0, full_benefit=900.0, claim_factor=1.0,
              claim_state="paid", worker_type="disabled_worker",
              di_entitled=True, survivors=200.0, family_role="adult")
    ill[1]["reports_disability"] = True
    recovery = np.zeros_like(trial.RATES.recovery_attained)
    recovery[0, 52] = 1.0
    done, _ = trial.package(
        homes.table(ill, trial.COLUMNS), tables=trial.Figures(RISE),
        di_rates=replace(trial.RATES, recovery_attained=recovery),
        death_step=partial(listed, dead={}))
    print("  ", [(round(float(t["monthly_disability"].iloc[0]), 2),
                  round(float(t["monthly_survivors"].iloc[0]), 2))
                 for t in done.tables.values()])
    return bad


def printed():
    """The list as printed, and whether each (c) has its lines."""
    first = homes.drawn(150, 41)
    tables = published_tables()
    done, said = trial.package(
        homes.table(first, trial.COLUMNS), tables=tables,
        death_step=trial.step(tables, trial.RATES), links_dropped=3)
    print(said)
    print("the list is in it:", LEFT_OUT in said, "| (c) in the list:",
          LEFT_OUT.count("(c)"), "| lines counted:",
          done.left_out["line"].nunique())
    return LEFT_OUT not in said


if __name__ == "__main__":
    from stops import stops
    from ten import ten

    parts = dict(ten=ten, chances=chances, homes=drawn_homes,
                 file=invented_file, more=one_more, edges=edges, stops=stops,
                 printed=printed)
    since = CLOCK()
    bad = parts[sys.argv[1]]()
    print(f"=== {sys.argv[1]}: {'DIFFERENCES ' + str(bad) if bad else 'good'}"
          f", {CLOCK() - since:.0f} s", flush=True)
    sys.exit(bool(bad))
