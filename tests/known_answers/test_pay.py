"""Pay, the taxable maximum and the benefit formula, against known answers."""

import math
from fractions import Fraction
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from populace_dynamics.engine import earnings_domain
from populace_dynamics.estimates import ledgers
from populace_dynamics.ss import benefits, statutory_aime
from populace_dynamics.track_b import gross_benefits as gross
from populace_dynamics.track_b import recompute
from tests.known_answers import feed

known = feed.known("pay.json")

#: Pay in the words of the cases, as a multiple of the wage index.
TIMES_THE_INDEX = {
    "AWI(y) / 2": 0.5,
    "AWI(y)/2": 0.5,
    "AWI(y)": 1,
    "2 x AWI(y)": 2,
    "3 x AWI(y)": 3,
    "3 x AWI(y), so always at the maximum": 3,
    "5 x AWI(y)": 5,
}
#: The covered pay of case 3.8, as spells of a multiple of the index.
PAY_3_8 = {
    "R": [(1, 2040, 2059)],
    "F": [(1, 2016, 2035)],
    "G": [(1, 2025, 2059)],
    "U": [(0.5, 2020, 2039), (1, 2040, 2059)],
    "V": [(1, 2020, 2039), (0.5, 2040, 2059)],
    "P": [(1, 2020, 2029)],
    "Q": [(1, 2020, 2028)],
}


def _table_t(**changes):
    """Wage index, maximum to hand in and increases of table T."""
    given = known.shared["table_T"]
    index = feed.by_year(given["wage_index_published"])
    index |= {year: 2_500.0 * (year - 1996) for year in range(2025, 2061)}
    index |= changes.get("index", {})
    percents = {2025: given["increases_percent"]["2025"]}
    percents |= {year: 2 + year % 2 for year in range(2026, 2101)}
    percents |= dict.fromkeys(changes.get("years_without_an_increase", ()), 0)
    return index, given["taxable_maximum_to_hand_in"], percents


@pytest.fixture(scope="module")
def table_t():
    index, maximum, percents = _table_t()
    return feed.parameters(index, maximum, percents), percents


@pytest.fixture(scope="module")
def trustees():
    index, maximum, percents = _table_t()
    path = feed.by_year(known.shared["trustees_path"]["wage_index"])
    return feed.parameters(index | path, maximum, percents)


def _pay(params, times, first, last):
    return {year: times * params.nawi[year] for year in range(first, last + 1)}


def _spells(params, spells):
    pay = {}
    for times, first, last in spells:
        pay |= _pay(params, times, first, last)
    return pay


def _average_and_pia(pay, born, params, year=None, **event):
    average = statutory_aime.aime(pay, born, params, **event)
    return average, benefits.pia(average, year or born + 62, params)


# -- 3.1 --------------------------------------------------------------------
@known("3.1a")
def test_the_maximum_follows_the_index(case, check, table_t, trustees):
    expected = {
        row["year"]: row["maximum"]
        for row in feed.rows(case["expected"]["maximum"])
    }
    # "Each year after 2027: 6,600 more", which the table's own years show.
    for year in range(2028, 2061):
        amount = expected[2027] + 6_600 * (year - 2027)
        assert expected.setdefault(year, amount) == amount
    got = {year: table_t[0].wage_base_for(year) for year in expected}
    assert feed.near(got, expected)
    path = case["expected"]["on_the_trustees_path"]
    assert feed.near(
        {year: trustees.wage_base_for(int(year)) for year in path}, path
    )


@known("3.1b")
def test_taxable_pay_over_a_career(case, check, table_t):
    params, _ = table_t
    got = {}
    for row in feed.rows(case["people"]["pay"], "id", "pay_in_year_y"):
        times = TIMES_THE_INDEX[row["pay_in_year_y"]]
        taxed = benefits.creditable_history(
            _pay(params, times, 2025, 2060), params
        )
        got[row["id"]] = math.fsum(taxed.values())
    assert feed.near(got, case["expected"]["taxable_pay_2025_to_2060"])


