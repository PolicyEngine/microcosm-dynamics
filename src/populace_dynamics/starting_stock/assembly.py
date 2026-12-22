"""Assemble benefits in payment and the worker PIAs behind them.

Assume the four benefit columns are annual dollars. Divide by twelve
even for part-year recipients, whose monthly benefit this understates.
Treat each source year as representing the payment year. If a benefit
converted from disability at full retirement age, the worker made no
claim. The drawn claim age, factor and eligibility year are then wrong.

Invariants tested on invented frames in test_assembly_properties.py:

1. Keep one row per person in order. Monthly amounts times twelve
   reproduce annual amounts to floating-point precision.
2. At that precision, the payment-year PIA times the claim factor
   recovers the worker benefit. The unrounded forward rule recovers it
   from a retired worker's eligibility PIA wherever the rule's
   intermediate and returned amounts stay in the domain documented in
   :mod:`~populace_dynamics.starting_stock.pia`. The assembly does not
   run that rule, so it accepts a row on which the rule would raise.
3. Only retired and disabled workers have a payment-year PIA. Only
   retirees have a claim age, eligibility year and eligibility PIA.
   All inferred PIAs are nonnegative.
4. For fixed inputs and seed, changing the other rows or their order
   cannot affect a person's draws or PIAs. Links can change.
5. Repeating a call gives identical tables, limits and provenance.
6. Preserve spouse ids. Each linked worker is a different person,
   the recipient's spouse, and has a payment-year PIA.
7. Limit counts and weights agree with their row rules. The five
   worker types partition the table.
8. Positive scaling within the domain scales monthly amounts and PIAs
   proportionally and leaves classifications, draws, links and counts
   unchanged.
9. Exact ages stand. Drawn ages fall inside their recorded bands.
10. Errors report steps and row counts without cell values or chained
    exceptions, even when the caller is handling an exception. Counts
    can coincide with values.
11. Leave the input unchanged.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType

import pandas as pd

from populace_dynamics.frame_start.columns import AGE_TOP_CODES
from populace_dynamics.starting_stock import limits
from populace_dynamics.starting_stock._numbers import Number, integer
from populace_dynamics.starting_stock.claim_age import (
    CLAIM_AGE_KEY_PREFIX,
    EARLIEST_CLAIM_AGE,
    SINGLE_YEAR_AGE_KEY_PREFIX,
    AgeShares,
    AwardShares,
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
    # A spouse with a PIA is the only worker a dependent can link to.
    "dependent_without_linked_worker",
    # The deceased worker is absent even when the survivor has a spouse.
    "survivor_without_worker",
    # Spreading receipt over a full year misses a midyear start.
    "part_year_receipt",
    # Treat as gross even if reported net of the Medicare Part B premium.
    "medicare_premium_net",
    # A windfall elimination provision or government pension offset can be hidden.
    "wep_gpo",
    # Assign the birthday month since the claim month is unknown.
    "claim_month",
    # Treat conversions as claims, misassigning age, factor and eligibility.
    "disability_conversion",
)

_ANNUAL = (
    "social_security_retirement",
    "social_security_disability",
    "social_security_survivors",
    "social_security_dependents",
)
_REQUIRED = (
    "person_id",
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

_ROW_DTYPES = {
    "person_id": "int64",
    "monthly_retirement": "float64",
    "monthly_disability": "float64",
    "monthly_survivors": "float64",
    "monthly_dependents": "float64",
    "single_year_age": "int64",
    "birth_year": "int64",
    "worker_type": "str",
    "claim_age": "Int64",
    "claim_factor": "float64",
    "eligibility_year": "Int64",
    "pia_at_eligibility": "float64",
    "pia_in_payment_year": "float64",
    "limit_two_reasons": "bool",
    "limit_all_four_components": "bool",
    "limit_top_coded_age": "bool",
    "limit_needs_linked_pia": "bool",
    "spouse_person_id": "Int64",
}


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
    claim_age, eligibility_year, spouse_person_id and linked_worker_person_id
    are nullable Int64. worker_type holds Python strings in the installed
    pandas' default string dtype, as the reader's text columns do: str on
    pandas 3 and object on pandas 2. limit_two_reasons,
    limit_all_four_components, limit_top_coded_age and limit_needs_linked_pia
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


def _worker_type(retirement, disability, age):
    if retirement > 0:
        if disability > 0:
            return "two_worker_amounts"
        if age < EARLIEST_CLAIM_AGE:
            return "retirement_before_62"
        return "retired_worker"
    return "disabled_worker" if disability > 0 else "none"


@dataclass(frozen=True)
class _Inference:
    payment_year: int
    cola_rates: Mapping[int, Number]
    params: SSAParameters
    award_shares: AwardShares
    age_shares: AgeShares
    seed: int

    def worker_pias(self, kind, monthly, person_id, age, birth_year, sex):
        """Claim age, factor, eligibility year and PIAs in the two years."""
        claim_age = eligibility = pd.NA
        initial = None
        if kind == "retired_worker":
            amount = monthly[0]
            claim_age = _int64(
                draw_claim_age(
                    person_id,
                    age,
                    birth_year,
                    sex,
                    award_shares=self.award_shares,
                    seed=self.seed,
                )
            )
            factor = retired_worker_claim_factor(
                12 * claim_age, birth_year, self.params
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
            return pd.NA, None, pd.NA, None, None

        current = infer_pia(
            amount,
            cola_rates=self.cola_rates,
            eligibility_year=self.payment_year,
            payment_year=self.payment_year,
            claim_factor=factor,
        )
        return claim_age, factor, eligibility, initial, current


def _person_rows(
    persons: pd.DataFrame, rules: _Inference
) -> pd.DataFrame | str:
    for column in _REQUIRED:
        if column not in persons:
            return _failure(f"missing {column}", len(persons))
    duplicates = int(persons.person_id.duplicated(keep=False).sum())
    if duplicates:
        return _failure("duplicate person_id", duplicates)

    rows = []
    failures = {}
    for row in persons.loc[:, _REQUIRED].itertuples(index=False):
        try:
            step = "person_id"
            person_id = _int64(_whole(row.person_id))
            step = "spouse_person_id"
            spouse = row.spouse_person_id
            spouse = pd.NA if pd.isna(spouse) else _int64(_whole(spouse))
            step = "source_year"
            _whole(row.source_year)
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

            step = "worker PIA"
            kind = _worker_type(monthly[0], monthly[1], age)
            worker = rules.worker_pias(
                kind, monthly, person_id, age, birth_year, sex
            )
            step = "limit flags"
            rows.append(
                (
                    person_id,
                    *monthly,
                    age,
                    birth_year,
                    kind,
                    *worker,
                    limits.has_two_reasons(
                        row.cps_ss_reason_1, row.cps_ss_reason_2
                    ),
                    limits.has_all_four_components(*annual),
                    limits.is_top_coded(recorded_age),
                    limits.needs_linked_pia(annual[2], annual[3]),
                    spouse,
                )
            )
        except Exception:
            # Keep no exception object, even for a caller-supplied error.
            failures[step] = failures.get(step, 0) + 1

    if failures:
        return ", ".join(
            _failure(f"{step} failed", n) for step, n in failures.items()
        )
    return pd.DataFrame(
        rows, index=persons.index, columns=list(_ROW_DTYPES)
    ).astype(_ROW_DTYPES)


def _link_workers(stock: pd.DataFrame) -> None:
    workers = stock.loc[stock.pia_in_payment_year.notna(), "person_id"]
    spouse = stock.spouse_person_id
    stock["linked_worker_person_id"] = spouse.where(
        (stock.monthly_dependents > 0)
        & (spouse != stock.person_id)
        & spouse.isin(workers)
    )


def _limit_counts(
    stock: pd.DataFrame, source_year: pd.Series, payment_year: int
) -> Mapping[str, LimitCount]:
    has_pia = stock.pia_in_payment_year.notna()
    dependent = stock.monthly_dependents > 0
    survivor = stock.monthly_survivors > 0
    receiving = dependent | survivor | (stock.worker_type != "none")
    masks = {
        "dual_entitlement_proxy": has_pia & stock.limit_two_reasons,
        "synthetic_split": stock.limit_all_four_components,
        "linked_pia_needed": stock.limit_needs_linked_pia,
        "top_coded_age": has_pia & stock.limit_top_coded_age,
        "disability_onset_not_observed": stock.worker_type
        == "disabled_worker",
        "two_worker_amounts": stock.worker_type == "two_worker_amounts",
        "retirement_before_62": stock.worker_type == "retirement_before_62",
        "income_year_differs": receiving & (source_year != payment_year),
        "dependent_without_linked_worker": dependent
        & stock.linked_worker_person_id.isna(),
        "survivor_without_worker": survivor,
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
    award_shares: AwardShares,
    age_shares: AgeShares,
    seed: int,
) -> StartingStock:
    """Assemble the reader's person table without opening a file.

    All four monthly components must be within the PIA amount domain.
    payment_year and every integer column of the result's persons must
    fit in int64. The seed may lie outside int64, but a draw needs it
    written in decimal within Python's digit limit. Share lookups are
    cached only for this call. Row failures count the first failed step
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
        rules = _Inference(
            payment_year,
            cola_rates,
            params,
            _cached_shares(award_shares),
            _cached_shares(age_shares),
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
            counts = _limit_counts(stock, persons.source_year, payment_year)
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
        error = _failure(f"{step} failed", size)
    try:
        raise StockAssemblyError(error)
    except StockAssemblyError as clean:
        # Raising chains whatever the caller is handling. A bare raise
        # does not chain it again.
        clean.__cause__ = clean.__context__ = None
        raise
