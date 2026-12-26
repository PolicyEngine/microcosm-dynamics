"""Invented-data checks for disability awards to insured people only.

Every rate, share, wage history and frame in this module is INVENTED.  Pay
is a year's covered wages in that year's dollars.
"""

from __future__ import annotations

import itertools
import math
from collections.abc import Mapping
from contextlib import contextmanager
from dataclasses import dataclass, replace
from datetime import date
from fractions import Fraction
from types import SimpleNamespace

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
from populace_dynamics.engine.entrant_domains import EntrantDomainError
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
    INSURED_IN_DECEMBER_BEFORE,
    Answer,
    AwardTable,
    Base,
    InsuredAwardError,
    InsuredShares,
    Kind,
    Status,
    Unit,
    apply_insured_di_entitlement,
    award_counts,
    expected_awards,
    missed_by_december,
    rates_per_insured,
    todays_table,
)
from populace_dynamics.track_b.insured_status import (
    CoverageYear,
    DisabilityPeriod,
    EarningsProvenance,
    InsuredTest,
    Person,
    evaluate_insured_status,
    insured_status,
)

SHAPE = (2, MAX_AGE + 1)
OBSERVED = EarningsProvenance.OBSERVED
UNKNOWN = EarningsProvenance.UNKNOWN
DECEMBER = date(2021, 12, 1)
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


@dataclass(frozen=True)
class Career:
    """What the insured-status rule needs to know about one person."""

    person: Person
    years: Mapping[int, CoverageYear]


def career(birth, pay, last=2021, **facts) -> Career:
    """A row for each year from birth to ``last``."""
    years = {y: coverage(pay, y) for y in range(birth.year, last + 1)}
    return Career(person(birth, **facts), years)


def by_full_rule(careers):
    """``insured`` by the whole rule, for a dictionary of careers by person.

    The step takes answers from somewhere else.  This is the check on them.
    """

    def insured(person_id, test, month):
        if (known := careers.get(person_id)) is None:
            return Answer(Status.UNSETTLED, "no_record", False)
        rows = {y: row for y, row in known.years.items() if y <= month.year}
        outcome = evaluate_insured_status(
            str(person_id),
            Fraction(1),
            lambda: insured_status(known.person, rows, month, test=test),
        )
        if outcome.unsupported is not None:
            reason = outcome.unsupported.reason.value
            return Answer(Status.UNSETTLED, reason, False)
        return Answer(
            (
                Status.INSURED
                if outcome.result.disability.insured
                else Status.NOT_INSURED
            ),
            "",
            outcome.result.decided_despite_unknowns,
        )

    return insured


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
        (
            "BAD_CELL",
            awards({("female", 18, 69): 1, ("male", False, 69): 1}),
            shares(both(80)),
        ),
        (
            "BAD_CELL",
            awards({**both(1), ("male", np.timedelta64(18, "D"), 69): 1}),
            shares(both(80)),
        ),
        (
            "BAD_CELL",
            awards({**both(1), (pd.NA, 18, 69): 1}),
            shares(both(80)),
        ),
        ("BAD_NUMBER", awards(both(1, -1)), shares(both(80))),
        ("BAD_NUMBER", awards(both(1, math.nan)), shares(both(80))),
        ("BAD_NUMBER", awards(both(1, math.inf)), shares(both(80))),
        ("BAD_NUMBER", awards(both(1, True)), shares(both(80))),
        ("BAD_NUMBER", awards(both(1, np.True_)), shares(both(80))),
        ("BAD_NUMBER", awards(both(1, "8")), shares(both(80))),
        (
            "BAD_NUMBER",
            awards(both(1, np.timedelta64(8, "D"))),
            shares(both(80)),
        ),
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
    with refusal("BAD_LABEL"):
        AwardTable(both(1), *labels)


def test_a_table_of_awards_is_no_table_of_shares():
    """Both have cells, a unit and a source, so either would pass."""
    counted = awards(both(4))
    with refusal("BAD_LABEL"):
        rates_per_insured(invented_rates(), counted, awards(both(800)))
    with refusal("BAD_LABEL"):
        rates_per_insured(invented_rates(), shares(both(80)), counted)


def test_cells_are_a_mapping():
    with refusal("BAD_LABEL"):
        awards([1])
    with refusal("BAD_LABEL"):
        shares([1])


@pytest.mark.parametrize("blank", ["", " ", "\t"])
def test_a_blank_source_is_no_source(blank):
    with refusal("SOURCE_MISSING"):
        AwardTable(
            both(1), Unit.PER_1000, Kind.CHANCE, Base.NOT_ON_ROLLS, blank
        )
    with refusal("SOURCE_MISSING"):
        InsuredShares(both(80), Unit.PERCENT, blank)


def test_a_table_keeps_its_cells_when_the_caller_changes_theirs():
    counted, insured = both(4), both(80)
    table, share = awards(counted), shares(insured)
    counted["female", 18, 69] = insured["female", 18, 69] = 40
    out = rates_per_insured(invented_rates(), table, share)
    assert out.incidence[0, 18:70] == pytest.approx(0.005)


