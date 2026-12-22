"""SSI1 parameters under 42 U.S.C. 1382f(a), without computing SSI.

Each amount carries its own exact ``Fraction`` annual value. When Title II
benefits increase, paragraph (1) restores the prior rounding loss and
paragraph (2) increases the restored amount, then floors it to a multiple
of $12. Percentages are percentage points (``"2.8"`` means 2.8 percent),
never binary floats. A COLA effective in December Y supplies the amounts
payable from January Y + 1. Callers must select the last realized year
(2026 or 2027) and every COLA input.
SSA's captured determination table supplies each seed's unrounded amount.

This module applies each percentage exactly as given and never rounds it.
Supply the Title II increase as 415(i) determines it. Round the underlying
CPI and wage changes to the nearest tenth of a percentage point, as
415(i)(1)(D)–(E) requires. When 415(i)(5) adds a further increase in the
same December, supply the two increases compounded as one percentage: 2
percent followed by 1 percent is ``"3.02"``.

The bundled POMS supplement charts end in 2026, a year before the last
federal seed. To project federal amounts and supplements together, select
2026 as the last realized year.

Invariants, checked by examples, Hypothesis and captured-source replays:
* Rounded annual amounts are multiples of $12; monthly amounts are whole
  dollars equal to annual rounded / 12.
* Rounded <= unrounded, with a gap less than $12.
* Path independence: the unrounded result equals the seed times the
  compound product; only that result determines the rounded amount.
* Rounding never compounds: a prior rounding loss cannot reduce later
  unrounded amounts. A zero effective percentage changes neither amount.
* Raising any effective percentage never lowers a later amount.
* Without a Title II increase, both amounts stay unchanged on either basis.
  For a positive increase, CPI uses the stated percentage and wage uses
  the larger of the stated percentage and CPI (1382f(a), 415(i)).
* Nominal resource limits and income exclusions never follow COLAs.
* A chart that D4 dates after the realized year is unavailable.
  Frozen supplements retain identical D4 cells, missing values, flags and
  named date alternatives in every projected year, with the assumption
  STATE_SUPPLEMENTS_FROZEN_AT_LAST_REALIZED_YEAR on each result.
* Identical arguments give identical results. Invalid amounts, percentages,
  years, bases, missing CPI inputs and discontinuous paths refuse by name;
  no required argument falls back to a default.
* SSI1 requires exact record types. Frozen supplements require tuples of
  tables and cells. The projection accepts an iterable of COLA steps and
  copies it into a tuple. Years and rounded annual dollars are plain
  integers. Other amounts and percentages are plain int, str, Decimal or
  Fraction values, and a Fraction holds two plain integers. Names and
  codes are nonempty plain text. Each date option pairs a name with a
  date. Dates and living-arrangement definitions are nonempty plain text,
  or None where D4 found none. A subclass could change a derived value, or
  equal one number and convert to another.
* The SSI0 adapter requires ProjectedParameters with finite monthly rates.
  Its keys equal SSI0's certified OVERRIDABLE_PARAMETERS. FBR and
  income exclusions use monthly dollars, resources use stock dollars, and
  earned_share is one-half. The essential-person amount has no certified
  override and is omitted. Supplements have no certified override either.
* Published monthly individual/couple history matches January 1984–2027.
  SSA lists July effective amounts through 1983. The $12 rounding amendment
  took effect October 1, 1982. The replay starts with the separate July
  1983 increases under 1382f(c).
  Starting from 2026 reproduces SSA's 2027 unrounded values to the cent.
  Starting from July 1983 leaves the 2027 annual carry short by $0.02 for
  individuals and $0.01 for couples. The captures do not publish SSA's
  unrounded carry year by year.

Nominal amounts come from the pinned Cornell LII captures: 42 U.S.C.
1382(a)(3)(A)–(B), $3,000/$2,000 from January 1, 1989;
1382a(b)(2)(A), $240 per year; and 1382a(b)(4)(C), $780 per year plus
one-half of remaining earned income. SSI0's certified monthly scale is
shown in its inventory and invented policy fixture. This module does not
select eligibility, compute countable income or calculate a benefit.

Frozen POMS cells describe federally administered SI 01415 charts only.
Their source year and effective dates remain unchanged; ``year`` on the
wrapper is the projection year. Published FBR/total columns remain source
context, not projected federal amounts. No source amount is logged.
"""

