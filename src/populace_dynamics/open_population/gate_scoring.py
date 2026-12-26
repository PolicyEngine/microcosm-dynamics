"""Set a population gate's tolerances, score it, and check its power.

Implement docs/design/open_population.md §5.3 for the gate records in
docs/design/open_population_op0_1.md. ``plan_gate`` fixes each cell's
tolerance and the rule for the bounds before a result is known.
``score_gate`` calls each cell inside, outside or too imprecise.
``pass_rates`` shows how often a true model would pass such a gate and a
wrong one fail.

§5.3 proposes its limits and freezes none. This module holds two of them,
the 95 percent of the bounds and the tenth of the simulation error. The
caller supplies every other number with the record behind it. We cannot see
whether a run was aligned, whether a value and its reference share a unit,
or whether a record says what the caller claims. A design repeat within a
billionth of the run counts as equal to it, since rounding alone can do that.
The same holds for a seed repeat. Such a repeat adds nothing to a variance.

The bounds hold for all gated cells of a gate at once, over every ``family``;
that column is only a label. An allowance is a size without a sign and widens
both sides alike. A known error with a direction, such as a census undercount,
isn't an allowance: whoever writes the record says whether the reference is
corrected for it. ``pass_rates`` treats cells as independent. Cells that share
people or draws aren't, so its shares are only as good as that assumption.

A bound is a critical value times the root of the summed variances. Few seed
repeats estimate their variance badly, so the critical value is Student's t at
the combined degrees of freedom of Welch and Satterthwaite: with a design
variance D of d degrees and a seed variance S of s degrees, one for each
repeat, they are (D + S)^2 / (D^2 / d + S^2 / s). An infinite d leaves its
term out. The reference variance is taken as known and doesn't enter.

That is an approximation. This table measures it: how often, in percent of
20,000 normal draws, the bounds hold in every cell at once, where d is 80.
The columns give the cells and the true S / D.

             1 cell                      20 cells
 repeats   0.1     1    10   100    0.1     1    10   100
       1    95.4  93.2  87.3  89.4   95.2  83.7  34.1  31.5
       2    95.2  94.3  92.2  94.0   95.4  89.4  66.3  75.6
       4    94.9  94.4  94.0  95.0   95.1  92.9  86.7  92.5
       9    95.2  95.1  95.0  94.9   95.3  94.5  93.6  94.6
      19    95.0  95.1  94.9  95.0   94.6  95.1  94.6  95.1

``FEWEST_SEED_REPEATS`` is the table's smallest number of repeats with at
least 94 percent in every column. ``plan_gate`` refuses every smaller one,
since its bounds would hold less often than they say. A design of few degrees
misses too often as well, where it brings most of the uncertainty: with d of
4, 19 repeats, 20 cells and S / D of 0.1, the bounds hold in 88 percent. No
limit on d is set here.

An infinite value in a gated cell is a fault and no result, so it's refused
before any verdict. ``pass_rates`` refuses variances that no score accepts:
where nothing moves a gated cell, the gate never scores and has no power.

Only a number above 0 has a logarithm. Where a reference or a value of a log
ratio is 0, even one that's within rounding of the run, the row has no
distance, errors or bounds, gated or not, and its reason names
``no_log_ratio``. One below 0 is refused in a gated cell and does the same as
a 0 in a reported one.

``pass_rates`` needs each gated cell's planned levels of reference and run,
since a billionth of the level decides what rounding is. It draws every seed
and design repeat of a trial and puts them through the score's own rule. A cell
whose design moves all round away is then too imprecise, as in a score. A trial
in which no seed moves a gated cell would get no score, so it doesn't pass. The
planned variances are those before any rounding.

Every table is a pandas frame with exactly the columns named here. A
missing entry is None, NaN or pd.NA. Row order never matters.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from enum import Enum
from itertools import product
from numbers import Integral, Real
from types import MappingProxyType

import numpy as np
import pandas as pd
from scipy.stats import binomtest, t

from populace_dynamics.open_population.acs_reader import (
    InvalidAcsEstimate,
    ReplicateDesign,
    replicate_variance,
)
from populace_dynamics.open_population.conventions import (
    ConventionSource,
    ConventionStatus,
)
from populace_dynamics.open_population.errors import OpenPopulationError

#: §5.3: simultaneous 95 percent bounds, by Bonferroni over the gated cells.
ERROR_RATE = 0.05
#: §5.3: the simulation error stays below a tenth of each tolerance.
SIMULATION_DIVISOR = 10
#: A repeat this close to the run, as a share of the run or of the reference,
#: whichever is larger, differs from it by rounding alone.
ROUNDING = 1e-9

#: How many random numbers ``pass_rates`` holds at once.
_NUMBERS_AT_ONCE = 2_000_000

#: The fewest seed repeats whose bounds hold in at least 94 percent of draws
#: everywhere in the module's table of coverage.
FEWEST_SEED_REPEATS = 19

MEASURES = ("log_ratio", "difference")
#: The parts of each tolerance that doesn't come from a survey (§5.3).
ALLOWANCE_COMPONENTS: Mapping[str, tuple[str, ...]] = MappingProxyType(
    {
        "administrative": (
            "vintage",
            "measurement",
            "concept",
            "coverage",
            "rounding",
        ),
        "census": ("coverage", "concept", "date", "disclosure", "rounding"),
    }
)
SOURCE_CLASSES = ("survey", *ALLOWANCE_COMPONENTS)

_PLANNED = ("cell", "family", "source_class", "measure", "eligible", "reason")
_REFERENCE = ("reference", "reference_variance")
_LEVELS = ("reference", "run")
_VARIANCES = ("reference_variance", "design_variance", "seed_variance")
#: Verdicts and reasons in the order that they're tried; the first one holds.
_OUTCOMES = (
    ("too_imprecise", "no_log_ratio"),
    ("too_imprecise", "no_design_spread"),
    ("too_imprecise", "simulation_error"),
    ("inside", None),
    ("outside", None),
    ("too_imprecise", "bound_crosses_tolerance"),
)
#: A gate's verdicts.
_VERDICTS = ("inside", "outside", "too_imprecise")
_INSIDE = _OUTCOMES.index(("inside", None))
_OUTSIDE = _OUTCOMES.index(("outside", None))


class ToleranceUnset(OpenPopulationError):
    """Refuse an eligible cell whose tolerance isn't set in full."""

    code = "TOLERANCE_UNSET"


