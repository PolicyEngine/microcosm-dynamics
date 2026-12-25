"""Records of immigrants and newborns, on invented people only.

Pay is $10,000 a year from entry, which gives four quarters of coverage a year
or two by June. The people below carry names so that a failure names its rule.
"""

import calendar
from collections import Counter
from dataclasses import FrozenInstanceError, replace
from datetime import date
from fractions import Fraction
from random import Random
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from populace_dynamics.engine.entrant_domains import (
    materialize_births_with_provenance,
)
from populace_dynamics.engine.entrant_schedule import build_entrant_schedule
from populace_dynamics.engine.loop import SyntheticPersonIdAllocator
from populace_dynamics.open_population.entrant_histories import (
    Entrant,
    EntrantHistoryRefused,
    ask,
    compare,
    dates_in,
    domains,
    entrants_from_roster,
    open_record,
)
from populace_dynamics.open_population.errors import OpenPopulationError
from populace_dynamics.track_b.insured_status import (
    CoverageYear,
    DisabilityPeriod,
    EarningsProvenance,
    InsuredTest,
)

FULLY = InsuredTest.FULLY
CURRENTLY = InsuredTest.CURRENTLY
DISABILITY = InsuredTest.DISABILITY
EACH_TEST = (FULLY, CURRENTLY, DISABILITY)

IMMIGRANT, BIRTH = "immigrant_cohort", "maternal_birth"
JUNE_2020, JUNE_2022 = date(2020, 6, 1), date(2022, 6, 1)
JUNE_2027, JUNE_2035 = date(2027, 6, 1), date(2035, 6, 1)
ZERO = "invented_no_covered_pay_before_entry"
EARNINGS = "unknown_earnings_years_decide_status"
PERIODS = "unknown_prior_disability_periods_decide_status"
SSN = "sspa211_applicability_unknown"


def wages(first, last, amount=10_000):
    """The same covered pay in each year from ``first`` to ``last``."""
    return {
        year: CoverageYear(EarningsProvenance.OBSERVED, wages=Fraction(amount))
        for year in range(first, last + 1)
    }


def immigrant(person_id, weight, entry_year, citizenship, **facts):
    """Somebody born on 2 February 1980 and asked in June 2020, by default."""
    return Entrant(
        **{
            "person_id": person_id,
            "weight": weight,
            "entry_kind": IMMIGRANT,
            "entry_year": entry_year,
            "birth_dates": (date(1980, 2, 2),),
            "citizenship": citizenship,
            "disability_periods": None,
            "blind": None,
            "pay": wages(entry_year, 2027),
            "months": {FULLY: (JUNE_2020,)},
            **facts,
        }
    )


ANA = immigrant(1, 1, 2015, "naturalized")
BEN = immigrant(2, 2, 2017, "naturalized")
CARO = immigrant(3, 4, 2020, "naturalized")
DEV = immigrant(4, 8, 2015, "not_a_citizen")
ELI = immigrant(5, 16, 2020, "not_a_citizen")
FAY = Entrant(
    person_id=6,
    weight=32,
    entry_kind=BIRTH,
    entry_year=2000,
    birth_dates=(date(2000, 2, 2),),
    citizenship="citizen_by_birth",
    disability_periods=(),
    blind=None,
    pay={**wages(2000, 2024, 0), **wages(2025, 2027)},
    months={FULLY: (JUNE_2027,), DISABILITY: (JUNE_2027,)},
)
GUS = immigrant(
    7,
    64,
    2016,
    "naturalized",
    birth_dates=dates_in(1980),
    disability_periods=(),
)
SEVEN = (ANA, BEN, CARO, DEV, ELI, FAY, GUS)


def both(entrant, test=FULLY, month=JUNE_2020):
    """State and reason with the years before entry unknown, then zero."""
    return tuple(
        (answer.state, answer.reason)
        for answer in (
            ask(entrant, test, month, zero_id=None),
            ask(entrant, test, month, zero_id=ZERO),
        )
    )


# The people of the two tables, one rule each


def test_ana_has_enough_quarters_either_way():
    assert both(ANA) == (("insured", None), ("insured", None))
    decision = ask(ANA, FULLY, JUNE_2020, zero_id=None).outcomes[0].result
    assert decision.fully.required == 18
    assert decision.unknown_years == tuple(range(1980, 2015))


def test_ben_may_have_had_an_earlier_disability_under_zero_too():
    assert both(BEN) == (("refused", EARNINGS), ("refused", PERIODS))
    known = replace(BEN, disability_periods=())
    assert both(known) == (("refused", EARNINGS), ("not_insured", None))


def test_caro_has_unknown_years_not_zeros():
    assert both(CARO) == (("refused", EARNINGS), ("not_insured", None))


def test_caro_is_currently_insured_on_recent_pay_alone():
    later = replace(CARO, months={CURRENTLY: (JUNE_2022,)})
    assert both(later, CURRENTLY, JUNE_2022) == (("insured", None),) * 2


def test_dev_may_have_got_a_number_too_late():
    assert both(DEV) == (("refused", SSN), ("refused", SSN))


def test_eli_lacks_the_quarters_whenever_he_got_his_number():
    assert both(ELI) == (("refused", EARNINGS), ("not_insured", None))


def test_unknown_citizenship_refuses_where_the_quarters_suffice():
    ana, caro = (replace(one, citizenship=None) for one in (ANA, CARO))
    assert both(ana) == (("refused", SSN), ("refused", SSN))
    assert both(caro) == (("refused", EARNINGS), ("not_insured", None))


