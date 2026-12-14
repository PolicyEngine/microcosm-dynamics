"""Statutory conformance: a pre-1956 prior's placement binds later tests.

Invented and captured statutory cases only; no population or forecast claim.

RS00301.480 B.1 can begin a listed prior from July 1952 through 1955 on its
own counts. Where an annual QC of a year through the prior's start can sit in
a quarter that begins the prior or in one that doesn't, only the placements
that begin it agree with the record, so the rule may not hand a later test a
placement that left the prior unbegun. Where credits alone rule out an
established current period, one placement that begins the prior shows the
record holds it, and the record stays an input error.
"""

from datetime import date
from fractions import Fraction
from itertools import combinations, product

import pytest

from populace_dynamics.track_b import insured_status as i
from populace_dynamics.track_b.gross_benefits import count_family_outcomes

OBSERVED = i.EarningsProvenance.OBSERVED
QUERY = date(1968, 3, 1)


def _record(
    *,
    y1955,
    start=date(1955, 1, 1),
    qcs_1940=(True, True, True, False),
    unknown_1966=False,
    frozen=False,
):
    """The audit's record: 19 QCs before 1955 and 19 from 1961Q1 to 1965Q3.

    An agricultural or annual 1955 credit is the one QC that can begin the
    1955 prior or, placed late in 1955, reach 20 of 40 in 1965Q3.
    """
    person = i.Person(
        date(1915, 2, 2),
        sex=i.Sex.FEMALE,
        prior_disability_periods=(
            i.DisabilityPeriod(start, date(1955, 9, 30)),
        ),
        prior_disability_periods_provenance=OBSERVED,
        disability_onset=date(1965, 7, 15),
        current_disability_period_established=False,
        current_disability_period_provenance=OBSERVED,
        sspa211_applies=False,
        sspa211_provenance=OBSERVED,
    )
    last = 1966 if frozen else 1969
    years = {
        year: i.CoverageYear(OBSERVED, qc_quarters=(False,) * 4)
        for year in range(1937, last)
    }
    years[1940] = i.CoverageYear(OBSERVED, qc_quarters=qcs_1940)
    for year in (*range(1951, 1955), *range(1961, 1965)):
        years[year] = i.CoverageYear(OBSERVED, qc_quarters=(True,) * 4)
    years[1965] = i.CoverageYear(
        OBSERVED, qc_quarters=(True, True, True, False)
    )
    years[1955] = y1955
    if unknown_1966:
        years[1966] = i.CoverageYear(i.EarningsProvenance.UNKNOWN)
    options = {"coverage_end_month": date(1965, 12, 1)} if frozen else {}
    return person, years, options


def _row(person, years, options, test):
    return i.evaluate_insured_status(
        "b1",
        Fraction(5, 2),
        lambda: i.insured_status(person, years, QUERY, test=test, **options),
    )


AGRICULTURAL = i.CoverageYear(OBSERVED, agricultural_wages=Fraction(100))


def test_the_audit_arithmetic_by_hand():
    before = frozenset(range(1940 * 4, 1940 * 4 + 3)) | frozenset(
        range(1951 * 4, 1955 * 4)
    )
    after = frozenset(range(1961 * 4, 1965 * 4 + 3))
    assert len(before) == len(after) == 19
    # RS00301.480 B.1 needs 20 QCs by the prior's first quarter, so only a
    # 1955Q1 QC begins it; a 1955Q4 QC alone reaches 20 of 40 in 1965Q3.
    begins = [
        q
        for q in range(1955 * 4, 1956 * 4)
        if len([c for c in before | {q} if c <= 1955 * 4]) >= 20
    ]
    assert begins == [1955 * 4]
    window = frozenset(range(1965 * 4 + 2 - 39, 1965 * 4 + 3))
    assert len((before | after | {1955 * 4}) & window) == 19
    assert len((before | after | {1955 * 4 + 3}) & window) == 20


@pytest.mark.parametrize(
    "unknown_1966,frozen,test",
    [
        (False, False, i.InsuredTest.ALL),
        (False, False, i.InsuredTest.DISABILITY),
        (True, False, i.InsuredTest.DISABILITY),
        (False, True, i.InsuredTest.DISABILITY),
        (False, True, i.InsuredTest.ALL),
    ],
)
def test_a_placement_that_leaves_the_prior_unbegun_refuses_by_name(
    unknown_1966, frozen, test
):
    person, years, options = _record(
        y1955=AGRICULTURAL, unknown_1966=unknown_1966, frozen=frozen
    )
    row = _row(person, years, options, test)
    assert row.unsupported is not None
    assert (
        row.unsupported.reason
        is i.InsuredUnsupportedReason.DISABILITY_BEFORE_1956
    )
    assert count_family_outcomes((row,)).weight == Fraction(5, 2)


