"""Raw rows into the project's table and run, and the comparison with law.py."""
import math
from functools import partial

import law
import numpy as np
import pandas as pd

from populace_dynamics.engine.di_entitlement_rates import (
    MAX_AGE,
    DIEntitlementRates,
    DIEntitlementSpec,
)
from populace_dynamics.frame_start.invented import household_dtype, person_dtype
from populace_dynamics.from_2024 import in_payment, widowing
from populace_dynamics.from_2024.runner import run
from populace_dynamics.from_2024.start_invented import (
    first_table,
    person_table,
    to_2024_level,
)
from populace_dynamics.ss.params import SSAParameters
from populace_dynamics.starting_stock.assembly import assemble_starting_stock

KINDS = law.AMOUNTS
YEARS = (2025, 2026, 2027)
PARAMS = SSAParameters(
    nawi={y: 1000.0 for y in range(1951, 2061)},
    wage_base={1951: 1e9},
    pia_factors=(0.9, 0.32, 0.15),
    fra_months_by_birth_year=[(1850, 780)]
    + [(y, law.fra(y)) for y in range(1938, 1961)],
    early_monthly_rates=(5 / 900, 5 / 1200),
    early_first_bracket_months=36,
    max_delayed_months=60,
    delayed_credit_by_birth_year=[(1850, 0.01)]
    + [(y, law.yearly_credit(y)) for y in range(1917, 1944)],
    pe_us_revision="INVENTED",
)


def raw_tables(rows, order=None):
    """The file's two tables; a code of 80 or 85 stands for 80 and over."""
    homes = {}
    for r in rows:
        homes.setdefault(r["home"], []).append(r)
    people = np.zeros(len(rows), person_dtype())
    unit = {}
    for n, r in enumerate(rows):
        line = 1 + homes[r["home"]].index(r)
        mate = r["spouse"]
        partner = [q for q in homes[r["home"]] if q["id"] == mate]
        unit[r["id"]] = 1 + n if not partner else 1 + min(rows.index(r), rows.index(partner[0]))
        cells = dict(
            person_id=r["id"],
            person_household_id=r["home"],
            person_marital_unit_id=unit[r["id"]],
            source_person_id=f"X{r['id']}",
            source_year=r["source_year"],
            person_support_channel="puf_tax_detail" if r["clone"] else "asec",
            person_support_clone_index=r["clone"],
            age=80 if 80 <= r["age"] < 85 else 85 if r["age"] >= 85 else r["age"],
            is_female=r["female"],
            A_SEX=2 if r["female"] else 1,
            A_MARITL=r["code"],
            A_LINENO=line,
            A_SPOUSE=1 + homes[r["home"]].index(partner[0]) if partner else 0,
            is_separated=r["code"] == 6,
            employment_income_before_lsr=r["pay"] + 50.0,
            self_employment_income_before_lsr=-50.0,
            RESNSS1=r["reasons"][0],
            RESNSS2=r["reasons"][1],
            is_disabled=r["ill"],
        )
        for kind, amount in zip(KINDS, r["annual"], strict=True):
            cells[f"social_security_{kind}"] = amount
        for name, cell in cells.items():
            people[name][n] = cell
    if order is not None:
        people = people[order]
    homes_table = np.zeros(len(homes), household_dtype())
    homes_table["household_id"] = list(homes)
    homes_table["household_weight"] = [h[0]["weight"] for h in homes.values()]
    return {"person": people, "household": homes_table}


def start(rows, level, order=None, seed=0):
    """The project's first table; the wanted ages and claim ages go in."""
    persons = person_table(raw_tables(rows, order))
    by = {r["id"]: r for r in rows}
    # The stock draws these; one possible answer each makes it no draw.
    persons = to_2024_level(persons, level)
    stocks = []
    want = lambda r: (r["age"] if r["age"] >= 80 else None, r["claim_age"], r["female"])
    groups = {}
    for i in persons.index:
        groups.setdefault(want(by[persons.loc[i, "person_id"]]), []).append(i)
    for (age, claim, _), where in groups.items():
        stocks.append(
            assemble_starting_stock(
                persons.loc[where],
                payment_year=2024,
                cola_rates=dict.fromkeys(range(1900, 2024), 0.0),
                params=PARAMS,
                award_shares=lambda sex, year, claim=claim: {
                    a: int(a == claim) for a in range(62, 71)
                },
                age_shares=lambda code, sex, age=age: {age: 1},
                seed=seed,
            ).persons
        )
    stock = pd.concat(stocks).loc[persons.index]

    class Stock:
        persons = stock

    return first_table(persons, Stock, PARAMS.fra_months)