def test_fay_is_disability_insured_only_if_blind():
    assert both(FAY, FULLY, JUNE_2027) == (("insured", None),) * 2
    unknown = ("refused", "statutory_blindness_unknown")
    assert both(FAY, DISABILITY, JUNE_2027) == (unknown, unknown)
    for blind, state in ((False, "not_insured"), (True, "insured")):
        known = replace(FAY, blind=blind)
        assert both(known, DISABILITY, JUNE_2027) == ((state, None),) * 2
    fully, disability = (
        ask(FAY, test, JUNE_2027, zero_id=None) for test in (FULLY, DISABILITY)
    )
    assert len(fully.outcomes) == 1
    assert fully.outcomes[0].result.fully.required == 6
    assert [
        (one.result.disability.rule, one.result.disability.insured)
        for one in disability.outcomes
    ] == [("under31_special", False), ("blindness_fully_only", True)]
    assert disability.outcomes[0].result.disability.required == 12
    assert disability.outcomes[0].result.disability.qc_count_upper == 10


def test_gus_needs_a_quarter_more_if_born_on_new_year_s_day():
    assert both(GUS) == (
        ("refused", EARNINGS),
        ("refused", "birth_date_unknown"),
    )
    answer = ask(GUS, FULLY, JUNE_2020, zero_id=ZERO)
    assert [one.result.fully.required for one in answer.outcomes] == [
        19,
        *[18] * 23,
    ]
    assert [one.key for one in answer.outcomes] == ["7"] * 24
    assert {one.weight for one in answer.outcomes} == {Fraction(64)}
    refused = ask(GUS, FULLY, JUNE_2020, zero_id=None)
    assert [one.supported for one in refused.outcomes] == [
        False,
        *[True] * 23,
    ]


def test_gus_is_insured_two_years_later_whatever_his_birthday():
    later = replace(GUS, months={FULLY: (JUNE_2022,)})
    assert both(later, FULLY, JUNE_2022) == (("insured", None),) * 2
    answers = compare((later,), (FULLY,), zero_id=ZERO).answers
    assert answers["decided_despite_unknowns"].tolist() == [True, True]
    one_day = replace(later, birth_dates=(date(1980, 2, 2),))
    answers = compare((one_day,), (FULLY,), zero_id=ZERO).answers
    assert answers["decided_despite_unknowns"].tolist() == [True, False]


@pytest.mark.parametrize(
    ("amount", "state"), ((0, "not_insured"), (10_000, "insured"))
)
def test_two_answers_that_agree_still_leave_a_question_open(amount, state):
    """Nobody knows whether she's blind, and both answers are the same."""
    fay = replace(
        FAY,
        pay={**wages(2000, 2016, 0), **wages(2017, 2027, amount)},
        months={DISABILITY: (JUNE_2027,)},
    )
    for zero_id in (None, ZERO):
        answer = ask(fay, DISABILITY, JUNE_2027, zero_id=zero_id)
        assert (answer.state, len(answer.outcomes)) == (state, 2)
        # No single answer rests on anything unknown.
        assert not any(
            one.result.decided_despite_unknowns for one in answer.outcomes
        )
    flags = compare((fay,), (DISABILITY,), zero_id=ZERO).answers
    assert flags["decided_despite_unknowns"].tolist() == [True, True]
    known = compare((replace(fay, blind=True),), (DISABILITY,), zero_id=ZERO)
    assert known.answers["decided_despite_unknowns"].tolist() == [False] * 2


def test_a_quarter_counts_for_the_year_as_a_whole():
    """A year's pay counts in June, even if it's all earned in autumn."""
    enough = replace(
        ANA,
        disability_periods=(),
        pay={**wages(2015, 2019, 0), **wages(2015, 2018), **wages(2020, 2020)},
    )
    assert both(enough)[1] == ("insured", None)
    # The caller leaves out what isn't earned by June.
    pay = {**enough.pay, **wages(2020, 2020, 0)}
    assert both(replace(enough, pay=pay))[1] == ("not_insured", None)


def test_the_first_refusal_gives_the_reason():
    """Ten quarters suffice if he is blind, but then his number matters."""
    ivo = immigrant(
        9,
        1,
        2025,
        "not_a_citizen",
        birth_dates=(date(2000, 2, 2),),
        disability_periods=(),
        months={DISABILITY: (JUNE_2027,)},
    )
    assert both(ivo, DISABILITY, JUNE_2027) == (
        ("refused", EARNINGS),
        ("refused", SSN),
    )
    unknown = ask(ivo, DISABILITY, JUNE_2027, zero_id=None).outcomes
    reasons = [one.unsupported.reason.value for one in unknown]
    assert reasons == [EARNINGS, SSN]
    zero = ask(ivo, DISABILITY, JUNE_2027, zero_id=ZERO).outcomes
    assert [one.supported for one in zero] == [True, False]


def test_dates_come_before_blindness_when_both_decide():
    """Eleven quarters are half of 23 since reaching 21, not half of 24."""
    pay = {
        **wages(2000, 2023, 0),
        2024: CoverageYear(EarningsProvenance.OBSERVED, qc_count=1),
        **wages(2025, 2027),
    }
    some_day = replace(FAY, birth_dates=dates_in(2000), pay=pay)
    reason = ("refused", "birth_date_unknown")
    assert both(some_day, DISABILITY, JUNE_2027) == (reason, reason)
    outcomes = ask(some_day, DISABILITY, JUNE_2027, zero_id=ZERO).outcomes
    rules = [one.result.disability.rule for one in outcomes]
    assert rules == ["under31_special", "blindness_fully_only"] * 24
    assert [one.result.disability.insured for one in outcomes[::2]] == [
        *[False] * 13,
        *[True] * 11,
    ]
    assert all(one.result.disability.insured for one in outcomes[1::2])


