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
so they check the placements and not the law behind each answer. A few tests
also call the module's own steps, for one candidate or the record as declared.
"""

import dataclasses
import random
from collections import Counter
from datetime import date, timedelta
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


def _began_by_one_placement():
    person = _person(
        date(1915, 2, 2),
        date(1965, 7, 15),
        (date(1955, 1, 1), date(1955, 9, 30)),
    )
    month = date(1968, 3, 1)
    spans = (
        ((1940, 1), (1940, 3)),
        ((1951, 1), (1954, 4)),
        ((1961, 1), (1965, 3)),
    )
    return person, _history(person, month, *spans, y1955=_farm(100)), month


def test_only_a_first_quarter_qc_begins_the_1955_prior():
    """Record 1 of issue #612, worked out from the law.

    RS 00301.480 A can begin the prior in 1955Q1 with 20 QCs by its end. She
    has 3 from 1940 and 16 from 1951 to 1954, so only a 1955Q1 QC makes 20.
    She never has 20 of 40 through 1960Q3: the 40 quarters ending there start
    in 1950Q4 and hold 17. This takes the filing facts that the design note
    says the module assumes. The 40 quarters ending 1965Q3 start in 1955Q4 and
    hold the 19 QCs from 1961Q1, one short, and she earns none later.
    """
    person, years, month = _began_by_one_placement()
    first, *others = _placements(person, years, month)
    assert first[1955] == _wages(1)
    result = i.insured_status(person, first, month)
    assert not result.disability.insured
    assert result.disability.qc_count_lower == 19
    assert result.disability.required == 20
    assert result.disability.rule == "disability_20_of_40"
    assert len(others) == 3
    for placed in others:
        assert _refused(person, placed, month).reason is (
            Reason.ASSIGNMENT_COMPLEXITY
        )
    assert _refused(person, years, month).reason is Reason.FARM_QC_PLACEMENT


def test_two_counts_need_different_quarters_of_1967():
    """Record 3 of issue #612, worked out from the law.

    The 13 quarters ending 1970Q4 start in 1967Q4. They hold the five QCs from
    1969Q4 and a sixth only if one sits in 1967Q4. The 40 quarters ending
    1967Q3, the onset quarter, start in 1957Q4. They hold the 19 QCs through
    1962Q2 and each 1967 QC placed before Q4. So the counts are 6 and 20 with
    a 1967Q4 QC, and 5 and 21 without one. No record has 6 beside 21.
    """
    person = _person(date(1925, 2, 2), date(1967, 8, 15))
    month = date(1970, 12, 1)
    spans = (
        ((1951, 1), (1956, 4)),
        ((1957, 4), (1962, 2)),
        ((1969, 4), (1970, 4)),
    )
    years = _history(person, month, *spans, y1967=_farm(200))
    seen = Counter()
    for placed in _placements(person, years, month):
        last = placed[1967].quarterly_wages[3] > 0
        result = i.insured_status(person, placed, month)
        assert result.currently.insured is last
        assert result.currently.qc_count_lower == (6 if last else 5)
        assert result.disability.insured
        assert result.disability.qc_count_lower == (20 if last else 21)
        assert result.disability.qualifying_quarter == date(1967, 7, 1)
        seen[last] += 1
    assert seen == {True: 3, False: 3}
    assert _refused(person, years, month).reason is Reason.FARM_QC_PLACEMENT


def test_a_later_query_can_refuse_what_an_earlier_one_answered():
    """A test counts only the QCs in quarters begun by its own quarter.

    The 40 quarters ending 1970Q3 start in 1960Q4 and hold 19 QCs, and those
    ending 1970Q4 hold the same 19. A 1970 QC by Q3 makes 20 at 1970Q3. One in
    Q4 makes 20 only at 1970Q4.
    """
    person = _person(date(1925, 2, 2), date(1970, 8, 15))

    def record(month):
        span = (1961, 1), (1965, 3)
        return person, _history(person, month, span, y1970=_farm(100)), month

    answer = i.insured_status(*record(date(1970, 9, 1)), test=DISABILITY)
    assert answer.disability.insured
    assert answer.disability.qc_count_lower == 20
    assert answer.disability.qualifying_quarter == date(1970, 7, 1)
    for month in (date(1970, 12, 1), date(1971, 3, 1)):
        starts = [
            i.insured_status(
                person, placed, month, test=DISABILITY
            ).disability.qualifying_quarter
            for placed in _placements(*record(month))
        ]
        assert starts == [date(1970, 7, 1)] * 3 + [date(1970, 10, 1)]
        refusal = _refused(*record(month), DISABILITY)
        assert refusal.reason is Reason.FARM_QC_PLACEMENT


def test_two_priors_can_need_different_quarters_of_one_year():
    """A refusal that every placement gives can hide a mix that would answer.

    The 40 quarters ending 1960Q1 hold the 19 QCs from 1955Q2 and need a
    1960Q1 QC. Those ending 1970Q3 start in 1960Q4, hold the 19 QCs from
    1961Q1 and need a 1960Q4 QC.
    """
    early = date(1960, 1, 1), date(1960, 6, 30)
    late = date(1970, 7, 1), date(1971, 6, 30)
    month = date(1972, 1, 1)
    spans = ((1955, 2), (1959, 4)), ((1961, 1), (1965, 3))

    def begun(*priors):
        person = _person(date(1925, 2, 2), None, *priors)
        years = _history(person, month, *spans, y1960=_farm(100))
        outcomes = [
            _facts(person, placed, month, FULLY)
            for placed in _placements(person, years, month)
        ]
        kept = [q for q, o in enumerate(outcomes, 1) if o[0] == "answer"]
        return kept, _refused(person, years, month, FULLY).reason

    assert begun(early) == ([1], Reason.FARM_QC_PLACEMENT)
    assert begun(late) == ([4], Reason.FARM_QC_PLACEMENT)
    assert begun(early, late) == ([], Reason.ASSIGNMENT_COMPLEXITY)


def test_a_placement_can_decide_the_basis_behind_one_answer():
    """Placements that agree on every result can still differ in 404.130(b).

    She attains 21 in 1969Q1 and 31 in 1979Q1. At her 1977Q1 onset, 404.130(c)
    counts the 32 quarters from 1969Q2 and finds 19 QCs, three over half. The
    40 quarters from 1967Q2 hold those 19 and a 1967 QC unless it sits in Q1.
    In 1979Q1, with the period's quarters left out, the 40 quarters again
    start in 1967Q2. So a QC in Q2, Q3 or Q4 gives 20 of 40, and with one in
    Q1 the period rested on 404.130(c) alone and 404.130(d) counts 19 of 32.
    Every placement gives one date. A period that began on 404.130(b), tested
    with the QC in Q1, would meet neither rule in 1979Q1.
    """
    person = _person(
        date(1948, 2, 2),
        date(1977, 1, 15),
        current_disability_period_established=True,
        current_disability_period_end=date(1978, 12, 31),
        current_disability_period_end_provenance=OBSERVED,
    )
    month, start = date(1979, 1, 1), date(1977, 1, 1)
    span = (1969, 2), (1973, 4)
    years = _history(person, month, span, y1967=_farm(100))
    placements = _placements(person, years, month)
    alone = [
        i._current_period_special(
            person,
            {year: i._credits(year, row, False) for year, row in rows.items()},
            start,
            month,
            None,
        )
        for rows in placements
    ]
    assert alone == [True, False, False, False]
    result = i.insured_status(person, years, month)
    assert result.current_disability_period_start == date(1977, 1, 15)
    assert result.disability.rule == "under31_special"
    assert result.disability.qc_count_lower == 19
    assert result.disability.required == 16
    assert result.dli.lower == result.dli.upper == date(1979, 3, 31)
    for rows in placements:
        assert _facts(person, rows, month, ALL) == _facts(
            person, years, month, ALL
        )
    # A period on each basis, tested in 1979Q1 with the QC in 1967Q1.
    held = []
    first = {y: i._credits(y, row, False) for y, row in placements[0].items()}
    for special in (True, False):
        completed, _ = i._complete_current_period(person, start, special)
        held.append(
            i._witness(completed, first, month, None, DISABILITY, onset=False)[
                0
            ]
        )
    assert held == [True, False]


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
        # (iv): less than $100 gives none.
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


@pytest.mark.parametrize("unknown", (1949, 1960, 1966, 1980, 1985))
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


def test_foreign_credits_beside_farm_pay_keep_their_own_reason():
    person, years, month = _wide(y1962=_farm(100))
    with pytest.raises(i.InsuredConfigurationUnsupported) as error:
        i.insured_status(
            person,
            years,
            month,
            test=FULLY,
            totalization_credits=("UK:1970",),
        )
    assert error.value.reason is Reason.TOTALIZATION


def _with(record, name, value):
    """A copy of a result with one field changed, past its own checks."""
    copy = object.__new__(type(record))
    for field in dataclasses.fields(record):
        object.__setattr__(copy, field.name, getattr(record, field.name))
    object.__setattr__(copy, name, value)
    return copy


def test_only_the_example_quarters_are_left_out_of_the_comparison():
    person, years, month = _wide(y1962=_farm(400))
    result = i.insured_status(person, years, month)
    whole, other = i._reported(result), "another value"
    for field in dataclasses.fields(result):
        same = i._reported(_with(result, field.name, other)) == whole
        assert same is (field.name == "assigned_quarters"), field.name
    for kind in ("fully", "currently", "disability"):
        decision = getattr(result, kind)
        for field in dataclasses.fields(decision):
            changed = _with(decision, field.name, other)
            same = i._reported(_with(result, kind, changed)) == whole
            example = field.name.endswith("assigned_quarters")
            assert same is example, (kind, field.name)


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


def _joint_search(last):
    """Six choices for 1977 and for each year from 1978 to ``last``.

    The proof that UNKNOWN earlier periods can't help her searches them
    together, up to 4,096. Four QCs fill 1982, which leaves no choice.
    """
    person = _person(
        date(1947, 2, 2),
        date(1984, 1, 15),
        current_disability_period_established=True,
        prior_disability_periods_provenance=UNKNOWN,
    )
    month = date(1984, 1, 1)
    return person, _two_a_year(person, month, last, y1982=_full()), month


def _boundary_search(last):
    """The same years, each holding both ends of a listed prior period."""
    priors = [(date(y, 1, 1), date(y, 6, 30)) for y in range(1977, 1983)]
    person = _person(
        date(1951, 2, 2),
        date(1984, 1, 15),
        *priors,
        current_disability_period_established=True,
    )
    month = date(1984, 12, 1)
    span = (1973, 1), (1974, 2)
    return person, _two_a_year(person, month, last, span), month


def _full():
    return i.CoverageYear(OBSERVED, qc_count=4)


def _two_a_year(person, month, last, *spans, **years):
    """$200 of farm pay in 1977, then two QCs a year to ``last``."""
    two = i.CoverageYear(OBSERVED, qc_count=2)
    later = {f"y{year}": two for year in range(1978, last + 1)}
    return _history(person, month, *spans, y1977=_farm(200), **later, **years)


def _kept(person, years, month):
    """The refusal of a record whose row and weight stay."""
    outcome = i.evaluate_insured_status(
        "row",
        Fraction(7, 2),
        lambda: i.insured_status(person, years, month, test=FULLY),
    )
    assert outcome.weight == Fraction(7, 2)
    return outcome.unsupported


@pytest.mark.parametrize(
    "case,reason,detail",
    (
        (
            _joint_search,
            Reason.UNKNOWN_PERIODS,
            "Unknown established periods may change fully",
        ),
        (
            _boundary_search,
            Reason.ASSIGNMENT_COMPLEXITY,
            "More than 4096 boundary assignments",
        ),
    ),
)
def test_a_search_over_its_limit_stays_a_refusal(
    monkeypatch, case, reason, detail
):
    """7,776 choices pass the limit of 4,096, and proof stops there.

    Each placement of 1977 leaves 1,296, so each is an input error. The
    record as declared isn't, and its own refusal has to stand.
    """
    person, years, month = case(1981)
    placed = _placements(person, years, month)
    assert len(placed) == 6
    for rows in placed:
        assert _facts(person, rows, month, FULLY)[0] == "input error"
    error = _refused(person, years, month, FULLY)
    assert (error.reason, error.detail) == (reason, detail)
    assert _kept(person, years, month).reason is reason
    # Without 1981's two QCs the record as declared has 1,296 choices, so its
    # own search ends in the input error, which stands.
    person, years, month = case(1980)
    seen = _calls(monkeypatch)
    with pytest.raises(i.InvalidFamilyInput, match="no possible insured"):
        _kept(person, years, month)
    assert [len(call[0]) for call in seen] == [1] * 6 + [0]


def test_a_search_split_under_its_limit_can_answer():
    """The listed priors alone, with no current disability in 1984.

    The record as declared has 7,776 choices and refuses. Each placement of
    1977 has 1,296, and all six give one answer. By hand: she holds 6 QCs in
    1973 and 1974 and two a year from 1977 to 1981, which makes 16. No quarter
    lies strictly inside a period, so none is barred. The years from 1973 to
    1983 are 11. The periods take out 1977 to 1982, which leaves 5, and
    nobody needs fewer than 6 (404.110(b)(1), (c)).
    """
    ill, years, month = _boundary_search(1981)
    priors = ((p.start, p.end) for p in ill.prior_disability_periods)
    person = _person(ill.birth_date, None, *priors)
    with pytest.raises(i.InsuredConfigurationUnsupported) as error:
        i._placed_status({}, years, person, month, FULLY, None, ())
    assert error.value.reason is Reason.ASSIGNMENT_COMPLEXITY
    assert error.value.detail == "More than 4096 boundary assignments"
    placed = _placements(person, years, month)
    assert len(placed) == 6
    actual = _facts(person, years, month, FULLY)
    assert actual[0] == "answer"
    for rows in placed:
        assert _facts(person, rows, month, FULLY) == actual
    fully = i.insured_status(person, years, month, test=FULLY).fully
    assert fully.insured
    assert (fully.qc_count_lower, fully.qc_count_upper) == (16, 16)
    assert (fully.required, fully.upper_required) == (6, 6)


def test_an_answer_beside_only_input_errors_refuses():
    """One more QC, in 1967, makes 15, and she needs 15 to be fully insured.

    No earlier period can undo that, so the record as declared answers.
    """
    person, years, month = _joint_search(1981)
    years[1967] = _wages(1)
    declared = i._placed_status({}, years, person, month, FULLY, None, ())
    assert declared.fully.insured
    for rows in _placements(person, years, month):
        assert _facts(person, rows, month, FULLY)[0] == "input error"
    refusal = _kept(person, years, month)
    assert refusal.reason is Reason.FARM_QC_PLACEMENT
    assert "record as declared isn't" in refusal.detail


def test_an_input_error_can_become_a_refusal_the_placements_give():
    """As declared, no quarter from her 1980 onset can be insured.

    One listed prior needs the 1960 QC in Q1. A second one, in 1970Q3, needs
    it in Q4. Each check used to choose for itself. No one placement supports
    both, so with both listed every placement refuses alike. With the first
    alone, Q1 is an input error and the others refuse.
    """
    first = date(1960, 1, 1), date(1960, 3, 31)
    second = date(1970, 7, 1), date(1970, 9, 30)
    month = date(1980, 1, 1)
    spans = ((1955, 2), (1959, 4)), ((1961, 1), (1965, 3))
    for priors, kinds, reason in (
        ((first,), {"input error", "refusal"}, Reason.FARM_QC_PLACEMENT),
        ((first, second), {"refusal"}, Reason.ASSIGNMENT_COMPLEXITY),
    ):
        person = _person(
            date(1930, 2, 2),
            date(1980, 1, 15),
            *priors,
            current_disability_period_established=True,
        )
        years = _history(person, month, *spans, y1960=_farm(100))
        with pytest.raises(i.InvalidFamilyInput, match="no possible insured"):
            i._placed_status({}, years, person, month, FULLY, None, ())
        outcomes = [
            _facts(person, rows, month, FULLY)
            for rows in _placements(person, years, month)
        ]
        assert {outcome[0] for outcome in outcomes} == kinds
        assert _refused(person, years, month, FULLY).reason is reason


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
    # With ALL, the date last insured looks past the end of coverage.
    for test in (FULLY, ALL):
        ended = _ended(person, years, month, test, date(1970, 8, 1))
        assert ended.assigned_quarters[1970] == held


@pytest.mark.parametrize(
    "dollars,quarters", ((100, ((2,), (1,))), (200, ((1, 2),)))
)
def test_a_quarter_paid_after_death_is_in_no_candidate(dollars, quarters):
    """She dies in 1970Q2. $50 of wages in Q4 isn't a QC (404.146(b))."""
    person = _person(date(1930, 2, 2), death_date=date(1970, 5, 9))
    month = date(1970, 12, 1)
    years = _history(
        person, month, ((1951, 1), (1962, 4)), y1970=_farm(dollars, 4)
    )
    for later in (False, True):
        choices = i._farm_choices(1970, years[1970], person, month, later)
        assert [tuple(choice) for choice in choices] == [
            (tuple(4 * 1970 + quarter - 1 for quarter in chosen), 0)
            for chosen in quarters
        ]
    result = i.insured_status(person, years, month, test=FULLY)
    count = dollars // 100
    assert result.qcs_by_year[1970] == (count, count)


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


