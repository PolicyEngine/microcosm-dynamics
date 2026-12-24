"""The checker's own tests, from the brief and the law. Everything is INVENTED.

Quarters of coverage are counted here by hand: 42 U.S.C. 413(d) and 423(c)(1),
20 CFR 404.110 and 404.130.
"""

import math
import os
from dataclasses import replace
from datetime import date, timedelta
from fractions import Fraction
from functools import partial

import numpy as np
import pandas as pd
import pytest

from populace_dynamics.engine.di_entitlement import (
    di_stock_flow,
    prepare_opening_di_state,
)
from populace_dynamics.engine.di_entitlement_rates import (
    DIEntitlementRates,
    DIEntitlementSpec,
)
from populace_dynamics.engine.loop import (
    MaritalStepResult,
    PeriodContext,
    PeriodModules,
    ProjectionEngine,
)
from populace_dynamics.engine.rng import (
    ProjectionModule,
    ProjectionRNGRegistry,
)
from populace_dynamics.insured_awards import (
    AwardRecord,
    AwardTable,
    Base,
    InsuredAwardError,
    InsuredShares,
    Kind,
    Status,
    Unit,
    apply_insured_di_entitlement,
    award_counts,
    insured_for_disability,
    rates_per_insured,
)
from populace_dynamics.track_b.insured_status import (
    CoverageYear,
    DisabilityPeriod,
    EarningsProvenance,
    Person,
)

SEEN = EarningsProvenance.OBSERVED
UNKNOWN = EarningsProvenance.UNKNOWN
FILLED = EarningsProvenance.CONVENTION_FILLED
MANY = int(os.environ.get("MANY", "40"))
DEC, JAN = date(2021, 12, 1), date(2022, 1, 1)
AMOUNT = {
    2012: 1130, 2013: 1160, 2014: 1200, 2015: 1220, 2016: 1260, 2017: 1300,
    2018: 1320, 2019: 1360, 2020: 1410, 2021: 1470,
}  # fmt: skip


def rates_for(spec=None, recovery=0.0):
    shape = (2, 121)
    return DIEntitlementRates(
        spec=spec or DIEntitlementSpec(),
        incidence=np.zeros(shape),
        recovery_attained=np.full(shape, recovery),
        death_attained=np.zeros(shape),
        population_reference_death=np.full(shape, 0.01),
        recovery_select=None,
        death_select=None,
        recovery_level_factor=1.0,
        death_level_factor=1.0,
    )


def flat(women, men):
    return {("female", 18, 69): women, ("male", 18, 69): men}


def who(birth, periods=(), known=SEEN, **facts):
    return Person(
        birth,
        prior_disability_periods=periods,
        prior_disability_periods_provenance=known,
        sspa211_applies=False,
        sspa211_provenance=SEEN,
        **facts,
    )


def row(year, pay):
    if pay is None:
        return CoverageYear(UNKNOWN)
    if year < 1978:
        return CoverageYear(SEEN, quarterly_wages=(Fraction(0),) * 4)
    return CoverageYear(SEEN, wages=Fraction(pay))


def career(birth, pay, months=(DEC,), **facts):
    last = max(m.year for m in months)
    years = {y: row(y, pay.get(y, 0)) for y in range(birth.year, last + 1)}
    return AwardRecord(who(birth, **facts), years, months)


def status(record, year=2022):
    return insured_for_disability("p", record, year)


def code_of(call, *args, **more):
    with pytest.raises(InsuredAwardError) as caught:
        call(*args, **more)
    return caught.value.code


