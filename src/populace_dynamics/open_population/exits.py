"""Wrap OP1 mortality with survivor-only emigration and explicit exits.

Implement ``docs/design/open_population.md`` §§3.1 (OP1), 5.4, 6.4 and 7,
approved in ruling d1925. The sealed loop calls mortality before marital
state (``engine/loop.py:297–315``). The wrapper passes its mortality call
through unchanged and uses the tagged person stream pattern read at
``baselines/fertility.py:118–123`` only after that call returns.

Track A infers widowhood from a linked spouse's absence
(``cola_track_a/adapters.py:104–117``), so any non-null emigration hazard
requires no_marital_transitions or ExitAwareMaritalStep itself.
The harness cannot infer an arbitrary adapter's compatibility.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from inspect import getattr_static
from numbers import Integral

import numpy as np
import pandas as pd

from populace_dynamics.engine.accounting import PopulationEventKind
from populace_dynamics.engine.loop import (
    FrameStep,
    MaritalStep,
    MaritalStepResult,
    PeriodContext,
)
from populace_dynamics.engine.rng import ProjectionModule
from populace_dynamics.open_population.errors import (
    AccountingIdentityError,
    EmigrationMaritalIncompatibility,
    IdOrStreamCollision,
    OpenPopulationError,
)
from populace_dynamics.open_population.events import EventLedger
from populace_dynamics.open_population.relational import ExitAwareMaritalStep
from populace_dynamics.open_population.streams import DirectRNGStreams

EmigrationHazard = Callable[
    [pd.DataFrame, PeriodContext], Sequence[float] | np.ndarray
]
EMIGRATION_STREAM_TAG = 0x4F5045
#: Takes this year's arrivals still here, their applied chances and the year.
EntryYearExits = Callable[[pd.DataFrame, np.ndarray, int], None]


class ExitLeadInvalid(OpenPopulationError):
    """Refuse a declaration that could split an exit unit."""

    code = "EXIT_LEAD_INVALID"


def _draw_ids(
    hazard: EmigrationHazard,
    survivors: pd.DataFrame,
    context: PeriodContext,
    probabilities: np.ndarray,
) -> Sequence[int]:
    """Check whole units (§7). A lead Series must keep the survivor index."""
    ids = survivors["person_id"]
    if getattr_static(hazard, "exit_unit_leads", None) is None:
        return ids

    method = hazard.exit_unit_leads
    if not callable(method):
        raise ExitLeadInvalid("declare a callable exit_unit_leads")
    raw = method(survivors.copy(deep=True), context)
    # A lead Series keeps the survivors' labels, in order, in their dtype.
    if isinstance(raw, pd.Series) and (
        raw.index.dtype != survivors.index.dtype
        or not raw.index.equals(survivors.index)
    ):
        raise ExitLeadInvalid("keep the survivors' index in order")
    if np.ma.isMaskedArray(raw):
        raise ExitLeadInvalid("supply an unmasked vector of lead IDs")
    leads = np.asarray(raw, dtype=object)
    if leads.shape != probabilities.shape:
        raise ExitLeadInvalid("supply one lead per surviving row")
    if any(
        not isinstance(lead, Integral) or isinstance(lead, bool)
        for lead in leads
    ):
        raise ExitLeadInvalid("supply integral lead IDs")
    by_id = {
        person: (lead, probability)
        for person, lead, probability in zip(
            ids, leads, probabilities, strict=True
        )
    }
    for lead, probability in by_id.values():
        if lead not in by_id:
            raise IdOrStreamCollision("exit lead is not a surviving member")
        if by_id[lead] != (lead, probability):
            raise ExitLeadInvalid(
                "each lead must lead itself and share its unit's probability"
            )
    return leads


def no_marital_transitions(
    frame: pd.DataFrame,
    context: PeriodContext,
    rng: np.random.Generator,
) -> MaritalStepResult:
    """Return empty marital updates without inspecting absent spouses."""
    del context, rng
    return MaritalStepResult(
        sim_years=frame.iloc[0:0].copy(),
        births=pd.DataFrame(
            {
                "parent_person_id": pd.Series(dtype="int64"),
                "birth_year": pd.Series(dtype="int64"),
            }
        ),
    )


def require_emigration_compatible(
    marital_core: MaritalStep, hazard: EmigrationHazard | None
) -> None:
    """Require ExitAwareMaritalStep itself for transitions with a hazard."""
    if (
        hazard is not None
        and marital_core is not no_marital_transitions
        and type(marital_core) is not ExitAwareMaritalStep
    ):
        raise EmigrationMaritalIncompatibility(
            "non-null emigration requires no_marital_transitions or "
            "ExitAwareMaritalStep itself because Track A detects widowhood "
            "from spouse absence "
            "(cola_track_a/adapters.py:104–117)"
        )


@dataclass(frozen=True)
class _ExitAdapter:
    """Declare deaths and survivor exits inside the OP1 harness (§5.4).

    Only ``harness._project`` constructs this harness-only adapter, after
    ``require_emigration_compatible`` checks the marital slot. Direct use
    does not establish relational compatibility (design §§5.4 and 7).

    ``entry_year_exits`` receives the chances applied to people who arrived
    this year, zeros without a hazard, before anybody is drawn. The harness
    compares them with those that sized the cohort.
    """

    step: FrameStep
    ledger: EventLedger
    hazard: EmigrationHazard | None = None
    entry_year_exits: EntryYearExits | None = None

    def _hand_over(
        self, survivors: pd.DataFrame, probabilities: np.ndarray, year: int
    ) -> None:
        if self.entry_year_exits is None or "entry_year" not in survivors:
            return
        arrived = (
            survivors["entry_year"]
            .eq(year)
            .to_numpy(dtype=bool, na_value=False)
        )
        if arrived.any():
            self.entry_year_exits(
                survivors.loc[arrived], probabilities[arrived], year
            )

    def __call__(
        self,
        frame: pd.DataFrame,
        context: PeriodContext,
        rng: np.random.Generator,
    ) -> pd.DataFrame:
        """Pass mortality its original arguments before drawing emigration."""
        opening = frame.copy(deep=True)
        survivors = self.step(frame, context, rng)
        if not isinstance(survivors, pd.DataFrame):
            raise AccountingIdentityError("mortality returned no roster frame")
        required = {"person_id", "weight"}
        if not required.issubset(survivors.columns):
            raise AccountingIdentityError(
                "mortality survivors lack person_id or weight"
            )
        if survivors["person_id"].duplicated().any() or not set(
            survivors["person_id"]
        ).issubset(set(opening["person_id"])):
            raise AccountingIdentityError(
                "mortality must return unique IDs drawn from its input"
            )
        expected_weights = survivors["person_id"].map(
            opening.set_index("person_id")["weight"]
        )
        if not (
            survivors["weight"]
            .reset_index(drop=True)
            .eq(expected_weights.reset_index(drop=True))
            .fillna(False)
            .all()
        ):
            raise AccountingIdentityError(
                "mortality changed a survivor's weight"
            )
        deaths = opening.loc[
            ~opening["person_id"].isin(survivors["person_id"])
        ]
        self.ledger.record(
            deaths, year=context.year, kind=PopulationEventKind.DEATH
        )
        if self.hazard is None:
            self._hand_over(survivors, np.zeros(len(survivors)), context.year)
            return survivors
        if survivors.empty:
            if (
                getattr_static(self.hazard, "validate_empty_risk_set", None)
                is not None
            ):
                self.hazard.validate_empty_risk_set(context)
            return survivors

        probabilities = np.asarray(
            self.hazard(survivors.copy(deep=True), context), dtype=np.float64
        )
        if probabilities.shape != (len(survivors),):
            raise ValueError(
                "emigration hazard needs one probability per survivor"
            )
        if (
            not np.isfinite(probabilities).all()
            or ((probabilities < 0) | (probabilities > 1)).any()
        ):
            raise ValueError("emigration probabilities must lie in [0, 1]")
        self._hand_over(survivors, probabilities, context.year)
        if context.rng_registry is None:
            raise IdOrStreamCollision(
                "emigration needs the projection's person-keyed RNG registry"
            )
        streams = DirectRNGStreams(
            context.rng_registry.draw_index,
            context.rng_registry.n_periods,
        )
        try:
            draw_ids = _draw_ids(
                self.hazard, survivors, context, probabilities
            )
            ordinals = [
                context.person_ordinals[person_id] for person_id in draw_ids
            ]
        except KeyError as error:
            raise IdOrStreamCollision(
                "emigration survivor has no projection RNG ordinal"
            ) from error
        uniforms = np.asarray(
            [
                streams.tagged_child_generator(
                    context.period_index,
                    ProjectionModule.MORTALITY,
                    EMIGRATION_STREAM_TAG,
                    ordinal,
                ).random()
                for ordinal in ordinals
            ],
            dtype=np.float64,
        )
        emigration = uniforms < probabilities
        self.ledger.record(
            survivors.loc[emigration],
            year=context.year,
            kind=PopulationEventKind.EMIGRATION,
        )
        return survivors.loc[~emigration].copy()
