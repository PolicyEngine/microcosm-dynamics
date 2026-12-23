"""Farm pay for 1955-77 that could be a QC in more than one quarter.

Verification class: statutory conformance on invented declarations; no
population, behavioral or forecast claim.

Act 213(a)(2)(B)(iv) turns a year's covered farm pay into QCs and assigns
them to the last quarters that aren't otherwise QCs. The sentence after
(vii) moves them for some workers, only where that meets a requirement.
``insured_status`` answers only where every candidate placement gives one
result. These tests list the candidate quarters themselves and write each
placement as an ordinary record, with $50 of nonfarm wages in each quarter
that holds a QC. The ordinary records go through the same public function,
so they check the placements and not the law behind each answer.
"""

import random
from collections import Counter
from datetime import date
from fractions import Fraction
from itertools import combinations, product

import pytest

from populace_dynamics.track_b import insured_status as i

OBSERVED, UNKNOWN = i.EarningsProvenance.OBSERVED, i.EarningsProvenance.UNKNOWN
ALL, FULLY = i.InsuredTest.ALL, i.InsuredTest.FULLY
CURRENTLY, DISABILITY = i.InsuredTest.CURRENTLY, i.InsuredTest.DISABILITY
Reason = i.InsuredUnsupportedReason

DECISION_FACTS = (
    "insured",
    "qc_count_lower",
    "qc_count_upper",
    "required",
    "window",
    "rule",
    "upper_required",
    "upper_window",
    "upper_rule",
    "fully_required",
    "upper_fully_required",
    "fully_qc_count_lower",
    "fully_qc_count_upper",
    "qualifying_quarter",
    "upper_qualifying_quarter",
)
RESULT_FACTS = (
    "version",
    "month",
    "dli",
    "qcs_by_year",
    "unknown_years",
    "convention_years",
    "decided_despite_unknowns",
    "current_disability_period_start",
    "unknown_facts",
    "convention_facts",
)


def _wages(*quarters):
    return i.CoverageYear(
        OBSERVED,
        quarterly_wages=tuple(
            Fraction(50 if quarter in quarters else 0)
            for quarter in range(1, 5)
        ),
    )


def _farm(dollars, *quarters):
    """Farm pay, beside $50 of nonfarm wages in each of ``quarters``."""
    return i.CoverageYear(
        OBSERVED,
        quarterly_wages=_wages(*quarters).quarterly_wages,
        agricultural_wages=Fraction(dollars),
    )


def _person(birth, onset=None, *priors, **changes):
    facts = {
        "sex": i.Sex.FEMALE,
        "disability_onset": onset,
        "prior_disability_periods": tuple(
            i.DisabilityPeriod(start, end) for start, end in priors
        ),
        "prior_disability_periods_provenance": OBSERVED,
        "sspa211_applies": False,
        "sspa211_provenance": OBSERVED,
    }
    if onset is not None:
        facts.update(
            current_disability_period_established=False,
            current_disability_period_provenance=OBSERVED,
        )
    return i.Person(birth, **{**facts, **changes})


def _history(person, month, *spans, **years):
    """QCs in each span of (year, quarter) pairs, then the named years."""
    held = {
        quarter
        for (a, first), (b, last) in spans
        for quarter in range(4 * a + first - 1, 4 * b + last)
    }
    end = min(
        month.year, person.death_date.year if person.death_date else 9999
    )
    rows = {}
    for year in range(max(1937, person.birth_date.year), end + 1):
        quarters = [q for q in range(1, 5) if 4 * year + q - 1 in held]
        rows[year] = (
            i.CoverageYear(
                OBSERVED,
                qc_quarters=tuple(q in quarters for q in range(1, 5)),
            )
            if year < 1978
            else i.CoverageYear(OBSERVED, qc_count=len(quarters))
        )
    return {**rows, **{int(y[1:]): row for y, row in years.items()}}