def test_the_order_of_the_cells_changes_neither_result_nor_refusal():
    cells = {
        ("female", 18, 40): 1,
        ("female", 41, 69): 2,
        ("male", 18, 40): 3,
        ("male", 41, 69): 4,
    }
    # The last two have two faults: a repeated age and a negative number.
    faults = {**cells, ("male", 40, 40): 5, ("male", 60, 69): -1}
    results, codes = [], set()
    for order in itertools.permutations(cells.items()):
        out = rates_per_insured(
            invented_rates(), awards(dict(order)), shares(both(80))
        )
        results.append(out.incidence)
    assert all((result == results[0]).all() for result in results)
    assert results[0][1, [40, 41]].tolist() == [0.00375, 0.005]
    for order in itertools.permutations(faults.items()):
        with pytest.raises(InsuredAwardError) as caught:
            rates_per_insured(
                invented_rates(), awards(dict(order)), shares(both(80))
            )
        codes.add(caught.value.code)
    assert codes == {"BAD_NUMBER"}


@pytest.mark.parametrize("percent", [0.9, 1.1, 2.2, 90, np.float32(0.9)])
def test_a_chance_as_high_as_the_share_is_a_chance_of_one(percent):
    """0.9 percent awarded among 9 per 1,000 insured is everybody insured."""
    per_1000 = {0.9: 9, 1.1: 11, 2.2: 22, 90: 900}
    out = rates_per_insured(
        invented_rates(),
        awards(both(percent), Unit.PERCENT),
        shares(both(per_1000[round(float(percent), 6)]), Unit.PER_1000),
    )
    assert (out.incidence[:, 18:70] == 1.0).all()


def test_a_narrow_whole_number_counts_as_any_other():
    out = rates_per_insured(
        invented_rates(),
        awards(both(np.int8(4))),
        shares(both(np.int8(80))),
    )
    assert (out.incidence[:, 18:70] == 0.005).all()


def test_rates_for_insured_people_are_not_todays_table():
    with refusal("RATES_PER_INSURED"):
        todays_table(per_insured())


# --- the full rule, as the check on the answers ---------------------------


CASES = {
    "20-quarters": (career(BORN_1985, FIVE_YEARS), 20, "insured", ""),
    "19-quarters-though-fully-insured": (
        career(BORN_1985, NINETEEN),
        19,
        "not_insured",
        "",
    ),
    "unknown-year": (
        career(BORN_1985, {**FIVE_YEARS, 2019: None}),
        None,
        "unsettled",
        "unknown_earnings_years_decide_status",
    ),
    "36-quarters-before-a-prior-period": (
        career(BORN_1975, PAST_WORK, periods=PAST_PERIOD),
        36,
        "insured",
        "",
    ),
    "prior-periods-unknown": (
        career(BORN_1975, PAST_WORK, provenance=UNKNOWN),
        None,
        "unsettled",
        "unknown_prior_disability_periods_decide_status",
    ),
    "prior-period-declared-as-none": (
        career(BORN_1975, PAST_WORK),
        12,
        "not_insured",
        "",
    ),
    "no-record": (None, None, "unsettled", "no_record"),
}


@pytest.mark.parametrize("case", CASES)
def test_status_in_december_2021_for_an_award_in_2022(case):
    known, quarters, status, reason = CASES[case]
    if quarters is not None:
        result = insured_status(known.person, dict(known.years), DECEMBER)
        assert result.disability.qc_count_lower == quarters
        assert result.disability.qc_count_upper == quarters
        assert result.fully.insured
    frame = sixteen_people().iloc[:1]
    if known is not None:
        frame = frame.assign(birth_year=known.person.birth_date.year)
    log = {}
    step(frame, by_full_rule({9: known}), log)
    row = log[2022].iloc[0]
    assert (row["status"], row["reason"]) == (status, reason)
    assert bool(row["decided_despite_unknowns"]) is False


def test_an_answer_says_that_it_stood_despite_an_unknown_year():
    pay = {**dict.fromkeys(range(2012, 2022), 10_000), 2015: None}
    log = {}
    known = {9: career(BORN_1985, pay)}
    step(sixteen_people().iloc[:2], by_full_rule(known), log)
    assert log[2022]["status"].tolist() == ["insured", "unsettled"]
    assert log[2022]["decided_despite_unknowns"].tolist() == [True, False]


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


def careers_of_sixteen() -> dict:
    careers = dict.fromkeys(range(1, 13), career(BORN_1985, FIVE_YEARS))
    careers[4] = career(BORN_1985, NINETEEN)
    careers[11] = career(BORN_1985, {**FIVE_YEARS, 2019: None})
    return careers


def always(status, reason=""):
    """``insured`` with the same answer for everybody."""
    return lambda person_id, test, month: Answer(status, reason, False)


def step(
    frame,
    insured,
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
        insured=insured,
        weight_column=weight,
        status_log={} if log is None else log,
        outside_log=outside,
    )