@pytest.mark.parametrize("zero_id", (None, ZERO))
def test_hana_needs_quarters_counted_by_the_projection(zero_id):
    hana = immigrant(
        8,
        1,
        2035,
        "naturalized",
        birth_dates=(date(2005, 2, 2),),
        pay={2035: CoverageYear(EarningsProvenance.OBSERVED, qc_count=4)},
        months={FULLY: (JUNE_2035,)},
    )
    answer = ask(hana, FULLY, JUNE_2035, zero_id=zero_id)
    assert (answer.state, answer.reason) == (
        ("refused", EARNINGS) if zero_id is None else ("not_insured", None)
    )
    paid = replace(hana, pay=wages(2035, 2035))
    answer = ask(paid, FULLY, JUNE_2035, zero_id=zero_id)
    assert (answer.state, answer.reason) == (
        "refused",
        "qc_amount_year_unsupported",
    )


# Birth dates and the record


def test_two_days_a_month_stand_for_every_day():
    assert dates_in(1980)[:3] == (
        date(1980, 1, 1),
        date(1980, 1, 2),
        date(1980, 2, 1),
    )
    assert len(set(dates_in(1980))) == 24
    young = immigrant(
        9,
        1,
        2022,
        "naturalized",
        birth_dates=dates_in(1999),
        disability_periods=(),
        blind=False,
        pay={**wages(2022, 2023, 0), **wages(2024, 2027)},
        months={DISABILITY: (date(2026, 12, 1),)},
    )
    for entrant, test, month, turning in (
        (GUS, FULLY, JUNE_2020, 1),
        (young, DISABILITY, date(2026, 12, 1), 7),
    ):
        year = entrant.birth_dates[0].year
        states = set()
        for number in range(1, 13):
            last = calendar.monthrange(year, number)[1]
            replies = {
                day: ask(
                    replace(
                        entrant,
                        birth_dates=(date(year, number, day),),
                        months={test: (month,)},
                    ),
                    test,
                    month,
                    zero_id=ZERO,
                ).state
                for day in (1, 2, 3, 15, last)
            }
            assert {replies[day] for day in (2, 3, 15, last)} == {replies[2]}
            assert (replies[1] != replies[2]) == (number == turning)
            states |= set(replies.values())
        assert states == {"insured", "not_insured"}


def test_the_record_runs_from_birth_to_the_last_needed_year():
    ana = replace(
        ANA,
        birth_dates=(date(1975, 2, 2),),
        pay={2015: wages(2015, 2015)[2015], **wages(2017, 2027)},
        months={FULLY: (JUNE_2020,), DISABILITY: (date(2018, 3, 1),)},
    )
    unknown = CoverageYear(EarningsProvenance.UNKNOWN)
    paid = wages(2015, 2020)
    record = open_record(ana, zero_id=None)
    assert type(record) is dict
    assert list(record) == list(range(1975, 2021))
    assert {record[year] for year in range(1975, 2015)} == {unknown}
    assert record[2015] == paid[2015]
    assert record[2016] == unknown
    assert all(record[year] == paid[year] for year in range(2017, 2021))

    zeros = open_record(ana, zero_id=ZERO)
    filled = EarningsProvenance.CONVENTION_FILLED
    for year in range(1975, 2015):
        amounts = (
            {"quarterly_wages": (Fraction(0),) * 4}
            if year < 1978
            else {"qc_count": 0}
        )
        assert zeros[year] == CoverageYear(
            filled, convention_id=ZERO, **amounts
        )
    assert {year: zeros[year] for year in range(2015, 2021)} == {
        year: record[year] for year in range(2015, 2021)
    }


def test_a_record_opens_no_earlier_than_1937():
    old = replace(ANA, birth_dates=(date(1930, 2, 2),))
    assert min(open_record(old, zero_id=ZERO)) == 1937
    assert both(old) == (
        ("refused", "simplified_pre1951_unsupported"),
        ("refused", PERIODS),
    )


# Whole groups


def test_zero_settles_two_more_of_the_seven():
    comparison = compare(SEVEN, (FULLY, DISABILITY), zero_id=ZERO)
    assert comparison.zero_id == ZERO
    with pytest.raises(FrozenInstanceError):
        comparison.zero_id = "another"
    people = comparison.people
    fully = people[people["test"] == "fully"].to_dict("records")
    settled, refused = ("settled", None), "refused"
    assert {
        row["person_id"]: (
            (row["unknown"], row["unknown_reason"]),
            (row["zero"], row["zero_reason"]),
        )
        for row in fully
    } == {
        1: (settled, settled),
        2: ((refused, EARNINGS), (refused, PERIODS)),
        3: ((refused, EARNINGS), settled),
        4: ((refused, SSN), (refused, SSN)),
        5: ((refused, EARNINGS), settled),
        6: (settled, settled),
        7: ((refused, EARNINGS), (refused, "birth_date_unknown")),
    }
    disability = people[people["test"] == "disability"].set_index("person_id")
    assert disability["unknown"].tolist() == ["not_asked"] * 5 + [
        "refused",
        "not_asked",
    ]
    assert disability["unknown_reason"].tolist()[:5] == [None] * 5

    counts = comparison.counts[comparison.counts["test"] == "fully"]
    assert (counts["people"].sum(), counts["weight"].sum()) == (7, 127)
    for way, number, weight in (("unknown", 2, 33), ("zero", 4, 53)):
        rows = counts[counts[way] == "settled"]
        assert (rows["people"].sum(), rows["weight"].sum()) == (number, weight)
    births = counts[counts["entry_kind"] == BIRTH]
    assert births["weight"].tolist() == [32.0]
    counts = comparison.counts[comparison.counts["test"] == "disability"]
    assert (counts["people"].sum(), counts["weight"].sum()) == (7, 127)


