"""A second reader's tests, written from the description alone."""

import math
import random
from datetime import date
from fractions import Fraction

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
from populace_dynamics.track_b.insured_status import (
    CoverageYear,
    DisabilityPeriod,
    EarningsProvenance,
    InsuredTest,
)

ZERO = "invented-zero"
E = "unknown_earnings_years_decide_status"
P = "unknown_prior_disability_periods_decide_status"
S = "sspa211_applicability_unknown"
FULLY = InsuredTest.FULLY
CURRENTLY = InsuredTest.CURRENTLY
DISABILITY = InsuredTest.DISABILITY


def paid(first, last, amount=10_000):
    return {
        year: CoverageYear(EarningsProvenance.OBSERVED, wages=Fraction(amount))
        for year in range(first, last + 1)
    }


def counted(counts):
    return {
        year: CoverageYear(EarningsProvenance.OBSERVED, qc_count=n)
        for year, n in counts.items()
    }


def entrant(**changes):
    facts = {
        "person_id": 1,
        "weight": Fraction(1),
        "entry_kind": "immigrant_cohort",
        "entry_year": 2015,
        "birth_dates": (date(1980, 2, 2),),
        "citizenship": "naturalized",
        "disability_periods": None,
        "blind": None,
        "pay": paid(2015, 2027),
        "months": {FULLY: (date(2020, 6, 1),)},
    }
    return Entrant(**{**facts, **changes})


def both(person, test, month):
    got = []
    for zero_id in (None, ZERO):
        answer = ask(person, test, month, zero_id=zero_id)
        got.append(
            answer.state if answer.state != "refused" else answer.reason
        )
    return tuple(got)


# 1. Two worked cases, by hand. 21 on 1 February 2001: 2002 to 2019 is 18.
@pytest.mark.parametrize(
    "entry, citizenship, unknown, zero",
    [
        (2015, "naturalized", "insured", "insured"),
        (2017, "naturalized", E, P),
        (2020, "naturalized", E, "not_insured"),
        (2015, "not_a_citizen", S, S),
        (2020, "not_a_citizen", E, "not_insured"),
        (2015, None, S, S),
        (2015, "citizen_by_birth", "insured", "insured"),
    ],
)
def test_worked_people(entry, citizenship, unknown, zero):
    person = entrant(
        entry_year=entry, citizenship=citizenship, pay=paid(entry, 2020)
    )
    assert both(person, FULLY, date(2020, 6, 1)) == (unknown, zero)


# 2. Exactly six in thirteen quarters: 4 in 2023 and one a begun quarter.
def test_currently_insured_at_the_sixth_quarter():
    months = (date(2024, 3, 1), date(2024, 4, 1))
    person = entrant(
        entry_year=2023, pay=paid(2023, 2024), months={CURRENTLY: months}
    )
    assert both(person, CURRENTLY, months[0]) == (E, "not_insured")
    assert both(person, CURRENTLY, months[1]) == ("insured", "insured")


# 3. The day before the birthday: 1 January needs 2001 to 2019, so 19.
@pytest.mark.parametrize(
    "day, unknown, zero",
    [(1, E, "not_insured"), (2, "insured", "insured")],
)
def test_new_year_day_needs_one_more(day, unknown, zero):
    person = entrant(
        entry_year=2016,
        birth_dates=(date(1980, 1, day),),
        disability_periods=(),
        pay=paid(2016, 2020),
    )
    assert both(person, FULLY, date(2020, 6, 1)) == (unknown, zero)


# 4. The first possible month, and the last one that isn't.
def test_first_months():
    person = entrant(months={FULLY: (date(2015, 1, 1),)})
    assert ask(person, FULLY, date(2015, 1, 1), zero_id=ZERO).state == (
        "not_insured"
    )
    with pytest.raises(EntrantHistoryRefused):
        entrant(months={FULLY: (date(2014, 12, 1),)})
    # Born some day of the entry year: only from December on is birth sure.
    newborn = {
        "entry_kind": "maternal_birth",
        "citizenship": "citizen_by_birth",
        "disability_periods": (),
        "birth_dates": dates_in(2015),
    }
    entrant(**newborn, months={FULLY: (date(2015, 12, 1),)})
    with pytest.raises(EntrantHistoryRefused):
        entrant(**newborn, months={FULLY: (date(2015, 11, 1),)})


