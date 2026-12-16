"""Owner lifetime RMD rules, without fitted parameters or population data.

Invariants: RMDs lie between zero and both the prior year-end balance
and the balance on the distribution date; the reciprocal divisor never
falls with age within a table except for the explicitly named, disputed
literal-CFR cell at owner 97/spouse 20; the IRS-publication reading
restores monotonicity there; applicable age never falls with birth year;
lifetime-exempt accounts always owe zero; an RMD is the float nearest the
exact quotient or balance; unsupported years, ages, account types,
unresolved choices and balances a float can't hold exactly raise.

Coverage: distribution years 2003 onward under the captured law, owner
ages 0--120, table owner ages 70--120 before 2022 (72--120 thereafter),
and Joint spouse ages 0--120. The functions compute an owner's ordinary
lifetime RMD. It is zero before the first distribution year, while
continued work postpones that year, for an exempt account and in a year
Congress waived. Otherwise it is the prior year-end balance divided by the
table's factor, up to the balance on the distribution date. The functions
take no input that would reveal a case where Treasury's rules set the
amount any other way, so callers must exclude every such case. We found
these in the regulations, and others may exist:

* beneficiaries' accounts, special pre-1987 403(b) balances, and any
  plan share a court split off for a former spouse or other payee in a
  qualified domestic relations order (26 CFR 1.401(a)(9)-8(d)(2); A-6(b)
  of TD 8987's version);
* an IRA for the year its owner dies, if the surviving spouse elects that
  year to treat it as their own. Treasury counts some contributions to the
  IRA as that election. For that year, the spouse owes only the unpaid part
  of the deceased owner's RMD on that IRA (26 CFR 1.408-8(c)(2) and (3);
  A-5 of TD 8987's version);
* any employee benefit that still follows a pre-1984 election under section
  242(b)(2) of the Tax Equity and Fiscal Responsibility Act. After the
  employee revokes one, callers exclude the benefit while the plan owes a
  catch-up distribution. A receiving plan may honor the election after a
  merger if the employee didn't choose the transfer and the plan accounts
  for the amount separately (26 CFR 1.401(a)(9)-8(h); A-13 to A-16 of TD
  8987's version);
* a governmental plan that follows its own reasonable, good-faith reading
  of section 401(a)(9) where that reading gives another amount (26 CFR
  1.401(a)(9)-1(a)(3); A-2(d) in the April 1, 2023 edition; and
  1.403(b)-6(e)(8) for a 403(b) contract in such a plan);
* DB annuities, QLACs, and any other contract or account whose amount
  depends on an annuity: a contract that already pays one, an account
  from which the owner bought one, and an account the owner elects to
  combine with one, even one bought with other money (26 CFR
  1.401(a)(9)-5(a)(5), 1.403(b)-6(e)(2) and 1.408-8(e)(1)(ii));
* plan accounts whose vested part fell short of an RMD, this year or
  earlier. Treasury limits that year's amount to the vested part and
  adds the shortfall to the next year's (26 CFR 1.401(a)(9)-5(g)(1);
  A-8 of TD 8987's version);
* any IRA, 403(b) contract or plan if, after the prior year-end and
  before the distribution, any of its balance moved to another IRA,
  403(b) contract or plan in a way Treasury doesn't count as a
  distribution. Such moves include transfers in kind, transfers between
  403(b) contracts under one plan, and plan mergers, spinoffs and
  consolidations. The owner must still take the amount figured on the
  balance before the transfer, including a first amount deferred to
  April 1 (26 CFR 1.401(a)(9)-7(c)(1) and (e), 1.403(b)-6(e)(2) and
  1.408-8(d)(4); A-3, A-5 and A-8 of TD 8987's versions). The function
  returns too little if the balance left falls short of that amount.

A pre-1987 balance keeps that status after a direct transfer to another
403(b) contract only if the receiving issuer keeps the required records. If
it doesn't, or if the owner rolls the balance over instead, callers include
the amount (26 CFR 1.403(b)-6(e)(6)(ii) and (iv)).

Callers pass one balance per call: one IRA's, one 403(b) contract's, or
an employee's combined balance under one other plan. Treasury requires a
separate calculation for each IRA and each 403(b) contract (26 CFR
1.408-8(e) and 1.403(b)-6(e)(7)), and combines an employee's accounts
under any other plan (1.401(a)(9)-5(b)(1); 1.401(a)(9)-8 A-2 of TD 8987).
The result belongs to the distribution year, even when the first payment
is deferred to April 1 of the following year. It does not add that deferred
payment to the following year's obligation. See the versioned research
note for the 2017--2023 holdout history and the unresolved 1959 cohort.

Sources: 26 USC 401(a)(9)(C), (I); SECURE Act section 114; SECURE 2.0
sections 107 and 325; 26 CFR 1.401(a)(9)-5 A-1(a) and A-4 (TD 8987) and
1.401(a)(9)-5(a)(1) and (c) (TD 10001); 26 CFR 1.401(a)(9)-9 (TD 8987 and
TD 9930).
"""

