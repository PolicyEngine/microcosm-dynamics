"""Farm pay for 1955-77 that could be a QC in more than one quarter.

Verification class: statutory conformance on invented declarations; no
population, behavioral or forecast claim.

Act 213(a)(2)(B)(iv) turns a year's covered farm pay into QCs and assigns
them to the last quarters that aren't otherwise QCs, and its last sentence
moves them only where that meets a requirement. ``insured_status`` answers
only where the choice of quarters can't matter. These tests list the lawful
quarters themselves and write each placement as an ordinary record, with
$50 of nonfarm wages in each quarter that holds a QC.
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
    """Every ordinary record that puts the farm QCs in lawful quarters."""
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
def test_a_record_answers_only_where_every_lawful_placement_agrees(block):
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
        assert _refused(person, years, month, FULLY).reason in (
            Reason.FARM_QC_UNKNOWN_YEAR,
            Reason.FARM_QC_LIMIT,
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


def test_two_different_refusals_give_the_placement_reason(monkeypatch):
    person, years, month = _wide(y1962=_farm(100))
    reasons = iter((Reason.UNKNOWN_PERIODS, Reason.UNKNOWN_CURRENT_PERIOD))

    def refuse(*args):
        i._refuse(next(reasons), "the same words")

    monkeypatch.setattr(i, "_placed_status", refuse)
    error = _refused(person, years, month, FULLY)
    assert error.reason is Reason.FARM_QC_PLACEMENT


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
