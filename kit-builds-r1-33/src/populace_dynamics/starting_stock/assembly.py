"""Assemble benefits in payment and the worker PIAs behind them.

Assume the four benefit columns are annual dollars. Divide by twelve
even for part-year recipients, whose monthly benefit this understates.
Treat each source year as representing the payment year. If a benefit
converted from disability at full retirement age, the worker made no
claim. The drawn claim age, factor and eligibility year are then wrong.

**Whose record.** The file gives two reasons a person: 1 retired, 2 disabled,
3 widowed, 4 spouse, 5 surviving child, 6 dependent child, 7 on behalf of a
child, 8 other. Disability dollars and no retirement dollars, beside reason 5
or 6 at any age, or beside 3 from 50 until full retirement age, are paid on
somebody else's record, 42 U.S.C. 402(d)(1)(B)(ii), (e)(1)(B)(ii) and (f).
They have no PIA. Beside 4 they are the worker's own, because no spouse's
benefit is paid for a disability. All other disability dollars are assumed
to be the worker's own. A dependent's amount is linked to the spouse only
beside reason 4.

**The earnings test** cuts retirement, survivors' and dependents' benefits
before full retirement age, 403(b) and (f), and never disability benefits.
Whoever has such dollars and pay above the limit is flagged. The limit is the
lowest that any month of birth allows for the row's own source year and age:
the lower one up to 66, the higher one at 67, none from 68. So too many are
flagged and never too few. ``limit_earnings_test`` is about the person's own
pay and nothing else. A retired worker with it has no PIA. The cut is never
added back: in the first year a month without work loses nothing, 20 CFR
404.435, and the file has no months.

A retired worker's excess pay also cuts what others get on that worker's
record, 403(b)(1)(B), but nobody's benefit on their own record. So whoever has
a spouse's amount linked to a flagged retired worker has
``spouse_amount_may_be_cut``: that part may be too low. It takes nothing away.
The PIA behind such a person's own amount is as sure as the file's split
between own and spouse's dollars, and that's why ``dual_entitlement_proxy``
counts retired and disabled workers with two reasons.

**Who has claimed.** ``claimed`` is true for whoever has retirement dollars;
for a disabled worker who reached full retirement age by the payment year,
402(a) and 423(a)(1), with everybody's birthday in July; and from 62 on for
whoever has dependents' dollars and no disability dollars, because filing for
one is filing for both, 402(r). It is false for everybody else, for widows
without an own amount too. Only a retired worker has a ``claim_year``, the
birth year plus the claim's month of age // 12.

Invariants tested on invented frames in test_assembly_properties.py:

1. Keep one row per person in order. Monthly amounts times twelve
   reproduce annual amounts to floating-point precision.
2. At that precision, the payment-year PIA times the claim factor
   recovers the worker benefit of whoever has a PIA. The unrounded
   forward rule recovers it from a retired worker's eligibility PIA
   wherever the rule's
   intermediate and returned amounts stay in the domain documented in
   :mod:`~populace_dynamics.starting_stock.pia`. The assembly does not
   run that rule, so it accepts a row on which the rule would raise.
3. Only disabled workers and unflagged retired workers have a payment-year
   PIA. Only retirees have a claim age and eligibility year, and only
   unflagged ones an eligibility PIA. ``claimed`` is never missing.
   All inferred PIAs are nonnegative.
4. For fixed inputs and seed, changing the other rows or their order
   cannot affect a person's draws, ``limit_earnings_test`` or PIAs. Links
   can change, and with them ``spouse_amount_may_be_cut``.
5. Repeating a call gives identical tables, limits and provenance.
6. Preserve spouse ids. Each linked worker is a different person,
   the recipient's spouse, and has a payment-year PIA or is a flagged
   retired worker.
7. Limit counts and weights agree with their row rules. The six
   worker types partition the table.
8. Positive scaling within the domain scales monthly amounts and PIAs
   proportionally and leaves classifications, draws, links and counts
   unchanged. Pay stays the same.
9. Exact ages stand. Drawn ages fall inside their recorded bands.
10. Errors report steps and row counts without cell values or chained
    exceptions, even when the caller is handling an exception. Counts
    can coincide with values.
11. Leave the input unchanged.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass, replace
from types import MappingProxyType

import pandas as pd

from populace_dynamics.frame_start.columns import AGE_TOP_CODES
from populace_dynamics.starting_stock import limits
from populace_dynamics.starting_stock._numbers import Number, integer
from populace_dynamics.starting_stock.claim_age import (
    CLAIM_AGE_KEY_PREFIX,
    EARLIEST_CLAIM_AGE,
    LATEST_CLAIM_AGE,
    SINGLE_YEAR_AGE_KEY_PREFIX,
    AgeShares,
    AwardCounts,
    NoRowForYear,
    claim_month,
    draw_claim_age,
    single_year_age,
)
from populace_dynamics.starting_stock.pia import (
    MAX_AMOUNT,
    MIN_AMOUNT,
    SSAParameters,
    disabled_worker_claim_factor,
    infer_pia,
    retired_worker_claim_factor,
)

__all__ = [
    "LIMIT_NAMES",
    "LimitCount",
    "StartingStock",
    "StockAssemblyError",
    "assemble_starting_stock",
]

LIMIT_NAMES = (
    # Two reasons suggest dual entitlement but a single report can hide it.
    "dual_entitlement_proxy",
    # Four positive components suggest a split but could be genuine.
    "synthetic_split",
    # Auxiliary benefits need another PIA whose owner may be unknown.
    "linked_pia_needed",
    # A draw substitutes for an unknown age within the reported band.
    "top_coded_age",
    # Unknown onset leaves the disabled worker's eligibility PIA unknown.
    "disability_onset_not_observed",
    # Two worker amounts preclude choosing one to invert.
    "two_worker_amounts",
    # An early retirement amount has no feasible claim age in the model.
    "retirement_before_62",
    # Use amounts from other income years unchanged in the payment year.
    "income_year_differs",
    # Only a spouse's amount can be linked, and only to a spouse who is a
    # retired or disabled worker.
    "dependents_dollars_unlinked",
    # A linked amount above half the PIA, which rests on a drawn claim age.
    "dependents_dollars_above_half",
    # The deceased worker is absent even when the survivor has a spouse.
    "survivor_without_worker",
    # Spreading receipt over a full year misses a midyear start.
    "part_year_receipt",
    # Treat as gross even if reported net of the Medicare Part B premium.
    "medicare_premium_net",
    # A windfall elimination provision or government pension offset can be hidden.
    "wep_gpo",
    # Each claim stands at the first month of its outcome, since the month
    # is unknown. Apart from the flags, a PIA can only be too high for it.
    "claim_month",
    # Treat conversions as claims, misassigning age, factor and eligibility.
    "disability_conversion",
    # Own pay above the limit: the earnings test may have cut the dollars.
    "earnings_test",
    # The spouse's pay may have cut a spouse's amount, never the own one.
    "spouse_amount_may_be_cut",
    # An upper bound: no benefit and pay above the limit, from 62 on. The
    # test may have withheld a whole year's benefit, or nobody has claimed.
    "could_have_been_withheld",
    # Nothing in the file says that the disability benefit is on another's
    # record.
    "disability_record_assumed_own",
    # A claim before the disability may have cut it for life, 402(q)(2).
    "disability_after_early_claim",
    # The table of awards starts in 1998, so at least the claim at 62 takes
    # that year's row.
    "claim_row_before_1998",
    # Deemed filing doesn't reach a spouse with a child in care.
    "claimed_beside_a_child",
)

_ANNUAL = (
    "social_security_retirement",
    "social_security_disability",
    "social_security_survivors",
    "social_security_dependents",
)
_EARNINGS = ("employment_income", "self_employment_income")
_REQUIRED = (
    "person_id",
    "household_id",
    "age",
    "age_top_code",
    "is_female",
    "source_year",
    "spouse_person_id",
    "person_weight",
    *_ANNUAL,
    "cps_ss_reason_1",
    "cps_ss_reason_2",
)
#: The file's reasons that say on whose record a benefit is paid.
_WIDOWED, _SPOUSE, _DISABLED_CHILD = 3, 4, frozenset({5, 6})
#: Disabled widows and widowers are paid from this age, 402(e)(1)(B)(ii).
_DISABLED_WIDOW_FROM = 50
#: A child counts as in care until this age, 402(s)(1).
_IN_CARE_UNTIL = 16
#: The age with the higher exempt amount; older people have no test.
_HIGHER_LIMIT_AGE = 67

_ROW_DTYPES = {
    "person_id": "int64",
    "monthly_retirement": "float64",
    "monthly_disability": "float64",
    "monthly_survivors": "float64",
    "monthly_dependents": "float64",
    "single_year_age": "int64",
    "birth_year": "int64",
    "worker_type": "str",
    "claimed": "bool",
    "claim_at_fra": "bool",
    "claim_year": "Int64",
    "claim_age_months": "Int64",
    "claim_age": "Int64",
    "claim_factor": "float64",
    "eligibility_year": "Int64",
    "pia_at_eligibility": "float64",
    "pia_in_payment_year": "float64",
    "limit_two_reasons": "bool",
    "limit_all_four_components": "bool",
    "limit_top_coded_age": "bool",
    "limit_needs_linked_pia": "bool",
    "limit_earnings_test": "bool",
    "could_be_withheld": "bool",
    "is_spouse": "bool",
    "spouse_person_id": "Int64",
}


#: Refusals of a rule or a figure that is missing, named as they are.
_NAMED = {"earnings_test_limits_missing", "no_row_for_year"}


class StockAssemblyError(ValueError):
    """A failure identified only by the step or column and row count."""


@dataclass(frozen=True)
class LimitCount:
    """Affected rows and their total weight, both None if unobservable."""

    rows: int | None
    weight: float | None


@dataclass(frozen=True, eq=False)
class StartingStock:
    """One row per input person, with the same index and order.

    person_id, single_year_age and birth_year are int64.
    claim_year, claim_age_months, claim_age, eligibility_year,
    spouse_person_id and linked_worker_person_id are nullable Int64. worker_type holds Python strings in the installed
    pandas' default string dtype, as the reader's text columns do: str on
    pandas 3 and object on pandas 2. limit_two_reasons,
    limit_all_four_components, limit_top_coded_age, limit_needs_linked_pia,
    limit_earnings_test, spouse_amount_may_be_cut, claimed and claim_at_fra
    are bool. monthly_retirement, monthly_disability, monthly_survivors,
    monthly_dependents, claim_factor, pia_at_eligibility, pia_in_payment_year
    and person_weight are float64, with NaN for missing factors and PIAs.
    """

    persons: pd.DataFrame
    limits: Mapping[str, LimitCount]
    provenance: Mapping[str, int | str]


def _failure(step: str, count: int) -> str:
    unit = "row" if count == 1 else "rows"
    return f"{step} for {count} {unit}"


def _cached_shares(shares):
    """Remember each pair for this call, including failed lookups."""
    cache = {}

    def lookup(first, second):
        key = (first, second)
        if key not in cache:
            cache[key] = None
            cache[key] = shares(first, second)
        if cache[key] is None:
            raise ValueError
        return cache[key]

    return lookup


def _whole(value) -> int:
    result = int(value)
    if isinstance(value, bool) or result != value:
        raise ValueError
    return result


def _int64(value: int) -> int:
    """Refuse an integer that an int64 column cannot hold."""
    if not -(2**63) <= value < 2**63:
        raise ValueError
    return value


def _worker_type(retirement, disability, age, reasons, past_full_age):
    """The row's own record, or that its disability benefit is on another."""
    if retirement > 0:
        if disability > 0:
            return "two_worker_amounts"
        if age < EARLIEST_CLAIM_AGE:
            return "retirement_before_62"
        return "retired_worker"
    if not disability > 0:
        return "none"
    if reasons & _DISABLED_CHILD or (
        _WIDOWED in reasons
        and age >= _DISABLED_WIDOW_FROM
        and not past_full_age
    ):
        return "disabled_on_another_record"
    return "disabled_worker"


