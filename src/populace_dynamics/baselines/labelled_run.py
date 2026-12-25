"""A labelled projection of invented people under any registered baseline.

``cola_track_a.runner.run_track_a`` compares benefits with and without a
cut in each yearly increase under the 2008 Trustees' baseline.  It stops
under a 2026 baseline, because 2009, 2010 and 2015 brought no increase
and 2016 one smaller than the cut, and its labels name the 2008 report.
:func:`run_labelled` runs the same projection and benefits on invented
people under the baseline that the caller names, with a named rule for
those years and labels of its own.  It isn't a registered comparison.

**The rule.**  An increase is due only for a quarter "with respect to
which the applicable increase percentage is greater than zero" (42
U.S.C. 415(i)(1)(B)).  So a cut can cancel an increase, but never lowers
a benefit.  The caller names one
:class:`~populace_dynamics.scenario_benefits.NegativeRatePolicy`:

* ``REFUSE`` wants every reformed increase above zero and stops
  otherwise, even with a cut of zero in a year without an increase;
* ``FLOOR_AT_ZERO`` stops the cut at zero.  The part that wasn't used
  isn't taken from a later increase.

The next increase after a cancelled one is the published one less the
cut.  The law could make it larger, because it counts from the last
quarter that brought an increase (415(i)(1)(D)).  The record names what
the run did: ``next_increase_from`` is ``"published_base"``.

**Two passes.**  The registered benefit code always refuses a reformed
increase below zero.  So its :func:`~populace_dynamics.cola_track_a.
benefits.reference_benefit_rows` runs with a cut of zero, for the
baseline amounts and the counters, and a subclass of its calculator then
gives the reformed amounts under the caller's rule.  The second pass
also works out the baseline amounts, which have to agree.
"""

from __future__ import annotations

import dataclasses
import inspect
import json
from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from enum import Enum
from typing import Any

import numpy as np
import pandas as pd

from populace_dynamics import scenario_benefits as sb
from populace_dynamics.baselines import get_baseline
from populace_dynamics.baselines.base import SEXES, Baseline
from populace_dynamics.baselines.legacy import TR2008Legacy
from populace_dynamics.baselines.track_a import (
    INVENTED_SEED,
    build_track_a_inputs,
    project_track_a,
    track_a_config_for,
)
from populace_dynamics.cola_track_a.benefits import (
    BenefitContext,
    StateLookups,
    _Calculator,
    reference_benefit_rows,
)
from populace_dynamics.cola_track_a.config import (
    INVENTED_COHORT_LABEL,
    REGISTERED_ROWS,
    TRACK_A_LABELS,
    TrackAConfig,
)
from populace_dynamics.cola_track_a.runner import TrackAInputs
from populace_dynamics.engine.di_entitlement_rates import MAX_AGE
from populace_dynamics.estimates.cola_age_profile import INVENTED
from populace_dynamics.ss.params import SSAParameters

__all__ = [
    "IncreaseStatus",
    "IncreaseYear",
    "LabelledRun",
    "LabelledRunRefusal",
    "check_mortality",
    "increase_years",
    "run_labelled",
]

_MONTHS = 12
#: People start in 2008 and 2010, before the claim tables' first quiet row,
#: so claiming by month can't serve them.
_CLAIMING = "old_whole_ages"
_RULES = {"claiming": _CLAIMING, "benefits": "reference_benefit_rows"}
#: Each published increase, less the cut, counts from the published base.
_NEXT_INCREASE_FROM = "published_base"
_LABELS = (
    INVENTED_COHORT_LABEL,
    *TRACK_A_LABELS[1:],
    "not a registered comparison",
)
#: Configuration fields that only the 2008 baseline reads.
_LEGACY_FIELDS = (
    "tr2008_alternative",
    "tr2008_first_rate_year",
    "mortality_base_year",
)
_ROW_COLUMNS = (
    "draw",
    "person_id",
    "family_unit_id",
    "weight",
    "birth_year",
    "beneficiary_base",
    "beneficiary_reform",
    "benefit_base",
    "benefit_reform",
    "benefit_components",
    "basis",
    "reduced_increases",
    "age_reference",
)


class LabelledRunRefusal(ValueError):
    """A run that can't be labelled truthfully, with its ``reason``."""

    def __init__(
        self,
        reason: str,
        detail: str,
        *,
        row: str | None = None,
        years: Iterable[int] = (),
        person_ids: Iterable[int] = (),
    ) -> None:
        self.reason = reason
        self.row = row
        self.years = tuple(years)
        self.person_ids = tuple(person_ids)
        where = "" if row is None else f"{row}: "
        what = "".join(
            f"; {name} {list(values)}"
            for name, values in (
                ("years", self.years),
                ("person_ids", self.person_ids),
            )
            if values
        )
        super().__init__(f"{reason}: {where}{detail}{what}")