def nobody_at_risk(year) -> dict:
    """The step's log of a year without anybody."""
    log = {}
    frame = sixteen_people().iloc[:0]
    step(frame, always(Status.INSURED), log, where=context([], year))
    return log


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

    rule, asked, log = by_full_rule(careers_of_sixteen()), [], {}

    def insured(person_id, test, month):
        asked.append((person_id, test, month))
        return rule(person_id, test, month)

    now = step(frame, insured, log)
    events = by_person(now, "di_event")
    assert {k for k, event in events.items() if event == "award"} == {2, 12}
    assert events[13] == "continuing" and by_person(now, "di_entitled")[13]
    assert events[14] == "conversion" and events[15] == "none"
    # Each once, by the disability test, for December of the year before.
    assert sorted(asked, key=lambda question: question[0]) == [
        (key, InsuredTest.DISABILITY, date(2021, 12, 1))
        for key in (*range(1, 13), 16)
    ]
    assert {type(person_id) for person_id, _, _ in asked} == {int}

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
    assert set(counts["rule"]) == {"insured_in_december_before"}
    assert counts["start_age"].tolist() == [36, 36, 36, 36, pd.NA]
    assert counts["people"].tolist() == [10, 1, 1, 1, 0]
    assert counts["expected_awards"].tolist() == pytest.approx(
        [3.0, 0.3, 0.3, 0.3, 0.0]
    )
    assert counts["awards"].tolist() == [2, 0, 0, 0, 0]


@pytest.mark.parametrize(
    ("rates", "basis", "expected", "awarded"),
    [
        # 13 people at 0.24: 10 insured, 1 not, 2 unsettled.
        (
            invented_rates(),
            "per_population_non_entitled",
            [3.12, 2.4, 0.24, 0.48, 0.0],
            {2},
        ),
        # The same at 0.24 / 0.80.
        (per_insured(), "per_insured", [3.9, 3.0, 0.3, 0.6, 0.0], {2, 12}),
    ],
    ids=["today", "per-insured"],
)
def test_expected_awards_over_everybody_and_over_the_insured(
    rates, basis, expected, awarded
):
    """The step takes either rates as they are and raises nothing."""
    log = {}
    insured = by_full_rule(careers_of_sixteen())
    out = step(sixteen_people(), insured, log, rates=rates)
    assert set(out["person_id"][out["di_event"] == "award"]) == awarded
    assert log[2022]["chance"].tolist() == pytest.approx(
        [expected[0] / 13] * 13
    )
    table = expected_awards(log)
    assert table.columns.tolist() == [
        "year",
        "rule",
        "incidence_basis",
        "everybody",
        "insured",
        "not_insured",
        "unsettled",
        "outside_model",
    ]
    row = table.iloc[0].tolist()
    assert row[:3] == [2022, "insured_in_december_before", basis]
    assert row[3:] == pytest.approx(expected)


def test_expected_awards_by_weight_year_and_newcomer():
    """Weights are ten times the number; 2 and 5 are immigrants."""
    frame = with_newcomers(p2=ENTRY_KIND_IMMIGRANT, p5=ENTRY_KIND_IMMIGRANT)
    log = nobody_at_risk(2021)
    insured = by_full_rule(careers_of_sixteen())
    step(
        frame,
        insured,
        log,
        weight="weight",
        rates=invented_rates(),
        outside={},
    )
    table = expected_awards(log)
    assert table["year"].tolist() == [2021, 2022]
    assert table["incidence_basis"].tolist() == [
        "",
        "per_population_non_entitled",
    ]
    assert table.iloc[0, 3:].tolist() == [0.0] * 5
    # 1 to 12 and 16 weigh 940: 4 is not insured, 11 and 16 are unsettled,
    # 2 and 5 are outside, and 560 are left.
    assert table.iloc[1, 3:].tolist() == pytest.approx(
        [0.24 * weight for weight in (940, 560, 40, 270, 70)]
    )


def test_expected_awards_refuse_rates_on_two_bases_in_one_year():
    log = {}
    step(sixteen_people(), always(Status.INSURED), log)
    log[2022].loc[0, "incidence_basis"] = "per_population_non_entitled"
    with refusal("BAD_LOG"):
        expected_awards(log)


TABLES = (
    award_counts,
    expected_awards,
    lambda log: missed_by_december(log, always(Status.INSURED)),
)


def test_a_person_who_stands_twice_in_a_log_is_refused():
    log = {}
    step(sixteen_people(), always(Status.NOT_INSURED), log)
    log[2022] = pd.concat([log[2022], log[2022].iloc[:1]])
    for table in TABLES:
        with pytest.raises(EntrantDomainError, match="^PERSON_ID_TWICE"):
            table(log)


