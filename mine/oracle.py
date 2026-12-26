"""Whole runs of made-up people against a separate book, kept person by person in plain Python."""
import math, random, sys, time
import numpy as np, pandas as pd
import tests.joined.test_pay_start_2024 as T
from populace_dynamics.joined.pay_start_2024 import *
NAN = float("nan")
def draw(y, age, w2, w4):
    if age >= 65:
        if w2 > 0:
            return w2 * (0.25 if math.isnan(w4) else 0.5 if w4 > 0 else 0.1)
        return 200.0
    if w2 == 0: return 50_000.0
    return 80_000.0 if w4 > 0 and y >= 2028 else 20_000.0
def history(r, last):
    """[(award, recovery or None)], conversion or None: one event a year at most."""
    spells, conversion, on = [], None, False
    for y in range(2016, last + 1):
        if conversion: break
        u = r.random()
        if on and u < .25: spells[-1][1] = y; on = False
        elif on and u < .33: conversion = y
        elif not on and u < .2: spells.append([y, None]); on = True
    return spells, conversion
def on_at(spells, y): return any(a <= y and (e is None or e > y) for a, e in spells)
def same(a, b): return (math.isnan(a) and math.isnan(b)) or abs(a - b) <= 1e-6 * max(1, abs(b))
def one(seed):
    r = random.Random(seed); last = 2033; n = 7
    people, facts = [], []
    for i in range(n):
        pay = {2024: r.choice([0.0, r.uniform(1, 90_000), r.uniform(1, 90_000)])}
        if r.random() < .7: pay[2022] = r.choice([0.0, r.uniform(1, 90_000)])
        people.append((i + 1, 2024 - r.randint(25, 69), pay))
        spells, conv = history(r, last)
        claim = r.randint(2018, 2034) if r.random() < .6 else None
        facts.append((spells, conv, claim, r.random() < .5, r.random() < .25))
    rules = (r.choice([WORK_GOES_ON, NO_PAY_AFTER_THE_AWARD]), r.choice([WORK_GOES_ON, NO_PAY_AFTER_THE_CLAIM]))
    roster, past = T.people_of_2024(*people)
    order = list(range(n)); r.shuffle(order)
    roster = roster.iloc[order]
    model = T.model_for(roster, past)
    roster = with_memory(roster, model)
    book = {i + 1: [p[2024], p[2024], p.get(2022, NAN)] for i, (_, _, p) in enumerate(people)}
    seen = [0, 0, 0]
    for y in range(2025, last + 1):
        roster = T.step(roster, model, y, last)
        cells, uninsured = {}, []
        for i, (spells, conv, claim, hide, free) in enumerate(facts):
            sp = [(a, e if e is not None and e <= y else None) for a, e in spells if a <= y]
            on = on_at(sp, y)
            ends = [e for _, e in sp if e]
            c_unknown = claim is not None and claim <= 2024 and hide
            claimed = claim is not None and claim <= y and not on
            cells[i + 1] = {"di_entitled": on and not (conv and conv <= y), "di_award_year": sp[-1][0] if sp else pd.NA,
                "di_recovery_year": ends[-1] if ends else pd.NA, "di_conversion_year": conv if conv and conv <= y else pd.NA,
                "claimed": claimed, "claim_plan": None if claim is None else "file" if claim <= 2024 else "drawn",
                "claim_year": pd.NA if claim is None or c_unknown else claim}
            # Really claimed by now: at the end of some year from the plan's month on no benefit ran.
            real = claim is not None and any(not on_at(sp, q) for q in range(claim, y + 1))
            # The one exception that the docstring names: nobody knows the claim's year, and the award was before 2025.
            if c_unknown and on and sp[-1][0] <= 2024: real = False
            if free and real: uninsured.append(i + 1)
            stop = rules[0] != WORK_GOES_ON and any(a < y and (e is None or e >= y) for a, e in sp)
            stop |= rules[1] != WORK_GOES_ON and real and claim < y and not free
            earn, w2, w4 = book[i + 1]; age = y - people[i][1]
            if age >= 70: new = [0.0, NAN, NAN]
            else:
                if y % 2 == 0: earn = draw(y, age, w2, w4); w2, w4 = earn, w2
                if stop:
                    earn = 0.0
                    if y % 2 == 0: w2 = 0.0
                new = [earn, w2, w4]
            book[i + 1] = new
            seen[0] += stop; seen[1] += real and on
        for who, values in cells.items():
            for name, cell in values.items(): roster.loc[roster["person_id"] == who, name] = cell
        r1 = pay_after_award(roster, rules[0])
        r2 = pay_after_claim(r1.roster, rules[1], not_insured=uninsured)
        wanted = {}
        if rules[0] != WORK_GOES_ON and y % 2 == 0:
            for i, (spells, *_rest) in enumerate(facts):
                if y - people[i][1] < 70 and any(e == y - 1 and a < e for a, e in spells) and book[i + 1][2] > 0: wanted[i + 1] = book[i + 1][2]
        got = dict(zip(r1.after_recovery["person_id"], r1.after_recovery["last_pay"]))
        assert set(got) == set(wanted) and all(same(got[k], wanted[k]) for k in got), (seed, y, "after_recovery")
        seen[2] += len(got)
        roster = r2.roster
        check_memory(roster)
        for row in roster.itertuples():
            found = (row.earnings, row.gen_earn_w2, row.gen_earn_w4)
            if not all(map(same, found, book[row.person_id])): raise SystemExit(f"DIFFERS seed {seed} year {y} person {row.person_id} born {people[row.person_id-1][1]} {found} {book[row.person_id]} {facts[row.person_id-1]} {rules}")
    return seen
end = time.time() + float(sys.argv[2]); s = int(sys.argv[1]); first = s; total = np.zeros(3, int)
while time.time() < end: total += one(s); s += 1
print("same for seeds", first, "to", s - 1, "| stops, claims beside a benefit, after a recovery:", total.tolist())
