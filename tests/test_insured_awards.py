"""Invented-data checks for disability awards to insured people only.

Every rate, share, wage history and frame in this module is INVENTED.  Pay
is a year's covered wages in that year's dollars.
"""

from __future__ import annotations

import math
from contextlib import contextmanager
from dataclasses import replace
from datetime import date
from fractions import Fraction

import numpy as np
import pandas as pd
import pytest
from pandas.testing import assert_frame_equal

from populace_dynamics.claim_months import ClaimMonths
from populace_dynamics.claiming_by_month import claim_by_month
from populace_dynamics.engine.di_entitlement import (
    DI_ENTITLEMENT_COMPONENT_TAG,
    DI_STATE_COLUMNS,
    DIDomainError,
    apply_di_entitlement,
    di_stock_flow,
    prepare_opening_di_state,
)
from populace_dynamics.engine.di_entitlement_rates import (
    MAX_AGE,
    DIEntitlementRates,
    DIEntitlementSpec,
)
from populace_dynamics.engine.entrant_schedule import (
    ENTRY_KIND_BIRTH,
    ENTRY_KIND_IMMIGRANT,
)
from populace_dynamics.engine.loop import PeriodContext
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
    todays_table,
)
from populace_dynamics.track_b.gross_benefits import InvalidFamilyInput
from populace_dynamics.track_b.insured_status import (
    CoverageYear,
    DisabilityPeriod,
    EarningsProvenance,
    InsuredTest,
    Person,
    insured_status,
)

SHAPE = (2, MAX_AGE + 1)
OBSERVED = EarningsProvenance.OBSERVED
UNKNOWN = EarningsProvenance.UNKNOWN
DECEMBER = date(2021, 12, 1)
JANUARY = date(2022, 1, 1)
BORN_1985 = date(1985, 2, 2)
BORN_1975 = date(1975, 2, 2)
FIVE_YEARS = dict.fromkeys(range(2017, 2022), 10_000)
NINETEEN = {**FIVE_YEARS, 2019: 5_000}
PAST_WORK = dict.fromkeys(range(2000, 2015), 10_000)
PAST_PERIOD = (DisabilityPeriod(date(2015, 1, 1), date(2020, 12, 31)),)


def fra_67(birth_year: int) -> int:
    """INVENTED schedule: 67 years for everybody."""
    return 804


def invented_rates(
    incidence: float = 0.24,
    recovery: float = 0.01,
    spec: DIEntitlementSpec | None = None,
) -> DIEntitlementRates:
    """INVENTED flat rates, awards at 18 to 69."""
    by_age = np.zeros(SHAPE)
    by_age[:, 18:70] = incidence
    return DIEntitlementRates(
        spec=spec or DIEntitlementSpec(),
        incidence=by_age,
        recovery_attained=np.full(SHAPE, recovery),
        death_attained=np.zeros(SHAPE),
        population_reference_death=np.full(SHAPE, 0.01),
        recovery_select=None,
        death_select=None,
        recovery_level_factor=1.0,
        death_level_factor=1.0,
        diagnostics={"kept": "as it was"},
    )


def both(female: float, male: float | None = None) -> dict:
    """One cell for each sex, from 18 to 69."""
    male = female if male is None else male
    return {("female", 18, 69): female, ("male", 18, 69): male}


def awards(
    cells,
    unit=Unit.PER_1000,
    kind=Kind.CHANCE,
    base=Base.NOT_ON_ROLLS,
) -> AwardTable:
    return AwardTable(cells, unit, kind, base, "invented awards")


def shares(cells, unit=Unit.PERCENT) -> InsuredShares:
    return InsuredShares(cells, unit, "invented shares")


def per_insured(incidence=0.24, share=80, recovery=0.01):
    """Today's rates turned into rates for insured people."""
    today = invented_rates(incidence, recovery)
    return rates_per_insured(today, todays_table(today), shares(both(share)))


def person(birth, periods=(), provenance=OBSERVED, **facts) -> Person:
    return Person(
        birth,
        prior_disability_periods=periods,
        prior_disability_periods_provenance=provenance,
        sspa211_applies=False,
        sspa211_provenance=OBSERVED,
        **facts,
    )


def coverage(pay, year) -> CoverageYear:
    """A year's row: ``None`` is unknown pay, no entry is no pay."""
    amount = pay.get(year, 0)
    if amount is None:
        return CoverageYear(UNKNOWN)
    if year < 1978:
        return CoverageYear(OBSERVED, quarterly_wages=(Fraction(0),) * 4)
    return CoverageYear(OBSERVED, wages=Fraction(amount))


def record(birth, pay, months=(DECEMBER,), **facts) -> AwardRecord:
    last = max((month.year for month in months), default=2021)
    years = {y: coverage(pay, y) for y in range(birth.year, last + 1)}
    return AwardRecord(person(birth, **facts), years, months)


def context(ids, year=2022, period=1) -> PeriodContext:
    return PeriodContext(
        period,
        year,
        0,
        {},
        rng_registry=ProjectionRNGRegistry(0, 25),
        person_ordinals={key: n for n, key in enumerate(sorted(ids))},
    )


def draw(ordinal, period=1) -> float:
    """A person's draw, straight from the random-number registry."""
    generator = ProjectionRNGRegistry(0, 25).tagged_child_generator(
        period,
        ProjectionModule.DISABILITY,
        DI_ENTITLEMENT_COMPONENT_TAG,
        ordinal,
    )
    return generator.random()


def unused_rng() -> np.random.Generator:
    return np.random.default_rng(0)


@contextmanager
def refusal(code):
    """The named refusal with exactly this code."""
    with pytest.raises(InsuredAwardError) as caught:
        yield
    assert caught.value.code == code


# --- rates ----------------------------------------------------------------


