"""Full retirement ages for invented workers with declared coverage."""

import calendar
import hashlib
import inspect
import random
from contextlib import nullcontext
from dataclasses import fields, replace
from datetime import date, timedelta
from fractions import Fraction
from types import SimpleNamespace

import pytest

from populace_dynamics.track_b import gross_benefits as g
from populace_dynamics.track_b import insured_status as i
from populace_dynamics.track_b._provenance import _check_seal
from tests.test_track_b_insured_status import compute, history
from tests.track_b_gross_benefit_support import (
    FULL_RETIREMENT_AGE_SCHEDULE,
    result_fields,
    ssa_params,
)

BIRTH = date(1970, 5, 10)
OBS = i.EarningsProvenance.OBSERVED
UNKNOWN = i.EarningsProvenance.UNKNOWN
Reason = i.InsuredUnsupportedReason
Kind = i.InsuredTest
TODAY = ((1869, 780), *FULL_RETIREMENT_AGE_SCHEDULE)
AGES = (67, 69, 70)
CAP = {67: date(2037, 3, 31), 69: date(2039, 3, 31), 70: date(2040, 3, 31)}


def _person(age=67, birth=BIRTH, **facts):
    values = dict(
        sex=i.Sex.FEMALE,
        sspa211_applies=False,
        sspa211_provenance=OBS,
        prior_disability_periods_provenance=OBS,
    )
    if age != 67:
        values["fra_months_by_birth_year"] = (*TODAY, (1970, age * 12))
    values.update(facts)
    return i.Person(birth, **values)


def _onset(start, established=True, *, end=None, through=None):
    return dict(
        disability_onset=start,
        current_disability_period_established=established,
        current_disability_period_provenance=(
            UNKNOWN if established is None else OBS
        ),
        current_disability_period_end=end,
        current_disability_period_end_provenance=OBS if end else UNKNOWN,
        current_disability_period_continues_through=through,
        current_disability_period_continues_through_provenance=(
            OBS if through else UNKNOWN
        ),
    )


def _four(first, last):
    return dict.fromkeys(range(first, last + 1), 4)


def _rejects(message):
    return pytest.raises(g.InvalidFamilyInput, match=f"^{message}$")


def _refuses(reason, call, *args, **kwargs):
    with pytest.raises(i.InsuredConfigurationUnsupported) as error:
        call(*args, **kwargs)
    assert error.value.reason is reason


@pytest.mark.parametrize("age", AGES)
@pytest.mark.parametrize("year", (2037, 2039, 2040))
@pytest.mark.parametrize("month", (4, 5))
def test_benefit_and_established_onset(age, year, month):
    # 1-4b. May 9 is the attainment day. April is the last DIB month
    # and April 30 the last possible onset, in 2037, 2039 or 2040.
    allowed = (year, month) < (1970 + age, 5)
    with (
        nullcontext()
        if allowed
        else _rejects("DIB entitlement at or after FRA month")
    ):
        _person(age, dib_entitlement_month=date(year, month, 1))
    with (
        nullcontext()
        if allowed
        else _rejects("Established period begins after its statutory FRA end")
    ):
        _person(age, **_onset(date(year, month, 30 if month == 4 else 1)))


@pytest.mark.parametrize("age", AGES)
@pytest.mark.parametrize(
    "day", (date(2037, 4, 30), *(date(y, 5, 31) for y in (2037, 2039, 2040)))
)
def test_period_boundaries(age, day):
    # 5, 6 and 6a. The month before May ends on April 30. May 1
    # already exceeds the limit, even for a continuity observation.
    allowed = day <= date(1970 + age, 4, 30)
    with (
        nullcontext()
        if allowed
        else _rejects("Prior period ends after its statutory FRA end")
    ):
        _person(
            age,
            prior_disability_periods=(
                i.DisabilityPeriod(date(2035, 2, 10), day),
            ),
        )
    start = date(2036, 8, 15)
    through = day.replace(day=1) if day.month == 5 else day
    with (
        nullcontext()
        if allowed
        else _rejects("Period continuity outside onset and statutory FRA end")
    ):
        _person(age, **_onset(start, through=through))
    with (
        nullcontext()
        if allowed
        else _rejects("Current period ends after its statutory FRA end")
    ):
        _person(age, **_onset(start, end=day))


@pytest.mark.parametrize("age", AGES)
def test_prior_start(age):
    # June to December 2037 falls wholly after 67 and before 69.
    prior = i.DisabilityPeriod(date(2037, 6, 1), date(2037, 12, 31))
    with (
        _rejects("Disability period begins at or after FRA")
        if age == 67
        else nullcontext()
    ):
        _person(age, prior_disability_periods=(prior,))