def _past_full_age(age, birth_year, params) -> bool:
    """Whether full retirement age comes by the end of the payment year.

    Everybody's birthday is in July, as in the disability step's
    ``fra_attainment_year``. The schedule is asked from 62 to 70 only.
    """
    if not EARLIEST_CLAIM_AGE <= age <= LATEST_CLAIM_AGE:
        return age > LATEST_CLAIM_AGE
    return age >= (params.fra_months(birth_year) + 6) // 12


def _above_limit(earnings, exempt, age) -> bool:
    """Whether pay is above the lowest limit that a birth month allows."""
    lower, higher = exempt
    if age > _HIGHER_LIMIT_AGE:
        return False
    return earnings > (higher if age == _HIGHER_LIMIT_AGE else lower)


@dataclass(frozen=True)
class _Inference:
    payment_year: int
    cola_rates: Mapping[int, Number]
    params: SSAParameters
    award_counts: AwardCounts
    age_shares: AgeShares
    exempt: Mapping[int, tuple[Number, Number]]
    seed: int

    def worker_pias(self, kind, monthly, person_id, age, birth_year, sex):
        """The claim, its factor, eligibility year and PIAs in two years.

        The claim is whether it was at full retirement age, its year, and
        its age in months and in years.
        """
        no_claim = (False, pd.NA, pd.NA, pd.NA)
        claim, eligibility = no_claim, pd.NA
        initial = None
        if kind == "retired_worker":
            amount = monthly[0]
            full = self.params.fra_months(birth_year)
            outcome = draw_claim_age(
                person_id,
                age,
                birth_year,
                sex,
                fra_months=full,
                award_counts=self.award_counts,
                seed=self.seed,
            )
            month = claim_month(outcome, full)
            claim_age = month // 12
            claim = (
                month == full,
                _int64(birth_year + claim_age),
                month,
                claim_age,
            )
            factor = retired_worker_claim_factor(
                month, birth_year, self.params
            )
            eligibility = _int64(birth_year + EARLIEST_CLAIM_AGE)
            initial = infer_pia(
                amount,
                cola_rates=self.cola_rates,
                eligibility_year=eligibility,
                payment_year=self.payment_year,
                claim_factor=factor,
            )
        elif kind == "disabled_worker":
            amount = monthly[1]
            factor = disabled_worker_claim_factor()
        else:
            return *no_claim, None, pd.NA, None, None

        current = infer_pia(
            amount,
            cola_rates=self.cola_rates,
            eligibility_year=self.payment_year,
            payment_year=self.payment_year,
            claim_factor=factor,
        )
        return *claim, factor, eligibility, initial, current


