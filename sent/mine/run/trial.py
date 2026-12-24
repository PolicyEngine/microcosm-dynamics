"""Runs the package and the second program, and compares every cell."""

import collections
import contextlib
import io
import math
import warnings
from functools import partial

import numpy as np

import homes
import own

from populace_dynamics.engine.di_entitlement_rates import (
    load_di_entitlement_rates,
)
from populace_dynamics.from_2024.columns import COLUMNS
from populace_dynamics.from_2024.deaths import death_step
from populace_dynamics.from_2024.in_payment import pay
from populace_dynamics.from_2024.runner import run
from populace_dynamics.from_2024.widowing import (
    mark_deaths,
    marriage_step,
    new_widow,
)
from populace_dynamics.ss.params import SSAParameters

YEARS = (2025, 2026, 2027)
SEXES = ("female", "male")
RATES = load_di_entitlement_rates()


def law():
    """Full retirement ages and credits as the law has them."""
    ages, last = [], None
    for born in range(1890, 2030):
        months = own.fra_months(born)
        if months != last:
            ages.append((born, months))
            last = months
    return SSAParameters(
        nawi={y: 3000.0 * 1.04 ** (y - 1951) for y in range(1951, 2061)},
        wage_base={1951: 1e9}, pia_factors=(0.9, 0.32, 0.15),
        fra_months_by_birth_year=ages,
        early_monthly_rates=(5 / 900, 5 / 1200),
        early_first_bracket_months=36,
        delayed_credit_by_birth_year=[(1890, 0.03), (1943, 0.08)],
        pe_us_revision="made up",
    )


LAW = law()


class Figures:
    """Increases in percent and chances by a function, for listed deaths."""

    def __init__(self, percent, chance=lambda y, a, s: 0.0):
        self.percent, self.chance = percent, chance

    def increase(self, year):
        return self.percent[year]

    def death_rate(self, year, age, sex):
        return self.chance(year, age, sex)


def package(first, quiet=True, **figures):
    """The package's run, with its real steps unless others are given."""
    usual = dict(mark_deaths=mark_deaths, marriage_step=marriage_step,
                 pay=pay, new_widow=new_widow, params=LAW, di_rates=RATES,
                 seed=0)
    given = usual | figures
    said = io.StringIO()
    with contextlib.redirect_stdout(said), warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        done = run(first, **given)
    return done, said.getvalue()


def disabled_ratio(rates):
    """How many times everybody's chance a disabled worker's is, by age."""
    ratio = {}
    for s, sex in enumerate(SEXES):
        base = [float(v) for v in rates.population_reference_death[s]]
        study = [float(v) for v in rates.death_attained[s]]
        for age in range(121):
            a = min(age, 98)
            then = base[a:a + 2] if a else None
            chance = (1 - (1 - then[0]) * (1 - then[1] / 2)
                      / (1 - then[0] / 2)) if then else own.half_year_chance(
                          base[:119] + [base[119]], 0.5, 0)
            ratio[sex, age] = study[a] / chance
    return ratio


def death_chances(people, chance, ratio):
    """Each person's chance of dying in the coming year, by number."""
    groups = collections.defaultdict(list)
    for r in people.values():
        groups[r["sex"], r["age"]].append(r)
    found = {}
    for (sex, age), group in groups.items():
        q = chance(age, sex)
        was = [r for r in group if r["di_entitled"]
               or r["di_conversion_year"] is not None]
        rest = [r for r in group if not (
            r["di_entitled"] or r["di_conversion_year"] is not None)]
        theirs = min(1.0, q * ratio[sex, age]) if was else 0.0
        factor = 1.0
        left = q * math.fsum(r["weight"] for r in rest)
        if was and left > 0:
            table = q * math.fsum(r["weight"] for r in group)
            theirs_all = theirs * math.fsum(r["weight"] for r in was)
            factor = max(table - theirs_all, 0.0) / left
        for r in was:
            found[r["person_id"]] = theirs
        for r in rest:
            found[r["person_id"]] = min(1.0, q * factor)
    return found