class IncreaseStatus(str, Enum):
    """What the cut does to one year's increase."""

    NO_INCREASE = "no_increase"
    CUT_IN_PART = "cut_in_part"
    CUT_IN_FULL = "cut_in_full"


@dataclass(frozen=True)
class IncreaseYear:
    """One determination year's increase, as fractions.

    It's paid from the next January.  ``taken`` is the part of the cut
    that the increase could bear.
    """

    year: int
    baseline: float
    reformed: float
    taken: float
    status: IncreaseStatus


@dataclass(frozen=True)
class LabelledRun:
    """Benefits, deaths and the record of one labelled run.

    ``rows`` and ``counters`` are keyed by row, ``death_logs`` by draw,
    anchor wave and year.  ``record`` is plain JSON.
    """

    rows: Mapping[str, pd.DataFrame]
    counters: Mapping[str, Counter]
    death_logs: Mapping[int, Mapping[int, Mapping[int, pd.DataFrame]]]
    record: Mapping[str, Any]


def _policy(no_increase: Any) -> sb.NegativeRatePolicy:
    try:
        return sb.NegativeRatePolicy(no_increase)
    except ValueError as error:
        raise LabelledRunRefusal(
            "no_increase_rule_missing",
            "name the rule for a year whose increase is smaller than the "
            f"cut, one of {[item.value for item in sb.NegativeRatePolicy]}; "
            f"got {no_increase!r}",
        ) from error


def increase_years(
    cola: sb.COLARateSource, reform: sb.COLAReform, *, last: int
) -> tuple[IncreaseYear, ...]:
    """Each year's increase with and without the cut, through ``last``.

    The rates are the ones that ``FLOOR_AT_ZERO`` gives, whatever policy
    ``reform`` carries.  Nothing carries over to a later year.
    """

    floored = dataclasses.replace(
        reform, negative_rate_policy=sb.NegativeRatePolicy.FLOOR_AT_ZERO
    )
    out = []
    for year in range(reform.first_reduced_determination_year, last + 1):
        baseline = float(cola.rate_for_determination_year(year))
        if baseline == 0:
            status = IncreaseStatus.NO_INCREASE
        elif baseline < reform.annual_reduction:
            status = IncreaseStatus.CUT_IN_PART
        else:
            status = IncreaseStatus.CUT_IN_FULL
        out.append(
            IncreaseYear(
                year=year,
                baseline=baseline,
                reformed=floored.reduced_rate(baseline, year),
                taken=min(baseline, reform.annual_reduction),
                status=status,
            )
        )
    return tuple(out)


def _increase_years_by_row(
    cola: sb.COLARateSource,
    config: TrackAConfig,
    policy: sb.NegativeRatePolicy,
) -> dict[str, tuple[IncreaseYear, ...]]:
    """:func:`increase_years` for each row; ``REFUSE`` acts here."""

    out = {}
    for row_id in config.rows:
        reform = sb.COLAReform(
            annual_reduction=config.annual_reduction,
            first_reduced_determination_year=(
                REGISTERED_ROWS[row_id].first_reduced_determination_year
            ),
            negative_rate_policy=policy,
        )
        years = increase_years(cola, reform, last=config.reference_year)
        too_small = [item.year for item in years if item.reformed <= 0]
        if policy is sb.NegativeRatePolicy.REFUSE and too_small:
            raise LabelledRunRefusal(
                "increase_too_small",
                f"a cut of {config.annual_reduction} leaves no increase",
                row=row_id,
                years=too_small,
            )
        out[row_id] = years
    return out


def check_mortality(
    baseline: Baseline, model: Any, years: Iterable[int]
) -> dict[int, str]:
    """The source of each year's deaths, if ``model`` is the baseline's.

    ``model`` has to give exactly what ``baseline.population_mortality``
    gives at ages 0 to 120 for both sexes in every year.  ``baseline.qx``
    is the chance at an exact age and isn't compared.
    """

    ages = np.arange(MAX_AGE + 1)
    sources = {}
    different = []
    frame = pd.concat(
        [pd.DataFrame({"age": ages, "sex": sex}) for sex in SEXES],
        ignore_index=True,
    )
    for year in years:
        own = baseline.population_mortality(range(year, year + 1))
        if not np.array_equal(
            model.probabilities_for_year(frame, year),
            own.probabilities_for_year(frame, year),
        ):
            different.append(year)
        sources[year] = baseline.value_sources(year)["mortality"]
    if different:
        raise LabelledRunRefusal(
            "mortality_differs",
            f"the model's probabilities aren't those of {baseline.name}",
            years=different,
        )
    return sources