from __future__ import annotations

import json
import math
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from decimal import Decimal
from enum import Enum
from fractions import Fraction
from pathlib import Path

from ..aggregate_poms import (
    parse_poms,
    poms_code_alternatives,
    poms_living_arrangements,
)
from ..aggregate_tables import (
    AggregateCell,
    TableSpec,
    read_verified,
)

STATE_SUPPLEMENTS_FROZEN_AT_LAST_REALIZED_YEAR = (
    "STATE_SUPPLEMENTS_FROZEN_AT_LAST_REALIZED_YEAR"
)
_ROOT = Path(__file__).resolve().parents[4]
_POMS_REGISTRY = Path(
    "data/external/snapshots/income_resources_d4_v1/poms_registry.json"
)
Exact = int | str | Decimal | Fraction


class ParameterError(ValueError):
    """A named refusal, with no inferred replacement input."""

    def __init__(self, condition: str, detail: str):
        self.condition = condition
        super().__init__(f"{condition}: {detail}")


def _exact(value: Exact, condition: str) -> Fraction:
    # Compare types by identity, because a metaclass can redefine equality.
    if not any(type(value) is t for t in (int, str, Decimal, Fraction)):
        raise ParameterError(condition, "Supply a finite exact value")
    if type(value) is Decimal and not value.is_finite():
        raise ParameterError(condition, "Supply a finite exact value")
    try:
        number = Fraction(value)
    except (ValueError, ZeroDivisionError, OverflowError) as exc:
        raise ParameterError(condition, "Supply a finite exact value") from exc
    # A Fraction keeps whatever integers built it, subclasses included.
    top, bottom = number.numerator, number.denominator
    if type(top) is not int or type(bottom) is not int or bottom <= 0:
        raise ParameterError(condition, "Supply a finite exact value")
    number = Fraction(top, bottom)
    if number < 0:
        raise ParameterError(condition, "Negative values are unsupported")
    return number


def _require_record(value: object, expected: type, condition: str) -> None:
    if type(value) is not expected:
        raise ParameterError(condition, f"Supply an exact {expected.__name__}")


def _require_records(values: object, expected: type, condition: str) -> None:
    """Require a tuple, since a generator would empty after this check."""
    _require_record(values, tuple, condition)
    for value in values:
        _require_record(value, expected, condition)


def _require_names(*values: object) -> None:
    if not all(type(value) is str and value for value in values):
        raise ParameterError(
            "STATE_SUPPLEMENT_UNAVAILABLE", "Name a chart/code"
        )


def _year(value: int) -> int:
    if type(value) is not int or not (1000 <= value <= 9999):
        raise ParameterError(
            "INVALID_YEAR", "Supply a four-digit integer year"
        )
    return value


class COLABasis(str, Enum):
    CPI = "cpi"
    WAGE = "wage"