def test_awards_per_person_become_awards_per_insured_person():
    out = rates_per_insured(
        invented_rates(), awards(both(4, 8)), shares(both(80))
    )
    assert out.incidence[0, 18:70] == pytest.approx(0.005)
    assert out.incidence[1, 18:70] == pytest.approx(0.01)
    assert not out.incidence[:, :18].any()
    assert not out.incidence[:, 70:].any()
    assert out.spec.incidence_basis == "per_insured"
    assert out.spec == replace(
        invented_rates().spec, incidence_basis="per_insured"
    )
    assert (out.recovery_attained == 0.01).all()


def test_a_yearly_rate_is_divided_by_the_share_before_it_is_converted():
    table = awards(both(500), kind=Kind.YEARLY_RATE)
    out = rates_per_insured(invented_rates(), table, shares(both(50)))
    assert out.incidence[:, 18:70] == pytest.approx(0.632121, abs=5e-7)


def test_a_table_for_insured_people_needs_no_share():
    table = awards(both(25), Unit.PERCENT, base=Base.INSURED_NOT_ON_ROLLS)
    out = rates_per_insured(invented_rates(), table)
    assert (out.incidence[:, 18:70] == 0.25).all()


def test_no_awards_among_people_of_whom_nobody_is_insured():
    out = rates_per_insured(
        invented_rates(), awards(both(0, 8)), shares(both(0, 80))
    )
    assert not out.incidence[0].any()
    assert out.incidence[1, 18:70] == pytest.approx(0.01)


def test_cells_may_split_the_ages_and_start_at_the_minimum_award_age():
    rates = invented_rates(spec=DIEntitlementSpec(min_award_age=30))
    cells = {
        ("female", 30, 44): 1,
        ("female", 45, 80): 2,
        ("male", 0, 44): 3,
        ("male", 45, 45): 4,
        ("male", 46, 69): 5,
    }
    table = awards(cells, base=Base.INSURED_NOT_ON_ROLLS)
    out = rates_per_insured(rates, table).incidence * 1000
    assert out[0, [29, 30, 44, 45, 69, 70]].tolist() == [0, 1, 1, 2, 2, 0]
    assert out[1, [29, 30, 44, 45, 46, 69, 70]].tolist() == pytest.approx(
        [0, 3, 3, 4, 5, 5, 0]
    )


def test_todays_table_is_todays_rate_for_everybody_off_the_rolls():
    today = invented_rates()
    by_age = np.linspace(0.0, 0.2, 2 * (MAX_AGE + 1)).reshape(SHAPE)
    by_age[:, :18] = by_age[:, 70:] = 0.0
    today = replace(today, incidence=by_age)
    table = todays_table(today)
    assert (table.unit, table.kind, table.base) == (
        Unit.PER_PERSON,
        Kind.CHANCE,
        Base.NOT_ON_ROLLS,
    )
    everybody = InsuredShares(both(1), Unit.PER_PERSON, "invented shares")
    back = rates_per_insured(today, table, everybody)
    assert (back.incidence == by_age).all()


def test_the_result_names_the_tables_that_it_came_from():
    table = awards(both(500), kind=Kind.YEARLY_RATE)
    out = rates_per_insured(invented_rates(), table, shares(both(50)))
    assert out.diagnostics == {
        "kept": "as it was",
        "incidence": {
            "awards": {
                "unit": "per_1000",
                "kind": "yearly_rate",
                "base": "not_on_rolls",
                "source": "invented awards",
            },
            "shares": {"unit": "percent", "source": "invented shares"},
        },
    }
    table = awards(both(5), base=Base.INSURED_NOT_ON_ROLLS)
    out = rates_per_insured(invented_rates(), table)
    assert out.diagnostics["incidence"]["shares"] is None


GAP = {("female", 18, 69): 1, ("male", 18, 40): 1, ("male", 42, 69): 1}
TWICE = {("female", 18, 69): 1, ("male", 18, 40): 1, ("male", 40, 69): 1}


@pytest.mark.parametrize(
    ("code", "table", "share"),
    [
        ("CELL_MISSING", awards(GAP), shares(both(80))),
        ("CELL_MISSING", awards(both(1)), shares(GAP)),
        ("CELL_MISSING", awards({("male", 18, 69): 1}), shares(both(80))),
        ("CELL_OVERLAP", awards(TWICE), shares(both(80))),
        ("CELL_OVERLAP", awards(both(1)), shares(TWICE)),
        (
            "BAD_CELL",
            awards({**both(1), ("men", 18, 69): 1}),
            shares(both(80)),
        ),
        (
            "BAD_CELL",
            awards({**both(1), ("male", 40, 30): 1}),
            shares(both(80)),
        ),
        (
            "BAD_CELL",
            awards(both(1)),
            shares({**both(80), ("male", 1.0, 2): 1}),
        ),
        (
            "BAD_CELL",
            awards({**both(1), ("male", 18): 1}),
            shares(both(80)),
        ),
        ("BAD_NUMBER", awards(both(1, -1)), shares(both(80))),
        ("BAD_NUMBER", awards(both(1, math.nan)), shares(both(80))),
        ("BAD_NUMBER", awards(both(1, math.inf)), shares(both(80))),
        ("BAD_NUMBER", awards(both(1, True)), shares(both(80))),
        ("BAD_NUMBER", awards(both(1, np.True_)), shares(both(80))),
        ("BAD_NUMBER", awards(both(1, "8")), shares(both(80))),
        ("BAD_NUMBER", awards(both(1)), shares(both(80, -80))),
        (
            "RATE_ABOVE_ONE",
            awards(both(8), Unit.PER_PERSON, Kind.YEARLY_RATE),
            shares(both(80)),
        ),
        ("CHANCE_ABOVE_ONE", awards(both(900)), shares(both(50))),
        (
            "CHANCE_ABOVE_ONE",
            awards(both(8), Unit.PERCENT, base=Base.NOT_ON_ROLLS),
            shares(both(4)),
        ),
        (
            "CHANCE_ABOVE_ONE",
            awards(both(101), Unit.PERCENT, base=Base.INSURED_NOT_ON_ROLLS),
            None,
        ),
        ("SHARE_OUT_OF_RANGE", awards(both(1)), shares(both(80, 101))),
        ("SHARE_OUT_OF_RANGE", awards(both(1)), shares(both(80, 0))),
        ("SHARES_MISSING", awards(both(1)), None),
        (
            "SHARES_NOT_WANTED",
            awards(both(1), base=Base.INSURED_NOT_ON_ROLLS),
            shares(both(80)),
        ),
    ],
)
def test_tables_that_are_refused(code, table, share):
    with refusal(code):
        rates_per_insured(invented_rates(), table, share)


