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

import dataclasses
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
    # ALL asks CURRENTLY first, and an UNKNOWN 1966 decides that status
    # before DISABILITY reaches the prior's placement.
    person, years, options = _record(y1955=AGRICULTURAL, unknown_1966=True)
    for test in (i.InsuredTest.ALL, i.InsuredTest.CURRENTLY):
        row = _row(person, years, options, test)
        assert row.unsupported is not None
        assert (
            row.unsupported.reason
            is i.InsuredUnsupportedReason.UNKNOWN_EARNINGS
        )
        assert count_family_outcomes((row,)).weight == Fraction(5, 2)


def test_a_prior_the_ordinary_route_begins_never_reaches_b1(monkeypatch):
    # Four 1949 QCs and 1951-54 give 20 of 40 in 1955Q1, so 404.130(b)
    # begins the prior on every placement, and the late 1955 QC may meet
    # 20 of 40 in 1965Q3.
    person, years, options = _record(y1955=AGRICULTURAL, qcs_1940=(False,) * 4)
    years[1949] = i.CoverageYear(OBSERVED, qc_quarters=(True,) * 4)
    bases = []
    real = i._prior_basis

    def recorded(*args, **kwargs):
        bases.append(real(*args, **kwargs))
        return bases[-1]

    monkeypatch.setattr(i, "_prior_basis", recorded)
    result = i.insured_status(person, years, QUERY, **options)
    assert bases and set(bases) == {False}
    assert result.disability.insured
    assert result.disability.qc_count_lower == 20
    assert result.dli.lower == result.dli.upper == date(1965, 9, 30)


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


# Round 2 of the audit: two listed priors that need one annual QC in two
# quarters. The 1955 prior needs the $100 QC in 1955Q1 to reach 20 QCs by its
# start (RS00301.480 B.1). The July 1965 prior needs it in 1955Q4 to reach 20
# of 40 in 1965Q3. Each check alone finds its placement, but no placement
# begins both, so the record omits a fact and the row keeps its weight.

TWO_PRIOR_QUERY = date(1977, 3, 1)


def _two_priors(
    y1955,
    *,
    y1966=None,
    exit_month=None,
    conditions=frozenset(),
):
    """Round 2's record, with an established current period from July 1976.

    Nothing after 1965Q3 is credited, so no placement insures a quarter of
    the current period, and an input error stands where the priors hold.
    """
    person = i.Person(
        date(1915, 2, 2),
        sex=i.Sex.FEMALE,
        prior_disability_periods=(
            i.DisabilityPeriod(date(1955, 1, 1), date(1955, 9, 30)),
            i.DisabilityPeriod(date(1965, 7, 1), date(1966, 9, 30)),
        ),
        prior_disability_periods_provenance=OBSERVED,
        disability_onset=date(1976, 7, 15),
        current_disability_period_established=True,
        current_disability_period_provenance=OBSERVED,
        current_disability_period_end_provenance=(
            i.EarningsProvenance.UNKNOWN
        ),
        sspa211_applies=False,
        sspa211_provenance=OBSERVED,
        conditions=frozenset(conditions),
    )
    last = exit_month.year if exit_month else TWO_PRIOR_QUERY.year
    years = {
        year: i.CoverageYear(OBSERVED, qc_quarters=(False,) * 4)
        for year in range(1937, last + 1)
    }
    years[1940] = i.CoverageYear(
        OBSERVED, qc_quarters=(True, True, True, False)
    )
    for year in (*range(1951, 1955), *range(1961, 1965)):
        years[year] = i.CoverageYear(OBSERVED, qc_quarters=(True,) * 4)
    years[1965] = i.CoverageYear(
        OBSERVED, qc_quarters=(True, True, True, False)
    )
    years[1955] = y1955
    if y1966 is not None:
        years[1966] = y1966
    options = {"coverage_end_month": exit_month} if exit_month else {}
    return person, years, options


def _outcome(person, years, options):
    """``invalid`` for an input error, else the row's refusal reason or ok."""
    try:
        row = i.evaluate_insured_status(
            "two",
            Fraction(5, 2),
            lambda: i.insured_status(
                person,
                years,
                TWO_PRIOR_QUERY,
                test=i.InsuredTest.DISABILITY,
                **options,
            ),
        )
    except i.InvalidFamilyInput:
        return "invalid"
    assert count_family_outcomes((row,)).weight == Fraction(5, 2)
    return row.unsupported.reason.value if row.unsupported else "ok"