@dataclass(frozen=True)
class COLAStep:
    """An increase effective in December, with every basis input explicit.

    ``percentage`` is the determined Title II increase, including any
    further increase under 415(i)(5). ``cpi_percentage`` is the increase
    that the CPI basis would have given. Round the underlying CPI and wage
    changes to the nearest tenth of a percentage point before building a
    step, because a step keeps the exact values it receives.
    """

    effective_year: int
    percentage: Exact
    basis: COLABasis | str
    cpi_percentage: Exact | None

    def __post_init__(self):
        _year(self.effective_year)
        object.__setattr__(
            self, "percentage", _exact(self.percentage, "INVALID_PERCENTAGE")
        )
        if type(self.basis) is not str and type(self.basis) is not COLABasis:
            raise ParameterError("INVALID_BASIS", "Name CPI or wage")
        try:
            basis = COLABasis(self.basis)
        except ValueError as exc:
            raise ParameterError("INVALID_BASIS", "Name CPI or wage") from exc
        object.__setattr__(self, "basis", basis)
        if self.cpi_percentage is None:
            if basis == COLABasis.WAGE:
                raise ParameterError(
                    "MISSING_CPI_PERCENTAGE", "Wage basis requires CPI"
                )
        else:
            object.__setattr__(
                self,
                "cpi_percentage",
                _exact(self.cpi_percentage, "INVALID_PERCENTAGE"),
            )

    @property
    def effective_percentage(self) -> Fraction:
        if self.basis == COLABasis.WAGE and self.percentage > 0:
            return max(self.percentage, self.cpi_percentage)
        return self.percentage


@dataclass(frozen=True)
class AnnualAmount:
    """One listed amount's rounded dollars and separate unrounded carry."""

    annual_rounded: int
    annual_unrounded: Exact

    def __post_init__(self):
        unrounded = _exact(self.annual_unrounded, "INVALID_AMOUNT")
        rounded = self.annual_rounded
        if (
            type(rounded) is not int
            or rounded < 0
            or rounded % 12
            or not 0 <= unrounded - rounded < 12
        ):
            raise ParameterError(
                "INVALID_AMOUNT", "Rounded annual dollars must floor the carry"
            )
        object.__setattr__(self, "annual_unrounded", unrounded)

    @property
    def monthly(self) -> int:
        return self.annual_rounded // 12


