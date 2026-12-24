"""Drawn households through the project's code and through law.py.

Usage: drawn.py HOUSEHOLDS [--here]
"""
import contextlib
import io
import os
import sys
import time

if "--here" in sys.argv:
    import env
from collections import Counter
from random import Random

import bridge
import law
import numpy as np

SEED = int(os.environ.get("SEED", 20261224))
LEVEL = {2022: 1.0816, 2023: 1.04, 2024: 1.0}
RATES = {2024: 0.02, 2025: 0.03, 2026: 0.05}
WOMEN = {a for a in range(18, 67) if a % 5 in (1, 3)}
MEN = {a for a in range(18, 67) if a % 5 in (0, 2)}


def chance(y, age, sex):
    return (y + age + (sex == "male")) % 4 == 0


def amount(luck, low, high):
    return float(luck.choice([low, high, 1200, luck.randint(low, high)]))


def person(luck, home, number, age, code, female=None):
    """Amounts that fit the age more or less; some that don't."""
    ret = dis = surv = dep = 0.0
    if age >= 62 and luck.random() < 0.6 or age < 62 and luck.random() < 0.02:
        ret = amount(luck, 1200, 48000)
    if (18 <= age < 68 and luck.random() < 0.3) or luck.random() < 0.05:
        dis = amount(luck, 1200, 36000)
    if code == 4 and luck.random() < 0.6 or luck.random() < 0.05:
        surv = amount(luck, 600, 30000)
    if luck.random() < (0.35 if code in (1, 2, 3, 6) or age < 19 else 0.08):
        dep = amount(luck, 600, 15000)
    return dict(
        id=number,
        home=home,
        female=luck.random() < 0.5 if female is None else female,
        age=age,
        code=code,
        spouse=None,
        source_year=2024,
        annual=(ret, dis, surv, dep),
        claim_age=luck.randint(62, min(70, age)) if ret and not dis and age >= 62 else None,
        ill=luck.random() < 0.2,
        weight=1.0,
        pay=luck.choice([0.0, 0.0, 100.0, 54321.0]),
        reasons=(luck.choice([0, 1, 3]), luck.choice([0, 0, 2])),
        clone=0,
    )


EDGES = [18, 49, 50, 51, 56, 57, 58, 59, 60, 61, 62, 63, 64, 65, 66, 67, 68, 69, 70, 71]


def grown(luck):
    return luck.choice(EDGES) if luck.random() < 0.6 else luck.randint(18, 99)


def household(luck, home, numbers):
    rows = []
    kind = luck.random()
    if kind < 0.6:
        one = grown(luck)
        other = min(99, max(18, one + luck.choice([-12, -3, -2, 0, 1, 2, 5, 20])))
        codes = luck.choice([(1, 1)] * 8 + [(2, 2), (3, 3), (6, 6), (1, 3), (1, 5), (4, 1), (5, 5), (7, 1), (6, 2)])
        same_sex = luck.random() < 0.1
        rows += [
            person(luck, home, next(numbers), one, codes[0], True),
            person(luck, home, next(numbers), other, codes[1], same_sex),
        ]
        rows[0]["spouse"], rows[1]["spouse"] = rows[1]["id"], rows[0]["id"]
        if luck.random() < 0.1:
            rows.append(person(luck, home, next(numbers), grown(luck), 7))
    else:
        for _ in range(luck.choice([1, 1, 2])):
            code = luck.choice([1, 2, 3, 4, 4, 4, 5, 5, 6, 7, 7])
            rows.append(person(luck, home, next(numbers), grown(luck), code))
    for _ in range(luck.choice([0, 0, 0, 1, 1, 2, 3])):
        age = luck.choice([0, 5, 12, 13, 14, 15, 15, 16, 16, 17, 17, 18])
        rows.append(person(luck, home, next(numbers), age, 7))
    weight, source, clone = round(luck.uniform(0, 3000), 2), luck.choice([2022, 2023, 2024]), luck.choice([0, 0, 1, 2])
    if luck.random() < 0.05:
        weight = 0.0
    for r in rows:
        r.update(weight=weight, source_year=source, clone=clone)
    return rows


def crowd(n, seed=SEED):
    luck = Random(seed)
    numbers = iter(luck.sample(range(10**6, 10**6 + 50 * n), 8 * n))
    rows = []
    for home in luck.sample(range(1, 20 * n), n):
        rows += household(luck, home, numbers)
    return rows