@pytest.mark.parametrize(
    "answer",
    [
        None,
        True,
        "insured",
        Answer("insured", "", False),
        Answer(Status.OUTSIDE_MODEL, "", False),
        Answer(Status.UNSETTLED, " ", False),
        Answer(Status.UNSETTLED, None, False),
        Answer(Status.INSURED, "some reason", False),
        Answer(Status.INSURED, " ", False),
        Answer(Status.NOT_INSURED, "", None),
    ],
    ids=[
        "nothing",
        "true",
        "text",
        "status-as-text",
        "outside",
        "unsettled-without-a-reason",
        "unsettled-with-none",
        "a-yes-with-a-reason",
        "a-yes-with-a-blank-reason",
        "note-left-out",
    ],
)
def test_an_answer_that_says_too_little_is_refused(answer):
    """Two of thirteen people get it: the refusal counts them."""
    frame = sixteen_people()

    def insured(person_id, test, month):
        if person_id in (3, 8):
            return answer
        return Answer(Status.INSURED, "", False)

    with pytest.raises(InsuredAwardError, match="^BAD_ANSWER: 2 "):
        step(frame, insured)


def test_answers_that_change_the_callers_frame_change_no_award():
    frame, log = sixteen_people(), {}

    def insured(person_id, test, month):
        frame["di_entitled"] = True
        return Answer(Status.INSURED, "", False)

    out = step(frame, insured, log)
    quiet = step(sixteen_people(), always(Status.INSURED))
    assert_frame_equal(out, quiet)
    assert log[2022]["awarded"].sum() == 4


def test_an_error_of_the_answers_stops_the_run():
    def insured(person_id, test, month):
        raise LookupError("no pay for the year")

    log = {}
    with pytest.raises(LookupError, match="no pay"):
        step(sixteen_people(), insured, log)
    assert not log


# --- whom December misses -------------------------------------------------

WORK_IN_2022 = {2022: 10_000}
ENDED_IN_2016 = {
    2011: 10_000,
    2012: 4_000,
    **dict.fromkeys(range(2013, 2017), 10_000),
}


@pytest.mark.parametrize(
    ("pay", "status"),
    [
        # 19 quarters to December, and the 20th from January to March.
        (NINETEEN | WORK_IN_2022, "insured"),
        # 17 to December: 18, 19 and, in July, 20.
        (FIVE_YEARS | {2019: 2_000} | WORK_IN_2022, "insured"),
        # 16 to December: 19 in July.  October comes too late for 2022.
        (FIVE_YEARS | {2019: 0} | WORK_IN_2022, "not_insured"),
        # One in 2011, 3 in 2012 and 16 after it: 20 from the last quarter
        # of 2011 to September 2021, and 19 from 2012 to December.
        (ENDED_IN_2016, "insured"),
        # The yes for August 2021 stands beside months that nobody knows.
        (ENDED_IN_2016 | {2022: None}, "insured"),
        (NINETEEN | {2022: None}, "unsettled"),
        ({}, "not_insured"),
    ],
    ids=[
        "from-january",
        "from-july",
        "from-october",
        "until-september",
        "until-september-then-unknown",
        "perhaps-from-january",
        "never",
    ],
)
def test_whom_december_misses(pay, status):
    insured = by_full_rule({9: career(BORN_1985, pay, 2022)})
    log = {}
    step(sixteen_people().iloc[:1], insured, log)
    assert log[2022]["status"].tolist() == ["not_insured"]
    table = missed_by_december(log, insured).set_index("in_another_month")
    assert table.index.tolist() == ["insured", "unsettled", "not_insured"]
    assert table["people"][status] == 1 and table["people"].sum() == 1


def test_the_missed_are_counted_by_weight():
    """Weights are ten times the number, and the chance is 0.3."""
    frame = sixteen_people().iloc[:6].assign(weight=lambda f: f.person_id * 10)
    pays = {
        9: FIVE_YEARS,  # insured in December, so the rule misses nobody here
        10: NINETEEN | WORK_IN_2022,
        11: NINETEEN | {2022: None},
        12: ENDED_IN_2016,
    }
    insured = by_full_rule(
        {key: career(BORN_1985, pay, 2022) for key, pay in pays.items()}
    )
    log = nobody_at_risk(2021)
    step(frame, insured, log, weight="weight")
    asked = []

    def counted(person_id, test, month):
        asked.append((person_id, test))
        return insured(person_id, test, month)

    table = missed_by_december(log, counted)
    assert table["year"].tolist() == [2021] * 3 + [2022] * 3
    assert set(table["rule"]) == {"insured_in_december_before"}
    assert not table.iloc[:3, 3:].to_numpy(dtype=float).any()
    assert table["people"].tolist()[3:] == [2, 1, 0]
    assert table["weight"].tolist()[3:] == [220.0, 110.0, 0.0]
    assert table["expected_awards"].tolist()[3:] == pytest.approx([66, 33, 0])
    # Only those are asked about whom December calls not insured.
    assert set(asked) == {
        (key, InsuredTest.DISABILITY) for key in (10, 11, 12)
    }


def test_the_unsettled_are_not_asked_about_again():
    """December calls 9 a no and 10 unsettled: only 9 can be missed."""
    log = {}
    unknown = by_full_rule({9: career(BORN_1985, {})})
    step(sixteen_people().iloc[:2], unknown, log)
    assert log[2022]["status"].tolist() == ["not_insured", "unsettled"]
    table = missed_by_december(log, always(Status.INSURED))
    assert table["people"].tolist() == [1, 0, 0]