# -- 3.2 --------------------------------------------------------------------
def _case_3_2(case, params):
    first, last = case["people"]["covered_pay_in"]
    return {
        row["id"]: _average_and_pia(
            _pay(params, TIMES_THE_INDEX[row["pay_in_year_y"]], first, last),
            1998,
            params,
        )
        for row in feed.rows(case["people"]["pay"], "id", "pay_in_year_y")
    }


def _compare_3_2(case, table_t, trustees, on_t, on_the_path):
    expected = {
        row["id"]: (row["average"], row["pia_2060"])
        for row in feed.rows(case["expected"]["on_table_T"])
    }
    path = case["expected"]["pia_on_the_trustees_path"]
    got_t, got_path = _case_3_2(case, table_t[0]), _case_3_2(case, trustees)
    return feed.near(
        {
            "on table T": {name: got_t[name] for name in on_t},
            "on the path": {name: got_path[name][1] for name in on_the_path},
        },
        {
            "on table T": {name: expected[name] for name in on_t},
            "on the path": {name: path[name] for name in on_the_path},
        },
    )


@known("3.2a")
def test_benefits_where_the_maximum_does_not_bind(
    case, check, table_t, trustees
):
    points = table_t[0].bend_points(2060)
    assert feed.near(points, case["expected"]["bend_points_2060"])
    assert _compare_3_2(case, table_t, trustees, ["H", "A"], ["H"])


@known("3.2b")
def test_benefits_where_the_maximum_binds(case, check, table_t, trustees):
    assert _compare_3_2(case, table_t, trustees, ["D", "M"], ["A", "D", "M"])


# -- 3.3 --------------------------------------------------------------------
def _payroll_3_3(case, params, years):
    people = case["people"]
    groups = [
        (
            row["rows"],
            people["weight"],
            {
                year: TIMES_THE_INDEX[row["pay_in_year_y"]] * params.nawi[year]
                for year in years
            },
        )
        for row in feed.rows(people["groups"], "rows", "pay_in_year_y")
    ]
    return feed.annual_payroll(
        groups,
        params.wage_base_for,
        case["tables"]["rates_percent"]["together"],
    )


def _billions(case, years):
    return {
        row["year"]: {
            name: Fraction(str(row[name])) * 10**9
            for name in ("total_pay", "taxable_payroll", "contributions")
        }
        for row in feed.rows(case["expected"]["billion_dollars"])
        if row["year"] in years
    }


@known("3.3a")
def test_payroll_after_the_published_maximum(case, check, table_t):
    params, _ = table_t
    everyone = _payroll_3_3(case, params, range(2025, 2061))
    everyone["2025 to 2060"] = {
        name: sum(row[name] for row in everyone.values())
        for name in ("total_pay", "taxable_payroll", "contributions")
    }
    expected = _billions(case, [2027, 2030, 2040, 2050, 2060, "2025 to 2060"])
    assert feed.near({year: everyone[year] for year in expected}, expected)


@known("3.3b")
def test_payroll_of_2025(case, check, table_t):
    got = _payroll_3_3(case, table_t[0], [2025])
    assert feed.near(got, _billions(case, [2025]))


# -- 3.4 --------------------------------------------------------------------
def _people_3_4(case, params):
    """Pay that somebody recorded. An unknown year has no entry."""
    rows = {
        row["id"]: row
        for row in feed.rows(
            case["people"],
            "id",
            "born",
            "true_pay_1987_to_2026",
            "unknown_years",
        )
    }
    years = range(1987, 2027)
    pay = {
        "K": _pay(params, 1, 1987, 2026),
        "E": _pay(params, 1, 1987, 2026),
        "S": {year: params.wage_base_for(year) for year in years},
        "L": {},
        "O": dict.fromkeys(years, 0.0),
    }
    for name, record in pay.items():
        unknown = rows[name]["unknown_years"]
        for year in [] if isinstance(unknown, str) else unknown:
            del record[year]
    return pay


@known("3.4a")
def test_a_full_record_and_a_record_of_true_zeros(case, check, table_t):
    params, _ = table_t
    pay = _people_3_4(case, params)
    got = {name: _average_and_pia(pay[name], 1965, params)[1] for name in "KO"}
    assert feed.near(
        got, {name: case["expected"]["pia"][name] for name in got}
    )