def _person_rows(
    persons: pd.DataFrame, rules: _Inference
) -> pd.DataFrame | str:
    if not set(_EARNINGS) <= set(persons):
        return _failure("earnings_columns_missing", len(persons))
    for column in _REQUIRED:
        if column not in persons:
            return _failure(f"missing {column}", len(persons))
    duplicates = int(persons.person_id.duplicated(keep=False).sum())
    if duplicates:
        return _failure("duplicate person_id", duplicates)

    rows = []
    failures = {}
    columns = [*_REQUIRED, *_EARNINGS]
    for row in persons.loc[:, columns].itertuples(index=False):
        try:
            step = "person_id"
            person_id = _int64(_whole(row.person_id))
            step = "spouse_person_id"
            spouse = row.spouse_person_id
            spouse = pd.NA if pd.isna(spouse) else _int64(_whole(spouse))
            step = "source_year"
            source_year = _whole(row.source_year)
            step = "age"
            recorded_age = _whole(row.age)
            step = "single_year_age"
            sex = "female" if row.is_female else "male"
            age = recorded_age
            if row.age_top_code != AGE_TOP_CODES[0]:
                age = single_year_age(
                    person_id,
                    recorded_age,
                    sex,
                    age_shares=rules.age_shares,
                    seed=rules.seed,
                )
            age = _int64(age)
            birth_year = _int64(rules.payment_year - age)

            annual = []
            monthly = []
            for step in _ANNUAL:
                amount = float(getattr(row, step))
                benefit = amount / 12
                if not math.isfinite(amount) or (
                    amount != 0 and not MIN_AMOUNT <= benefit <= MAX_AMOUNT
                ):
                    raise ValueError
                annual.append(amount)
                monthly.append(benefit)

            earnings = 0.0
            for step in _EARNINGS:
                pay = float(getattr(row, step))
                if not math.isfinite(pay):
                    raise ValueError
                earnings += pay
            step = "earnings_test_limits_missing"
            above = _above_limit(earnings, rules.exempt[source_year], age)

            step = "worker PIA"
            reasons = {row.cps_ss_reason_1, row.cps_ss_reason_2}
            past = monthly[1] > 0 and _past_full_age(
                age, birth_year, rules.params
            )
            kind = _worker_type(monthly[0], monthly[1], age, reasons, past)
            worker = rules.worker_pias(
                kind, monthly, person_id, age, birth_year, sex
            )
            claimed = (
                monthly[0] > 0
                or (kind == "disabled_worker" and past)
                or (
                    not monthly[1] > 0
                    and monthly[3] > 0
                    and age >= EARLIEST_CLAIM_AGE
                )
            )
            step = "limit flags"
            tested = monthly[0] + monthly[2] + monthly[3] > 0
            rows.append(
                (
                    person_id,
                    *monthly,
                    age,
                    birth_year,
                    kind,
                    claimed,
                    *worker,
                    limits.has_two_reasons(
                        row.cps_ss_reason_1, row.cps_ss_reason_2
                    ),
                    limits.has_all_four_components(*annual),
                    limits.is_top_coded(recorded_age),
                    limits.needs_linked_pia(annual[2], annual[3]),
                    above and tested,
                    above
                    and age >= EARLIEST_CLAIM_AGE
                    and not any(amount > 0 for amount in monthly),
                    _SPOUSE in reasons,
                    spouse,
                )
            )
        except NoRowForYear:
            failures["no_row_for_year"] = (
                failures.get("no_row_for_year", 0) + 1
            )
        except Exception:
            # Keep no exception object, even for a caller-supplied error.
            failures[step] = failures.get(step, 0) + 1

    if failures:
        return ", ".join(
            _failure(step if step in _NAMED else f"{step} failed", n)
            for step, n in failures.items()
        )
    return pd.DataFrame(
        rows, index=persons.index, columns=list(_ROW_DTYPES)
    ).astype(_ROW_DTYPES)