def _closed(person, counts, month=date(2036, 1, 1)):
    return compute(
        person,
        month,
        counts,
        test=Kind.DISABILITY,
        coverage_end_month=date(max(counts), 12, 1),
    ).dli


@pytest.mark.parametrize("age", AGES)
def test_last_insured_after_exit(age):
    # 7. At 2039 Q4, 2030-34 still supply 20 of 40. At 2040 Q1 only
    # 19 remain. The March cap binds first at 67 and 69.
    person = _person(age)
    assert _closed(person, _four(1992, 2034)).lower == min(
        CAP[age], date(2039, 12, 31)
    )
    # 8. A 2030 exit loses its twentieth credit in 2036 Q1 at every age.
    assert _closed(person, _four(1992, 2030)).lower == date(2035, 12, 31)
    # 9. Blindness waives recent work. All 40 elapsed years have a QC.
    blind = replace(person, statutory_blindness=True)
    assert _closed(blind, _four(1992, 2001)).lower == CAP[age]
    # 10. 39 QCs cover 1992-2030. From 2032 the worker needs 40.
    assert _closed(blind, {**_four(1992, 2000), 2001: 3}).lower == date(
        2031, 12, 31
    )


@pytest.mark.parametrize("age", AGES)
def test_unknown_prior_bounds(age):
    person = _person(age, prior_disability_periods_provenance=UNKNOWN)
    # 11. Disregard gives 20 through 2035 Q4. A possible freeze leaves
    # the upper date open through the quarter before the person's FRA.
    bounds = _closed(person, _four(1992, 2030), date(2035, 12, 1))
    assert (bounds.lower, bounds.upper) == (date(2035, 12, 31), CAP[age])
    # Without an exit the October 2038 query caps both bounds at Q4
    # unless the worker already reached FRA in 2037 Q2.
    result = compute(
        person, date(2038, 10, 1), _four(1992, 2038), test=Kind.DISABILITY
    )
    last = min(CAP[age], date(2038, 12, 31))
    assert (result.dli.lower, result.dli.upper) == (last, last)
    assert result.dli.right_censored is (age > 67)


@pytest.mark.parametrize("age", AGES)
def test_unknown_establishment(age):
    # 12 and 12a. No QCs in the latest 13 quarters. Only a possible
    # period can change that or the 40 elapsed years. March 2038 is
    # too late for a period at 67, early enough at 69 or 70.
    person = _person(age, **_onset(date(2038, 3, 15), None))
    month = date(2038, 4, 1)
    args = person, month, _four(1992, 2031)
    if age == 67:
        assert not compute(*args, test=Kind.CURRENTLY).currently.insured
        assert i.fully_insured_requirement(person, month) == 40
    else:
        _refuses(
            Reason.UNKNOWN_CURRENT_PERIOD, compute, *args, test=Kind.CURRENTLY
        )
        _refuses(
            Reason.CURRENT_PERIOD_HISTORY,
            i.fully_insured_requirement,
            person,
            month,
        )


@pytest.mark.parametrize("age", AGES)
def test_established_start(age):
    # 13. The March onset follows 67. Under either higher age the worker
    # already has 40 QCs and 37 in the last 40 by July. Q3 ends Sep 30.
    with (
        _rejects("Established period begins after its statutory FRA end")
        if age == 67
        else nullcontext()
    ):
        person = _person(age, **_onset(date(2038, 3, 15)))
    if age > 67:
        result = compute(
            person, date(2038, 7, 1), _four(1992, 2037), test=Kind.DISABILITY
        )
        assert result.disability.insured
        assert result.current_disability_period_start == date(2038, 3, 15)
        assert result.dli.lower == result.dli.upper == date(2038, 9, 30)
        assert result.dli.right_censored


@pytest.mark.parametrize("age", AGES)
@pytest.mark.parametrize(
    "month", (date(2036, 12, 1), *(date(y, 1, 1) for y in (2037, 2039, 2040)))
)
def test_unknown_end_horizon(age, month):
    # 14. The worker has 20 of 40 past 2040. With coverage closed,
    # an unknown ending leaves the date open until the final Q1 begins.
    person = _person(age, **_onset(date(2036, 8, 15)))
    args = person, _four(1992, 2036), month
    if month.year < CAP[age].year:
        _refuses(Reason.CURRENT_PERIOD_DLI, _closed, *args)
    else:
        bounds = _closed(*args)
        assert bounds.lower == bounds.upper == CAP[age]