def _projected_3_4(case, params, name):
    """The projection's benefit from a claim at full age, which is the PIA.

    Increases are 0, so it is the PIA of 2027, as the case gives it.
    """
    person = feed.Person(
        name, "1965-01-02", _people_3_4(case, params)[name], "2032-01"
    )
    return feed.yearly_reader(
        [person], 2032, params, feed.increases({}, after=0)
    )


@known("3.4b")
def test_unknown_years_do_not_count_as_zero(case, check, table_t):
    expected = case["expected"]["pia"]["E"]
    answer = _projected_3_4(case, table_t[0], "E")
    got = answer.monthly("E")
    low, high = expected["strictly_above"], expected["at_most"]
    assert answer.unknown("E") or low < got <= high, f"got {got}"


@known("3.4c")
def test_somebody_whose_pay_is_unknown_stays_in_the_count(
    case, check, table_t
):
    answer = _projected_3_4(case, table_t[0], "L")
    assert case["expected"]["pia"]["L"].startswith("unknown")
    assert answer.unknown("L"), "no benefit, and no word about the pay"


class _RecordedPay:
    """An invented pay model that knows some people's pay in one year."""

    def __init__(self, pay):
        self.u_w_by_person = dict.fromkeys(pay, 0.0)
        self.realized_earn_2014_by_person = pay

    def materialize_initial_frame(self, frame):
        pay = frame["person_id"].map(self.realized_earn_2014_by_person)
        others = ("u_w", "realized_earn_2012", "gen_earn_w2", "gen_earn_w4")
        return frame.assign(
            realized_earn_2014=pay,
            earnings=pay,
            **dict.fromkeys(others, 0.0),
        )


@known("3.4d")
def test_unknown_person_years_are_missing(case, check, table_t):
    params, percents = table_t
    pay = _people_3_4(case, params)
    slices = []
    for year in range(2014, 2023):
        recorded = {
            number: pay[name][year]
            for number, name in enumerate(pay)
            if year in pay[name]
        }
        frame = pd.DataFrame(
            {
                "person_id": range(len(pay)),
                "year": year,
                "age": year - 1965,
                "sex": "female",
                "weight": 1.0,
            }
        )
        # Whoever the pay model doesn't know goes through this adapter.
        adapter = earnings_domain.EarningsDomainAdapter(_RecordedPay(recorded))
        slices.append(adapter.materialize_initial_frame(frame))
    ledger = ledgers.build_revenue_ledger(
        SimpleNamespace(slices=tuple(slices), draw_index=0),
        feed.report_parameters(params, percents, 0),
    )
    count = case["expected"]["person_years_2015_to_2022"]
    assert feed.near(
        {
            "known": sum(
                row.unweighted_person_year_count for row in ledger.annual_rows
            ),
            "missing": ledger.diagnostics[
                "projection_rows_missing_earnings_unweighted"
            ],
            "pay": round(
                math.fsum(
                    row.weighted_taxable_payroll for row in ledger.annual_rows
                ),
                2,
            ),
        },
        {
            "known": count["known"],
            "missing": count["missing"],
            "pay": case["expected"]["known_taxable_pay"]["all"],
        },
    )


# -- 3.5 --------------------------------------------------------------------
def _recomputed(case, params, percents):
    """The first average and PIA, and what the later pay makes of them."""
    ((name, born, _, claims_in),) = case["people"]["rows"]
    assert (name, born, claims_in) == ("B", "1965-01-02", "2032-01")
    pay = _pay(params, 1, 1987, 2034)
    before = {year: amount for year, amount in pay.items() if year < 2032}
    average, first = _average_and_pia(before, 1965, params)
    results = recompute.recompute_sequence(
        recompute.RecomputationBasis(
            eligibility_year=2027,
            indexing_year=2025,
            computation_years=statutory_aime.benefit_computation_years(1965),
            bend_points=recompute.eligibility_bend_points(2027, params),
            entitlement_month=gross.YearMonth(2032, 1),
        ),
        dict.fromkeys(range(1951, 1987), 0) | feed.exact(pay),
        [2032, 2033, 2034],
        Fraction(str(first)),
        feed.from_1951(params, pay),
        feed.exact(percents),
    )
    return average, first, results