# 1, a worked case: the rates by hand
def test_worked_rates():
    share = InsuredShares(flat(80, 80), Unit.PERCENT, "x")
    table = AwardTable(
        flat(4, 8), Unit.PER_1000, Kind.CHANCE, Base.NOT_ON_ROLLS, "x"
    )
    got = rates_per_insured(rates_for(), table, share).incidence
    assert got[0, 40] == pytest.approx(0.004 / 0.8)
    assert got[1, 40] == pytest.approx(0.008 / 0.8)
    # 500 per 1,000 person-years over 0.5 insured is 1 a year: 1 - 1/e.
    half = InsuredShares(flat(50, 50), Unit.PERCENT, "x")
    yearly = replace(table, cells=flat(500, 500), kind=Kind.YEARLY_RATE)
    got = rates_per_insured(rates_for(), yearly, half).incidence
    assert got[1, 69] == pytest.approx(1 - 1 / math.e)
    assert got[1, 17] == got[1, 70] == 0


# 2, a worked case: 36 quarters before a prior period, 12 without it
def test_worked_prior_period():
    birth, pay = date(1975, 2, 2), dict.fromkeys(range(2000, 2015), 10_000)
    period = (DisabilityPeriod(date(2015, 1, 1), date(2020, 12, 31)),)
    # The 40 quarters: four in 2021, none in 2015-2020, then 2006-2014.
    assert status(career(birth, pay, periods=period)).status is Status.INSURED
    assert status(career(birth, pay)).status is Status.NOT_INSURED
    unknown = status(career(birth, pay, known=UNKNOWN))
    assert unknown.status is Status.UNSETTLED and unknown.month == DEC


# 3, an ordinary case that the brief doesn't name: a person of 26
def test_under_31_half_of_the_quarters_since_21():
    # 21 on 14 June 2016: quarters III 2016 to IV 2021 are 22, so 11 needed.
    birth = date(1995, 6, 15)
    eleven = {2021: 4 * 1470, 2020: 4 * 1410, 2019: 3 * 1360}
    assert status(career(birth, eleven)).status is Status.INSURED
    ten = {**eleven, 2019: 3 * 1360 - 1}
    assert status(career(birth, ten)).status is Status.NOT_INSURED


# 4, two boundaries: the quarter of the 31st birthday, and pay on the line
def test_19_quarters_are_enough_until_the_quarter_of_31():
    # Born 2 February 1991: 21 in quarter I 2012, 31 in quarter I 2022.
    # To December: 39 quarters, made even 38, so 19. In January: 20 of 40.
    birth = date(1991, 2, 2)
    pay = {**{y: 4 * AMOUNT[y] for y in range(2017, 2021)}, 2021: 3 * 1470}
    assert status(career(birth, pay)).status is Status.INSURED
    both = status(career(birth, pay, (JAN, DEC)))
    assert (both.status, both.month) == (Status.NOT_INSURED, JAN)
    # A birth on 1 April has its 31 a day earlier, in quarter I as well.
    april = status(career(date(1991, 4, 1), pay, (DEC, JAN)))
    assert (april.status, april.month) == (Status.NOT_INSURED, JAN)
    later = status(career(date(1991, 4, 2), pay, (DEC, JAN)))
    assert later.status is Status.INSURED


@pytest.mark.parametrize(
    ("pay_2020", "expected"),
    [(2820, Status.INSURED), (2819, Status.NOT_INSURED)],
)
def test_pay_exactly_on_the_line(pay_2020, expected):
    # Born 1 March 1999: fewer than 12 quarters since 21, so 6 of the last 12.
    pay = {2020: pay_2020, 2021: 5880}
    assert status(career(date(1999, 3, 1), pay)).status is expected


