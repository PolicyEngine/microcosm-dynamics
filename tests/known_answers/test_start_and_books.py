"""People in payment at the start, the funds and the books."""

from datetime import date
from fractions import Fraction

import numpy as np
import pandas as pd
import pytest

from populace_dynamics.engine.loop import PeriodContext
from populace_dynamics.ss import benefits, statutory_aime
from populace_dynamics.starting_stock import assembly, claim_age, pia
from populace_dynamics.track_b import arf, ret_ledger, ret_params
from populace_dynamics.track_b import gross_benefits as gross
from populace_dynamics.trust_fund_accounts import (
    AnnualFlow,
    AnnualRate,
    account_funds,
)
from tests.known_answers import feed

known = feed.known("start_and_books.json")

SHARED = known.shared
ALL_YEAR = frozenset(range(1, 13))


@pytest.fixture(scope="module")
def params():
    """A flat wage average that gives nearly the shared benefit formula."""
    formula = known.cases["6.6"]["tables"]
    average = formula["if_only_the_wage_average_can_be_handed_in"]
    published = feed.known("pay.json").shared["table_T"]
    index = published["wage_index_published"]["1977"]
    return feed.parameters(
        {"1977": index, "1978 and later": average}, SHARED["taxable_maximum"]
    )


@pytest.fixture(scope="module")
def percents():
    return feed.increases(SHARED["increases_percent_by_december"], before=0)


# -- The starting stock -----------------------------------------------------
def _in_payment(people, params, first_claims):
    """The stock for 2027 from invented rows of the survey's person table.

    ``first_claims`` has the year in which somebody of a sex claimed, and
    the age, so that the stock draws the age that the case has.
    """
    frame = pd.DataFrame(people)
    components = ("retirement", "disability", "survivors", "dependents")
    filled = {f"social_security_{name}": 0.0 for name in components}
    filled |= {"cps_ss_reason_1": 0, "cps_ss_reason_2": 0}
    for column, value in filled.items():
        if column not in frame:
            frame[column] = value
        frame[column] = frame[column].fillna(value)
    frame = frame.assign(
        person_id=range(1, len(frame) + 1),
        household_id=range(1, len(frame) + 1),
        employment_income=0.0,
        self_employment_income=0.0,
        age=2027 - frame["birth_year"],
        age_top_code="none",
        is_female=frame["sex"] == "female",
        source_year=2027,
        spouse_person_id=pd.array([pd.NA] * len(frame), dtype="Int64"),
        person_weight=1.0,
        cps_ss_reason_1=frame["cps_ss_reason_1"].astype("int64"),
        cps_ss_reason_2=frame["cps_ss_reason_2"].astype("int64"),
    )

    def awards(sex, year):
        # One award with each outcome of the age: they differ by months.
        return {
            outcome: int((sex, year, int(outcome[:2])) in first_claims)
            for outcome in claim_age.CLAIM_OUTCOMES
        }

    limits = SHARED["earnings_test_limits"]

    stock = assembly.assemble_starting_stock(
        frame,
        payment_year=2027,
        # The amounts are those of December 2026, so nothing is taken off.
        cola_rates=dict.fromkeys(range(2000, 2027), 0),
        params=params,
        award_counts=claim_age.AwardCounts(awards),
        age_shares=lambda code, sex: {},
        earnings_test_limits={
            2027: (
                limits["below_the_year_of_full_age"],
                limits["year_of_full_age"],
            )
        },
        seed=0,
    ).persons
    return stock.assign(sex=frame["sex"], name=frame.get("name"))


def _new_claims(stock, shares):
    """How many people of the stock the claiming step lets claim in 2027."""
    step = feed.claiming_step(dict.fromkeys(("female", "male"), shares), 2027)
    # Everybody in payment here who may be asked was born on a 15th. The
    # month can't matter: they're all past 62 before the year begins.
    after = step(
        stock.assign(year=2027, birth_month=1, birth_day=15),
        PeriodContext(period_index=1, year=2027, draw_index=0, metadata={}),
        np.random.default_rng(0),
    )
    return int((after["claimed"] & (after["claim_year"] == 2027)).sum())