def test_the_tables_put_the_years_in_order():
    log = {}
    step(sixteen_people(), always(Status.NOT_INSURED), log)
    log |= nobody_at_risk(2021)
    assert list(log) == [2022, 2021]
    for table in TABLES:
        assert table(log)["year"].drop_duplicates().tolist() == [2021, 2022]


def test_one_month_stands_for_its_quarter():
    """The whole rule, in all eleven other months of August to July."""
    rng = np.random.default_rng(4231)
    months = [
        *(date(2021, month, 1) for month in (8, 9, 10, 11)),
        *(date(2022, month, 1) for month in range(1, 8)),
    ]
    found = set()
    for _ in range(12):
        born = date(int(rng.integers(1965, 1997)), 5, 5)
        pay = {
            year: int(rng.choice([0, 2_000, 4_500, 10_000]))
            for year in range(max(born.year + 18, 2009), 2023)
        }
        insured = by_full_rule({9: career(born, pay, 2022)})
        log = {}
        frame = sixteen_people().iloc[:1].assign(birth_year=born.year)
        step(frame, insured, log)
        if log[2022]["status"].tolist() == ["insured"]:
            continue
        yes = any(
            insured(9, InsuredTest.DISABILITY, month).status is Status.INSURED
            for month in months
        )
        table = missed_by_december(log, insured)
        assert table["people"].tolist() == [int(yes), 0, int(not yes)]
        found.add(yes)
    assert found == {True, False}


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
    rule, asked, log, outside = by_full_rule(careers_of_sixteen()), [], {}, {}

    def insured(person_id, test, month):
        asked.append(person_id)
        return rule(person_id, test, month)

    out = step(frame, insured, log, weight="weight", outside=outside)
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
        step(frame, by_full_rule(careers_of_sixteen()))


def test_an_admitted_newcomer_is_asked_like_anybody_else():
    frame = with_newcomers(p2=ENTRY_KIND_IMMIGRANT, p5=ENTRY_KIND_IMMIGRANT)
    frame["admitted_disability"] = frame["person_id"] == 2
    log, outside = {}, {}
    out = step(frame, by_full_rule(careers_of_sixteen()), log, outside=outside)
    status = by_person(log[2022], "status")
    assert (status[2], status[5]) == ("insured", "outside_model")
    assert by_person(out, "di_event")[2] == "award"
    assert outside[2022]["people"].tolist() == [1]


def test_counts_are_by_age_at_the_start_of_the_year():
    frame = sixteen_people()
    frame.loc["row 1", "birth_year"] = 1990
    frame["weight"] = 2.0
    log = {}
    step(frame, by_full_rule({}), log, weight="weight")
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

    born, pay = date(1960, 3, 15), dict.fromkeys(range(1990, 2022), 10_000)
    careers = {
        key: career(born, {} if key in uninsured else pay)
        for key in frame["person_id"]
    }
    out = step(frame, by_full_rule(careers), rates=per_insured(1.0, 100))
    shares = dict.fromkeys((745, 792, 804, 840), Fraction(1, 4))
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
    step(frame, by_full_rule(careers_of_sixteen()), log, weight="weight")
    logged = log[2022]
    assert logged.columns.tolist() == [
        "person_id",
        "sex",
        "start_age",
        "weight",
        "rule",
        "status",
        "reason",
        "decided_despite_unknowns",
        "incidence_basis",
        "chance",
        "awarded",
    ]
    assert set(logged["rule"]) == {INSURED_IN_DECEMBER_BEFORE}
    assert logged["person_id"].tolist() == [*range(9, 13), 16, *range(1, 9)]
    assert (logged["start_age"] == 36).all()
    assert (logged["weight"] == logged["person_id"] * 10.0).all()
    assert logged["chance"].to_numpy() == pytest.approx(0.3)
    row = logged.set_index("person_id")
    assert row["status"][4] == "not_insured"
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
    step(sixteen_people(), by_full_rule({}), log, rates=rates)
    logged = set(zip(log[2022]["sex"], log[2022]["chance"], strict=True))
    assert logged == {("female", 0.2), ("male", 0.5)}


@pytest.mark.parametrize(("lowest", "asked"), [(36, 13), (37, 0)])
def test_nobody_below_the_lowest_award_age_is_asked(lowest, asked):
    today = invented_rates(spec=DIEntitlementSpec(min_award_age=lowest))
    rates = rates_per_insured(today, todays_table(today), shares(both(80)))
    log = {}
    step(sixteen_people(), by_full_rule({}), log, rates=rates)
    assert len(log[2022]) == asked


