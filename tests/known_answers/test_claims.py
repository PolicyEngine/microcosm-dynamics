"""Claims, factors and first benefits, against known answers."""

import math
from fractions import Fraction

import pytest

from populace_dynamics import claiming
from populace_dynamics import scenario_benefits as sb
from populace_dynamics.baselines.claim_tables import claim_row_pmf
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
#: The last 31 December before the first projected year, as ``shared`` says.
START = 2026
SEXES = ("male", "female")


def _men_and_women(born, count, **columns):
    """So many men, then as many women, all born in one year."""
    sexes = [sex for sex in SEXES for _ in range(count)]
    return feed.people(
        START, {"sex": sexes, "birth_year": [born] * len(sexes), **columns}
    )


@pytest.fixture(scope="module")
def shares():
    """The share of each sex that claims at each age."""
    table = known.shared["claim_shares_percent"]
    return {
        sex: dict(zip(table["ages"], table[sex], strict=True)) for sex in SEXES
    }


# -- 2.1 --------------------------------------------------------------------
def _compare_groups(case, shares, names):
    """New claims by group, sex and year, each within its own band."""
    expected = case["expected"]
    count = case["size"]["use"]
    for name in names:
        group = expected["new_claims"][name]
        run = feed.closed_run(
            _men_and_women(group["born"], count),
            expected["years"][-1],
            claim_shares=shares,
        )
        for sex in SEXES:
            got = [
                int((run.new_claims(year)["sex"] == sex).sum())
                for year in expected["years"]
            ]
            at = f"{sex} {name}"
            assert feed.within(got, group[f"{sex}_bands"], at=at)
            assert sum(got) == expected["each_column_adds_up_to"]
        assert run.changed_claims() == expected["claims_twice"]


@known("2.1a")
def test_claims_of_people_whose_claim_ages_are_all_ahead(case, check, shares):
    _compare_groups(case, shares, ["A"])


@known("2.1b")
def test_claims_of_people_past_some_claim_ages(case, check, shares):
    _compare_groups(case, shares, ["B", "C"])


