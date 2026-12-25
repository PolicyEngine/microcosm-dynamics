"""Careers that keep unknown years unknown. Invented people only."""

from __future__ import annotations

import dataclasses
import random
from fractions import Fraction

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
