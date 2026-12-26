"""A record for everybody who is paid on an own record in December 2024.

The starting file knows what each person was paid. The payment rules of
:mod:`populace_dynamics.track_b.gross_benefits` start from something else: the
full benefit in the first year of eligibility, before any yearly increase, and
the months by which the claim came early or late. :func:`opening_records` goes
back from the one to the other, so that the rules give the file's amount
again.

An amount of the file is the benefit for November 2024, paid in December. So
it carries the increases up to December 2023. A month is 12 x year + month -
1, and an increase is a percent, filed under the year of its December, as in
:mod:`populace_dynamics.joined.run_calendar`.

Whoever has an own amount gets one row, in ``records`` or, if the rules can't
give the amount back, in ``file_amounts`` with the reason. There the file's
dollars go on, and ``worker_id`` is missing, because no record stands behind
them.

What isn't known is settled by three rules, each with a name. One gap has a
name too. ``OpeningRecords.counts`` lists all four: see the constants below.

One person whose months or amounts can't be right stops the tables. The
refusal has a name and a number of people. This is the opening, not a run.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Iterator, Mapping, Set
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date
from fractions import Fraction

import numpy as np
import pandas as pd

from populace_dynamics.claiming import months_early, months_late
from populace_dynamics.joined.run_calendar import (
    JoinedRunError,
    cohort_year,
    december_percents,
    exact_number,
    first_full_month,
    month_index,
    month_reached,
    percent,
    plain_int,
    year_month,
)
from populace_dynamics.joined.yearly_table import (
    ROSTER,
    TABLES,
    _check_columns,
    check_rows,
    check_year,
    empty_rows,
)
from populace_dynamics.ss.params import SSAParameters
from populace_dynamics.track_b.gross_benefits import (
    FamilyKind,
    InvalidFamilyInput,
    WorkerRecord,
    ceil_dime,
    increase_by_colas,
    own_monthly_benefit,
    record_state,
    statutory_rates,
    whole_dollars,
    worker_reduction_fraction,
)
from populace_dynamics.track_b.recompute import (
    eligibility_bend_points,
    exact_pia,
)

__all__ = [
    "ALL_CREDITS_AT_ONCE",
    "BEGAN_FIVE_MONTHS_BEFORE_AWARD",
    "DISABLED_OF_62_AND_OVER",
    "IN_PAYMENT_IS_FULLY_INSURED",
    "OpeningRecords",
    "average_pay_behind",
    "eligibility_amount",
    "most_below",
    "opening_records",
    "raised",
]

#: A period of disability began five months before the first month of
#: benefits, the shortest wait that 42 U.S.C. 423(c)(2) allows.
BEGAN_FIVE_MONTHS_BEFORE_AWARD = "BEGAN_FIVE_MONTHS_BEFORE_AWARD"
#: Every worker with a record is fully insured.
IN_PAYMENT_IS_FULLY_INSURED = "IN_PAYMENT_IS_FULLY_INSURED"
#: The file's factor holds all credits for a late claim, so the record has
#: them all from November 2024 on, also those earned in 2024 itself.
ALL_CREDITS_AT_ONCE = "ALL_CREDITS_AT_ONCE"
#: Not a rule but a gap: whoever claimed early and was found disabled later
#: has a cut for life, 42 U.S.C. 402(q)(2). The file doesn't say who, so these
#: disability records have none.
DISABLED_OF_62_AND_OVER = "DISABLED_OF_62_AND_OVER"

_START = 2024
_FILE_MONTH = month_index(_START, 11)
_AT_62 = 12 * 62
_WAITING_MONTHS = 5  # 42 U.S.C. 423(c)(2)
_FIRST_YEAR = 1983  # The payment rules know no earlier eligibility.
_FIRST_AWARD = month_index(1980, 7)  # Nor an earlier disability maximum.
_FACTOR_TOLERANCE = Fraction(1, 10**9)
#: The file's factor comes from ``starting_stock.pia``, which takes the law's
#: monthly rates as they are stored, rounded to eight decimals. That's off by
#: at most half a unit of the eighth, for each month early. 5/900 is stored
#: as 0.00555556 and 5/1200 as 0.00416667, both rounded up, so the factor can
#: only be too small: 0.79999984 for 36 months early instead of 0.8, and
#: 0.69999976 for 60 instead of 0.7. The 60 x 0.000000005 = 0.0000003 allowed
#: there are far below the 0.0041666... of one month early.
_RATE_ROUNDING = Fraction(5, 10**9)
#: Dollars this close are the same amount, as in the projection's table: only
#: a computer's division loses so little.
_AMOUNT_TOLERANCE = Fraction(1, 1_000_000)
#: Why an own amount gets no record, and what stops the whole run, each in
#: the order in which it is asked or named.
_REASONS = (
    "two_worker_amounts",
    "retirement_before_62",
    "cut_by_earnings_test",
    "disabled_before_july_1980",
    "eligible_before_1983",
)
_FAULTS = (
    "CLAIM_MONTH_MISSING",
    "AWARD_MISSING",
    "AWARD_BEFORE_BIRTH",
    "AWARD_AFTER_THE_FILE",
    "AWARD_AFTER_CONVERSION",
    "AWARD_AFTER_FULL_AGE",
    "CLAIM_AFTER_THE_FILE",
    "FULL_BENEFIT_MISSING",
    "NOT_62_THROUGHOUT",
    "FACTOR_DISAGREES",
    "AMOUNT_DISAGREES",
)
_GROUPS = ("core", "disability", "claims")
#: What is read of the first table, in the types of the projection.
_READ = {
    "person_id": "int64",
    "worker_type": "text",
    "full_benefit": "float64",
    "claim_factor": "float64",
    "monthly_retirement": "float64",
    "monthly_disability": "float64",
    "di_conversion_year": "Int64",
}
_CUT = "cut_by_earnings_test"
#: What the first table and the roster both say, as far as the table has it.
_IN_BOTH = {
    "year": "int64",
    "birth_year": "int64",
    "weight": "float64",
    "di_conversion_year": "Int64",
}
#: What the payment rules read of a record.
_OF_A_RECORD = (
    "kind",
    "eligibility_year",
    "eligibility_dimes",
    "aime",
    "reduction_months",
    "credit_months",
    "first_disability_month",
)


@dataclass(frozen=True)
class OpeningRecords:
    """The records, the amounts without one, and the people of each rule.

    ``counts`` has a row for each rule by name and for each reason that
    ``file_amounts`` can have, with the number of people and their weight.
    """

    records: pd.DataFrame
    file_amounts: pd.DataFrame
    counts: pd.DataFrame


# What the caller hands over


def _check_law(law: object) -> None:
    if type(law) is not SSAParameters:  # The payment rules take no other.
        raise JoinedRunError(
            "NOT_A_LAW",
            f"the law must be SSAParameters, not {type(law).__name__}",
        )
    with _asking_the_rules("the rates"):
        statutory_rates(law)  # It reads all ages, credits and wages.


@contextmanager
def _asking_the_rules(what: str) -> Iterator[None]:
    """Give an error of the payment rules or the law a name of this run."""
    try:
        yield
    except KeyError:
        raise JoinedRunError(
            "LAW_LACKS_A_YEAR", f"the law's figures don't reach {what}"
        ) from None
    except InvalidFamilyInput as error:
        raise JoinedRunError("REFUSED_BY_THE_RULES", str(error)) from error


def _as_they_stand(increases: Mapping[int, object]) -> dict[int, object]:
    """A copy, so that each year has one answer however often it's needed."""
    if not hasattr(increases, "keys"):
        raise JoinedRunError(
            "NOT_A_MAPPING",
            "the increases must be filed under their years, not a "
            f"{type(increases).__name__}",
        )
    return {year: increases[year] for year in increases.keys()}