@pytest.mark.parametrize(
    "labels",
    [
        (1_000, Kind.CHANCE, Base.NOT_ON_ROLLS, "invented"),
        (Unit.PER_1000, "yearly_rate", Base.NOT_ON_ROLLS, "invented"),
        (Unit.PER_1000, Kind.CHANCE, "insured_not_on_rolls", "invented"),
        (Unit.PER_1000, Kind.CHANCE, Base.NOT_ON_ROLLS, None),
    ],
    ids=["unit", "kind", "base", "source"],
)
def test_a_label_of_another_type_is_refused(labels):
    """Read as text, a yearly rate would pass for a chance."""
    with pytest.raises(TypeError):
        AwardTable(both(1), *labels)


def test_rates_for_insured_people_are_not_todays_table():
    with refusal("RATES_PER_INSURED"):
        todays_table(per_insured())


# --- status ---------------------------------------------------------------


@pytest.mark.parametrize(
    ("case", "status", "reason", "month"),
    [
        (record(BORN_1985, FIVE_YEARS), Status.INSURED, "", None),
        (record(BORN_1985, NINETEEN), Status.NOT_INSURED, "", DECEMBER),
        (
            record(BORN_1985, {**FIVE_YEARS, 2019: None}),
            Status.UNSETTLED,
            "unknown_earnings_years_decide_status",
            DECEMBER,
        ),
        (
            record(BORN_1985, {**NINETEEN, 2022: None}, (DECEMBER, JANUARY)),
            Status.UNSETTLED,
            "unknown_earnings_years_decide_status",
            JANUARY,
        ),
        (
            record(BORN_1975, PAST_WORK, periods=PAST_PERIOD),
            Status.INSURED,
            "",
            None,
        ),
        (
            record(BORN_1975, PAST_WORK, provenance=UNKNOWN),
            Status.UNSETTLED,
            "unknown_prior_disability_periods_decide_status",
            DECEMBER,
        ),
        (record(BORN_1975, PAST_WORK), Status.NOT_INSURED, "", DECEMBER),
        (None, Status.UNSETTLED, "no_record", None),
    ],
    ids=[
        "20-quarters",
        "19-quarters-though-fully-insured",
        "unknown-year",
        "no-in-december-unsettled-in-january",
        "36-quarters-before-a-prior-period",
        "prior-periods-unknown",
        "prior-period-declared-as-none",
        "no-record",
    ],
)
def test_status_for_an_award_in_2022(case, status, reason, month):
    answer = insured_for_disability(7, case, 2022)
    assert answer.status is status
    assert answer.reason == reason
    assert answer.month == month
    assert answer.decided_despite_unknowns is False


@pytest.mark.parametrize(
    ("case", "quarters"),
    [
        (record(BORN_1985, FIVE_YEARS), 20),
        (record(BORN_1985, NINETEEN), 19),
        (record(BORN_1975, PAST_WORK, periods=PAST_PERIOD), 36),
        (record(BORN_1975, PAST_WORK), 12),
    ],
)
def test_the_cases_have_the_quarters_that_they_claim(case, quarters):
    result = insured_status(
        case.person, dict(case.years), DECEMBER, test=InsuredTest.ALL
    )
    assert result.disability.qc_count_lower == quarters
    assert result.disability.qc_count_upper == quarters
    assert result.fully.insured


def test_every_month_is_asked_and_the_first_no_is_named():
    """Work ends in 2016: 20 quarters in the 40 to December 2021, then 19."""
    pay = dict.fromkeys(range(2012, 2017), 10_000)
    months = (date(2022, 6, 1), date(2022, 3, 1), DECEMBER)
    answer = insured_for_disability(7, record(BORN_1985, pay, months), 2022)
    assert answer.status is Status.NOT_INSURED
    assert answer.month == date(2022, 3, 1)
    december = record(BORN_1985, pay)
    assert insured_for_disability(7, december, 2022).status is Status.INSURED


def test_an_answer_says_that_it_stood_despite_an_unknown_year():
    pay = {**dict.fromkeys(range(2012, 2022), 10_000), 2015: None}
    answer = insured_for_disability(7, record(BORN_1985, pay), 2022)
    assert answer.status is Status.INSURED
    assert answer.decided_despite_unknowns is True


def test_the_first_unsettled_month_is_named():
    case = record(BORN_1985, {**FIVE_YEARS, 2019: None}, (JANUARY, DECEMBER))
    answer = insured_for_disability(7, case, 2022)
    assert answer.status is Status.UNSETTLED
    assert answer.month == DECEMBER


def test_an_unsettled_answer_keeps_the_note_of_another_month():
    """2012 to 2016 give 20 quarters to December, and to January 19."""
    pay = {**dict.fromkeys(range(2012, 2017), 10_000), 2019: None}
    case = record(BORN_1985, pay, (DECEMBER, JANUARY))
    answer = insured_for_disability(7, case, 2022)
    assert answer.status is Status.UNSETTLED
    assert answer.month == JANUARY
    assert answer.decided_despite_unknowns is True