@pytest.mark.parametrize("age", AGES)
def test_benefit_window(age):
    # 15. 2035 Q2 to 2038 Q2 includes 3 + 4 + 4 QCs. The 2041 Q1
    # window starts in 2038 and includes none.
    month = date(2041, 1, 1)
    counts = _four(1992, 2037)
    if age == 67:
        with _rejects("DIB entitlement at or after FRA month"):
            _person(age, dib_entitlement_month=date(2038, 6, 1))
        assert not compute(
            _person(), month, counts, test=Kind.CURRENTLY
        ).currently.insured
    else:
        person = _person(age, dib_entitlement_month=date(2038, 6, 1))
        result = compute(person, month, counts, test=Kind.CURRENTLY)
        assert result.currently.insured
        assert result.currently.qc_count_lower == 11


@pytest.mark.parametrize("age", AGES)
def test_fixed_ages(age):
    # 16. The 40 years from 1992 through 2031 end before age 62.
    # Ten touched years drop out. Eight years of work give 32 >= 30.
    prior = i.DisabilityPeriod(date(2000, 3, 10), date(2009, 8, 31))
    person = _person(age, prior_disability_periods=(prior,))
    month = date(2041, 4, 1)
    assert i.fully_insured_requirement(person, month) == 30
    full = compute(person, month, _four(1992, 1999), test=Kind.FULLY).fully
    assert full.insured and full.required == 30
    # 17. From 2011 Q3 to 2021 Q1, half of 39 rounded down is 19.
    # Q2 includes age 31 and requires 20, one more than 16 + 3.
    young = _person(age, date(1990, 5, 10))
    for m, required in ((1, 19), (4, 20)):
        decision = compute(
            young,
            date(2021, m, 1),
            {**_four(2016, 2019), 2020: 3},
            test=Kind.DISABILITY,
        ).disability
        assert decision.required == required
        assert decision.insured is (m == 1)


@pytest.mark.parametrize("age", AGES)
def test_attainment_edges(age):
    # 18. April 1 puts attainment in Q1, so DLI stops in the prior Q4.
    # 19. January 1 belongs to 1969. December 31 is in Q4 at every age.
    # 20. January 2 belongs to 1970. January 1 is in Q1.
    # 21. February 29 clips to February 28 before subtracting one day.
    year = 1970 + age
    for birth, attainment, cap in (
        (date(1970, 4, 1), date(year, 3, 31), date(year - 1, 12, 31)),
        (date(1970, 1, 1), date(2036, 12, 31), date(2036, 9, 30)),
        (date(1970, 1, 2), date(year, 1, 1), date(year - 1, 12, 31)),
        (date(1972, 2, 29), date(year + 2, 2, 27), date(year + 1, 12, 31)),
    ):
        person = _person(age, birth)
        assert i._fra_date(person) == attainment
        assert i._qend(i._fra_quarter(person) - 1) == cap


def test_fractional_and_lower_ages():
    # 22. August 31 plus 69 years and six months clips to leap day
    # in 2040. Subtract a day to get February 28, in Q1.
    person = _person(
        67, date(1970, 8, 31), fra_months_by_birth_year=[(1970, 834)]
    )
    assert i._fra_date(person) == date(2040, 2, 28)
    assert i._qend(i._fra_quarter(person) - 1) == date(2039, 12, 31)
    # 23. 40 QCs and blindness leave only the May 2033 age limit.
    assert _closed(
        _person(63, statutory_blindness=True), _four(1992, 2001)
    ).lower == date(2033, 3, 31)
    # 24. January 2035 falls after 63 and before 67.
    _person(dib_entitlement_month=date(2035, 1, 1))
    with _rejects("DIB entitlement at or after FRA month"):
        _person(63, dib_entitlement_month=date(2035, 1, 1))


def _historical(months):
    return _person(
        birth=date(1910, 3, 5),
        sex=i.Sex.MALE,
        fra_months_by_birth_year=[(1900, months)] if months else None,
        **_onset(date(1975, 2, 10), end=date(1975, 2, 28)),
    )


def test_historical_end_and_order():
    # 25. Age 65 on March 4 permits a February 1975 end under
    # 404.321(b). Inferring December 1974 recovery would precede onset.
    person = _historical(840)
    month = date(1976, 1, 1)
    years = history(person, month)
    early = Reason.EARLY_RETIREMENT_AGE
    assert early.value == "full_retirement_age_moved_before_march_1981"
    _refuses(early, i.fully_insured_requirement, person, month)
    for kind in Kind:
        _refuses(early, i.insured_status, person, years, month, test=kind)
    # The missing year and invalid month come first. The zero-QC
    # impossibility proof comes later, so only the unchanged age reaches it.
    with pytest.raises(g.InvalidFamilyInput, match="missing=\\[1937\\]"):
        i.insured_status(
            person, {y: r for y, r in years.items() if y != 1937}, month
        )
    with _rejects("month must be the first day of a month"):
        i.fully_insured_requirement(person, date(1976, 1, 2))
    with _rejects(
        "Established current period has no possible insured disabled quarter"
    ):
        i.insured_status(_historical(780), years, month)
    # 26. Explicit 780 leaves this cohort's March 1975 limit in place.
    counts = _four(1951, 1974)
    base = compute(_historical(None), month, counts)
    same = compute(_historical(780), month, counts)
    assert result_fields(same) == result_fields(
        base, convention_facts={"full_retirement_age": "780 months"}
    )
    _refuses(
        Reason.CURRENT_PERIOD_HISTORY,
        i.fully_insured_requirement,
        _historical(780),
        month,
    )