def _pay(count):
    return i.CoverageYear(OBSERVED, agricultural_wages=Fraction(100 * count))


def _placed(quarters):
    return i.CoverageYear(
        OBSERVED, qc_quarters=tuple(q in quarters for q in range(4))
    )


EXIT_1970 = date(1970, 12, 1)
TWO_PRIOR_VARIANTS = {
    "plain": {},
    "exit": {"exit_month": EXIT_1970},
    **{
        f"flag_{condition.value}": {"conditions": {condition}}
        for condition in sorted(
            i._FULLY_INSURED_ROUTE_CONDITIONS, key=lambda c: c.value
        )
    },
}


def test_two_priors_by_hand():
    before = frozenset(range(1940 * 4, 1940 * 4 + 3)) | frozenset(
        range(1951 * 4, 1955 * 4)
    )
    later = frozenset(range(1961 * 4, 1965 * 4 + 3))
    # The 1955 prior begins only where the QC sits by 1955Q1.
    assert len(before | {1955 * 4}) == 20
    # The 1965 prior's 40 quarters end in 1965Q3 and, with the 1955 period
    # excluded or disregarded, reach back to 1955Q4 alone.
    window = frozenset(range(1965 * 4 + 2 - 39, 1965 * 4 + 3))
    assert min(window) == 1955 * 4 + 3
    assert len((later | {1955 * 4}) & window) == 19
    assert len((later | {1955 * 4 + 3}) & window) == 20


@pytest.mark.parametrize("variant", sorted(TWO_PRIOR_VARIANTS))
def test_two_priors_one_qc_keep_the_row(variant):
    person, years, options = _two_priors(
        _pay(1), **TWO_PRIOR_VARIANTS[variant]
    )
    assert _outcome(person, years, options) == (
        i.InsuredUnsupportedReason.ASSIGNMENT_COMPLEXITY.value
    )
    with pytest.raises(
        i.InsuredConfigurationUnsupported,
        match="No one annual placement begins every listed prior",
    ):
        i.insured_status(
            person,
            years,
            TWO_PRIOR_QUERY,
            test=i.InsuredTest.DISABILITY,
            **options,
        )


def test_two_priors_one_qc_and_an_unknown_later_year_keep_the_row():
    person, years, options = _two_priors(_pay(1), y1966=UNKNOWN_YEAR)
    assert _outcome(person, years, options) == (
        i.InsuredUnsupportedReason.ASSIGNMENT_COMPLEXITY.value
    )


@pytest.mark.parametrize("variant", sorted(TWO_PRIOR_VARIANTS))
def test_two_qcs_in_q1_and_q4_begin_both_priors_so_the_error_stands(variant):
    person, years, options = _two_priors(
        _pay(2), **TWO_PRIOR_VARIANTS[variant]
    )
    assert _outcome(person, years, options) == "invalid"


@pytest.mark.parametrize("count", [1, 2])
@pytest.mark.parametrize("variant", sorted(TWO_PRIOR_VARIANTS))
def test_the_annual_record_errs_only_where_a_fixed_placement_does(
    variant, count
):
    """An input error needs one fixed placement that errs.

    A fixed 1955 declaration that leaves a prior unbegun keeps its row, so
    the fixed placements that err are the ones that begin both priors. The
    annual record raises the input error exactly when one of them does, and
    otherwise keeps its weight.
    """
    person, years, options = _two_priors(
        _pay(count), **TWO_PRIOR_VARIANTS[variant]
    )
    fixed = []
    for quarters in combinations(range(4), count):
        placed = dict(years)
        placed[1955] = _placed(quarters)
        fixed.append(_outcome(person, placed, options))
    assert ("invalid" in fixed) is (count == 2)
    assert (_outcome(person, years, options) == "invalid") is (
        "invalid" in fixed
    )


def test_an_unknown_later_year_keeps_the_row_on_every_fixed_placement():
    person, years, options = _two_priors(_pay(1), y1966=UNKNOWN_YEAR)
    for quarters in combinations(range(4), 1):
        for flags in product((False, True), repeat=4):
            placed = dict(years)
            placed[1955] = _placed(quarters)
            placed[1966] = i.CoverageYear(OBSERVED, qc_quarters=flags)
            assert _outcome(person, placed, options) != "invalid"