def test_ben_counts_as_refused_though_one_month_is_answered():
    months = {FULLY: (JUNE_2022, JUNE_2020, JUNE_2022)}
    ben = replace(BEN, months=months)
    assert ben.months[FULLY] == (JUNE_2020, JUNE_2022)
    comparison = compare((ben,), (FULLY,), zero_id=ZERO)
    answers = comparison.answers
    assert list(answers["month"]) == [JUNE_2020] * 2 + [JUNE_2022] * 2
    assert list(answers["convention"]) == ["unknown", "zero"] * 2
    assert list(answers["state"]) == ["refused"] * 2 + ["insured"] * 2
    assert list(answers["reason"]) == [EARNINGS, PERIODS, None, None]
    assert answers["decided_despite_unknowns"].isna().tolist() == [
        True,
        True,
        False,
        False,
    ]
    person = comparison.people.iloc[0]
    assert (person["unknown"], person["unknown_reason"]) == (
        "refused",
        EARNINGS,
    )
    assert (person["zero"], person["zero_reason"]) == ("refused", PERIODS)

    frame = roster_row(2)
    for month, state in ((JUNE_2020, "excluded"), (JUNE_2022, "insured")):
        for convention in ("unknown", "zero"):
            row = domains(frame, comparison, month, convention=convention)
            assert row.to_dict("records") == [
                {
                    "person_id": 2,
                    "claiming": state,
                    "disability": "excluded",
                    "convention": convention,
                }
            ]

    later = compare(
        (replace(BEN, months={FULLY: (JUNE_2022,)}),), (FULLY,), zero_id=ZERO
    )
    assert later.people[["unknown", "zero"]].values.tolist() == [
        ["settled", "settled"]
    ]


def test_the_first_refused_month_gives_the_reason():
    """Fourteen quarters are too few; at 22 of 20 the number matters."""
    eva = immigrant(
        9,
        1,
        2017,
        "not_a_citizen",
        disability_periods=(),
        months={FULLY: (JUNE_2020, JUNE_2022)},
    )
    comparison = compare((eva,), (FULLY,), zero_id=ZERO)
    reasons = comparison.answers["reason"].tolist()
    assert reasons == [EARNINGS, None, SSN, SSN]
    person = comparison.people.iloc[0]
    assert (person["unknown_reason"], person["zero_reason"]) == (EARNINGS, SSN)


def test_domains_take_the_answers_of_their_own_convention():
    comparison = compare((CARO,), (FULLY,), zero_id=ZERO)
    for way, state in (("unknown", "excluded"), ("zero", "not_insured")):
        table = domains(roster_row(3), comparison, JUNE_2020, convention=way)
        assert table["claiming"].tolist() == [state]


def test_current_insurance_gives_no_answer_on_full_insurance():
    """Caro is currently insured in 2022, and nobody asked the other test."""
    caro = replace(CARO, months={CURRENTLY: (JUNE_2022,)})
    comparison = compare((caro,), EACH_TEST, zero_id=ZERO)
    assert comparison.answers["state"].tolist() == ["insured"] * 2
    for way in ("unknown", "zero"):
        table = domains(roster_row(3), comparison, JUNE_2022, convention=way)
        assert table.values.tolist() == [[3, "excluded", "excluded", way]]


def test_domains_hold_each_entrant_and_no_incumbent():
    frame = pd.concat(
        [
            roster_row(3),
            roster_row(6, entry_kind=BIRTH),
            roster_row(9),
            roster_row(10, entry_kind="incumbent"),
            roster_row(11, entry_kind=None),
        ]
    )
    fay = replace(
        FAY,
        blind=False,
        months={FULLY: (JUNE_2027,), DISABILITY: (JUNE_2027,)},
    )
    caro = replace(CARO, months={FULLY: (JUNE_2020, JUNE_2027)})
    comparison = compare((fay, caro), (FULLY, DISABILITY), zero_id=ZERO)
    table = domains(frame, comparison, JUNE_2027, convention="zero")
    assert table.values.tolist() == [
        [3, "insured", "excluded", "zero"],
        [6, "insured", "not_insured", "zero"],
        [9, "excluded", "excluded", "zero"],
    ]
    earlier = domains(frame, comparison, JUNE_2020, convention="zero")
    assert earlier["claiming"].tolist() == [
        "not_insured",
        "excluded",
        "excluded",
    ]
    nobody = compare((), (FULLY,), zero_id=ZERO)
    assert nobody.counts.empty and nobody.people.empty
    empty = domains(frame, nobody, JUNE_2027, convention="unknown")
    assert empty["claiming"].tolist() == ["excluded"] * 3


# From a roster


def roster_row(person_id, **columns):
    """One invented roster row of an immigrant who entered in 2015."""
    return pd.DataFrame(
        [
            {
                "person_id": person_id,
                "year": 2015,
                "age": 35,
                "sex": "female",
                "birth_year": 1980,
                "weight": 2.5,
                "entry_kind": IMMIGRANT,
                "entry_year": 2015,
                **columns,
            }
        ]
    )