@pytest.mark.parametrize(
    "birth,months,refused",
    [
        # 27. The day before March 1 is February 28, 1981. March 1 itself
        # leaves February as the last month and falls outside paragraph (b).
        (date(1916, 3, 1), 840, True),
        (date(1916, 3, 2), 840, False),
        # The other direction matters too. Age 63 falls in March 1980,
        # two years before the ordinary age of 65.
        (date(1917, 3, 10), 756, True),
    ],
)
def test_either_age_before_march(birth, months, refused):
    person = _person(
        birth=birth,
        fra_months_by_birth_year=[(1900, months)],
        **_onset(date(1974, 1, 1), False),
    )
    month = date(1983, 1, 1)
    if refused:
        _refuses(Reason.EARLY_RETIREMENT_AGE, compute, person, month)
        _refuses(
            Reason.EARLY_RETIREMENT_AGE,
            i.fully_insured_requirement,
            person,
            month,
        )
    else:
        assert not compute(person, month, test=Kind.FULLY).fully.insured
        assert i.fully_insured_requirement(person, month) == 27


def test_historical_refusal_needs_possible_period():
    # A woman who reaches 62 in 1972 needs 1951-71, or 21 QCs.
    # Changing 65 to 70 cannot affect her empty record without a period.
    person = _person(
        birth=date(1910, 5, 10), fra_months_by_birth_year=[(1900, 840)]
    )
    month = date(1976, 1, 1)
    assert i.fully_insured_requirement(person, month) == 21
    assert not compute(person, month, test=Kind.FULLY).fully.insured
    # An onset, a listed prior and unknown priors each open the conflict.
    for facts in (
        _onset(date(1970, 5, 1), None),
        dict(
            prior_disability_periods=(
                i.DisabilityPeriod(date(1960, 1, 1), date(1961, 1, 31)),
            )
        ),
        dict(prior_disability_periods_provenance=UNKNOWN),
    ):
        changed = replace(person, **facts)
        _refuses(
            Reason.EARLY_RETIREMENT_AGE,
            compute,
            changed,
            month,
            test=Kind.FULLY,
        )
        _refuses(
            Reason.EARLY_RETIREMENT_AGE,
            i.fully_insured_requirement,
            changed,
            month,
        )


@pytest.mark.parametrize(
    "birth,required",
    [
        # 404.110(b)(2)(iv): a man born before January 2, 1911 counts to
        # the year of 65. 1951 through 1974 is 24, at any retirement age.
        (date(1910, 6, 15), 24),
        # (iii): born from then to January 1, 1913, he counts to 1975. With
        # 70 in place of the fixed years he would need 29 or 31.
        (date(1912, 6, 15), 24),
    ],
)
def test_older_mens_fixed_ages_ignore_the_schedule(birth, required):
    person = _person(birth=birth, sex=i.Sex.MALE)
    month = date(1983, 1, 1)
    for months in (756, 780, 828, 840):
        changed = replace(person, fra_months_by_birth_year=[(1900, months)])
        assert i.fully_insured_requirement(changed, month) == required
        full = compute(changed, month, test=Kind.FULLY).fully
        assert (full.insured, full.required) == (False, required)


def test_early_refusal_comes_before_the_farm_refusal():
    # $200 of farm pay in 1964 gives two quarters that can move, and 1960
    # is unknown. Only the unchanged age gets as far as that refusal.
    month = date(1976, 1, 1)
    person = _person(
        birth=date(1910, 6, 15),
        sex=i.Sex.MALE,
        **_onset(date(1970, 5, 1), False),
    )
    years = history(person, month)
    years[1960] = i.CoverageYear(UNKNOWN)
    years[1964] = i.CoverageYear(OBS, agricultural_wages=Fraction(200))
    _refuses(
        Reason.FARM_QC_UNKNOWN_YEAR, i.insured_status, person, years, month
    )
    changed = replace(person, fra_months_by_birth_year=[(1900, 840)])
    _refuses(
        Reason.EARLY_RETIREMENT_AGE, i.insured_status, changed, years, month
    )