def _two_flexible(variant):
    """Round 2's record with two 1940 QCs, $200 of 1955 pay and the 1955
    prior from April 1.

    With 18 QCs before 1955, the 1955 prior needs both 1955 QCs by its first
    quarter, in 1955Q1 and Q2. The 1965 prior needs one in 1955Q4, so no
    placement of the two begins both.
    """
    person, years, options = _two_priors(
        _pay(2), **TWO_PRIOR_VARIANTS[variant]
    )
    person = dataclasses.replace(
        person,
        prior_disability_periods=(
            i.DisabilityPeriod(date(1955, 4, 1), date(1955, 9, 30)),
            person.prior_disability_periods[1],
        ),
    )
    years[1940] = i.CoverageYear(
        OBSERVED, qc_quarters=(True, True, False, False)
    )
    return person, years, options


@pytest.mark.parametrize("variant", sorted(TWO_PRIOR_VARIANTS))
def test_two_flexible_qcs_no_placement_fits_keep_the_row(variant):
    person, years, options = _two_flexible(variant)
    fixed = []
    for quarters in combinations(range(4), 2):
        placed = dict(years)
        placed[1955] = _placed(quarters)
        fixed.append(_outcome(person, placed, options))
    assert "invalid" not in fixed
    assert _outcome(person, years, options) == (
        i.InsuredUnsupportedReason.ASSIGNMENT_COMPLEXITY.value
    )


def _three_priors(variant):
    """Round 2's record with a special prior from April 1938 and the 1955
    prior from April 1.

    QCs in 1937 and 1938Q1-Q2 begin the 1938 prior. The 1955 prior's
    continuity needs the 1955 QC in 1955Q1 and the 1965 prior needs it in
    1955Q4, so the last prior decides.
    """
    person, years, options = _two_priors(
        _pay(1), **TWO_PRIOR_VARIANTS[variant]
    )
    person = dataclasses.replace(
        person,
        prior_disability_periods=(
            i.DisabilityPeriod(
                date(1938, 4, 1), date(1939, 3, 31), special_insured=True
            ),
            i.DisabilityPeriod(date(1955, 4, 1), date(1955, 9, 30)),
            person.prior_disability_periods[1],
        ),
    )
    years[1937] = i.CoverageYear(OBSERVED, qc_quarters=(True,) * 4)
    years[1938] = i.CoverageYear(
        OBSERVED, qc_quarters=(True, True, False, False)
    )
    return person, years, options


@pytest.mark.parametrize("variant", sorted(TWO_PRIOR_VARIANTS))
def test_the_third_prior_can_decide_the_joint_placement(variant):
    person, years, options = _three_priors(variant)
    fixed = []
    for quarter in range(4):
        placed = dict(years)
        placed[1955] = _placed((quarter,))
        fixed.append(_outcome(person, placed, options))
    assert "invalid" not in fixed
    assert _outcome(person, years, options) == (
        i.InsuredUnsupportedReason.ASSIGNMENT_COMPLEXITY.value
    )


# Where UNKNOWN earnings are left to decide the current period, the rule has
# proved nothing on every placement, so a prior that only some placements
# begin refuses by its own name (round 2 of the audit).


def _open_year(open_year, y1955):
    """The 1955 prior, an established period from July 1965, one open year.

    Credits run 1961Q1 to 1965Q3 apart from ``open_year``. Even the full year
    reaches 20 of 40 only by putting the 1955 QC in 1955Q4, which leaves the
    prior unbegun.
    """
    person, years = _impossible(y1955)
    for year in range(1961, 1965):
        years[year] = i.CoverageYear(OBSERVED, qc_quarters=(True,) * 4)
    years[1965] = i.CoverageYear(
        OBSERVED, qc_quarters=(True, True, True, False)
    )
    years[open_year] = UNKNOWN_YEAR
    return person, years


def _row_at(person, years):
    return i.evaluate_insured_status(
        "open", Fraction(5, 2), lambda: _disability(person, years)
    )


@pytest.mark.parametrize("open_year", [1961, 1964])
def test_an_open_year_names_the_placement_conflict(open_year):
    person, years = _open_year(open_year, AGRICULTURAL)
    row = _row_at(person, years)
    assert (
        row.unsupported.reason
        is i.InsuredUnsupportedReason.DISABILITY_BEFORE_1956
    )
    assert row.unsupported.detail == (
        "Annual placement decides whether RS00301.480 began a listed prior "
        "before 1956"
    )
    assert count_family_outcomes((row,)).weight == Fraction(5, 2)