from __future__ import annotations

import calendar
import json
import math
import sys
from datetime import date
from enum import Enum
from fractions import Fraction
from functools import lru_cache
from pathlib import Path


class AccountType(str, Enum):
    """Ordinary owner-held DC accounts; inherited accounts are excluded."""

    TRADITIONAL_IRA = "traditional_ira"
    SIMPLE_IRA = "simple_ira"
    ROTH_IRA = "roth_ira"
    EMPLOYER_PLAN = "employer_plan"
    DESIGNATED_ROTH = "designated_roth"


class Birth1959Rule(str, Enum):
    """Unresolved overlap: proposed IRS interpretation and statutory rival."""

    IRS_PROPOSED_73 = "irs_proposed_73"
    STATUTORY_75 = "statutory_75"


class HistoricalJointTableReading(str, Enum):
    """Conflicting pre-2022 joint cell: CFR and IRS Publication 590."""

    CFR_LITERAL_60_3 = "cfr_literal_60_3"
    IRS_PUBLICATION_63_0 = "irs_publication_63_0"


def _integer(value: int, name: str, minimum: int, maximum: int) -> int:
    if type(value) is not int or not minimum <= value <= maximum:
        raise ValueError(f"{name} must be an integer in {minimum}..{maximum}")
    return value


def _flag(value: bool, name: str) -> None:
    if type(value) is not bool:
        raise ValueError(f"{name} must be bool")


def _balance(value: float, name: str) -> Fraction:
    """Check a plain int or float and return its value as a Fraction."""
    if type(value) is not int and type(value) is not float:
        raise ValueError(f"{name} must be a plain int or float")
    if not 0 <= value < math.inf:
        raise ValueError(f"{name} must be finite and nonnegative")
    if value > sys.float_info.max or float(value) != value:
        raise ValueError(f"{name} must convert to a float exactly")
    return Fraction(value)


def _dob(value: date) -> None:
    if type(value) is not date or not 1800 <= value.year <= 9878:
        raise ValueError("birth_date must be a date in 1800..9878")


def _add_months(value: date, months: int) -> date:
    year, month = divmod(value.year * 12 + value.month - 1 + months, 12)
    month += 1
    return date(
        year, month, min(value.day, calendar.monthrange(year, month)[1])
    )


def applicable_age(
    birth_date: date, *, birth1959: Birth1959Rule | str | None = None
) -> float:
    """Return 70.5, 72, 73 or 75; 1959 requires an explicit named reading.

    Current 26 CFR 1.401(a)(9)-2(b)(2)(v) remains reserved. Proposed
    REG-103529-23, 89 FR 58644 (2024), chooses 73. Neither choice here
    represents a final resolution of the statutory overlap.
    """
    _dob(birth_date)
    if birth1959 is not None:
        birth1959 = Birth1959Rule(birth1959)
    if birth_date < date(1949, 7, 1):
        return 70.5
    if birth_date.year <= 1950:
        return 72.0
    if birth_date.year <= 1958:
        return 73.0
    if birth_date.year == 1959:
        if birth1959 is None:
            raise ValueError("1959 birth requires an explicit Birth1959Rule")
        return 73.0 if birth1959 == Birth1959Rule.IRS_PROPOSED_73 else 75.0
    return 75.0


