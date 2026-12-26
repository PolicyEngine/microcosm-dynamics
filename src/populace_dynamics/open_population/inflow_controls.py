"""Read V.A2 and size immigrant cohorts under explicit OP3 conventions.

Implement docs/design/open_population.md §§2.3, 2.7, 3.1, 5.4, 7 and 8
(lines 87–89, 123, 163, 362–363, 449 and 471–473). The reader checks the
entire pinned UTF-8 CSV and keeps the selected alternative. The universe
bridge serves either direction. Only resident inflows size schedules.
Sources describe caller-supplied records. We cannot verify their admission
or infer which conventions the projection will actually use.

Use ordinary mappings, nonblank component names, signed 64-bit integer
coordinates and finite real quantities representable as floats. Supply the
sealed donor schema (engine/entrant_schedule.py:141–182) in a pandas frame
with unique string columns, distinct integer person IDs, integer ages and
source years, and immutable scalar cells. Only columns the sealed schedule
doesn't read may hold missing cells.

Require zero or a normal binary64 value (at least np.finfo(float).tiny)
for each donor weight, control, universe factor, scheduled amount, entrant
weight, donor share and term in mean survival. Reject positive amounts
that underflow to zero. Probabilities can be smaller. With every exposure
at zero, expected year-end weight equals the control up to ordinary rounding.

Each callback takes a copy of the full donor frame and an activation year.
Return a one-dimensional sequence, NumPy array or pandas Series in row
order, including zero-weight donors. We ignore index labels. Callbacks must
respect donor identity under permutation and deterministically return the
projection's risks at entry age. We check shape and values. We cannot
verify those semantic promises or isolate arbitrary callback side effects.
An exit law sized to controls can depend on the scheduled weights. We take
its risks as given, so the caller settles that loop.
"""

from __future__ import annotations

import csv
import hashlib
import io
import math
import re
from collections.abc import Callable, Iterable, Mapping, Sequence
from copy import deepcopy
from dataclasses import InitVar, dataclass, field
from decimal import Decimal, InvalidOperation
from numbers import Integral, Real
from pathlib import Path
from types import MappingProxyType
from typing import Any

import numpy as np
import pandas as pd

from populace_dynamics.engine.entrant_schedule import (
    ENTRY_KIND_IMMIGRANT,
    EntrantSchedule,
    _validate_donor,
    build_entrant_schedule,
)
from populace_dynamics.engine.loop import SyntheticPersonIdAllocator
from populace_dynamics.open_population.conventions import (
    ComponentControls,
    ControlDirection,
    ControlUniverse,
    ConventionSource,
    ConventionStatus,
    ExitTimingConvention,
)
from populace_dynamics.open_population.errors import (
    ControlSourceUnavailable,
    IdOrStreamCollision,
    OpenPopulationError,
    TimingBridgeUnresolved,
    UniverseBridgeUnresolved,
)

VA2_ALTERNATIVES = ("history", "intermediate", "low_cost", "high_cost")
VA2_INFLOW_COMPONENTS = ("lpr", "temporary_or_unlawfully_present")
_FIELDS = (
    "lpr_inflow",
    "lpr_outflow",
    "lpr_adjustments",
    "lpr_net",
    "other_inflow",
    "other_outflow",
    "other_adjustments",
    "other_net",
    "total_net",
)
_COLUMNS = ("year", "alternative", *_FIELDS)
#: Donor codes the sealed schedule copies without checking them.
_DONOR_CODES = ("peinusyr", "prcitshp", "penatvty")
#: What a donor may say about its family. The sealed schedule copies none.
_FAMILY = (
    "marital_status",
    "spouse_person_id",
    "partner_person_id",
    "parent_person_id",
    "second_parent_person_id",
    "household_id",
    "parity",
)
#: The one date at which the loop reads an entry age: it ages an arrival
#: once in its first year (engine/entrant_schedule.py:14–22).
ENTRY_AGE_AS_OF = "december_31_before_arrival"
_DECIMAL = re.compile(
    r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[Ee][+-]?[0-9]+)?"
)
_INT64 = np.iinfo(np.int64)
_TINY = np.finfo(float).tiny