def test_a_status_that_nobody_has_is_counted_as_zero():
    frame = sixteen_people()
    young = frame[frame["person_id"] == 15]
    log = {}
    step(
        frame[frame["person_id"] == 2], by_full_rule(careers_of_sixteen()), log
    )
    step(
        young.assign(year=2023),
        by_full_rule(careers_of_sixteen()),
        log,
        where=context([15], 2023, 2),
    )
    counts = award_counts(log)
    assert counts["year"].tolist() == [2022] * 4 + [2023] * 4
    assert counts["status"].tolist() == [s.value for s in Status] * 2
    assert counts["people"].tolist() == [1, *[0] * 7]
    assert counts["reason"].tolist() == [""] * 8
    assert counts["start_age"].isna().tolist() == [False, *[True] * 7]
    numbers = counts.iloc[1:, 5:].to_numpy(dtype=float)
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
    step(frame, by_full_rule({}), log, rates=rates, fra=lambda birth_year: 798)
    assert log[2022]["person_id"].tolist() == asked


def test_a_frame_without_people_gives_an_empty_log():
    frame, log = sixteen_people().iloc[:0], {}
    out = step(frame, by_full_rule(careers_of_sixteen()), log)
    assert_frame_equal(out, frame)
    assert log[2022].empty and "awarded" in log[2022]
    # Nor does the engine want the disability columns of nobody.
    bare, again = frame.drop(columns=list(DI_STATE_COLUMNS)), {}
    assert_frame_equal(step(bare, always(Status.INSURED), again), bare)
    assert_frame_equal(again[2022], log[2022])


@pytest.mark.parametrize("weights", [-1.0, math.nan, math.inf, True], ids=str)
def test_weights_that_are_refused(weights):
    frame = sixteen_people().assign(weight=weights)
    with refusal("BAD_NUMBER"):
        step(frame, by_full_rule(careers_of_sixteen()), weight="weight")


def test_a_refused_weight_is_counted_and_not_printed():
    frame = sixteen_people().assign(weight=1.0)
    frame.loc[["row 3", "row 9"], "weight"] = -12345.5
    with pytest.raises(InsuredAwardError, match="^BAD_NUMBER: 2 ") as caught:
        step(frame, by_full_rule(careers_of_sixteen()), weight="weight")
    assert "12345" not in str(caught.value)


def test_a_weight_column_that_is_not_there_is_refused():
    with refusal("WEIGHT_COLUMN_MISSING"):
        step(sixteen_people(), by_full_rule({}), weight="weight")


def test_one_year_has_one_log():
    """A second call would replace the counts of the first."""
    frame, log, outside = sixteen_people(), {}, {}
    insured = by_full_rule(careers_of_sixteen())
    step(frame, insured, log, outside=outside)
    with refusal("YEAR_TWICE"):
        step(frame.iloc[:3], insured, log, outside=outside)
    assert len(log[2022]) == 13


def no_answer(person_id):
    return None


def no_pay(person_id):
    raise LookupError("no pay for the year")


@pytest.mark.parametrize(
    ("fault", "error"),
    [(no_answer, "^BAD_ANSWER: 1 "), (no_pay, "^no pay")],
    ids=["no-answer", "error"],
)
def test_a_refused_call_made_again_counts_each_person_once(fault, error):
    """2 and 5 are immigrants, and the first call stops at person 3."""
    frame = with_newcomers(p2=ENTRY_KIND_IMMIGRANT, p5=ENTRY_KIND_IMMIGRANT)
    rule, log, outside = by_full_rule(careers_of_sixteen()), {}, {}

    def unready(person_id, test, month):
        return (
            fault(person_id)
            if person_id == 3
            else rule(person_id, test, month)
        )

    with pytest.raises((InsuredAwardError, LookupError), match=error):
        step(frame, unready, log, weight="weight", outside=outside)
    assert not log and not outside

    step(frame, rule, log, weight="weight", outside=outside)
    assert outside[2022].to_dict("list") == {
        "start_age": [36, 36],
        "sex": ["female", "male"],
        "people": [1, 1],
        "weight": [50.0, 20.0],
    }
    counts = award_counts(log).groupby("status")["people"].sum()
    # 1 to 12 and 16 are at risk, and 2 and 5 of them are outside.
    assert counts.sum() == 13 and counts["outside_model"] == 2


def test_the_outside_log_keeps_the_other_rows_of_the_year():
    """Three people of 50 were counted there before, by somebody else."""
    frame = with_newcomers(p2=ENTRY_KIND_IMMIGRANT)
    earlier = pd.DataFrame(
        {"start_age": [50], "sex": ["male"], "people": [3], "weight": [7.0]}
    )
    outside = {2021: earlier, 2022: earlier.copy()}
    with refusal("BAD_ANSWER"):
        step(frame, always(Status.OUTSIDE_MODEL), outside=outside)
    assert_frame_equal(outside[2022], earlier)

    log = {}
    step(frame, always(Status.INSURED), log, outside=outside)
    assert outside[2022]["people"].tolist() == [3, 1]
    assert outside[2022]["weight"].tolist() == [7.0, 20.0]
    assert_frame_equal(outside[2021], earlier)
    # Neither does a call without anybody take them away.
    step(frame.iloc[:0], always(Status.INSURED), outside=outside)
    assert outside[2022]["people"].tolist() == [3, 1]


