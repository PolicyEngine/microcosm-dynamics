"""Claims, factors and first benefits, against known answers."""

from fractions import Fraction

import pytest

from populace_dynamics import claiming
from populace_dynamics import scenario_benefits as sb
from populace_dynamics.ss import benefits, statutory_aime
from populace_dynamics.track_b import gross_benefits as gross
from populace_dynamics.track_b import recompute
from tests.known_answers import feed

known = feed.known("claims.json")

COLUMNS_2_3 = (
    "id",
    "born",
    "full_age_reached_in",
    "claims_in",
    "months_before_or_after",
    "factor_at_the_claim",
    "later_factor_and_first_month",
)
COLUMNS_2_4 = (
    "id",
    "born",
    "pay_a_year",
    "years_with_pay",
    "claims_in",
    "months_before_or_after_full_age",
)


@pytest.fixture(scope="module")
def tables():
    """The tables for amounts, and the increases in percent."""
    given = known.shared["tables_for_amounts"]
    return (
        feed.parameters(given["wage_index"], given["taxable_maximum"]),
        feed.increases(
            given["increases_percent_by_december"],
            before=given["increases_before_2027"],
        ),
    )


def _cohort_and_birth_month(born):
    """Somebody born on the first of a month reaches an age the day before."""
    year, month = feed.year_and_month(born)
    count = 12 * year + month - 1
    if born.endswith("-01"):
        count -= 1
    return count // 12, count


@known("2.3a")
def test_the_factor_goes_by_months(case, check, tables):
    params, _ = tables
    # Credits for months of the claim year wait for January. The check
    # names the months that are paid at the claim for the four who wait.
    paid_at_the_claim = {12: 0, 13: 12, 17: 12, 19: 34}
    got = {}
    for row in feed.rows(case["people"], *COLUMNS_2_3):
        cohort, birth = _cohort_and_birth_month(row["born"])
        full_age = params.fra_months(cohort)
        year, month = feed.year_and_month(row["full_age_reached_in"])
        assert birth + full_age == 12 * year + month - 1
        counted = paid_at_the_claim.get(
            row["id"], row["months_before_or_after"]
        )
        got[str(row["id"])] = claiming.benefit_factor(
            full_age + counted, cohort, params
        )
    expected = {
        number: float(Fraction(factor))
        for number, factor in case["expected"]["factor_at_the_claim"].items()
    }
    assert feed.near(got, expected, case["tolerance"]["factor"])


def _yearly_factors(case, check):
    """Factors read off the yearly benefit of a PIA of $3,600.

    An invented pay record gives everybody that PIA. Every factor of the
    case times 3,600 is a whole amount, so no cut to a dime hides a part.
    """
    params = feed.parameters(
        {"1976": 1.0, "1977": 1.0, "1978 and later": 100.0}, 1_000_000
    )
    pia = 3600
    got = {}
    for row in feed.rows(case["people"], *COLUMNS_2_3):
        if row["id"] not in check["only"]:
            continue
        born = feed.year_and_month(row["born"])[0]
        person = feed.Person(
            "one",
            row["born"],
            pay=dict.fromkeys(range(born + 22, born + 62), 48_000),
            claims_in=row["claims_in"],
        )
        answer = feed.yearly_reader(
            [person],
            feed.year_and_month(row["claims_in"])[0],
            params,
            feed.increases({}, after=0),
        )
        got[str(row["id"])] = answer.monthly("one") / pia
    expected = {
        str(number): float(
            Fraction(case["expected"]["factor_at_the_claim"][str(number)])
        )
        for number in check["only"]
    }
    return feed.near(got, expected, case["tolerance"]["factor"])


@known("2.3b")
def test_the_yearly_factor_where_whole_years_give_the_same(case, check):
    assert _yearly_factors(case, check)


@known("2.3c")
def test_the_yearly_factor_where_months_matter(case, check):
    assert _yearly_factors(case, check)


def _pay_2_4(row):
    first, last = row["years_with_pay"]
    return dict.fromkeys(range(first, last + 1), row["pay_a_year"])