@pytest.mark.parametrize("month", (3, 6, 9, 12))
def test_a_paid_quarter_keeps_its_qc_beside_the_farm_qc(month):
    """18 QCs from 1972Q3, one paid in 1977Q1 and one from farm pay.

    That makes 20, and the 40 quarters end in 1982Q2. In March the farm QC has
    no begun quarter left, so the year shows one QC. From June it shows two.
    """
    person, month = _person(date(1935, 2, 2)), date(1977, month, 1)
    years = _history(
        person, month, FULL, ((1972, 3), (1976, 4)), y1977=_farm(100, 1)
    )
    result = _ended(person, years, month)
    assert result.dli.lower == result.dli.upper == date(1982, 6, 30)
    count = 1 if month.month == 3 else 2
    assert result.qcs_by_year[1977] == (count, count)


@pytest.mark.parametrize(
    "dollars,first,month,last",
    (
        # 18 QCs from 1972Q3, and two in 1977. 40 quarters end in 1982Q2.
        (200, (1972, 3), 3, date(1982, 6, 30)),
        # 17 QCs from 1972Q4, and three in 1977. 40 quarters end in 1982Q3.
        (300, (1972, 4), 3, date(1982, 9, 30)),
        (300, (1972, 4), 6, date(1982, 9, 30)),
    ),
)
def test_an_unknown_history_keeps_the_date_that_every_placement_gives(
    dollars, first, month, last
):
    """Her earlier periods are UNKNOWN, and coverage ended by the query.

    A period can be disregarded (404.130(f)), so the date without one is the
    earliest that any history gives. By then all of 1977 has begun, so its pay
    counts in full: 20 QCs in 40 quarters, wherever they sit in the year. A
    test that saw only the quarters begun by the query would be short of 20.
    Her onset in 1960 follows 36 QCs, so no history changes her status.
    """
    person = _person(date(1935, 2, 2), date(1960, 2, 15))
    month = date(1977, month, 1)
    unknown = dataclasses.replace(
        person, prior_disability_periods_provenance=UNKNOWN
    )
    spans = FULL, (first, (1976, 4))
    years = _history(person, month, *spans, y1977=_farm(dollars))
    assert _ended(person, years, month, DISABILITY).dli.lower == last
    dates = _ended(unknown, years, month, DISABILITY).dli
    assert dates.lower == last
    # In December every quarter has begun, so each placement can be written.
    december = date(1977, 12, 1)
    full = _history(person, december, *spans, y1977=_farm(dollars))
    placed = _placements(unknown, full, december)
    assert len(placed) == (6 if dollars == 200 else 4)
    for rows in placed:
        assert _ended(unknown, rows, december, DISABILITY).dli == dates