# 5, inputs to refuse, and their neighbours that pass
def test_refusals_on_both_sides_of_the_line():
    def lifted(chance, share):
        return rates_per_insured(
            rates_for(),
            AwardTable(
                flat(chance, chance),
                Unit.PERCENT,
                Kind.CHANCE,
                Base.NOT_ON_ROLLS,
                "x",
            ),
            InsuredShares(flat(share, share), Unit.PERCENT, "x"),
        )

    assert lifted(30, 30).incidence.max() == 1.0
    assert code_of(lifted, 30.001, 30) == "CHANCE_ABOVE_ONE"
    yearly = AwardTable(
        flat(1, 1),
        Unit.PER_PERSON,
        Kind.YEARLY_RATE,
        Base.INSURED_NOT_ON_ROLLS,
        "x",
    )
    got = rates_per_insured(rates_for(), yearly).incidence[0, 18]
    assert got == pytest.approx(1 - math.exp(-1))
    more = replace(yearly, cells=flat(1, 1.001))
    assert code_of(rates_per_insured, rates_for(), more) == "RATE_ABOVE_ONE"
    good = career(date(1985, 2, 2), {}, (date(2022, 12, 1),))
    assert status(good).status is Status.NOT_INSURED
    late = career(date(1985, 2, 2), {}, (date(2023, 1, 1),))
    assert code_of(status, late) == "BAD_RECORD"


# 6, a property: drawn tables against arithmetic one cell at a time
def test_drawn_tables_against_scalar_arithmetic():
    rng = np.random.default_rng(5)

    def cells(low, high, scale):
        out = {}
        for sex in ("female", "male"):
            cuts = np.sort(rng.choice(np.arange(19, 70), 4, replace=False))
            edges = [int(rng.integers(0, 19)), *map(int, cuts), 70]
            for a, b in zip(edges[:-1], edges[1:], strict=True):
                out[sex, a, b - 1] = float(rng.uniform(low, high)) * scale
        return out

    def at(table, sex, age):
        found = [
            v
            for (s, a, b), v in table.cells.items()
            if s == sex and a <= age <= b
        ]
        assert len(found) == 1
        return found[0] / table.unit.value

    for _ in range(300):
        unit, share_unit = rng.choice(list(Unit), 2)
        kind = rng.choice(list(Kind))
        base = rng.choice(list(Base))
        first = int(rng.integers(18, 65))
        table = AwardTable(
            cells(0, 0.3, unit.value), unit, kind, base, "drawn"
        )
        share = (
            InsuredShares(
                cells(0.35, 1, share_unit.value), share_unit, "drawn"
            )
            if base is Base.NOT_ON_ROLLS
            else None
        )
        spec = DIEntitlementSpec(min_award_age=first)
        got = rates_per_insured(rates_for(spec), table, share)
        assert got.spec.incidence_basis == "per_insured"
        for s, sex in enumerate(("female", "male")):
            for age in (0, first - 1, first, 44, 64, 69, 70, 120):
                expected = 0.0
                if first <= age <= 69:
                    expected = at(table, sex, age)
                    if share is not None:
                        expected /= at(share, sex, age)
                    if kind is Kind.YEARLY_RATE:
                        expected = 1 - math.exp(-expected)
                assert got.incidence[s, age] == pytest.approx(expected)


# 7, a property: the status against a count that knows the rule under 31
def attains(birth, age):
    try:
        day = birth.replace(year=birth.year + age)
    except ValueError:
        day = date(birth.year + age, 3, 1)
    return day - timedelta(days=1)


def quarter(day):
    return day.year * 4 + (day.month - 1) // 3