def scheduled(allocator):
    """The joined frames of a schedule with one donor, aged 34 on entry."""
    donor = pd.DataFrame(
        {
            "person_id": [1],
            "weight": [700.0],
            "entry_age": [34],
            "is_female": [True],
            "source_year": [2014],
            "peinusyr": [28],
            "prcitshp": [4],
            "penatvty": [303],
            "foreign_born": [True],
        }
    )
    schedule = build_entrant_schedule(
        donor, {2015: 0.0025, 2016: 0.002}, allocator=allocator
    )
    return pd.concat(schedule.frames.values())


def test_entrants_come_from_a_schedule_and_from_births():
    allocator = SyntheticPersonIdAllocator(9_000_000)
    frame = pd.concat(
        [scheduled(allocator), roster_row(5, entry_kind="incumbent")]
    )
    born = pd.DataFrame({"parent_person_id": [5], "birth_year": [2016]})
    frame = materialize_births_with_provenance(
        frame,
        born,
        SimpleNamespace(year=2016, synthetic_id_allocator=allocator),
        np.random.default_rng(1),
    )
    months = {
        9_000_000: {FULLY: [JUNE_2020]},
        9_000_001: {FULLY: [JUNE_2020]},
        np.int64(9_000_002): {FULLY: [JUNE_2035]},
    }
    entrants = entrants_from_roster(
        frame.iloc[::-1],
        pay={9_000_000: wages(2015, 2020)},
        months=months,
        birth_dates={9_000_001: (date(1981, 5, 5),)},
    )
    assert type(entrants) is tuple
    first, second, child = entrants
    assert first == Entrant(
        person_id=9_000_000,
        weight=Fraction(5, 2),
        entry_kind=IMMIGRANT,
        entry_year=2015,
        birth_dates=dates_in(1980),
        citizenship=None,
        disability_periods=None,
        blind=None,
        pay=wages(2015, 2020),
        months={FULLY: (JUNE_2020,)},
    )
    assert (second.entry_year, second.weight) == (2016, Fraction(2))
    assert second.birth_dates == (date(1981, 5, 5),)
    unknown = CoverageYear(EarningsProvenance.UNKNOWN)
    assert set(open_record(second, zero_id=None).values()) == {unknown}
    assert child == Entrant(
        person_id=9_000_002,
        weight=Fraction(5, 2),
        entry_kind=BIRTH,
        entry_year=2016,
        birth_dates=dates_in(2016),
        citizenship="citizen_by_birth",
        disability_periods=(),
        blind=None,
        pay={},
        months={FULLY: (JUNE_2035,)},
    )
    for entrant in entrants:
        assert type(entrant.person_id) is type(entrant.entry_year) is int
        assert type(entrant.weight) is Fraction
        assert ask(entrant, FULLY, *entrant.months[FULLY], zero_id=None)


def from_one_row(**columns):
    (entrant,) = entrants_from_roster(
        roster_row(1, **columns),
        pay={},
        months={1: {FULLY: (JUNE_2020,)}},
        birth_dates={},
    )
    return entrant


def test_a_weight_is_read_by_its_shortest_decimal():
    assert from_one_row(weight=0.1).weight == Fraction(1, 10)


def test_a_weight_of_zero_is_no_missing_weight():
    nobody = from_one_row(weight=0.0)
    counts = compare((nobody,), (FULLY,), zero_id=ZERO).counts
    assert (counts["people"].tolist(), counts["weight"].tolist()) == ([1], [0])


def test_citizenship_comes_from_its_own_column_only():
    frame = pd.concat(
        [
            roster_row(1, citizenship="not_a_citizen", donor_prcitshp=4),
            roster_row(2, citizenship=np.nan, donor_prcitshp=4),
            roster_row(3, citizenship="naturalized", donor_prcitshp=5),
        ]
    )
    months = {person: {FULLY: (JUNE_2020,)} for person in (1, 2, 3)}

    def labels(roster):
        entrants = entrants_from_roster(
            roster, pay={}, months=months, birth_dates={}
        )
        return [entrant.citizenship for entrant in entrants]

    assert labels(frame) == ["not_a_citizen", None, "naturalized"]
    assert labels(frame.drop(columns="citizenship")) == [None] * 3


@pytest.mark.parametrize(
    ("columns", "given", "message"),
    (
        ({"weight": np.nan}, {}, "weight"),
        ({"weight": -1.0}, {}, "weight"),
        ({"weight": np.inf}, {}, "weight"),
        ({"entry_kind": "visitor"}, {}, "entry_kind"),
        ({"citizenship": "resident"}, {}, "citizenship"),
        ({"birth_year": np.nan}, {}, "birth_year"),
        ({"birth_year": 1980.5}, {}, "birth_year"),
        ({"entry_year": None}, {}, "entry_year"),
        ({"entry_year": 1979}, {}, "before birth"),
        ({}, {"months": {}}, "no month"),
        ({}, {"months": {1: {FULLY: ()}}}, "no month"),
        ({}, {"pay": {2: {}}}, "pay .* no entrant"),
        (
            {},
            {"birth_dates": {2: dates_in(1980)}},
            "birth_dates .* no entrant",
        ),
        ({}, {"birth_dates": {1: dates_in(1981)}}, "birth_year"),
        ({}, {"birth_dates": {1: ()}}, "birth date"),
    ),
)
def test_a_roster_row_is_refused(columns, given, message):
    arguments = {
        "pay": {},
        "months": {1: {FULLY: (JUNE_2020,)}},
        "birth_dates": {},
        **given,
    }
    with pytest.raises(EntrantHistoryRefused, match=message):
        entrants_from_roster(roster_row(1, **columns), **arguments)