def _is_integer(value: object) -> bool:
    return isinstance(value, Integral) and not isinstance(
        value, (bool, np.bool_, np.timedelta64)
    )


def _integer(value: object, refusal: type[OpenPopulationError]) -> int:
    if not _is_integer(value) or not _INT64.min <= int(value) <= _INT64.max:
        raise refusal("expected a signed 64-bit integer")
    return int(value)


def _number(
    value: object, refusal: type[OpenPopulationError], what: str
) -> float:
    if not isinstance(value, Real) or isinstance(
        value, (bool, np.bool_, np.timedelta64)
    ):
        raise refusal(f"{what} must be a real number")
    try:
        result = float(value)
    except (OverflowError, ValueError, TypeError) as error:
        raise refusal(f"{what} cannot be represented") from error
    if not math.isfinite(result) or (result == 0 and value != 0):
        raise refusal(f"{what} must be finite and representable")
    return result


def _check_amount(
    value: float | np.ndarray,
    refusal: type[OpenPopulationError],
    what: str,
    zero: bool | np.ndarray = True,
) -> None:
    """Allow zero only where the inputs permit an exact zero."""
    valid = (value >= _TINY) | ((value == 0) & zero)
    if not np.all(valid & np.isfinite(value)):
        raise refusal(f"{what} must be zero or a positive normal float")


def _cell(name: str, text: str) -> float:
    if not _DECIMAL.fullmatch(text):
        raise ControlSourceUnavailable(f"invalid V.A2 number in {name}")
    exact = Decimal(text)
    value = float(exact)
    if not math.isfinite(value) or (value == 0 and exact):
        raise ControlSourceUnavailable(f"unrepresentable V.A2 {name}")
    if name.endswith(("_inflow", "_outflow")):
        _check_amount(value, ControlSourceUnavailable, name)
    return value


def _parse(
    content: bytes, alternative: str
) -> Mapping[int, Mapping[str, float]]:
    """Check every alternative before exposing any control (§2.7)."""
    reader = csv.reader(
        io.StringIO(content.decode("utf-8"), newline=""), strict=True
    )
    header = next(reader, [])
    if len(header) != len(_COLUMNS) or set(header) != set(_COLUMNS):
        raise ControlSourceUnavailable(
            "expected each V.A2 column exactly once"
        )

    seen = set()
    selected = {}
    for fields in reader:
        if len(fields) != len(header):
            raise ControlSourceUnavailable("wrong V.A2 row length")
        row = dict(zip(header, fields, strict=True))
        if not re.fullmatch(r"[+-]?[0-9]+", row["year"]):
            raise ControlSourceUnavailable("expected an integer V.A2 year")
        year = _integer(int(row["year"]), ControlSourceUnavailable)
        label = row["alternative"]
        if label not in VA2_ALTERNATIVES:
            raise ControlSourceUnavailable("unknown V.A2 alternative")
        if (year, label) in seen:
            raise ControlSourceUnavailable(
                "duplicate V.A2 year and alternative"
            )
        seen.add((year, label))
        amounts = {name: _cell(name, row[name]) for name in _FIELDS}
        if label == alternative:
            selected[year] = MappingProxyType(amounts)
    if not selected:
        raise ControlSourceUnavailable(
            "no rows for the selected V.A2 alternative"
        )
    return MappingProxyType(dict(sorted(selected.items())))