# -- 6.1 --------------------------------------------------------------------
COLUMNS_6_1 = (
    "name",
    "born",
    "sex",
    "in_payment_since",
    "kind",
    "pia",
    "factor",
    "amount_for_december_2026",
    "pay_record_in_the_file",
)


@known("6.1a")
def test_increases_go_on_once_by_payment_year(case, check, percents):
    """A payment year holds December of the year before to November."""
    rates = feed.fractions(percents)
    people = feed.rows(case["people"], *COLUMNS_6_1)

    def amounts(month):
        year, number = feed.year_and_month(month)
        return {
            row["name"]: pia.benefit_from_pia(
                row["pia"],
                cola_rates=rates,
                eligibility_year=2027,
                payment_year=year + (number == 12),
                claim_factor=row["factor"],
                statutory_rounding=True,
            )
            for row in people
        }

    # The increase of December 2026 is in the amounts of the file already.
    given = {row["name"]: row["amount_for_december_2026"] for row in people}
    assert feed.near(amounts("2027-01"), given)
    for row in feed.rows(case["expected"]["a_month"]):
        for month in feed.months(row["from"], row["to"]):
            got = amounts(month)
            assert feed.near(got, {name: row[name] for name in got}, at=month)
            assert feed.near(sum(got.values()), row["together"], at=month)
    due, paid = {}, {}
    for year in case["expected"]["due"]:
        months = feed.months_of(int(year))
        late = feed.months(f"{int(year) - 1}-12", f"{year}-11")
        due[year] = sum(sum(amounts(month).values()) for month in months)
        paid[year] = sum(sum(amounts(month).values()) for month in late)
    assert feed.near(due, case["expected"]["due"])
    late = case["expected"]["paid_if_each_month_is_paid_in_the_next"]
    assert feed.near(paid, late)


@known("6.1b")
def test_nobody_in_payment_claims_again(case, check, params):
    column = {
        "retired worker": "social_security_retirement",
        "disabled worker": "social_security_disability",
        "widow; the late husband isn't in the file": (
            "social_security_survivors"
        ),
    }
    people, first_claims = [], set()
    for row in feed.rows(case["people"], *COLUMNS_6_1):
        born = feed.year_and_month(row["born"])[0]
        since = feed.year_and_month(row["in_payment_since"])[0]
        first_claims.add((row["sex"], since, since - born))
        people.append(
            {
                "name": row["name"],
                "sex": row["sex"],
                "birth_year": born,
                column[row["kind"]]: 12 * row["amount_for_december_2026"],
            }
        )
    stock = _in_payment(people, params, first_claims)
    got = _new_claims(stock, {67: 1.0})
    assert feed.near(got, case["expected"]["new_claims_2027_to_2030"])


# -- 6.2 and 6.5: the earnings test -----------------------------------------
def _limits():
    """The shared limits for each year, in the module's own table."""
    limits = SHARED["earnings_test_limits"]
    source = ret_params.SourcePin(
        "https://example.org/invented", "2026-01-01T00:00:00Z", "0" * 64
    )

    def value(number):
        return ret_params.ParameterValue(
            Fraction(number), "projected", (source,)
        )

    # The module takes these two rates and refuses any other.
    rates = value(Fraction(1, 2)), value(Fraction(1, 3))
    return ret_params.RETParameters(
        {
            year: ret_params.RETYear(
                year,
                value(limits["below_the_year_of_full_age"]),
                value(limits["year_of_full_age"]),
                *rates,
                vintage="invented",
            )
            for year in range(2027, 2032)
        },
        "0" * 64,
    )


def _claimant(name, kind, amount, full, year, full_age_in, pay=0, **facts):
    """One person's year. ``full`` is the benefit before a reduction."""
    full_year, month = feed.year_and_month(full_age_in)
    age = None if full_year > year else 0 if full_year < year else month
    return ret_ledger.RETBeneficiary(
        name,
        benefit_types=(kind,) * 12,
        entitled_months=ALL_YEAR,
        gross_rates=(Fraction(amount),) * 12,
        original_rates=(Fraction(full),) * 12,
        earnings=ret_ledger.WorkEarnings(wages=(Fraction(pay, 12),) * 12),
        fra_month=age,
        **facts,
    )