def annual_amount(unrounded: Exact) -> AnnualAmount:
    """Floor an exact annual amount once, retaining its entire carry."""
    value = _exact(unrounded, "INVALID_AMOUNT")
    return AnnualAmount((value // 12) * 12, value)


def statutory_step(amount: AnnualAmount, cola: COLAStep) -> AnnualAmount:
    """Apply both paragraphs of 1382f(a) to one separately carried amount."""
    _require_record(amount, AnnualAmount, "INVALID_AMOUNT")
    _require_record(cola, COLAStep, "INVALID_COLA_STEP")
    percentage = cola.effective_percentage
    if percentage == 0:
        return amount
    # (1) rounded + (unrounded - rounded) restores the entire prior loss.
    restored = amount.annual_rounded + (
        amount.annual_unrounded - amount.annual_rounded
    )
    # (2) Increase first, then floor. The carry is never floored or quantized.
    return annual_amount(restored * (1 + percentage / 100))


@dataclass(frozen=True)
class NominalAmounts:
    """Statutory dollar amounts fixed since 1989, with annual exclusions."""

    resource_individual: int = field(default=2000, init=False)
    resource_couple: int = field(default=3000, init=False)
    general_annual: int = field(default=240, init=False)
    earned_annual: int = field(default=780, init=False)
    earned_share: Fraction = field(default=Fraction(1, 2), init=False)


@dataclass(frozen=True)
class ProjectedParameters:
    year: int
    individual: AnnualAmount
    couple: AnnualAmount
    essential_person: AnnualAmount
    nominal: NominalAmounts = field(default_factory=NominalAmounts, init=False)

    def __post_init__(self):
        _year(self.year)
        for amount in (self.individual, self.couple, self.essential_person):
            _require_record(amount, AnnualAmount, "INVALID_AMOUNT")
        _require_record(
            self.nominal, NominalAmounts, "INVALID_PROJECTED_PARAMETERS"
        )


def seed_unrounded(
    year: int, *, root: Path | None = None
) -> Mapping[str, Fraction]:
    """Read SSA's verified published seed from the supplied checkout."""
    from .parameter_evidence import seed_unrounded as read_seed

    return read_seed(year, root=root)


def project_parameters(
    *,
    last_realized_year: int,
    cola_path: Iterable[COLAStep],
    root: Path | None = None,
) -> tuple[ProjectedParameters, ...]:
    """Return later January amounts on a contiguous December COLA path.

    The path may be supplied in any order; repeated or missing effective
    years refuse. No backcast or implicit zero-COLA year is inserted.
    Installed callers must pass the checkout containing the SSI1 captures
    as ``root``. A source checkout defaults to its own captures.
    The federal seeds cover 2026 and 2027, but the bundled supplement
    charts end in 2026. Select 2026 to project both from the same year.
    """
    _year(last_realized_year)
    if last_realized_year not in (2026, 2027):
        raise ParameterError("UNSUPPORTED_SEED", "Select SSA 2026 or 2027")
    if isinstance(cola_path, (str, bytes, bytearray)):
        raise ParameterError("INVALID_COLA_PATH", "Supply explicit steps")
    try:
        steps = tuple(cola_path)
    except TypeError as exc:
        raise ParameterError(
            "INVALID_COLA_PATH", "Supply explicit steps"
        ) from exc
    by_year = {}
    for step in steps:
        _require_record(step, COLAStep, "INVALID_COLA_STEP")
        if step.effective_year < last_realized_year:
            raise ParameterError("YEAR_BEFORE_SEED", "No COLA before the seed")
        _year(step.effective_year + 1)
        if step.effective_year in by_year:
            raise ParameterError("DUPLICATE_COLA_YEAR", "One COLA per year")
        by_year[step.effective_year] = step
    ordered = sorted(by_year)
    if ordered and ordered != list(range(last_realized_year, ordered[-1] + 1)):
        raise ParameterError("MISSING_COLA_YEAR", "Every year needs a COLA")
    seeds = seed_unrounded(last_realized_year, root=root)
    amounts = {
        name: annual_amount(seeds[name])
        for name in ("individual", "couple", "essential_person")
    }
    output = []
    for year in ordered:
        amounts = {
            name: statutory_step(amount, by_year[year])
            for name, amount in amounts.items()
        }
        output.append(ProjectedParameters(year + 1, **amounts))
    return tuple(output)


def ssi0_overrides(parameters: ProjectedParameters) -> dict[str, int | float]:
    """Return all seven certified SSI0 scalars in the engine's monthly scale."""
    _require_record(
        parameters, ProjectedParameters, "INVALID_PROJECTED_PARAMETERS"
    )
    individual = parameters.individual.monthly
    couple = parameters.couple.monthly
    for rate in (individual, couple):
        try:
            finite = math.isfinite(rate)
        except OverflowError:
            finite = False
        if not finite:
            raise ParameterError(
                "SSI0_OVERRIDE_OUT_OF_RANGE",
                "Monthly benefit rates must be finite in SSI0",
            )
    nominal = parameters.nominal
    return {
        "gov.ssa.ssi.amount.individual": individual,
        "gov.ssa.ssi.amount.couple": couple,
        "gov.ssa.ssi.eligibility.resources.limit.individual": nominal.resource_individual,
        "gov.ssa.ssi.eligibility.resources.limit.couple": nominal.resource_couple,
        "gov.ssa.ssi.income.exclusions.general": nominal.general_annual // 12,
        "gov.ssa.ssi.income.exclusions.earned": nominal.earned_annual // 12,
        # One-half has an exact binary representation and is JSON-compatible.
        "gov.ssa.ssi.income.exclusions.earned_share": float(
            nominal.earned_share
        ),
    }


def _supplement_years(last_realized_year: int, year: int) -> None:
    _year(last_realized_year)
    _year(year)
    if year < last_realized_year:
        raise ParameterError("YEAR_BEFORE_SEED", "No supplement backcast")


@dataclass(frozen=True)
class FrozenSupplementTable:
    """Unmodified D4 cells and unresolved choices, never a chosen date."""

    table: str
    cells: tuple[AggregateCell, ...] = field(repr=False)
    date_options: tuple[tuple[str, str | None], ...]
    living_arrangement_definition: str | None = field(repr=False)

    def __post_init__(self):
        _require_names(self.table)
        _require_records(
            self.cells, AggregateCell, "STATE_SUPPLEMENT_UNAVAILABLE"
        )
        _require_records(
            self.date_options, tuple, "STATE_SUPPLEMENT_UNAVAILABLE"
        )
        for option in self.date_options:
            if len(option) != 2:
                raise ParameterError(
                    "STATE_SUPPLEMENT_UNAVAILABLE", "Pair each name and date"
                )
            name, date = option
            _require_names(name)
            if date is not None:
                _require_names(date)
        if self.living_arrangement_definition is not None:
            _require_names(self.living_arrangement_definition)


@dataclass(frozen=True)
class FrozenSupplements:
    year: int
    last_realized_year: int
    state: str
    claimant_type: str
    code: str
    tables: tuple[FrozenSupplementTable, ...]
    assumptions: tuple[str, ...] = field(
        default=(STATE_SUPPLEMENTS_FROZEN_AT_LAST_REALIZED_YEAR,), init=False
    )

    def __post_init__(self):
        _supplement_years(self.last_realized_year, self.year)
        _require_names(self.state, self.claimant_type, self.code)
        _require_records(
            self.tables, FrozenSupplementTable, "STATE_SUPPLEMENT_UNAVAILABLE"
        )

    @property
    def cells(self) -> tuple[AggregateCell, ...]:
        return tuple(cell for table in self.tables for cell in table.cells)


def frozen_state_supplements(
    *,
    last_realized_year: int,
    year: int,
    state: str,
    claimant_type: str,
    code: str,
    root: Path | None = None,
) -> FrozenSupplements:
    """Expose only the last realized year's represented State/code charts.

    A chart in that section qualifies when D4 dates it by year end or
    leaves its date unresolved. Unresolved dates keep their alternatives.
    The bundled sections cover 1999–2026, so 2027 refuses as the last
    realized year, while ``year`` may be later. No earlier section supplies
    a missing state, claimant or code. Cells and definitions use the same
    verified bytes. Definitions remain None when D4 leaves them open.
    Cells retain their original year, missing values, footnotes and dates.
    """
    _supplement_years(last_realized_year, year)
    _require_names(state, claimant_type, code)
    directory = root if root is not None else _ROOT
    # Read only D4 part 1, without loading unrelated registry fragments.
    entries = json.loads((directory / _POMS_REGISTRY).read_text())
    specs = []
    for entry in entries:
        selector = entry.get("selector", {})
        if (
            entry.get("parser") != "poms"
            or entry.get("record_kind", "table") != "table"
            or selector.get("nominal_year") != last_realized_year
            or selector.get("state") != state
            or selector.get("claimant_type") != claimant_type
        ):
            continue
        effective_from = selector.get("effective_from")
        if (
            effective_from is not None
            and effective_from > f"{last_realized_year:04d}-12-31"
        ):
            continue
        entry = dict(entry)
        for key in ("units", "years", "geography"):
            entry[key] = tuple(entry[key])
        specs.append(TableSpec(**entry))
    tables = []
    for spec in specs:
        payload = read_verified(spec, directory)
        cells = parse_poms(spec, payload)
        selected = []
        for cell in cells:
            components = cell.row_key.split(" | ")
            state_codes = [
                part.removeprefix("State OS code=")
                for part in components
                if part.startswith("State OS code=")
            ]
            if any(code in poms_code_alternatives(c) for c in state_codes):
                selected.append(cell)
        if selected:
            definitions = poms_living_arrangements(spec, payload)
            tables.append(
                FrozenSupplementTable(
                    spec.identifier,
                    tuple(selected),
                    tuple(spec.selector.get("date_options", {}).items()),
                    definitions.get(code),
                )
            )
    if not tables:
        raise ParameterError(
            "STATE_SUPPLEMENT_UNAVAILABLE",
            "No federally administered chart for that realized year/state/code; "
            "state-administered programs are not represented",
        )
    return FrozenSupplements(
        year, last_realized_year, state, claimant_type, code, tuple(tables)
    )