@pytest.mark.parametrize(
    "month,end,last",
    (
        # Coverage goes on past the query, so the date stops at the query.
        (3, date(1977, 6, 1), date(1977, 3, 31)),
        (3, date(1978, 1, 1), date(1977, 3, 31)),
        # Coverage ended earlier in the year.
        (6, date(1977, 1, 1), date(1982, 3, 31)),
        (12, date(1977, 1, 1), date(1982, 3, 31)),
    ),
)
def test_coverage_that_ends_away_from_the_query(month, end, last, monkeypatch):
    """19 QCs from 1972Q2 and one in 1977, as in the first case above.

    Later quarters are candidates only once coverage has ended. In March that
    leaves one candidate while coverage goes on, and four when it has ended.
    """
    person, month = _person(date(1935, 2, 2)), date(1977, month, 1)
    years = _history(
        person, month, FULL, ((1972, 2), (1976, 4)), y1977=_farm(100)
    )
    seen = _calls(monkeypatch)
    result = _ended(person, years, month, end=end)
    assert len(seen) == (1 if end > month else 4)
    assert result.dli.lower == result.dli.upper == last
    assert result.dli.right_censored is (end > month)


@pytest.mark.parametrize("end", (date(1977, 7, 1), date(1977, 9, 1)))
def test_a_quarter_after_the_query_can_decide_the_date_last_insured(end):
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
        dates = _ended(person, placed, month, DISABILITY, end).dli
        assert dates.lower == dates.upper == date(1981, 12, 31)
    with pytest.raises(i.InsuredConfigurationUnsupported) as error:
        _ended(person, begun, month, DISABILITY, end)
    assert error.value.reason is Reason.FARM_QC_PLACEMENT
    # At the same query, the candidate that holds Q3 and Q4 gives its own date.
    third, fourth = 4 * 1977 + 2, 4 * 1977 + 3
    choices = i._farm_choices(1977, begun[1977], person, month, True)
    assert len(choices) == 6
    for choice in choices:
        dates = i._placed_status(
            {1977: choice}, begun, person, month, DISABILITY, end, ()
        ).dli
        late = choice[0] == (third, fourth)
        last = date(1982, 9, 30) if late else date(1981, 12, 31)
        assert dates.lower == dates.upper == last
    # In December every quarter has begun, so Q3 and Q4 can be written out.
    december = date(1977, 12, 1)
    late = _history(person, december, *spans, y1977=_wages(3, 4))
    dates = _ended(person, late, december, DISABILITY).dli
    assert dates.lower == dates.upper == date(1982, 9, 30)