def _link_workers(stock: pd.DataFrame) -> None:
    """Link spouses' amounts, and say which the worker's pay may have cut.

    Only the worker's own pay takes a retired worker's PIA away.
    """
    retired = stock.worker_type == "retired_worker"
    cut = retired & stock.limit_earnings_test
    workers = stock.loc[stock.pia_in_payment_year.notna(), "person_id"]
    spouse = stock.spouse_person_id
    linked = spouse.where(
        (stock.monthly_dependents > 0)
        & stock.is_spouse
        & (spouse != stock.person_id)
        & spouse.isin(workers)
    )
    stock["linked_worker_person_id"] = linked
    stock["spouse_amount_may_be_cut"] = linked.isin(
        stock.loc[cut, "person_id"]
    ).astype(bool)
    stock.loc[cut, ["pia_at_eligibility", "pia_in_payment_year"]] = math.nan


def _limit_counts(
    stock: pd.DataFrame,
    persons: pd.DataFrame,
    payment_year: int,
    first_award_year: int | None,
) -> Mapping[str, LimitCount]:
    # A flagged retired worker counts here too, without a PIA.
    worker = stock.claim_factor.notna()
    retired = stock.worker_type == "retired_worker"
    disabled = stock.worker_type == "disabled_worker"
    linked = stock.linked_worker_person_id
    pias = stock.set_index("person_id").pia_in_payment_year
    # Half a PIA divided out and multiplied back can be a rounding error off.
    half = linked.map(pias).astype("float64") / 2 * (1 + 1e-9)
    old = stock.single_year_age >= EARLIEST_CLAIM_AGE
    homes = persons.household_id
    child_at_home = homes.isin(homes[stock.single_year_age < _IN_CARE_UNTIL])
    dependent = stock.monthly_dependents > 0
    survivor = stock.monthly_survivors > 0
    receiving = dependent | survivor | (stock.worker_type != "none")
    masks = {
        "dual_entitlement_proxy": worker & stock.limit_two_reasons,
        "synthetic_split": stock.limit_all_four_components,
        "linked_pia_needed": stock.limit_needs_linked_pia,
        "top_coded_age": worker & stock.limit_top_coded_age,
        "disability_onset_not_observed": disabled,
        "two_worker_amounts": stock.worker_type == "two_worker_amounts",
        "retirement_before_62": stock.worker_type == "retirement_before_62",
        "income_year_differs": receiving
        & (persons.source_year != payment_year),
        "dependents_dollars_unlinked": dependent & linked.isna(),
        "dependents_dollars_above_half": stock.monthly_dependents > half,
        "survivor_without_worker": survivor,
        "earnings_test": stock.limit_earnings_test,
        "spouse_amount_may_be_cut": stock.spouse_amount_may_be_cut,
        "could_have_been_withheld": stock.could_be_withheld,
        "disability_record_assumed_own": disabled,
        "disability_after_early_claim": disabled & old,
        "claim_row_before_1998": retired
        & (
            stock.birth_year + EARLIEST_CLAIM_AGE
            < (first_award_year or -(2**63))
        ),
        "claimed_beside_a_child": old
        & dependent
        & stock.is_spouse
        & child_at_home,
    }
    counts = dict.fromkeys(LIMIT_NAMES, LimitCount(None, None))
    for name, mask in masks.items():
        counts[name] = LimitCount(
            int(mask.sum()), math.fsum(stock.person_weight[mask])
        )
    return MappingProxyType(counts)