def test_dates_in():
    got = dates_in(2004)
    assert len(got) == 24 and got[0] == date(2004, 1, 1)
    assert got[-1] == date(2004, 12, 2)
    assert set(got) == {date(2004, m, d) for m in range(1, 13) for d in (1, 2)}


# 5. The record, year by year, for somebody born before the first year.
def test_record_years():
    person = entrant(
        birth_dates=(date(1935, 5, 5),),
        entry_year=2010,
        pay={2010: counted({2010: 2})[2010], 2013: counted({2013: 1})[2013]},
        months={
            FULLY: (date(2010, 3, 1),),
            CURRENTLY: (date(2012, 7, 1),),
        },
    )
    unknown = open_record(person, zero_id=None)
    zero = open_record(person, zero_id=ZERO)
    assert list(unknown) == list(zero) == list(range(1937, 2013))
    for year in range(1937, 2010):
        assert unknown[year] == CoverageYear(EarningsProvenance.UNKNOWN)
        row = zero[year]
        assert row.provenance is EarningsProvenance.CONVENTION_FILLED
        assert row.convention_id == ZERO
        if year < 1978:
            assert row.quarterly_wages == (Fraction(0),) * 4
            assert row.qc_count is None
        else:
            assert row.qc_count == 0 and row.quarterly_wages is None
    for record in (unknown, zero):
        assert record[2010].qc_count == 2
        assert record[2011] == CoverageYear(EarningsProvenance.UNKNOWN)
        assert record[2012] == CoverageYear(EarningsProvenance.UNKNOWN)


# 6. Inputs that have to be refused.
@pytest.mark.parametrize(
    "changes",
    [
        {"weight": None},
        {"weight": Fraction(-1)},
        {"weight": math.nan},
        {"weight": math.inf},
        {"entry_kind": "incumbent"},
        {"entry_kind": None},
        {"citizenship": "citizen"},
        {"months": {}},
        {"months": {FULLY: ()}},
        {"months": {InsuredTest.ALL: (date(2020, 6, 1),)}},
        {"birth_dates": ()},
        {"birth_dates": (date(1980, 1, 1), date(1981, 1, 1))},
        {"birth_dates": dates_in(2016)},
        {"pay": paid(2014, 2020)},
        {
            "disability_periods": (
                DisabilityPeriod(date(2010, 1, 1), date(2020, 6, 30)),
            )
        },
    ],
)
def test_refused_inputs(changes):
    with pytest.raises(EntrantHistoryRefused):
        person = entrant(**changes)
        compare([person], [FULLY], zero_id=ZERO)


def test_refused_questions():
    person = entrant()
    for zero_id in ("", "  "):
        with pytest.raises(EntrantHistoryRefused):
            ask(person, FULLY, date(2020, 6, 1), zero_id=zero_id)
        with pytest.raises(EntrantHistoryRefused):
            open_record(person, zero_id=zero_id)
        with pytest.raises(EntrantHistoryRefused):
            compare([person], [FULLY], zero_id=zero_id)
    with pytest.raises(EntrantHistoryRefused):
        compare([person], [FULLY], zero_id=None)
    with pytest.raises(EntrantHistoryRefused):
        compare([person, person], [FULLY], zero_id=ZERO)
    with pytest.raises(EntrantHistoryRefused):
        ask(person, FULLY, date(2020, 7, 1), zero_id=ZERO)
    with pytest.raises(EntrantHistoryRefused):
        ask(person, DISABILITY, date(2020, 6, 1), zero_id=ZERO)
    with pytest.raises(EntrantHistoryRefused):
        compare([person], [InsuredTest.ALL], zero_id=ZERO)


# 7. 42 U.S.C. 423(c)(1) for people with a known past, counted by hand.
def quarter(day):
    return day.year * 4 + (day.month - 1) // 3