def test_a_convention_can_say_that_no_earlier_period_exists():
    person = _person(
        birth=date(1910, 5, 10),
        fra_months_by_birth_year=[(1900, 840)],
        prior_disability_periods_provenance=(
            i.EarningsProvenance.CONVENTION_FILLED
        ),
        prior_disability_periods_convention_id="none",
    )
    assert i.fully_insured_requirement(person, date(1976, 1, 1)) == 21


def test_a_lowered_age_ends_a_period_as_an_input_error():
    # 63 comes on August 19, 1978 and 65 on August 19, 1980. Paragraph (b)
    # would allow this May 1979 end, but `Person` applies the lowered age.
    facts = dict(
        birth=date(1915, 8, 20),
        prior_disability_periods=(
            i.DisabilityPeriod(date(1977, 1, 10), date(1979, 5, 31)),
        ),
    )
    _person(**facts)
    with _rejects("Prior period ends after its statutory FRA end"):
        _person(**facts, fra_months_by_birth_year=[(1900, 756)])


def _wages(amount):
    return i.CoverageYear(OBS, quarterly_wages=(Fraction(amount),) * 4)


def test_longer_search_finds_pre1951_pay():
    # At 65 the search stops in 1995 Q1. The young-worker test
    # still passed in 1952 Q2. July 2003 has 17 of the needed 20.
    person = _person(birth=date(1930, 5, 10))
    month = date(2003, 7, 1)
    years = history(person, month, _four(1993, 1997), end=date(1997, 12, 1))
    years.update(dict.fromkeys(range(1948, 1951), _wages(750)))
    options = dict(test=Kind.DISABILITY, coverage_end_month=date(1997, 12, 1))
    result = i.insured_status(person, years, month, **options)
    assert not result.disability.insured
    assert result.disability.qc_count_lower == 17
    assert result.dli.lower == date(1952, 6, 30)
    # At 70, 2000 Q1 has 20 recent QCs and only 32 total. The
    # aggregate could supply 9000 // 400 + 20 = 42, so it matters.
    later = replace(person, fra_months_by_birth_year=[(1900, 840)])
    _refuses(
        Reason.SIMPLIFIED_PRE1951,
        i.insured_status,
        later,
        years,
        month,
        **options,
    )


@pytest.mark.parametrize("age", AGES)
def test_aggregate_before_later_fra(age):
    # $1,600 // $400 + 8 = 12, short of 40. Only a period that can
    # start in March 1997 lets the lower requirement fall to six.
    person = _person(
        birth=date(1930, 5, 10),
        fra_months_by_birth_year=None if age == 67 else [(1900, age * 12)],
        **_onset(date(1997, 3, 15), None),
    )
    month = date(1997, 6, 1)
    years = history(person, month, _four(1952, 1953))
    years[1950] = _wages(400)
    if age == 67:
        full = i.insured_status(person, years, month, test=Kind.FULLY).fully
        assert not full.insured
        assert (full.qc_count_lower, full.required) == (12, 40)
    else:
        _refuses(
            Reason.SIMPLIFIED_PRE1951,
            i.insured_status,
            person,
            years,
            month,
            test=Kind.FULLY,
        )


@pytest.mark.parametrize("age", AGES)
def test_ordinary_witness_before_later_fra(age):
    # The 18 consecutive QCs from 1951 plus two in 1944 leave the
    # alternate open in 1955 Q3. No 20 of 40 until 1986 Q4, after
    # May 1985 but before either later age. 40 total exceed 31.
    person = _person(
        birth=date(1920, 5, 10),
        fra_months_by_birth_year=None if age == 67 else [(1900, age * 12)],
        **_onset(date(1955, 8, 15), False),
    )
    counts = {1944: 2, **_four(1951, 1954), 1955: 2, **_four(1982, 1986)}
    args = person, date(1988, 7, 1), counts
    if age == 67:
        _refuses(
            Reason.DISABILITY_BEFORE_1956, compute, *args, test=Kind.DISABILITY
        )
    else:
        disability = compute(*args, test=Kind.DISABILITY).disability
        assert disability.insured
        assert disability.qualifying_quarter == date(1986, 10, 1)


def test_prior_possible_only_after_67():
    # 19 + 20 + 1 first reaches 40 in 2038. A prior can begin
    # there under 70 and remove enough empty quarters to turn 19
    # recent QCs at the June 2039 onset into 20.
    facts = dict(
        prior_disability_periods_provenance=UNKNOWN,
        **_onset(date(2039, 6, 10)),
    )
    with _rejects("Established period begins after its statutory FRA end"):
        _person(**facts)
    counts = {**_four(2024, 2027), 2028: 3, **_four(2029, 2033), 2038: 1}
    _refuses(
        Reason.UNKNOWN_PERIODS,
        compute,
        _person(70, **facts),
        date(2039, 7, 1),
        counts,
        test=Kind.DISABILITY,
    )