@pytest.mark.parametrize("onset,quarters", ((2, (1, 4, 7)), (5, (4, 4, 7))))
def test_an_onset_early_in_the_exit_year_keeps_each_quarter_apart(
    onset, quarters
):
    """She becomes disabled in 1977Q1 or Q2, and coverage ends in Q3.

    19 QCs from 1972Q2 need one more. She can qualify in a later quarter while
    she's disabled (404.131(a)), so she qualifies in the farm QC's quarter if
    that comes after her onset. A QC in Q2 or Q3 had begun by the query, so it
    doesn't move back to an earlier quarter.
    """
    person = _person(date(1935, 2, 2), date(1977, onset, 15))
    month = date(1977, 9, 1)
    years = _history(
        person, month, FULL, ((1972, 2), (1976, 4)), y1977=_farm(100)
    )
    qualifying = [
        _ended(person, placed, month, DISABILITY).disability.qualifying_quarter
        for placed in _placements(person, years, month)
    ]
    assert qualifying == [date(1977, first, 1) for first in quarters]
    with pytest.raises(i.InsuredConfigurationUnsupported) as error:
        _ended(person, years, month, DISABILITY)
    assert error.value.reason is Reason.FARM_QC_PLACEMENT


def _fresh(person, years, end, onset):
    """Whether she is insured if she becomes disabled on ``onset``."""
    person = dataclasses.replace(
        person,
        disability_onset=onset,
        current_disability_period_established=False,
        current_disability_period_provenance=OBSERVED,
    )
    month = onset.replace(day=1)
    years = {year: row for year, row in years.items() if year <= month.year}
    return _ended(person, years, month, DISABILITY, end).disability.insured