def _project(
    inputs: TrackAInputs, config: TrackAConfig, **options: Any
) -> dict[int, Any]:
    """:func:`project_track_a` with whole claiming ages.

    A version without the argument ``claiming`` knows no other rule.
    """

    if "claiming" in inspect.signature(project_track_a).parameters:
        options["claiming"] = _CLAIMING
    return project_track_a(inputs, config, **options)


class _PolicyCalculator(_Calculator):
    """The registered calculator under the caller's rule."""

    def __init__(self, *args: Any, policy: sb.NegativeRatePolicy) -> None:
        super().__init__(*args)
        self.reform = dataclasses.replace(
            self.reform, negative_rate_policy=policy
        )

    def reduced_count(self, eligibility_year: int, exposure_start: int) -> int:
        """Reduced increases, without the years that brought none."""

        rates = self._rates(eligibility_year, exposure_start)[1]
        return sum(
            rates.is_reduced(year)
            and self.ctx.baseline.rate_for_determination_year(year) > 0
            for year in range(eligibility_year, self.payment_year)
        )


def _reformed_rows(
    rows: list[dict[str, Any]],
    calculator: _PolicyCalculator,
    *,
    row_id: str,
) -> list[dict[str, Any]]:
    """The first pass's rows with the reformed amounts put in."""

    final = calculator.lookups.final
    opening = calculator.ctx.cohort.opening
    out = []
    different = []
    unpaid = []
    for row in rows:
        person_id = row["person_id"]
        state = final.loc[person_id]
        if row["basis"] == "opening_stock":
            components, count = calculator.opening_person(
                opening[person_id], state
            )
        else:
            components, count = calculator.projected_person(person_id, state)
        first_pass = {
            name: part["base"]
            for name, part in row["benefit_components"].items()
        }
        if first_pass != {
            name: _MONTHS * amounts[0] for name, amounts in components.items()
        }:
            different.append(person_id)
            continue
        reform = sum(amounts[1] for amounts in components.values())
        if reform <= 0:
            unpaid.append(person_id)
        out.append(
            {
                **row,
                "benefit_reform": _MONTHS * reform,
                "benefit_components": {
                    name: {
                        "base": _MONTHS * amounts[0],
                        "reform": _MONTHS * amounts[1],
                    }
                    for name, amounts in components.items()
                },
                "reduced_increases": count,
            }
        )
    if different:
        raise LabelledRunRefusal(
            "baseline_amount_differs",
            "the two passes give different baseline amounts",
            row=row_id,
            person_ids=different,
        )
    if unpaid:
        raise LabelledRunRefusal(
            "no_reformed_benefit",
            "a benefit without the cut and none with it",
            row=row_id,
            person_ids=unpaid,
        )
    return out


def _people(
    rows: list[dict[str, Any]],
    *,
    row_id: str,
    opening_ids: Iterable[int],
    alive_ids: Iterable[int],
    death_log: Mapping[int, pd.DataFrame],
) -> dict[str, int]:
    """Counts of one row and draw, if everybody is in one place only."""

    opening, alive = list(opening_ids), set(alive_ids)
    died = sum(len(frame) for frame in death_log.values())
    if len(opening) != died + len(alive):
        raise LabelledRunRefusal(
            "people_do_not_add_up",
            f"{len(opening)} at the start, {died} died, {len(alive)} alive",
            row=row_id,
        )
    paid = [row["person_id"] for row in rows]
    dead = [person_id for person_id in paid if person_id not in alive]
    if dead:
        raise LabelledRunRefusal(
            "people_do_not_add_up",
            "a benefit for somebody who isn't alive",
            row=row_id,
            person_ids=dead,
        )
    return {
        "opening": len(opening),
        "died": died,
        "alive": len(alive),
        "with_benefit": len(paid),
        "without_benefit": len(alive) - len(paid),
    }