@pytest.mark.parametrize("open_year", [1961, 1964])
def test_with_the_qc_fixed_in_q1_every_completion_errs(open_year):
    person, years = _open_year(open_year, _placed((0,)))
    for flags in product((False, True), repeat=4):
        completed = dict(years)
        completed[open_year] = i.CoverageYear(OBSERVED, qc_quarters=flags)
        with pytest.raises(i.InvalidFamilyInput, match="no possible insured"):
            _disability(person, completed)


def test_unknown_earnings_still_decide_where_the_prior_is_fixed():
    # With the QC fixed in 1955Q1 and credits through 1965Q2, 1966's
    # completions decide whether the current period has an insured start.
    person, years = _impossible(_placed((0,)), y1966=UNKNOWN_YEAR)
    for year in range(1961, 1965):
        years[year] = i.CoverageYear(OBSERVED, qc_quarters=(True,) * 4)
    years[1965] = i.CoverageYear(
        OBSERVED, qc_quarters=(True, True, False, False)
    )
    row = _row_at(person, years)
    assert (
        row.unsupported.reason is i.InsuredUnsupportedReason.UNKNOWN_EARNINGS
    )
    assert row.unsupported.detail == (
        "Unknown earnings may decide a valid established current period"
    )
    outcomes = set()
    for flags in product((False, True), repeat=4):
        completed = dict(years)
        completed[1966] = i.CoverageYear(OBSERVED, qc_quarters=flags)
        try:
            _disability(person, completed)
        except i.InvalidFamilyInput:
            outcomes.add("invalid")
        except i.InsuredConfigurationUnsupported:
            outcomes.add("refused")
        else:
            outcomes.add("valid")
    assert {"invalid", "valid"} <= outcomes


# Two ordinary priors can want one annual QC in different quarters too. Each
# passes even the every-placement check, since neither rests on B.1, so
# where UNKNOWN earnings are left to decide the current period only the joint
# check names the conflict.

PAIR_QUERY = date(1981, 3, 1)
PAIR_UNKNOWN = tuple(range(1975, 1980))


def _ordinary_pair(y1960, unknown):
    """Priors from 1960Q1 and 1970Q3 that share one 1960 QC.

    The 19 QCs from 1955Q2 through 1959Q4 reach 20 of 40 at 1960Q1 only with
    the 1960 QC in 1960Q1. The 19 from 1961Q1 through 1965Q3 reach 20 of 40
    at 1970Q3 only with it in 1960Q4. Only the ``unknown`` years can insure
    the established period from July 1980.
    """
    person = i.Person(
        date(1925, 2, 2),
        sex=i.Sex.FEMALE,
        prior_disability_periods=(
            i.DisabilityPeriod(date(1960, 1, 1), date(1960, 9, 30)),
            i.DisabilityPeriod(date(1970, 7, 1), date(1971, 6, 30)),
        ),
        prior_disability_periods_provenance=OBSERVED,
        disability_onset=date(1980, 7, 15),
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
        for year in range(1937, 1978)
    }
    years.update(
        (year, i.CoverageYear(OBSERVED, qc_count=0))
        for year in range(1978, PAIR_QUERY.year + 1)
    )
    years[1955] = i.CoverageYear(
        OBSERVED, qc_quarters=(False, True, True, True)
    )
    for year in (*range(1956, 1960), *range(1961, 1965)):
        years[year] = i.CoverageYear(OBSERVED, qc_quarters=(True,) * 4)
    years[1965] = i.CoverageYear(
        OBSERVED, qc_quarters=(True, True, True, False)
    )
    years[1960] = y1960
    for year in unknown:
        years[year] = UNKNOWN_YEAR
    return person, years


def _pair_outcome(person, years):
    try:
        row = i.evaluate_insured_status(
            "pair",
            Fraction(5, 2),
            lambda: i.insured_status(
                person, years, PAIR_QUERY, test=i.InsuredTest.DISABILITY
            ),
        )
    except i.InvalidFamilyInput:
        return "invalid"
    assert count_family_outcomes((row,)).weight == Fraction(5, 2)
    return row.unsupported.reason.value if row.unsupported else "ok"