def assemble_starting_stock(
    persons: pd.DataFrame,
    *,
    payment_year: int,
    cola_rates: Mapping[int, Number],
    params: SSAParameters,
    award_counts: AwardCounts,
    age_shares: AgeShares,
    earnings_test_limits: Mapping[int, tuple[Number, Number]],
    seed: int,
) -> StartingStock:
    """Assemble the reader's person table without opening a file.

    All four monthly components must be within the PIA amount domain.
    payment_year and every integer column of the result's persons must
    fit in int64. The seed may lie outside int64, but a draw needs it
    written in decimal within Python's digit limit. ``award_counts`` gives
    numbers of awards, never shares. ``earnings_test_limits`` gives each
    source year's lower and higher exempt amounts, in dollars a year. Lookups
    are cached only for this call. Row failures count the first failed step
    on each row. A table operation that fails as a whole reports the
    number of input rows.
    """
    step = "person table"
    size = 0
    try:
        size = len(persons)
        step = "payment_year"
        payment_year = _int64(integer(step, payment_year))
        step = "seed"
        seed = integer(step, seed)
        step = "shares_not_counts"
        if not isinstance(award_counts, AwardCounts):
            raise TypeError
        rules = _Inference(
            payment_year,
            cola_rates,
            params,
            replace(award_counts, lookup=_cached_shares(award_counts.lookup)),
            _cached_shares(age_shares),
            earnings_test_limits,
            seed,
        )
        step = "person table"
        stock = _person_rows(persons, rules)
        if isinstance(stock, str):
            error = stock
        else:
            step = "linked worker"
            _link_workers(stock)
            step = "person_weight"
            stock["person_weight"] = persons.person_weight.astype("float64")
            step = "limit counts"
            counts = _limit_counts(
                stock, persons, payment_year, award_counts.first_year
            )
            stock = stock.drop(columns=["could_be_withheld", "is_spouse"])
            provenance = MappingProxyType(
                {
                    "payment_year": payment_year,
                    "seed": seed,
                    "claim_age_key_prefix": CLAIM_AGE_KEY_PREFIX,
                    "single_year_age_key_prefix": SINGLE_YEAR_AGE_KEY_PREFIX,
                    "input_rows": size,
                }
            )
            return StartingStock(stock, counts, provenance)
    except Exception:
        named = step == "shares_not_counts"
        error = _failure(step if named else f"{step} failed", size)
    try:
        raise StockAssemblyError(error)
    except StockAssemblyError as clean:
        # Raising chains whatever the caller is handling. A bare raise
        # does not chain it again.
        clean.__cause__ = clean.__context__ = None
        raise