def _computations(case, params, percents):
    """The first PIA and each later one, with the increases since 2027."""
    average, first, results = _recomputed(case, params, percents)
    found = [(2031, average, Fraction(str(first)), "2032-01")]
    found += [
        (
            result.earnings_year,
            result.aime,
            result.eligibility_pia_in_force,
            str(result.effective_month),
        )
        for result in results
    ]

    def raised(level, year, month):
        when = gross.YearMonth(year, month)
        return gross.increase_by_colas(
            level, gross.applicable_cola_percents(2027, when, percents)
        )

    rows = [
        [through, mean, level, start, raised(level, int(start[:4]), 1)]
        for through, mean, level, start in found
    ]
    # The function raises the later amounts itself, and says to what.
    own = [result.decision.pia_in_force for result in results]
    assert feed.near(own, [row[-1] for row in rows[1:]])
    return rows, {int(row[3][:4]): row[2] for row in rows}, raised


@known("3.5a")
def test_later_pay_counts_from_the_next_january(case, check, table_t):
    params, percents = table_t
    points = params.bend_points(2027)
    assert feed.near(points, case["expected"]["bend_points"])
    got, levels, raised = _computations(case, params, percents)
    assert feed.near(got, case["expected"]["computations"]["rows"])
    expected = case["expected"]["by_year"]["rows"]
    by_year = []
    for year, *_ in expected:
        level = levels[min(year, max(levels))]
        usual, last = raised(level, year, 1), raised(level, year, 12)
        paid = 11 * feed.whole_dollars(usual) + feed.whole_dollars(last)
        by_year.append([year, usual, last, paid])
    assert feed.near(by_year, expected)


@known("3.5b")
def test_a_baselines_own_increases_or_a_refusal(case, check, table_t):
    params, percents = table_t
    # In percent the function takes this very call, so what it refuses
    # below can only be the fractions.
    assert _recomputed(case, params, percents)
    as_they_come = feed.fractions(percents).by_determination_year
    try:
        *_, results = _recomputed(case, params, as_they_come)
    except ValueError:
        return  # A refusal is right too, but only this function's own.
    _, *later = feed.rows(case["expected"]["computations"])
    assert feed.near(
        [result.decision.pia_in_force for result in results],
        [row["with_increases"] for row in later],
    )


@known("3.5c")
def test_the_first_award_leaves_out_pay_of_the_claim_year(
    case, check, table_t
):
    params, percents = table_t
    person = feed.Person(
        "B", "1965-01-02", _pay(params, 1, 1987, 2034), claims_in="2032-01"
    )
    award = feed.first_award(person, params, percents)
    expected = feed.rows(case["expected"]["computations"])[0]
    assert feed.near(
        award.monthly_benefit_at_award, expected["with_increases"]
    )


# -- 3.6 --------------------------------------------------------------------
@known("3.6a")
def test_average_of_pay_that_is_drawn(case, check, table_t):
    """One number for each person for life, from the stream that a run has."""
    params, _ = table_t
    count = case["size"]["use"]
    relative = np.exp(0.8 * feed.one_draw_each(count) - 0.32)
    got = {
        row["year"]: relative.mean() * params.nawi[row["year"]]
        for row in feed.rows(case["expected"]["by_year"])
    }
    expected, tolerance = (
        {
            row["year"]: row["average_pay"]
            for row in feed.rows(case[part]["by_year"])
        }
        for part in ("expected", "tolerance")
    )
    assert feed.near(got, expected, tolerance, case["size"]["divide_by"])