def test_two_ordinary_priors_one_qc_keep_the_row_with_unknown_earnings():
    person, years = _ordinary_pair(_pay(1), PAIR_UNKNOWN)
    with pytest.raises(
        i.InsuredConfigurationUnsupported,
        match="No one annual placement begins every listed prior",
    ):
        i.insured_status(
            person, years, PAIR_QUERY, test=i.InsuredTest.DISABILITY
        )
    assert _pair_outcome(person, years) == (
        i.InsuredUnsupportedReason.ASSIGNMENT_COMPLEXITY.value
    )


@pytest.mark.parametrize("unknown", [(), PAIR_UNKNOWN], ids=["known", "open"])
@pytest.mark.parametrize("count", [1, 2])
def test_two_ordinary_priors_follow_the_fixed_placements(count, unknown):
    """The annual record errs, or leaves the period to UNKNOWN earnings,
    exactly where a fixed placement that begins both priors does."""
    person, years = _ordinary_pair(_pay(count), unknown)
    fixed = set()
    for quarters in combinations(range(4), count):
        placed = dict(years)
        placed[1960] = _placed(quarters)
        fixed.add(_pair_outcome(person, placed))
    left = (
        "invalid"
        if not unknown
        else (i.InsuredUnsupportedReason.UNKNOWN_EARNINGS.value)
    )
    assert (left in fixed) is (count == 2)
    assert (_pair_outcome(person, years) == left) is (left in fixed)


def test_an_open_year_before_the_last_start_decides_the_joint_placement():
    # Any 1966 QC gives the 1970 prior 20 of 40 without the 1960 QC, so
    # one placement, 1960Q1, begins both priors. With none, the priors
    # conflict as above. Each prior holds on every completion, and no
    # completion can insure the current period.
    person, years = _ordinary_pair(_pay(1), ())
    years[1966] = UNKNOWN_YEAR
    with pytest.raises(
        i.InsuredConfigurationUnsupported,
        match="Unknown earnings decide whether one placement begins every "
        "listed prior",
    ):
        i.insured_status(
            person, years, PAIR_QUERY, test=i.InsuredTest.DISABILITY
        )
    assert _pair_outcome(person, years) == (
        i.InsuredUnsupportedReason.UNKNOWN_EARNINGS.value
    )
    for flags in product((False, True), repeat=4):
        completed = dict(years)
        completed[1966] = i.CoverageYear(OBSERVED, qc_quarters=flags)
        errs = any(flags)
        assert (_pair_outcome(person, completed) == "invalid") is errs
        for quarter in range(4):
            placed = dict(completed)
            placed[1960] = _placed((quarter,))
            assert (_pair_outcome(person, placed) == "invalid") is (
                errs and quarter == 0
            )


def test_more_than_4096_fillings_refuse_by_name():
    # Three open years give 4,096 completions. The search tries at least one
    # filling on each, and all four where the open years hold no QC.
    person, years = _ordinary_pair(_pay(1), ())
    for year in (1966, 1967, 1968):
        years[year] = UNKNOWN_YEAR
    with pytest.raises(
        i.InsuredConfigurationUnsupported,
        match="Checking whether one placement begins every listed prior "
        "needs more than 4096 fillings",
    ):
        i.insured_status(
            person, years, PAIR_QUERY, test=i.InsuredTest.DISABILITY
        )
    assert _pair_outcome(person, years) == (
        i.InsuredUnsupportedReason.ASSIGNMENT_COMPLEXITY.value
    )


@pytest.mark.parametrize(
    "y1960, unknown",
    [
        (_placed((0, 3)), (1966, 1967, 1968, 1969)),
        (_pay(2), (1966, 1967, 1968)),
    ],
    ids=["fixed", "annual"],
)
def test_a_placement_on_lower_credits_settles_the_search(y1960, unknown):
    # QCs in 1960Q1 and Q4 begin both priors, and open years only add QCs,
    # so the record errs however the open years complete. Without the
    # lower-credit check, 65,536 completions or 4,096 fillings would refuse.
    person, years = _ordinary_pair(y1960, ())
    for year in unknown:
        years[year] = UNKNOWN_YEAR
    assert _pair_outcome(person, years) == "invalid"


PAIR_FLAGS = (None, *sorted(i._FULLY_INSURED_ROUTE_CONDITIONS, key=str))