def rates_of(women, men):
    shape = (2, MAX_AGE + 1)
    recovery = np.zeros(shape)
    recovery[0, sorted(women)] = 1.0
    recovery[1, sorted(men)] = 1.0
    return DIEntitlementRates(
        spec=DIEntitlementSpec(),
        incidence=np.ones(shape),
        recovery_attained=recovery,
        death_attained=np.zeros(shape),
        population_reference_death=np.full(shape, 0.01),
        recovery_select=None,
        death_select=None,
        recovery_level_factor=1.0,
        death_level_factor=1.0,
    )


class Tables:
    def __init__(self, rates, chance):
        self.rates, self.chance, self.asked = rates, chance, []

    def increase(self, year):
        self.asked.append(year)
        return 100 * self.rates[year]

    def death_rate(self, year, age, sex):
        assert type(age) is int or isinstance(age, np.integer), type(age)
        return float(self.chance(year, age, sex))


def die(frame, context, rng, *, dead):
    return frame[~frame["person_id"].isin(dead[context.year])].reset_index(drop=True)


def go(table, rates, dead, women, men, chance, **others):
    usual = dict(
        tables=Tables(rates, chance),
        death_step=partial(die, dead=dead),
        mark_deaths=widowing.mark_deaths,
        marriage_step=widowing.marriage_step,
        pay=in_payment.pay,
        new_widow=widowing.new_widow,
        params=PARAMS,
        di_rates=rates_of(women, men),
        seed=0,
    )
    return run(table, **(usual | others))


def same(got, want, within=1e-6):
    missing = got is None or got is pd.NA or got is pd.NaT or (isinstance(got, float) and math.isnan(got))
    if missing or want is None:
        return missing and want is None
    if isinstance(want, (str, bool)):
        return got == want
    return abs(got - want) <= within


def events(p, y):
    """What the disability columns should say besides the three years."""
    event = "none"
    if y == 2024:
        event = "opening"
    elif p["di_conversion_year"] == y:
        event = "conversion"
    elif p["di_recovery_year"] == y:
        event = "recovery"
    elif p["di_entitled"]:
        event = "continuing"
    return dict(di_event=event, di_converted=event == "conversion", di_award_year=None, di_award_age=None)


def differences(done_tables, mine):
    """Every cell of every year; returns a list and how many were compared."""
    out, n = [], 0
    for y, people in mine.items():
        table = done_tables[y].set_index("person_id")
        if not table.index.is_unique or set(table.index) != set(people):
            out.append((y, "people", len(table), len(people)))
            continue
        rows = table.to_dict("index")
        for i, p in people.items():
            want = p | events(p, y)
            assert set(want) - {"person_id"} == set(table.columns), set(want) ^ set(table.columns)
            for c, w in want.items():
                if c == "person_id":
                    continue
                n += 1
                if not same(rows[i][c], w):
                    out.append((y, i, c, "got", rows[i][c], "mine", w))
    return out, n


def change_differences(changes, mine):
    out, n = [], 0
    for y, want in mine.items():
        got = {(r.person_id, r.kind): (r.reason, r.before, r.after) for r in changes[y].itertuples()}
        if len(got) != len(changes[y]):
            out.append((y, "a repeated change"))
        for key in got.keys() | want.keys():
            n += 1
            a, b = got.get(key), want.get(key)
            if a is None or b is None or a[0] != b[0] or abs(a[1] - b[1]) > 1e-6 or abs(a[2] - b[2]) > 1e-6:
                out.append((y, key, "got", a, "mine", b))
    return out, n