@dataclass(frozen=True, slots=True)
class VA2Table:
    """Keep all nine amounts per selected year in thousands (§2.7).

    The design records only titles and headers. We impose no accounting
    identities on the transcription.
    """

    content: InitVar[bytes]
    alternative: str
    sha256: str
    source: ConventionSource
    rows: Mapping[int, Mapping[str, float]] = field(init=False)

    def __post_init__(self, content: bytes) -> None:
        if (
            type(content) is not bytes
            or type(self.sha256) is not str
            or hashlib.sha256(content).hexdigest() != self.sha256
        ):
            raise ControlSourceUnavailable("V.A2 SHA-256 mismatch")
        if (
            type(self.alternative) is not str
            or self.alternative not in VA2_ALTERNATIVES
        ):
            raise ControlSourceUnavailable("unknown V.A2 alternative")
        if type(self.source) is not ConventionSource:
            raise ControlSourceUnavailable("V.A2 needs a convention source")
        try:
            rows = _parse(content, self.alternative)
        except ControlSourceUnavailable:
            raise
        except (csv.Error, ValueError, InvalidOperation, OverflowError) as err:
            raise ControlSourceUnavailable(
                "invalid V.A2 transcription"
            ) from err
        object.__setattr__(self, "rows", rows)

    def _controls(self, direction: ControlDirection) -> ComponentControls:
        return ComponentControls(
            {
                (year, component): row[f"{prefix}_{direction.value}"]
                for year, row in self.rows.items()
                for component, prefix in zip(
                    VA2_INFLOW_COMPONENTS, ("lpr", "other"), strict=True
                )
            },
            direction,
            ControlUniverse.SOCIAL_SECURITY_AREA,
            self.source,
        )

    def inflow(self) -> ComponentControls:
        """Return gross inflow only (§§2.3 and 10, decision 2)."""
        return self._controls(ControlDirection.INFLOW)

    def outflow(self) -> ComponentControls:
        """Return gross outflow only for the separate exit law."""
        return self._controls(ControlDirection.OUTFLOW)


def read_va2(
    path: str | Path,
    *,
    alternative: str,
    expected_sha256: str,
    source: ConventionSource,
) -> VA2Table:
    """Read once and check a lowercase hexadecimal digest before parsing.

    Supply the exact column set in any order, integer years, and decimal
    amounts (optionally signed or in scientific notation).
    """
    try:
        content = Path(path).read_bytes()
    except (OSError, ValueError, TypeError) as error:
        raise ControlSourceUnavailable("cannot read V.A2") from error
    return VA2Table(content, alternative, expected_sha256, source)


def _component(name: object, refusal: type[OpenPopulationError]) -> str:
    if type(name) is not str or not name.strip():
        raise refusal("a component needs a nonblank name")
    return name


@dataclass(frozen=True, slots=True)
class UniverseBridge:
    """Convert area controls to resident controls by year and component (§8)."""

    factors: Mapping[tuple[int, str], float]
    source: ConventionSource

    def __post_init__(self) -> None:
        if type(self.source) is not ConventionSource or not isinstance(
            self.factors, Mapping
        ):
            raise UniverseBridgeUnresolved(
                "supply a factor mapping and its source"
            )
        factors = {}
        for key, value in self.factors.items():
            if not isinstance(key, tuple) or len(key) != 2:
                raise UniverseBridgeUnresolved(
                    "expected (year, component) keys"
                )
            year = _integer(key[0], UniverseBridgeUnresolved)
            name = _component(key[1], UniverseBridgeUnresolved)
            factor = _number(value, UniverseBridgeUnresolved, "factor")
            _check_amount(factor, UniverseBridgeUnresolved, "factor")
            if (year, name) in factors:
                raise UniverseBridgeUnresolved("duplicate universe factor")
            factors[year, name] = factor
        object.__setattr__(self, "factors", MappingProxyType(factors))

    def require_frozen(self) -> None:
        """Require a registered universe bridge (§8)."""
        self.source.require_frozen(UniverseBridgeUnresolved, "universe bridge")

    def apply(self, controls: ComponentControls) -> ComponentControls:
        """Keep the direction, both source names and the weaker status."""
        if type(controls) is not ComponentControls:
            raise ControlSourceUnavailable("expected component controls")
        controls.require_universe(ControlUniverse.SOCIAL_SECURITY_AREA)
        amounts = {}
        for key, amount in controls.thousands.items():
            _check_amount(amount, ControlSourceUnavailable, "area control")
            if key not in self.factors:
                raise UniverseBridgeUnresolved(f"no universe factor for {key}")
            factor = self.factors[key]
            result = amount * factor
            _check_amount(
                result,
                UniverseBridgeUnresolved,
                f"control for {key}",
                zero=amount == 0 or factor == 0,
            )
            amounts[key] = result

        statuses = (controls.source.status, self.source.status)
        status = min(statuses, key=tuple(ConventionStatus).index)
        return ComponentControls(
            amounts,
            controls.direction,
            ControlUniverse.RESIDENT_ROSTER,
            ConventionSource(
                f"{controls.source.record} via {self.source.record}", status
            ),
        )