def disability_insured(birth, counts, month, blind):
    """20 CFR 404.110, 404.130(b), (c) and (e), whole years of counts."""
    turned = date.fromordinal(
        birth.replace(year=birth.year + 21).toordinal() - 1
    )
    now, begun = quarter(month), (month.month - 1) // 3 + 1
    have = {
        year: min(n, begun) if year == month.year else n
        for year, n in counts.items()
        if year <= month.year
    }
    last = min(month.year, birth.year + 62)
    need = min(40, max(6, last - turned.year - 1))
    if sum(have.values()) < need:
        return False
    if blind:
        return True
    at_31 = quarter(
        date.fromordinal(birth.replace(year=birth.year + 31).toordinal() - 1)
    )
    ways = [(20, 40)]
    if now < at_31:  # "or", so 20 of 40 serves the young as well
        since = now - quarter(turned)
        ways.append((max(6, since // 2), max(12, since)))
    for wanted, length in ways:
        first = now - length + 1
        recent = 0
        for year, n in have.items():
            inside = sum(first <= year * 4 + i <= now for i in range(4))
            recent += min(n, inside)
        if recent >= wanted:
            return True
    return False


def test_disability_by_hand_for_drawn_citizens():
    rng = random.Random(20261224)
    seen = {"insured": 0, "not_insured": 0, "refused": 0}
    for number in range(400):
        birth = date(rng.randint(1965, 2001), rng.randint(1, 12), 15)
        entry = rng.randint(max(birth.year + 1, 2003), 2022)
        month = date(rng.randint(max(entry, birth.year + 22), 2030), 1, 1)
        month = month.replace(month=rng.randint(1, 12))
        level = rng.choice((1, 2, 3, 4))
        counts = {
            year: rng.choice((0, level, 4))
            for year in range(entry, month.year + 1)
        }
        person = entrant(
            person_id=number,
            birth_dates=(birth,),
            entry_year=entry,
            disability_periods=(),
            pay=counted(counts),
            months={DISABILITY: (month,)},
        )
        sighted = disability_insured(birth, counts, month, False)
        if_blind = disability_insured(birth, counts, month, True)
        answer = ask(person, DISABILITY, month, zero_id=ZERO)
        assert len(answer.outcomes) == 2
        if sighted == if_blind:
            want = "insured" if sighted else "not_insured"
            assert answer.state == want, (birth, counts, month)
        else:
            assert (answer.state, answer.reason) == (
                "refused",
                "statutory_blindness_unknown",
            ), (birth, counts, month)
        seen[answer.state] += 1
    assert min(seen.values()) >= 20, seen


# An ended disability from November 2010 to May 2014 takes five years off the
# 25 that June 2027 wants. He has 24 quarters: 2005 to 2010.
@pytest.mark.parametrize(
    "periods, unknown, zero",
    [
        (
            (DisabilityPeriod(date(2010, 11, 15), date(2014, 5, 31)),),
            "insured",
            "insured",
        ),
        ((), E, "not_insured"),
        (None, E, P),
    ],
)
def test_an_ended_disability_lowers_the_need(periods, unknown, zero):
    month = date(2027, 6, 1)
    person = entrant(
        entry_year=2005,
        disability_periods=periods,
        pay={**paid(2005, 2010), **paid(2011, 2027, 0)},
        months={FULLY: (month,)},
    )
    assert both(person, FULLY, month) == (unknown, zero)


# 8. A roster as the engine builds it: births have no entry year there.
class _Context:
    def __init__(self, year, allocator):
        self.year, self.synthetic_id_allocator = year, allocator


def roster():
    allocator = SyntheticPersonIdAllocator(next_id=1000)
    donor = pd.DataFrame(
        {
            "person_id": [5, 6],
            "weight": [1.0, 3.0],
            "entry_age": [34, 20],
            "is_female": [True, False],
            "source_year": [2014, 2014],
            "peinusyr": [1, 1],
            "prcitshp": [5, 4],
            "penatvty": [303, 303],
            "foreign_born": [True, True],
        }
    )
    schedule = build_entrant_schedule(
        donor, {2015: 0.0004}, allocator=allocator
    )
    frame = schedule.frames[2015].copy()
    old = frame.iloc[[0]].assign(
        person_id=7, entry_kind="incumbent", synthetic_entry=False
    )
    frame = pd.concat([old, frame], ignore_index=True)
    births = pd.DataFrame(
        {"parent_person_id": [7, 1001], "birth_year": [2015, 2015]}
    )
    return materialize_births_with_provenance(
        frame, births, _Context(2015, allocator), np.random.default_rng(1)
    )


def test_roster_with_births():
    frame = roster()
    ids = [1000, 1001, 1002, 1003]
    months = {i: {FULLY: (date(2040, 1, 1),)} for i in ids}
    got = entrants_from_roster(frame, pay={}, months=months, birth_dates={})
    assert [person.person_id for person in got] == ids
    first, second, child, other = got
    assert first.birth_dates == dates_in(1980)
    assert second.birth_dates == dates_in(1994)
    assert (first.entry_year, second.entry_year) == (2015, 2015)
    assert first.weight == Fraction(1, 10)
    for person in (first, second):
        assert person.citizenship is None and person.blind is None
        assert person.disability_periods is None
        assert person.entry_kind == "immigrant_cohort"
    for person in (child, other):
        assert person.entry_kind == "maternal_birth"
        assert person.birth_dates == dates_in(2015)
        assert person.entry_year == 2015
        assert person.citizenship == "citizen_by_birth"
        assert person.disability_periods == () and person.blind is None
    table = compare(got, [FULLY, DISABILITY], zero_id=ZERO)
    assert len(table.people) == 8
    assert table.counts["people"].sum() == 8
    unasked = table.people["test"] == DISABILITY.value
    assert table.people.loc[unasked, "unknown"].tolist() == ["not_asked"] * 4
    out = domains(frame, table, date(2040, 1, 1), convention="unknown")
    assert out["person_id"].tolist() == ids
    assert out["claiming"].tolist() == ["excluded"] * 4
    with pytest.raises(EntrantHistoryRefused):
        entrants_from_roster(
            frame,
            pay={7: paid(2015, 2016)},
            months=months,
            birth_dates={},
        )


# 9. Nobody gets lost in the tables, however few reasons there are.
def test_tables_hold_everybody():
    people = [
        entrant(person_id=1, weight=Fraction(1, 3)),
        entrant(
            person_id=2,
            weight=Fraction(2, 3),
            entry_year=2017,
            pay=paid(2017, 2022),
            months={
                FULLY: (date(2020, 6, 1), date(2022, 6, 1)),
                CURRENTLY: (date(2020, 6, 1),),
            },
        ),
        entrant(
            person_id=3,
            weight=Fraction(5),
            entry_kind="maternal_birth",
            entry_year=2000,
            birth_dates=dates_in(2000),
            citizenship="citizen_by_birth",
            disability_periods=(),
            pay=paid(2000, 2027, 0),
            months={DISABILITY: (date(2026, 6, 1),)},
        ),
    ]
    tests = (FULLY, CURRENTLY, DISABILITY)
    table = compare(people, tests, zero_id=ZERO)
    assert table.zero_id == ZERO
    assert len(table.answers) == 2 * (1 + 3 + 1)
    assert len(table.people) == 9
    assert table.counts["people"].sum() == 9
    assert Fraction(sum(table.counts["weight"])) == pytest.approx(18)
    refused = table.answers["state"] == "refused"
    assert table.answers.loc[refused, "decided_despite_unknowns"].isna().all()
    answered = table.answers.loc[~refused, "decided_despite_unknowns"]
    assert answered.notna().all()
    assert (table.answers["reason"].isna() == ~refused).all()
    # Nobody without pay is insured, whatever the birthday or the sight.
    child = table.answers[table.answers["person_id"] == 3]
    assert child["state"].tolist() == ["not_insured"] * 2
    assert child["decided_despite_unknowns"].tolist() == [True] * 2


# 10. A weight of zero is a weight; and years before 1978 work under zero.
def test_zero_weight_and_an_old_immigrant():
    old = entrant(
        weight=0.0,
        birth_dates=(date(1952, 5, 5),),
        entry_year=2005,
        disability_periods=(),
        pay=counted({year: 4 for year in range(2005, 2016)}),
        months={FULLY: (date(2014, 12, 1), date(2015, 1, 1))},
    )
    # 21 in 1973 and 62 in 2014: 1974 to 2013 is 40.
    assert both(old, FULLY, date(2014, 12, 1)) == ("insured", "insured")
    counts = compare([old], [FULLY], zero_id=ZERO).counts
    assert counts["people"].tolist() == [1]
    assert counts["weight"].tolist() == [0.0]
    short = entrant(
        birth_dates=(date(1952, 5, 5),),
        entry_year=2005,
        disability_periods=(),
        pay=counted({year: 4 for year in range(2005, 2015)}),
        months={FULLY: (date(2014, 9, 1),)},
    )
    assert both(short, FULLY, date(2014, 9, 1)) == (E, "not_insured")
