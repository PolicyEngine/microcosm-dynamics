"""Statutory conformance on invented histories.

Tier: unit, assigned once by tests/conftest.py. The partial query years
in the two direct-flag probes also exercise validation after coverage ends.
"""

from collections import Counter
from dataclasses import replace
from datetime import date
from fractions import Fraction
from itertools import combinations, product
from types import SimpleNamespace

import pytest
from hypothesis import example, given, settings
from hypothesis import strategies as st

from populace_dynamics.track_b import insured_status as i
from populace_dynamics.track_b.gross_benefits import count_family_outcomes
from tests.test_track_b_insured_status import history
from tests.test_track_b_insured_status_b1_placement import (
    PAIR_QUERY,
    QUERY,
    TWO_PRIOR_QUERY,
    UNKNOWN_YEAR,
    _agricultural_pair,
    _ordinary_pair,
    _pay,
    _placed,
    _record,
    _two_priors,
)

OBSERVED = i.EarningsProvenance.OBSERVED
UNKNOWN = i.EarningsProvenance.UNKNOWN
DISABILITY = i.InsuredTest.DISABILITY
WEIGHT = Fraction(5, 2)


def _record_for(case, opened, amount, extra):
    if case == "ordinary":
        person = i.Person(
            date(1980, 2, 2),
            sex=i.Sex.FEMALE,
            prior_disability_periods_provenance=OBSERVED,
            current_disability_period_established=False,
            current_disability_period_provenance=OBSERVED,
            sspa211_applies=False,
            sspa211_provenance=OBSERVED,
        )
        month = date(2020, 1, 1)
        years = history(person, month, dict.fromkeys(range(2000, 2020), extra))
        for y in range(2000, 2000 + opened):
            years[y] = UNKNOWN_YEAR
        return person, years, month, i.InsuredTest.ALL

    if case == "later":
        p, years, _ = _record(y1955=_placed(()))
        p = replace(
            p,
            prior_disability_periods=(
                i.DisabilityPeriod(date(1956, 1, 1), date(1956, 9, 30)),
            ),
            current_disability_period_established=None,
            current_disability_period_provenance=UNKNOWN,
        )
        years[1940] = _placed(())
        years[1949] = UNKNOWN_YEAR
        years[1960] = _placed((3,))
        return p, years, QUERY, DISABILITY

    if case == "special":
        p, _ = _ordinary_pair(_placed(()), ())
        p = replace(
            p,
            birth_date=date(1951, 2, 2),
            disability_onset=date(1984, 7, 15),
            prior_disability_periods=(
                i.DisabilityPeriod(date(1973, 7, 1), date(1973, 12, 31), True),
            ),
            current_disability_period_established=None,
            current_disability_period_provenance=UNKNOWN,
        )
        month = date(1984, 9, 1)
        years = history(p, month, dict.fromkeys(range(1974, 1982), 4))
        years[1972] = _placed(range(4))
        years[1973] = UNKNOWN_YEAR
        return p, years, month, DISABILITY

    if case == "deferred":
        p, _ = _ordinary_pair(_placed(()), ())
        p = replace(
            p,
            birth_date=date(1933, 2, 2),
            prior_disability_periods=(
                i.DisabilityPeriod(date(1955, 1, 1), date(1955, 9, 30), True),
            ),
        )
        years = history(p, PAIR_QUERY, dict.fromkeys(range(1949, 1952), 4))
        years[1952] = _placed((0,))
        years[1953] = _placed((2, 3))
        years[1954] = i.CoverageYear(
            OBSERVED,
            quarterly_wages=tuple(map(Fraction, (0, 50, 50, 50))),
            agricultural_wages=Fraction(100),
        )
        years[1955] = _pay(amount)
        return p, years, PAIR_QUERY, DISABILITY

    if case == "prior":
        p, years, _ = _record(
            y1955=_pay(amount) if amount else _placed((0,)),
            qcs_1940=tuple(q < extra for q in range(4)),
        )
        p = replace(
            p,
            disability_onset=QUERY,
            current_disability_period_established=None,
            current_disability_period_provenance=UNKNOWN,
        )
        years.update(dict.fromkeys(range(1957, 1969), _placed(())))
        years[1956] = _placed((0,))
        if opened:
            years[1949] = UNKNOWN_YEAR
        return p, years, QUERY, i.InsuredTest.FULLY

    if case == "middle":
        p, _ = _ordinary_pair(_placed(()), ())
        p = replace(
            p,
            birth_date=date(1941, 2, 2),
            prior_disability_periods=(
                i.DisabilityPeriod(date(1964, 1, 1), date(1964, 9, 30), True),
                i.DisabilityPeriod(date(1974, 7, 1), date(1975, 6, 30)),
            ),
            disability_onset=date(1984, 7, 15),
        )
        month = date(1985, 3, 1)
        years = history(p, month, dict.fromkeys(range(1965, 1969), 4))
        years[1961] = _placed((1, 2))
        years[1962] = _pay(amount) if amount else _placed((0,))
        years[1963] = _placed((1, 2, 3))
        years[1964] = _placed((0,))
        years[1969] = _placed(range(extra))
        if opened:
            years[1970] = UNKNOWN_YEAR
        return p, years, month, DISABILITY

    p, years = _ordinary_pair(_pay(amount) if amount else _placed((0, 3)), ())
    if case == "conflict":
        p = replace(
            p,
            current_disability_period_established=None,
            current_disability_period_provenance=UNKNOWN,
        )
        for y in range(1975, 1978):
            years[y] = _placed(range(extra))
        for y in (1978, 1979):
            years[y] = i.CoverageYear(OBSERVED, qc_count=extra)
    for y in range(1978, 1978 + opened):
        years[y] = UNKNOWN_YEAR
    if case == "plain":
        p = replace(
            p,
            prior_disability_periods=(),
            current_disability_period_established=False,
        )
        return p, years, PAIR_QUERY, i.InsuredTest.FULLY
    return p, years, PAIR_QUERY, DISABILITY