def test_months_given_once_can_be_read_again():
    case = replace(record(BORN_1985, FIVE_YEARS), months=iter((DECEMBER,)))
    for _ in range(2):
        answer = insured_for_disability(7, case, 2022)
        assert answer.status is Status.INSURED


@pytest.mark.parametrize(
    "case",
    [
        record(BORN_1985, FIVE_YEARS, ()),
        record(BORN_1985, FIVE_YEARS, (DECEMBER, DECEMBER)),
        record(BORN_1985, FIVE_YEARS, (DECEMBER, date(2023, 1, 1))),
        record(BORN_1985, FIVE_YEARS, death_date=date(2022, 5, 5)),
        record(BORN_1985, FIVE_YEARS, disability_onset=date(2021, 5, 5)),
    ],
    ids=["no-month", "repeated", "after-december", "death", "onset"],
)
def test_records_that_are_refused(case):
    with refusal("BAD_RECORD"):
        insured_for_disability(7, case, 2022)


def test_the_rules_input_errors_stop_the_run():
    case = record(BORN_1985, FIVE_YEARS)
    del case.years[2010]
    with pytest.raises(InvalidFamilyInput, match="2010"):
        insured_for_disability(7, case, 2022)


# --- the step -------------------------------------------------------------


def sixteen_people() -> pd.DataFrame:
    """People 1 to 16 at the end of 2021, not in order of their number."""
    births = {**dict.fromkeys(range(1, 17), 1985), 14: 1955, 15: 2005}
    ids = [*range(9, 17), *range(1, 9)]
    opening = pd.DataFrame(
        {
            "person_id": ids,
            "sex": ["female" if key % 2 else "male" for key in ids],
            "birth_year": [births[key] for key in ids],
            "di_entitled": [key in (13, 14) for key in ids],
            "year": 2021,
        },
        index=[f"row {key}" for key in ids],
    )
    state = prepare_opening_di_state(
        opening, rates=invented_rates(), fra_schedule=fra_67
    )
    return state.assign(year=2022)


def records_of_sixteen() -> dict:
    insured = record(BORN_1985, FIVE_YEARS)
    records = dict.fromkeys(range(1, 13), insured)
    records[4] = record(BORN_1985, NINETEEN)
    records[11] = record(BORN_1985, {**FIVE_YEARS, 2019: None})
    return records


def lookup(records):
    """``record_of`` for a dictionary of records by person."""
    return lambda person_id, year: records.get(person_id)


def step(
    frame,
    record_of,
    log=None,
    *,
    where=None,
    rates=None,
    weight=None,
    fra=fra_67,
    outside=None,
):
    """The step for people awarded in the context's year."""
    return apply_insured_di_entitlement(
        frame,
        where or context(frame["person_id"]),
        unused_rng(),
        rates=rates or per_insured(),
        fra_schedule=fra,
        record_of=record_of,
        weight_column=weight,
        status_log={} if log is None else log,
        outside_log=outside,
    )


def by_person(frame, column) -> dict:
    return dict(zip(frame["person_id"], frame[column], strict=True))


def test_only_the_insured_are_awarded_in_2022():
    frame = sixteen_people()
    before = frame.copy()
    draws = {key: draw(key - 1) for key in range(1, 17)}
    assert [draws[key] for key in (2, 4, 11, 12, 13)] == pytest.approx(
        [0.0470, 0.2351, 0.2843, 0.2821, 0.0141], abs=5e-5
    )
    assert min(draws[key] for key in (1, 3, *range(5, 11), 16)) > 0.3

    today = apply_di_entitlement(
        frame,
        context(frame["person_id"]),
        unused_rng(),
        rates=invented_rates(),
        fra_schedule=fra_67,
    )
    events = by_person(today, "di_event")
    assert {k for k, event in events.items() if event == "award"} == {2, 4}

    records, asked, log = records_of_sixteen(), [], {}

    def record_of(person_id, year):
        asked.append((person_id, year))
        return records.get(person_id)

    now = step(frame, record_of, log)
    events = by_person(now, "di_event")
    assert {k for k, event in events.items() if event == "award"} == {2, 12}
    assert events[13] == "continuing" and by_person(now, "di_entitled")[13]
    assert events[14] == "conversion" and events[15] == "none"
    assert sorted(asked) == [(key, 2022) for key in (*range(1, 13), 16)]

    # Persons 4 and 12 alone differ from today's result.
    same = ~frame["person_id"].isin([4, 12]).to_numpy()
    assert_frame_equal(now[same], today[same])
    assert by_person(now, "di_award_year")[12] == 2022
    assert by_person(now, "di_award_age")[12] == 37
    assert by_person(now, "di_award_year")[4] is pd.NA
    assert_frame_equal(frame, before)

    counts = award_counts(log)
    assert counts[["year", "status", "reason"]].values.tolist() == [
        [2022, "insured", ""],
        [2022, "not_insured", ""],
        [2022, "unsettled", "no_record"],
        [2022, "unsettled", "unknown_earnings_years_decide_status"],
        [2022, "outside_model", ""],
    ]
    assert counts["start_age"].tolist() == [36, 36, 36, 36, pd.NA]
    assert counts["people"].tolist() == [10, 1, 1, 1, 0]
    assert counts["expected_awards"].tolist() == pytest.approx(
        [3.0, 0.3, 0.3, 0.3, 0.0]
    )
    assert counts["awards"].tolist() == [2, 0, 0, 0, 0]