def _year(ledger, name):
    """What is withheld and paid by month, and the months it touches."""
    months = ledger.for_beneficiary(name)
    return (
        [month.deduction for month in months],
        [month.payment for month in months],
        ledger.crediting_months.get(name, frozenset()),
    )


def _given_back(kind, born, since, full, touched, full_age_in, params):
    """The benefit from full age on, without the months that were touched."""
    first = gross.YearMonth(*feed.year_and_month(since))
    result = arf.apply_arf(
        arf.ARFClaim(
            kind=kind,
            birth_date=date.fromisoformat(born),
            first_reduction_month=first,
            unreduced_benefit=Fraction(full),
            full_work_deduction_months=frozenset(
                gross.YearMonth(*month) for month in touched
            ),
        ),
        payment_month=gross.YearMonth(*feed.year_and_month(full_age_in)),
        params=params,
    )
    assert str(result.fra_month) == full_age_in
    return result.whole_dollar_benefit


@known("6.2a")
def test_the_earnings_test_and_the_months_given_back(case, check, params):
    limits = _limits()
    years = [row["year"] for row in feed.rows(case["expected"]["by_year"])]
    got = {year: {"year": year, "withheld": 0, "paid": 0} for year in years}
    later = {}
    columns = ("name", "sex", "born", "full_age_in", "in_payment_since")
    columns += ("pia", "amount", "months_withheld_before")
    for row in feed.rows(case["people"], *columns, *map(str, years)):
        name, full_age_in = row["name"], row["full_age_in"]
        full_year, full_month = feed.year_and_month(full_age_in)
        since = feed.year_and_month(row["in_payment_since"])[0]
        touched = {
            (since, month)
            for month in range(1, row["months_withheld_before"] + 1)
        }
        amount = row["amount"]
        for year in years:
            kind = ret_ledger.BenefitType.RIB
            person = _claimant(
                name,
                kind,
                amount,
                row["pia"],
                year,
                full_age_in,
                pay=row[str(year)],
            )
            ledger = ret_ledger.apply_ret_year(
                ret_ledger.RecordYear(year, name, beneficiaries=(person,)),
                limits,
            )
            withheld, paid, months = _year(ledger, name)
            touched |= {(year, month) for month in months}
            if year == full_year:
                amount = _given_back(
                    arf.ARFBenefitKind.RIB,
                    row["born"],
                    row["in_payment_since"],
                    row["pia"],
                    touched,
                    full_age_in,
                    params,
                )
                assert not any(withheld[full_month - 1 :])
                rest = [amount] * (13 - full_month)
                paid = paid[: full_month - 1] + rest
                later[name] = amount
            got[year][f"{name} withheld"] = sum(withheld)
            got[year][f"{name} paid"] = sum(paid)
            got[year]["withheld"] += sum(withheld)
            got[year]["paid"] += sum(paid)
    expected = {
        row["year"]: row for row in feed.rows(case["expected"]["by_year"])
    }
    assert feed.near(got, expected)
    assert feed.near(later, case["expected"]["a_month_from_full_age"])


@known("6.2b")
def test_somebody_who_received_nothing_is_still_in_payment(
    case, check, params
):
    (row,) = (r for r in feed.rows(case["people"]) if r["name"] == "Bea")
    # Bea reports retirement as her reason, and an amount of 0.
    bea = {
        "name": "Bea",
        "sex": row["sex"],
        "birth_year": feed.year_and_month(row["born"])[0],
        "social_security_retirement": 0.0,
        "cps_ss_reason_1": 1,
    }
    stock = _in_payment([bea], params, {("female", 2026, 63)})
    assert stock.loc[0, "worker_type"] == "retired_worker"


