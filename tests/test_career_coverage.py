"""Careers that keep unknown years unknown. Invented people only."""

from __future__ import annotations

import dataclasses
import random
from decimal import Decimal
from fractions import Fraction

import numpy as np
import pandas as pd
import pytest

from populace_dynamics.career_coverage import (
    BORN_HERE,
    ENTRY_UNKNOWN,
    ENTRY_YEAR_UNKNOWN,
    UNKNOWN_YEARS_AS_ZERO,
    Career,
    CareerCoverageError,
    CareerYear,
    CoverageRule,
    NoAmount,
    NoCareer,
    NoCareerReason,
    Origin,
    Person,
    RecordedCareer,
    UnknownYears,
    amount_from,
    careers_with_origin,
    complete_career,
    counts,
)
from populace_dynamics.cohorts import psid2010
from populace_dynamics.cola_track_a import invented
from populace_dynamics.cola_track_a.opening import prepare_track_a_cohort
from populace_dynamics.estimates.lifetime_measures import (
    AIME_CONVENTIONS,
    initial_aime_at_62,
)
from populace_dynamics.ss import benefits, statutory_aime
from populace_dynamics.track_a_v2.invented import invented_parameters

ACCEPTED = CoverageRule(
    first_age=22,
    last_age=61,
    least_share=Fraction(4, 5),
    unknown_years=UnknownYears.OWN_MEAN,
    source="the owner's answer of 24 December 2026",
)
AS_ZERO = dataclasses.replace(ACCEPTED, unknown_years=UnknownYears.ZERO)
FLAT = dict.fromkeys(range(1951, 2101), 1.0)
INDEX = {year: 2_800 * 1.04 ** (year - 1951) for year in range(1951, 2101)}


def _recorded(
    birth,
    years,
    *,
    claim=None,
    entered=BORN_HERE,
    pid=1,
    sex="female",
    weight=1.0,
):
    """``years`` maps a year to pay, to (pay, origin) or to None."""
    items = {}
    for year, value in years.items():
        if value is None:
            items[year] = CareerYear(None, Origin.UNKNOWN)
        elif isinstance(value, tuple):
            items[year] = CareerYear(*value)
        else:
            items[year] = CareerYear(value, Origin.KNOWN)
    return RecordedCareer(
        Person(pid, birth, sex, weight), items, claim, entered
    )


def _code(call):
    with pytest.raises(CareerCoverageError) as caught:
        call()
    assert isinstance(caught.value, ValueError)
    return caught.value.code


# --------------------------------------------------------------------------
# By hand
# --------------------------------------------------------------------------
def test_six_of_forty_years_give_no_career_and_no_amount():
    filled = (60_000.0, Origin.FILLED)
    career = _recorded(
        1950,
        {
            2005: filled,
            2006: 60_000.0,
            2007: filled,
            2008: 60_000.0,
            2009: filled,
            2010: 60_000.0,
        },
    )
    for rule in (ACCEPTED, AS_ZERO):
        result = complete_career(career, rule, INDEX)
        assert isinstance(result, NoCareer)
        assert result.reason is NoCareerReason.COVERAGE_TOO_LOW
        assert result.share_known == Fraction(3, 40)
        assert result.share_filled == Fraction(3, 40)
        assert amount_from(sum, result) == NoAmount((result,))


def test_somebody_whom_nobody_recorded_is_counted():
    nobody = _recorded(1950, {}, weight=7.0)
    marked = _recorded(1950, dict.fromkeys(range(1972, 2011)), pid=2)
    results = [complete_career(c, ACCEPTED, INDEX) for c in (nobody, marked)]
    assert {r.reason for r in results} == {NoCareerReason.NO_RECORD}
    (count,) = counts(results, year=2010)
    assert (count.reason, count.age, count.sex) == ("no_record", 60, "female")
    assert (count.people, count.weight, count.missing) == (2, 8.0, True)


def test_known_years_without_pay_are_a_true_zero_and_not_missing():
    years = dict.fromkeys(range(1972, 2012), 0.0)
    for unknown in ((), (1980, 1990, 2000, 2010)):
        career = _recorded(1950, years | dict.fromkeys(unknown))
        result = complete_career(career, ACCEPTED, INDEX)
        assert result.reason is NoCareerReason.KNOWN_NO_PAY
        (count,) = counts([result], year=2012)
        assert count.reason == "known_no_pay" and not count.missing


def test_an_unknown_year_takes_her_own_mean_or_zero_with_a_label():
    rule = CoverageRule(
        22, 24, Fraction(2, 3), UnknownYears.OWN_MEAN, "invented"
    )
    index = {2000: 100.0, 2001: 110.0, 2002: 121.0}
    career = _recorded(1978, {2000: 100.0, 2001: None, 2002: 121.0})
    result = complete_career(career, rule, index)
    assert result.years[2001] == pytest.approx(110.0)
    assert result.labels == ()
    zero = dataclasses.replace(rule, unknown_years=UnknownYears.ZERO)
    result = complete_career(career, zero, index)
    assert result.years == {2000: 100.0, 2001: 0.0, 2002: 121.0}
    assert result.labels == (UNKNOWN_YEARS_AS_ZERO,)


def test_her_own_zeros_count_in_her_mean():
    rule = CoverageRule(22, 24, Fraction(0), UnknownYears.OWN_MEAN, "invented")
    career = _recorded(1978, {2000: 0.0, 2001: None, 2002: 50.0})
    assert complete_career(career, rule, FLAT).years[2001] == 25.0