def with_newcomers(**kinds) -> pd.DataFrame:
    """Sixteen people, some of them immigrants or people born in the run.

    The names are ``p`` and a number: ``p2="immigrant"``.
    """
    frame = sixteen_people().assign(weight=lambda f: f["person_id"] * 10.0)
    kind = pd.Series(pd.NA, index=frame.index, dtype="object")
    for name, value in kinds.items():
        kind[f"row {name[1:]}"] = value
    return frame.assign(entry_kind=kind, synthetic_entry=kind.notna())


def test_newcomers_are_neither_asked_nor_awarded():
    """Person 2 is insured and would draw an award; 13 is on the rolls."""
    frame = with_newcomers(
        p2=ENTRY_KIND_IMMIGRANT,
        p5=ENTRY_KIND_BIRTH,
        p13=ENTRY_KIND_IMMIGRANT,
        p15=ENTRY_KIND_IMMIGRANT,
    )
    records, asked, log, outside = records_of_sixteen(), [], {}, {}
    # Not even a record that contradicts the frame is looked at.
    records[5] = record(date(1984, 2, 2), FIVE_YEARS)

    def record_of(person_id, year):
        asked.append(person_id)
        return records.get(person_id)

    out = step(frame, record_of, log, weight="weight", outside=outside)
    events = by_person(out, "di_event")
    assert {k for k, event in events.items() if event == "award"} == {12}
    assert events[13] == "continuing"
    assert not {2, 5, 13, 15} & set(asked)

    row = log[2022].set_index("person_id")
    assert row.loc[[2, 5], "status"].tolist() == ["outside_model"] * 2
    assert row.loc[[2, 5], "chance"].tolist() == pytest.approx([0.3] * 2)
    assert (row["status"] == "outside_model").sum() == 2
    counts = award_counts(log).set_index("status").loc["outside_model"]
    assert counts[["people", "weight", "awards"]].tolist() == [2, 70.0, 0]
    assert counts["expected_awards"] == pytest.approx(21.0)
    # The engine's own log counts the same two people, by age and sex.
    assert outside[2022].to_dict("list") == {
        "start_age": [36, 36],
        "sex": ["female", "male"],
        "people": [1, 1],
        "weight": [50.0, 20.0],
    }


def test_a_newcomer_stops_the_step_without_an_outside_log():
    frame = with_newcomers(p2=ENTRY_KIND_IMMIGRANT)
    with pytest.raises(DIDomainError, match="^OUTSIDE_LOG_MISSING"):
        step(frame, lookup(records_of_sixteen()))


def test_an_admitted_newcomer_is_asked_like_anybody_else():
    frame = with_newcomers(p2=ENTRY_KIND_IMMIGRANT, p5=ENTRY_KIND_IMMIGRANT)
    frame["admitted_disability"] = frame["person_id"] == 2
    log, outside = {}, {}
    out = step(frame, lookup(records_of_sixteen()), log, outside=outside)
    status = by_person(log[2022], "status")
    assert (status[2], status[5]) == ("insured", "outside_model")
    assert by_person(out, "di_event")[2] == "award"
    assert outside[2022]["people"].tolist() == [1]


def test_counts_are_by_age_at_the_start_of_the_year():
    frame = sixteen_people()
    frame.loc["row 1", "birth_year"] = 1990
    frame["weight"] = 2.0
    log = {}
    step(frame, lookup({}), log, weight="weight")
    counts = award_counts(log).query("status == 'unsettled'")
    assert counts["start_age"].tolist() == [31, 36]
    assert counts["people"].tolist() == [1, 12]
    assert counts["weight"].tolist() == [2.0, 24.0]


def test_the_claiming_step_reads_the_state_that_this_step_writes():
    """Four people are 62, and an insured one is sure to get an award.

    Whoever is awarded draws no month to claim; the others do.
    """
    frame = sixteen_people().iloc[:4].assign(birth_year=1960)
    frame["birth_month"], frame["birth_day"] = 3, 15
    frame["claimed"] = False
    frame["claim_year"] = pd.array([pd.NA] * 4, dtype="Int64")
    uninsured = frame["person_id"].tolist()[:2]

    def record_of(person_id, year):
        born = date(1960, 3, 15)
        pay = (
            {}
            if person_id in uninsured
            else dict.fromkeys(range(1990, 2022), 10_000)
        )
        return record(born, pay)

    out = step(frame, record_of, rates=per_insured(1.0, 100))
    shares = {745: Fraction(1, 2), 792: Fraction(1, 4), 840: Fraction(1, 4)}
    row = ClaimMonths(shares, 792, 744, "invented claims")
    claims = claim_by_month(
        out,
        context(frame["person_id"]),
        unused_rng(),
        months={(sex, 2022): row for sex in ("female", "male")},
        last_row=2022,
        seed=1,
        fra_schedule=fra_67,
    )
    awarded = claims["di_event"] == "award"
    assert awarded.tolist() == [False, False, True, True]
    assert claims["claim_age_months"].isna().tolist() == awarded.tolist()


def test_the_log_has_a_row_for_each_person_at_risk():
    frame = sixteen_people()
    frame["weight"] = frame["person_id"] * 10.0
    log = {}
    step(frame, lookup(records_of_sixteen()), log, weight="weight")
    logged = log[2022]
    assert logged.columns.tolist() == [
        "person_id",
        "sex",
        "start_age",
        "weight",
        "status",
        "reason",
        "month",
        "decided_despite_unknowns",
        "chance",
        "awarded",
    ]
    assert logged["person_id"].tolist() == [*range(9, 13), 16, *range(1, 9)]
    assert (logged["start_age"] == 36).all()
    assert (logged["weight"] == logged["person_id"] * 10.0).all()
    assert logged["chance"].to_numpy() == pytest.approx(0.3)
    row = logged.set_index("person_id")
    assert row.loc[4, ["status", "month"]].tolist() == [
        "not_insured",
        DECEMBER,
    ]
    assert row.index[row["awarded"]].tolist() == [12, 2]
    counts = award_counts(log).set_index("status")
    assert counts.loc["insured", "awards_weighted"] == 140.0
    assert counts.loc["not_insured", "weight"] == 40.0
    assert counts.loc["not_insured", "expected_awards"] == pytest.approx(12.0)