@known("6.5a")
def test_whose_benefit_a_charge_takes(case, check, params):
    limits = _limits()
    people = {row["name"]: row for row in feed.rows(case["people"])}
    kinds = ret_ledger.BenefitType
    # A wife's benefit before the reduction is half of the worker's PIA.
    records = {
        "Hal": {
            "Hal": (kinds.RIB, 2_000, {}),
            "Ida": (kinds.SPOUSE, 1_000, {}),
            "Gail": (
                kinds.DIVORCED_SPOUSE,
                1_000,
                {"divorced_months": ALL_YEAR},
            ),
        },
        "Jo": {
            "Jo": (kinds.RIB, 2_000, {}),
            "Kay": (kinds.SPOUSE, 1_000, {}),
        },
    }
    back = {"Hal": arf.ARFBenefitKind.RIB, "Kay": arf.ARFBenefitKind.SPOUSE}
    amount = {
        name: row["a_month_in_december_2026"] for name, row in people.items()
    }
    touched = {name: set() for name in people}
    withheld, paid = {}, {}
    for year in range(2027, 2032):
        for worker, members in records.items():
            ledger = ret_ledger.apply_ret_year(
                ret_ledger.RecordYear(
                    year,
                    worker,
                    beneficiaries=tuple(
                        _claimant(
                            name,
                            kind,
                            amount[name],
                            full,
                            year,
                            people[name]["full_age_in"],
                            pay=people[name]["pay_2027"] * (year == 2027),
                            **facts,
                        )
                        for name, (kind, full, facts) in members.items()
                    ),
                ),
                limits,
            )
            for name, (_, full, _) in members.items():
                row = people[name]
                taken, months, hit = _year(ledger, name)
                touched[name] |= {(year, month) for month in hit}
                full_age = feed.year_and_month(row["full_age_in"])
                if name in back and year == full_age[0]:
                    amount[name] = _given_back(
                        back[name],
                        row["born"],
                        row["in_payment_since"],
                        full,
                        touched[name],
                        row["full_age_in"],
                        params,
                    )
                    rest = [amount[name]] * (13 - full_age[1])
                    months = months[: full_age[1] - 1] + rest
                withheld[name, year] = sum(taken)
                paid[name, year] = sum(months)
    got = {}
    for name in people:
        assert paid[name, 2028] == paid[name, 2029]
        got[name] = [
            withheld[name, 2027],
            paid[name, 2027],
            paid[name, 2028],
            amount[name],
            paid[name, 2030],
            paid[name, 2031],
        ]
    together = [sum(column) for column in zip(*got.values(), strict=True)]
    # The table has no sum of the monthly amounts.
    got["all"] = [*together[:3], None, *together[4:]]
    expected = {
        row[0]: row[1:] for row in case["expected"]["by_person"]["rows"]
    }
    assert feed.near(got, expected)
    assert feed.near(
        together[0] + together[1],
        case["expected"]["due_2027_before_the_test"],
    )


# -- 6.3 and 6.5: homes by month and fund -----------------------------------
def _home(records, members):
    return {
        "records": {"columns": feed.RECORD, "rows": records},
        "beneficiaries": {"columns": feed.ROW, "rows": members},
    }


def _record(name, kind, first, last, pia_, year, born, average=None, early=0):
    return [
        name,
        kind,
        first,
        last,
        pia_,
        year,
        born,
        early,
        0,
        average,
        None,
    ]


def _member(name, record, role, first, last, early=0):
    return [name, record, role, first, last, early, None, None]


