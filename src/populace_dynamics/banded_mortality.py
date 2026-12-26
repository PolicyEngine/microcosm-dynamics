"""Give everybody above the last age band that band's chance of dying.

``engine.steps.AgeSexMortalityModel`` has inclusive bands, and the last one
usually ends at 120. Somebody of 121 is in no band, gets a chance of 0 and
never dies. :class:`TopBandMortality` wraps such a model and hands it ages
of at most the last band's upper end. Up to that age nothing changes, and
ages can have every form that the model reads: numbers, texts of whole
numbers and categories of either. A missing age is refused.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from populace_dynamics.engine.steps import AgeSexMortalityModel

__all__ = ["TopBandMortality"]


def _ages(column: pd.Series) -> np.ndarray:
    """The ages as the model itself reads them, or a refusal.

    They have to be numbers before anything compares them: pandas compares
    categories by their own order. The model would read a missing number as
    age 0.
    """
    values = column.to_numpy()
    if pd.isna(values).any():
        raise ValueError("an age is missing")
    refusal = "an age isn't a whole number"
    kind = values.dtype.kind
    # numpy would convert these too, one by one.
    no_age = (np.datetime64, np.timedelta64, np.complexfloating)
    if (
        kind in "mMc"
        or (kind == "f" and not np.isfinite(values).all())
        or (kind == "O" and any(isinstance(age, no_age) for age in values))
    ):
        raise ValueError(refusal)
    try:
        return values.astype(np.int64)
    except (TypeError, ValueError, OverflowError) as error:
        raise ValueError(refusal) from error


@dataclass(frozen=True)
class TopBandMortality:
    """An ``AgeSexMortalityModel`` whose last band has no upper end.

    It has no ``age_footing``, as the model it wraps, so a step that asks
    for one treats both alike.
    """

    model: AgeSexMortalityModel

    def __post_init__(self) -> None:
        if not isinstance(self.model, AgeSexMortalityModel):
            raise ValueError(
                "TopBandMortality wraps an AgeSexMortalityModel, not "
                f"{type(self.model).__name__}"
            )

    @property
    def bands(self) -> tuple[tuple[int, int], ...]:
        """The wrapped model's bands."""
        return self.model.bands

    def probabilities(self, frame: pd.DataFrame) -> np.ndarray:
        """The model's chances, with ages above the last band inside it."""
        if "age" in frame:
            top = self.model.bands[-1][1]
            frame = frame.assign(age=np.minimum(_ages(frame["age"]), top))
        return self.model.probabilities(frame)