class WrongProcedure(OpenPopulationError):
    """Refuse a source class that borrows another's procedure (§5.3)."""

    code = "WRONG_PROCEDURE"


class RecordNotFrozen(OpenPopulationError):
    """Refuse an invented source beside others, or a score before a freeze."""

    code = "RECORD_NOT_FROZEN"


class PlanChanged(OpenPopulationError):
    """Refuse cells that differ from those the plan fixed."""

    code = "PLAN_CHANGED"


class RepeatMissing(OpenPopulationError):
    """Refuse values that lack a repeat, or a cell in one of them."""

    code = "REPEAT_MISSING"


class RepeatsIdentical(OpenPopulationError):
    """Refuse repeats that change no gated cell beyond rounding."""

    code = "REPEATS_IDENTICAL"


class TooFewRepeats(OpenPopulationError):
    """Refuse a plan whose seed repeats are too few for its bounds."""

    code = "TOO_FEW_REPEATS"


class LevelMissing(OpenPopulationError):
    """Refuse a power calculation without a cell's planned levels."""

    code = "LEVEL_MISSING"


class InvalidGateTable(OpenPopulationError):
    """Refuse any other argument or table that can't be read."""

    code = "INVALID_GATE_TABLE"


class Comparison(Enum):
    """Count the survey variances in the comparison that sets a tolerance."""

    #: One sample against the truth.
    ONE_SAMPLE = 1
    #: Two samples of the survey's full size.
    TWO_SAMPLES = 2
    #: Two halves of one sample, each with twice its variance.
    TWO_HALVES = 4


def _number(value: object, what: str) -> float:
    """Read a real number, and a missing one as NaN."""
    if value is None or value is pd.NA:
        return math.nan
    if isinstance(value, (bool, np.bool_)) or not isinstance(value, Real):
        raise InvalidGateTable(f"{what} must be a number")
    try:
        return float(value)
    except OverflowError as exc:
        raise InvalidGateTable(f"{what} is too large") from exc


def _whole(value: object, least: int, what: str) -> int:
    if (
        isinstance(value, (bool, np.bool_))
        or not isinstance(value, Integral)
        or value < least
    ):
        raise InvalidGateTable(f"{what} must be a whole number from {least}")
    return int(value)