def _homes(case):
    """The six homes in months, from the case's people and its notes.

    A disabled worker's record ends with the month before full age, or
    before the month of death, and a retirement or survivor's record
    follows. "Since 2020" goes in as January of that year.
    """
    average = case["tables"]["average_monthly_pay_of_the_disabled_workers"]
    husband = case["tables"]["pia_of_the_late_husband"]
    father = case["tables"]["pia_of_the_late_father"]
    pay = {row["name"]: row["a_month"] for row in feed.rows(case["people"])}
    disabled, retired, dead = "disability", "retirement", "survivor"
    return {
        1: _home(
            [
                _record(
                    "Dan",
                    disabled,
                    "2020-01",
                    "2028-02",
                    pay["Dan"],
                    2020,
                    1961,
                    average,
                ),
                _record(
                    "Dan", retired, "2028-03", None, pay["Dan"], 2020, 1961
                ),
            ],
            [_member("Kim", "Dan", "child", "2020-01", None)],
        ),
        2: _home(
            [
                _record(
                    "Eli",
                    disabled,
                    "2019-01",
                    None,
                    pay["Eli"],
                    2019,
                    1975,
                    average,
                ),
                _record("Fay", retired, "2024-09", None, 500, 2020, 1958),
            ],
            [_member("Fay", "Eli", "spouse", "2024-09", None)],
        ),
        3: _home(
            [_record("husband", dead, "2024-01", None, husband, 2024, None)],
            [_member("Gwen", "husband", "disabled_widow", "2024-01", None)],
        ),
        4: _home(
            [_record("father", dead, "2024-01", None, father, 2024, None)],
            [_member("Hana", "father", "child", "2024-01", None)],
        ),
        5: _home(
            [_record("Ian", retired, "2016-05", None, pay["Ian"], 2012, 1950)],
            [],
        ),
        6: _home(
            [
                _record(
                    "Jon",
                    disabled,
                    "2020-01",
                    "2028-07",
                    pay["Jon"],
                    2020,
                    1970,
                    average,
                ),
                _record("Jon", dead, "2028-08", None, pay["Jon"], 2020, 1970),
            ],
            [_member("Lia", "Jon", "child", "2020-01", None)],
        ),
    }


def _by_fund(payments):
    """The disability fund pays on a disabled worker's record alone."""
    out = {"disability": 0, "old_age_and_survivors": 0}
    for payment in payments:
        disabled = payment.kind == "disability"
        fund = "disability" if disabled else "old_age_and_survivors"
        out[fund] += payment.dollars
    return out | {"together": sum(out.values())}


def _fund_month(homes, month, rules):
    return _by_fund(
        payment
        for home in homes.values()
        for payment in feed.family_month(home, month, rules)
    )


@pytest.fixture(scope="module")
def flat(params):
    """No increases, as in every case but 6.1, 6.6 and 6.7."""
    return feed.law(params, feed.increases({}, after=0))


@known("6.3a")
def test_which_fund_pays_month_by_month(case, check, flat):
    homes = _homes(case)
    given = {row["name"]: row for row in feed.rows(case["people"])}
    paid = {}
    for home in homes.values():
        for payment in feed.family_month(home, "2027-01", flat):
            paid.setdefault(payment.person, 0)
            paid[payment.person] += payment.dollars
    assert feed.near(paid, {name: given[name]["a_month"] for name in given})
    due = {}
    for row in feed.rows(case["expected"]["a_month"]):
        for month in feed.months(row["from"], row["to"]):
            got = _fund_month(homes, month, flat)
            assert feed.near(got, {name: row[name] for name in got}, at=month)
            year = due.setdefault(int(month[:4]), dict.fromkeys(got, 0))
            for name in got:
                year[name] += got[name]
    expected = {
        row.pop("year"): row for row in feed.rows(case["expected"]["due"])
    }
    assert feed.near(due, expected)
    months = feed.months("2027-12", "2028-11")
    late = [_fund_month(homes, month, flat) for month in months]
    assert feed.near(
        [sum(row[name] for row in late) for name in late[0]],
        case["expected"]["2028_if_each_month_is_paid_in_the_next"],
    )


@known("6.3b")
def test_homes_in_payment_before_the_start_with_the_guard(case, check, flat):
    homes = _homes(case)
    for number in (1, 2, 6):
        guards = {}
        for month in feed.months("2027-01", "2030-12"):
            got = feed.family_month(homes[number], month, flat, guards)
            assert got == feed.family_month(homes[number], month, flat), month


@known("6.3c")
def test_a_disabled_widow_is_no_disabled_worker(case, check, params):
    (row,) = (r for r in feed.rows(case["people"]) if r["name"] == "Gwen")
    # Her amount stands in the disability column. She gives two reasons:
    # disabled and widowed.
    gwen = {
        "name": "Gwen",
        "sex": row["sex"],
        "birth_year": feed.year_and_month(row["born"])[0],
        "social_security_disability": 12.0 * row["a_month"],
        "cps_ss_reason_1": 2,
        "cps_ss_reason_2": 3,
    }
    stock = _in_payment([gwen], params, set())
    assert stock.loc[0, "worker_type"] != "disabled_worker"
    assert pd.isna(stock.loc[0, "pia_in_payment_year"])