def _not_below_zero(value: object, what: str) -> Fraction:
    number = exact_number(value, what)
    if number < 0:
        raise JoinedRunError("AMOUNT_BELOW_ZERO", f"{what} is below 0")
    return number


# Going back


def raised(amount: object, percents: Iterable[object]) -> Fraction:
    """The amount after these increases, cut to the dime after each one.

    42 U.S.C. 415(i)(2)(A)(ii). A set or a mapping has no order in which the
    increases could follow each other, so it's refused. So are bytes and a
    table, and an amount that isn't in whole dimes.
    """
    if (
        isinstance(percents, (str, bytes, bytearray, Set, Mapping))
        or not isinstance(percents, Iterable)
        or getattr(percents, "ndim", 1) != 1  # A table, or NumPy's one number.
    ):
        raise JoinedRunError(
            "NOT_IN_ORDER",
            f"the increases must be a list, not a {type(percents).__name__}",
        )
    before = _not_below_zero(amount, "an amount")
    if (10 * before).denominator != 1:
        raise JoinedRunError("NOT_IN_DIMES", "an amount isn't in whole dimes")
    return increase_by_colas(before, [percent(each) for each in percents])


def _between(
    increases: Mapping[int, object], first: int, last: int
) -> list[Fraction]:
    """The increases of these Decembers in order, none if there are none."""
    if last < first:
        return []
    return list(december_percents(increases, first, last).values())