def deaths(rows, seed=SEED):
    """One in twelve a year; in one home in twenty two go in one year."""
    luck, dead = Random(seed + 1), {y: set() for y in bridge.YEARS}
    gone, homes = set(), {}
    for r in rows:
        homes.setdefault(r["home"], []).append(r["id"])
    for y in bridge.YEARS:
        for members in homes.values():
            both = luck.random() < 0.02
            for i in members:
                if i not in gone and (luck.random() < 0.083 or both):
                    dead[y].add(i)
        gone |= dead[y]
    return dead


def project(rows, dead, rates=RATES):
    people, dropped, choices = law.first(rows, LEVEL)
    mine, changes = {2024: people}, {}
    for y in bridge.YEARS:
        people, changes[y] = law.year(
            people, y, dead[y], rates[y - 1], lambda age, sex: age in (WOMEN if sex == "female" else MEN), chance
        )
        mine[y] = people
    return mine, changes, dropped, choices


def left_out(mine):
    """My own counts for the lines marked (c)."""
    out, lost = {}, set()
    for y, people in mine.items():
        if y > 2024:
            for i, p in mine[y - 1].items():
                if i not in people and p["monthly_retirement"] + p["monthly_disability"] > 0:
                    lost.add(p["household_id"])
        for p in people.values():
            own = p["monthly_retirement"] + p["monthly_disability"]
            surv, dep, role, age = p["monthly_survivors"], p["monthly_dependents"], p["family_role"], p["age"]
            of_age = age >= 60 or (age >= 50 and p["reports_disability"])
            said = p["survivor_outcome"]
            for line, holds, dollars in (
                ("amounts from a source year before 2024", p["source_year"] < 2024 and own + surv + dep > 0, own + surv + dep),
                ("divorced, on a living former spouse's record", p["marital_status"] == "divorced" and dep > 0, dep),
                ("children whose home lost a paid worker", role in ("child", "adult_child") and dep > 0 and p["household_id"] in lost, dep),
                ("own amounts under 18", age < 18 and own > 0, own),
                ("survivors' amounts of adult children", role == "adult_child" and surv > 0, surv),
                ("survivors' amounts of adults too young", role == "adult" and surv > 0 and not of_age, surv),
                ("dependents' amounts of adults under 62", role == "adult" and dep > 0 and age < 62, dep),
                ("two worker amounts", p["worker_type"] == "two_worker_amounts", own),
                *((f"survivors, {s}", said == s, surv) for s in ("waiting", "partner_not_paid", "no_full_benefit", "no_link")),
            ):
                if holds:
                    n, w, d = out.get((line, y), (0, 0.0, 0.0))
                    out[line, y] = n + 1, w + p["weight"], d + p["weight"] * dollars
    return out


def quiet(*args, **others):
    with contextlib.redirect_stdout(io.StringIO()):
        return bridge.go(*args, **others)


def compare(rows, dead, order=None, name="", **others):
    table, dropped = bridge.start(rows, LEVEL, order)
    mine, changes, mine_dropped, choices = project(rows, dead)
    done = quiet(table, RATES, dead, WOMEN, MEN, chance, links_dropped=dropped, **others)
    cells, n = bridge.differences(done.tables, mine)
    listed, m = bridge.change_differences(done.changes, changes)
    counts = {(r.line, r.year): (r.people, r.weight, r.dollars_a_month) for r in done.left_out.itertuples() if r.people}
    want = left_out(mine)
    if mine_dropped:
        got = counts.pop(("links dropped at the start", 2024))
        assert got[0] == mine_dropped == 2 * dropped, (got, mine_dropped)
    wrong = [k for k in counts.keys() | want.keys() if not np.allclose(counts.get(k, (0, 0, 0)), want.get(k, (0, 0, 0)), rtol=1e-9)]
    print(f"{name}: {len(rows)} people, {n} cells, {len(cells)} differ; {m} changes, {len(listed)} differ; {len(want)} counts, {len(wrong)} differ")
    for d in cells[:12] + listed[:12] + wrong[:12]:
        print("   ", d)
    return done, mine, changes, table, bool(cells or listed or wrong)


if __name__ == "__main__":
    n = int(sys.argv[1])
    since = time.time()
    rows = crowd(n)
    dead = deaths(rows)
    done, mine, changes, table, bad = compare(rows, dead, name=f"{n} households")
    print("roles", dict(Counter(p["family_role"] for t in mine.values() for p in t.values())))
    print("outcomes 2027", dict(Counter(p["survivor_outcome"] for p in mine[2027].values())))
    print("changes", dict(Counter((k[1], v[0]) for c in changes.values() for k, v in c.items())))
    print("dead", {y: len(d) for y, d in dead.items()}, round(time.time() - since, 1), "s")
    sys.exit(bad)