@known("6.5b")
def test_wives_in_payment_before_the_start_with_the_guard(case, check, flat):
    wives = {
        "Hal": _home(
            [
                _record(
                    "Hal",
                    "retirement",
                    "2026-05",
                    None,
                    2_000,
                    2025,
                    1963,
                    early=48,
                )
            ],
            [
                _member("Ida", "Hal", "spouse", "2026-05", None),
                _member("Gail", "Hal", "divorced_spouse", "2026-05", None),
            ],
        ),
        "Jo": _home(
            [_record("Jo", "retirement", "2024-09", None, 2_000, 2020, 1958)],
            [_member("Kay", "Jo", "spouse", "2026-05", None, early=48)],
        ),
    }
    amount = {
        row["name"]: row["a_month_in_december_2026"]
        for row in feed.rows(case["people"])
    }
    for family in wives.values():
        paid = feed.family_month(family, "2027-01", flat)
        assert all(amount[row.person] == row.dollars for row in paid)
    for family in wives.values():
        guards = {}
        for month in feed.months("2027-01", "2030-04"):
            got = feed.family_month(family, month, flat, guards)
            assert got == feed.family_month(family, month, flat), month


# -- 6.6 --------------------------------------------------------------------
PAY_YEARS_6_6 = {
    "Quin": (1989, 2023),
    "Rae": (1989, 2023),
    "Sol": (1990, 2024),
    "Uma": (1990, 2024),
}


def _pias(case, params, percents, rates):
    """Each person's PIA by month, from both functions.

    ``percents`` goes into the monthly one, ``rates`` into the yearly one.
    A refusal stands as None.
    """
    out = {"monthly": {}, "yearly": {}}
    turned = {row["name"]: row for row in feed.rows(case["people"])}
    for name, (first, last) in PAY_YEARS_6_6.items():
        born = feed.year_and_month(turned[name]["born"])[0]
        eligible = turned[name]["turns_62_in"]
        assert eligible == born + 62
        pay = dict.fromkeys(range(first, last + 1), 72_000)
        level = benefits.pia(
            statutory_aime.aime(pay, born, params), eligible, params
        )
        for month in feed.months("2026-12", "2030-12"):
            year, number = feed.year_and_month(month)
            if year < eligible:
                continue
            try:
                raised = gross.increase_by_colas(
                    Fraction(str(level)),
                    gross.applicable_cola_percents(
                        eligible, gross.YearMonth(year, number), percents
                    ),
                )
            except ValueError:
                raised = None
            out["monthly"][name, month] = raised
            try:
                factor = pia.cola_factor(
                    rates, eligible, year + (number == 12)
                )
            except ValueError:
                factor = None
            out["yearly"][name, month] = factor and level * factor
    return out


def _expected_pias(case):
    """The table's PIAs, from January of the year in which each is 62."""
    people = feed.rows(case["people"])
    out = {}
    for row in feed.rows(case["expected"]["pia_and_amount"]):
        for month in feed.months(row["from"], row["to"]):
            for person in people:
                name = person["name"]
                if int(month[:4]) >= person["turns_62_in"]:
                    out[name, month] = row[name][0]
    return out


@known("6.6a")
def test_both_functions_start_in_the_year_of_62(case, check, params, percents):
    got = _pias(case, params, percents, feed.fractions(percents))
    expected = _expected_pias(case)
    assert feed.near(got["monthly"], expected)
    assert feed.near(got["yearly"], expected)


@known("6.6b")
def test_one_table_of_increases_for_both(case, check, params, percents):
    expected = _expected_pias(case)
    as_they_come = feed.fractions(percents).by_determination_year
    for table in (percents, as_they_come):
        for found in _pias(case, params, table, table).values():
            # A refusal is right too.
            kept = {key: value for key, value in found.items() if value}
            assert feed.near(kept, {key: expected[key] for key in kept})