@pytest.mark.parametrize(
    "unknown",
    [(), (1966,), (1961, 1966), PAIR_UNKNOWN],
    ids=["known", "1966", "1961_1966", "late"],
)
def test_the_lower_credit_check_agrees_with_the_full_search(
    monkeypatch, unknown
):
    """Where the full search runs within its caps, trying lower credits
    first changes no outcome."""
    records = []
    for y1960 in (
        _pay(1),
        _pay(2),
        _placed((0,)),
        _placed((3,)),
        _placed((0, 3)),
    ):
        for flag in PAIR_FLAGS:
            person, years = _ordinary_pair(y1960, unknown)
            if flag is not None:
                person = dataclasses.replace(
                    person, conditions=frozenset({flag})
                )
            records.append((person, years))
    decide = i._lower_credits_decide
    asked = []

    def spy(*args):
        asked.append(decide(*args))
        return asked[-1]

    monkeypatch.setattr(i, "_lower_credits_decide", spy)
    first = [_pair_outcome(person, years) for person, years in records]
    assert True in asked
    monkeypatch.setattr(i, "_lower_credits_decide", lambda *_: False)
    assert [_pair_outcome(p, y) for p, y in records] == first


def test_lower_credits_decide_only_where_completions_add_qcs():
    person, _ = _ordinary_pair(_pay(1), ())
    open_year = {1966: ((), 0)}, {1966: ((), 4)}
    assert i._lower_credits_decide(person, *open_year)
    # A completion fixes a pre-1978 year's quarters, so an annual QC on
    # lower credits may land elsewhere than the lower placement put it.
    assert not i._lower_credits_decide(
        person, {1966: ((), 1)}, {1966: ((), 4)}
    )
    # A later year's count stays assignable on every completion.
    assert i._lower_credits_decide(person, {1980: ((), 1)}, {1980: ((), 4)})
    for change in (
        {
            "conditions": frozenset(
                {sorted(i._FULLY_INSURED_ROUTE_CONDITIONS, key=str)[0]}
            )
        },
        {
            "prior_disability_periods": (
                i.DisabilityPeriod(date(1955, 1, 1), date(1955, 9, 30)),
                person.prior_disability_periods[1],
            )
        },
        {
            # Born in 1935, the worker is under 31 at the 1960 onset.
            "birth_date": date(1935, 2, 2),
            "prior_disability_periods": (
                dataclasses.replace(
                    person.prior_disability_periods[0], special_insured=True
                ),
                person.prior_disability_periods[1],
            ),
        },
    ):
        changed = dataclasses.replace(person, **change)
        assert not i._lower_credits_decide(changed, *open_year)