def _placements(person, years, month):
    """Every ordinary record that puts the farm QCs in candidate quarters."""
    choices = {}
    for year, row in years.items():
        if row.agricultural_wages is None:
            continue
        paid = {
            q + 1 for q, wage in enumerate(row.quarterly_wages) if wage >= 50
        }
        last = min(
            (when.year, (when.month + 2) // 3)
            for when in (month, person.death_date or month)
        )
        free = [q for q in range(1, 5) if q not in paid and (year, q) <= last]
        number = min(int(row.agricultural_wages // 100), 4, len(free))
        choices[year] = [
            _wages(*paid, *chosen) for chosen in combinations(free, number)
        ]
    return [
        {**years, **dict(zip(choices, rows, strict=True))}
        for rows in product(*choices.values())
    ]


def _facts(person, years, month, test):
    """An answer without its quarters, a refusal, or an input error."""
    try:
        result = i.insured_status(person, years, month, test=test)
    except i.InsuredConfigurationUnsupported as error:
        return "refusal", error.reason, error.detail
    except i.InvalidFamilyInput as error:
        return "input error", str(error)
    return (
        "answer",
        *(
            decision
            and tuple(getattr(decision, name) for name in DECISION_FACTS)
            for decision in (result.fully, result.currently, result.disability)
        ),
        *(getattr(result, name) for name in RESULT_FACTS),
    )


def _refused(person, years, month, test=ALL):
    with pytest.raises(i.InsuredConfigurationUnsupported) as error:
        i.insured_status(person, years, month, test=test)
    return error.value


def _calls(monkeypatch, limit=None):
    """Count the placements worked out, and fail past ``limit``."""
    evaluate, seen = i._placed_status, []

    def counted(*args):
        seen.append(args)
        assert limit is None or len(seen) <= limit
        return evaluate(*args)

    monkeypatch.setattr(i, "_placed_status", counted)
    return seen


# Four records from #614's reviews that a choice of quarters got wrong.
def _unknown_year_undoes_a_status():
    person = _person(
        date(1907, 2, 2),
        dib_entitlement_month=date(1968, 1, 1),
        rib_entitlement_month=date(1971, 1, 1),
        prior_disability_periods_provenance=UNKNOWN,
    )
    month = date(1971, 12, 1)
    spans = ((1965, 2), (1966, 3)), ((1968, 2), (1968, 4))
    years = _history(
        person,
        month,
        *spans,
        y1969=_wages(1),
        y1970=i.CoverageYear(UNKNOWN),
        y1971=_farm(100),
    )
    return person, years, month, CURRENTLY, Reason.FARM_QC_UNKNOWN_YEAR


def _dates_from_two_placements():
    person = _person(date(1925, 2, 2), date(1967, 8, 15))
    month = date(1977, 9, 1)
    spans = ((1958, 1), (1962, 3)), ((1973, 1), (1977, 3))
    years = _history(person, month, *spans, y1967=_farm(100))
    return person, years, month, DISABILITY, Reason.FARM_QC_PLACEMENT


def _lost_quarter():
    person = _person(
        date(1925, 2, 2), None, (date(1965, 7, 1), date(1966, 9, 30))
    )
    month = date(1970, 1, 1)
    years = _history(person, month, ((1955, 1), (1964, 4)), y1965=_farm(100))
    return person, years, month, ALL, Reason.FARM_QC_PLACEMENT


def _date_beyond_its_range():
    person = _person(date(1925, 2, 2), date(1967, 8, 15))
    month = date(1977, 12, 1)
    spans = (
        ((1958, 2), (1962, 3)),
        ((1968, 1), (1968, 1)),
        ((1973, 1), (1977, 2)),
    )
    years = _history(
        person,
        month,
        *spans,
        y1967=_farm(100),
        y1963=i.CoverageYear(UNKNOWN),
    )
    return person, years, month, ALL, Reason.FARM_QC_UNKNOWN_YEAR


@pytest.mark.parametrize(
    "case",
    (
        _unknown_year_undoes_a_status,
        _dates_from_two_placements,
        _lost_quarter,
        _date_beyond_its_range,
    ),
)
def test_a_record_that_one_placement_answered_wrongly_refuses(case):
    person, years, month, test, reason = case()
    assert _refused(person, years, month, test).reason is reason


def _drawn(seed):
    """A record with one or two farm years, near the quarters tests read."""
    draw = random.Random(f"farm-placement-{seed}")
    month = date(draw.randint(1968, 1980), draw.choice((3, 6, 9, 12)), 1)
    onset = date(
        month.year - draw.choice((1, 2, 3, 5, 8)),
        draw.choice((2, 5, 8, 11)),
        15,
    )
    changes, priors = {}, ()
    kind = seed % 4
    if kind == 1:
        start = date(
            onset.year - draw.randint(2, 6), draw.choice((1, 4, 7)), 1
        )
        end = date(start.year + draw.randint(0, 1), 12, 31)
        priors = ((start, end),)
    elif kind == 2:
        changes["prior_disability_periods_provenance"] = UNKNOWN
    elif kind == 3:
        established = draw.choice((True, None))
        changes.update(
            current_disability_period_established=established,
            current_disability_period_provenance=(
                OBSERVED if established else UNKNOWN
            ),
        )
    if draw.random() < 0.1:
        changes["death_date"] = date(month.year, draw.choice((2, 5, 8)), 10)
    person = _person(
        date(draw.randint(1915, 1940), 2, 2), onset, *priors, **changes
    )
    last = month
    if person.death_date is not None and person.death_date < month:
        last = person.death_date
    spans = []
    for _ in range(draw.randint(1, 3)):
        first = draw.randint(4 * 1950, 4 * month.year)
        final = min(
            first + draw.choice((1, 5, 12, 20)),
            4 * last.year + (last.month - 1) // 3,
        )
        if first <= final:
            spans.append(
                ((first // 4, first % 4 + 1), (final // 4, final % 4 + 1))
            )
    years = _history(person, month, *spans)
    near = {onset.year, onset.year - 1, onset.year - 10, last.year}
    near |= {start.year for start, _ in priors}
    near = sorted(y for y in near if 1955 <= y <= 1977 and y in years)
    for year in draw.sample(near, min(len(near), draw.choice((1, 1, 2)))):
        final = 4 if year < last.year else (last.month + 2) // 3
        paid = draw.sample(range(1, final + 1), draw.choice((0, 0, 1)))
        years[year] = _farm(draw.randint(1, 4) * 100 + 99, *paid)
    return person, years, month, draw.choice((ALL, DISABILITY, CURRENTLY))


@pytest.mark.parametrize("block", range(6))
def test_a_record_answers_only_where_every_placement_agrees(block):
    """Neither the list nor the comparison uses the module's own."""
    seen = Counter()
    for seed in range(50 * block, 50 * block + 50):
        person, years, month, test = _drawn(seed)
        outcomes = [
            _facts(person, placed, month, test)
            for placed in _placements(person, years, month)
        ]
        actual = _facts(person, years, month, test)
        if all(outcome == outcomes[0] for outcome in outcomes):
            assert actual == outcomes[0], seed
        else:
            assert actual[:2] == ("refusal", Reason.FARM_QC_PLACEMENT), seed
            assert "different results" in actual[2]
        seen[outcomes[0][0], len(outcomes) > 1, actual[0]] += 1
    assert seen["answer", True, "answer"]
    assert seen["answer", True, "refusal"]
    assert seen["refusal", True, "refusal"]
    assert seen["answer", False, "answer"]


SETTLED = (((1950, 1), (1959, 4)), ((1964, 1), (1969, 4)))


@pytest.mark.parametrize(
    "row,quarters,changes,month",
    (
        # (iv): $400 or more gives a QC for each quarter of the year.
        (_farm(400), (1, 2, 3, 4), {}, date(1975, 3, 1)),
        # (iv): only a quarter that isn't otherwise a QC can take one.
        (_farm(100, 1, 3, 4), (1, 2, 3, 4), {}, date(1975, 3, 1)),
        (_farm(350, 1, 4), (1, 2, 3, 4), {}, date(1975, 3, 1)),
        (_farm(99, 2), (2,), {}, date(1975, 3, 1)),
        # (i) and 404.146(b): no quarter after the quarter of death.
        (
            _farm(200),
            (1, 2),
            {"death_date": date(1970, 5, 9)},
            date(1970, 6, 1),
        ),
        (
            _farm(300, 1),
            (1, 2),
            {"death_date": date(1970, 4, 1)},
            date(1970, 12, 1),
        ),
        # (v) and 404.146(a): no quarter that hasn't begun.
        (_farm(100), (1,), {}, date(1970, 3, 1)),
        (_farm(300), (1, 2, 3), {}, date(1970, 7, 1)),
    ),
)
def test_a_year_the_law_fixes_gives_the_ordinary_record(
    monkeypatch, row, quarters, changes, month
):
    person = _person(date(1930, 2, 2), **changes)
    years = _history(person, month, *SETTLED, y1970=row)
    ordinary = {**years, 1970: _wages(*quarters)}
    expected = _facts(person, ordinary, month, ALL)
    assert expected[0] == "answer"
    seen = _calls(monkeypatch, limit=1)
    assert _facts(person, years, month, ALL) == expected
    assert len(seen) == 1


@pytest.mark.parametrize(
    "end,agree", ((date(1962, 9, 30), True), (date(1961, 6, 30), False))
)
def test_a_prior_period_can_leave_the_choice_open_or_settle_it(end, agree):
    """All of 1961 lies inside the longer period; the shorter ends in Q2.

    404.146(d) bars a quarter inside a period but not its first or last one,
    and (d)(2) lets it be a QC where the period isn't used.
    """
    person = _person(date(1925, 2, 2), None, (date(1960, 5, 1), end))
    month = date(1970, 1, 1)
    years = _history(person, month, ((1950, 1), (1959, 4)), y1961=_farm(100))
    outcomes = [
        _facts(person, placed, month, FULLY)
        for placed in _placements(person, years, month)
    ]
    assert len(outcomes) == 4
    assert (outcomes.count(outcomes[0]) == 4) is agree
    actual = _facts(person, years, month, FULLY)
    if agree:
        assert actual == outcomes[0]
        assert actual[0] == "answer"
    else:
        assert actual[:2] == ("refusal", Reason.FARM_QC_PLACEMENT)


def test_an_answer_names_the_last_quarters_and_keeps_the_convention():
    person, month = _person(date(1925, 2, 2)), date(1975, 1, 1)
    years = _history(person, month, ((1950, 1), (1959, 4)))
    years[1962] = i.CoverageYear(
        i.EarningsProvenance.CONVENTION_FILLED,
        convention_id="invented",
        agricultural_wages=Fraction(250),
    )
    years[1964] = _farm(100, 4)
    result = i.insured_status(person, years, month, test=FULLY)
    assert result.assigned_quarters[1962] == (4 * 1962 + 2, 4 * 1962 + 3)
    assert result.assigned_quarters[1964] == (4 * 1964 + 2, 4 * 1964 + 3)
    assert result.convention_years == {1962: "invented"}
    assert result.fully.qc_count_lower == result.fully.qc_count_upper == 44


def _wide(**farm_years):
    person, month = _person(date(1925, 2, 2)), date(1975, 1, 1)
    years = _history(person, month, ((1950, 1), (1959, 4)), **farm_years)
    return person, years, month


def test_256_placements_are_worked_out(monkeypatch):
    person, years, month = _wide(
        y1960=_farm(100), y1961=_farm(300), y1962=_farm(100), y1963=_farm(300)
    )
    assert len(_placements(person, years, month)) == 256
    seen = _calls(monkeypatch, limit=256)
    result = i.insured_status(person, years, month, test=FULLY)
    assert result.fully.qc_count_lower == 48
    assert len(seen) == 256


def test_288_placements_refuse_before_any_is_worked_out(monkeypatch):
    person, years, month = _wide(
        y1960=_farm(200),
        y1961=_farm(200),
        y1962=_farm(100),
        y1963=_farm(100, 1, 2),
    )
    assert len(_placements(person, years, month)) == 288
    _calls(monkeypatch, limit=0)
    error = _refused(person, years, month, FULLY)
    assert error.reason is Reason.FARM_QC_LIMIT
    assert error.detail.startswith("288 placements")
    assert "not the law, stops at 256" in error.detail


@pytest.mark.parametrize("unknown", (1949, 1960, 1966, 1980))
@pytest.mark.parametrize("dollars", (100, 400))
def test_an_unknown_year_refuses_only_beside_qcs_that_can_move(
    monkeypatch, unknown, dollars
):
    person, month = _person(date(1925, 2, 2)), date(1985, 1, 1)
    years = _history(person, month, *SETTLED, y1962=_farm(dollars))
    years[unknown] = i.CoverageYear(UNKNOWN)
    if dollars == 400:
        ordinary = {**years, 1962: _wages(1, 2, 3, 4)}
        expected = _facts(person, ordinary, month, FULLY)
        assert expected[0] == "answer"
        assert _facts(person, years, month, FULLY) == expected
        return
    _calls(monkeypatch, limit=0)
    error = _refused(person, years, month, FULLY)
    assert error.reason is Reason.FARM_QC_UNKNOWN_YEAR


def test_a_farm_year_has_no_unknown_of_its_own():
    with pytest.raises(i.InvalidFamilyInput, match="cannot contain values"):
        i.CoverageYear(UNKNOWN, agricultural_wages=Fraction(100))
    with pytest.raises(i.InvalidFamilyInput, match="cannot contain values"):
        i.CoverageYear(UNKNOWN, quarterly_wages=(Fraction(50),) * 4)


@pytest.mark.parametrize("dollars", (100, 200))
@pytest.mark.parametrize("unknown", (True, False))
def test_input_checks_come_before_the_limit_and_the_unknown_year(
    dollars, unknown
):
    """At $200 the four farm years also pass the limit."""
    farm = {f"y{year}": _farm(dollars) for year in range(1960, 1964)}
    person, years, month = _wide(**farm)
    if unknown:
        years[1970] = i.CoverageYear(UNKNOWN)
    if unknown or dollars == 200:
        # The UNKNOWN year is named first where both apply.
        assert _refused(person, years, month, FULLY).reason is (
            Reason.FARM_QC_UNKNOWN_YEAR if unknown else Reason.FARM_QC_LIMIT
        )
    missing = {y: row for y, row in years.items() if y != 1965}
    with pytest.raises(i.InvalidFamilyInput, match=r"missing=\[1965\]"):
        i.insured_status(person, missing, month, test=FULLY)
    late = {**years, 1975: _wages(2)}
    with pytest.raises(i.InvalidFamilyInput, match="after coverage ends"):
        i.insured_status(person, late, month, test=FULLY)
    with pytest.raises(i.InvalidFamilyInput, match="Post1977"):
        i.insured_status(
            person,
            {
                **years,
                **{y: _wages() for y in (1975, 1976, 1977)},
                1978: _farm(100),
            },
            date(1978, 12, 1),
            test=FULLY,
        )


def test_placements_that_all_refuse_alike_keep_their_own_reason():
    person = _person(
        date(1925, 2, 2),
        alien_worker=True,
        ssn_assignment_date=date(2005, 7, 1),
        sspa211_applies=None,
        sspa211_provenance=UNKNOWN,
    )
    month = date(1975, 1, 1)
    years = _history(person, month, *SETTLED, y1962=_farm(200))
    placed = _placements(person, years, month)
    assert len(placed) == 6
    outcomes = {_facts(person, rows, month, FULLY) for rows in placed}
    assert len(outcomes) == 1
    assert _facts(person, years, month, FULLY) in outcomes
    assert _refused(person, years, month, FULLY).reason is (
        Reason.ALIEN_WORKER
    )


def test_placements_that_are_all_input_errors_stay_an_input_error():
    person = _person(
        date(1925, 2, 2),
        date(1970, 5, 15),
        current_disability_period_established=True,
    )
    month = date(1975, 1, 1)
    years = _history(person, month, y1962=_farm(200))
    with pytest.raises(i.InvalidFamilyInput, match="no possible insured"):
        i.insured_status(person, years, month)


@pytest.mark.parametrize(
    "farm_year,entitled,kinds",
    (
        # The 13 quarters run from 1967Q4: only that quarter gives a sixth QC.
        (1967, None, ["refusal", "refusal", "refusal", "answer"]),
        # They end in 1970Q1, when her DIB began.
        (1970, date(1970, 3, 1), ["answer", "refusal", "refusal", "refusal"]),
    ),
)
def test_a_refusal_beside_an_answer_gives_the_placement_reason(
    farm_year, entitled, kinds
):
    """Her unknown current period decides only where the QCs fall short."""
    person = _person(
        date(1925, 2, 2),
        date(1967, 2, 15),
        current_disability_period_established=None,
        current_disability_period_provenance=UNKNOWN,
        dib_entitlement_month=entitled,
    )
    month = date(1970, 12, 1)
    years = _history(person, month, ((1968, 1), (1969, 1)))
    years[farm_year] = _farm(100)
    outcomes = [
        _facts(person, placed, month, CURRENTLY)
        for placed in _placements(person, years, month)
    ]
    assert [outcome[0] for outcome in outcomes] == kinds
    error = _refused(person, years, month, CURRENTLY)
    assert error.reason is Reason.FARM_QC_PLACEMENT


@pytest.mark.parametrize(
    "refusals",
    (
        (
            (Reason.UNKNOWN_PERIODS, "the same words"),
            (Reason.UNKNOWN_CURRENT_PERIOD, "the same words"),
        ),
        ((Reason.UNKNOWN_PERIODS, "one"), (Reason.UNKNOWN_PERIODS, "two")),
    ),
)
def test_two_different_refusals_give_the_placement_reason(
    monkeypatch, refusals
):
    person, years, month = _wide(y1962=_farm(100))
    left = iter(refusals)
    monkeypatch.setattr(i, "_placed_status", lambda *_: i._refuse(*next(left)))
    error = _refused(person, years, month, FULLY)
    assert error.reason is Reason.FARM_QC_PLACEMENT


def test_the_search_ends_at_the_first_two_answers_that_differ(monkeypatch):
    """Quarters 4 and 3 of 1967 give answers with different dates."""
    person, years, month, test, reason = _dates_from_two_placements()
    outcomes = [
        _facts(person, placed, month, test)
        for placed in _placements(person, years, month)
    ]
    assert [outcome[0] for outcome in outcomes] == ["answer"] * 4
    assert outcomes[3] != outcomes[2]
    seen = _calls(monkeypatch)
    assert _refused(person, years, month, test).reason is reason
    assert len(seen) == 2


@pytest.mark.parametrize(
    "flag",
    ("RAILROAD_CREDITS", "FISCAL_TAXABLE_YEAR", "SHORT_TAXABLE_YEAR"),
)
def test_a_declared_flag_still_sees_farm_pay_as_earnings(flag):
    """Each flag can change QCs worked out from pay, so the row stays."""
    person = _person(
        date(1930, 2, 2),
        date(1970, 5, 15),
        current_disability_period_established=True,
        conditions=frozenset({i.CoverageCondition[flag]}),
    )
    month = date(1975, 1, 1)
    years = _history(person, month, y1968=_farm(100))
    for rows in (years, *_placements(person, years, month)):
        outcome = i.evaluate_insured_status(
            "row",
            Fraction(7, 2),
            lambda r=rows: i.insured_status(person, r, month),
        )
        assert outcome.unsupported.reason is Reason[flag]
        assert outcome.weight == Fraction(7, 2)


def _ended(person, years, month, test=ALL, end=None):
    """The answer where coverage ended in ``end``, or else in ``month``."""
    return i.insured_status(
        person, years, month, test=test, coverage_end_month=end or month
    )


@pytest.mark.parametrize("dollars", (100, 200))
def test_no_quarter_after_death_shows_a_farm_qc(dollars):
    """She dies in 1970Q3, so farm QCs of 1970 can sit in Q1 to Q3 only."""
    person = _person(date(1930, 2, 2), death_date=date(1970, 8, 7))
    month = date(1970, 12, 1)
    years = _history(
        person, month, ((1951, 1), (1962, 4)), y1970=_farm(dollars)
    )
    count, last = dollars // 100, 4 * 1970 + 2
    held = tuple(range(last - count + 1, last + 1))
    result = i.insured_status(person, years, month, test=FULLY)
    assert result.qcs_by_year[1970] == (count, count)
    assert result.assigned_quarters[1970] == held
    ended = _ended(person, years, month, FULLY, date(1970, 8, 1))
    assert ended.assigned_quarters[1970] == held


# QCs in 1951 to 1959 keep her fully insured throughout.
FULL = ((1951, 1), (1959, 4))


@pytest.mark.parametrize("month", (3, 6, 9, 12))
def test_the_exit_years_other_quarters_count_once_they_begin(month):
    """Sixteen QCs to 1976 and all four of 1977 make the 20.

    The 40 quarters that end in 1982Q4 begin in 1973Q1, with the first of
    the sixteen. 1960 has a QC that can move, and it changes nothing.
    """
    person, month = _person(date(1935, 2, 2)), date(1977, month, 1)
    spans = FULL, ((1973, 1), (1976, 4))
    years = _history(person, month, *spans, y1960=_farm(100), y1977=_farm(400))
    result = _ended(person, years, month)
    assert result.dli.lower == result.dli.upper == date(1982, 12, 31)
    begun = (month.month + 2) // 3
    assert result.qcs_by_year[1977] == (begun, begun)


@pytest.mark.parametrize(
    "dollars,first,month,last",
    (
        # 19 QCs from 1972Q2, and one in 1977. 40 quarters end in 1982Q1.
        (100, (1972, 2), 3, date(1982, 3, 31)),
        (100, (1972, 2), 6, date(1982, 3, 31)),
        # 18 QCs from 1972Q3, and two in 1977. 40 quarters end in 1982Q2.
        (200, (1972, 3), 6, date(1982, 6, 30)),
        (200, (1972, 3), 9, date(1982, 6, 30)),
        # In March only one of the two has a quarter that has begun.
        (200, (1972, 3), 3, date(1982, 6, 30)),
    ),
)
def test_a_qc_waits_in_a_begun_quarter_until_its_own_begins(
    dollars, first, month, last
):
    person, month = _person(date(1935, 2, 2)), date(1977, month, 1)
    years = _history(
        person, month, FULL, (first, (1976, 4)), y1977=_farm(dollars)
    )
    result = _ended(person, years, month)
    assert result.dli.lower == result.dli.upper == last
    begun = (month.month + 2) // 3
    count = min(dollars // 100, begun)
    assert result.qcs_by_year[1977] == (count, count)
    assert result.assigned_quarters[1977] == tuple(
        range(4 * 1977 + begun - count, 4 * 1977 + begun)
    )


@pytest.mark.parametrize(
    "month,end,last",
    (
        # Coverage goes on past the query, so the date stops at the query.
        (3, date(1977, 6, 1), date(1977, 3, 31)),
        (3, date(1978, 1, 1), date(1977, 3, 31)),
        # Coverage ended earlier in the year, or in the year before.
        (6, date(1977, 1, 1), date(1982, 3, 31)),
        (12, date(1977, 1, 1), date(1982, 3, 31)),
    ),
)
def test_coverage_that_ends_away_from_the_query(month, end, last):
    """19 QCs from 1972Q2 and one in 1977, as in the first case above."""
    person, month = _person(date(1935, 2, 2)), date(1977, month, 1)
    years = _history(
        person, month, FULL, ((1972, 2), (1976, 4)), y1977=_farm(100)
    )
    result = _ended(person, years, month, end=end)
    assert result.dli.lower == result.dli.upper == last
    assert result.dli.right_censored is (end > month)


def test_a_quarter_after_the_query_can_decide_the_date_last_insured():
    """A prior period runs from 1976Q4 to 1977Q3, and coverage ends in Q3.

    She has 18 QCs from 1972Q1 and two in 1977. If the period isn't used,
    any two quarters make 20, last in 1981Q4. If it is, 404.146(d) bars Q1
    and Q2. Then only Q3 and Q4 make 20, and the 40 quarters skip 1976Q4,
    Q1 and Q2, so they last until 1982Q3.
    """
    person = _person(
        date(1935, 2, 2), None, (date(1976, 11, 1), date(1977, 7, 15))
    )
    month = date(1977, 9, 1)
    spans = FULL, ((1972, 1), (1976, 2))
    begun = _history(person, month, *spans, y1977=_farm(200))
    for placed in _placements(person, begun, month):
        dates = _ended(person, placed, month, DISABILITY).dli
        assert dates.lower == dates.upper == date(1981, 12, 31)
    with pytest.raises(i.InsuredConfigurationUnsupported) as error:
        _ended(person, begun, month, DISABILITY)
    assert error.value.reason is Reason.FARM_QC_PLACEMENT
    # In December every quarter has begun, so Q3 and Q4 can be written out.
    december = date(1977, 12, 1)
    late = _history(person, december, *spans, y1977=_wages(3, 4))
    dates = _ended(person, late, december, DISABILITY).dli
    assert dates.lower == dates.upper == date(1982, 9, 30)


def test_the_quarters_after_the_query_matter_only_to_the_date():
    """An UNKNOWN year refuses where the exit year's QC can still move."""
    person, month = _person(date(1935, 2, 2)), date(1977, 3, 1)
    years = _history(person, month, FULL, y1977=_farm(100))
    years[1965] = i.CoverageYear(UNKNOWN)
    result = _ended(person, years, month, FULLY)
    assert result.qcs_by_year[1977] == (1, 1)
    with pytest.raises(i.InsuredConfigurationUnsupported) as error:
        _ended(person, years, month, DISABILITY)
    assert error.value.reason is Reason.FARM_QC_UNKNOWN_YEAR


def test_an_answer_shows_the_quarter_that_a_prior_period_leaves():
    """The period runs from 1965Q3 to 1966Q3, so it bars 1965Q4.

    Her current period is UNKNOWN, so the counts are 0 to 41 for every
    quarter of 1965. The quarters shown must still hold all 41 QCs.
    """
    person = _person(
        date(1925, 2, 2),
        date(1969, 2, 15),
        (date(1965, 7, 1), date(1966, 9, 30)),
        current_disability_period_established=None,
        current_disability_period_provenance=UNKNOWN,
    )
    month = date(1970, 1, 1)
    years = _history(person, month, ((1955, 1), (1964, 4)), y1965=_farm(100))
    result = i.insured_status(person, years, month, test=FULLY)
    assert result.assigned_quarters[1965] == (4 * 1965 + 2,)
    assert len(result.fully.assigned_quarters) == 41
    assert result.fully.qc_count_upper == 41


@pytest.mark.parametrize("year", (1955, 1977))
def test_the_first_and_last_farm_years_are_listed(year):
    """Before 1955 farm pay has its own refusal, and after 1977 it's wages."""
    person, month = _person(date(1925, 2, 2)), date(1980, 1, 1)
    years = _history(person, month, ((1956, 1), (1965, 4)))
    years[year] = _farm(100)
    years[1970] = i.CoverageYear(UNKNOWN)
    error = _refused(person, years, month, FULLY)
    assert error.reason is Reason.FARM_QC_UNKNOWN_YEAR


def test_the_new_refusals_keep_their_row():
    person, years, month = _wide(y1962=_farm(100))
    years[1970] = i.CoverageYear(UNKNOWN)
    outcome = i.evaluate_insured_status(
        "row", Fraction(1), lambda: i.insured_status(person, years, month)
    )
    assert not outcome.supported
    assert outcome.unsupported.reason is Reason.FARM_QC_UNKNOWN_YEAR