# -- 6.7 --------------------------------------------------------------------
@known("6.7a")
def test_the_laws_rounding_over_four_increases(case, check):
    factors = {"Wes": Fraction(38, 45), "Xena": Fraction(169, 240)}
    table = case["tables"]["increases_percent_by_december"]
    rates = feed.fractions(feed.increases(table))
    given = {row["name"]: row for row in feed.rows(case["people"])}
    due = {row.pop("name"): row for row in feed.rows(case["expected"]["due"])}
    for name, factor in factors.items():
        # Payment year 2027 has the amount of December 2026, and so on.
        got = {
            f"{year - 1}-12": pia.benefit_from_pia(
                given[name]["pia_for_december_2026"],
                cola_rates=rates,
                eligibility_year=2027,
                payment_year=year,
                claim_factor=factor,
                statutory_rounding=True,
            )
            for year in range(2027, 2032)
        }
        expected = {
            row["from"]: row["paid"]
            for row in feed.rows(case["expected"][name])
        }
        assert feed.near(got, expected)
        first = given[name]["amount_for_december_2026"]
        assert feed.near(got["2026-12"], first)
        sums = {
            year: 11 * got[f"{year - 1}-12"] + got[f"{year}-12"]
            for year in due[name]
        }
        assert feed.near(sums, due[name])