def foretell(first, *, chance, rise, seed, rates, tally=None, gap=2,
             dead=None):
    """The years 2024 to 2027 by the second program."""
    ranks = {n: k for k, n in enumerate(sorted(first))}
    ratio = disabled_ratio(rates)
    recovery = rates.recovery_attained
    years, log = {2024: homes.open_2024(first)}, {}
    for period, year in enumerate(YEARS, start=1):
        before = years[year - 1]
        q = death_chances(before, partial(chance, year), ratio)
        goes = {n: own.uniform(seed, period, 0, ranks[n]) < q[n]
                for n in before} if dead is None else {
                    n: n in dead.get(year, ()) for n in before}
        if tally is not None:
            for n, r in before.items():
                was = r["di_entitled"] or r["di_conversion_year"] is not None
                key = (r["sex"], min(r["age"] // 20 * 20, 80), was)
                for k, v in enumerate((q[n], q[n] * (1 - q[n]), goes[n], 1)):
                    tally[key][k] += v

        def recovers(r, period=period, year=year):
            p = float(recovery[SEXES.index(r["sex"]),
                               year - 1 - r["birth_year"]])
            return p > 0 and own.uniform(
                seed, period, 4, 0xD1E1, ranks[r["person_id"]]) < p

        def partner_dies(r, period=period, year=year):
            woman = r["sex"] == "female"
            age = r["age"] - 1 + (gap if woman else -gap)
            p = chance(year, min(max(age, 18), 119),
                       "male" if woman else "female")
            return own.uniform(seed, period, 2, ranks[r["person_id"]]) < p

        years[year] = own.a_year(
            before, year, dies=lambda r, goes=goes: goes[r["person_id"]],
            recovers=recovers, partner_dies=partner_dies,
            rate=rise[year - 1] / 100, log=log)
    return years, log


def alike(one, other):
    if one is None or other is None:
        return one is None and other is None
    if isinstance(one, float) or isinstance(other, float):
        return abs(one - other) <= 1e-6
    return one == other


def compare(done, years, log, shown=6):
    """(cells compared, changes compared, differences)."""
    cells, wrong = 0, []
    for year, mine in years.items():
        theirs = homes.people(done.tables[year])
        for n in mine.keys() ^ theirs.keys():
            wrong.append((year, n, "there in one only"))
        for n in mine.keys() & theirs.keys():
            for name, value in theirs[n].items():
                cells += 1
                if not alike(mine[n][name], value):
                    wrong.append((year, n, name, mine[n][name], value))
    listed = {}
    for year, rows in done.changes.items():
        for r in rows.to_dict("records"):
            key = (r["person_id"], r["year"], r["kind"])
            if key in listed or r["year"] != year:
                wrong.append(("listed twice or in another year", key))
            listed[key] = (r["reason"], r["before"], r["after"])
    for key in log.keys() | listed.keys():
        a, b = log.get(key), listed.get(key)
        if a is None or b is None or a[0] != b[0] or not (
            alike(a[1], b[1]) and alike(a[2], b[2])
        ):
            wrong.append(("change", key, a, b))
    for w in wrong[:shown]:
        print("   DIFFERS", w)
    return cells, len(log), len(wrong)


def counts(years):
    """The lines with (c), counted again: {(line, year): (n, weight, $)}."""
    found, bereft = {}, set()
    for year, people in years.items():
        if year > 2024:
            before = years[year - 1]
            bereft |= {r["household_id"] for n, r in before.items()
                       if n not in people
                       and r["retirement"] + r["disability"] > 0}
        for r in people.values():
            mine = r["retirement"] + r["disability"]
            every = mine + r["survivors"] + r["dependents"]
            role, age = r["family_role"], r["age"]
            lines = []
            if r["source_year"] < 2024 and every > 0:
                lines.append(("amounts from a source year before 2024", every))
            if r["survivor_outcome"] in ("waiting", *own.FINAL[1:]):
                lines.append(("survivors, " + r["survivor_outcome"],
                              r["survivors"]))
            if r["marital_status"] == "divorced" and r["dependents"] > 0:
                lines.append(("divorced, on a living former spouse's record",
                              r["dependents"]))
            if (role in ("child", "adult_child") and r["dependents"] > 0
                    and r["household_id"] in bereft):
                lines.append(("children whose home lost a paid worker",
                              r["dependents"]))
            if age < 18 and mine > 0:
                lines.append(("own amounts under 18", mine))
            if role == "adult_child" and r["survivors"] > 0:
                lines.append(("survivors' amounts of adult children",
                              r["survivors"]))
            if role == "adult" and r["survivors"] > 0 and (
                age < 50 or (age < 60 and not r["reports_disability"])
            ):
                lines.append(("survivors' amounts of adults too young",
                              r["survivors"]))
            if role == "adult" and r["dependents"] > 0 and age < 62:
                lines.append(("dependents' amounts of adults under 62",
                              r["dependents"]))
            if r["worker_type"] == "two_worker_amounts":
                lines.append(("two worker amounts", mine))
            for line, dollars in lines:
                n, w, d = found.get((line, year), (0, 0.0, 0.0))
                found[line, year] = (n + 1, w + r["weight"],
                                     d + r["weight"] * dollars)
    return found


def compare_counts(done, years):
    mine, wrong = counts(years), 0
    for r in done.left_out.to_dict("records"):
        if r["line"].startswith("links"):
            continue
        n, w, d = mine.pop((r["line"], r["year"]), (0, 0.0, 0.0))
        if n != r["people"] or not math.isclose(
            w, r["weight"], rel_tol=1e-9, abs_tol=1e-6
        ) or not math.isclose(d, r["dollars_a_month"], rel_tol=1e-9,
                              abs_tol=1e-6):
            wrong += 1
            print("   COUNT DIFFERS", r, (n, w, d))
    if mine:
        print("   COUNTS NOT PRINTED", mine)
    return len(done.left_out), wrong + len(mine)


def step(tables, rates, **logs):
    return partial(death_step, tables=tables, rates=rates, **logs)