@known("3.6b")
def test_drawn_pay_above_the_maximum(case, check, table_t):
    params, _ = table_t
    draw = np.random.default_rng(0).standard_normal(case["people"]["count"])
    relative = np.exp(0.8 * draw - 0.32)
    got, expected, tolerance = {}, {}, {}
    names = ("average_taxable_pay", "percent_above_the_maximum")
    for row, allowed in zip(
        feed.rows(case["expected"]["by_year"]),
        feed.rows(case["tolerance"]["by_year"]),
        strict=True,
    ):
        year = row["year"]
        pay = relative * params.nawi[year]
        maximum = params.wage_base_for(year)
        found = np.minimum(pay, maximum).mean(), 100 * (pay > maximum).mean()
        got[year] = dict(zip(names, found, strict=True))
        expected[year] = {name: row[name] for name in names}
        tolerance[year] = {name: allowed[name] for name in names}
    assert feed.near(got, expected, tolerance, case["size"]["divide_by"])


# -- 3.7 --------------------------------------------------------------------
def _cohorts(params, name):
    """Each cohort's PIA, and the rule that the case gives for it."""
    times = {"H": 0.5, "A": 1, "D": 2}[name]
    got, rule = {}, {}
    for born in range(1965, 1999):
        pay = _pay(params, times, born + 22, born + 61)
        got[born] = _average_and_pia(pay, born, params)[1]
        wage = params.nawi[born + 60]
        years = 34 + params.nawi[born + 61] / wage
        rule[born] = wage * (
            0.0295365 + 0.30 * years / 420
            if name == "D"
            else 0.0106755 + 0.32 * times * years / 420
        )
    return got, rule


def _compare_3_7(case, params, name, first=1965):
    key = "D" if name == "D" else "H and A"
    below, above = case["tolerance"]["below_and_above_the_rule"][key]
    got, rule = _cohorts(params, name)
    middle, half = (above - below) / 2, (above + below) / 2
    return feed.near(
        {born: got[born] for born in got if born >= first},
        {born: rule[born] + middle for born in rule if born >= first},
        half,
    )


@known("3.7a")
def test_every_cohort_gets_the_same_share(case, check, table_t, trustees):
    params, _ = table_t
    for name in ("H", "A"):
        assert _compare_3_7(case, params, name)
        got, _ = _cohorts(params, name)
        samples = {
            row["born"]: row[name]
            for row in feed.rows(case["expected"]["samples_on_T"])
        }
        assert feed.near({born: got[born] for born in samples}, samples)
    assert _compare_3_7(case, trustees, "H")


@known("3.7b")
def test_the_share_of_the_well_paid(case, check, table_t):
    params, _ = table_t
    assert _compare_3_7(case, params, "D", first=1973)
    got, _ = _cohorts(params, "D")
    samples = {
        row["born"]: row["D"]
        for row in feed.rows(case["expected"]["samples_on_T"])
        if row["born"] >= 1973
    }
    assert feed.near({born: got[born] for born in samples}, samples)


# -- 3.8 --------------------------------------------------------------------
def _case_3_8(case, params, names):
    assert set(PAY_3_8) == {row[0] for row in case["people"]["rows"]}
    got = {
        name: _average_and_pia(_spells(params, PAY_3_8[name]), 1998, params)
        for name in names
    }
    expected = case["expected"]
    return feed.near(
        got,
        {
            name: (expected["average"][name], expected["pia_2060"][name])
            for name in names
        },
    )


@known("3.8a")
def test_short_and_uneven_careers(case, check, table_t):
    assert _case_3_8(case, table_t[0], check["only"])


@known("3.8b")
def test_pay_before_22_counts_in_the_formula(case, check, table_t):
    assert _case_3_8(case, table_t[0], check["only"])


@known("3.8c")
def test_pay_before_22_counts_in_the_projection(case, check, table_t):
    params, percents = table_t
    pay = _spells(params, PAY_3_8["F"])
    person = feed.Person("F", "1998-01-02", pay, claims_in="2060-01")
    award = feed.first_award(person, params, percents)
    assert feed.near(
        (award.aime, award.eligibility_pia),
        (
            case["expected"]["average"]["F"],
            case["expected"]["pia_2060"]["F"],
        ),
    )