def lifetime_rmd_exempt(year: int, account_type: AccountType | str) -> bool:
    """Apply Roth IRA exemption and SECURE 2.0 section 325 from 2024."""
    _integer(year, "year", 2003, 9998)
    account = AccountType(account_type)
    if account == AccountType.DESIGNATED_ROTH and year < 2006:
        raise ValueError("designated Roth accounts begin in 2006")
    return account == AccountType.ROTH_IRA or (
        account == AccountType.DESIGNATED_ROTH and year >= 2024
    )


def required_beginning_date(
    birth_date: date,
    account_type: AccountType | str,
    *,
    retirement_year: int | None = None,
    still_working: bool = False,
    five_percent_owner: bool = False,
    plan_requires_age_start: bool = False,
    birth1959: Birth1959Rule | str | None = None,
    distribution_year: int = 2026,
) -> date | None:
    """Return statutory April 1, or None for exemption/continued work.

    Still working means with the employer maintaining this account, not
    another employer. A private employer plan may require an earlier age
    start; pass plan_requires_age_start=True when it does. The caller
    supplies five-percent-owner status for the statutory applicable year.
    Congress exempts governmental and church plans from that owner rule
    (IRC 401(a)(9)(C)(iv)), so pass five_percent_owner=False for them.
    """
    _dob(birth_date)
    for name, value in (
        ("still_working", still_working),
        ("five_percent_owner", five_percent_owner),
        ("plan_requires_age_start", plan_requires_age_start),
    ):
        _flag(value, name)
    if retirement_year is not None:
        _integer(retirement_year, "retirement_year", birth_date.year, 9998)
    if still_working and retirement_year is not None:
        raise ValueError("still_working conflicts with retirement_year")
    account = AccountType(account_type)
    exempt = lifetime_rmd_exempt(distribution_year, account)
    if birth1959 is not None:
        Birth1959Rule(birth1959)
    if exempt:
        return None
    age = applicable_age(birth_date, birth1959=birth1959)
    age_year = _add_months(birth_date, int(age * 12)).year
    employer = account in (
        AccountType.EMPLOYER_PLAN,
        AccountType.DESIGNATED_ROTH,
    )
    if employer and not five_percent_owner and not plan_requires_age_start:
        if still_working:
            return None
        if retirement_year is None:
            raise ValueError(
                "employer plan requires retirement_year or still_working"
            )
        age_year = max(age_year, retirement_year)
    return date(age_year + 1, 4, 1)


@lru_cache(maxsize=1)
def _tables() -> dict:
    path = (
        Path(__file__).resolve().parents[3]
        / "data/external/income_resources/retirement_rules_v1/rmd/parameters.json"
    )
    tables = json.loads(path.read_text())
    if tables.get("schema_version") != 1:
        raise ValueError("unsupported RMD parameter schema")
    return tables


def rmd_divisor(
    year: int,
    age: int,
    *,
    spouse_age: int | None = None,
    sole_spouse_beneficiary: bool = False,
    historical_joint_table_reading: (
        HistoricalJointTableReading | str | None
    ) = None,
) -> float:
    """Read the applicable Uniform or Joint and Last Survivor divisor.

    Ages are the ages attained on birthdays in the distribution year.
    Through 2024, Treasury uses the longer of the two periods for a sole
    spouse beneficiary (26 CFR 1.401(a)(9)-5 A-4(b)(1), TD 8987). From
    2025, it uses Joint when that spouse is more than ten years younger
    (1.401(a)(9)-5(c)(2)(i), TD 10001). The function applies one
    expression to both. In the tables from 2022, Joint never falls below
    Uniform for a spouse more than ten years younger. For any other
    spouse, Joint never exceeds Uniform in either edition.
    """
    _integer(year, "year", 2003, 9998)
    _integer(age, "age", 0, 120)
    _flag(sole_spouse_beneficiary, "sole_spouse_beneficiary")
    if spouse_age is not None:
        _integer(spouse_age, "spouse_age", 0, 120)
    if sole_spouse_beneficiary and spouse_age is None:
        raise ValueError("sole spouse beneficiary requires spouse_age")
    if historical_joint_table_reading is not None:
        historical_joint_table_reading = HistoricalJointTableReading(
            historical_joint_table_reading
        )
    minimum = 72 if year >= 2022 else 70
    if age < minimum:
        raise ValueError(
            f"covered owner table begins at age {minimum} for {year}"
        )
    table = _tables()["2022" if year >= 2022 else "2003"]
    uniform = table["uniform"][str(age)]
    if sole_spouse_beneficiary and age - spouse_age > 10:
        if year < 2022 and (age, spouse_age) == (97, 20):
            if historical_joint_table_reading is None:
                raise ValueError(
                    "disputed historical joint cell requires an explicit "
                    "HistoricalJointTableReading"
                )
            return _tables()["disputed_historical_joint_cell"][
                historical_joint_table_reading.value
            ]
        return max(uniform, table["joint"][str(age)][str(spouse_age)])
    return uniform