@pytest.mark.parametrize("month", (3, 6, 9, 12))
@pytest.mark.parametrize("dollars", (100, 200, 300, 400))
@pytest.mark.parametrize("prior", (False, True))
def test_a_fresh_query_confirms_the_date_last_insured(month, dollars, prior):
    """Insured on that date and not on the next day, on the same earnings.

    1977 is the last year and a farm year. The run of QCs before it starts
    in each quarter of 1971, so the date moves with what 1977 adds. With a
    prior, a period of disability covers 1974 and the run starts in 1970.
    """
    month, answered = date(1977, month, 1), 0
    periods = ((date(1974, 1, 1), date(1974, 12, 31)),) if prior else ()
    person = _person(date(1935, 2, 2), None, *periods)
    recent = [((1975, 1), (1976, 4))] if prior else []
    for start in (1, 2, 3, 4):
        first = (1970 if prior else 1971, start)
        run = (first, (1973, 4) if prior else (1976, 4))
        years = _history(
            person, month, FULL, run, *recent, y1977=_farm(dollars)
        )
        try:
            dates = _ended(person, years, month, DISABILITY).dli
        except i.InsuredConfigurationUnsupported as error:
            assert error.reason is Reason.FARM_QC_PLACEMENT
            continue
        answered += 1
        assert dates.lower == dates.upper
        assert _fresh(person, years, month, dates.lower) is True
        following = dates.lower + timedelta(days=1)
        assert _fresh(person, years, month, following) is False
    assert answered