def test_a_step_without_a_status_log_is_refused():
    with refusal("STATUS_LOG_MISSING"):
        apply_insured_di_entitlement(
            sixteen_people(),
            context(range(1, 17)),
            unused_rng(),
            rates=per_insured(),
            fra_schedule=fra_67,
            insured=always(Status.INSURED),
            weight_column=None,
            status_log=None,
            outside_log=None,
        )


@pytest.mark.parametrize("year", [2022.5, 2022.0, "2022", True, None], ids=str)
def test_a_year_that_is_no_whole_number_is_refused(year):
    frame = sixteen_people()
    where = context(frame["person_id"], year)
    with refusal("BAD_YEAR"):
        step(frame, by_full_rule({}), where=where)
    where = context(frame["person_id"], np.int16(2022))
    log = {}
    step(frame, by_full_rule({}), log, where=where)
    assert list(log) == [2022] and type(list(log)[0]) is int


def test_the_order_of_the_rows_changes_no_count():
    frame = sixteen_people().assign(weight=np.linspace(0.1, 1.7, 16) / 3)
    frame.loc[["row 1", "row 2", "row 3"], "birth_year"] = 1990
    results = []

    def insured(person_id, test, month):
        if person_id % 4 == 0:
            return Answer(Status.UNSETTLED, "invented", False)
        return Answer(Status.INSURED, "", False)

    for seed in range(30):
        log = {}
        step(
            frame.sample(frac=1, random_state=seed),
            insured,
            log,
            weight="weight",
        )
        results.append(award_counts(log))
    for result in results[1:]:
        assert_frame_equal(result, results[0], check_exact=True)


@pytest.mark.parametrize(
    "schedule",
    [lambda ask: ask, lambda ask: SimpleNamespace(fra_months=ask)],
    ids=["function", "object"],
)
def test_the_retirement_age_schedule_is_asked_once_for_a_birth_year(schedule):
    """A schedule that changes its mind would take awards away again."""
    asked = []

    def fickle(birth_year):
        asked.append(birth_year)
        return 804 if asked.count(birth_year) == 1 else 744

    frame = sixteen_people().iloc[:4].assign(birth_year=1957)
    log = {}
    out = step(
        frame,
        always(Status.INSURED),
        log,
        rates=per_insured(0.8, 80),
        fra=schedule(fickle),
    )
    assert asked == [1957]
    assert log[2022]["awarded"].tolist() == [True] * 4
    assert (out["di_event"] == "award").all()


@pytest.mark.parametrize(
    ("code", "change"),
    [
        ("BAD_LOG", lambda log: {2022: log.assign(status="Insured")}),
        ("BAD_LOG", lambda log: {2022: log.drop(columns="chance")}),
        (
            "BAD_LOG",
            lambda log: {2022: pd.concat([log, log[["reason"]]], axis=1)},
        ),
        # What an empty reason becomes in a file that is read again.
        ("BAD_LOG", lambda log: {2022: log.assign(reason=np.nan)}),
        ("BAD_LOG", lambda log: {2022: log.assign(chance=np.nan)}),
        ("BAD_LOG", lambda log: {2022: log.assign(weight="1")}),
        ("BAD_LOG", lambda log: {2022: log.to_dict("list")}),
        # Text for a no counts as a yes: 13 awards, and none was made.
        ("BAD_LOG", lambda log: {2022: log.assign(awarded="False")}),
        ("BAD_LOG", lambda log: {2022: log.assign(start_age=36.5)}),
        ("BAD_LOG", lambda log: {2022: log.assign(chance=30)}),
        ("BAD_LOG", lambda log: {2022: log.assign(rule="insured_in_june")}),
        ("BAD_LOG", lambda log: {2022: log.assign(reason=[1] + [""] * 12)}),
        (
            "BAD_LOG",
            lambda log: {2022: log.assign(incidence_basis=[1] + ["x"] * 12)},
        ),
        ("BAD_LOG", lambda log: {2022: log.assign(status=[["insured"]] * 13)}),
        ("BAD_YEAR", lambda log: {"2022": log}),
        ("BAD_YEAR", lambda log: {True: log}),
    ],
    ids=[
        "status",
        "column",
        "column-twice",
        "reason",
        "chance",
        "weight",
        "no-table",
        "award-as-text",
        "age",
        "chance-in-percent",
        "rule",
        "reason-as-number",
        "basis-as-number",
        "status-as-list",
        "year-as-text",
        "year-true",
    ],
)
def test_a_log_that_the_step_did_not_write_is_refused(code, change):
    log = {}
    step(sixteen_people(), always(Status.NOT_INSURED), log)
    changed = change(log[2022])
    for table in TABLES:
        with refusal(code):
            table(changed)


def test_counts_of_no_year_have_the_same_kinds_of_column():
    log = {}
    step(sixteen_people(), by_full_rule({}), log)
    empty = award_counts({})
    assert empty.empty
    assert empty.dtypes.to_dict() == award_counts(log).dtypes.to_dict()