def test_the_logged_chance_is_that_of_the_persons_sex_and_age():
    """People 1 to 12 and 16 are 36 at the start of 2022."""
    cells = {
        ("female", 18, 35): 0.1,
        ("female", 36, 36): 0.2,
        ("female", 37, 69): 0.3,
        ("male", 18, 35): 0.4,
        ("male", 36, 36): 0.5,
        ("male", 37, 69): 0.6,
    }
    table = awards(cells, Unit.PER_PERSON, base=Base.INSURED_NOT_ON_ROLLS)
    rates, log = rates_per_insured(invented_rates(), table), {}
    step(sixteen_people(), lookup({}), log, rates=rates)
    logged = set(zip(log[2022]["sex"], log[2022]["chance"], strict=True))
    assert logged == {("female", 0.2), ("male", 0.5)}


@pytest.mark.parametrize(("lowest", "asked"), [(36, 13), (37, 0)])
def test_nobody_below_the_lowest_award_age_is_asked(lowest, asked):
    today = invented_rates(spec=DIEntitlementSpec(min_award_age=lowest))
    rates = rates_per_insured(today, todays_table(today), shares(both(80)))
    log = {}
    step(sixteen_people(), lookup({}), log, rates=rates)
    assert len(log[2022]) == asked


def test_a_status_that_nobody_has_is_counted_as_zero():
    frame = sixteen_people()
    young = frame[frame["person_id"] == 15]
    log = {}
    step(frame[frame["person_id"] == 2], lookup(records_of_sixteen()), log)
    step(
        young.assign(year=2023),
        lookup(records_of_sixteen()),
        log,
        where=context([15], 2023, 2),
    )
    counts = award_counts(log)
    assert counts["year"].tolist() == [2022] * 4 + [2023] * 4
    assert counts["status"].tolist() == [s.value for s in Status] * 2
    assert counts["people"].tolist() == [1, *[0] * 7]
    assert counts["reason"].tolist() == [""] * 8
    assert counts["start_age"].isna().tolist() == [False, *[True] * 7]
    numbers = counts.iloc[1:, 4:].to_numpy(dtype=float)
    assert not numbers.any()


@pytest.mark.parametrize(
    ("months", "assumed", "asked"),
    [
        ([1, 7], 7, [10]),
        ([1, 7], 1, [10]),
        (None, 7, [9, 10]),
        (None, 1, []),
    ],
)
def test_retirement_age_goes_by_the_birth_month(months, assumed, asked):
    """Born in 1956 with an FRA of 66 years and 6 months.

    A birth in January reaches it in 2022, a birth in July in 2023.
    """
    frame = sixteen_people().iloc[:2].assign(birth_year=1956)
    if months:
        frame["birth_month"] = months
    today = invented_rates(
        1.0, spec=DIEntitlementSpec(assumed_birth_month=assumed)
    )
    everybody = InsuredShares(both(1), Unit.PER_PERSON, "invented shares")
    rates = rates_per_insured(today, todays_table(today), everybody)
    log = {}
    step(frame, lookup({}), log, rates=rates, fra=lambda birth_year: 798)
    assert log[2022]["person_id"].tolist() == asked


def test_a_frame_without_people_gives_an_empty_log():
    frame, log = sixteen_people().iloc[:0], {}
    out = step(frame, lookup(records_of_sixteen()), log)
    assert_frame_equal(out, frame)
    assert log[2022].empty and "awarded" in log[2022]


@pytest.mark.parametrize("weights", [-1.0, math.nan, math.inf, True], ids=str)
def test_weights_that_are_refused(weights):
    frame = sixteen_people().assign(weight=weights)
    with refusal("BAD_NUMBER"):
        step(frame, lookup(records_of_sixteen()), weight="weight")


def test_the_step_refuses_rates_for_everybody():
    with refusal("RATES_PER_PERSON"):
        step(
            sixteen_people(),
            lookup(records_of_sixteen()),
            rates=invented_rates(),
        )


def test_the_step_refuses_draws_that_go_by_row():
    frame = sixteen_people()
    where = replace(context(frame["person_id"]), rng_registry=None)
    with refusal("NO_PERSON_STREAMS"):
        step(frame, lookup(records_of_sixteen()), where=where)


def recovered_person() -> pd.DataFrame:
    """One person, born in 1975, whose benefit ended in 2020."""
    frame = sixteen_people().iloc[:1].assign(birth_year=1975)
    frame["di_award_year"] = pd.array([2015], dtype="Int64")
    frame["di_award_age"] = pd.array([40], dtype="Int64")
    frame["di_recovery_year"] = pd.array([2020], dtype="Int64")
    return frame


def test_a_recovered_person_is_not_a_person_without_a_prior_period():
    frame = recovered_person()

    def none_declared(person_id, year):
        return record(BORN_1975, PAST_WORK)

    with refusal("BAD_RECORD"):
        step(frame, none_declared)
    # Without the recovery the same record is a plain no.
    log = {}
    frame["di_recovery_year"] = pd.array([pd.NA], dtype="Int64")
    step(frame, none_declared, log)
    assert log[2022]["status"].tolist() == ["not_insured"]


@pytest.mark.parametrize(
    ("facts", "status"),
    [
        ({"periods": PAST_PERIOD}, "insured"),
        ({"provenance": UNKNOWN}, "unsettled"),
    ],
    ids=["period-given", "periods-unknown"],
)
def test_a_recovered_person_with_a_period_or_an_unknown_one(facts, status):
    log = {}
    step(
        recovered_person(),
        lambda person_id, year: record(BORN_1975, PAST_WORK, **facts),
        log,
    )
    assert log[2022]["status"].tolist() == [status]