class InvalidInflowDonor(OpenPopulationError):
    """Refuse a donor that cannot identify and weight the entrant pool."""

    code = "INVALID_INFLOW_DONOR"


class InvalidInflowSchedule(OpenPopulationError):
    """Refuse an invalid schedule request or unrepresentable cohort."""

    code = "INVALID_INFLOW_SCHEDULE"


class DonorFamilyDropped(OpenPopulationError):
    """Refuse family columns that the schedule wouldn't carry."""

    code = "DONOR_FAMILY_DROPPED"


class EntryAgeDateUnstated(OpenPopulationError):
    """Refuse donor ages without the date at which they hold."""

    code = "ENTRY_AGE_DATE_UNSTATED"


class NetMigrationOpen(OpenPopulationError):
    """Refuse to replace arrivals who also count toward the outflow."""

    code = "NET_MIGRATION_OPEN"


Probability = Callable[
    [pd.DataFrame, int], Sequence[float] | np.ndarray | pd.Series
]


def _resident_inflow(controls: ComponentControls) -> None:
    if type(controls) is not ComponentControls:
        raise ControlSourceUnavailable("expected component controls")
    if controls.direction is not ControlDirection.INFLOW:
        raise InvalidInflowSchedule("an immigrant schedule needs inflow")
    controls.require_universe(ControlUniverse.RESIDENT_ROSTER)
    for amount in controls.thousands.values():
        _check_amount(amount, ControlSourceUnavailable, "resident control")


def _dense_codes(cells: list[Any]) -> np.ndarray:
    """Keep exact integers through engine/entrant_schedule.py:317–319."""
    if all(map(_is_integer, cells)):
        lo, hi = min(map(int, cells)), max(map(int, cells))
        if _INT64.min <= lo and hi <= _INT64.max:
            return np.array(cells, dtype=np.int64)
        if 0 <= lo and hi <= np.iinfo(np.uint64).max:
            return np.array(cells, dtype=np.uint64)
    return np.array(cells, dtype=object)


def _donor_snapshot(
    donor: pd.DataFrame, *, infants: bool = False
) -> pd.DataFrame:
    """Check scalar types before the sealed validator coerces numbers.

    With ``infants`` an age of -1 passes: born in the year of arrival.
    """
    if (
        not isinstance(donor, pd.DataFrame)
        or not all(type(name) is str for name in donor.columns)
        or not donor.columns.is_unique
    ):
        raise InvalidInflowDonor("expected a donor frame with unique columns")
    frame = donor.copy(deep=True)
    try:
        # A nullable array can carry a NaN outside its missing-value mask.
        for name, column in frame.items():
            cells = list(column) if name in _DONOR_CODES else column
            for item in cells:
                if (
                    isinstance(item, np.void)
                    or not pd.api.types.is_scalar(item)
                    or (name in _DONOR_CODES and pd.isna(item))
                ):
                    raise InvalidInflowDonor(f"invalid scalar in {name}")
            if name in _DONOR_CODES and any(map(_is_integer, cells)):
                codes = _dense_codes(cells)
                frame[name] = pd.Series(codes, frame.index, dtype=codes.dtype)
        for name in ("person_id", "source_year", "entry_age"):
            frame[name] = np.array(
                [_integer(item, InvalidInflowDonor) for item in frame[name]],
                dtype=np.int64,
            )
        if frame["person_id"].duplicated().any():
            raise InvalidInflowDonor("duplicate donor person ID")
        weights = np.array(
            [_number(w, InvalidInflowDonor, "weight") for w in frame["weight"]]
        )
        _check_amount(weights, InvalidInflowDonor, "donor weight")
        frame["weight"] = weights
        with np.errstate(over="raise"):
            if infants:
                ages = frame["entry_age"].replace(-1, 0)
                _validate_donor(frame.assign(entry_age=ages))
            else:
                _validate_donor(frame)
    except InvalidInflowDonor:
        raise
    except (KeyError, ValueError, TypeError, ArithmeticError) as error:
        raise InvalidInflowDonor("invalid entrant donor") from error
    return frame