@pytest.mark.parametrize("origin", [*Origin][:3])
def test_filled_and_projected_pay_counts_in_her_mean(origin):
    # Ages 22 to 26. Three known years over their index: 1, 0 and 1. The
    # fourth, 260 over 130, is 2 whatever its origin. The mean is 1.
    rule = dataclasses.replace(ACCEPTED, last_age=26)
    index = dict(zip(range(2000, 2005), range(100, 150, 10), strict=True))
    pay = {2000: 100.0, 2001: 0.0, 2002: None, 2004: 140.0}
    career = _recorded(1978, pay | {2003: (260.0, origin)})
    result = complete_career(career, rule, index)
    assert result.years[2002] == pytest.approx(120.0)
    shares = (result.share_known, result.share_filled, result.share_projected)
    assert sum(shares) == Fraction(4, 5)


def test_pay_outside_the_ages_does_not_enter_her_mean():
    rule = CoverageRule(
        22, 24, Fraction(2, 3), UnknownYears.OWN_MEAN, "invented"
    )
    career = _recorded(
        1978, {1998: 900.0, 2000: 10.0, 2001: None, 2002: 20.0, 2003: 900.0}
    )
    assert complete_career(career, rule, FLAT).years[2001] == 15.0


def test_no_spouse_extra_while_her_own_benefit_is_unknown():
    def extra(his, hers):
        return max(0.0, sum(his.values()) / 2 - sum(hers.values()))

    his = complete_career(
        _recorded(1950, dict.fromkeys(range(1972, 2012), 100.0), sex="male"),
        ACCEPTED,
        INDEX,
    )
    hers = complete_career(_recorded(1950, {}), ACCEPTED, INDEX)
    assert amount_from(extra, his, hers) == NoAmount((hers,))
    # A wife who is known never to have had pay has a known zero.
    never_paid = complete_career(
        _recorded(1950, dict.fromkeys(range(1972, 2012), 0.0)),
        ACCEPTED,
        INDEX,
    )
    assert amount_from(extra, his, never_paid) == 2_000.0
    assert amount_from(extra, never_paid, his) == NoAmount((never_paid,))
    refused = _code(lambda: amount_from(extra, his, dict(his.years)))
    assert refused == "CAREER_REQUIRED"