@known("2.4a")
def test_averages_pias_and_their_increases(case, check, tables):
    params, percents = tables
    average, amount = {}, {}
    for row in feed.rows(case["people"], *COLUMNS_2_4):
        born = feed.year_and_month(row["born"])[0]
        # D1 to D6 are the same person with six claims.
        name = row["id"][0]
        average[name] = statutory_aime.aime(_pay_2_4(row), born, params)
        amount[name] = benefits.pia(average[name], born + 62, params)
    expected = case["expected"]["average_and_pia"]
    got = {
        name: {"average": average[name], "pia": amount[name]}
        for name in average
    }
    assert feed.near(got, expected)
    by_december = case["expected"]["pia_of_D_from_december_of"]
    path = sb.increased_pia_path(
        eligibility_pia=amount["D"],
        eligibility_year=2027,
        cola=feed.fractions(percents),
        horizon_year=2036,
    )
    # The amount of a payment year holds the December before it.
    assert feed.near(
        {year: path[int(year) + 1] for year in by_december}, by_december
    )


def _first_months(case, check, tables):
    """The yearly benefit in the claim year, cut to whole dollars."""
    params, percents = tables
    got = {}
    for row in feed.rows(case["people"], *COLUMNS_2_4):
        if row["id"] not in check["only"]:
            continue
        person = feed.Person(
            row["id"], row["born"], _pay_2_4(row), row["claims_in"]
        )
        answer = feed.yearly_reader(
            [person],
            feed.year_and_month(row["claims_in"])[0],
            params,
            percents,
        )
        got[row["id"]] = feed.whole_dollars(answer.monthly(row["id"]))
    expected = {
        row["id"]: row["first_month"]
        for row in feed.rows(case["expected"]["first_amounts"])
        if row["id"] in check["only"]
    }
    return feed.near(got, expected)


@known("2.4b")
def test_first_amounts_where_whole_years_give_the_same(case, check, tables):
    assert _first_months(case, check, tables)


@known("2.4c")
def test_first_amount_after_half_a_year(case, check, tables):
    assert _first_months(case, check, tables)


#: The pay that case 2.5 describes in words.
PAY_2_5 = {
    "E": dict.fromkeys(range(1993, 2027), 48_000) | {2027: 90_000},
    "F": dict.fromkeys(range(1992, 2027), 48_000) | {2027: 30_000},
}


@known("2.5a")
def test_pay_in_the_claim_year_counts_from_the_next_january(
    case, check, tables
):
    params, percents = tables
    got = {}
    for row in feed.rows(case["people"], "id", "born", "pay", "claims_in"):
        born = feed.year_and_month(row["born"])[0]
        claim = feed.year_and_month(row["claims_in"])
        pay = PAY_2_5[row["id"]]
        before = {y: v for y, v in pay.items() if y < claim[0]}
        first = benefits.pia(
            statutory_aime.aime(before, born, params), born + 62, params
        )
        (later,) = recompute.recompute_sequence(
            recompute.RecomputationBasis(
                eligibility_year=born + 62,
                indexing_year=born + 60,
                computation_years=statutory_aime.benefit_computation_years(
                    born
                ),
                bend_points=recompute.eligibility_bend_points(
                    born + 62, params
                ),
                entitlement_month=gross.YearMonth(*claim),
            ),
            dict.fromkeys(range(1951, 2028), 0) | feed.exact(pay),
            [claim[0]],
            Fraction(str(first)),
            feed.from_1951(params, pay),
            feed.exact(percents),
        )
        assert str(later.effective_month) == "2028-01"

        def raised(level, month, eligible=born + 62):
            return gross.increase_by_colas(
                level,
                gross.applicable_cola_percents(
                    eligible, gross.YearMonth(*month), percents
                ),
            )

        # Both claim at full age, so the benefit is the PIA.
        level = {2027: Fraction(str(first))}
        level[2028] = later.eligibility_pia_in_force
        out = {"pia_2027": raised(level[2027], claim)}
        out["pia_from_january_2028"] = raised(level[2028], (2028, 1))
        for year, base in level.items():
            usual = feed.whole_dollars(raised(base, (year, 1)))
            last = feed.whole_dollars(raised(base, (year, 12)))
            out[f"january_to_november_{year}"] = usual
            out[f"december_{year}"] = last
            out[f"sum_{year}"] = 11 * usual + last
        got[row["id"]] = {
            name: out[name] for name in case["expected"][row["id"]]
        }
    assert feed.near(got, case["expected"])


@known("2.5b")
def test_the_first_award_leaves_out_pay_of_the_claim_year(case, check, tables):
    (row,) = (r for r in feed.rows(case["people"]) if r["id"] == "E")
    person = feed.Person(
        "E", row["born"], PAY_2_5["E"], claims_in=row["claims_in"]
    )
    award = feed.first_award(person, *tables)
    assert feed.near(
        feed.whole_dollars(award.monthly_benefit_at_award),
        case["expected"]["E"]["january_to_november_2027"],
    )


test_the_rest = known.the_rest()