def test_a_person_is_refused_twice():
    months = {1: {FULLY: (JUNE_2020,)}}
    for kind in (IMMIGRANT, "incumbent"):
        frame = pd.concat([roster_row(1), roster_row(1, entry_kind=kind)])
        with pytest.raises(EntrantHistoryRefused, match="twice"):
            entrants_from_roster(frame, pay={}, months=months, birth_dates={})
    with pytest.raises(EntrantHistoryRefused, match="twice"):
        compare((ANA, BEN, ANA), (FULLY,), zero_id=ZERO)


def roster_and_domains(frame, person=1):
    """Both functions that read a roster, on one frame."""
    comparison = compare(
        (replace(ANA, person_id=person),), (FULLY,), zero_id=ZERO
    )
    return (
        lambda: entrants_from_roster(
            frame,
            pay={},
            months={person: {FULLY: (JUNE_2020,)}},
            birth_dates={},
        ),
        lambda: domains(frame, comparison, JUNE_2020, convention="zero"),
    )


@pytest.mark.parametrize("kind", (IMMIGRANT, BIRTH, "incumbent"))
@pytest.mark.parametrize(
    ("other", "message"),
    (
        (1.9, "whole number"),
        (np.nan, "whole number"),
        (None, "whole number"),
        ("1", "whole number"),
        (True, "whole number"),
        (1, "twice"),
        (1.0, "twice"),
    ),
)
def test_an_id_is_whole_present_and_one_persons(other, message, kind):
    """A second row beside entrant 1, who has to stay the only person 1."""
    second = roster_row(other, entry_kind=kind, entry_year=1980)
    rows = [roster_row(1).astype({"person_id": object}), second]
    for frame in (pd.concat(rows), pd.concat(rows[::-1])):
        for question in roster_and_domains(frame):
            with pytest.raises(EntrantHistoryRefused, match=message):
                question()


def test_a_roster_without_ids_is_refused():
    for question in roster_and_domains(
        roster_row(1).drop(columns="person_id")
    ):
        with pytest.raises(EntrantHistoryRefused, match="person_id"):
            question()


def test_incumbents_alone_need_no_answer():
    frame = pd.concat(
        [roster_row(1, entry_kind="incumbent"), roster_row(2, entry_kind=None)]
    )
    nobody = compare((), (FULLY,), zero_id=ZERO)
    assert domains(frame, nobody, JUNE_2020, convention="zero").empty


def test_whole_ids_read_the_same_in_any_type():
    """A gap elsewhere can turn a column of whole numbers into floats."""
    frame = pd.concat([roster_row(1), roster_row(2, entry_kind="incumbent")])
    for dtype in ("int64", "float64", "Int64", "object"):
        question, table = roster_and_domains(
            frame.astype({"person_id": dtype})
        )
        assert [type(one.person_id) for one in question()] == [int]
        assert table()["person_id"].tolist() == [1]


@pytest.mark.parametrize("place", (0, 8))
@pytest.mark.parametrize(
    "column",
    (
        *("person_id", "weight", "entry_kind", "entry_year", "birth_year"),
        *("citizenship", "sex", "synthetic_entry"),
    ),
)
def test_a_column_that_is_there_twice_is_refused(column, place):
    frame = roster_row(1, citizenship="naturalized", synthetic_entry=True)
    for question in roster_and_domains(frame):
        question()
    frame.insert(place, column, frame[column], allow_duplicates=True)
    for question in roster_and_domains(frame):
        with pytest.raises(EntrantHistoryRefused, match=f"{column}.* twice"):
            question()


def one_birth(**columns):
    return from_one_row(entry_kind=BIRTH, birth_year=2015, **columns)


@pytest.mark.parametrize("absent", (None, np.nan, pd.NA))
def test_a_birth_without_an_entry_year_enters_in_the_birth_year(absent):
    expected = one_birth(entry_year=2015)
    assert expected.entry_year == 2015
    assert one_birth(entry_year=absent) == expected
    (child,) = entrants_from_roster(
        roster_row(1, entry_kind=BIRTH, birth_year=2015).drop(
            columns="entry_year"
        ),
        pay={},
        months={1: {FULLY: (JUNE_2020,)}},
        birth_dates={},
    )
    assert child == expected


@pytest.mark.parametrize("year", (2014, 2016, 2015.5, "2015"))
def test_a_birth_with_another_entry_year_is_refused(year):
    with pytest.raises(EntrantHistoryRefused, match="entry|birth year"):
        one_birth(entry_year=year)


def test_a_birth_is_a_citizen_or_refused():
    for label in ("citizen_by_birth", None, np.nan):
        assert one_birth(citizenship=label).citizenship == "citizen_by_birth"
    for label in ("naturalized", "not_a_citizen", "resident"):
        with pytest.raises(EntrantHistoryRefused, match="citizenship"):
            one_birth(citizenship=label)


# Refusals