def _eligible_by_2024(eligibility_year: object) -> int:
    year = plain_int(eligibility_year, "eligibility year")
    if year > _START:
        raise JoinedRunError(
            "ELIGIBLE_AFTER_THE_FILE",
            f"nobody first eligible in {year} is paid in {_START}",
        )
    return year


def eligibility_amount(
    full_benefit: object, eligibility_year: int, increases: Mapping
) -> Fraction:
    """The full benefit before the increases that the file's one carries.

    It is the largest whole-dime amount that these increases don't raise
    above ``full_benefit``. By law a full benefit is in whole dimes, 42 U.S.C.
    415(a)(2)(C) and (i)(2)(A)(ii), so one within ``_AMOUNT_TOLERANCE`` of a
    whole dime counts as that dime; any other stands as it is. Cut to the
    dime, d x (1 + p) is at most t dimes if d x (1 + p) is below t + 1. So the
    largest d can be worked out for one increase after the other, from the
    last to the first.
    """
    full = _not_below_zero(full_benefit, "a full benefit")
    year = _eligible_by_2024(eligibility_year)
    dimes = round(10 * full)
    if abs(full - Fraction(dimes, 10)) > _AMOUNT_TOLERANCE:
        dimes = math.floor(10 * full)
    for each in reversed(_between(increases, year, _START - 1)):
        dimes = math.ceil((dimes + 1) / (1 + each / 100)) - 1
    return Fraction(dimes, 10)


def average_pay_behind(amount: object, bend_points: tuple[int, int]) -> int:
    """The smallest average monthly pay whose full benefit is the amount.

    Or more than the amount, if no whole dollar gives it exactly. The shares
    are the 90, 32 and 15 percent of 42 U.S.C. 415(a)(1)(A).
    """
    with _asking_the_rules("these bend points"):
        exact_pia(0, bend_points)  # It refuses what aren't bend points.
    first, second = bend_points
    left, pay = ceil_dime(_not_below_zero(amount, "an amount")), 0
    for share, width in (
        (Fraction(9, 10), first),
        (Fraction(8, 25), second - first),
    ):
        if left <= share * width:
            return pay + math.ceil(left / share)
        left, pay = left - share * width, pay + width
    return pay + math.ceil(left / Fraction(3, 20))


# What the rules pay


def _or_none(value: object, what: str) -> int | None:
    """A cell's whole number, or ``None`` if the cell is missing."""
    if (
        value is None
        or value is pd.NA
        or (isinstance(value, float) and math.isnan(value))
    ):
        return None
    return plain_int(value, what)