def test_a_farm_qc_waits_when_death_comes_later_in_the_year():
    """Coverage ends in March 1977, when the query is made. Death is in August.

    19 QCs from 1972Q2 and one in 1977 make 20. It can sit in Q1, Q2 or Q3,
    and until Q2 or Q3 begins it counts in Q1. The date stops at the death.
    """
    person = _person(date(1935, 2, 2), death_date=date(1977, 8, 7))
    month = date(1977, 3, 1)
    years = _history(
        person, month, FULL, ((1972, 2), (1976, 4)), y1977=_farm(100)
    )
    result = _ended(person, years, month, DISABILITY)
    assert result.qcs_by_year[1977] == (1, 1)
    assert result.dli.lower == result.dli.upper == date(1977, 9, 30)
    # The date is after the death, so no onset can be asked about there.
    with pytest.raises(i.InvalidFamilyInput, match="onset follows death"):
        _fresh(person, years, month, date(1977, 9, 30))


def test_a_capped_date_can_precede_an_insured_day():
    """She reaches full retirement age, 65, in 1977Q4.

    The date last insured stops the day before that quarter. Her 20 QCs from
    1972 to 1976 still meet 20 of 40 in it. The QC of 1960 is too old to count.
    """
    person, month = _person(date(1912, 11, 2)), date(1977, 3, 1)
    years = _history(
        person, month, FULL, ((1972, 1), (1976, 4)), y1960=_farm(100)
    )
    dates = _ended(person, years, month, DISABILITY).dli
    assert dates.lower == dates.upper == date(1977, 9, 30)
    assert _fresh(person, years, month, date(1977, 9, 30)) is True
    assert _fresh(person, years, month, date(1977, 10, 1)) is True


def test_a_date_before_1968_stands_though_a_query_then_refuses():
    """19 QCs from 1955Q2 and one in 1960 are last 20 of 40 in 1965Q1.

    The module takes no entitlement query before 1968, so a second query on
    the date can't check it. The date itself needs no such query.
    """
    person, month = _person(date(1925, 2, 2)), date(1972, 3, 1)
    years = _history(person, month, FULL, y1960=_farm(100))
    dates = _ended(person, years, month, DISABILITY).dli
    assert dates.lower == dates.upper == date(1965, 3, 31)
    with pytest.raises(i.InsuredConfigurationUnsupported) as error:
        _fresh(person, years, month, dates.lower)
    assert error.value.reason is Reason.HISTORICAL_ENTITLEMENT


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