@pytest.mark.parametrize(
    ("facts", "message"),
    (
        ({"person_id": np.int64(1)}, "person_id"),
        ({"weight": None}, "weight"),
        ({"weight": float("nan")}, "weight"),
        ({"weight": float("inf")}, "weight"),
        ({"weight": -1}, "weight"),
        ({"entry_kind": "incumbent"}, "entry_kind"),
        ({"citizenship": "citizen"}, "citizenship"),
        ({"blind": 0}, "blind"),
        ({"birth_dates": ()}, "birth date"),
        ({"birth_dates": (pd.Timestamp(1980, 2, 2),)}, "birth date"),
        ({"birth_dates": (*dates_in(1980), date(1981, 1, 1))}, "two years"),
        ({"entry_year": 1979}, "before birth"),
        ({"entry_kind": BIRTH}, "birth year"),
        ({"pay": wages(2014, 2020)}, "pay before entry"),
        ({"pay": {2015: 10_000}}, "CoverageYear"),
        ({"months": {}}, "no month"),
        ({"months": {FULLY: ()}}, "no month"),
        ({"months": {FULLY: (date(2020, 6, 2),)}}, "first day"),
        ({"months": {FULLY: (date(2014, 12, 1),)}}, "before entry"),
        (
            {
                "entry_year": 1980,
                "birth_dates": dates_in(1980),
                "months": {CURRENTLY: (date(1980, 11, 1),)},
            },
            "before the month of a possible birth",
        ),
        ({"months": {InsuredTest.ALL: (JUNE_2020,)}}, "hides"),
        ({"months": {"fully": (JUNE_2020,)}}, "InsuredTest"),
        (
            {
                "disability_periods": (
                    DisabilityPeriod(date(2019, 1, 1), JUNE_2020),
                )
            },
            "hasn't ended",
        ),
        (
            {
                "disability_periods": (
                    DisabilityPeriod(date(2015, 1, 1), date(2019, 6, 30)),
                ),
                "months": {
                    FULLY: (JUNE_2020,),
                    DISABILITY: (date(2019, 6, 1),),
                },
            },
            "hasn't ended",
        ),
    ),
)
def test_an_entrant_is_refused(facts, message):
    with pytest.raises(EntrantHistoryRefused, match=message) as error:
        replace(ANA, **facts)
    assert isinstance(error.value, OpenPopulationError)
    assert error.value.code == "ENTRANT_HISTORY_REFUSED"
    assert str(error.value).startswith("ENTRANT_HISTORY_REFUSED: ")


@pytest.mark.parametrize(
    ("question", "message"),
    (
        (lambda: open_record(ANA, zero_id=" "), "zero_id"),
        (lambda: open_record(ANA, zero_id=0), "zero_id"),
        (lambda: ask(ANA, FULLY, JUNE_2020, zero_id=""), "zero_id"),
        (lambda: compare((ANA,), (FULLY,), zero_id=" "), "zero_id"),
        (lambda: compare((ANA,), (FULLY,), zero_id=None), "zero_id"),
        (lambda: ask(ANA, FULLY, JUNE_2022, zero_id=None), "2022-06-01"),
        (lambda: ask(ANA, DISABILITY, JUNE_2020, zero_id=None), "2020-06-01"),
        (lambda: ask(ANA, InsuredTest.ALL, JUNE_2020, zero_id=None), "hides"),
        (lambda: compare((ANA,), (InsuredTest.ALL,), zero_id=ZERO), "hides"),
        (lambda: compare((ANA,), (), zero_id=ZERO), "each test once"),
        (lambda: compare((ANA,), (FULLY, FULLY), zero_id=ZERO), "each test"),
        (
            lambda: domains(
                roster_row(1),
                compare((ANA,), (FULLY,), zero_id=ZERO),
                JUNE_2020,
                convention=ZERO,
            ),
            "convention",
        ),
        (
            lambda: domains(
                roster_row(1),
                compare((ANA,), (FULLY,), zero_id=ZERO),
                date(2020, 6, 30),
                convention="zero",
            ),
            "first day",
        ),
        (
            lambda: domains(
                roster_row(1, entry_kind="visitor"),
                compare((ANA,), (FULLY,), zero_id=ZERO),
                JUNE_2020,
                convention="zero",
            ),
            "entry_kind",
        ),
    ),
)
def test_a_question_is_refused(question, message):
    with pytest.raises(EntrantHistoryRefused, match=message):
        question()


@pytest.mark.parametrize(
    "facts",
    (
        {
            "disability_periods": (
                DisabilityPeriod(date(1970, 1, 1), date(1971, 1, 31)),
            )
        },
        {
            "pay": {
                2015: CoverageYear(
                    EarningsProvenance.OBSERVED,
                    quarterly_wages=(Fraction(900),) * 4,
                )
            }
        },
    ),
)
def test_input_that_the_rule_rejects_names_person_and_month(facts):
    wrong = replace(ANA, **facts)
    for question in (
        lambda: ask(wrong, FULLY, JUNE_2020, zero_id=ZERO),
        lambda: compare((wrong,), (FULLY,), zero_id=ZERO),
    ):
        with pytest.raises(
            EntrantHistoryRefused, match="person 1, 2020-06-01: "
        ):
            question()


def test_an_entrant_keeps_its_own_copies():
    pay, months = wages(2015, 2020), {FULLY: [JUNE_2020]}
    ana = replace(ANA, pay=pay, months=months)
    pay.clear()
    months[FULLY].append(JUNE_2022)
    assert ana.pay == wages(2015, 2020)
    assert ana.months == {FULLY: (JUNE_2020,)}
    for field in (ana.pay, ana.months):
        with pytest.raises(TypeError):
            field[2019] = None
    with pytest.raises(FrozenInstanceError):
        ana.entry_year = 2016
    with pytest.raises(TypeError):
        Entrant(person_id=1, weight=1)


# Drawn people