def _rules_pay(
    record: Mapping, year: int, law: SSAParameters, increases: Mapping
) -> int:
    """The worker's own whole dollars for November of ``year``."""
    first = plain_int(record["eligibility_year"], "eligibility year")
    early = plain_int(record["reduction_months"], "reduction months")
    late = plain_int(record["credit_months"], "credit months")
    start = _or_none(record["first_disability_month"], "month index")
    with _asking_the_rules(f"eligibility in {first}"):
        state = record_state(
            WorkerRecord(
                kind=FamilyKind(record["kind"]),
                eligibility_year=first,
                eligibility_pia=Fraction(
                    plain_int(record["eligibility_dimes"], "dimes"), 10
                ),
                cola_percents=tuple(_between(increases, first, year - 1)),
                aime=_or_none(record["aime"], "average pay"),
                first_dib_entitlement=(
                    None if start is None else year_month(start)
                ),
                worker_reduction_months=early,
                worker_delayed_credit_months=late,
                # Months early or late are those of a claim without a
                # disability before it, and then eligibility began with 62.
                worker_birth_year=first - 62 if early or late else None,
            ),
            law,
        )
        if state.deferred_refusal is not None:
            # The rules work an amount out, but would pay nobody on it.
            raise JoinedRunError(
                "REFUSED_BY_THE_RULES", state.deferred_refusal[1]
            )
        if state.worker is None:
            return whole_dollars(state.pia)
        return whole_dollars(own_monthly_benefit(state.worker, law)[1])


def most_below(
    record: Mapping,
    claim_factor: object,
    year: int,
    *,
    law: SSAParameters,
    increases: Mapping[int, object],
) -> Fraction:
    """How far the rules' payment can lie below the file's amount.

    ``record`` is a row of ``records``. The payment is that for November of
    ``year``, in whole dollars. The file's amount is raised by the increases
    from December 2024 on without rounding. The way back loses less than a
    dime, so that amount is below the one of a dime more. A float factor
    counts by its shortest decimal; a ``Fraction`` such as 11/15 is exact. A
    factor that isn't the one of the record's months is refused. So is a
    record with months both early and late, because the rules put the two
    together otherwise, and one that the rules refuse.

    The rules take the exact factor. The file's one can be a little smaller,
    see ``_RATE_ROUNDING``, and by that share of the full benefit the rules'
    payment can lie above the file's amount: $1,600 instead of $1,599.99968.
    """
    _check_law(law)
    increases = _as_they_stand(increases)
    lacking = (
        [name for name in _OF_A_RECORD if name not in record]
        if isinstance(record, (Mapping, pd.Series))
        else ["everything"]
    )
    if lacking:
        raise JoinedRunError(
            "WRONG_COLUMNS", f"the record lacks {', '.join(lacking)}"
        )
    kind = record["kind"]
    if not isinstance(kind, str) or kind not in ("retirement", "disability"):
        raise JoinedRunError(
            "BAD_WORD", "a record's kind must be retirement or disability"
        )
    year = plain_int(year, "year")
    if year < _START:
        raise JoinedRunError(
            "WRONG_YEAR", f"{year} is before the file's year, {_START}"
        )
    first = _eligible_by_2024(record["eligibility_year"])
    early = plain_int(record["reduction_months"], "reduction months")
    late = plain_int(record["credit_months"], "credit months")
    factor = exact_number(claim_factor, "claim factor")
    if not _is_the_factor(factor, early, late, first, law):
        raise JoinedRunError(
            "FACTOR_DISAGREES", "the claim factor isn't that of the months"
        )
    if early and late:
        raise JoinedRunError(
            "EARLY_AND_LATE", "a record has months both early and late"
        )
    dimes = plain_int(record["eligibility_dimes"], "dimes")
    limit = raised(
        Fraction(dimes + 1, 10), _between(increases, first, _START - 1)
    )
    for each in _between(increases, _START, year - 1):
        limit *= 1 + each / 100
    return limit * factor - _rules_pay(record, year, law, increases)


# The records