def required_minimum_distribution(
    prior_year_end_balance: float,
    age: int,
    year: int,
    account_type: AccountType | str,
    *,
    birth_date: date,
    distribution_date_balance: float,
    spouse_age: int | None = None,
    sole_spouse_beneficiary: bool = False,
    retirement_year: int | None = None,
    still_working: bool = False,
    five_percent_owner: bool = False,
    plan_requires_age_start: bool = False,
    birth1959: Birth1959Rule | str | None = None,
    historical_joint_table_reading: (
        HistoricalJointTableReading | str | None
    ) = None,
) -> float:
    """Return the float nearest the owner's exact obligation for the year.

    Before calling, exclude the cases the module docstring describes. This
    function takes no history of vesting, annuities, transfers, court
    orders, pre-1984 elections or a spouse's death, so for those cases it
    can return a wrong amount without an error.

    Treasury never lets the amount exceed the entire account balance on
    the date of the distribution (26 CFR 1.401(a)(9)-5(a)(1); A-1(a) of
    TD 8987's version). Pass that balance, measured just before the
    distribution, as distribution_date_balance. The function assumes the
    owner takes the year's amount in one distribution. When the owner
    waits until the following April 1 to take the first amount, pass the
    balance just before that payment. Compute the following year's
    amount separately.

    The function returns zero for 2009 and 2020, the years Congress
    waived. Congress also waived a first amount for 2019 that fell due by
    April 1, 2020, if the owner hadn't taken it before January 1, 2020
    (IRC 401(a)(9)(I)(ii)). The function takes no payment date, so it
    returns that amount as it stood before the waiver.
    """
    _integer(year, "year", 2003, 9998)
    _integer(age, "age", 0, 120)
    _dob(birth_date)
    if age != year - birth_date.year:
        raise ValueError(
            "age must equal birthday age in the distribution year"
        )
    prior = _balance(prior_year_end_balance, "prior_year_end_balance")
    available = _balance(
        distribution_date_balance, "distribution_date_balance"
    )
    # Validate even arguments that an exemption or waiver will render unused.
    _flag(sole_spouse_beneficiary, "sole_spouse_beneficiary")
    if spouse_age is not None:
        _integer(spouse_age, "spouse_age", 0, 120)
    if sole_spouse_beneficiary and spouse_age is None:
        raise ValueError("sole spouse beneficiary requires spouse_age")
    if historical_joint_table_reading is not None:
        HistoricalJointTableReading(historical_joint_table_reading)
    beginning = required_beginning_date(
        birth_date,
        account_type,
        retirement_year=retirement_year,
        still_working=still_working,
        five_percent_owner=five_percent_owner,
        plan_requires_age_start=plan_requires_age_start,
        birth1959=birth1959,
        distribution_year=year,
    )
    if beginning is None or year < beginning.year - 1 or year in (2009, 2020):
        return 0.0
    divisor = rmd_divisor(
        year,
        age,
        spouse_age=spouse_age,
        sole_spouse_beneficiary=sole_spouse_beneficiary,
        historical_joint_table_reading=historical_joint_table_reading,
    )
    # Both tables print tenths, which a float divisor only approximates.
    return float(min(prior / Fraction(str(divisor)), available))