@known("3.8d")
def test_somebody_without_forty_quarters_gets_no_benefit(case, check, table_t):
    params, percents = table_t
    pay = _spells(params, PAY_3_8["Q"])
    person = feed.Person("Q", "1998-01-02", pay, claims_in="2060-01")
    answer = feed.yearly_reader([person], 2060, params, percents)
    assert feed.near(answer.monthly("Q"), 0)


# -- 3.9 --------------------------------------------------------------------
@known("3.9a")
def test_the_maximum_stands_still_without_an_increase(case, check):
    tables = case["tables"]
    # The baseline has the increases, but today nothing looks at them for
    # the maximum. That's a part of what the check waits for.
    index, maximum, percents = _table_t(
        index={2031: tables["wage_index_2031"]},
        years_without_an_increase=[tables["no_increase_determined_in"]],
    )
    params = feed.parameters(index, maximum, percents)
    published = case["expected"]["with_the_published_index"]
    assert feed.near(
        {year: params.wage_base_for(int(year)) for year in published},
        published,
    )
    expected = {
        row["year"]: row["maximum"]
        for row in feed.rows(case["expected"]["maximum"])
    }
    taxed = benefits.creditable_history(
        dict.fromkeys(range(2027, 2037), 400_000), params
    )
    assert feed.near(
        {year: params.wage_base_for(year) for year in expected}
        | {"sum": math.fsum(taxed.values())},
        expected | {"sum": case["expected"]["taxable_pay_2027_to_2036"]},
    )


# -- 3.10 -------------------------------------------------------------------
#: What ends the count of years for each person of case 3.10.
EVENTS = {
    "R": {},
    "Z": {"disability_year": 2035},
    "X": {"death_year": 2035},
    "Y": {"disability_year": 2035},
    "V": {"death_year": 2035},
}


def _people_3_10(case, params):
    columns = ("id", "born", "event", "pay_of_AWI_from", "to")
    return {
        row["id"]: (
            row["born"],
            _pay(params, 1, row["pay_of_AWI_from"], row["to"]),
        )
        for row in feed.rows(case["people"], *columns)
    }


@known("3.10a")
def test_disabled_dead_and_62_in_the_same_year(case, check, table_t):
    params, percents = table_t
    got = {"years_that_count": {}, "average": {}, "pia_2035": {}}
    for name, (born, pay) in _people_3_10(case, params).items():
        birth, event = feed.year_and_month(born)[0], EVENTS[name]
        average, amount = _average_and_pia(pay, birth, params, 2035, **event)
        years = statutory_aime.benefit_computation_years(birth, **event)
        got["years_that_count"][name] = years
        got["average"][name] = average
        got["pia_2035"][name] = amount
    got["bend_points_2035"] = params.bend_points(2035)
    expected = case["expected"]
    assert feed.near(got, {name: expected[name] for name in got})
    for row in feed.rows(expected["pia_in_january"]):
        level = Fraction(str(got["pia_2035"][row.pop("id")]))
        raised = {
            year: gross.increase_by_colas(
                level,
                gross.applicable_cola_percents(
                    2035, gross.YearMonth(year, 1), percents
                ),
            )
            for year in row
        }
        assert feed.near(raised, row)


@known("3.10b")
def test_short_records_in_the_projection(case, check, table_t):
    """The dead worker's PIA shows in the benefit of a widow of 67.

    She is added here, has no pay and no reduction, and gets the PIA.
    """
    params, percents = table_t
    people = []
    for name, (born, pay) in _people_3_10(case, params).items():
        if "disability_year" in EVENTS[name]:
            people.append(
                feed.Person(name, born, pay, disabled_from="2035-01")
            )
        elif "death_year" in EVENTS[name]:
            people.append(feed.Person(name, born, pay, dies_in="2035-01"))
            people.append(
                feed.Person(f"widow of {name}", "1968-01-02", spouse=name)
            )
    answer = feed.yearly_reader(people, 2035, params, percents)
    got = {
        name: answer.monthly(name) + answer.monthly(f"widow of {name}")
        for name in "ZXYV"
    }
    expected = case["expected"]["pia_2035"]
    assert feed.near(got, {name: expected[name] for name in got})


test_the_rest = known.the_rest()