def _refuse(faults: Mapping[str, Iterable[object]]) -> None:
    """Stop at a fault, with all faults and their numbers of people."""
    counts = {code: int(np.sum(list(who))) for code, who in faults.items()}
    found = [f"{code}: {n} people" for code, n in counts.items() if n]
    if found:
        code = next(code for code, n in counts.items() if n)
        raise JoinedRunError(code, "; ".join(found))


def _checked_people(
    first_table: pd.DataFrame, roster: pd.DataFrame, awards: pd.DataFrame
) -> pd.DataFrame:
    """One row for each person with what both tables and the awards say."""
    for table in (first_table, roster):
        _check_columns(table, {}, only=False)
    there = {n: k for n, k in _IN_BOTH.items() if n in first_table.columns}
    _check_columns(first_table, _READ | there, only=False)
    first_table = first_table.reset_index(drop=True)
    wanted = {name for group in _GROUPS for name in ROSTER[group]}
    # check_year names the columns that aren't there.
    roster = roster[[name for name in roster.columns if name in wanted]]
    roster = roster.reset_index(drop=True)
    check_year(roster, _START, groups=_GROUPS)
    check_rows("awards", awards)
    awards = awards.reset_index(drop=True)
    _refuse({"REPEATED_PERSON": first_table["person_id"].duplicated()})
    ids, others, awarded = (
        set(table["person_id"]) for table in (first_table, roster, awards)
    )
    # Whoever has an award can be found missing twice, but is one person.
    missing = (ids ^ others) | (awarded - ids)
    _refuse({"OTHER_PEOPLE": [True] * len(missing)})
    _check_same(first_table, roster)
    _check_award_years(roster, awards)
    if _CUT in first_table.columns:
        if str(first_table[_CUT].dtype) not in ("bool", "boolean"):
            raise JoinedRunError("WRONG_COLUMNS", f"of another type: {_CUT}")
        _refuse({"EARNINGS_TEST_UNKNOWN": first_table[_CUT].isna()})
    else:
        first_table = first_table.assign(**{_CUT: False})
    known = roster[
        [
            "person_id",
            "birth_year",
            "birth_month",
            "birth_day",
            "age",
            "weight",
            "di_entitled",
            "claim_plan",
            "claim_age_months",
        ]
    ]
    people = first_table[[*_READ, _CUT]].merge(known, on="person_id")
    people = people.merge(awards, on="person_id", how="left")
    return people.sort_values("person_id", ignore_index=True)


def _check_same(first_table: pd.DataFrame, roster: pd.DataFrame) -> None:
    """Refuse two tables that say different things about the same people.

    Without it the table of a year later, whose amounts carry another
    increase, would pass for the first.
    """
    theirs = first_table.set_index("person_id")
    ours = roster.set_index("person_id").loc[theirs.index]
    found = []
    for name in _IN_BOTH:
        if name in theirs:
            one, other = (t[name].astype("Float64") for t in (theirs, ours))
            same = (one == other).fillna(False) | (one.isna() & other.isna())
            if not same.all():
                found.append(f"{name}: {int((~same).sum())} people")
    if found:
        raise JoinedRunError("TABLES_DISAGREE", "; ".join(found))


def _check_award_years(roster: pd.DataFrame, awards: pd.DataFrame) -> None:
    """Refuse an award month whose year the roster lacks or has otherwise."""
    known = roster.set_index("person_id")["di_award_year"]
    known = known.loc[awards["person_id"]].reset_index(drop=True)
    other = known != awards["award_month"] // 12
    _refuse(
        {
            "AWARD_YEAR_MISSING": known.isna(),
            "AWARD_YEAR_DISAGREES": other.fillna(False),
        }
    )