def _run_inputs(
    baseline: Baseline,
    inputs: TrackAInputs,
    config: TrackAConfig,
    policy: sb.NegativeRatePolicy,
) -> LabelledRun:
    """:func:`run_labelled` from inputs built already."""

    increases = _increase_years_by_row(inputs.baseline, config, policy)
    sources = check_mortality(
        baseline,
        inputs.population_mortality,
        range(min(config.start_years.values()) + 1, config.reference_year + 1),
    )
    uncut = dataclasses.replace(config, annual_reduction=0.0)
    cohorts = inputs.cohorts_by_wave()
    rows: dict[str, list[dict]] = {row_id: [] for row_id in config.rows}
    counters = {row_id: Counter() for row_id in config.rows}
    people: dict[str, dict[int, dict[str, int]]] = {
        row_id: {} for row_id in config.rows
    }
    death_logs = {}
    for draw in config.draw_indices:
        log: dict[int, dict[int, pd.DataFrame]] = {}
        results = _project(inputs, config, draw_index=draw, death_log=log)
        death_logs[draw] = log
        for wave, result in results.items():
            contexts = {
                name: BenefitContext(
                    cohort=cohorts[wave],
                    params=inputs.params,
                    baseline=inputs.baseline,
                    config=used,
                )
                for name, used in (("uncut", uncut), ("cut", config))
            }
            lookups = StateLookups(result, config.reference_year)
            pia_cache: dict = {}
            for row_id in config.rows_for_wave(wave):
                row = REGISTERED_ROWS[row_id]
                made, counted = reference_benefit_rows(
                    result,
                    draw=draw,
                    row=row,
                    context=contexts["uncut"],
                    pia_cache=pia_cache,
                    lookups=lookups,
                )
                counters[row_id].update(counted)
                people[row_id][draw] = _people(
                    made,
                    row_id=row_id,
                    opening_ids=result.slices[0]["person_id"],
                    alive_ids=lookups.final.index,
                    death_log=log[wave],
                )
                calculator = _PolicyCalculator(
                    contexts["cut"],
                    row,
                    lookups,
                    Counter(),
                    pia_cache,
                    policy=policy,
                )
                rows[row_id].extend(
                    _reformed_rows(made, calculator, row_id=row_id)
                )
    for made in rows.values():
        for item in made:
            item["age_reference"] = config.reference_year - item["birth_year"]
    settings = config.as_dict()
    not_used = {}
    if not isinstance(baseline, TR2008Legacy):
        not_used = {name: settings.pop(name) for name in _LEGACY_FIELDS}
    model = inputs.population_mortality
    record = {
        "data_provenance": INVENTED,
        "labels": _LABELS,
        "baseline": {"name": baseline.name, "vintage": baseline.vintage},
        "rate_path": baseline.name,
        "rules": _RULES,
        "mortality": {
            "class": type(model).__name__,
            "year_axis": True,
            "sources": sources,
            "age_convention": model.provenance["age_convention"],
        },
        "no_increase": {
            "policy": policy,
            "cut": config.annual_reduction,
            "next_increase_from": _NEXT_INCREASE_FROM,
            "increase_years": {
                row_id: [dataclasses.asdict(item) for item in years]
                for row_id, years in increases.items()
            },
        },
        "config": settings,
        "config_not_used": not_used,
        "people": people,
        "inputs": inputs.provenance["baseline"],
    }
    return LabelledRun(
        rows={
            row_id: pd.DataFrame(made, columns=list(_ROW_COLUMNS))
            for row_id, made in rows.items()
        },
        counters=counters,
        death_logs=death_logs,
        # The round trip leaves text keys, lists and plain numbers only.
        record=json.loads(json.dumps(record, allow_nan=False)),
    )


def run_labelled(
    baseline_name: str,
    config: TrackAConfig,
    *,
    no_increase: sb.NegativeRatePolicy | str | None,
    base_params: SSAParameters | None = None,
    seed: int = INVENTED_SEED,
) -> LabelledRun:
    """Run ``config``'s rows on invented people under one baseline.

    ``no_increase`` names the rule for a year whose increase is smaller
    than the cut (module docstring); there is no default.  The reformed
    and baseline amounts of a row share every simulated path.
    """

    policy = _policy(no_increase)
    baseline = get_baseline(baseline_name)
    config = track_a_config_for(config, baseline)
    config.check_runnable()
    # A refusal of the increases shouldn't wait for the people.
    _increase_years_by_row(
        baseline.cola_rates(
            config.tr2008_first_rate_year, config.reference_year
        ),
        config,
        policy,
    )
    inputs = build_track_a_inputs(
        config,
        baseline,
        data_provenance=INVENTED,
        base_params=base_params,
        invented_seed=seed,
    )
    return _run_inputs(baseline, inputs, config, policy)