# -- 2.2 --------------------------------------------------------------------
@pytest.fixture(scope="module")
def twelve_birth_years(shares):
    """Case 2.2: who claimed before the start, and the run."""
    case = known.cases["2.2"]
    columns = {"birth_year": [], "claim_age": [], "claim_year": []}
    for group in case["people"]["groups"]:
        born = feed.year_and_month(group["born"].split()[-1] + "-01")[0]
        assert group["sex"] == "male"
        ages = []
        for age, share in shares["male"].items():
            if born + age <= START:
                ages += [age] * (group["count"] * share // 100)
        assert len(ages) == group["already_claimed"]
        rest = [None] * (group["count"] - len(ages))
        columns["birth_year"] += [born] * group["count"]
        columns["claim_age"] += ages + rest
        columns["claim_year"] += [born + age for age in ages] + rest
    columns["claimed"] = [age is not None for age in columns["claim_age"]]
    start = feed.people(START, columns | {"sex": "male"})
    return start, feed.closed_run(start, 2030, claim_shares=shares)


@known("2.2a")
def test_the_first_year_is_a_year_like_any_other(
    case, check, twelve_birth_years
):
    start, run = twelve_birth_years
    expected, tolerance = case["expected"], case["tolerance"]
    by_age = {int(age): n for age, n in expected["by_age"].items()}
    unclaimed = start.loc[~start["claimed"], "birth_year"].value_counts()
    totals = {}
    got, wanted, allowed = {}, {}, {}
    assert tolerance["by_age"].startswith("4.7 standard errors")
    for year in run.years:
        new = run.new_claims(year)
        totals[str(year)] = len(new)
        for age, number in by_age.items():
            key = f"{age} in {year}"
            left = int(unclaimed[year - age])
            chance = number / left
            got[key] = int((new["birth_year"] == year - age).sum())
            wanted[key] = number
            allowed[key] = 4.7 * math.sqrt(left * chance * (1 - chance))
    assert allowed["70 in 2027"] == tolerance["at_70_in_2027"]
    each = expected["new_claims_each_year_2027_to_2030"]
    assert feed.near(
        totals, dict.fromkeys(totals, each), tolerance["new_claims"]
    )
    assert feed.near(got, wanted, allowed)


@known("2.2b")
def test_people_who_claimed_before_keep_their_year(
    case, check, twelve_birth_years
):
    start, run = twelve_birth_years
    before = start.loc[start["claimed"]].set_index("person_id")["claim_year"]
    assert (
        len(before) == case["expected"]["claimed_before_keep_their_claim_year"]
    )
    for year in run.years:
        now = run.slices[year].set_index("person_id")["claim_year"]
        assert (now.loc[before.index] == before).all()
        assert not run.new_claims(year)["person_id"].isin(before.index).any()
    assert run.changed_claims() == 0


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
    got, by_claim_month = {}, {}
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
        if row["id"] not in paid_at_the_claim:
            # The age in the claim month itself. Number 15 claims 41 months
            # after full age and is paid for the 36 before 70.
            year, month = feed.year_and_month(row["claims_in"])
            by_claim_month[str(row["id"])] = claiming.benefit_factor(
                12 * year + month - 1 - birth, cohort, params
            )
    expected = {
        number: float(Fraction(factor))
        for number, factor in case["expected"]["factor_at_the_claim"].items()
    }
    assert feed.near(got, expected, case["tolerance"]["factor"])
    assert feed.near(
        by_claim_month,
        {number: expected[number] for number in by_claim_month},
        case["tolerance"]["factor"],
    )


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
        # The recomputation raises the amount itself, and says to what.
        own = later.decision.pia_in_force
        assert feed.near(own, out["pia_from_january_2028"])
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


# -- 2.6 --------------------------------------------------------------------
def _stop_and_end(case):
    """The last year before the stop, and the last year of all."""
    first, last = case["events"]["one_piece"]
    (begin, stop), (again, end) = case["events"]["two_pieces"]
    assert (begin, again, end) == (first, stop + 1, last)
    assert first == START + 1
    return stop, last


def _in_the_bands(runs):
    """The group's new claims by year against the men's bands of 2.1."""
    group = known.cases["2.1"]["expected"]["new_claims"]["A"]
    got = [len(run.new_claims(year)) for run in runs for year in run.years]
    return feed.within(got, group["male_bands"][: len(got)])


@pytest.fixture(scope="module")
def the_group(shares):
    """The group's people, and their run up to the stop."""
    case = known.cases["2.6"]
    assert case["people"]["group"] == "group A of 2.1, 10,000 men"
    start = feed.people(START, {"sex": "male", "birth_year": [1965] * 10_000})
    stop, _ = _stop_and_end(case)
    return start, feed.closed_run(start, stop, claim_shares=shares)


@known("2.6a")
def test_a_saved_claim_plan_gives_the_same_claims(
    case, check, shares, the_group
):
    start, begun = the_group
    _, last = _stop_and_end(case)
    whole = feed.closed_run(start, last, claim_shares=shares)
    again = feed.closed_run(feed.saved(begun), last, claim_shares=shares)
    assert _in_the_bands([whole])
    assert _in_the_bands([begun, again])
    one, two = (
        run.slices[last].set_index("person_id")["claim_year"].fillna(0)
        for run in (whole, again)
    )
    differ = int((one != two).sum())
    assert feed.near(
        differ, case["expected"]["difference_between_the_two_ways"]
    )


@known("2.6b")
def test_the_same_share_claims_when_the_plan_is_not_saved(
    case, check, shares, the_group
):
    """Without the plan the people may be others, but not their number."""
    _, begun = the_group
    _, last = _stop_and_end(case)
    left = feed.saved(begun, ["claim_age"])
    again = feed.closed_run(left, last, claim_shares=shares)
    assert _in_the_bands([begun, again])


@known("2.6c")
def test_the_same_people_die_after_a_restart(case, check):
    text = "ten thousand people of 60 with a death chance of 0.1 a year"
    assert check["compares"].startswith(text)
    every_age = {"sex": "both", "year": "all", "ages": [0, 120], "q": 0.1}
    stop, last = _stop_and_end(case)
    start = _men_and_women(START - 60, 5_000)
    deaths = feed.deaths_by([every_age])
    whole = feed.closed_run(start, last, deaths=deaths)
    begun = feed.closed_run(start, stop, deaths=deaths)
    again = feed.closed_run(feed.saved(begun), last, deaths=deaths)
    one, two = (
        {
            person: year
            for run in runs
            for year, log in run.deaths.items()
            for person in log["person_id"]
        }
        for runs in ([whole], [begun, again])
    )
    differ = sum(one.get(i) != two.get(i) for i in range(1, 10_001))
    assert feed.near(
        differ, case["expected"]["difference_between_the_two_ways"]
    )


# -- 2.8 --------------------------------------------------------------------
#: What ``known`` says of c and d, as far as a run has a place for it. It has
#: none for anybody's pay, so nothing tells it that b isn't insured.
KNOWN_2_8 = {
    "c": {"di_entitled": True, "di_award_year": 2020},
    "d": {"claimed": True, "claim_age": 63, "claim_year": 2025},
}


@pytest.fixture(scope="module")
def six_kinds():
    """Case 2.8: the kinds by person, and the run."""
    case = known.cases["2.8"]
    names = {"di_entitled": False, "claimed": False}
    names |= dict.fromkeys(("di_award_year", "claim_age", "claim_year"))
    columns = {name: [] for name in ("sex", "birth_year", *names)}
    kinds = []
    for row in feed.rows(
        case["people"], "id", "born", "sex", "known", "copies"
    ):
        told = names | KNOWN_2_8.get(row["id"], {})
        told["sex"] = row["sex"]
        told["birth_year"] = feed.year_and_month(row["born"])[0]
        for name, values in columns.items():
            values += [told[name]] * row["copies"]
        kinds += [row["id"]] * row["copies"]
    both = {
        int(age): share
        for age, share in case["tables"]["claim_shares"]["both"].items()
    }
    run = feed.closed_run(
        feed.people(START, columns),
        2035,
        deaths=feed.deaths_by(case["tables"]["q"]),
        claim_shares=dict.fromkeys(SEXES, both),
    )
    return dict(enumerate(kinds, 1)), run


def _by_kind(frame, kind_of):
    counts = frame["person_id"].map(kind_of).value_counts()
    return {kind: int(number) for kind, number in counts.items()}


@known("2.8a")
def test_who_claims_and_who_converts(case, check, six_kinds):
    kind_of, run = six_kinds
    expected = case["expected"]
    claims, conversions = {}, {}
    for year in run.years:
        new = run.new_claims(year)
        converted = new["di_converted"].astype(bool)
        claims[year] = _by_kind(new.loc[~converted], kind_of)
        # 2.8b looks at b.
        claims[year].pop("b", None)
        if converted.any():
            conversions[str(year)] = _by_kind(new.loc[converted], kind_of)
            assert set(new.loc[converted, "di_conversion_year"]) == {year}
    wanted = expected["new_claims"]
    assert claims == {
        year: wanted.get(str(year), wanted["after"]) for year in run.years
    }
    assert conversions == expected["conversions"]
    for alive in run.slices.values():
        in_payment = alive.loc[alive["person_id"].map(kind_of) == "d"]
        assert set(in_payment["claim_year"]) == {expected["claim_year_of_d"]}
    assert _by_kind(run.deaths[2027], kind_of) == {"e": 10}
    assert run.changed_claims() == 0


@known("2.8b")
def test_nobody_claims_without_40_quarters(case, check, six_kinds):
    kind_of, run = six_kinds
    assert "b" in case["expected"]["never_claim"]
    ever = sum(
        _by_kind(run.new_claims(year), kind_of).get("b", 0)
        for year in run.years
    )
    assert feed.near(ever, 0)


# -- 2.9 --------------------------------------------------------------------
@pytest.fixture(scope="module")
def published_shares():
    """The published row of 2025, as the claim table's reader takes it."""
    table = known.cases["2.9"]["tables"]["row_2025_percent"]
    out = {}
    for row in feed.rows(table):
        full_age = [row[f"66 {when}"] for when in ("before", "at", "after")]
        out[row["sex"]] = claim_row_pmf(
            {
                "age62": row["62"],
                "age63": row["63"],
                "age64": row["64"],
                "age65": row["65"],
                "age66": math.fsum(full_age),
                "age67_69": row["67 to 69"],
                "age70plus": row["70 and over"],
                "disability_conversion": row["conversion"],
            }
        )
    return out


def _span(text):
    """The first and the last of "67 to 69", or of "66"."""
    numbers = [int(part) for part in text.split(" to ")]
    return range(numbers[0], numbers[-1] + 1)


def _claims_2_9(run, sex, years):
    """Claims in a span of years. Who converts makes no claim."""
    return sum(
        int(((new["sex"] == sex) & ~new["di_converted"].astype(bool)).sum())
        for new in (run.new_claims(year) for year in years)
    )


@known("2.9a")
def test_the_published_row_comes_back(case, check, published_shares):
    count, born = case["size"]["use"], 1965
    group = case["people"]["groups"][0]
    expected = case["expected"]["new_claims"]["A"]
    disabled = []
    for sex in SEXES:
        number = group["disabled_at_the_start"][sex]
        disabled += [True] * number + [False] * (count - number)
    run = feed.closed_run(
        _men_and_women(born, count, di_entitled=disabled),
        born + 70,
        claim_shares=published_shares,
    )
    for sex in SEXES:
        got = [
            _claims_2_9(run, sex, [born + age for age in _span(ages)])
            for ages in expected["ages"]
        ]
        assert feed.within(got, expected[f"{sex}_bands"], at=sex)
    alive = run.slices[2032]
    converted = alive.loc[alive["di_converted"].astype(bool), "sex"]
    assert converted.value_counts().to_dict() == (
        expected["conversions_january_2032"]
    )


@known("2.9b")
def test_the_published_row_for_people_past_part_of_it(
    case, check, published_shares
):
    count = case["people"]["groups"][1]["count"]
    for name, born in (("B", 1963), ("C", 1960)):
        expected = case["expected"]["new_claims"][name]
        run = feed.closed_run(
            _men_and_women(born, count),
            born + 70,
            claim_shares=published_shares,
        )
        for sex in SEXES:
            got = [
                _claims_2_9(run, sex, _span(years))
                for years in expected["years"]
            ]
            at = f"{sex} {name}"
            assert feed.within(got, expected[f"{sex}_bands"], at=at)


# -- 2.10 -------------------------------------------------------------------
@known("2.10a")
def test_deaths_thin_out_the_claims(case, check, shares):
    (group,) = case["people"]["groups"]
    expected = case["expected"]
    run = feed.closed_run(
        feed.people(
            START,
            {"sex": group["sex"], "birth_year": [1965] * group["count"]},
        ),
        expected["years"][-1],
        deaths=feed.deaths_by(case["tables"]["q"]),
        claim_shares=shares,
    )
    bands = dict(zip(expected["years"], expected["bands"], strict=True))
    # A model in whole years can't say who claims in the year of deaths.
    del bands[2029]
    got = {year: len(run.new_claims(year)) for year in bands}
    assert feed.within(got, bands)
    for died, log in run.deaths.items():
        dead = set(log["person_id"])
        for year in run.years:
            if year >= died:
                assert dead.isdisjoint(run.new_claims(year)["person_id"])
    assert run.slices[2035]["claimed"].all()


test_the_rest = known.the_rest()