def test_the_step_refuses_draws_that_go_by_row():
    frame = sixteen_people()
    where = replace(context(frame["person_id"]), rng_registry=None)
    with refusal("NO_PERSON_STREAMS"):
        step(frame, by_full_rule(careers_of_sixteen()), where=where)


def recovered_person() -> pd.DataFrame:
    """One person, born in 1975, whose benefit ended in 2020."""
    frame = sixteen_people().iloc[:1].assign(birth_year=1975)
    frame["di_award_year"] = pd.array([2015], dtype="Int64")
    frame["di_award_age"] = pd.array([40], dtype="Int64")
    frame["di_recovery_year"] = pd.array([2020], dtype="Int64")
    return frame


@pytest.mark.parametrize(
    ("facts", "status"),
    [
        ({"periods": PAST_PERIOD}, "insured"),
        ({"provenance": UNKNOWN}, "unsettled"),
        ({}, "not_insured"),
    ],
    ids=["period-given", "periods-unknown", "period-left-out"],
)
def test_a_recovered_persons_answer_hangs_on_the_earlier_period(facts, status):
    """36 quarters with the period, 12 without it.

    The step sees the recovery, but not whether the answer knows of it.
    """
    log = {}
    known = {9: career(BORN_1975, PAST_WORK, **facts)}
    step(recovered_person(), by_full_rule(known), log)
    assert log[2022]["status"].tolist() == [status]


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


def full_career(birth_year, birth_month) -> Career:
    """Four quarters in each year from 1978, prior periods unknown."""
    years = {
        y: (
            CoverageYear(OBSERVED, quarterly_wages=(Fraction(0),) * 4)
            if y < 1978
            else CoverageYear(OBSERVED, qc_count=4)
        )
        for y in range(birth_year, LAST_YEAR)
    }
    who = person(date(birth_year, birth_month, 15), provenance=UNKNOWN)
    return Career(who, years)


def births_of(frame) -> dict:
    """Birth year and month by person."""
    rows = frame[["person_id", "birth_year", "birth_month"]]
    return {
        key: (year, month) for key, year, month in rows.to_numpy().tolist()
    }


def test_with_everybody_insured_three_years_are_todays():
    today = invented_rates(0.24, 0.3)
    everybody = InsuredShares(both(1), Unit.PER_PERSON, "invented shares")
    rates = rates_per_insured(today, todays_table(today), everybody)
    old = new = opening_frame(20261224)
    insured = by_full_rule(
        {key: full_career(*birth) for key, birth in births_of(old).items()}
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
            insured,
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


def mixed_career(seed, person_id, birth_year, birth_month) -> Career | None:
    """An invented career: full, empty, with unknown pay, or none at all."""
    kind = np.random.default_rng((seed, person_id)).integers(4)
    if kind == 3:
        return None
    full = full_career(birth_year, birth_month)
    if kind == 0:
        return full
    empty = (
        CoverageYear(OBSERVED, qc_count=0)
        if kind == 1
        else CoverageYear(UNKNOWN)
    )
    years = {y: row if y < 1978 else empty for y, row in full.years.items()}
    return replace(full, years=years)


def mixed_careers(seed, frame) -> dict:
    return {
        key: mixed_career(seed, key, *birth)
        for key, birth in births_of(frame).items()
    }


@pytest.fixture(scope="module")
def projection():
    """Three years of the step: the slices and the log."""
    seed = 7
    slices, log = [opening_frame(seed)], {}
    rates = per_insured(0.4, 80, 0.3)
    insured = by_full_rule(mixed_careers(seed, slices[0]))
    for year in range(FIRST_YEAR, LAST_YEAR + 1):
        frame = next_year(slices[-1], year)
        slices.append(
            step(
                frame,
                insured,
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
    expected = expected_awards(log).set_index("year")
    assert expected["everybody"].tolist() == pytest.approx(
        counts["expected_awards"].tolist()
    )
    parts = expected[[status.value for status in Status]]
    assert parts.sum(axis=1).tolist() == pytest.approx(
        expected["everybody"].tolist()
    )


def test_another_record_for_one_person_changes_no_other_row():
    frame = next_year(opening_frame(7), FIRST_YEAR)
    where = year_context(frame, FIRST_YEAR)
    careers = mixed_careers(7, frame)
    births = births_of(frame)

    def run(changed):
        insured = by_full_rule(careers | changed)
        log = {}
        # At a chance of 1 the status alone decides who is awarded.
        rates = per_insured(0.8, 80)
        out = step(frame, insured, log, where=where, rates=rates)
        return out, log[FIRST_YEAR]

    first, logged = run({})
    for key, status in list(by_person(logged, "status").items())[:6]:
        other_career = (
            None if status == "insured" else full_career(*births[key])
        )
        out, log = run({key: other_career})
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
    known = {key: career(*facts) for key, facts in careers.items()}
    out = step(frame, by_full_rule(known), log)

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
    out = step(frame, by_full_rule(careers_of_sixteen()))
    assert out.columns.tolist() == frame.columns.tolist()
    kept = [name for name in frame if name not in DI_STATE_COLUMNS]
    assert_frame_equal(out[kept], frame[kept])