def enough(birth, quarters, month, off=()):
    """Fully insured and the recent-work rule, for one count of quarters."""
    counted = [
        y
        for y in range(attains(birth, 21).year + 1, month.year)
        if y not in off
    ]
    if sum(quarters.values()) < min(40, max(6, len(counted))):
        return False

    def held(window):
        years = [q // 4 for q in window]
        return sum(min(quarters.get(y, 0), years.count(y)) for y in {*years})

    last, since = quarter(month), quarter(attains(birth, 21))
    window = [q for q in range(last, last - 400, -1) if q // 4 not in off]
    if held(window[:40]) >= 20:
        return True
    if last >= quarter(attains(birth, 31)):
        return False
    young = [q for q in window if q > since]
    if len(young) < 12:
        return held(window[:12]) >= 6
    # An odd number is made even; no quarter leaves the period.
    return held(young) >= len(young) // 2


def test_drawn_careers_against_a_count_by_hand():
    rng = np.random.default_rng(31)
    seen = {}
    for _ in range(MANY):
        birth = date(int(rng.integers(1960, 2003)), 1, 1) + timedelta(
            days=int(rng.integers(0, 365))
        )
        off, periods = (), ()
        if birth.year < 1985 and rng.random() < 0.4:
            a = int(rng.integers(2013, 2019))
            b = int(rng.integers(a, 2020))
            off = tuple(range(a, b + 1))
            periods = (DisabilityPeriod(date(a, 1, 1), date(b, 12, 31)),)
        work = rng.random() ** 0.5
        pay, low, high = {}, {}, {}
        for year in range(max(birth.year + 16, 2000), 2022):
            if year in off:
                continue
            if off and year < off[0]:
                # A period needs insured status at its start: four a year.
                pay[year], low[year], high[year] = 10_000, 4, 4
                continue
            if not off and rng.random() < 0.04:
                pay[year], low[year], high[year] = None, 0, 4
                continue
            number = int(rng.integers(1, 5)) if rng.random() < work else 0
            amount = AMOUNT.get(year, 1_120)
            pay[year] = number * amount if year >= 2012 else number and 5_000
            low[year] = high[year] = (
                number if year >= 2012 else 4 * bool(number)
            )
        month = (DEC, date(2021, 7, 1))[int(rng.integers(2))]
        expected = (
            Status.INSURED
            if enough(birth, low, month, off)
            else (
                Status.UNSETTLED
                if enough(birth, high, month, off)
                else Status.NOT_INSURED
            )
        )
        answer = status(career(birth, pay, (month,), periods=periods))
        assert answer.status is expected, (birth, pay, month, periods, answer)
        young = quarter(month) < quarter(attains(birth, 31))
        group = "under 31" if young else "31 or older"
        key = answer.status.value, "prior period" if off else group
        seen[key] = seen.get(key, 0) + 1
    print("statuses:", seen)


# 8, a property: the step against one person at a time
def draw(period, ordinal):
    return (
        ProjectionRNGRegistry(3, 5)
        .tagged_child_generator(
            period, ProjectionModule.DISABILITY, 0xD1E1, ordinal
        )
        .random()
    )


def qc_record(kind, birth, year):
    if kind == "none":
        return None
    row = {
        "yes": CoverageYear(SEEN, qc_count=4),
        "no": CoverageYear(SEEN, qc_count=0),
        "open": CoverageYear(UNKNOWN),
    }[kind]
    zero = CoverageYear(SEEN, quarterly_wages=(Fraction(0),) * 4)
    years = {y: row if y >= 1978 else zero for y in range(birth.year, year)}
    return AwardRecord(
        who(birth, known=UNKNOWN), years, (date(year - 1, 12, 1),)
    )


def fra_months(birth_year):
    return 792 if birth_year < 1956 else 798 if birth_year < 1958 else 804


def test_the_step_against_one_person_at_a_time():
    rng = np.random.default_rng(8)
    first, n = 25, MANY
    spec = DIEntitlementSpec(min_award_age=first)
    cells = {
        (sex, a, a): float(rng.uniform(0.1, 0.6))
        for sex in ("female", "male")
        for a in range(18, 70)
    }
    table = AwardTable(
        cells, Unit.PER_PERSON, Kind.CHANCE, Base.INSURED_NOT_ON_ROLLS, "x"
    )
    rates = rates_per_insured(rates_for(spec, 0.3), table)
    year = 2022
    ids = rng.permutation(np.arange(1000, 1000 + n))
    births = [
        date(int(y), int(m), 9)
        for y, m in zip(
            rng.integers(1953, 2006, n), rng.integers(1, 13, n), strict=True
        )
    ]
    fra_year = [
        b.year + (b.month - 1 + fra_months(b.year)) // 12 for b in births
    ]
    on = [f >= year and rng.random() < 0.25 for f in fra_year]
    done = [f if f < year and rng.random() < 0.5 else pd.NA for f in fra_year]
    frame = prepare_opening_di_state(
        pd.DataFrame(
            {
                "person_id": ids,
                "sex": rng.choice(["female", "male"], n),
                "birth_year": [b.year for b in births],
                "birth_month": [b.month for b in births],
                "w": rng.uniform(0, 3, n),
                "di_entitled": on,
                "di_conversion_year": pd.array(done, dtype="Int64"),
                "year": 2021,
            },
            index=rng.permutation(n) // 2,
        ),
        rates=rates,
        fra_schedule=fra_months,
    ).assign(year=year)
    kinds = dict(
        zip(
            ids,
            rng.choice(["yes", "yes", "no", "open", "none"], n),
            strict=True,
        )
    )
    birth_of = dict(zip(ids, births, strict=True))
    order = {key: rank for rank, key in enumerate(sorted(ids))}
    where = PeriodContext(2, year, 3, {}, ProjectionRNGRegistry(3, 5), order)
    log = {}
    out = apply_insured_di_entitlement(
        frame,
        where,
        np.random.default_rng(0),
        rates=rates,
        fra_schedule=fra_months,
        record_of=lambda key, y: qc_record(kinds[key], birth_of[key], y),
        weight_column="w",
        status_log=log,
    )
    assert out.index.tolist() == frame.index.tolist()
    assert out["person_id"].tolist() == frame["person_id"].tolist()
    expected_log, name = [], {
        "yes": "insured", "no": "not_insured", "open": "unsettled",
        "none": "unsettled",
    }  # fmt: skip
    for i, key in enumerate(ids):
        u, age = draw(2, order[key]), year - 1 - births[i].year
        got = out.iloc[i]
        if on[i]:
            event = (
                "conversion"
                if fra_year[i] == year
                else "recovery" if u < 0.3 else "continuing"
            )
        else:
            event = "none"
            asked = done[i] is pd.NA and age >= first and year < fra_year[i]
            if asked:
                chance = cells[got["sex"], age, age]
                if kinds[key] == "yes" and u < chance:
                    event = "award"
                expected_log.append(
                    (
                        key,
                        got["sex"],
                        age,
                        name[kinds[key]],
                        event == "award",
                        chance,
                        got["w"],
                    )
                )
        assert got["di_event"] == event
        assert got["di_entitled"] == (event in ("continuing", "award"))
        if event == "award":
            assert got["di_award_year"] == year
            assert got["di_award_age"] == year - births[i].year
        else:
            assert got["di_award_year"] is pd.NA
    logged = log[year]
    assert expected_log == list(
        logged[
            [
                "person_id",
                "sex",
                "start_age",
                "status",
                "awarded",
                "chance",
                "weight",
            ]
        ].itertuples(index=False, name=None)
    )
    counts = award_counts(log)
    assert counts["people"].sum() == len(expected_log)
    assert counts["expected_awards"].sum() == pytest.approx(
        sum(x[5] * x[6] for x in expected_log)
    )
    print(
        "step:",
        len(expected_log),
        "at risk,",
        counts["awards"].sum(),
        "awards",
    )


# 9, inside the real projection loop, with deaths and newborns
def test_inside_the_projection_loop():
    rates = rates_per_insured(
        rates_for(recovery=0.2),
        AwardTable(
            flat(0.5, 0.4),
            Unit.PER_PERSON,
            Kind.CHANCE,
            Base.INSURED_NOT_ON_ROLLS,
            "x",
        ),
    )
    birth_of, log = {}, {}
    n = 24
    opening = pd.DataFrame(
        {
            "person_id": range(1, n + 1),
            "sex": ["female", "male"] * (n // 2),
            "birth_year": [1953 + 2 * i for i in range(n)],
            "age": [2019 - 1953 - 2 * i for i in range(n)],
            "weight": 2.0,
            "di_entitled": [i % 4 == 2 for i in range(n)],
            "year": 2019,
        }
    )
    for key, y in zip(
        opening["person_id"], opening["birth_year"], strict=True
    ):
        birth_of[key] = date(y, 7, 9)

    def deaths(frame, where, rng):
        return frame[frame["person_id"] != where.year - 2010].reset_index(
            drop=True
        )

    def aging(frame, where, rng):
        return frame.assign(year=frame["year"] + 1, age=frame["age"] + 1)

    def newborn(frame, where, marital, rng):
        child = pd.DataFrame(index=[0], columns=frame.columns)
        child["person_id"] = where.synthetic_id_allocator.allocate(1)
        child["year"], child["birth_year"] = where.year, where.year
        child["age"], child["sex"], child["weight"] = 0, "female", 1.0
        child["synthetic_entry"] = True
        old = frame.copy()
        if "synthetic_entry" not in old:
            old["synthetic_entry"] = False
        return pd.concat([old, child], ignore_index=True)

    modules = PeriodModules(
        mortality=deaths,
        aging=aging,
        marital_core=lambda f, c, r: MaritalStepResult(
            f, *[None] * (len(MaritalStepResult.__dataclass_fields__) - 1)
        ),
        fertility=newborn,
        disability=partial(
            apply_insured_di_entitlement,
            rates=rates,
            fra_schedule=fra_months,
            record_of=lambda key, y: qc_record(
                ["yes", "no", "yes"][key % 3], birth_of[key], y
            ),
            weight_column="weight",
            status_log=log,
        ),
        earnings=lambda f, c, r: f,
        claiming=lambda f, c, r: f,
        household_composition=lambda f, c, m, r: f,
        initialize=partial(
            prepare_opening_di_state, rates=rates, fra_schedule=fra_months
        ),
    )
    result = ProjectionEngine(modules).project(
        opening, end_year=2021, draw_index=0
    )
    flow = di_stock_flow(result.slices, weight_column="weight")
    counts = award_counts(log).groupby("year").sum(numeric_only=True)
    assert flow["year"].tolist() == [2020, 2021] == counts.index.tolist()
    assert flow["awards"].tolist() == counts["awards"].tolist()
    assert flow["awards"].sum() >= 2
    assert (
        flow["awards_weighted"].tolist() == counts["awards_weighted"].tolist()
    )
    held = pd.concat(log.values())
    assert (held["person_id"][held["awarded"]] % 3 != 1).all()


# 10, prior periods filled in by a convention are declared as well
def test_a_convention_that_fills_in_no_period_beside_a_recovery():
    birth = date(1975, 2, 2)
    frame = prepare_opening_di_state(
        pd.DataFrame(
            {
                "person_id": [1],
                "sex": ["male"],
                "birth_year": [1975],
                "di_entitled": [False],
                "di_award_year": pd.array([2015], dtype="Int64"),
                "di_recovery_year": pd.array([2020], dtype="Int64"),
                "year": [2021],
            }
        ),
        rates=rates_for(),
        fra_schedule=fra_months,
    ).assign(year=2022)
    record = career(
        birth,
        {},
        known=FILLED,
        prior_disability_periods_convention_id="invented",
    )
    rates = replace(
        rates_for(), spec=DIEntitlementSpec(incidence_basis="per_insured")
    )

    def run():
        return apply_insured_di_entitlement(
            frame,
            PeriodContext(1, 2022, 3, {}, ProjectionRNGRegistry(3, 5), {1: 0}),
            np.random.default_rng(0),
            rates=rates,
            fra_schedule=fra_months,
            record_of=lambda key, y: record,
            weight_column=None,
            status_log={},
        )

    assert code_of(run) == "BAD_RECORD"