def _without_infants(frame: pd.DataFrame) -> tuple[pd.DataFrame, float]:
    """Set aside donors born in the year of arrival; return their share.

    A person enters at the end of the year before arrival, when they
    weren't born yet.
    """
    born = frame["entry_age"].to_numpy() == -1
    if not born.any():
        return frame, 0.0
    rest = frame.loc[~born].copy()
    if not (rest["weight"] > 0).any():
        raise InvalidInflowDonor(
            "every weighted donor was born in the year of arrival"
        )
    # The snapshot checked that the whole pool's weight is finite.
    return rest, float(frame.loc[born, "weight"].sum() / frame["weight"].sum())


def _unit(value: object, what: str) -> float:
    result = _number(value, TimingBridgeUnresolved, what)
    if not 0 <= value <= 1:
        raise TimingBridgeUnresolved(f"{what} must lie in [0, 1]")
    return result


def _probabilities(
    callback: Probability, donor: pd.DataFrame, year: int, what: str
) -> np.ndarray:
    """Check each scalar before NumPy can promote mixed types."""
    if not callable(callback):
        raise TimingBridgeUnresolved(f"{what} must be callable")
    try:
        values = callback(donor.copy(deep=True), year)
        if (
            not isinstance(values, (Sequence, np.ndarray, pd.Series))
            or isinstance(values, (str, bytes, bytearray))
            or getattr(values, "ndim", 1) != 1
            or len(values) != len(donor)
        ):
            raise TimingBridgeUnresolved(
                f"{what} needs one probability per donor"
            )
        return np.array(
            [_unit(value, what) for value in values], dtype=np.float64
        )
    except OpenPopulationError:
        raise
    except Exception as error:
        raise TimingBridgeUnresolved(f"{what} failed for {year}") from error


def _survival(
    donor: pd.DataFrame,
    year: int,
    timing: ExitTimingConvention,
    mortality_probability: Probability,
    annual_exit_probability: Probability,
) -> tuple[float, np.ndarray]:
    """Average joint survival with the seam's positive donor proportions.

    Return each donor's exit chance in the entry year beside it.
    """
    q = _probabilities(mortality_probability, donor, year, "mortality")
    annual = _probabilities(
        annual_exit_probability, donor, year, "annual exit"
    )
    positive = donor["weight"].to_numpy() > 0
    weights = donor.loc[positive, "weight"]
    try:
        with np.errstate(all="raise"):
            # Apply open_population/conventions.py:225–246 to every donor.
            e = timing.entry_year_probability(annual)
            total = float(weights.sum())
    except (ArithmeticError, ValueError) as error:
        raise TimingBridgeUnresolved("invalid donor survival") from error
    exits = e
    q, e = q[positive], e[positive]
    # Check even risk-free shares against engine/entrant_schedule.py:249–255.
    with np.errstate(under="ignore"):
        d = weights.to_numpy(dtype=np.float64) / total
        _check_amount(d, TimingBridgeUnresolved, "donor share", zero=False)
        if not q.any() and not e.any():
            return 1.0, exits
        surviving = d * (1 - q) * (1 - e)
    certain = (q == 1) | (e == 1)
    _check_amount(
        surviving, TimingBridgeUnresolved, "survival term", zero=certain
    )
    # Rounding the total weight can put the proportions' sum above one.
    return min(1.0, math.fsum(surviving)), exits