def _status_record(extra_1954, test):
    """Round 2's CURRENTLY case: a period's start moves with one more QC."""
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
    flags = {year: [False] * 4 for year in range(1937, 1969)}
    credited = (
        *range(1955 * 4, 1958 * 4 + 2),
        *range(1961 * 4, 1962 * 4 + 1),
        1963 * 4 + 1,
    )
    for quarter in credited:
        flags[quarter // 4][quarter % 4] = True
    flags[1954][0] = extra_1954
    years = {
        year: i.CoverageYear(OBSERVED, qc_quarters=tuple(row))
        for year, row in flags.items()
    }
    return i.insured_status(person, years, date(1968, 1, 1), test=test)


@pytest.mark.parametrize("test", [i.InsuredTest.ALL, i.InsuredTest.CURRENTLY])
def test_a_qc_that_moves_the_period_start_can_end_currently_insured(test):
    # Without the 1954Q1 QC the period starts in 1963Q2, an endpoint that
    # keeps its credit, and CURRENTLY counts 6 of 13 at 1968Q1. With it the
    # period starts in 1963Q1, 1963Q2 becomes an interior quarter (404.120(b))
    # and the count falls to 5. Status is monotone only where the route and
    # the period's boundaries stay fixed.
    before = _status_record(False, test)
    after = _status_record(True, test)
    assert before.current_disability_period_start == date(1963, 4, 1)
    assert after.current_disability_period_start == date(1963, 1, 15)
    assert before.currently.insured and not after.currently.insured
    assert before.currently.qc_count_lower == 6
    assert after.currently.qc_count_lower == 5
    assert before.currently.required == after.currently.required == 6


# Round 3 of the audit: a later agricultural year moves B.1's exclusion, a
# conflict on every completion outranks UNKNOWN earnings, and B.1's
# continuity skips the quarters an earlier prior holds.


def _agricultural_pair(**variant):
    """Two priors whose B.1 support turns on a 1956 agricultural QC.

    Twenty QCs from 1940Q1 through 1954Q4 and 18 from 1961Q1 through
    1965Q2. The 1965 prior needs the 1955 QC in 1955Q4 for its 20 of 40,
    which leaves the 1955 prior to B.1. A 1956 QC in 1956Q1 gives 20 of 40
    in 1956Q1, which excludes B.1 (RS 00301.480 A); in a later quarter it
    doesn't, since 1946Q2 has left the window.
    """
    person, years, options = _two_priors(_pay(1), **variant)
    years[1940] = _placed({0})
    years[1945] = _placed({1})
    years[1946] = _placed({1, 2})
    years[1965] = _placed({0, 1})
    years[1956] = _pay(1)
    return person, years, options


def _fixed_errors(person, years, options, late):
    """The (1955, ``late``) quarter pairs whose fixed placement errs."""
    errs = set()
    for q1955, q_late in product(range(4), repeat=2):
        placed = dict(years)
        placed[1955] = _placed({q1955})
        placed[late] = _placed({q_late})
        if _outcome(person, placed, options) == "invalid":
            errs.add((q1955, q_late))
    return errs


@pytest.mark.parametrize("variant", sorted(TWO_PRIOR_VARIANTS))
def test_a_later_agricultural_year_is_fixed_in_the_joint_search(variant):
    person, years, options = _agricultural_pair(**TWO_PRIOR_VARIANTS[variant])
    errs = _fixed_errors(person, years, options, 1956)
    if variant == "plain":
        assert errs == {(3, 1), (3, 2), (3, 3)}
    assert errs
    assert _outcome(person, years, options) == "invalid"


def _late_record(late):
    """The audit's record with its late QC moved to ``late``.

    Two credits sit ten years before ``late``, so a late QC in its first
    quarter reaches 20 of 40 there and excludes B.1 for the 1955 prior. The
    1965 prior runs to December 1965, which keeps 1960 off its own
    12-quarter edges, so only the B.1 search fixes ``late``.
    """
    person, years, options = _agricultural_pair()
    person = dataclasses.replace(
        person,
        prior_disability_periods=(
            person.prior_disability_periods[0],
            i.DisabilityPeriod(date(1965, 7, 1), date(1965, 12, 31)),
        ),
    )
    years[1946] = _placed(set())
    years[1956] = _placed(set())
    years[late - 10] = _placed({1, 2})
    years[late] = _pay(1)
    return person, years, options


@pytest.mark.parametrize("late", [1956, 1958, 1960])
def test_each_year_through_1960_is_fixed_in_the_joint_search(late):
    person, years, options = _late_record(late)
    assert _fixed_errors(person, years, options, late) == {
        (3, 1),
        (3, 2),
        (3, 3),
    }
    assert _outcome(person, years, options) == "invalid"


def _unknown_1959(y1959=UNKNOWN_YEAR):
    """A 1955 prior and a 1958 prior that need the 1955 QC in 1955Q4.

    The 1958 prior's 20 of 40 skips the 1955 prior's three quarters and
    reaches 1947Q3 only when none of them holds a QC. A full 1959 then
    reaches 20 of 40 in 1959Q4, which excludes B.1 for the 1955 prior.
    """
    person, _, options = _two_priors(_pay(1))
    person = dataclasses.replace(
        person,
        prior_disability_periods=(
            person.prior_disability_periods[0],
            i.DisabilityPeriod(date(1958, 1, 1), date(1958, 12, 31)),
        ),
    )
    years = {
        year: _placed(set()) for year in range(1937, TWO_PRIOR_QUERY.year + 1)
    }
    years.update(
        {
            1940: _placed({0}),
            1945: _placed({2, 3}),
            1947: _placed({2}),
            1955: _pay(1),
            1957: _placed({3}),
            1958: _placed({0}),
            1959: y1959,
        }
    )
    for year in range(1951, 1955):
        years[year] = _placed(range(4))
    return person, years, options


def test_an_unknown_year_through_1960_decides_the_joint_placement():
    # Completions run through 1960, where more credits can exclude B.1, not
    # only through the last prior's start.
    person, years, options = _unknown_1959()
    with pytest.raises(
        i.InsuredConfigurationUnsupported,
        match="Unknown earnings decide whether one placement begins every "
        "listed prior",
    ):
        i.insured_status(
            person, years, TWO_PRIOR_QUERY, test=i.InsuredTest.DISABILITY
        )
    assert _outcome(person, years, options) == (
        i.InsuredUnsupportedReason.UNKNOWN_EARNINGS.value
    )
    assert _outcome(*_unknown_1959(_placed(set()))) == "invalid"
    fixed = {}
    for q1955 in range(4):
        for count in (0, 4):
            person, placed, options = _unknown_1959(_placed(range(count)))
            placed[1955] = _placed({q1955})
            fixed[q1955, count] = _outcome(person, placed, options)
    assert {k for k, v in fixed.items() if v == "invalid"} == {(3, 0)}


def test_an_unknown_early_year_keeps_the_joint_unknown_refusal():
    # With 1940 UNKNOWN, some completions support both priors and others
    # don't, so UNKNOWN earnings decide, not a conflict on every completion.
    person, years, options = _agricultural_pair()
    years[1940] = UNKNOWN_YEAR
    with pytest.raises(
        i.InsuredConfigurationUnsupported,
        match="Unknown earnings decide whether one placement begins every "
        "listed prior",
    ):
        i.insured_status(
            person, years, TWO_PRIOR_QUERY, test=i.InsuredTest.DISABILITY
        )


def test_a_conflict_on_every_completion_outranks_unknown_earnings():
    # 1961 UNKNOWN in place of four QCs. Even four 1961 QCs leave the 1970
    # prior needing the 1960 QC in 1960Q4, while the 1960 prior needs it in
    # 1960Q1, so no completion holds both priors.
    person, years = _ordinary_pair(_pay(1), ())
    years[1961] = UNKNOWN_YEAR
    with pytest.raises(
        i.InsuredConfigurationUnsupported,
        match="No one annual placement begins every listed prior",
    ):
        i.insured_status(
            person, years, PAIR_QUERY, test=i.InsuredTest.DISABILITY
        )
    assert _pair_outcome(person, years) == (
        i.InsuredUnsupportedReason.ASSIGNMENT_COMPLEXITY.value
    )
    for quarter in range(4):
        for flags in product((False, True), repeat=4):
            placed = dict(years)
            placed[1960] = _placed({quarter})
            placed[1961] = i.CoverageYear(OBSERVED, qc_quarters=flags)
            assert _pair_outcome(person, placed) != "invalid"


def test_a_conflict_on_some_completions_keeps_the_unknown_refusal():
    # With $200 the QCs can sit in 1960Q1 and 1960Q4, and a full 1961 then
    # begins both priors, so the individual UNKNOWN refusal stands.
    person, years = _ordinary_pair(_pay(2), ())
    years[1961] = UNKNOWN_YEAR
    with pytest.raises(
        i.InsuredConfigurationUnsupported,
        match="Unknown earnings decide a listed prior's support",
    ):
        i.insured_status(
            person, years, PAIR_QUERY, test=i.InsuredTest.DISABILITY
        )
    placed = dict(years)
    placed[1960] = _placed({0, 3})
    placed[1961] = _placed(range(4))
    assert _pair_outcome(person, placed) == "invalid"


def test_b1_continuity_skips_the_quarters_an_earlier_prior_holds():
    # B.1's six-quarter continuity reads the continuous clock, which skips
    # a listed prior's interior and keeps its credited endpoints
    # (RS 00301.132 B.2). So with a prior from July 1952 through 1954, the
    # 1955 prior's counts hold though 1953 holds no QC, and fail without
    # that prior: continuity needs no four QCs in each earlier year.
    person = i.Person(
        date(1915, 2, 2),
        sex=i.Sex.FEMALE,
        prior_disability_periods=(
            i.DisabilityPeriod(date(1952, 7, 1), date(1954, 12, 31)),
            i.DisabilityPeriod(date(1955, 1, 1), date(1955, 9, 30)),
        ),
        prior_disability_periods_provenance=OBSERVED,
        disability_onset=date(1976, 7, 15),
        current_disability_period_established=False,
        current_disability_period_provenance=OBSERVED,
        sspa211_applies=False,
        sspa211_provenance=OBSERVED,
    )
    alone = dataclasses.replace(
        person, prior_disability_periods=person.prior_disability_periods[1:]
    )
    credited = {
        *range(1938 * 4, 1941 * 4 + 2),
        *range(1951 * 4, 1952 * 4 + 2),
    }
    credits = {
        year: (
            tuple(q for q in range(year * 4, year * 4 + 4) if q in credited),
            0,
        )
        for year in range(1937, 1956)
    }
    assert credits[1953] == ((), 0)
    assert i._pre1956_counts(person, credits, 1955 * 4, None)
    assert not i._pre1956_counts(alone, credits, 1955 * 4, None)