def _check_kinds(people: pd.DataFrame) -> None:
    """Refuse a kind of worker that amounts or roster don't bear out."""
    retired = people["monthly_retirement"]
    disabled = people["monthly_disability"]
    known = np.isfinite(retired) & np.isfinite(disabled)
    known &= (retired >= 0) & (disabled >= 0)
    _refuse({"AMOUNT_MISSING": ~known})
    kind = people["worker_type"]
    only_retired = (retired > 0) & (disabled == 0)
    fits = np.select(
        [
            # Unlike ==, isin gives a plain no for a missing kind.
            kind.isin(["none"]),
            kind.isin(["retired_worker", "retirement_before_62"]),
            kind.isin(["disabled_worker"]),
            kind.isin(["two_worker_amounts"]),
        ],
        [
            (retired == 0) & (disabled == 0),
            only_retired,
            (disabled > 0)
            & (retired == 0)
            & people["di_conversion_year"].isna(),
            (retired > 0) & (disabled > 0),
        ],
        False,
    )
    # A conversion after the file's year can't be known in it.
    converted = people["di_conversion_year"]
    ahead = (converted > _START).fillna(False).to_numpy(dtype=bool)
    _refuse(
        {
            "WORKER_TYPE_DISAGREES": ~fits.astype(bool) | ahead,
            "DISABLED_NOT_ENTITLED": kind.isin(["disabled_worker"])
            & ~people["di_entitled"],
        }
    )


def _date_fault(person, law: SSAParameters) -> str | None:
    """What's wrong with the month of an award or a claim, if anything.

    It's asked before the reasons why somebody gets no record, and an
    award's month also of somebody who isn't paid on the award.
    """
    born = date(person.birth_year, person.birth_month, person.birth_day)
    converted = person.di_conversion_year
    if not pd.isna(person.award_month):
        award = int(person.award_month)
        if award < month_index(born.year, born.month):
            return "AWARD_BEFORE_BIRTH"
        if award > _FILE_MONTH:
            return "AWARD_AFTER_THE_FILE"
        if not pd.isna(converted) and award // 12 > converted:
            return "AWARD_AFTER_CONVERSION"
        cohort = cohort_year(born)
        with _asking_the_rules(f"births of {cohort}"):
            full_age = law.fra_months(cohort)
        # A disability benefit ends with the month before the one in which
        # somebody reaches full retirement age, 42 U.S.C. 423(a)(1).
        if award >= month_reached(born, full_age):
            return "AWARD_AFTER_FULL_AGE"
    # Whoever is paid before 62 or converted isn't paid on a claim.
    if (
        person.worker_type in ("retired_worker", "two_worker_amounts")
        and pd.isna(converted)
        and not pd.isna(person.claim_age_months)
        and person.claim_plan == "file"
        and month_reached(born, int(person.claim_age_months)) > _FILE_MONTH
    ):
        return "CLAIM_AFTER_THE_FILE"
    return None


@dataclass(frozen=True)
class _Claim:
    """What the months of a claim or an award say about a record."""

    kind: str
    eligibility_year: int
    first_month: int
    early: int = 0
    late: int = 0
    on_award: bool = False
    fault: str | None = None

    @property
    def reason(self) -> str | None:
        """Why the payment rules would refuse the record, if they would."""
        # Whoever was disabled before July 1980 was eligible before 1983
        # too, so the narrower reason has to be asked first. It stays with
        # the retirement benefit that a conversion makes of the award.
        if self.on_award and self.first_month < _FIRST_AWARD:
            return "disabled_before_july_1980"
        if self.eligibility_year < _FIRST_YEAR:
            return "eligible_before_1983"
        return None