def drawn(number, draw, kind=IMMIGRANT):
    """One invented entrant with one birth date and a month for each test."""
    born = date(draw.randint(1940, 2003), draw.randint(1, 12), 1)
    born = born.replace(day=draw.randint(1, 28))
    if kind == BIRTH:
        born = born.replace(year=draw.randint(1985, 2008))
    entered = born.year if kind == BIRTH else draw.randint(2004, 2024)
    pay = {
        year: CoverageYear(EarningsProvenance.OBSERVED, wages=Fraction(paid))
        for year in range(entered, 2028)
        if (paid := draw.choice((0, 2_000, 10_000, 10_000, None))) is not None
    }
    return Entrant(
        person_id=number,
        weight=Fraction(draw.randint(1, 4_000), 8),
        entry_kind=kind,
        entry_year=entered,
        birth_dates=(born,),
        citizenship=(
            "citizen_by_birth"
            if kind == BIRTH
            else draw.choice(("naturalized", "not_a_citizen", None))
        ),
        disability_periods=() if kind == BIRTH else draw.choice(((), None)),
        blind=draw.choice((None, None, False, True)),
        pay=pay,
        months={
            test: (
                date(
                    draw.randint(max(entered + 1, 2009), 2027),
                    draw.randint(1, 12),
                    1,
                ),
            )
            for test in EACH_TEST
        },
    )


def paired(comparison):
    """Each question's state and reason, unknown beside zero."""
    answers = comparison.answers
    halves = [
        answers[answers["convention"] == way].reset_index(drop=True)
        for way in ("unknown", "zero")
    ]
    keys = ["person_id", "test", "month"]
    assert halves[0][keys].equals(halves[1][keys])
    return halves


def test_zero_keeps_every_answer_that_unknown_gives():
    draw = Random(20261224)
    people = [drawn(number, draw) for number in range(150)]
    comparison = compare(people, EACH_TEST, zero_id=ZERO)
    unknown, zero = paired(comparison)
    assert len(unknown) == 450
    settled = unknown["state"] != "refused"
    assert (
        unknown.loc[settled, "state"].tolist()
        == zero.loc[settled, "state"].tolist()
    )
    seen = Counter(zip(unknown["test"], unknown["state"], strict=True))
    for test in EACH_TEST:
        assert seen[test.value, "insured"] >= 5
        assert seen[test.value, "refused"] >= 5
    more = (zero["state"] != "refused").sum()
    assert more > settled.sum()

    table = comparison.people
    assert (
        table.loc[table["unknown"] == "settled", "zero"] == "settled"
    ).all()
    everybody = float(sum(person.weight for person in people))
    for _, rows in comparison.counts.groupby("test"):
        assert rows["people"].sum() == 150
        assert rows["weight"].sum() == pytest.approx(everybody, rel=1e-12)
    assert set(comparison.counts["test"]) == {t.value for t in EACH_TEST}


def test_births_get_the_same_answers_both_ways():
    draw = Random(7)
    people = [drawn(number, draw, BIRTH) for number in range(40)]
    comparison = compare(people, EACH_TEST, zero_id=ZERO)
    unknown, zero = paired(comparison)
    for column in ("state", "reason"):
        assert unknown[column].tolist() == zero[column].tolist()
    assert unknown["decided_despite_unknowns"].equals(
        zero["decided_despite_unknowns"]
    )
    assert set(unknown["state"]) == {"insured", "not_insured", "refused"}


def by_statute(case, year, month, zero):
    """42 U.S.C. 414(a) by hand, for nobody born on 1 January.

    It wants a quarter for each year after that of reaching 21 and before
    ``year`` or, if earlier, that of reaching 62; at least 6 and at most 40.
    """
    born, entered, citizen, disability_known, paid = case
    elapsed = [one for one in range(born + 22, born + 62) if one < year]
    need = min(40, max(6, len(elapsed)))
    begun = (month + 2) // 3
    fewest = sum(begun if one == year else 4 for one in paid if one <= year)
    most = fewest + (0 if zero else 4 * (entered - born))
    if fewest >= need:
        return "insured" if citizen else "refused"
    if most < (need if disability_known else 6):
        return "not_insured"
    return "refused"


def test_the_answers_match_the_statute_counted_by_hand():
    draw, seen = Random(414), Counter()
    for number in range(200):
        entered = draw.randint(2010, 2024)
        born = date(draw.randint(1955, 1990), draw.randint(1, 12), 1)
        born = born.replace(day=draw.randint(2, 28))
        citizenship = draw.choice(
            ("citizen_by_birth", "naturalized", "not_a_citizen", None)
        )
        periods = draw.choice(((), None))
        amounts = {
            year: draw.choice((0, *[10_000] * 4))
            for year in range(entered, 2028)
        }
        when = date(draw.randint(entered, 2027), draw.randint(1, 12), 1)
        entrant = immigrant(
            number,
            1,
            entered,
            citizenship,
            birth_dates=(born,),
            disability_periods=periods,
            pay={
                year: wages(year, year, amount)[year]
                for year, amount in amounts.items()
            },
            months={FULLY: (when,)},
        )
        case = (
            born.year,
            entered,
            citizenship in ("citizen_by_birth", "naturalized"),
            periods is not None,
            [year for year, amount in amounts.items() if amount],
        )
        for zero in (False, True):
            expected = by_statute(case, when.year, when.month, zero)
            answer = ask(entrant, FULLY, when, zero_id=ZERO if zero else None)
            assert answer.state == expected, (case, when, zero, answer.reason)
            seen[zero, expected] += 1
    assert min(seen[True, state] for state in ("insured", "refused")) >= 20
    assert seen[True, "not_insured"] >= 20
    assert min(seen[False, state] for state in ("insured", "refused")) >= 20