def test_no_prior_period_by_convention_is_a_declaration_too():
    case = record(
        BORN_1975,
        PAST_WORK,
        provenance=EarningsProvenance.CONVENTION_FILLED,
        prior_disability_periods_convention_id="invented",
    )
    with refusal("BAD_RECORD"):
        step(recovered_person(), lambda person_id, year: case)


def test_the_step_refuses_a_record_with_another_birth_year():
    records = records_of_sixteen()
    records[3] = record(date(1984, 2, 2), FIVE_YEARS)
    with refusal("BAD_RECORD"):
        step(sixteen_people(), lookup(records))


# --- properties on invented projections -----------------------------------

FIRST_YEAR, LAST_YEAR = 2020, 2022


def opening_frame(seed, people=60) -> pd.DataFrame:
    """Invented people at the end of 2019, some on the rolls or recovered."""
    rng = np.random.default_rng(seed)
    birth_year = rng.integers(1950, 2004, people)
    # Three people on the rolls reach 67 within the three years.
    birth_year[:3] = (1953, 1954, 1955)
    month = rng.integers(1, 13, people)
    young = birth_year + 67 >= FIRST_YEAR
    past = rng.random(people)
    entitled = young & (past < 0.3)
    entitled[:3] = True
    recovered = young & ~entitled & (past < 0.5) & (birth_year < 1998)
    frame = pd.DataFrame(
        {
            "person_id": rng.permutation(np.arange(100, 100 + people)),
            "sex": rng.choice(["female", "male"], people),
            "birth_year": birth_year,
            "birth_month": month,
            "weight": rng.uniform(0.5, 2.0, people),
            "di_entitled": entitled,
            "di_recovery_year": pd.array(
                [2018 if yes else pd.NA for yes in recovered], dtype="Int64"
            ),
            "synthetic_entry": False,
            "year": FIRST_YEAR - 1,
        }
    )
    return prepare_opening_di_state(
        frame, rates=invented_rates(), fra_schedule=fra_67
    )


def next_year(frame, year) -> pd.DataFrame:
    """Everybody a year on, and one newborn without a disability state."""
    newborn = pd.DataFrame(
        {
            "person_id": [year * 10],
            "sex": ["female"],
            "birth_year": [year],
            "birth_month": [6],
            "weight": [1.0],
            "synthetic_entry": [True],
            "year": [year],
        }
    )
    return pd.concat([frame.assign(year=year), newborn], ignore_index=True)


def year_context(frame, year) -> PeriodContext:
    ids = [*range(100, 100 + 60), *(y * 10 for y in range(2020, 2023))]
    assert set(frame["person_id"]) <= set(ids)
    return context(ids, year, year - FIRST_YEAR + 1)


def full_record(birth_year, birth_month, year) -> AwardRecord:
    """Four quarters in each year from 1978, prior periods unknown."""
    years = {
        y: (
            CoverageYear(OBSERVED, quarterly_wages=(Fraction(0),) * 4)
            if y < 1978
            else CoverageYear(OBSERVED, qc_count=4)
        )
        for y in range(birth_year, year)
    }
    who = person(date(birth_year, birth_month, 15), provenance=UNKNOWN)
    return AwardRecord(who, years, (date(year - 1, 12, 1),))


def test_with_everybody_insured_three_years_are_todays():
    today = invented_rates(0.24, 0.3)
    everybody = InsuredShares(both(1), Unit.PER_PERSON, "invented shares")
    rates = rates_per_insured(today, todays_table(today), everybody)
    old = new = opening_frame(20261224)
    births = dict(
        zip(
            old["person_id"],
            zip(old["birth_year"], old["birth_month"], strict=True),
            strict=True,
        )
    )
    events, log = [], {}
    for year in range(FIRST_YEAR, LAST_YEAR + 1):
        old, new = next_year(old, year), next_year(new, year)
        where = year_context(old, year)
        old = apply_di_entitlement(
            old, where, unused_rng(), rates=today, fra_schedule=fra_67
        )
        new = step(
            new,
            lambda key, year: full_record(*map(int, births[key]), year),
            log,
            where=where,
            rates=rates,
        )
        assert_frame_equal(new, old)
        events += old["di_event"].tolist()
    # The three years hold every kind of event, so the match means something.
    assert set(events) == {
        "none",
        "continuing",
        "award",
        "recovery",
        "conversion",
    }
    status = pd.concat(log.values())["status"]
    assert len(status) > 60 and (status == "insured").all()


def mixed_record(seed, person_id, birth_year, birth_month, year):
    """An invented record: full, empty, with unknown pay, or none at all."""
    kind = np.random.default_rng((seed, person_id)).integers(4)
    if kind == 3:
        return None
    full = full_record(birth_year, birth_month, year)
    if kind == 0:
        return full
    empty = (
        CoverageYear(OBSERVED, qc_count=0)
        if kind == 1
        else CoverageYear(UNKNOWN)
    )
    years = {y: row if y < 1978 else empty for y, row in full.years.items()}
    return replace(full, years=years)


@pytest.fixture(scope="module")
def projection():
    """Three years of the step: the slices and the log."""
    seed = 7
    slices, log = [opening_frame(seed)], {}
    rates = per_insured(0.4, 80, 0.3)
    births = slices[0].set_index("person_id")[["birth_year", "birth_month"]]

    def record_of(person_id, year):
        birth = births.loc[person_id].tolist()
        return mixed_record(seed, person_id, *birth, year)

    for year in range(FIRST_YEAR, LAST_YEAR + 1):
        frame = next_year(slices[-1], year)
        slices.append(
            step(
                frame,
                record_of,
                log,
                where=year_context(frame, year),
                rates=rates,
                weight="weight",
            )
        )
    return slices, log


