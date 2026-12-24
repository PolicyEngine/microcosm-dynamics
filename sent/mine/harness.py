"""Runs homes through the real steps and through own_rules, and compares."""

from collections import Counter
from functools import partial
from fractions import Fraction as F
import contextlib
import io

import numpy as np
import pandas as pd
from homes import CELLS, first_table
from own_rules import step

from populace_dynamics.engine.di_entitlement_rates import (
    MAX_AGE, DIEntitlementRates, DIEntitlementSpec,
)
from populace_dynamics.from_2024.columns import as_table
from populace_dynamics.from_2024.in_payment import pay
from populace_dynamics.from_2024.runner import run
from populace_dynamics.from_2024.widowing import mark_deaths, marriage_step, new_widow
from populace_dynamics.ss.params import SSAParameters

YEARS = (2025, 2026, 2027)
FULL_AGE = {1900: 780, 1938: 782, 1939: 784, 1940: 786, 1941: 788, 1942: 790, 1943: 792,
            1955: 794, 1956: 796, 1957: 798, 1958: 800, 1959: 802, 1960: 804}
CREDIT = {1900: .01, 1917: .03, 1925: .035, 1927: .04, 1929: .045, 1931: .05, 1933: .055,
          1935: .06, 1937: .065, 1939: .07, 1941: .075, 1943: .08}
LAW = SSAParameters(
    nawi={1977: 9779.44, 2022: 63795.13}, wage_base={1951: 1e9}, pia_factors=(.9, .32, .15),
    fra_months_by_birth_year=list(FULL_AGE.items()), early_monthly_rates=(5 / 900, 5 / 1200),
    early_first_bracket_months=36, delayed_credit_by_birth_year=list(CREDIT.items()), pe_us_revision="typed",
)


def rates(women, men):
    shape = (2, MAX_AGE + 1)
    recovery = np.zeros(shape)
    recovery[0, sorted(women)] = recovery[1, sorted(men)] = 1.0
    return DIEntitlementRates(
        spec=DIEntitlementSpec(), incidence=np.ones(shape), recovery_attained=recovery,
        death_attained=np.zeros(shape), population_reference_death=np.full(shape, .01),
        recovery_select=None, death_select=None, recovery_level_factor=1.0, death_level_factor=1.0,
    )


class Tables:
    def __init__(self, percent, chance):
        self.percent, self.death_rate = percent, chance

    def increase(self, year):
        return self.percent[year]


def project(homes, dead, women, men, percent, chance, shuffle=None, last=2027, table=None, quiet=True, **steps):
    """The real run. ``dead`` is {year: numbers}; the sets are ages that recover."""
    table = first_table(homes, as_table) if table is None else table
    if shuffle is not None:
        table = table.sample(frac=1, random_state=shuffle)

    def deaths(frame, context, rng):
        return frame[~frame["person_id"].isin(dead.get(context.year, ()))].reset_index(drop=True)

    use = dict(pay=pay, new_widow=new_widow, mark_deaths=mark_deaths, marriage_step=marriage_step) | steps
    with contextlib.redirect_stdout(io.StringIO()) if quiet else contextlib.nullcontext():
        return run(
            table, tables=Tables({k: float(v) for k, v in percent.items()}, chance), death_step=deaths,
            params=LAW, di_rates=rates(women, men), seed=1, last=last, **use,
        )


def same(mine, theirs):
    gone = theirs is None or theirs is pd.NA or theirs != theirs
    if mine is None or gone:
        return mine is None and gone
    if isinstance(mine, F):
        return abs(float(mine) - theirs) < 1e-6
    return mine == theirs


def compare(homes, done, dead, women, men, percent, chance):
    """Every cell of every row and every change; returns counts and differences."""
    wrong, seen, cells = [], Counter(), 0
    now = homes
    for year in YEARS:
        rise = F(percent[year - 1]) / 100
        gone, following, said = set(dead.get(year, ())), [], {}
        for home in now:
            living, changes = step(
                home, year, rise, gone, lambda sex, age: age in (women if sex == "female" else men),
                lambda y, a, s: chance(y, a, s) == 1,
            )
            following.append(living)
            said |= changes
        now = following
        table = done.tables[year].set_index("person_id", drop=False)
        rows = {number: row for number, row in zip(table.index, table[list(CELLS)].to_dict("records"))}
        mine = {p["id"]: p for home in now for p in home}
        if rows.keys() != mine.keys():
            wrong.append((year, "people", len(rows.keys() ^ mine.keys())))
        for number in rows.keys() & mine.keys():
            for name, key in CELLS.items():
                cells += 1
                if not same(mine[number][key], rows[number][name]):
                    wrong.append((year, number, name, mine[number][key], rows[number][name]))
        listed = {(r.person_id, r.kind): (r.reason, r.before, r.after) for r in done.changes[year].itertuples()}
        for key in listed.keys() | said.keys():
            cells += 3
            a, b = said.get(key), listed.get(key)
            if a is None or b is None or a[0] != b[0] or not same(a[1], b[1]) or not same(a[2], b[2]):
                wrong.append((year, key, "change", a, b))
            else:
                seen[key[1], a[0]] += 1
        for home in now:
            for p in home:
                if p["out"]:
                    seen["outcome", p["out"]] += 1
                seen["role", p["role"]] += 1
    return wrong, seen, cells