def test_bundle_calendar_and_ownership():
    # January 1 belongs to 1899, outside the bundle. January 2
    # belongs to 1900, with 780 months and attainment January 1.
    schedule = ssa_params().fra_months_by_birth_year
    with pytest.raises(KeyError) as error:
        _person(birth=date(1900, 1, 1), fra_months_by_birth_year=schedule)
    assert error.value.args == ("No FRA bracket covers 1899.",)
    person = _person(birth=date(1900, 1, 2), fra_months_by_birth_year=schedule)
    schedule[0] = (1900, 840)
    assert person.fra_months_by_birth_year == tuple(
        FULL_RETIREMENT_AGE_SCHEDULE
    )
    assert i._fra_date(person) == date(1965, 1, 1)
    assert "fra_months_by_birth_year=" in repr(person)
    assert "fra_months_by_birth_year=" not in repr(_person())


def test_schedule_is_keyword_only():
    assert tuple(inspect.signature(i._fra_date).parameters) == ("person",)
    person = _person()
    values = [
        getattr(person, f.name)
        for f in fields(person)
        if f.name != "fra_months_by_birth_year"
    ]
    assert len(values) == 26
    assert i.Person(*values) == person
    with pytest.raises(TypeError, match="too many positional arguments"):
        i.Person(*values, TODAY)


@pytest.mark.parametrize(
    "schedule",
    [
        [],
        (),
        [(1970, 755)],
        [(1970, 841)],
        [(1970, 804), (1969, 780)],
        [(1969, 804), (1969, 805)],
        [(0, 780)],
        [(10000, 780)],
    ],
)
def test_invalid_schedule_matches_benefits(schedule):
    params = ssa_params(fra_months_by_birth_year=schedule)
    with pytest.raises(g.InvalidFamilyInput) as benefits:
        g._fra_months(1970, params)
    with pytest.raises(g.InvalidFamilyInput) as insured:
        _person(
            fra_months_by_birth_year=schedule,
            dib_entitlement_month=date(2041, 1, 1),
        )
    if all(1 <= year <= 9999 for year, _ in schedule):
        assert str(insured.value) == str(benefits.value)


@pytest.mark.parametrize("months", [756, 780, 804, 805, 828, 840])
def test_valid_schedule_matches_benefits(months):
    params = ssa_params(fra_months_by_birth_year=[(1900, 780), (1970, months)])
    person = _person(fra_months_by_birth_year=params.fra_months_by_birth_year)
    assert i._fra_months(person) == g._fra_months(1970, params) == months


def test_every_birth_date_matches_written_schedule():
    # The first bracket covers even January 1, 1870. Check every
    # birthday against the independently tabulated 416(l) brackets.
    # Isolate the date calculation from repeated schema validation.
    default = SimpleNamespace(fra_months_by_birth_year=None)
    explicit = SimpleNamespace(fra_months_by_birth_year=TODAY)
    for ordinal in range(
        date(1870, 1, 1).toordinal(), date(2051, 1, 1).toordinal()
    ):
        default.birth_date = explicit.birth_date = date.fromordinal(ordinal)
        assert i._fra_date(default) == i._fra_date(explicit)


def _without_age(result, months):
    facts = list(result.convention_facts.items())
    assert facts.pop() == ("full_retirement_age", f"{months} months")
    return result_fields(result, convention_facts=dict(facts))


@pytest.mark.parametrize(
    "birth", [date(y, 1, 2) for y, _ in FULL_RETIREMENT_AGE_SCHEDULE] + [BIRTH]
)
def test_only_cohort_months_matter(birth):
    person = _person(
        birth=birth,
        sspa211_provenance=i.EarningsProvenance.CONVENTION_FILLED,
        sspa211_convention_id="citizen",
    )
    month = date(birth.year + 68, 1, 1)
    counts = _four(birth.year + 50, birth.year + 64)
    written = replace(person, fra_months_by_birth_year=TODAY)
    months = g._fra_months(birth.year, ssa_params())
    only = replace(
        person,
        fra_months_by_birth_year=[(birth.year, months), (birth.year + 1, 756)],
    )
    actual = compute(written, month, counts)
    assert actual == compute(only, month, counts)
    assert _without_age(actual, months) == result_fields(
        compute(person, month, counts)
    )