def _claim_of(person, law: SSAParameters) -> _Claim:
    """The claim or award of somebody with one own amount.

    ``_date_fault`` has passed the months before.
    """
    born = date(person.birth_year, person.birth_month, person.birth_day)
    cohort = cohort_year(born)
    at_62 = cohort + 62
    converted = not pd.isna(person.di_conversion_year)
    if converted or person.worker_type == "disabled_worker":
        kind = "retirement" if converted else "disability"
        if pd.isna(person.award_month):
            # The reason of a converted worker who was 62 before 1983 needs
            # no month, as that of a claim below.
            known = converted and at_62 < _FIRST_YEAR
            fault = None if known else "AWARD_MISSING"
            return _Claim(kind, at_62, _FILE_MONTH, on_award=True, fault=fault)
        award = int(person.award_month)
        # 42 U.S.C. 415(a)(3)(B): the year of 62 or of the disability's
        # beginning, whichever is earlier.
        began = (award - _WAITING_MONTHS) // 12
        return _Claim(kind, min(began, at_62), award, on_award=True)

    if at_62 < _FIRST_YEAR:  # No month is needed to know the reason.
        return _Claim("retirement", at_62, _FILE_MONTH)
    age = person.claim_age_months
    if pd.isna(age) or person.claim_plan != "file":
        return _Claim(
            "retirement", at_62, _FILE_MONTH, fault="CLAIM_MONTH_MISSING"
        )
    age = int(age)
    claimed = month_reached(born, age)
    # A retirement benefit starts in the first month throughout which
    # somebody is 62, 42 U.S.C. 402(a).
    early_claim = claimed < first_full_month(born, _AT_62)
    with _asking_the_rules(f"births of {cohort}"):
        early = months_early(age, cohort, law)
        late = months_late(age, cohort, law)
    # The file's factor has credits for no more months than this. It matters
    # to births before 1943, whose full retirement age was below 66.
    most = plain_int(law.max_delayed_months, "months of credits")
    return _Claim(
        "retirement",
        at_62,
        claimed,
        early=plain_int(early, "months early"),
        late=min(plain_int(late, "months late"), most),
        fault="NOT_62_THROUGHOUT" if early_claim else None,
    )


def _factor(
    early: int, late: int, eligibility_year: int, law: SSAParameters
) -> Fraction:
    """The share of the full benefit that these months give."""
    born, yearly = eligibility_year - 62, 0
    with _asking_the_rules(f"births of {born}"):
        # Without a birth year the rules take 60 months early at most.
        cut = worker_reduction_fraction(
            early, law, birth_year=born if early else None
        )
        if late:
            yearly = law.delayed_credit_annual_rate(born)
    return 1 - cut + late * exact_number(yearly, "yearly credit") / 12


def _is_the_factor(
    factor: float | Fraction,
    early: int,
    late: int,
    eligibility_year: int,
    law: SSAParameters,
) -> bool:
    """Whether a factor is that of the months, up to the stored rates."""
    exact = _factor(early, late, eligibility_year, law)
    least = exact - early * _RATE_ROUNDING - _FACTOR_TOLERANCE
    # A missing number is neither above nor below, so it isn't the factor.
    return bool(least <= factor <= exact + _FACTOR_TOLERANCE)


def _amount_fault(person, claim: _Claim, law: SSAParameters) -> str | None:
    """What's wrong with the full benefit and factor of a record."""
    if pd.isna(person.full_benefit):
        return "FULL_BENEFIT_MISSING"
    factor = person.claim_factor
    if not _is_the_factor(
        factor, claim.early, claim.late, claim.eligibility_year, law
    ):
        return "FACTOR_DISAGREES"
    own = person.monthly_retirement + person.monthly_disability
    if not abs(person.full_benefit * factor - own) <= _AMOUNT_TOLERANCE:
        return "AMOUNT_DISAGREES"
    return None


def _why_no_record(person) -> str | None:
    """Why the file itself doesn't give enough for a record."""
    if person.worker_type in ("two_worker_amounts", "retirement_before_62"):
        return person.worker_type
    return "cut_by_earnings_test" if person.cut_by_earnings_test else None


def _record(person, claim: _Claim, *, law, increases) -> dict[str, object]:
    amount = eligibility_amount(
        person.full_benefit, claim.eligibility_year, increases
    )
    pay = started = pd.NA
    if claim.on_award:
        year = claim.eligibility_year
        with _asking_the_rules(f"eligibility in {year}"):
            bends = eligibility_bend_points(year, law)
        pay, started = average_pay_behind(amount, bends), claim.first_month
    return {
        "worker_id": person.person_id,
        "basis": "file",
        "kind": claim.kind,
        "eligibility_year": claim.eligibility_year,
        "eligibility_dimes": int(10 * amount),
        "aime": pay,
        "first_month": claim.first_month,
        "reduction_months": claim.early,
        "credit_months": claim.late,
        "first_disability_month": started,
        "insured": "fully",
    }