def test_an_unknown_later_year_still_refuses_all_and_keeps_the_row():
    person, years, options = _record(y1955=AGRICULTURAL, unknown_1966=True)
    row = _row(person, years, options, i.InsuredTest.ALL)
    assert row.unsupported is not None
    assert count_family_outcomes((row,)).weight == Fraction(5, 2)


@pytest.mark.parametrize("frozen", [False, True])
def test_the_placement_that_begins_the_prior_is_not_insured(frozen):
    person, years, options = _record(
        y1955=i.CoverageYear(
            OBSERVED, qc_quarters=(True, False, False, False)
        ),
        frozen=frozen,
    )
    result = i.insured_status(person, years, QUERY, **options)
    assert not result.disability.insured
    assert result.disability.qc_count_lower == 19
    assert result.disability.required == 20
    assert result.dli.lower is None and result.dli.upper is None


def test_a_prior_every_placement_begins_keeps_the_favorable_placement():
    # Four 1940 QCs give 20 by 1955Q1 without the 1955 credit, so every
    # placement begins the prior and the late one may meet 20 of 40.
    person, years, options = _record(y1955=AGRICULTURAL, qcs_1940=(True,) * 4)
    result = i.insured_status(person, years, QUERY)
    assert result.disability.insured
    assert result.disability.qc_count_lower == 20
    late = dict(years)
    late[1955] = i.CoverageYear(
        OBSERVED, qc_quarters=(False, False, False, True)
    )
    assert i.insured_status(person, late, QUERY).disability.insured


def _fixed_outcome(person, years, options):
    """A fixed declaration's DISABILITY status, or None where it refuses."""
    try:
        result = i.insured_status(
            person, years, QUERY, test=i.InsuredTest.DISABILITY, **options
        )
    except (i.InsuredConfigurationUnsupported, i.InvalidFamilyInput):
        return None
    return result.disability.insured


@pytest.mark.parametrize("start", [date(1955, 1, 1), date(1955, 4, 1)])
@pytest.mark.parametrize("qcs_1940", [(True, True, True, False), (True,) * 4])
@pytest.mark.parametrize("count", [1, 2])
def test_a_supported_flexible_answer_matches_a_placement_that_begins_it(
    start, qcs_1940, count
):
    """Each supported answer is one some coherent fixed placement gives.

    A fixed 1955 declaration that leaves the prior unbegun refuses, so the
    fixed placements that return a status are the coherent ones. A supported
    flexible record says insured exactly when one of them does.
    """
    # Before 1978 an annual count comes from agricultural wages: $100 of
    # 1955 cash pay earns one QC and $200 two.
    person, years, options = _record(
        y1955=i.CoverageYear(
            OBSERVED, agricultural_wages=Fraction(100 * count)
        ),
        start=start,
        qcs_1940=qcs_1940,
    )
    row = _row(person, years, options, i.InsuredTest.DISABILITY)
    coherent = []
    for quarters in combinations(range(4), count):
        fixed = dict(years)
        fixed[1955] = i.CoverageYear(
            OBSERVED, qc_quarters=tuple(q in quarters for q in range(4))
        )
        outcome = _fixed_outcome(person, fixed, options)
        if outcome is not None:
            coherent.append(outcome)
    # Four 1940 QCs begin a January prior on every placement, so those
    # records keep a status. A three-QC 1940 leaves 1955's placement to
    # decide the prior, and the rule refuses by name rather than pick.
    assert (row.unsupported is None) is (start.month == 1 and all(qcs_1940))
    if row.unsupported is not None:
        assert count_family_outcomes((row,)).weight == Fraction(5, 2)
        return
    assert coherent
    assert row.result.disability.insured is any(coherent)


UNKNOWN_YEAR = i.CoverageYear(i.EarningsProvenance.UNKNOWN)