def test_pay_at_18_to_27_gives_forty_quarters():
    pay = {year: INDEX[year] for year in range(1978, 1988)}
    rest = dict.fromkeys(range(1988, 2022), 0.0)
    result = complete_career(_recorded(1960, pay | rest), ACCEPTED, INDEX)
    quarters = sum(
        min(4, int(amount // (0.024 * INDEX[year])))
        for year, amount in result.years.items()
    )
    assert quarters == 40
    assert min(result.years) == 1978


def test_the_share_runs_from_22_whatever_is_on_record_before():
    early = dict.fromkeys(range(1978, 1982), 100.0)
    some = dict.fromkeys(range(1982, 2013), 100.0)
    result = complete_career(_recorded(1960, early | some), ACCEPTED, FLAT)
    assert result.reason is NoCareerReason.COVERAGE_TOO_LOW
    assert result.share_known == Fraction(31, 40)
    some[2013] = 100.0
    result = complete_career(_recorded(1960, early | some), ACCEPTED, FLAT)
    assert isinstance(result, Career) and result.share_known == Fraction(4, 5)


def test_the_share_ends_the_year_before_the_claim():
    years = dict.fromkeys(range(1972, 2000), 100.0)
    unclaimed = complete_career(_recorded(1950, years), ACCEPTED, FLAT)
    assert unclaimed.reason is NoCareerReason.COVERAGE_TOO_LOW
    claimed = complete_career(
        _recorded(1950, years, claim=2000), ACCEPTED, FLAT
    )
    assert claimed.share_known == 1 and max(claimed.years) == 1999
    late = complete_career(_recorded(1950, years, claim=2020), ACCEPTED, FLAT)
    assert late.share_known == Fraction(28, 40)


def test_records_that_end_in_2010_reach_32_years_only_up_to_1957():
    def career(birth, claim=None):
        years = dict.fromkeys(range(birth + 22, 2011), 100.0)
        return complete_career(
            _recorded(birth, years, claim=claim), ACCEPTED, FLAT
        )

    assert career(1957).share_known == Fraction(32, 40)
    assert isinstance(career(1957), Career)
    assert career(1958).reason is NoCareerReason.COVERAGE_TOO_LOW
    assert career(1958).share_known == Fraction(31, 40)
    # An early claim ends the years that have to be covered.
    claimed = career(1958, claim=2010)
    assert isinstance(claimed, Career) and claimed.share_known == 1
    assert sorted(claimed.years) == list(range(1980, 2011))


def test_a_result_names_the_rule_that_it_was_completed_under():
    shorter = dataclasses.replace(ACCEPTED, last_age=60)
    softer = dataclasses.replace(ACCEPTED, least_share=Fraction(1, 2))
    rules = (ACCEPTED, AS_ZERO, shorter, softer)
    whole = _recorded(1950, dict.fromkeys(range(1972, 2012), 100.0))
    for record, kind in ((whole, Career), (_recorded(1950, {}), NoCareer)):
        results = [complete_career(record, rule, FLAT) for rule in rules]
        assert {type(result) for result in results} == {kind}
        assert [result.rule for result in results] == list(rules)
        assert len(set(result.rule for result in results)) == 4


def test_unknown_years_outside_the_ages_are_listed_and_not_filled():
    years = dict.fromkeys(range(1972, 2012), 100.0)
    career = _recorded(1950, years | {1970: None, 1971: 5.0, 2012: None})
    for rule in (ACCEPTED, AS_ZERO):
        result = complete_career(career, rule, FLAT)
        assert result.unknown_outside == (1970, 2012)
        assert result.years == years | {1971: 5.0}
        assert result.labels == ()


def test_the_three_shares_are_shown_apart():
    years = dict.fromkeys(range(1972, 1992), 100.0)
    years |= dict.fromkeys(range(1992, 1996), (100.0, Origin.FILLED))
    years |= dict.fromkeys(range(1996, 2004), (100.0, Origin.PROJECTED))
    result = complete_career(_recorded(1950, years), ACCEPTED, FLAT)
    assert isinstance(result, Career)
    assert result.share_known == Fraction(20, 40)
    assert result.share_filled == Fraction(4, 40)
    assert result.share_projected == Fraction(8, 40)


# --------------------------------------------------------------------------
# Years before somebody came to the country
# --------------------------------------------------------------------------
#: Average pay in each of the 34 years from 1978 to 2011: ages 28 to 61 of
#: somebody born in 1950, so 1972 to 1977 are unknown.
SINCE_1978 = {year: INDEX[year] for year in range(1978, 2012)}


def _born_1950(entered, rule=ACCEPTED, years=SINCE_1978):
    return complete_career(
        _recorded(1950, years, entered=entered), rule, INDEX
    )


def test_years_before_she_came_are_not_filled_with_later_pay():
    result = _born_1950(1978)
    assert isinstance(result, NoCareer)
    assert result.reason is NoCareerReason.BEFORE_ENTRY
    assert result.share_known == Fraction(34, 40)
    assert amount_from(sum, result) == NoAmount((result,))
    (count,) = counts([result], year=2012)
    assert (count.reason, count.people) == ("before_entry", 1)
    assert count.missing


def test_a_career_says_that_the_entry_year_is_unknown():
    here = _born_1950(BORN_HERE)
    assert here.labels == ()
    for year in range(1972, 1978):
        assert here.years[year] == pytest.approx(INDEX[year])
    unknown = _born_1950(ENTRY_UNKNOWN)
    assert unknown.labels == (ENTRY_YEAR_UNKNOWN,)
    assert dataclasses.replace(unknown, labels=()) == here
    # With nothing to fill there is nothing to say.
    whole = dict.fromkeys(range(1972, 2012), 100.0)
    assert _born_1950(ENTRY_UNKNOWN, years=whole).labels == ()


@pytest.mark.parametrize("entered", [1978, ENTRY_UNKNOWN, BORN_HERE])
def test_with_zeros_the_career_stands_whenever_she_came(entered):
    result = _born_1950(entered, AS_ZERO)
    assert result.labels == (UNKNOWN_YEARS_AS_ZERO,)
    assert result.years == SINCE_1978 | dict.fromkeys(range(1972, 1978), 0.0)


def test_only_unknown_years_at_the_ages_of_the_rule_count():
    years = dict.fromkeys(range(1972, 2012), 100.0) | {1971: None, 1980: None}
    # Came at 20: the unknown year at 21 is outside, the one at 30 after.
    assert _born_1950(1970, years=years) == _born_1950(BORN_HERE, years=years)
    # Came at 30: the years before are on record, and 1980 is the first year.
    assert _born_1950(1980, years=years) == _born_1950(BORN_HERE, years=years)
    result = _born_1950(1981, years=years)
    assert result.reason is NoCareerReason.BEFORE_ENTRY


def _came_1998(entered, rule, more=None):
    """Born in 1975, $40,000 in each even year from 1998 to 2010.

    The odd years are filled as the career code fills them, 1997 from 1998
    alone. Projected pay runs to 2036, the year of age 61.
    """
    years = {year: 40_000.0 for year in range(1998, 2011, 2)}
    filled = (40_000.0, Origin.FILLED)
    years |= dict.fromkeys(range(1997, 2010, 2), filled)
    projected = (40_000.0, Origin.PROJECTED)
    years |= dict.fromkeys(range(2011, 2037), projected)
    career = _recorded(1975, years | (more or {}), entered=entered)
    return career, complete_career(career, rule, FLAT)


def test_a_year_filled_from_pay_after_the_entry_is_unknown():
    _, result = _came_1998(1998, ACCEPTED)
    assert isinstance(result, NoCareer)
    assert result.reason is NoCareerReason.BEFORE_ENTRY
    assert (result.share_known, result.share_filled) == (
        Fraction(7, 40),
        Fraction(6, 40),
    )
    _, result = _came_1998(1998, AS_ZERO)
    assert result.years[1997] == 0.0
    assert set(result.years) == set(range(1997, 2037))
    assert sum(result.years.values()) == 39 * 40_000.0
    assert result.labels == (UNKNOWN_YEARS_AS_ZERO,)


def test_only_filled_years_before_the_entry_become_unknown():
    unknown = CareerYear(None, Origin.UNKNOWN)
    filled = CareerYear(40_000.0, Origin.FILLED)
    # The year of entry itself stays filled, and so does each year after.
    career, result = _came_1998(1997, ACCEPTED)
    assert career.years[1997] == filled and isinstance(result, Career)
    # Nothing changes for somebody born here or without a known entry year.
    for entered in (BORN_HERE, ENTRY_UNKNOWN):
        career, result = _came_1998(entered, ACCEPTED)
        assert career.years[1997] == filled
        assert result.years[1997] == 40_000.0 and result.labels == ()
    # People come, leave and come back: recorded pay before stays known.
    more = {1996: 5_000.0, 1994: 0.0, 1995: (2_500.0, Origin.FILLED)}
    career, result = _came_1998(2001, AS_ZERO, more)
    became = {year for year, item in career.years.items() if item == unknown}
    assert became == {1995, 1997, 1999}
    assert career.years[1996] == CareerYear(5_000.0, Origin.KNOWN)
    assert result.years[1996] == 5_000.0 and result.years[1998] == 40_000.0
    # 1995 lies before the ages of the rule, so it's listed there.
    assert result.unknown_outside == (1995,)


def test_a_record_without_pay_since_a_late_entry_is_before_entry():
    # She came at 28 and never had pay since: nobody knows the years before.
    years = dict.fromkeys(range(1978, 2012), 0.0)
    result = _born_1950(1978, years=years)
    assert result.reason is NoCareerReason.BEFORE_ENTRY
    assert amount_from(sum, result) == NoAmount((result,))
    # With zeros for unknown years she has no pay, and the rule tells why.
    result = _born_1950(1978, AS_ZERO, years=years)
    assert result.reason is NoCareerReason.KNOWN_NO_PAY
    assert result.rule == AS_ZERO and result.share_known == Fraction(34, 40)


def test_the_share_is_asked_before_the_entry_year():
    since = {year: INDEX[year] for year in range(1985, 2012)}
    for entered in (1985, ENTRY_UNKNOWN, BORN_HERE):
        result = _born_1950(entered, years=since)
        assert result.reason is NoCareerReason.COVERAGE_TOO_LOW
        assert result.share_known == Fraction(27, 40)


# --------------------------------------------------------------------------
# Properties
# --------------------------------------------------------------------------
def _drawn(draw, birth=1950, unknown=0.15):
    years = {}
    for year in range(birth + 18, birth + 65):
        pay = draw.choice([0.0, 30_000.0, 61_234.5])
        years[year] = None if draw.random() < unknown else pay
    return years


def test_with_nothing_unknown_the_career_is_the_record():
    draw = random.Random(3)
    for _ in range(50):
        years = _drawn(draw, unknown=0.0) | {1980: 1.0}
        for rule in (
            ACCEPTED,
            AS_ZERO,
            CoverageRule(30, 40, Fraction(1), UnknownYears.ZERO, "invented"),
        ):
            result = complete_career(_recorded(1950, years), rule, {})
            assert result.years == years and result.labels == ()


def test_more_unknown_years_never_make_a_career():
    draw = random.Random(4)
    seen = set()
    for _ in range(300):
        years = _drawn(draw, unknown=draw.choice([0.0, 0.1, 0.2, 0.3]))
        order = list(years)
        draw.shuffle(order)
        lost = False
        for year in [None, *order]:
            if year is not None:
                years[year] = None
            result = complete_career(_recorded(1950, years), ACCEPTED, INDEX)
            seen.add(type(result))
            assert not (lost and isinstance(result, Career))
            lost = lost or isinstance(result, NoCareer)
    assert seen == {Career, NoCareer}


def test_counts_add_up_to_all_people_and_all_weight():
    draw = random.Random(5)
    results = [
        complete_career(
            _recorded(
                birth := draw.randrange(1940, 1960),
                _drawn(draw, birth, draw.choice([0.1, 0.5, 1.0])),
                pid=pid,
                sex=draw.choice(["female", "male"]),
                weight=float(draw.randrange(1, 9)),
            ),
            ACCEPTED,
            INDEX,
        )
        for pid in range(300)
    ]
    found = counts(results, year=2010)
    assert {"career", "coverage_too_low", "no_record"} == {
        c.reason for c in found
    }
    assert sum(c.people for c in found) == 300
    assert sum(c.weight for c in found) == sum(
        r.person.weight for r in results
    )


# --------------------------------------------------------------------------
# From the cohort
# --------------------------------------------------------------------------
@pytest.fixture(scope="module")
def raw():
    return invented.invented_psid2010_inputs(
        seed=7, claiming_pmf=invented.invented_claiming_pmf()
    )


@pytest.fixture(scope="module")
def cohort(raw):
    return psid2010.build_psid2010_cohort(raw)


def _born_here(cohort):
    return dict.fromkeys(cohort.persons["person_id"], BORN_HERE)


def test_the_cohort_keeps_its_marks_and_gets_early_pay_back(raw, cohort):
    careers = careers_with_origin(
        cohort,
        raw.observed_earnings,
        claim_years={},
        entry_years=_born_here(cohort),
    )
    assert set(careers) == set(cohort.persons["person_id"])
    panel = raw.observed_earnings.dropna(subset=["earnings"])
    panel = panel.groupby(["person_id", "period"])["earnings"].sum()
    marks = {"observed": "known", "gap_imputed": "filled"}
    births = cohort.persons.set_index("person_id")["birth_year"]
    for row in cohort.careers.itertuples(index=False):
        item = careers[row.person_id].years[row.year]
        assert item.origin == marks.get(row.provenance, "unknown")
        if row.provenance == "unknown":
            assert item.amount is None
        else:
            assert item.amount == row.earnings
    early = 0
    for pid, career in careers.items():
        for year, item in career.years.items():
            if year >= max(1968, births[pid] + 22):
                continue
            if (pid, year) in panel.index:
                early += 1
                assert item == CareerYear(panel[pid, year], Origin.KNOWN)
            else:
                assert item == CareerYear(None, Origin.UNKNOWN)
    assert early == sum(
        year < births[pid] + 22
        for pid, year in panel.index
        if pid in births.index and year <= 2010
    )


def test_pay_before_22_comes_back_from_the_panel(raw):
    births = psid2010.build_psid2010_cohort(raw).persons
    young = births.loc[births["birth_year"] >= 1955].iloc[0]
    pid, year = int(young.person_id), int(young.birth_year) + 19
    template = raw.observed_earnings.iloc[[0]]
    extra = template.assign(person_id=pid, period=year, earnings=4_321.0)
    extra["age"] = 19
    kept = raw.observed_earnings
    kept = kept[~((kept["person_id"] == pid) & (kept["period"] == year))]
    panel = pd.concat([kept, extra], ignore_index=True)
    again = psid2010.build_psid2010_cohort(
        dataclasses.replace(raw, observed_earnings=panel, provenance={})
    )
    career = careers_with_origin(
        again,
        panel,
        claim_years={pid: 2009},
        entry_years=_born_here(again),
    )[pid]
    assert career.years[year] == CareerYear(4_321.0, Origin.KNOWN)
    assert career.claim_year == 2009


def test_the_cohort_fills_a_year_before_the_entry_and_it_is_taken_back(raw):
    births = psid2010.build_psid2010_cohort(raw).persons
    young = births[births["birth_year"].between(1955, 1975)].iloc[0]
    pid, birth = int(young["person_id"]), int(young["birth_year"])
    panel = raw.observed_earnings
    row = panel.iloc[[0]].assign(person_id=pid, earnings=40_000.0)
    rows = [
        row.assign(period=year, age=year - birth)
        for year in range(1998, 2011, 2)
    ]
    panel = pd.concat([panel[panel["person_id"] != pid], *rows])
    panel = panel.reset_index(drop=True)
    cohort = psid2010.build_psid2010_cohort(
        dataclasses.replace(raw, observed_earnings=panel, provenance={})
    )
    built = cohort.careers.set_index(["person_id", "year"])
    assert built.loc[(pid, 1997), "provenance"] == "gap_imputed"
    assert built.loc[(pid, 1997), "earnings"] == 40_000.0
    rule = dataclasses.replace(
        ACCEPTED, first_age=1997 - birth, last_age=2010 - birth
    )
    found = {}
    for entered in (1998, BORN_HERE):
        entry = _born_here(cohort) | {pid: entered}
        career = careers_with_origin(
            cohort, panel, claim_years={}, entry_years=entry
        )[pid]
        found[entered] = complete_career(career, rule, FLAT)
    assert found[1998].reason is NoCareerReason.BEFORE_ENTRY
    assert found[1998].share_known == Fraction(7, 14)
    assert found[1998].share_filled == Fraction(6, 14)
    assert found[BORN_HERE].years[1997] == 40_000.0


def test_a_panel_that_goes_on_after_the_cohort_year_is_no_mismatch(
    raw, cohort
):
    panel = raw.observed_earnings
    later = panel[panel["period"] == 2010].assign(period=2012)
    assert len(later)
    longer = pd.concat([panel, later], ignore_index=True)
    entry = _born_here(cohort)
    assert careers_with_origin(
        cohort, longer, claim_years={}, entry_years=entry
    ) == careers_with_origin(cohort, panel, claim_years={}, entry_years=entry)


def test_every_member_needs_an_entry(raw, cohort):
    first, second, third, *_ = (int(p) for p in cohort.persons["person_id"])
    entry = _born_here(cohort) | {second: 1978, third: ENTRY_UNKNOWN}

    def read(entry_years):
        return careers_with_origin(
            cohort,
            raw.observed_earnings,
            claim_years={},
            entry_years=entry_years,
        )

    careers = read(entry)
    entered = [careers[pid].entered for pid in (first, second, third)]
    assert entered == [BORN_HERE, 1978, ENTRY_UNKNOWN]
    del entry[second]
    assert _code(lambda: read(entry)) == "ENTRY_YEAR_MISSING"
    assert _code(lambda: read({})) == "ENTRY_YEAR_MISSING"


def test_careers_without_the_mark_are_refused(raw, cohort):
    panel = raw.observed_earnings

    def read(cohort, panel=panel, claims=None):
        return careers_with_origin(
            cohort,
            panel,
            claim_years=claims or {},
            entry_years=_born_here(cohort),
        )

    bare = dataclasses.replace(
        cohort, careers=cohort.careers.drop(columns="provenance")
    )
    assert _code(lambda: read(bare)) == "ORIGIN_MISSING"
    strange = dataclasses.replace(
        cohort, careers=cohort.careers.assign(provenance="guessed")
    )
    assert _code(lambda: read(strange)) == "ORIGIN_MISSING"
    prepared = prepare_track_a_cohort(cohort, data_provenance="invented")
    assert _code(lambda: read(prepared)) == "ORIGIN_MISSING"
    assert _code(lambda: read(cohort, panel.iloc[1:])) == "PANEL_MISMATCH"
    narrow = panel.drop(columns="period")
    assert _code(lambda: read(cohort, narrow)) == "PANEL_INVALID"
    assert _code(lambda: read(cohort, claims={-1: 2000})) == (
        "CLAIM_WITHOUT_PERSON"
    )
    twice = dataclasses.replace(
        cohort, careers=pd.concat([cohort.careers, cohort.careers.iloc[[0]]])
    )
    assert _code(lambda: read(twice)) == "YEAR_TWICE"


# --------------------------------------------------------------------------
# An independent check, and refusals
# --------------------------------------------------------------------------
def test_known_careers_give_the_same_average_as_the_raw_record():
    params = invented_parameters()
    draw = random.Random(6)
    birth = 1945
    for _ in range(20):
        years = {
            year: draw.choice([0.0, 0.5, 1.0, 2.0]) * INDEX[year]
            for year in range(birth + 22, birth + 62)
        }
        years[1980] = INDEX[1980]
        result = complete_career(_recorded(birth, years), ACCEPTED, INDEX)
        want = benefits.aime(years, birth, params)
        assert statutory_aime.aime(result.years, birth, params) == want
        table = initial_aime_at_62(
            pd.DataFrame(
                [
                    {"person_id": 1, "year": y, "earnings": a}
                    for y, a in result.years.items()
                ]
            ),
            pd.DataFrame({"person_id": [1], "birth_year": [birth]}),
            params,
            analysis_year=2010,
            convention=AIME_CONVENTIONS["mint8_initial_aime"],
        ).frame
        assert table["aime"].tolist() == [want]


@pytest.mark.parametrize(
    "change",
    [
        {"source": " "},
        {"source": None},
        {"least_share": Fraction(6, 5)},
        {"least_share": Fraction(-1, 5)},
        {"least_share": 0.8},
        {"first_age": -1},
        {"last_age": 121},
        {"first_age": 62},
        {"unknown_years": "zero"},
    ],
)
def test_a_rule_that_says_too_little_is_refused(change):
    refused = _code(lambda: dataclasses.replace(ACCEPTED, **change))
    assert refused == "COVERAGE_RULE_INVALID"


def test_other_refusals_name_their_reason():
    with pytest.raises(TypeError):
        CoverageRule()
    years = dict.fromkeys(range(1972, 2010), 100.0)
    career = _recorded(1950, years)

    def complete(rule=ACCEPTED, index=INDEX, career=career):
        return complete_career(career, rule, index)

    assert _code(lambda: complete(rule=None)) == "COVERAGE_RULE_MISSING"
    assert _code(lambda: complete(career=years)) == "ORIGIN_MISSING"
    short = {year: INDEX[year] for year in range(1972, 2011)}
    with pytest.raises(CareerCoverageError, match="no 2011") as caught:
        complete(index=short)
    assert caught.value.code == "WAGE_INDEX_MISSING"
    bad = INDEX | {2010: 0.0}
    assert _code(lambda: complete(index=bad)) == "WAGE_INDEX_NOT_POSITIVE"
    early = _recorded(1950, years, claim=1972)
    assert _code(lambda: complete(career=early)) == "NO_YEARS_TO_COVER"
    anything = dataclasses.replace(ACCEPTED, least_share=Fraction(0))
    outside = _recorded(1950, {1970: 5.0})
    assert _code(lambda: complete(anything, career=outside)) == "NO_OWN_YEARS"
    for entered in (None, float("nan"), 1978.0, "here"):
        refused = _code(lambda e=entered: _recorded(1950, years, entered=e))
        assert refused == "NUMBER_INVALID"
    assert _code(lambda: CareerYear(0.0, Origin.UNKNOWN)) == "NUMBER_INVALID"
    assert _code(lambda: CareerYear(None, Origin.KNOWN)) == "NUMBER_INVALID"
    assert _code(lambda: CareerYear(1.0, "known")) == "ORIGIN_MISSING"
    assert _code(lambda: counts([years], year=2010)) == "CAREER_REQUIRED"


# --------------------------------------------------------------------------
# What earlier reviews found elsewhere
# --------------------------------------------------------------------------
NOT_WHOLE = [
    *(True, np.True_, 1950.0, "1950", " ", None, float("nan"), pd.NA),
    np.timedelta64(1950, "D"),
]
NOT_AN_AMOUNT = [
    *(True, "5", None, pd.NA, float("nan"), float("inf"), -1.0),
    *(Decimal(5), 10**400, np.ma.masked, np.timedelta64(5, "D")),
]


def _refusal(call):
    with pytest.raises(CareerCoverageError) as caught:
        call()
    return caught.value


@pytest.mark.parametrize("bad", NOT_WHOLE, ids=repr)
def test_only_whole_numbers_name_people_and_years(bad):
    years = {1990: 5.0}
    for call in (
        lambda: Person(bad, 1950, "female", 1.0),
        lambda: Person(1, bad, "female", 1.0),
        lambda: _recorded(1950, {bad: 5.0}),
        lambda: _recorded(1950, years, entered=bad),
        lambda: counts([], year=bad),
    ):
        assert _code(call) == "NUMBER_INVALID"
    if bad is not None:
        assert _code(lambda: _recorded(1950, years, claim=bad)) == (
            "NUMBER_INVALID"
        )
    for name in ("first_age", "last_age"):
        refused = _code(
            lambda n=name: dataclasses.replace(ACCEPTED, **{n: bad})
        )
        assert refused == "COVERAGE_RULE_INVALID"


@pytest.mark.parametrize("bad", NOT_AN_AMOUNT, ids=lambda v: repr(v)[:20])
def test_only_finite_numbers_are_amounts(bad):
    assert _code(lambda: Person(1, 1950, "female", bad)) == "NUMBER_INVALID"
    assert _code(lambda: CareerYear(bad, Origin.KNOWN)) == "NUMBER_INVALID"
    career = _recorded(1950, SINCE_1978)
    index = INDEX | {1990: bad}
    assert _code(lambda: complete_career(career, ACCEPTED, index)) == (
        "WAGE_INDEX_NOT_POSITIVE"
    )


def test_a_person_needs_a_sex():
    for bad in (None, "", " ", "\t", float("nan"), pd.NA, 1):
        assert _code(lambda b=bad: Person(1, 1950, b, 1.0)) == "SEX_MISSING"


def test_narrow_numpy_numbers_give_the_same_career():
    years = dict.fromkeys(range(1972, 2011), 100.0)
    rule = dataclasses.replace(
        ACCEPTED,
        first_age=np.int8(22),
        last_age=np.int8(61),
        least_share=Fraction(np.int8(4), np.int8(5)),
    )
    assert rule == ACCEPTED
    assert type(rule.least_share.numerator) is int
    narrow = _recorded(
        np.int16(1950),
        {np.int16(year): np.float32(pay) for year, pay in years.items()},
        claim=np.int16(2012),
        entered=np.int16(1972),
        pid=np.int64(1),
        weight=np.float32(1),
    )
    plain = _recorded(1950, years, claim=2012, entered=1972)
    result = complete_career(narrow, rule, INDEX)
    assert result == complete_career(plain, ACCEPTED, INDEX)
    assert result.share_known == Fraction(39, 40)


def test_years_that_do_not_say_where_pay_comes_from_are_refused():
    person = Person(1, 1950, "female", 1.0)
    for years in (None, [1990], {1990: 5.0}, {1990: None}):
        assert _code(
            lambda y=years: RecordedCareer(person, y, None, BORN_HERE)
        ) == ("ORIGIN_MISSING")
    assert _code(lambda: RecordedCareer(1, {}, None, BORN_HERE)) == (
        "PERSON_REQUIRED"
    )


def test_a_year_of_entry_before_the_birth_is_refused():
    # 0 stands for "not known" in many sources; it would read as BORN_HERE.
    for entered in (0, 1949):
        assert _code(lambda e=entered: _born_1950(e)) == "ENTRY_BEFORE_BIRTH"
    assert _born_1950(1950) == _born_1950(BORN_HERE)


def test_the_year_of_entry_itself_may_be_filled():
    years = dict.fromkeys(range(1972, 2012), 100.0) | {1980: None}
    assert isinstance(_born_1950(1980, years=years), Career)
    assert _born_1950(1981, years=years).reason is NoCareerReason.BEFORE_ENTRY


def test_changing_the_years_afterwards_changes_no_career():
    years = {year: CareerYear(100.0, Origin.KNOWN) for year in SINCE_1978}
    person = Person(1, 1950, "female", 1.0)
    career = RecordedCareer(person, years, None, BORN_HERE)
    before = complete_career(career, ACCEPTED, INDEX)
    years.clear()
    assert complete_career(career, ACCEPTED, INDEX) == before
    # And a benefit that changes its history doesn't change the career.
    assert amount_from(lambda history: history.clear() or 1.0, before) == 1.0
    assert complete_career(career, ACCEPTED, INDEX) == before


def test_the_order_of_the_years_changes_nothing():
    draw = random.Random(8)
    years = dict.fromkeys(range(1972, 2012), 0.1) | {
        year: draw.random() * 1e5 for year in range(1978, 2005)
    }
    years |= {1990: None, 1985: None}
    index = list(INDEX.items())
    first = complete_career(_recorded(1950, years), ACCEPTED, INDEX)
    for _ in range(20):
        items = list(years.items())
        draw.shuffle(items)
        draw.shuffle(index)
        career = _recorded(1950, dict(items))
        assert complete_career(career, ACCEPTED, dict(index)) == first


@pytest.mark.parametrize("pay", [0.0, 5.0])
def test_a_mean_needs_a_known_year_at_the_ages_whatever_the_pay(pay):
    anything = dataclasses.replace(ACCEPTED, least_share=Fraction(0))
    outside = _recorded(1950, {1970: pay})
    assert _code(lambda: complete_career(outside, anything, INDEX)) == (
        "NO_OWN_YEARS"
    )


def test_an_index_that_is_none_is_refused_by_name():
    career = _recorded(1950, SINCE_1978)
    assert _code(lambda: complete_career(career, ACCEPTED, None)) == (
        "WAGE_INDEX_MISSING"
    )


def test_a_person_counts_once_and_only_once_born():
    result = _born_1950(BORN_HERE)
    refused = _refusal(lambda: counts([result, result], year=2010))
    assert refused.code == "PERSON_TWICE"
    refused = _refusal(lambda: counts([result], year=1949))
    assert refused.code == "YEAR_BEFORE_BIRTH"
    (count,) = counts([result], year=1950)
    assert count.age == 0
    assert counts([], year=2010) == ()


def test_a_weight_of_zero_still_counts_a_person():
    career = _recorded(1950, SINCE_1978, weight=0.0)
    (count,) = counts([complete_career(career, ACCEPTED, INDEX)], year=2010)
    assert (count.people, count.weight) == (1, 0.0)


def test_refusals_print_no_number_weight_or_pay():
    odd = 987654
    known = Origin.KNOWN
    anything = dataclasses.replace(ACCEPTED, least_share=Fraction(0))
    result = complete_career(
        _recorded(1950, SINCE_1978, pid=odd), ACCEPTED, INDEX
    )
    for call in (
        lambda: Person(float(odd), 1950, "female", 1.0),
        lambda: Person(1, 1950, "female", -odd),
        lambda: CareerYear(-odd, known),
        lambda: complete_career(
            _recorded(1950, {1990: 5.0}, claim=1960, pid=odd), ACCEPTED, FLAT
        ),
        lambda: complete_career(
            _recorded(1950, {1970: 5.0}, pid=odd), anything, FLAT
        ),
        lambda: counts([result, result], year=2010),
    ):
        assert str(odd) not in str(_refusal(call))


def _read(cohort, panel, claims=None, entry=None):
    return careers_with_origin(
        cohort,
        panel,
        claim_years={} if claims is None else claims,
        entry_years=_born_here(cohort) if entry is None else entry,
    )


def _with(frame, row, column, value):
    """A copy with one cell changed, and mixed kinds allowed."""
    changed = frame.astype({column: object})
    changed.iloc[row, changed.columns.get_loc(column)] = value
    return changed


def test_the_tables_name_the_same_people_once(raw, cohort):
    panel, persons = raw.observed_earnings, cohort.persons
    first = int(persons["person_id"].iloc[0])
    careers = cohort.careers
    entry = _born_here(cohort)
    cases = {
        "PERSON_TWICE": (
            {"persons": pd.concat([persons, persons.iloc[[0]]])},
            entry,
        ),
        "CAREER_WITHOUT_PERSON": (
            {"persons": persons.iloc[1:]},
            {pid: BORN_HERE for pid in entry if pid != first},
        ),
        "CAREER_MISSING": (
            {"careers": careers[careers["person_id"] != first]},
            entry,
        ),
        "ENTRY_WITHOUT_PERSON": ({}, entry | {-5: BORN_HERE}),
    }
    for code, (change, entries) in cases.items():
        changed = dataclasses.replace(cohort, **change)
        refused = _refusal(
            lambda c=changed, e=entries: _read(c, panel, entry=e)
        )
        assert refused.code == code
        assert str(first) not in str(refused)


@pytest.mark.parametrize("bad", NOT_WHOLE, ids=repr)
def test_the_tables_take_only_whole_numbers(raw, cohort, bad):
    panel, persons = raw.observed_earnings, cohort.persons
    for column in ("person_id", "birth_year"):
        changed = dataclasses.replace(
            cohort, persons=_with(persons, 0, column, bad)
        )
        entry = _born_here(cohort)
        assert _code(lambda c=changed, e=entry: _read(c, panel, entry=e)) == (
            "NUMBER_INVALID"
        )
    for column in ("person_id", "year"):
        changed = dataclasses.replace(
            cohort, careers=_with(cohort.careers, 0, column, bad)
        )
        assert _code(lambda c=changed: _read(c, panel)) == "NUMBER_INVALID"
    for column in ("person_id", "period"):
        changed = _with(panel, 0, column, bad)
        assert _code(lambda c=changed: _read(cohort, c)) == "PANEL_INVALID"
    assert _code(lambda: _read(cohort, panel, claims={bad: 2000})) == (
        "NUMBER_INVALID"
    )
    entry = _born_here(cohort) | {bad: BORN_HERE}
    assert _code(lambda: _read(cohort, panel, entry=entry)) == "NUMBER_INVALID"


def test_missing_columns_and_tables_are_refused_by_name(raw, cohort):
    panel = raw.observed_earnings
    for name, column in (
        ("persons", "sex"),
        ("persons", "weight"),
        ("persons", "person_id"),
        ("careers", "earnings"),
        ("careers", "year"),
    ):
        table = getattr(cohort, name).drop(columns=column)
        changed = dataclasses.replace(cohort, **{name: table})
        entry = _born_here(cohort)
        assert _code(lambda c=changed, e=entry: _read(c, panel, entry=e)) == (
            "COHORT_INVALID"
        )
    assert _code(lambda: _read(cohort, None)) == "PANEL_INVALID"
    for claims, entry, code in (
        (None, _born_here(cohort), "CLAIM_YEARS_MISSING"),
        ({}, None, "ENTRY_YEAR_MISSING"),
    ):
        assert (
            _code(
                lambda c=claims, e=entry: careers_with_origin(
                    cohort, panel, claim_years=c, entry_years=e
                )
            )
            == code
        )


def test_odd_cells_beside_a_member_are_refused(raw, cohort):
    panel, persons = raw.observed_earnings, cohort.persons
    for bad in (float("nan"), pd.NA, " "):
        changed = dataclasses.replace(
            cohort, persons=_with(persons, 0, "sex", bad)
        )
        assert _code(lambda c=changed: _read(c, panel)) == "SEX_MISSING"
    changed = dataclasses.replace(
        cohort, persons=_with(persons, 0, "weight", "1")
    )
    assert _code(lambda: _read(changed, panel)) == "NUMBER_INVALID"
    row = cohort.careers["provenance"].tolist().index("observed")
    pay = str(cohort.careers["earnings"].iloc[row])
    changed = dataclasses.replace(
        cohort, careers=_with(cohort.careers, row, "earnings", pay)
    )
    assert _code(lambda: _read(changed, panel)) == "NUMBER_INVALID"
    member = panel["person_id"].isin(persons["person_id"]).tolist().index(True)
    for bad in (True, "100", float("inf")):
        changed = _with(panel, member, "earnings", bad)
        assert _code(lambda c=changed: _read(cohort, c)) == "NUMBER_INVALID"


def test_a_negative_row_is_not_hidden_by_another_one(raw, cohort):
    panel = raw.observed_earnings
    member = panel["person_id"].isin(cohort.persons["person_id"])
    row = panel[member & (panel["period"] <= 2010)].iloc[[0]]
    pay = float(row["earnings"].iloc[0])
    rows = [panel.drop(row.index)]
    rows += [row.assign(earnings=part) for part in (pay + 50.0, -50.0)]
    changed = pd.concat(rows, ignore_index=True)
    assert _code(lambda: _read(cohort, changed)) == "NUMBER_INVALID"


def test_shuffled_tables_with_other_labels_give_the_same(raw):
    thirds = pd.concat(
        [
            raw.observed_earnings.assign(
                earnings=raw.observed_earnings["earnings"] * part
            )
            for part in (0.1, 0.27, 0.63)
        ]
    )
    inputs = dataclasses.replace(
        raw,
        observed_earnings=thirds.reset_index(drop=True),
        provenance={},
    )
    cohort = psid2010.build_psid2010_cohort(inputs)
    first = _read(cohort, inputs.observed_earnings)
    mixed = dataclasses.replace(
        cohort,
        persons=cohort.persons.sample(frac=1, random_state=1),
        careers=cohort.careers.sample(frac=1, random_state=2),
    )
    kept = [mixed.persons.copy(), mixed.careers.copy(), thirds.copy()]
    # ``thirds`` gives each label three times.
    assert _read(mixed, thirds.sample(frac=1, random_state=3)) == first
    for before, after in zip(
        kept, [mixed.persons, mixed.careers, thirds], strict=True
    ):
        pd.testing.assert_frame_equal(before, after)