# -- 6.8 --------------------------------------------------------------------
@pytest.fixture(scope="module")
def six_in_ten_are_paid():
    """Case 6.8: who is in payment at the start, and the run."""
    case = known.cases["6.8"]
    (group,) = case["people"]["groups"]
    born = feed.year_and_month("1962-01-15")[0]
    assert group["born"] == "15 January 1962"
    since = [
        int(text.removeprefix("since "))
        for text, count in group["in_payment"].items()
        for _ in range(count)
    ]
    since += [None] * group["unclaimed"]
    assert len(since) == group["count"] == case["size"]["use"]
    start = feed.people(
        2026,
        {
            "sex": ["female", "male"] * (group["count"] // 2),
            "birth_year": [born] * group["count"],
            "claimed": [year is not None for year in since],
            "claim_age": [year and year - born for year in since],
            "claim_year": since,
        },
    )
    shares = {
        int(age): share
        for age, share in case["tables"]["claim_shares_percent"].items()
    }
    run = feed.closed_run(
        start,
        2030,
        claim_shares={"female": shares, "male": shares},
        birthday=(1, 15),
    )
    return start.loc[start["claimed"]].set_index("person_id"), run


@known("6.8a")
def test_the_others_claim_at_the_share_that_is_left(
    case, check, six_in_ten_are_paid
):
    _, run = six_in_ten_are_paid
    expected = case["expected"]["new_claims"]
    got = {year: len(run.new_claims(int(year))) for year in expected}
    assert feed.near(
        got,
        expected,
        case["tolerance"]["new_claims"],
        case["size"]["divide_by"],
    )
    assert sum(got.values()) == 4_000
    assert run.slices[2029]["claimed"].sum() == 10_000


@known("6.8b")
def test_thousands_in_payment_keep_their_claim_years(
    case, check, six_in_ten_are_paid
):
    before, run = six_in_ten_are_paid
    assert len(before) == 6_000
    for year in run.years:
        now = run.slices[year].set_index("person_id")["claim_year"]
        assert (now.loc[before.index] == before["claim_year"]).all()
        assert not run.new_claims(year)["person_id"].isin(before.index).any()
    assert run.changed_claims() == 0


@known("6.8c")
def test_thousands_in_payment_do_not_claim_again(case, check, params):
    (group,) = case["people"]["groups"]
    born = feed.year_and_month("1962-01-15")[0]
    assert group["born"] == "15 January 1962"
    people, first_claims = [], set()
    for text, count in group["in_payment"].items():
        since = int(text.removeprefix("since "))
        for sex in ("female", "male"):
            first_claims.add((sex, since, since - born))
            # The case names no amount, and none matters here.
            person = {
                "sex": sex,
                "birth_year": born,
                "social_security_retirement": 12_000.0,
            }
            people += [person] * (count // 2)
    stock = _in_payment(people, params, first_claims)
    shares = {
        int(age): share
        for age, share in case["tables"]["claim_shares_percent"].items()
    }
    assert len(stock) == 6_000
    # "The 6,000 make no new claim", in every run.
    assert feed.near(_new_claims(stock, shares), 0)


# -- 6.9 --------------------------------------------------------------------
@known("6.9a")
def test_ten_thousand_in_payment_with_ordinary_deaths(case, check):
    (group,) = case["people"]["groups"]
    assert group["born"] == "15 May 1950"
    born, count = 1950, group["count"]
    since = feed.year_and_month(group["in_payment_since"])[0]
    run = feed.closed_run(
        feed.people(
            2026,
            {
                "sex": ["female", "male"] * (count // 2),
                "birth_year": [born] * count,
                "claimed": [True] * count,
                "claim_age": [since - born] * count,
                "claim_year": [since] * count,
            },
        ),
        2030,
        deaths=feed.deaths_by(case["tables"]["q"]),
    )
    expected = case["expected"]["alive"]
    assert feed.near(
        {year: len(run.slices[int(year)]) for year in expected},
        expected,
        case["tolerance"]["alive"],
        case["size"]["divide_by"],
    )


# -- 6.10 -------------------------------------------------------------------
def _balances(case, flows):
    """Both funds at the end of each year, in dollars."""
    opening = 100 * case["tables"]["opening_balance_each_fund"]
    result = account_funds(
        [
            # Nobody in the case owes income tax on benefits.
            AnnualFlow(fund, year, 100 * into, 100 * paid, benefit_tax=0)
            for fund, by_year in flows.items()
            for year, (into, paid) in by_year.items()
        ],
        opening_reserves={"OASI": opening, "DI": opening},
        interest_rates=[
            AnnualRate(year, Fraction(case["tables"]["interest"]))
            for year in flows["DI"]
        ],
        interest_convention="opening_balance",
    )
    out = {}
    for row in result.rows:
        if row.path == "scheduled":
            out.setdefault(row.year, {})[row.fund] = row.closing_reserves / 100
    return out


@known("6.10a")
def test_two_funds_over_three_years(case, check):
    rows = feed.rows(case["expected"]["by_month_due"])
    flows = {
        "DI": {
            row["year"]: (row["into_disability"], row["paid_by_disability"])
            for row in rows
        },
        "OASI": {
            row["year"]: (row["into_old_age"], row["paid_by_old_age"])
            for row in rows
        },
    }
    got = {
        year: [funds["DI"], funds["OASI"], funds["DI"] + funds["OASI"]]
        for year, funds in _balances(case, flows).items()
    }
    ends = ("disability_at_the_end", "old_age_at_the_end", "both")
    assert feed.near(
        got, {row["year"]: [row[name] for name in ends] for row in rows}
    )
    # The other view: each month's benefits are paid in the next month.
    name = "2028_if_each_month_is_paid_in_the_next"
    disability, old_age, _ = known.cases["6.3"]["expected"][name]
    flows["DI"][2028] = flows["DI"][2028][0], disability
    flows["OASI"][2028] = flows["OASI"][2028][0], old_age
    late = case["expected"]["at_the_end_if_each_month_is_paid_in_the_next"]
    got = [
        [year, funds["DI"], funds["OASI"]]
        for year, funds in _balances(case, flows).items()
    ]
    assert feed.near(got, late["rows"])


@known("6.10b")
def test_ten_workers_pay_contributions(case, check, params):
    text = "ten born 15 May 1985, five women and five men, single, "
    text += "100,000 of pay in each of 2027, 2028 and 2029"
    assert case["people"]["workers"] == text
    rates = case["tables"]["rates_percent"]
    rows = feed.rows(case["expected"]["by_month_due"])
    got = feed.annual_payroll(
        [(10, 1, dict.fromkeys((row["year"] for row in rows), 100_000))],
        params.wage_base_for,
        sum(Fraction(str(rate)) for rate in rates.values()),
    )
    assert feed.near(
        {
            year: [row["taxable_payroll"], row["contributions"]]
            for year, row in got.items()
        },
        {
            row["year"]: [
                row["pay_taxed"],
                row["into_disability"] + row["into_old_age"],
            ]
            for row in rows
        },
    )


test_the_rest = known.the_rest()