def _impossible(y1955, *, qcs_1940=(True, True, True, False), y1966=None):
    """The round 1 review's record, with no credits after 1955.

    No placement of these credits insures a quarter of the established
    current period that begins in July 1965.
    """
    person = i.Person(
        date(1915, 2, 2),
        sex=i.Sex.FEMALE,
        prior_disability_periods=(
            i.DisabilityPeriod(date(1955, 1, 1), date(1955, 9, 30)),
        ),
        prior_disability_periods_provenance=OBSERVED,
        disability_onset=date(1965, 7, 15),
        current_disability_period_established=True,
        current_disability_period_provenance=OBSERVED,
        current_disability_period_end_provenance=(
            i.EarningsProvenance.UNKNOWN
        ),
        sspa211_applies=False,
        sspa211_provenance=OBSERVED,
    )
    years = {
        year: i.CoverageYear(OBSERVED, qc_quarters=(False,) * 4)
        for year in range(1937, 1969)
    }
    years[1940] = i.CoverageYear(OBSERVED, qc_quarters=qcs_1940)
    for year in range(1951, 1955):
        years[year] = i.CoverageYear(OBSERVED, qc_quarters=(True,) * 4)
    years[1955] = y1955
    if y1966 is not None:
        years[1966] = y1966
    return person, years


def _disability(person, years):
    return i.insured_status(
        person, years, QUERY, test=i.InsuredTest.DISABILITY
    )


@pytest.mark.parametrize("y1966", [None, UNKNOWN_YEAR], ids=["known", "1966"])
@pytest.mark.parametrize(
    "y1955",
    [
        AGRICULTURAL,
        i.CoverageYear(OBSERVED, qc_quarters=(True, False, False, False)),
    ],
    ids=["annual", "first_quarter"],
)
def test_an_impossible_current_period_stays_an_input_error(y1955, y1966):
    # A 1955Q1 QC begins the prior, so the record holds it on that
    # placement, and no placement insures the current period there or
    # anywhere else. Only a returned status needs the prior on every
    # placement.
    person, years = _impossible(y1955, y1966=y1966)
    with pytest.raises(i.InvalidFamilyInput, match="no possible insured"):
        _disability(person, years)


def test_each_1966_completion_stays_an_input_error():
    for flags in product((False, True), repeat=4):
        person, years = _impossible(
            AGRICULTURAL, y1966=i.CoverageYear(OBSERVED, qc_quarters=flags)
        )
        with pytest.raises(i.InvalidFamilyInput, match="no possible insured"):
            _disability(person, years)


@pytest.mark.parametrize("y1966", [None, UNKNOWN_YEAR], ids=["known", "1966"])
def test_a_prior_no_placement_begins_keeps_the_row(y1966):
    # Two 1940 QCs leave 19 by 1955Q1 on every placement, so the record
    # omits what began the prior, and the rule refuses by name.
    person, years = _impossible(
        AGRICULTURAL, qcs_1940=(True, True, False, False), y1966=y1966
    )
    row = i.evaluate_insured_status(
        "b1", Fraction(5, 2), lambda: _disability(person, years)
    )
    assert row.unsupported is not None
    assert (
        row.unsupported.reason
        is i.InsuredUnsupportedReason.ASSIGNMENT_COMPLEXITY
    )
    assert count_family_outcomes((row,)).weight == Fraction(5, 2)


def _dli_record(extra_1954):
    person = i.Person(
        date(1926, 2, 2),
        sex=i.Sex.FEMALE,
        prior_disability_periods=(),
        prior_disability_periods_provenance=OBSERVED,
        disability_onset=date(1963, 1, 15),
        current_disability_period_established=True,
        current_disability_period_provenance=OBSERVED,
        current_disability_period_end=date(1967, 12, 31),
        current_disability_period_end_provenance=OBSERVED,
        sspa211_applies=False,
        sspa211_provenance=OBSERVED,
    )
    flags = {year: [False] * 4 for year in range(1937, 1978)}
    for quarter in range(1958 * 4 + 1, 1963 * 4):
        flags[quarter // 4][quarter % 4] = True
    flags[1963][1] = True
    flags[1954][0] = extra_1954
    years = {
        year: i.CoverageYear(OBSERVED, qc_quarters=tuple(row))
        for year, row in flags.items()
    }
    return i.insured_status(
        person, years, date(1977, 1, 1), test=i.InsuredTest.DISABILITY
    )


def test_an_earlier_start_can_bring_the_dli_earlier_intended():
    # The 1954Q1 QC lets the period start in 1963Q1, so 1963Q2 turns into an
    # interior quarter and stops counting (Act 213(a)(2)(B)(i)). The route
    # stays 20 of 40, and the DLI falls earlier.
    before, after = _dli_record(False), _dli_record(True)
    assert before.disability.rule == after.disability.rule
    assert after.disability.rule == "disability_20_of_40"
    assert before.dli.lower == before.dli.upper == date(1972, 9, 30)
    assert after.dli.lower == after.dli.upper == date(1968, 12, 31)