def _options(y):
    if y >= 1978:
        return [i.CoverageYear(OBSERVED, qc_count=n) for n in range(5)]
    flags = [_placed(q) for n in range(5) for q in combinations(range(4), n)]
    # No generated record has an I9 raw-earnings flag.
    return flags + ([_pay(n) for n in range(5)] if y >= 1955 else [])


def _placements(years):
    # Keep the deferred 1954 declaration intact on every comparison. A year
    # moves only on agricultural pay alone: this helper places no other
    # wages, self-employment or declared QCs beside it.
    movable = {
        y: tuple(
            _placed(q)
            for q in combinations(
                range(4), min(4, row.agricultural_wages // 100)
            )
        )
        for y, row in years.items()
        if 1955 <= y < 1978 and row.agricultural_wages is not None
    }
    assert all(
        years[y]
        == i.CoverageYear(
            OBSERVED, agricultural_wages=years[y].agricultural_wages
        )
        for y in movable
    )
    for choice in product(*movable.values()):
        yield {**years, **dict(zip(movable, choice, strict=True))}


def _outcome(p, years, month, kind):
    try:
        row = i.evaluate_insured_status(
            "agreement",
            WEIGHT,
            lambda: i.insured_status(p, years, month, test=kind),
        )
    except i.InvalidFamilyInput as error:
        message = str(error)
        assert (
            "no possible insured disabled quarter" in message
            or "Quarterly QCs declared after coverage ends" in message
        )
        return ("error",)
    tally = count_family_outcomes((row,))
    assert row.weight == tally.weight == WEIGHT
    if row.unsupported:
        assert isinstance(row.unsupported.reason, i.InsuredUnsupportedReason)
        assert tally.unsupported_weight == WEIGHT
        return ("refusal", row.unsupported.reason, row.unsupported.detail)
    decisions = (row.result.fully, row.result.currently, row.result.disability)
    return ("status", *(d.insured for d in decisions if d is not None))


NO_ONE_PLACEMENT = (
    "refusal",
    i.InsuredUnsupportedReason.UNKNOWN_EARNINGS,
    "Unknown earnings decide which quarters hold farm QCs",
)


def _whole(p, years, month, kind, answers, completions):
    """The one placement whose own result a status on farm pay reports.

    It gives the same answers on every completion. No other one that does
    insures a disability earlier, and on a tie the farm QCs sit in the last
    quarters (RS 00301.320 A, .325 A). None may serve every completion.
    """
    farm = [
        y
        for y, row in sorted(years.items())
        if 1955 <= y < 1978 and row.agricultural_wages is not None
    ]
    kept = []
    for rows in _placements(years):
        if all(
            _outcome(p, {**rows, **fill}, month, kind) == answers
            for fill in ({}, *completions)
        ):
            placed = i.insured_status(p, rows, month, test=kind)
            decision = placed.disability
            start = decision and decision.qualifying_quarter
            last = [
                [-q for q in (3, 2, 1, 0) if rows[y].qc_quarters[q]]
                for y in farm
            ]
            kept.append((start or date.max, last, placed))
    return min(kept, key=lambda row: row[:2])[2] if kept else None


def _declared(p, years, month, kind):
    """The two witnesses on the declaration, before any outer search."""
    try:
        result = i._one_record(years, p, month, kind, None, ())
    except i.InvalidFamilyInput:
        return ("error",)
    except i.InsuredConfigurationUnsupported as error:
        return ("refusal", error.reason, error.detail)
    return (
        "status",
        *(
            d.insured
            for d in (result.fully, result.currently, result.disability)
            if d is not None
        ),
    )


REASON = i.InsuredUnsupportedReason
NO_COMMON = (
    "refusal",
    REASON.ASSIGNMENT_COMPLEXITY,
    "No one annual placement begins every listed prior",
)
UNBEGUN = (
    "refusal",
    REASON.ASSIGNMENT_COMPLEXITY,
    "No annual placement supports a listed prior's first insured quarter",
)
SPLIT = (
    "refusal",
    REASON.ASSIGNMENT_COMPLEXITY,
    "Annual placements do not establish one outcome",
)
ERROR = ("error",)
DISPUTES = (REASON.SUBSEQUENT_LONG_PERIOD, REASON.DISABILITY_BEFORE_1956)


def _dispute(outcomes):
    for reason in DISPUTES:
        for out in outcomes:
            if out[:2] == ("refusal", reason):
                return out
    return None


def _placement_rule(root, fixed):
    """Compare actual witnesses pairwise, including refusal details."""
    dispute = _dispute(fixed)
    if root[0] == "refusal":
        return dispute if root == NO_COMMON and dispute else root
    unresolved = [
        out
        for out in fixed
        if out[0] == "refusal" and out not in (UNBEGUN, NO_COMMON)
    ]
    statuses = {out[1:] for out in fixed if out[0] == "status"}
    for candidate in statuses:
        if unresolved and not all(candidate):
            continue
        if all(
            all(a >= b for a, b in zip(candidate, other, strict=True))
            for other in statuses
        ):
            return root if root == ("status", *candidate) else SPLIT
    if unresolved:
        caps = [
            out for out in unresolved if "more than 4096" in out[2].lower()
        ]
        return dispute or (caps or unresolved)[0]
    if statuses:
        return SPLIT
    if ERROR in fixed:
        return root if root == ERROR else SPLIT
    return NO_COMMON


def _completion_rule(root, completed):
    """Agreement across earnings is by signature, including refusal reason."""
    dispute = _dispute(completed) if ERROR not in completed else None
    if root[0] == "refusal":
        return dispute if root == NO_COMMON and dispute else root
    if dispute:
        return dispute
    if all(out == root for out in completed):
        return root
    if (
        all(out[0] == "refusal" for out in completed)
        and len({out[1] for out in completed}) == 1
    ):
        return completed[0]
    return (
        "refusal",
        REASON.UNKNOWN_EARNINGS,
        "No common outcome across earnings completions",
    )


def _enumerate(p, years, month, kind):
    """Build expectations from fixed public calls and raw declarations."""
    opened = sorted(y for y, r in years.items() if r.provenance is UNKNOWN)
    completed = []
    tried = 0
    for fill in product(*map(_options, opened)):
        rows = {**years, **dict(zip(opened, fill, strict=True))}
        fixed = [
            _outcome(p, record, month, kind) for record in _placements(rows)
        ]
        tried += len(fixed)
        if any(
            1955 <= y < 1978 and r.agricultural_wages is not None
            for y, r in rows.items()
        ):
            declared = _declared(p, rows, month, kind)
            outcome = _placement_rule(declared, fixed)
            assert _outcome(p, rows, month, kind) == outcome, (fill, fixed)
        else:
            (outcome,) = fixed
        completed.append(outcome)
    assert 1 <= tried <= 4096
    root = _declared(p, years, month, kind)
    expected = _completion_rule(root, completed) if opened else completed[0]
    if expected[0] == "status":
        fills = product(*map(_options, opened))
        completions = [dict(zip(opened, f, strict=True)) for f in fills]
        whole = _whole(p, years, month, kind, expected, completions)
        if whole is None:
            expected = NO_ONE_PLACEMENT
        elif any(r.agricultural_wages is not None for r in years.values()):
            assert i.insured_status(p, years, month, test=kind) == whole
    assert _outcome(p, years, month, kind) == expected
    return root, expected, set(completed)


@settings(max_examples=16, deadline=None, derandomize=True)
@example(case="prior", opened=1, amount=0, extra=4)
@example(case="later", opened=1, amount=0, extra=0)
@example(case="special", opened=1, amount=0, extra=0)
@example(case="deferred", opened=0, amount=1, extra=0)
@example(case="plain", opened=2, amount=1, extra=0)
@example(case="conflict", opened=0, amount=0, extra=4)
@example(case="middle", opened=1, amount=1, extra=2)
@example(case="conflict", opened=0, amount=1, extra=4)
@example(case="error", opened=2, amount=2, extra=0)
@example(case="error", opened=2, amount=0, extra=0)
@example(case="ordinary", opened=2, amount=0, extra=4)
@given(
    case=st.sampled_from(("prior", "middle", "conflict", "error", "ordinary")),
    opened=st.integers(0, 2),
    amount=st.integers(0, 3),
    extra=st.integers(0, 4),
)
def test_status_and_input_error_hold_on_every_completion(
    case, opened, amount, extra
):
    p, years, month, kind = _record_for(case, opened, amount, extra)
    _, root, seen = _enumerate(p, years, month, kind)
    if (case, opened, amount, extra) == ("prior", 1, 0, 4):
        # Q1 and Q2 of 1949 leave 19 at the start, then 20 in 1956.
        pair = _outcome(p, {**years, 1949: _placed((0, 1))}, month, kind)
        assert pair[:2] == ("refusal", REASON.DISABILITY_BEFORE_1956)
        assert root[:2] == pair[:2]
    if (case, opened, amount, extra) == ("conflict", 0, 0, 4):
        assert root == ("status", True)
    if root[0] != "refusal":
        assert seen == {root}
    # Prevent a blanket refusal from satisfying either side of the test.
    if case == "ordinary" and len(seen) == 1:
        assert root[0] == "status"
    if case == "error" and not amount:
        assert root == ERROR


def _ordinary_record(region, data):
    draw = data.draw
    kind = draw(
        st.sampled_from(
            (i.InsuredTest.FULLY, i.InsuredTest.CURRENTLY)
            if region == "pre1951"
            else tuple(i.InsuredTest)
        )
    )
    recent = kind in (DISABILITY, i.InsuredTest.ALL)
    known = recent or draw(st.booleans())
    established_known = recent or draw(st.booleans())
    birth = 1935 if region == "pre1951" else draw(st.integers(1938, 1950))
    query = (
        draw(st.integers(1981, 1986))
        if region == "counts"
        else draw(st.integers(1968, 1980))
    )
    month = date(query, 12, 1)
    p = i.Person(
        date(birth, 2, 2),
        sex=i.Sex.FEMALE,
        # The onset's recent window can end up to 15 quarters before the
        # query's, so the two can need one farm QC in different quarters.
        disability_onset=date(
            query - draw(st.integers(0, 3)),
            draw(st.sampled_from((2, 8, 11))),
            1,
        ),
        prior_disability_periods_provenance=OBSERVED if known else UNKNOWN,
        current_disability_period_established=(
            False if established_known else None
        ),
        current_disability_period_provenance=(
            OBSERVED if established_known else UNKNOWN
        ),
        sspa211_applies=False,
        sspa211_provenance=OBSERVED,
    )
    # Put ordinary credits near the recent-work and lifetime thresholds.
    recent_counts = draw(st.lists(st.integers(0, 4), min_size=10, max_size=10))
    years = history(
        p,
        month,
        dict(zip(range(query - 9, query + 1), recent_counts, strict=True)),
    )
    if region == "early":
        n = draw(st.integers(1, 3))
        # A full year has 16 flag sets plus, from 1955, 16 agricultural
        # placements. Three years fit only with the earlier flag sets.
        last = 1954 if n == 3 else min(1977, query)
        opened = draw(
            st.lists(
                st.integers(1951, last), min_size=n, max_size=n, unique=True
            )
        )
        years.update(dict.fromkeys(opened, UNKNOWN_YEAR))
    elif region == "farm":
        n = draw(st.integers(1, 7))
        farm = draw(
            st.lists(
                st.integers(1955, min(query, 1977)),
                min_size=n,
                max_size=n,
                unique=True,
            )
        )
        for index, y in enumerate(farm):
            # At most four years with six choices each. Exercise both
            # sides of the $400 ceiling in the remaining years.
            cash = draw(
                st.integers(0, 550)
                if index < 4
                else st.sampled_from((0, 99, 400, 550))
            )
            years[y] = i.CoverageYear(
                OBSERVED, agricultural_wages=Fraction(cash)
            )
    elif region == "pre1951":
        years[1949] = draw(
            st.sampled_from(
                (
                    i.CoverageYear(OBSERVED, self_employment=Fraction(400)),
                    i.CoverageYear(
                        OBSERVED, quarterly_wages=(Fraction(150),) * 4
                    ),
                    UNKNOWN_YEAR,
                )
            )
        )
        years[query - 1] = UNKNOWN_YEAR
    else:
        for y in range(query - draw(st.integers(1, 3)), query):
            years[y] = UNKNOWN_YEAR
    return p, years, month, kind


@pytest.mark.parametrize("region", ["early", "farm", "pre1951", "counts"])
@settings(max_examples=16, deadline=None)
@given(data=st.data())
def test_ordinary_bounds_match_fixed_declarations(region, data):
    p, years, month, kind = _ordinary_record(region, data)
    root, expected, completed = _enumerate(p, years, month, kind)
    assert root == expected
    if root[:2] == ("refusal", REASON.UNKNOWN_EARNINGS):
        assert len(completed) > 1 or all(
            out[0] == "refusal" for out in completed
        )


# Each record leaves one year's earnings open: birth, onset, query, fixed
# credits by year, the open year and the test. None is large enough for the
# search limit.
OPEN_PERIODS = {
    "prior periods": (
        date(1963, 8, 2),
        date(1979, 7, 15),
        date(1984, 7, 1),
        {1981: 2, 1982: 4, 1983: 2},
        1979,
        i.InsuredTest.ALL,
    ),
    "current period, met": (
        date(1958, 1, 1),
        date(1979, 3, 1),
        date(1990, 12, 1),
        {1980: 4, 1982: 4},
        1984,
        DISABILITY,
    ),
    "current period, not met": (
        date(1961, 1, 2),
        date(1987, 12, 15),
        date(1987, 12, 1),
        {1983: 1, 1985: 1},
        1984,
        DISABILITY,
    ),
}


def _open_period(name):
    """A record with one open year and one unknown disability period."""
    birth, onset, query, counts, opened, kind = OPEN_PERIODS[name]
    priors = name == "prior periods"
    p = i.Person(
        birth,
        disability_onset=onset,
        prior_disability_periods_provenance=UNKNOWN if priors else OBSERVED,
        current_disability_period_established=False if priors else None,
        current_disability_period_provenance=OBSERVED if priors else UNKNOWN,
        sspa211_applies=False,
        sspa211_provenance=OBSERVED,
    )
    years = history(p, query, counts)
    years[opened] = UNKNOWN_YEAR
    return p, years, query, kind


@pytest.mark.parametrize("name", OPEN_PERIODS)
def test_an_unknown_period_needs_every_completion(name):
    declared, expected, completed = _enumerate(*_open_period(name))
    # Lower and upper credits agree on a status, but the completions don't.
    assert declared[0] == "status"
    assert len(completed) > 1
    assert expected == (
        "refusal",
        REASON.UNKNOWN_EARNINGS,
        "No common outcome across earnings completions",
    )


def _answers(*insured):
    """A result's three answers, all that the combining rule reads."""
    return SimpleNamespace(
        **{
            name: SimpleNamespace(insured=value)
            for name, value in zip(
                ("fully", "currently", "disability"), insured, strict=True
            )
        }
    )


def _refused(reason, detail):
    try:
        i._refuse(reason, detail)
    except i.InsuredConfigurationUnsupported as error:
        return error


NONE = _answers(False, False, False)
SOME = _answers(True, False, False)
OTHER = _answers(False, True, False)
EVERY = _answers(True, True, True)
INPUT_ERROR = i.InvalidFamilyInput("invented")
LONG = _refused(REASON.SUBSEQUENT_LONG_PERIOD, "invented")
EARLY = _refused(REASON.DISABILITY_BEFORE_1956, "invented")
CAP = _refused(REASON.ASSIGNMENT_COMPLEXITY, "More than 4096 invented")
OPEN = _refused(REASON.UNKNOWN_EARNINGS, "invented")
UNBEGUN_PLACEMENT = _refused(*UNBEGUN[1:])
NO_COMMON_PLACEMENT = _refused(*NO_COMMON[1:])


@pytest.mark.parametrize(
    ("root", "placed", "expected"),
    [
        # One placement attains the declaration's answers and none beats it.
        (SOME, (NONE, SOME), SOME),
        (SOME, (INPUT_ERROR, SOME), SOME),
        (SOME, (UNBEGUN_PLACEMENT, NO_COMMON_PLACEMENT, SOME), SOME),
        # A placement beats the declaration, or no one placement is best.
        (NONE, (NONE, SOME), SPLIT),
        (EVERY, (SOME, OTHER), SPLIT),
        (INPUT_ERROR, (INPUT_ERROR, SOME), SPLIT),
        # A refused placement could beat any answers but three yeses.
        (SOME, (OPEN, SOME), OPEN),
        (SOME, (CAP, SOME), CAP),
        (SOME, (EARLY, SOME), EARLY),
        (EVERY, (OPEN, CAP, EARLY, LONG, EVERY), EVERY),
        # The refusal reported: a disputed reading, the cap, then others.
        (SOME, (OPEN, CAP, EARLY, LONG), LONG),
        (SOME, (OPEN, CAP, EARLY), EARLY),
        (SOME, (OPEN, CAP), CAP),
        # Only the declaration's own input error is one.
        (INPUT_ERROR, (INPUT_ERROR, UNBEGUN_PLACEMENT), INPUT_ERROR),
        (SOME, (INPUT_ERROR,), SPLIT),
        # No placement begins every listed prior.
        (SOME, (UNBEGUN_PLACEMENT, NO_COMMON_PLACEMENT), NO_COMMON),
        # The declaration's refusal stands, except that a disputed start
        # overrides a definite failure to begin every prior.
        (OPEN, (LONG, EVERY), OPEN),
        (NO_COMMON_PLACEMENT, (EARLY, LONG), LONG),
        (NO_COMMON_PLACEMENT, (OPEN, EVERY), NO_COMMON_PLACEMENT),
    ],
)
def test_how_placements_settle_a_declaration(root, placed, expected):
    out = i._placement_outcome(root, iter(placed))
    if isinstance(expected, tuple):
        assert isinstance(out, i.InsuredConfigurationUnsupported)
        assert ("refusal", out.reason, out.detail) == expected
    else:
        assert out is expected


def test_a_disputed_reading_is_reported_before_other_refusals():
    long, early, cap, unknown = (
        (out.reason, out.detail) for out in (LONG, EARLY, CAP, OPEN)
    )
    assert i._first_dispute([unknown, early, long]) == long
    assert i._first_dispute([cap, unknown, early]) == early
    assert i._first_dispute([unknown, cap]) == unknown


def _placement_class(out):
    if out in (NO_COMMON, UNBEGUN):
        return "U"
    if out == ERROR:
        return "E"
    if out[0] == "refusal" and out[1] in DISPUTES:
        return "D"
    return out


def _check_annual(p, years, month, kind, classes, expected):
    fixed = [_outcome(p, rows, month, kind) for rows in _placements(years)]
    actual = Counter(map(_placement_class, fixed))
    assert actual == classes
    root = _declared(p, years, month, kind)
    answer = _placement_rule(root, fixed)
    assert answer[: len(expected)] == expected
    assert _outcome(p, years, month, kind) == answer
    if answer[0] == "status":
        whole = _whole(p, years, month, kind, answer, [])
        assert i.insured_status(p, years, month, test=kind) == whole


@pytest.mark.parametrize("ordinary", [True, False])
def test_a_late_farm_qc_wins_when_every_placement_begins_the_prior(ordinary):
    p, years, _ = _record(y1955=_pay(1), qcs_1940=(not ordinary,) * 4)
    if ordinary:
        years[1949] = _placed(range(4))
    best = ("status", True, False, True)
    _check_annual(
        p,
        years,
        QUERY,
        i.InsuredTest.ALL,
        {("status", True, False, False): 3, best: 1},
        best,
    )


def test_two_farm_qcs_can_begin_the_prior_and_insure_the_worker():
    p, years, _ = _record(y1955=_pay(2), qcs_1940=(True,) * 4)
    _check_annual(
        p,
        years,
        QUERY,
        DISABILITY,
        {("status", False): 3, ("status", True): 3},
        ("status", True),
    )


def test_an_insured_first_quarter_beats_a_disputed_fourth_quarter():
    p, years, _ = _record(y1955=_pay(1))
    p = replace(
        p,
        current_disability_period_established=None,
        current_disability_period_provenance=UNKNOWN,
    )
    years[1949] = _placed((0, 1, 2))
    years[1960] = _placed((3,))
    _check_annual(
        p,
        years,
        QUERY,
        DISABILITY,
        {("status", True): 1, "U": 2, "D": 1},
        ("status", True),
    )


def test_only_the_first_and_last_quarters_begin_both_priors():
    p, years, _ = _two_priors(_pay(2))
    assert (
        _outcome(
            p, {**years, 1955: _placed((0, 3))}, TWO_PRIOR_QUERY, DISABILITY
        )
        == ERROR
    )
    _check_annual(
        p, years, TWO_PRIOR_QUERY, DISABILITY, {"E": 1, "U": 5}, ERROR
    )


def test_a_disputed_exclusion_prevents_the_annual_error():
    p, years, _ = _agricultural_pair()
    _check_annual(
        p,
        years,
        TWO_PRIOR_QUERY,
        DISABILITY,
        {"E": 3, "D": 3, "U": 10},
        ("refusal", REASON.DISABILITY_BEFORE_1956),
    )


def test_a_disputed_start_is_not_an_unbegun_prior():
    """A farm QC in the first quarter of 1977 leaves the 1990 prior to the
    disputed reading of the subsequent-special cap, so that placement is no
    proof that the record omits a fact.
    """
    p = i.Person(
        date(1957, 2, 10),
        sex=i.Sex.FEMALE,
        disability_onset=date(2005, 1, 15),
        prior_disability_periods=(
            i.DisabilityPeriod(date(1980, 1, 1), date(1980, 3, 31), True),
            i.DisabilityPeriod(date(1990, 1, 1), date(1990, 3, 31)),
        ),
        prior_disability_periods_provenance=OBSERVED,
        current_disability_period_established=True,
        current_disability_period_provenance=OBSERVED,
        sspa211_applies=False,
        sspa211_provenance=OBSERVED,
    )
    month = date(2006, 1, 1)
    counts = {1978: 1, 1979: 4, 1980: 1, **dict.fromkeys(range(1981, 1985), 4)}
    years = history(p, month, {**counts, 1985: 3})
    years[1977] = _pay(1)
    _check_annual(
        p,
        years,
        month,
        DISABILITY,
        {"E": 3, "D": 1},
        ("refusal", REASON.SUBSEQUENT_LONG_PERIOD),
    )


def test_a_placement_can_begin_the_prior_but_contradict_establishment():
    p, years, _ = _record(y1955=_pay(1), qcs_1940=(False,) * 4)
    years[1949] = _placed(range(4))
    # Ordinary coverage begins the prior on every placement. Only Q4
    # supplies 20 of 40 at the established period's July 1965 onset.
    p = replace(
        p,
        current_disability_period_established=True,
        current_disability_period_end=date(1966, 6, 30),
        current_disability_period_end_provenance=OBSERVED,
    )
    _check_annual(
        p,
        years,
        QUERY,
        DISABILITY,
        {"E": 3, ("status", True): 1},
        ("status", True),
    )


@pytest.mark.parametrize("year", [1970, 1974])
def test_direct_flags_after_the_query_are_errors_not_disputes(year):
    # Two invented records. Include even the direct declarations that the
    # annual assignment would exclude as not yet begun.
    if year == 1970:
        birth, onset, query = (
            date(1943, 1, 2),
            date(1970, 8, 15),
            date(1970, 9, 1),
        )
        farm = {1960: 2, 1970: 1}
        flags = {
            1959: "1234",
            1961: "14",
            1962: "2",
            1963: "124",
            1964: "34",
            1966: "24",
            1967: "23",
            1968: "123",
            1969: "1234",
        }
        valid, invalid = 18, 6
    else:
        birth, onset, query = (
            date(1947, 3, 2),
            date(1974, 5, 15),
            date(1974, 6, 1),
        )
        farm = {1964: 2, 1974: 2}
        flags = {
            1963: "1234",
            1965: "13",
            1966: "13",
            1967: "24",
            1968: "14",
            1969: "14",
            1970: "3",
            1971: "234",
            1972: "13",
            1973: "23",
        }
        valid, invalid = 6, 30
    p = i.Person(
        birth,
        sex=i.Sex.FEMALE,
        disability_onset=onset,
        prior_disability_periods_provenance=OBSERVED,
        current_disability_period_established=False,
        current_disability_period_provenance=OBSERVED,
        sspa211_applies=False,
        sspa211_provenance=OBSERVED,
    )
    years = history(p, query)
    for y, qs in flags.items():
        years[y] = _placed({int(q) - 1 for q in qs})
    years.update({y: _pay(n) for y, n in farm.items()})
    _check_annual(
        p,
        years,
        query,
        DISABILITY,
        {("status", True): valid, "E": invalid},
        ("status", True),
    )


def _split_window(pay):
    """A farm year that the 13-quarter window divides, for onset in it.

    Onset is August 1967 and the query is December 1970, so the 40-quarter
    window that ends at onset holds 1967Q1 to Q3 and the 13-quarter window
    starts in Q4. Fixed QCs leave each test one short.
    """
    query = date(1970, 12, 1)
    p = i.Person(
        date(1925, 2, 2),
        sex=i.Sex.FEMALE,
        disability_onset=date(1967, 8, 15),
        prior_disability_periods_provenance=OBSERVED,
        current_disability_period_established=False,
        current_disability_period_provenance=OBSERVED,
        sspa211_applies=False,
        sspa211_provenance=OBSERVED,
    )
    years = history(p, query)
    years.update({y: _placed(range(4)) for y in range(1951, 1957)})
    years[1957] = _placed((3,))
    years.update({y: _placed(range(4)) for y in range(1958, 1962)})
    years[1962] = _placed((0, 1))
    years[1967] = _pay(pay)
    years[1969] = _placed((3,))
    years[1970] = _placed(range(4))
    return p, years, query


def test_one_farm_qc_cannot_meet_both_recent_windows():
    p, years, query = _split_window(1)
    _check_annual(
        p,
        years,
        query,
        i.InsuredTest.ALL,
        {("status", True, False, True): 3, ("status", True, True, False): 1},
        SPLIT,
    )
    # Either test alone can have the QC where it needs it.
    for kind in (i.InsuredTest.CURRENTLY, DISABILITY):
        assert _outcome(p, years, query, kind) == ("status", True)


def test_two_farm_qcs_can_meet_both_recent_windows():
    p, years, query = _split_window(2)
    best = ("status", True, True, True)
    _check_annual(
        p,
        years,
        query,
        i.InsuredTest.ALL,
        {("status", True, False, True): 3, best: 3},
        best,
    )
    # Six more farm years take the record past 4096 placements. No edge of
    # the 13-quarter window falls in them, so the answer stays.
    years.update({y: _pay(3) for y in range(1955, 1957)})
    years.update({y: _pay(3) for y in range(1958, 1962)})
    years[1962] = _placed(range(4))
    years[1963] = _placed((0, 1))
    assert _outcome(p, years, query, i.InsuredTest.ALL) == best


def _split_window_end(pay):
    """A farm year that the end of the 13-quarter window divides.

    DIB entitlement in March 1970 ends that window in 1970Q1. The query is
    March 1980, so the 40-quarter window starts in 1970Q2. Fixed QCs leave
    each test one short.
    """
    query = date(1980, 3, 1)
    p = i.Person(
        date(1930, 2, 2),
        sex=i.Sex.FEMALE,
        dib_entitlement_month=date(1970, 3, 1),
        prior_disability_periods_provenance=OBSERVED,
        current_disability_period_established=False,
        current_disability_period_provenance=OBSERVED,
        sspa211_applies=False,
        sspa211_provenance=OBSERVED,
    )
    years = history(p, query)
    years.update({y: _placed(range(4)) for y in range(1955, 1958)})
    years[1968] = _placed(range(4))
    years[1969] = _placed((0,))
    years[1970] = _pay(pay)
    years.update({y: _placed(range(4)) for y in range(1971, 1975)})
    years[1975] = _placed((0, 1, 2))
    return p, years, query


def test_the_end_of_the_13_quarter_window_can_divide_a_farm_year():
    best = ("status", True, True, True)
    one = {("status", True, False, True): 3, ("status", True, True, False): 1}
    two = {("status", True, False, True): 3, best: 3}
    for pay, classes, expected in ((1, one, SPLIT), (2, two, best)):
        p, years, query = _split_window_end(pay)
        _check_annual(p, years, query, i.InsuredTest.ALL, classes, expected)


def _invented(birth, onset, qcs, **facts):
    """A woman with no listed prior and QCs in the named quarters."""
    p = i.Person(
        date(birth, 2, 2),
        sex=i.Sex.FEMALE,
        disability_onset=onset,
        **{
            "prior_disability_periods_provenance": OBSERVED,
            "current_disability_period_established": False,
            "current_disability_period_provenance": OBSERVED,
            "sspa211_applies": False,
            "sspa211_provenance": OBSERVED,
            **facts,
        },
    )
    quarters = {
        q
        for (y0, q0), (y1, q1) in qcs
        for q in range(4 * y0 + q0 - 1, 4 * y1 + q1)
    }
    flags = {
        y: _placed([q for q in range(4) if 4 * y + q in quarters])
        for y in range(1937, 1978)
    }
    return p, flags


def test_one_placement_gives_the_date_and_the_date_last_insured():
    """The QCs of 1958Q1-1962Q3 are one short of 20 at a 1967Q3 onset.

    With the farm QC by 1967Q3 she is insured from July 1967, and nothing
    before 1973 extends that past 1967. In Q4 it insures her from October, and
    with 1973Q1-1977Q3 she is still insured at the query. No one placement
    gives both the July start and the later date last insured.
    """
    month = date(1977, 9, 1)
    p, years = _invented(
        1925,
        date(1967, 8, 15),
        [((1958, 1), (1962, 3)), ((1973, 1), (1977, 3))],
    )
    years = {y: row for y, row in years.items() if y <= 1977}
    seen = []
    for row in (*(_placed((q,)) for q in range(4)), _pay(1)):
        out = i.insured_status(p, {**years, 1967: row}, month, test=DISABILITY)
        seen.append(
            (
                out.disability.qualifying_quarter,
                out.dli.lower,
                out.dli.right_censored,
                out.assigned_quarters[1967],
            )
        )
    july, october = date(1967, 7, 1), date(1967, 10, 1)
    first = 1967 * 4
    assert seen == [
        (july, date(1967, 12, 31), False, (first,)),
        (july, date(1967, 12, 31), False, (first + 1,)),
        (july, date(1967, 12, 31), False, (first + 2,)),
        (october, date(1977, 9, 30), True, (first + 3,)),
        # The third quarter is the last that gives the earlier start.
        (july, date(1967, 12, 31), False, (first + 2,)),
    ]


def test_two_farm_qcs_are_counted_in_one_placement():
    # Q4 meets the 13-quarter window, so only one of the two farm QCs can
    # fall by onset: 20 QCs, though Q2 and Q3 alone would give 21.
    p, years, query = _split_window(2)
    for change in ({}, {1950: _zero_wages()}):
        out = i.insured_status(p, {**years, **change}, query)
        assert out.currently.insured
        assert out.disability.qc_count_lower == 20
        assert out.disability.qualifying_quarter == date(1967, 7, 1)
        assert out.assigned_quarters[1967] == (1967 * 4 + 2, 1967 * 4 + 3)


def _zero_wages():
    # Quarterly wages before 1951 send DISABILITY and ALL to the search.
    return i.CoverageYear(OBSERVED, quarterly_wages=(Fraction(0),) * 4)


@pytest.mark.parametrize("searched", [False, True])
def test_a_convention_year_keeps_its_id_when_its_qcs_are_placed(searched):
    p, years, query = _split_window(2)
    years[1967] = i.CoverageYear(
        i.EarningsProvenance.CONVENTION_FILLED,
        convention_id="invented-rule",
        agricultural_wages=Fraction(200),
    )
    if searched:
        years[1950] = _zero_wages()
    out = i.insured_status(p, years, query, test=DISABILITY)
    assert out.disability.insured
    assert dict(out.convention_years) == {1967: "invented-rule"}


TWO_EVENTS = {
    "unknown priors": {"prior_disability_periods_provenance": UNKNOWN},
    "unknown current period": {
        "current_disability_period_established": None,
        "current_disability_period_provenance": UNKNOWN,
    },
    "section 211 settled by an old number": {
        "prior_disability_periods_provenance": UNKNOWN,
        "alien_worker": True,
        "ssn_assignment_date": date(1960, 7, 1),
        "sspa211_applies": None,
        "sspa211_provenance": UNKNOWN,
    },
}


@pytest.mark.parametrize("facts", TWO_EVENTS)
def test_a_credit_can_switch_the_event_currently_insured_rests_on(facts):
    """Currently insured status can rest on DIB in 1968 or RIB in 1971.

    With no 1970 QC it rests on DIB. One QC ties the two and switches the
    choice to RIB, whose window takes in the farm year 1971, and the farm QC's
    quarter then decides. The two bounds, no QC and four, both say insured.
    """
    p, years = _invented(
        1907,
        date(1965, 7, 15) if facts == "unknown current period" else None,
        [((1965, 2), (1966, 3)), ((1968, 2), (1968, 4))],
        dib_entitlement_month=date(1968, 1, 1),
        rib_entitlement_month=date(1971, 1, 1),
        **TWO_EVENTS[facts],
    )
    month = date(1971, 12, 1)
    years = {y: row for y, row in years.items() if y <= 1971}
    years[1969] = _placed((0,))
    years[1971] = _pay(1)
    # Listed here, not taken from the search: every way to fill 1970.
    fills = {
        **{q: _placed(q) for n in range(5) for q in combinations(range(4), n)},
        **{f"${100 * n}": _pay(n) for n in range(5)},
    }
    assert len(fills) == 21
    kind = i.InsuredTest.CURRENTLY
    refused = {
        name
        for name, row in fills.items()
        if _outcome(p, {**years, 1970: row}, month, kind) != ("status", True)
    }
    assert refused == {(0,), (1,), (2,), (3,), "$100"}
    assert _outcome(p, {**years, 1970: UNKNOWN_YEAR}, month, kind) == (
        "refusal",
        REASON.UNKNOWN_EARNINGS,
        "No common outcome across earnings completions",
    )


def _guarded(name):
    """Records that the lower and upper credits alone would misreport."""
    if name == "onset before 1956":
        p, years = _invented(
            1915,
            date(1955, 1, 15),
            [((1940, 1), (1940, 1)), ((1945, 2), (1945, 4))]
            + [((1951, 1), (1954, 4))],
        )
        month = date(1968, 3, 1)
        years = {y: row for y, row in years.items() if y <= 1968}
        return p, {**years, 1955: _pay(1)}, month, i.InsuredTest.ALL
    if name == "onset before 1956, insured in 1967":
        # From Q2 on, the farm QC is her 20th of 40 at 1967Q1. In Q1 it falls
        # out of that window, and only the disputed RS 00301.480 route is left.
        # She isn't currently insured in 1971, so that dispute stands.
        p, years = _invented(
            1915,
            date(1955, 1, 15),
            [((1940, 1), (1940, 4)), ((1951, 1), (1954, 4))]
            + [((1962, 3), (1967, 1))],
        )
        month = date(1971, 3, 1)
        years = {y: row for y, row in years.items() if y <= 1971}
        return p, {**years, 1957: _pay(1)}, month, i.InsuredTest.ALL
    if name == "quarterly wages before 1951":
        p, _ = _invented(1925, None, [])
        month = date(1980, 10, 1)
        years = history(p, month, dict.fromkeys(range(1964, 1968), 4))
        years[1968] = _placed((0, 1, 2))
        years[1949] = i.CoverageYear(
            OBSERVED, quarterly_wages=tuple(map(Fraction, (800, 0, 0, 0)))
        )
        return p, {**years, 1972: UNKNOWN_YEAR}, month, DISABILITY
    p, _ = _invented(
        1991, date(2021, 1, 15), [], current_disability_period_established=True
    )
    month = date(2023, 7, 1)
    years = history(p, month, {2012: 3, **dict.fromkeys(range(2014, 2018), 4)})
    return p, {**years, 2022: UNKNOWN_YEAR}, month, DISABILITY


GUARDED = {
    "onset before 1956": REASON.DISABILITY_BEFORE_1956,
    "onset before 1956, insured in 1967": REASON.DISABILITY_BEFORE_1956,
    "quarterly wages before 1951": REASON.UNKNOWN_EARNINGS,
    "established period": REASON.SUBSEQUENT_LONG_PERIOD,
}


@pytest.mark.parametrize("name", GUARDED)
def test_facts_that_the_two_bounds_miss_need_the_search(name):
    p, years, month, kind = _guarded(name)
    assert _declared(p, years, month, kind)[0] == "status"
    assert _outcome(p, years, month, kind)[:2] == ("refusal", GUARDED[name])


def test_the_fills_that_dispute_each_guarded_record():
    p, years, month, kind = _guarded("quarterly wages before 1951")
    got = [
        _outcome(p, {**years, 1972: _pay(n)}, month, kind) for n in range(5)
    ]
    # One or two QCs leave the 1949 wages to decide the date last insured.
    assert [out[1] for out in got] == [
        False,
        REASON.SIMPLIFIED_PRE1951,
        REASON.SIMPLIFIED_PRE1951,
        False,
        False,
    ]
    p, years, month, kind = _guarded("established period")
    got = [
        _outcome(
            p,
            {**years, 2022: i.CoverageYear(OBSERVED, qc_count=n)},
            month,
            kind,
        )
        for n in range(5)
    ]
    long = REASON.SUBSEQUENT_LONG_PERIOD
    assert [out[1] for out in got] == [True, long, long, long, True]


# 1970 is open here. Each case says when she is not currently insured, first
# with the farm QC in Q1, which insures a disability earliest, and then with
# it in Q2 to Q4.
SERVING = {
    "Q1 loses one completion": (lambda n: n == 1, lambda n: False, 4),
    "Q1 loses the open record": (lambda n: n is None, lambda n: False, 4),
    "Q1 serves them all": (lambda n: False, lambda n: n == 0, 1),
    "none serves them all": (lambda n: n == 1, lambda n: n == 0, None),
}


@pytest.mark.parametrize("case", SERVING)
def test_the_reported_placement_serves_every_completion(monkeypatch, case):
    """An invented table stands in for the decisions on each fixed record.

    No record in this module needs this refusal, or tells the open record
    from its completions, so the table does.
    """
    first_falls, later_falls, quarter = SERVING[case]

    def decided(rows, *options):
        opened, farm = rows[1970], rows[1967].qc_quarters
        n = None
        if opened.provenance is OBSERVED:
            n = sum(opened.qc_quarters or ())
            n += int((opened.agricultural_wages or 0) // 100)
        q = farm and farm.index(True)
        falls = farm and (later_falls if q else first_falls)(n)
        return SimpleNamespace(
            fully=SimpleNamespace(insured=True),
            currently=SimpleNamespace(insured=not falls),
            disability=SimpleNamespace(
                insured=True,
                qualifying_quarter=date(1967, 7 if q else 4, 1),
            ),
            quarter=farm and q + 1,
        )

    p, years = _invented(
        1925,
        date(1967, 2, 15),
        [],
        prior_disability_periods_provenance=UNKNOWN,
    )
    years = {y: row for y, row in years.items() if y <= 1972}
    years.update({1967: _pay(1), 1970: UNKNOWN_YEAR})
    monkeypatch.setattr(i, "_one_record", decided)
    if quarter:
        out = i.insured_status(p, years, date(1972, 6, 1))
        assert (out.currently.insured, out.quarter) == (True, quarter)
        return
    with pytest.raises(i.InsuredConfigurationUnsupported) as refused:
        i.insured_status(p, years, date(1972, 6, 1))
    assert refused.value.reason is REASON.UNKNOWN_EARNINGS
    assert refused.value.detail == (
        "Unknown earnings decide which quarters hold farm QCs"
    )


# Refusal wording, written out here rather than read from the module.
def test_refusal_wording():
    p, years = _invented(1930, date(1967, 4, 15), [((1969, 1), (1969, 4))])
    month = date(1970, 12, 1)
    years = {y: row for y, row in years.items() if y <= 1970}
    years.update({1967: _pay(1), 1970: UNKNOWN_YEAR})
    unknown = "refusal", REASON.UNKNOWN_EARNINGS
    assert _outcome(p, years, month, i.InsuredTest.CURRENTLY) == (
        *unknown,
        "currently differs across unknown years (1970,)",
    )
    # One of three later QCs in the 13-quarter window is not enough; two are.
    counts = [
        _outcome(p, {**years, 1970: _pay(n)}, month, i.InsuredTest.CURRENTLY)
        for n in range(5)
    ]
    assert counts[0] == ("status", False)
    assert counts[4] == ("status", True)
    p, years, query = _split_window(1)
    assert _outcome(p, years, query, i.InsuredTest.ALL) == (
        "refusal",
        REASON.ASSIGNMENT_COMPLEXITY,
        "Annual placements do not establish one outcome",
    )