def _table(name: str, rows: list[dict[str, object]]) -> pd.DataFrame:
    """The rows as the table ``name`` of the joined run, checked."""
    table = empty_rows(name)
    if rows:
        kinds = {
            column: "object" if kind.startswith("text") else kind
            for column, kind in TABLES[name].items()
        }
        table = pd.DataFrame(rows, columns=list(kinds)).astype(kinds)
    check_rows(name, table)
    return table


def _counts(groups: Mapping[str, list]) -> pd.DataFrame:
    """For each name its people and their weight, added up exactly."""
    return pd.DataFrame(
        {
            "what": list(groups),
            "people": [len(weights) for weights in groups.values()],
            "weight": [
                float(sum(map(exact_number, weights), Fraction()))
                for weights in groups.values()
            ],
        }
    ).astype({"what": "object", "people": "int64", "weight": "float64"})


def opening_records(
    first_table: pd.DataFrame,
    roster: pd.DataFrame,
    awards: pd.DataFrame,
    *,
    law: SSAParameters,
    increases: Mapping[int, object],
) -> OpeningRecords:
    """The records behind the own amounts of December 2024.

    ``first_table`` is the first table of the projection from 2024, whose
    columns are read by name; ``cut_by_earnings_test`` can be missing from it.
    ``roster`` has the same people in the run's own table, and what both say
    has to agree: see ``_IN_BOTH``. ``awards`` has the first month of each
    disability benefit, and it has to lie in the roster's ``di_award_year``.
    An award of somebody who isn't paid on it, as a disabled or converted
    worker, isn't used, but its month is checked all the same.

    A disability benefit that became a retirement benefit at full retirement
    age (``di_conversion_year``) gets a retirement record with the
    disability's months, as :class:`WorkerRecord` asks (RS 00615.742.2).
    """
    _check_law(law)
    increases = _as_they_stand(increases)
    people = _checked_people(first_table, roster, awards)
    _check_kinds(people)

    on_record, by_themselves, faults = [], [], []
    for person in people.itertuples(index=False):
        fault = _date_fault(person, law)
        if fault:
            faults.append(fault)
            continue
        if person.worker_type == "none":
            continue
        reason = _why_no_record(person)
        if reason is None:
            claim = _claim_of(person, law)
            reason = None if claim.fault else claim.reason
        if reason is not None:
            by_themselves.append((person, reason))
            continue
        fault = claim.fault or _amount_fault(person, claim, law)
        if fault:
            faults.append(fault)
        on_record.append((person, claim))
    _refuse({code: [code == each for each in faults] for code in _FAULTS})

    groups = {
        IN_PAYMENT_IS_FULLY_INSURED: [p.weight for p, _ in on_record],
        BEGAN_FIVE_MONTHS_BEFORE_AWARD: [
            p.weight for p, claim in on_record if claim.on_award
        ],
        ALL_CREDITS_AT_ONCE: [
            p.weight for p, claim in on_record if claim.late
        ],
        DISABLED_OF_62_AND_OVER: [
            p.weight
            for p, claim in on_record
            if claim.kind == "disability" and p.age >= 62
        ],
    }
    groups |= {
        reason: [p.weight for p, why in by_themselves if why == reason]
        for reason in _REASONS
    }
    return OpeningRecords(
        records=_table(
            "records",
            [
                _record(person, claim, law=law, increases=increases)
                for person, claim in on_record
            ],
        ),
        file_amounts=_table(
            "file_amounts",
            [
                {
                    "person_id": person.person_id,
                    "kind": "own",
                    "role": "worker",
                    "dollars": person.monthly_retirement
                    + person.monthly_disability,
                    "worker_id": pd.NA,
                    "care_child_person_id": pd.NA,
                    "last_month": pd.NA,
                    "reason": reason,
                }
                for person, reason in by_themselves
            ],
        ),
        counts=_counts(groups),
    )