def _text(value: object, what: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise InvalidGateTable(f"{what} must be text")
    return str(value)


def _source(value: object, what: str) -> ConventionSource:
    if type(value) is not ConventionSource:
        raise InvalidGateTable(f"{what} needs a ConventionSource")
    return value


@dataclass(frozen=True, slots=True)
class SurveyRule:
    """Turn a survey's own noise into a tolerance (§5.3).

    The tolerance is the mean plus ``sd_multiple`` standard deviations of the
    absolute distance between samples of one truth, rounded to ``decimals``.
    A cell whose tolerance is above ``ceiling`` isn't gated.
    """

    comparison: Comparison
    sd_multiple: float
    decimals: int
    ceiling: float
    source: ConventionSource

    def __post_init__(self) -> None:
        if type(self.comparison) is not Comparison:
            raise InvalidGateTable("a survey rule needs a Comparison")
        for name in ("sd_multiple", "ceiling"):
            if not 0 < _number(getattr(self, name), name) < math.inf:
                raise InvalidGateTable(f"{name} must be positive and finite")
        _whole(self.decimals, 0, "decimals")
        _source(self.source, "a survey rule")

    def tolerance(self, standard_error: float) -> float:
        """Assume normal errors with the survey's ``standard_error``."""
        sigma = math.sqrt(self.comparison.value) * standard_error
        mean = sigma * math.sqrt(2 / math.pi)
        sd = sigma * math.sqrt(1 - 2 / math.pi)
        return round(float(mean + self.sd_multiple * sd), self.decimals)


@dataclass(frozen=True, eq=False)
class GatePlan:
    """Hold what ``plan_gate`` fixed; each frame is handed out as a copy.

    ``status`` is the weakest among the sources, those of ``cell_rules``
    included. ``table`` has the cells with ``gated``, ``tolerance`` and the
    final ``reason``.
    """

    cell_rules: Mapping[str, ConventionSource]
    survey_rules: Mapping[str, SurveyRule]
    design: ReplicateDesign
    degrees: float
    minimum_seeds: int
    source: ConventionSource
    status: ConventionStatus
    _cells: pd.DataFrame = field(repr=False)
    _survey_spread: pd.DataFrame = field(repr=False)
    _allowances: pd.DataFrame = field(repr=False)
    _table: pd.DataFrame = field(repr=False)

    @property
    def cells(self) -> pd.DataFrame:
        """Give the cells as planned, without the reference columns."""
        return self._cells.copy()

    @property
    def survey_spread(self) -> pd.DataFrame:
        """Give the spread behind the survey cells' tolerances."""
        return self._survey_spread.copy()

    @property
    def allowances(self) -> pd.DataFrame:
        """Give the allowances behind the other cells' tolerances."""
        return self._allowances.copy()

    @property
    def table(self) -> pd.DataFrame:
        """Give each cell's tolerance and whether it's gated."""
        return self._table.copy()


@dataclass(frozen=True, eq=False)
class GateScore:
    """Hold the gate's verdict and a row for each cell, in the plan's order.

    A row's ``critical`` value times the root of its summed variances is half
    the width of its bounds. A reported row keeps the plan's reason; if a
    value has no logarithm, ``no_log_ratio`` stands behind that reason.
    """

    verdict: str
    status: ConventionStatus
    table: pd.DataFrame


def _read(
    table: object,
    what: str,
    *,
    key: tuple[str, ...],
    texts: tuple[str, ...],
    numbers: tuple[str, ...] = (),
    others: tuple[str, ...] = (),
    unread: tuple[str, ...] = (),
    known: Iterable[str] | None = None,
) -> pd.DataFrame:
    """Read a table's columns; its key is unique and its cells are known."""
    if not isinstance(table, pd.DataFrame):
        raise InvalidGateTable(f"{what} must be a DataFrame")
    names = (*texts, *numbers, *others)
    found = [name for name in table.columns if name not in unread]
    if len(found) != len(names) or set(found) != set(names):
        raise InvalidGateTable(
            f"{what} needs exactly the columns {', '.join(names)}"
        )
    read = {}
    for name in texts:
        entries = [_text(value, f"{what}: {name}") for value in table[name]]
        read[name] = pd.Series(entries, dtype=object)
    for name in numbers:
        entries = [_number(value, f"{what}: {name}") for value in table[name]]
        read[name] = pd.Series(entries, dtype=float)
    for name in others:
        read[name] = pd.Series(list(table[name]), dtype=object)
    frame = pd.DataFrame(read)
    if frame.duplicated(list(key)).any():
        raise InvalidGateTable(f"{what} has two rows for one {'/'.join(key)}")
    if known is not None:
        unknown = set(frame["cell"]) - set(known)
        if unknown:
            raise InvalidGateTable(f"{what} can't name {min(unknown)}")
    return frame


def _read_cells(cells: object, **columns: tuple[str, ...]) -> pd.DataFrame:
    """Read the columns of ``cells`` that a plan fixes, and any others."""
    frame = _read(
        cells,
        "cells",
        key=("cell",),
        texts=("cell", "family", "source_class", "measure"),
        others=("eligible", "reason"),
        **columns,
    )
    for name, allowed in (
        ("source_class", SOURCE_CLASSES),
        ("measure", MEASURES),
    ):
        if not frame[name].isin(allowed).all():
            raise InvalidGateTable(f"{name} must be one of {allowed}")
    reasons = []
    for cell, eligible, reason in zip(
        frame["cell"], frame["eligible"], frame["reason"], strict=True
    ):
        if not isinstance(eligible, (bool, np.bool_)):
            raise InvalidGateTable(f"{cell}: eligible must be a Boolean")
        given = not pd.api.types.is_scalar(reason) or not pd.isna(reason)
        if eligible and given:
            raise InvalidGateTable(f"{cell} is eligible and has a reason")
        reasons.append(
            None if eligible else _text(reason, f"{cell}: the reason")
        )
    return frame.assign(
        eligible=frame["eligible"].astype(bool),
        reason=pd.Series(reasons, dtype=object),
    )


def _survey_tolerances(
    cells: pd.DataFrame,
    rules: Mapping[str, SurveyRule],
    spread: pd.DataFrame,
) -> dict[str, float]:
    """Give each eligible survey cell the tolerance of its measure's rule."""
    given = spread.set_index("cell").reindex(cells["cell"])
    tolerances = {}
    for line in cells[cells["eligible"]].itertuples():
        if line.source_class != "survey":
            continue
        if line.measure not in rules:
            raise ToleranceUnset(f"{line.cell}: no rule for {line.measure}")
        level, variance = given.loc[line.cell, ["level", "variance"]]
        log = line.measure == "log_ratio"
        if math.isnan(variance) or (log and math.isnan(level)):
            raise ToleranceUnset(f"{line.cell} lacks its survey spread")
        if log and not 0 < level < math.inf:
            raise InvalidGateTable(f"{line.cell}: a level must be positive")
        standard_error = math.sqrt(variance) / (level if log else 1.0)
        tolerances[line.cell] = rules[line.measure].tolerance(standard_error)
    return tolerances


def _summed_tolerances(
    cells: pd.DataFrame, allowances: pd.DataFrame
) -> dict[str, float]:
    """Add up the allowances of each eligible cell outside the surveys."""
    given = allowances.set_index(["cell", "component"])["amount"].to_dict()
    classes = dict(zip(cells["cell"], cells["source_class"], strict=True))
    for cell, component in given:
        if component not in ALLOWANCE_COMPONENTS[classes[cell]]:
            raise InvalidGateTable(
                f"{cell}: {component} is no allowance of its source class"
            )
    tolerances = {}
    for cell in cells.loc[cells["eligible"], "cell"]:
        if classes[cell] == "survey":
            continue
        amounts = {
            component: given.get((cell, component), math.nan)
            for component in ALLOWANCE_COMPONENTS[classes[cell]]
        }
        for component, amount in amounts.items():
            if math.isnan(amount):
                raise ToleranceUnset(
                    f"{cell} lacks an allowance for {component}; "
                    "a known zero is a row"
                )
        tolerances[cell] = math.fsum(amounts.values())
    return tolerances


def _weakest(sources: Iterable[ConventionSource]) -> ConventionStatus:
    """Take the weakest status; an invented source stands beside no other."""
    found = {source.status for source in sources}
    if ConventionStatus.INVENTED in found and len(found) > 1:
        raise RecordNotFrozen("invented sources stand beside others")
    return next(status for status in ConventionStatus if status in found)


def _critical(
    gated: int,
    design_variance: np.ndarray,
    seed_variance: np.ndarray,
    *,
    degrees: float,
    seed_repeats: int,
) -> np.ndarray:
    """Widen two-sided bounds so that they hold in all gated cells at once.

    The degrees are Welch and Satterthwaite's, in shares of the two variances,
    whose squares can't leave the range of a float. Without any variance the
    bounds have no width, whatever the degrees.
    """
    with np.errstate(all="ignore"):
        design = design_variance / (design_variance + seed_variance)
        below = design**2 / degrees + (1 - design) ** 2 / seed_repeats
        combined = np.where(below > 0, 1 / below, math.inf)
    return t.ppf(1 - ERROR_RATE / (2 * gated), combined)


def plan_gate(
    cells: pd.DataFrame,
    *,
    cell_rules: Mapping[str, ConventionSource],
    survey_rules: Mapping[str, SurveyRule],
    survey_spread: pd.DataFrame,
    allowances: pd.DataFrame,
    design: ReplicateDesign,
    degrees: float,
    minimum_seeds: int,
    source: ConventionSource,
) -> GatePlan:
    """Fix every tolerance and the bounds' width before a result is known.

    ``cells`` has ``cell``, ``family``, ``source_class``, ``measure``,
    ``eligible`` and ``reason``. It may have the reference columns, which stay
    unread. ``cell_rules`` maps a name to the source of each rule by which the
    cells and the start were made, such as dates, age at birth, cells and
    attained age. We cannot see whether one is left out. ``survey_spread`` has
    ``cell``, ``level`` and ``variance``, from a survey year already open;
    only ``log_ratio`` needs the level.
    ``allowances`` has ``cell``, ``component``, ``amount`` and ``basis``, in
    logarithms or the reference's unit. ``degrees`` belongs to the design
    variance, with ``math.inf`` for a known one. ``minimum_seeds`` starts at
    ``FEWEST_SEED_REPEATS``. ``source`` is the record behind all arguments but
    the design and both kinds of rules, which name their own.
    """
    table = _read_cells(cells, unread=_REFERENCE)[list(_PLANNED)]
    names = table["cell"]
    if not isinstance(cell_rules, Mapping) or not cell_rules:
        raise InvalidGateTable("cell_rules maps a name to a rule's source")
    made_by = {
        _text(name, "a cell rule's name"): _source(rule, "a cell rule")
        for name, rule in cell_rules.items()
    }
    if not isinstance(survey_rules, Mapping):
        raise InvalidGateTable("survey_rules maps a measure to its rule")
    rules = dict(survey_rules)
    for measure, rule in rules.items():
        if measure not in MEASURES or type(rule) is not SurveyRule:
            raise InvalidGateTable("survey_rules maps a measure to its rule")
    if type(design) is not ReplicateDesign:
        raise InvalidGateTable("design must be a ReplicateDesign")
    if not _number(degrees, "degrees") > 0:
        raise InvalidGateTable("degrees must be positive")
    minimum_seeds = _whole(minimum_seeds, 1, "minimum_seeds")
    if minimum_seeds < FEWEST_SEED_REPEATS:
        raise TooFewRepeats(
            f"{minimum_seeds} seed repeats, fewer than the "
            f"{FEWEST_SEED_REPEATS} whose bounds hold as often as they say"
        )
    status = _weakest(
        [
            _source(source, "a plan"),
            design.source,
            *made_by.values(),
            *(rule.source for rule in rules.values()),
        ]
    )

    spread = _read(
        survey_spread,
        "survey_spread",
        key=("cell",),
        texts=("cell",),
        numbers=("level", "variance"),
        known=names,
    )
    amounts = _read(
        allowances,
        "allowances",
        key=("cell", "component"),
        texts=("cell", "component", "basis"),
        numbers=("amount",),
        known=names,
    )
    surveys = set(names[table["source_class"] == "survey"])
    for wrong, what in (
        (set(spread["cell"]) - surveys, "a survey spread"),
        (set(amounts["cell"]) & surveys, "an allowance"),
    ):
        if wrong:
            raise WrongProcedure(f"{min(wrong)} can't have {what}")
    for given in (spread["variance"], amounts["amount"]):
        if ((given < 0) | np.isinf(given)).any():
            raise InvalidGateTable("variances and allowances start at 0")

    tolerances = _survey_tolerances(table, rules, spread)
    tolerances |= _summed_tolerances(table, amounts)
    for cell, tolerance in tolerances.items():
        if not tolerance:
            raise ToleranceUnset(f"{cell} has a tolerance of 0")
    above = [
        line.eligible
        and line.source_class == "survey"
        and tolerances[line.cell] > rules[line.measure].ceiling
        for line in table.itertuples()
    ]
    gated = table["eligible"] & ~np.array(above, dtype=bool)
    if not gated.any():
        raise InvalidGateTable("no cell is gated")
    return GatePlan(
        cell_rules=MappingProxyType(made_by),
        survey_rules=MappingProxyType(rules),
        design=design,
        degrees=float(degrees),
        minimum_seeds=minimum_seeds,
        source=source,
        status=status,
        _cells=table,
        _survey_spread=spread,
        _allowances=amounts,
        _table=table.assign(
            gated=gated,
            tolerance=[tolerances.get(cell, math.nan) for cell in names],
            reason=table["reason"].mask(above, "tolerance_above_ceiling"),
        ),
    )


def _verdicts(
    distance: np.ndarray,
    simulation_error: np.ndarray,
    design_variance: np.ndarray,
    reference_variance: np.ndarray,
    *,
    tolerance: np.ndarray,
    critical: np.ndarray,
    no_log_ratio: np.ndarray,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Give the bounds and each cell's place in ``_OUTCOMES``.

    Cells are on the last axis, so a score passes one row and ``pass_rates``
    one for each trial.
    """
    half = critical * np.sqrt(
        simulation_error**2 + design_variance + reference_variance
    )
    lower, upper = distance - half, distance + half
    outcome = np.select(
        [
            no_log_ratio,
            design_variance == 0,
            simulation_error >= tolerance / SIMULATION_DIVISOR,
            (lower > -tolerance) & (upper < tolerance),
            (lower >= tolerance) | (upper <= -tolerance),
        ],
        list(range(len(_OUTCOMES) - 1)),
        default=len(_OUTCOMES) - 1,
    )
    return lower, upper, outcome


def _gate_verdicts(outcome: np.ndarray) -> np.ndarray:
    """Join the cells of each row: one outside decides, inside needs all."""
    return np.select(
        [(outcome == _OUTSIDE).any(axis=1), (outcome == _INSIDE).all(axis=1)],
        ["outside", "inside"],
        default="too_imprecise",
    )


def _read_values(plan: GatePlan, values: object) -> dict[str, np.ndarray]:
    """Lay each source's values out by cell, in the plan's order, and repeat."""
    names = list(plan._table["cell"])
    frame = _read(
        values,
        "values",
        key=("cell", "source", "repeat"),
        texts=("cell", "source"),
        numbers=("value",),
        others=("repeat",),
        known=names,
    )
    frame["repeat"] = [
        _whole(repeat, 0, "values: repeat") for repeat in frame["repeat"]
    ]
    blocks = dict(tuple(frame.groupby("source")))
    if not set(blocks) <= {"run", "seed", "design"}:
        raise InvalidGateTable("a source is run, seed or design")
    drawn = {}
    for source in ("run", "seed", "design"):
        block = blocks.get(source, frame[:0])
        count = block["repeat"].nunique()
        if source == "run" and set(block["repeat"]) - {0}:
            raise InvalidGateTable("the run is repeat 0")
        if source == "seed" and count < plan.minimum_seeds:
            raise RepeatMissing(
                f"{count} seed repeats, fewer than {plan.minimum_seeds}"
            )
        if source == "design" and count != plan.design.count:
            raise RepeatMissing(
                f"{count} design repeats where the design has "
                f"{plan.design.count}"
            )
        there = set(zip(block["cell"], block["repeat"], strict=True))
        for repeat, name in product(range(max(count, 1)), names):
            if (name, repeat) not in there:
                raise RepeatMissing(f"{source} repeat {repeat} lacks {name}")
        drawn[source] = (
            block.pivot(index="cell", columns="repeat", values="value")
            .loc[names]
            .to_numpy()
        )
    return drawn


def _unmoved(
    run: np.ndarray, repeats: np.ndarray, reference: np.ndarray
) -> np.ndarray:
    """Say where a repeat differs from the run by rounding at most."""
    with np.errstate(all="ignore"):
        room = ROUNDING * np.maximum(np.abs(run), np.abs(reference)[:, None])
        return (np.abs(repeats - run) <= room) & np.isfinite(room)


def _seed_error(
    run: np.ndarray, moves: np.ndarray
) -> tuple[np.ndarray, np.ndarray]:
    """Give the mean distance and its standard error.

    ``moves`` has how far each draw lies from the run, with the run's own 0.
    """
    error = moves.std(axis=-1, ddof=1) / math.sqrt(moves.shape[-1])
    return run + moves.mean(axis=-1), error


def _design_variances(
    run: np.ndarray, repeats: np.ndarray, design: ReplicateDesign
) -> np.ndarray:
    """Measure the design repeats around the run, whose draws they keep."""
    variances = []
    for centre, row in zip(run, repeats, strict=True):
        try:
            variances.append(replicate_variance(centre, row, design))
        except InvalidAcsEstimate:  # A distance doesn't exist.
            variances.append(math.nan)
    return np.array(variances)


def score_gate(
    plan: GatePlan, cells: pd.DataFrame, values: pd.DataFrame
) -> GateScore:
    """Compare a run with its references under a plan fixed beforehand.

    ``cells`` is the plan's table with the reference columns filled.
    ``values`` has ``cell``, ``source``, ``repeat`` and ``value``: one ``run``,
    the ``design`` repeats under the start's or donors' other weights and the
    ``seed`` repeats under other draws of chance, each counted from 0.
    """
    if type(plan) is not GatePlan:
        raise InvalidGateTable("a score needs a GatePlan")
    if plan.status is ConventionStatus.PROPOSED:
        raise RecordNotFrozen("a proposed plan can't be scored")
    frame = _read_cells(cells, numbers=_REFERENCE).set_index("cell")
    planned = plan._cells.set_index("cell")
    if set(frame.index) != set(planned.index):
        raise PlanChanged("the cells aren't the plan's")
    frame = frame.loc[planned.index]
    for name in planned:
        for cell, now, then in zip(
            planned.index, frame[name], planned[name], strict=True
        ):
            if now != then:
                raise PlanChanged(f"{cell} had another {name} in the plan")
    drawn = _read_values(plan, values)

    table = plan.table
    gated = table["gated"].to_numpy()
    log = (table["measure"] == "log_ratio").to_numpy()
    survey = (table["source_class"] == "survey").to_numpy()
    reference = frame["reference"].to_numpy()
    noise = frame["reference_variance"].to_numpy()
    everything = np.hstack([drawn["run"], drawn["seed"], drawn["design"]])

    def first(bad: np.ndarray) -> str | None:
        return next(iter(table["cell"][bad]), None)

    if cell := first(~survey & ~np.isnan(noise)):
        raise WrongProcedure(f"{cell} can't have a reference variance")
    if cell := first(gated & np.isinf(everything).any(axis=1)):
        raise InvalidGateTable(f"{cell} is gated and has an infinite value")
    if cell := first(gated & np.isnan(everything).any(axis=1)):
        raise RepeatMissing(f"{cell} is gated and lacks a value")
    negative = log & ((reference < 0) | (everything < 0).any(axis=1))
    for bad, what in (
        (~np.isfinite(reference), "needs a reference"),
        (negative, "has a negative value under log_ratio"),
        (survey & ~((noise >= 0) & (noise < math.inf)), "needs a variance"),
    ):
        if cell := first(gated & bad):
            raise InvalidGateTable(f"{cell} is gated and {what}")
    unmoved = {
        source: _unmoved(drawn["run"], drawn[source], reference)
        for source in ("seed", "design")
    }
    for source, still in unmoved.items():
        if still[gated].all():
            raise RepeatsIdentical(f"no {source} repeat moves a gated cell")
    # A value of 0 or less counts even where it's within rounding of the run.
    no_log_ratio = log & ((reference <= 0) | (everything <= 0).any(axis=1))
    everything = np.hstack(
        [drawn["run"]]
        + [
            np.where(still, drawn["run"], drawn[source])
            for source, still in unmoved.items()
        ]
    )

    with np.errstate(all="ignore"):
        ratio = np.where(
            (everything > 0) & (reference > 0)[:, None],
            everything / reference[:, None],
            math.nan,
        )
        distances = np.where(
            log[:, None], np.log(ratio), everything - reference[:, None]
        )
        reference_variance = np.where(
            survey & (noise >= 0),
            np.where(log, noise / reference**2, noise),
            math.nan,
        )
    distances[~np.isfinite(distances)] = math.nan
    # Rounding may have put the run in a zero's place.
    distances[no_log_ratio] = math.nan
    reference_variance[
        ~np.isfinite(reference_variance) | (log & (reference <= 0))
    ] = math.nan
    run = distances[:, 0]
    count = 1 + drawn["seed"].shape[1]
    # Deviations from the run keep a cell that no seed moves at exactly 0.
    distance, simulation_error = _seed_error(
        run, distances[:, :count] - run[:, None]
    )
    design_variance = _design_variances(run, distances[:, count:], plan.design)

    known_noise = np.where(survey, reference_variance, 0.0)
    with np.errstate(all="ignore"):
        seed_variance = simulation_error**2
        total = distance + seed_variance + design_variance + known_noise
    if cell := first(gated & ~no_log_ratio & ~np.isfinite(total)):
        raise InvalidGateTable(
            f"{cell} has a distance or variance out of range"
        )
    critical = _critical(
        int(gated.sum()),
        design_variance,
        seed_variance,
        degrees=plan.degrees,
        seed_repeats=count - 1,
    )
    lower, upper, outcome = _verdicts(
        distance,
        simulation_error,
        design_variance,
        known_noise,
        tolerance=table["tolerance"].to_numpy(),
        critical=critical,
        no_log_ratio=no_log_ratio,
    )
    verdicts = [_OUTCOMES[place] for place in outcome]
    reasons = [reason for _, reason in verdicts]
    for place in np.flatnonzero(~gated):
        no_log = "; no_log_ratio" if no_log_ratio[place] else ""
        reasons[place] = table["reason"][place] + no_log
    bounded = gated & ~no_log_ratio
    return GateScore(
        verdict=str(_gate_verdicts(outcome[None, gated])[0]),
        status=plan.status,
        table=table.drop(columns="reason").assign(
            distance=distance,
            simulation_error=simulation_error,
            design_variance=design_variance,
            reference_variance=reference_variance,
            critical=np.where(bounded, critical, math.nan),
            lower=np.where(bounded, lower, math.nan),
            upper=np.where(bounded, upper, math.nan),
            verdict=[
                verdict if scored else "report_only"
                for scored, (verdict, _) in zip(gated, verdicts, strict=True)
            ],
            reason=pd.Series(reasons, dtype=object),
        ),
    )


def _estimate_ratios(
    rng: np.random.Generator, degrees: float, shape: tuple[int, int]
) -> np.ndarray:
    """Draw how far a variance estimate lies from the variance it estimates."""
    if math.isinf(degrees):
        return np.ones(shape)
    return rng.chisquare(degrees, shape) / degrees


def pass_rates(
    plan: GatePlan,
    noise: pd.DataFrame,
    profiles: pd.DataFrame,
    *,
    seed_repeats: int,
    trials: int,
    seed: int,
) -> pd.DataFrame:
    """Give the share of invented results with each gate verdict.

    ``noise`` has, for each gated cell, the planned levels ``reference`` and
    ``run``, in the reference's unit, and the planned ``reference_variance``
    (surveys only), ``design_variance`` and ``seed_variance`` of one draw, in
    the measure's scale. The levels only say what rounding is. ``run`` is the
    true model's, and a trial moves it by the profile's and the trial's error.
    ``profiles`` has ``profile``, ``cell`` and ``distance``, the model's true
    error; exactly one profile, the true model, is 0 in every cell.

    The shares hold for these levels and variances alone. As in a score, a
    variance of the seeds or of the design that's 0 in every cell is refused,
    and the critical values follow each trial's estimates. Cells are
    independent, and all profiles meet the same errors. A trial's design
    variance is drawn with the plan's ``degrees``, and its repeats share it in
    a random direction, so with as many degrees as repeats each moves by
    itself. The bounds ``lower`` and ``upper`` are Wilson's, at 95 percent, and
    cover only the number of trials.
    """
    if type(plan) is not GatePlan:
        raise InvalidGateTable("pass rates need a GatePlan")
    trials = _whole(trials, 1, "trials")
    seed = _whole(seed, 0, "seed")
    seed_repeats = _whole(seed_repeats, 1, "seed_repeats")
    if seed_repeats < plan.minimum_seeds:
        raise RepeatMissing(
            f"{seed_repeats} seed repeats, fewer than {plan.minimum_seeds}"
        )
    table = plan.table.set_index("cell").sort_index()
    table = table[table["gated"]]
    names = table.index
    for level in _LEVELS:
        if isinstance(noise, pd.DataFrame) and level not in noise.columns:
            raise LevelMissing(f"noise lacks the planned {level} of each cell")
    planned = (
        _read(
            noise,
            "noise",
            key=("cell",),
            texts=("cell",),
            numbers=(*_LEVELS, *_VARIANCES),
            known=names,
        )
        .set_index("cell")
        .reindex(names)
    )
    levels, variances = planned[[*_LEVELS]], planned[[*_VARIANCES]].copy()
    survey = table["source_class"] == "survey"
    wrong = names[~survey & variances["reference_variance"].notna()]
    if len(wrong):
        raise WrongProcedure(f"{wrong[0]} can't have a reference variance")
    variances.loc[~survey, "reference_variance"] = 0.0
    bad = names[~((variances >= 0) & (variances < math.inf)).all(axis=1)]
    if len(bad):
        raise InvalidGateTable(f"noise lacks a variance of {bad[0]}")
    log = (table["measure"] == "log_ratio").to_numpy()
    for level in _LEVELS:
        value = levels[level].to_numpy()
        if len(lacking := names[np.isnan(value)]):
            raise LevelMissing(f"{lacking[0]} lacks its planned {level}")
        if len(bad := names[np.isinf(value) | (log & (value <= 0))]):
            raise InvalidGateTable(
                f"{bad[0]} needs a finite {level}, above 0 under log_ratio"
            )
    for source in ("seed", "design"):
        if (variances[f"{source}_variance"] == 0).all():
            raise RepeatsIdentical(f"no {source} repeat moves a gated cell")

    errors = _read(
        profiles,
        "profiles",
        key=("profile", "cell"),
        texts=("profile", "cell"),
        numbers=("distance",),
        known=names,
    )
    truths = errors.pivot(index="profile", columns="cell", values="distance")
    truths = truths.reindex(
        index=errors["profile"].unique(), columns=names
    ).astype(float)
    if not np.isfinite(truths).all(axis=None):
        raise InvalidGateTable("a profile lacks a gated cell's true error")
    if (truths == 0).all(axis=1).sum() != 1:
        raise InvalidGateTable("one profile, the true model, must be all 0")

    rng = np.random.default_rng(seed)
    reference_level, run_level = levels.to_numpy().T
    reference, design, one_draw = variances.to_numpy().T
    tolerance = table["tolerance"].to_numpy()
    draws, repeats = seed_repeats + 1, plan.design.count

    def values(places: np.ndarray) -> np.ndarray:
        """Turn distances from the planned run into values."""
        given = run_level[:, None] + places
        with np.errstate(over="ignore"):
            given[:, log] = run_level[log, None] * np.exp(places[:, log])
        return given

    counts = np.zeros((len(truths), len(_VERDICTS)), dtype=int)
    at_once = max(1, _NUMBERS_AT_ONCE // (len(names) * (draws + repeats)))
    for start in range(0, trials, at_once):
        shape = (min(at_once, trials - start), len(names))
        chance = rng.normal(size=(*shape, draws)) * np.sqrt(one_draw)[:, None]
        error = rng.normal(size=shape) * np.sqrt(reference + design)
        estimate = design * _estimate_ratios(rng, plan.degrees, shape)
        turns = rng.normal(size=(*shape, repeats))
        turns *= np.sqrt(
            estimate / plan.design.factor / (turns**2).sum(axis=-1)
        )[..., None]
        moves = {"seed": chance - chance[..., :1], "design": turns}
        for found, truth in zip(counts, truths.to_numpy(), strict=True):
            run = truth[:, None] + error[..., None] + chance[..., :1]
            kept = {}
            for source, move in moves.items():
                still = _unmoved(
                    values(run), values(run + move), reference_level
                )
                kept[source] = np.where(still, 0.0, move)
            distance, simulation_error = _seed_error(run[..., 0], kept["seed"])
            design_variance = plan.design.factor * (kept["design"] ** 2).sum(
                axis=-1
            )
            _, _, outcome = _verdicts(
                distance,
                simulation_error,
                design_variance,
                reference,
                tolerance=tolerance,
                critical=_critical(
                    len(names),
                    design_variance,
                    simulation_error**2,
                    degrees=plan.degrees,
                    seed_repeats=seed_repeats,
                ),
                no_log_ratio=np.zeros(len(names), dtype=bool),
            )
            verdicts = _gate_verdicts(outcome)
            # A score refuses seeds that move no gated cell.
            verdicts[(kept["seed"] == 0).all(axis=(1, 2))] = "too_imprecise"
            found += [(verdicts == name).sum() for name in _VERDICTS]

    rows = []
    for profile, found in zip(truths.index, counts.tolist(), strict=True):
        for verdict, count in zip(_VERDICTS, found, strict=True):
            bounds = binomtest(count, trials).proportion_ci(
                1 - ERROR_RATE, method="wilson"
            )
            rows.append(
                {
                    "profile": profile,
                    "verdict": verdict,
                    "share": count / trials,
                    "lower": bounds.low,
                    "upper": bounds.high,
                }
            )
    return pd.DataFrame(rows)