@dataclass(frozen=True, slots=True)
class TimingBridge:
    """Settle each component's exposure before pooling it (§§2.3, 5.4).

    ``arrival_exposure`` gives the share of the entry year's risk that a
    component's people face after the control counts them. Use 1 if the
    control counts them on arrival, which schedules the raw control. Use 0
    if it counts those who remain to year-end. For a share x, a control C
    schedules C / S ** (1 - x), where S is the donors' weighted mean of
    (1 - death) * (1 - entry-year exit).
    """

    arrival_exposure: Mapping[str, float]
    timing: ExitTimingConvention
    source: ConventionSource

    def __post_init__(self) -> None:
        if (
            type(self.source) is not ConventionSource
            or type(self.timing) is not ExitTimingConvention
        ):
            raise TimingBridgeUnresolved(
                "supply exit timing and an exposure source"
            )
        if not isinstance(self.arrival_exposure, Mapping):
            raise TimingBridgeUnresolved("supply an exposure mapping")
        exposures = {}
        for key, value in self.arrival_exposure.items():
            name = _component(key, TimingBridgeUnresolved)
            if name in exposures:
                raise TimingBridgeUnresolved("duplicate component exposure")
            exposures[name] = _unit(value, "exposure")
        object.__setattr__(
            self, "arrival_exposure", MappingProxyType(exposures)
        )

    def require_frozen(self) -> None:
        """Require both records behind entry-year exposure (§§3.1 and 8)."""
        self.source.require_frozen(TimingBridgeUnresolved, "arrival exposure")
        self.timing.source.require_frozen(
            TimingBridgeUnresolved, "exit timing"
        )

    def schedule_thousands(
        self,
        donor: pd.DataFrame,
        controls: ComponentControls,
        year: int,
        *,
        mortality_probability: Probability,
        annual_exit_probability: Probability,
    ) -> float:
        """Return pre-draw thousands for one year of resident inflow."""
        _resident_inflow(controls)
        year = _integer(year, InvalidInflowSchedule)
        total, _, _ = self._size(
            _donor_snapshot(donor),
            controls.for_year(year),
            year,
            mortality_probability,
            annual_exit_probability,
        )
        return total

    def _size(
        self,
        donor: pd.DataFrame,
        amounts: Mapping[str, float],
        year: int,
        mortality_probability: Probability,
        annual_exit_probability: Probability,
    ) -> tuple[float, float, np.ndarray]:
        """Return scheduled thousands, mean survival and each donor's exits."""
        missing = amounts.keys() - self.arrival_exposure.keys()
        if missing:
            raise TimingBridgeUnresolved(
                f"missing exposure for {sorted(missing)}"
            )
        survival, exits = _survival(
            donor,
            year,
            self.timing,
            mortality_probability,
            annual_exit_probability,
        )
        weights = []
        for name, amount in amounts.items():
            x = self.arrival_exposure[name]
            if survival == 0 and x < 1:
                raise TimingBridgeUnresolved(
                    "zero survival cannot recover stayers"
                )
            # Divide by S ** (1 - x) so the reciprocal need never overflow.
            # For x = 1 the denominator is one even at zero survival.
            weights.append(amount / survival ** (1 - x))
        try:
            total = math.fsum(weights)
        except OverflowError as error:
            raise TimingBridgeUnresolved("timing total overflow") from error
        _check_amount(total, TimingBridgeUnresolved, "scheduled amount")
        return total, survival, exits


def _provenance(record: Mapping[str, Any]) -> dict[str, Any]:
    """Snapshot a string-keyed mapping of copyable audit metadata."""
    if not isinstance(record, Mapping):
        raise InvalidInflowSchedule("expected a provenance mapping")
    snapshot = {}
    for name, value in record.items():
        if type(name) is not str or name in snapshot:
            raise InvalidInflowSchedule("expected unique provenance keys")
        try:
            snapshot[name] = deepcopy(value)
        except (TypeError, ValueError) as error:
            raise InvalidInflowSchedule("cannot copy provenance") from error
    return snapshot