def test_the_log_holds_those_whom_a_certain_award_would_reach(projection):
    slices, log = projection
    statuses = set()
    for before, year in zip(slices, sorted(log), strict=False):
        frame = next_year(before, year)
        certain = apply_di_entitlement(
            frame,
            year_context(frame, year),
            unused_rng(),
            rates=invented_rates(1.0),
            fra_schedule=fra_67,
        )
        reached = certain["person_id"][certain["di_event"] == "award"]
        assert log[year]["person_id"].tolist() == reached.tolist()
        statuses |= set(log[year]["status"])
    assert statuses == {"insured", "not_insured", "unsettled"}


def test_the_counts_add_up_to_the_log_and_to_the_stock_and_flow(projection):
    slices, log = projection
    counts = award_counts(log).groupby("year").sum(numeric_only=True)
    flow = di_stock_flow(
        slices, weight_column="weight", death_log=None
    ).set_index("year")
    assert counts.index.tolist() == sorted(log)
    assert counts["awards"].tolist() == flow["awards"].tolist()
    assert counts["awards"].sum() > 5
    assert counts["awards_weighted"].tolist() == pytest.approx(
        flow["awards_weighted"].tolist()
    )
    for year, rows in log.items():
        assert counts.loc[year, "people"] == len(rows)
        assert counts.loc[year, "weight"] == pytest.approx(
            rows["weight"].sum()
        )
        assert counts.loc[year, "expected_awards"] == pytest.approx(
            (rows["weight"] * rows["chance"]).sum()
        )
        assert set(rows["status"][rows["awarded"]]) <= {"insured"}


def test_another_record_for_one_person_changes_no_other_row():
    frame = next_year(opening_frame(7), FIRST_YEAR)
    where = year_context(frame, FIRST_YEAR)
    births = frame.set_index("person_id")[["birth_year", "birth_month"]]

    def run(changed):
        def record_of(person_id, year):
            birth = births.loc[person_id].tolist()
            if person_id in changed:
                insured = changed[person_id]
                return full_record(*birth, year) if insured else None
            return mixed_record(7, person_id, *birth, year)

        log = {}
        # At a chance of 1 the status alone decides who is awarded.
        rates = per_insured(0.8, 80)
        out = step(frame, record_of, log, where=where, rates=rates)
        return out, log[FIRST_YEAR]

    first, logged = run({})
    for key, status in list(by_person(logged, "status").items())[:6]:
        out, log = run({key: status != "insured"})
        other = (out["person_id"] != key).to_numpy()
        assert_frame_equal(out[other], first[other])
        assert not out[~other].equals(first[~other])
        others = (log["person_id"] != key).to_numpy()
        assert_frame_equal(log[others], logged[others])


# --- independent comparison -----------------------------------------------

#: Pay for one quarter of coverage, 2012 to 2021.
QUARTER = dict(
    zip(
        range(2012, 2022),
        (1130, 1160, 1200, 1220, 1260, 1300, 1320, 1360, 1410, 1470),
        strict=True,
    )
)


def counted_status(birth_year, pay) -> str:
    """The status by the test's own count of quarters, to December 2021."""
    recent, total = [0, 0], [0, 0]
    for year, amount in pay.items():
        if amount is None:
            quarters = (0, 4)
        elif year < 2012:
            quarters = (4, 4) if amount else (0, 0)
        else:
            quarters = (min(4, amount // QUARTER[year]),) * 2
        for bound, number in enumerate(quarters):
            total[bound] += number
            recent[bound] += number if year >= 2012 else 0
    needed = max(6, 2020 - (birth_year + 22) + 1)
    low, high = (
        recent[bound] >= 20 and total[bound] >= needed for bound in (0, 1)
    )
    if low:
        return "insured"
    return "unsettled" if high else "not_insured"


def test_200_careers_against_a_separate_count_of_quarters():
    rng = np.random.default_rng(423)
    people, careers = 200, {}
    for key in range(people):
        birth = date(
            int(rng.integers(1960, 1989)),
            int(rng.integers(1, 13)),
            int(rng.integers(2, 28)),
        )
        pay = {}
        for year in range(birth.year + 18, 2022):
            if rng.random() < 1 / 25:
                pay[year] = None
            elif year < 2012:
                pay[year] = int(rng.choice([0, 10_000]))
            else:
                pay[year] = int(rng.integers(0, 6_001))
        careers[key] = (birth, pay)
    frame = pd.DataFrame(
        {
            "person_id": range(people),
            "sex": "female",
            "birth_year": [careers[key][0].year for key in range(people)],
            "di_entitled": False,
            "year": 2021,
        }
    )
    frame = prepare_opening_di_state(
        frame, rates=invented_rates(), fra_schedule=fra_67
    ).assign(year=2022)
    log = {}
    out = step(frame, lambda key, year: record(*careers[key]), log)

    expected = {
        key: counted_status(birth.year, pay)
        for key, (birth, pay) in careers.items()
    }
    assert by_person(log[2022], "status") == expected
    numbers = pd.Series(expected).value_counts()
    assert len(numbers) == 3 and numbers.min() >= 10
    awarded = {
        key
        for key, status in expected.items()
        if status == "insured" and draw(key) < 0.24 / 0.80
    }
    assert set(out["person_id"][out["di_event"] == "award"]) == awarded
    assert len(awarded) >= 10


def test_the_step_writes_only_the_disability_state():
    frame = sixteen_people().assign(note=[f"note {n}" for n in range(16)])
    out = step(frame, lookup(records_of_sixteen()))
    assert out.columns.tolist() == frame.columns.tolist()
    kept = [name for name in frame if name not in DI_STATE_COLUMNS]
    assert_frame_equal(out[kept], frame[kept])