@pytest.mark.parametrize("blind", [False, True])
@pytest.mark.parametrize("last", [2000, 2001, 2029, 2033, 2035])
def test_plain_status_and_last_quarter(blind, last):
    # No unknown facts, periods, benefit months or pre-1951 wages.
    # Scan once without an age cap. Each worked year supplies all four
    # quarters, so counting the intersection gives exact recent credits.
    counts = _four(1992, last)
    month = date(2041, 1, 1)
    eligible = []
    for q in range(1992 * 4, 2041 * 4 + 1):
        total = min(q + 1, 4 * (last + 1)) - 1992 * 4
        needed = min(40, max(6, q // 4 - 1992))
        recent = min(q + 1, 4 * (last + 1)) - max(q - 39, 1992 * 4)
        if total >= needed and (blind or recent >= 20):
            eligible.append(q)
    base = compute(_person(statutory_blindness=blind), month, counts)
    previous = None
    for age in (63, 65, 67, 69, 70):
        worker = _person(age, statutory_blindness=blind)
        result = compute(worker, month, counts)
        assert result.fully == base.fully
        assert result.currently == base.currently
        assert result.disability == base.disability
        last_q = max(
            (q for q in eligible if q < (1970 + age) * 4 + 1), default=None
        )
        expected = i._qend(last_q) if last_q is not None else None
        assert result.dli.lower == result.dli.upper == expected
        assert previous is None or expected >= previous
        previous = expected


@pytest.mark.parametrize("start_age", [63, 65, 67, 69])
def test_higher_age_keeps_valid_declarations(start_age):
    # Place each limit exactly at the last admissible month. Also
    # exercise the independent age-62 rule and two errors together.
    last = date(1970 + start_age, 4, 30)
    for age in range(start_age, 71):
        _person(age, dib_entitlement_month=last.replace(day=1))
        _person(age, **_onset(last, end=last, through=last))
        _person(
            age, prior_disability_periods=(i.DisabilityPeriod(last, last),)
        )
    with _rejects("DIB entitlement at or after FRA month"):
        _person(
            start_age,
            dib_entitlement_month=last.replace(month=5, day=1),
            rib_entitlement_month=date(2032, 4, 1),
        )
    with _rejects("RIB entitlement before age 62"):
        _person(70, rib_entitlement_month=date(2032, 4, 1))


@pytest.mark.parametrize(
    "facts",
    [
        {},
        dict(
            prior_disability_periods=(
                i.DisabilityPeriod(date(2000, 3, 10), date(2009, 8, 31)),
            )
        ),
        _onset(date(2028, 2, 1), end=date(2029, 1, 31)),
    ],
)
def test_before_both_caps_and_known_years(facts):
    # The query quarter precedes even the quarter containing April 30,
    # 2033. Neither age can close the period or the search yet.
    month = date(2033, 1, 1)
    counts = _four(1992, 2032)
    early = _person(63, **facts)
    late = _person(70, **facts)
    first = compute(early, month, counts)
    second = compute(late, month, counts)
    assert _without_age(first, 756) == _without_age(second, 840)
    for decision in ("fully", "currently", "disability"):
        assert (
            getattr(first, decision).fully_required
            == getattr(second, decision).fully_required
        )
    # Even after both ages, known periods affect elapsed years equally.
    later = date(2041, 1, 1)
    assert (
        compute(early, later, counts, test=Kind.FULLY).fully.fully_required
        == compute(late, later, counts, test=Kind.FULLY).fully.fully_required
    )


def _example(rng, index):
    """Draw boundary months independently of the rule under test."""
    low, high = ((1870, 1912), (1913, 1937), (1938, 1959), (1960, 2005))[
        index % 4
    ]
    year = rng.randint(low, high)
    m, d = rng.choice(
        [(1, 1), (1, 2), (4, 1), (5, 10), (8, 31), (12, 1), (2, 29)]
    )
    if d == 29:
        while not calendar.isleap(year):
            year = year + 1 if year < high else low
    birth = date(year, m, d)
    cohort = (birth - timedelta(days=1)).year
    ordinary = max(row for row in TODAY if row[0] <= cohort)[1]

    def near(age):
        y, zero = divmod(year * 12 + m - 1 + age + rng.randint(-3, 3), 12)
        return date(y, zero + 1, 1)

    age = rng.choice([780, ordinary, 828, 840])
    month = near(age)
    event = near(age)
    end = event.replace(day=calendar.monthrange(event.year, event.month)[1])
    facts = dict(
        sex=rng.choice(list(i.Sex)),
        statutory_blindness=rng.choice([True, False]),
    )
    earlier = date(year + 50, 1, 1)
    case = rng.randrange(16)
    if case == 0:
        facts.update(_onset(event))
    elif case == 1:
        facts.update(_onset(earlier, end=end))
    elif case == 2:
        facts.update(_onset(earlier, through=event))
    elif case == 3:
        facts["prior_disability_periods"] = (i.DisabilityPeriod(event, end),)
    elif case == 4:
        facts["prior_disability_periods"] = (i.DisabilityPeriod(earlier, end),)
    elif case in (5, 6):
        facts["dib_entitlement_month"] = event
        if case == 6:
            facts["rib_entitlement_month"] = date(year + 61, 1, 1)
    elif case in (7, 8, 9):
        facts.update(_onset(event, (None, False, True)[case - 7]))
    elif case in (10, 11):
        facts["prior_disability_periods"] = tuple(
            i.DisabilityPeriod(
                date(year + a, 1, 1), date(year + a + 1, 12, 31)
            )
            for a in (40, 50)[: case - 9]
        )
    elif case == 12:
        facts["prior_disability_periods_provenance"] = UNKNOWN
    elif case == 13:
        facts["sspa211_provenance"] = i.EarningsProvenance.CONVENTION_FILLED
        facts["sspa211_convention_id"] = "covered"
    return birth, facts, month, rng.choice(list(Kind))


_ZERO = i.CoverageYear(OBS, qc_count=0)
_FOUR = i.CoverageYear(OBS, qc_count=4)
_FLAGS = i.CoverageYear(OBS, qc_quarters=(False,) * 4)


def _record(rng, index):
    birth, facts, month, kind = _example(rng, index)
    try:
        person = _person(birth=birth, **facts)
    except g.InvalidFamilyInput as error:
        return ("constructor", type(error), str(error), error.args)
    description = repr(person)
    try:
        requirement = i.fully_insured_requirement(person, month)
    except i.InsuredConfigurationUnsupported as error:
        _check_seal(error)
        requirement = (error._g_seal[2], str(error), error.args)
    except g.InvalidFamilyInput as error:
        requirement = (type(error), str(error), error.args)
    end = date(month.year - 2, 12, 1) if rng.randrange(2) else None
    years = {}
    for year in range(max(1937, birth.year), (end or month).year + 1):
        if year < 1951 and year >= 1948 and index % 3 == 0:
            years[year] = _wages(750)
        elif year == 1964 and index % 5 == 0:
            years[year] = i.CoverageYear(OBS, agricultural_wages=Fraction(200))
        elif year >= 1978:
            years[year] = rng.choice([_ZERO, _FOUR])
        else:
            years[year] = _FLAGS
    if years and index % 7 == 0:
        years[rng.choice(tuple(years))] = i.CoverageYear(UNKNOWN)
    try:
        outcome = i.evaluate_insured_status(
            "case",
            1,
            lambda: i.insured_status(
                person, years, month, test=kind, coverage_end_month=end
            ),
        )
    except g.InvalidFamilyInput as error:
        return (
            "input",
            type(error),
            str(error),
            error.args,
            description,
            requirement,
        )
    # The seal checks nested results and contains their ordered, typed
    # fields and mapping items. Exclude the process token and object ID.
    _check_seal(outcome)
    refusal = outcome.unsupported
    return (
        refusal.reason.value if refusal else "result",
        outcome._g_seal[2],
        str(refusal) if refusal else None,
        description,
        requirement,
    )


def _records(first, count):
    for index in range(first, first + count):
        yield _record(random.Random(314159 + index), index)


def test_early_scans_use_the_declared_age():
    # Isolate two scans behind the public historical refusal. Age 65
    # came in May 1955. Only 19 recent QCs were in hand at onset.
    # The twentieth, in Q4, excludes the alternate before age 70.
    birth = date(1890, 5, 10)
    onset = date(1955, 8, 15)
    month = date(1960, 9, 1)
    person = _person(
        birth=birth,
        fra_months_by_birth_year=[(1880, 840)],
        **_onset(onset, False),
    )
    counts = {1944: 2, **_four(1951, 1955)}
    years = history(person, month, counts)
    _refuses(
        Reason.EARLY_RETIREMENT_AGE, i.insured_status, person, years, month
    )
    credits = {y: i._credits(y, row, False) for y, row in years.items()}
    assert not i._pre1956_alternate_possible(person, credits, month, None)
    # A June 1956 end covers 1955 Q4 even after subtracting the
    # grace months. Neither route can explain this listed prior.
    prior = _person(
        birth=birth,
        fra_months_by_birth_year=[(1880, 840)],
        prior_disability_periods=(
            i.DisabilityPeriod(onset, date(1956, 6, 30)),
        ),
    )
    _refuses(
        Reason.ASSIGNMENT_COMPLEXITY,
        i._prior_basis,
        prior,
        credits,
        credits,
        0,
        month,
        None,
    )


def test_unscheduled_records_match_base():
    # SHA-256 of 200 complete typed records from 245c9a6d1d3d.
    digest = hashlib.sha256()
    for record in _records(0, 200):
        digest.update(repr(record).encode() + b"\n")
    assert digest.hexdigest() == (
        "3b9fbd85fca3ba9f0ecd943b6e0807c97c77ae0880a919eb5d6296e6baffb154"
    )