def _require_net_migration(
    bridge: TimingBridge,
    amounts: Mapping[int, Mapping[str, float]],
    production: bool,
    net_migration_open: str | None,
) -> None:
    """Refuse the case in which leavers are both replaced and counted.

    A control C at year-end with a first-year exit chance e schedules
    C / (1 - e). The exit law counts the C * e / (1 - e) who leave toward
    the outflow, so as many residents too few leave, and net migration is
    that much too high.
    """
    if net_migration_open is not None and (
        not isinstance(net_migration_open, str)
        or net_migration_open != "accepted_for_a_test"
    ):
        raise NetMigrationOpen(
            'net_migration_open must be "accepted_for_a_test" or left out'
        )
    if net_migration_open is not None and not production:
        return
    if bridge.timing.entry_year_exit_share == 0:
        return
    for year, held in amounts.items():
        for name, amount in held.items():
            if amount > 0 and bridge.arrival_exposure.get(name, 1) < 1:
                raise NetMigrationOpen(
                    f"{name} in {year} is counted at year-end, and arrivals "
                    "may leave in their first year: those who do are "
                    "replaced and also count toward the outflow, so net "
                    "migration would be too high"
                )


def inflow_schedule_builder(
    donor: pd.DataFrame,
    controls: ComponentControls,
    years: Iterable[int],
    *,
    bridge: TimingBridge,
    mortality_probability: Probability,
    annual_exit_probability: Probability,
    control_provenance: Mapping[str, Any],
    donor_provenance: Mapping[str, Any],
    production: bool,
    entry_age_as_of: str,
    net_migration_open: str | None = None,
) -> Callable[[SyntheticPersonIdAllocator], EntrantSchedule]:
    """Bind inputs now and allocate only when the harness requests a schedule.

    Pass distinct activation years, a Python bool and string-keyed mappings of
    copyable provenance. Use production=True for every production invocation.
    The returned callable takes the run's own allocator
    (open_population/schedule.py:204–209). Only the sealed builder reweights
    donors and allocates IDs (engine/entrant_schedule.py:278–315). Its record
    calls the amount it receives the control, and here that amount is already
    bridged. ``provenance["timing_bridge"]`` keeps the resident control, the
    survival and the sources behind it. Discard the allocator if a build
    refuses, because the sealed builder may already have advanced it.

    ``entry_age_as_of`` says when the donors' ages hold. The only answer
    accepted is ``"december_31_before_arrival"``. Donors of age -1 were born
    in the year of arrival. They can't enter yet, so the control covers the
    others' share alone and ``infants_left_out_thousands`` keeps the rest.
    Family columns are refused, because the sealed builder would drop them:
    take them off and link the families in the schedule it returns.
    ``annual_exit_probability`` names whole-year risks, as
    ``AlignedExitLaw.annual_risk`` returns them. The run compares the
    first-year chances in ``entry_year_exit_by_donor`` with those it applies.
    """
    if (
        not isinstance(entry_age_as_of, str)
        or entry_age_as_of != ENTRY_AGE_AS_OF
    ):
        raise EntryAgeDateUnstated(
            f"entry_age must hold on {ENTRY_AGE_AS_OF}; shift the ages of "
            "a survey taken later"
        )
    _resident_inflow(controls)
    if type(bridge) is not TimingBridge:
        raise TimingBridgeUnresolved("supply a timing bridge")
    if type(production) is not bool:
        raise InvalidInflowSchedule("production must be a boolean")
    if production:
        bridge.require_frozen()
        controls.source.require_frozen(
            TimingBridgeUnresolved, "resident controls"
        )

    frame = _donor_snapshot(donor, infants=True)
    dropped = [name for name in _FAMILY if name in frame]
    if dropped:
        raise DonorFamilyDropped(f"the schedule doesn't carry {dropped}")
    frame, infant_share = _without_infants(frame)
    control_record = _provenance(control_provenance)
    donor_record = _provenance(donor_provenance)
    if isinstance(years, (str, bytes, bytearray)):
        raise InvalidInflowSchedule("expected an iterable of years")
    try:
        requested = [_integer(year, InvalidInflowSchedule) for year in years]
    except TypeError as error:
        raise InvalidInflowSchedule("expected an iterable of years") from error
    if not requested or len(set(requested)) != len(requested):
        raise InvalidInflowSchedule("supply distinct activation years")

    amounts = {year: controls.for_year(year) for year in sorted(requested)}
    _require_net_migration(bridge, amounts, production, net_migration_open)
    thousands, survivals, exits = {}, {}, {}
    people = [int(person) for person in frame["person_id"]]
    for year, held in amounts.items():
        if infant_share:
            held = {
                name: amount * (1 - infant_share)
                for name, amount in held.items()
            }
        thousands[year], survivals[year], chances = bridge._size(
            frame, held, year, mortality_probability, annual_exit_probability
        )
        exits[year] = dict(zip(people, chances.tolist(), strict=True))
    bridge_record = {
        "resident_control_thousands": amounts,
        "mean_entry_year_survival": survivals,
        "scheduled_thousands": thousands,
        "arrival_exposure": dict(bridge.arrival_exposure),
        "entry_year_exit_share": bridge.timing.entry_year_exit_share,
        "entry_year_exit_by_donor": exits,
        "entry_age_as_of": entry_age_as_of,
        "infants_left_out_thousands": {
            year: math.fsum(held.values()) * infant_share
            for year, held in amounts.items()
        },
        "net_migration_open": net_migration_open,
        "sources": {
            name: {"record": source.record, "status": source.status.value}
            for name, source in (
                ("resident_controls", controls.source),
                ("arrival_exposure", bridge.source),
                ("exit_timing", bridge.timing.source),
            )
        },
        "production": production,
    }
    # Match the rows engine/entrant_schedule.py:246–251,278–306 allocates.
    active = [year for year, value in thousands.items() if value > 0]
    positive = frame["weight"] > 0
    if active:
        oldest = int(frame.loc[positive, "entry_age"].max())
        if min(active) - 1 - oldest < _INT64.min:
            raise InvalidInflowSchedule(
                "birth year falls outside signed int64"
            )
    count = int(positive.sum()) * len(active)

    def build(allocator: SyntheticPersonIdAllocator) -> EntrantSchedule:
        if not isinstance(
            allocator, SyntheticPersonIdAllocator
        ) or not _is_integer(allocator.next_id):
            raise IdOrStreamCollision("expected an integer allocator cursor")
        cursor = int(allocator.next_id)
        if cursor < _INT64.min or cursor + count - 1 > _INT64.max:
            raise IdOrStreamCollision("not enough signed IDs")
        # engine/loop.py:54–63 also adds the count to the cursor.
        allocator.next_id = cursor
        try:
            with np.errstate(over="raise", invalid="raise"):
                schedule = build_entrant_schedule(
                    frame,
                    thousands,
                    allocator=allocator,
                    entry_kind=ENTRY_KIND_IMMIGRANT,
                    control_provenance=deepcopy(control_record),
                    donor_provenance=deepcopy(donor_record),
                )
        except RuntimeError as error:
            # engine/loop.py:54–63 refuses overlap with a reserved namespace.
            raise IdOrStreamCollision("reserved entrant IDs") from error
        except (TypeError, ValueError, ArithmeticError) as error:
            raise InvalidInflowSchedule(
                "cannot materialize entrant weights"
            ) from error
        for cohort in schedule.frames.values():
            for name in ("weight", "start_weight"):
                values = cohort[name].to_numpy()
                _check_amount(values, InvalidInflowSchedule, name, zero=False)
            # Use nullable integers for columns the opening roster may lack.
            for name, dtype in cohort.dtypes.items():
                if name in ("person_id", "year", "age"):
                    continue
                if dtype.kind in ("i", "u"):
                    target = "UInt64" if dtype.kind == "u" else "Int64"
                    cohort[name] = cohort[name].astype(target)
        schedule.provenance["timing_bridge"] = deepcopy(bridge_record)
        return schedule

    return build
