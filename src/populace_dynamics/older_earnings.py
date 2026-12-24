"""An earnings law for ages 65 to 69, beside the fitted forward law.

The forward law (``engine/forward_earnings.py``) is fitted on ages 25 to 64
and pays everybody older like somebody of 60 to 64.  This module fits a small
law of its own for ages 65 to 69, and wraps a forward generator so that these
ages are drawn from it.  From age 70 on there is no law at all: a run either
takes the person out of the earnings domain or stops.

Like the forward law, this one draws in even years and carries the amount
through the next odd year.  Year ``y`` is drawn from the amounts of years
``y - 2`` and ``y - 4``.  *Relative pay* is a year's sum divided by the same
year's wage index.  People fall into groups by which of the two amounts they
had, and each group has two equations: a weighted logit for the chance of any
pay, and weighted least squares for the log of relative pay of those who have
some, whose residuals are kept and drawn again.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any

import numpy as np
import pandas as pd
from scipy.special import expit

from populace_dynamics.engine.earnings_domain import (
    EarningsDomainAdapter,
    earnings_domain_mask,
    wrap_earnings_domain,
)
from populace_dynamics.engine.forward_earnings import (
    PERIOD_STEP,
    ProjectedWageIndex,
)

__all__ = [
    "FIRST_AGE",
    "GROUP_TERMS",
    "GroupFit",
    "LAST_AGE",
    "OlderEarningsError",
    "OlderEarningsGenerator",
    "OlderEarningsLaw",
    "fit_older_earnings",
]

FIRST_AGE = 65
LAST_AGE = 69
CENTRAL_AGE = 67

#: Each group's terms.  ``age`` is the age less 67; ``last`` and ``earlier``
#: are logs of relative pay two and four years before.  The last two groups
#: are for people whose earlier amount is unknown, and are fitted on everybody
#: with that last amount.
GROUP_TERMS: Mapping[str, tuple[str, ...]] = MappingProxyType(
    {
        "both": ("constant", "age", "last", "earlier"),
        "last": ("constant", "age", "last"),
        "earlier": ("constant", "age", "earlier"),
        "neither": ("constant", "age"),
        "last_unknown": ("constant", "age", "last"),
        "none_unknown": ("constant", "age"),
    }
)

_PANEL_COLUMNS = ("person_id", "period", "earnings", "age", "weight")
_COUNTS = ("weight_zero", "pay_unknown", "no_last_amount", "used")
_NEWTON_ROUNDS = 100
_NEWTON_STEP = 1e-9


class OlderEarningsError(ValueError):
    """A refusal, with its ``reason`` and the people whom it concerns.

    - ``bad_panel``: a column, age, weight or wage index is missing, a person
      has two rows for a year, or a value can't be what it should.
    - ``too_few_people``: a group has too few people with pay, or without.
    - ``no_finite_estimate``: one of a group's equations has none.
    - ``wage_path_differs``: the law and the wrapped generator differ in it.
    - ``amount_unknown``: the last or earlier amount is missing, negative or
      infinite.
    - ``outside_law``: another age or year than the law's.
    - ``over_69``: somebody is 70 or over, and has no law.
    - ``one_person_a_call``: somebody drawn here shares a frame.

    The text only gives numbers of rows, so that it can stand in a log;
    ``person_ids`` holds who they are.
    """

    def __init__(
        self, reason: str, detail: str, person_ids: Iterable[Any] = ()
    ) -> None:
        self.reason = reason
        self.detail = detail
        self.person_ids = tuple(dict.fromkeys(person_ids))
        super().__init__(reason, detail, self.person_ids)

    def __str__(self) -> str:
        return f"{self.reason}: {self.detail}"


@dataclass(frozen=True)
class GroupFit:
    """One group's two equations, and the residuals of the second.

    ``chance`` and ``pay`` map the group's terms to coefficients.  The
    residuals are kept in rising order, each with its weight.  ``people``
    counts the different people of the fit, ``workers`` those with pay.
    """

    chance: Mapping[str, float]
    pay: Mapping[str, float]
    residuals: tuple[float, ...]
    residual_weights: tuple[float, ...]
    people: int
    workers: int
    _shares: np.ndarray = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        residuals = np.asarray(self.residuals, dtype=np.float64)
        weights = np.asarray(self.residual_weights, dtype=np.float64)
        if (
            residuals.ndim != 1
            or residuals.shape != weights.shape
            or not np.isfinite(residuals).all()
            or not np.isfinite(weights).all()
            or (weights < 0).any()
            or not weights.sum() > 0
        ):
            raise ValueError(
                "a group needs finite residuals, each with a weight of 0 or "
                "more, and some weight above 0"
            )
        # A chance that is no number would be drawn as no pay.
        if not np.isfinite([*self.chance.values(), *self.pay.values()]).all():
            raise ValueError("a group needs finite coefficients")
        order = np.argsort(residuals, kind="stable")
        cumulative = np.cumsum(weights[order])
        changes = {
            "chance": MappingProxyType(dict(self.chance)),
            "pay": MappingProxyType(dict(self.pay)),
            "residuals": tuple(residuals[order].tolist()),
            "residual_weights": tuple(weights[order].tolist()),
            "_shares": cumulative / cumulative[-1],
        }
        for name, value in changes.items():
            object.__setattr__(self, name, value)

    def __reduce__(self):
        return type(self), (
            dict(self.chance),
            dict(self.pay),
            self.residuals,
            self.residual_weights,
            self.people,
            self.workers,
        )

    def residual(self, uniform: float) -> float:
        """The first residual whose cumulative share of weight exceeds it."""
        return self.residuals[
            int(np.searchsorted(self._shares, uniform, side="right"))
        ]


@dataclass(frozen=True)
class OlderEarningsLaw:
    """The fitted law: all six groups, on one wage path.

    ``counts`` says what became of each row of ages 65 to 69 in the fit's
    years: ``weight_zero``, ``pay_unknown``, ``no_last_amount`` or ``used``.
    """

    wage_index: ProjectedWageIndex
    groups: Mapping[str, GroupFit]
    counts: Mapping[str, int]

    def __post_init__(self) -> None:
        differing = set(self.groups) ^ set(GROUP_TERMS)
        if differing:
            raise ValueError(
                f"a law has the six groups {list(GROUP_TERMS)}; missing or "
                f"unknown here: {sorted(differing)}"
            )
        for name, terms in GROUP_TERMS.items():
            fit = self.groups[name]
            if set(fit.chance) != set(terms) or set(fit.pay) != set(terms):
                raise ValueError(f"group {name!r} needs the terms {terms}")
        object.__setattr__(self, "groups", MappingProxyType(dict(self.groups)))
        object.__setattr__(self, "counts", MappingProxyType(dict(self.counts)))

    def __reduce__(self):
        return type(self), (
            self.wage_index,
            dict(self.groups),
            dict(self.counts),
        )

    def _place(
        self, age: float, year: int, last: float, earlier: float
    ) -> tuple[GroupFit, dict[str, float]]:
        """Return the person's group and the values of its terms."""
        boundary = self.wage_index.boundary_year
        if age not in range(FIRST_AGE, LAST_AGE + 1):
            raise OlderEarningsError(
                "outside_law", f"the law has ages 65 to 69 only, not {age}"
            )
        if year % PERIOD_STEP != 0 or year <= boundary:
            raise OlderEarningsError(
                "outside_law",
                f"the law draws even years after {boundary} only, not {year}",
            )
        last, earlier = float(last), float(earlier)
        if np.isnan(last):
            raise OlderEarningsError(
                "amount_unknown", f"no amount for {year - PERIOD_STEP}"
            )
        # Only the first drawn year can lack the earlier amount: from the
        # next one on, it's an amount of the run itself or of the boundary.
        if np.isnan(earlier) and year > boundary + PERIOD_STEP:
            raise OlderEarningsError(
                "amount_unknown", f"no amount for {year - 2 * PERIOD_STEP}"
            )
        if min(last, earlier) < 0 or np.isinf(last) or np.isinf(earlier):
            raise OlderEarningsError(
                "amount_unknown", "an amount is negative or infinite"
            )
        if np.isnan(earlier):
            name = "last_unknown" if last > 0 else "none_unknown"
        elif last > 0:
            name = "both" if earlier > 0 else "last"
        else:
            name = "earlier" if earlier > 0 else "neither"
        values = {"constant": 1.0, "age": float(age) - CENTRAL_AGE}
        for term, amount, lag in (("last", last, 1), ("earlier", earlier, 2)):
            if term in GROUP_TERMS[name]:
                paid = year - lag * PERIOD_STEP
                index = self.wage_index.normalization_index(paid)
                values[term] = float(np.log(amount / index))
        return self.groups[name], values

    def chance(
        self, age: float, year: int, last: float, earlier: float
    ) -> float:
        """The chance of any pay in ``year``.

        ``last`` and ``earlier`` are the sums of two and four years before, in
        those years' dollars.  An ``earlier`` of NaN is unknown.
        """
        fit, values = self._place(age, year, last, earlier)
        return float(expit(_line(fit.chance, values)))

    def draw(
        self,
        age: float,
        year: int,
        last: float,
        earlier: float,
        uniforms: Iterable[float],
    ) -> float:
        """Pay in dollars of ``year``: 0, or an amount from the second draw."""
        first, second = (float(uniform) for uniform in uniforms)
        if not (0.0 <= first < 1.0 and 0.0 <= second < 1.0):
            raise ValueError("a draw needs two uniforms from 0 to below 1")
        fit, values = self._place(age, year, last, earlier)
        if not first < expit(_line(fit.chance, values)):
            return 0.0
        relative = np.exp(_line(fit.pay, values) + fit.residual(second))
        return float(relative * self.wage_index.projected(year))


def _line(
    coefficients: Mapping[str, float], values: Mapping[str, float]
) -> float:
    return sum(coefficients[term] * value for term, value in values.items())


# --- The fit ----------------------------------------------------------------


def _numbers(rows: pd.DataFrame, column: str) -> np.ndarray:
    """Return a column as floats, with NaN for what is missing."""
    try:
        numbers = pd.to_numeric(rows[column], errors="raise")
    except (TypeError, ValueError) as error:
        raise OlderEarningsError(
            "bad_panel", f"column {column!r} holds something else than numbers"
        ) from error
    return numbers.to_numpy(dtype=np.float64, na_value=np.nan)


def _checked_rows(
    panel: pd.DataFrame, boundary_year: int, age_lead: int
) -> pd.DataFrame:
    """Return the rows up to the boundary, checked, by person and year.

    ``person`` numbers the people from 0, and ``age`` is that of a run.
    """
    missing = [name for name in _PANEL_COLUMNS if name not in panel]
    if missing:
        raise OlderEarningsError("bad_panel", f"no column {missing}")
    year = _numbers(panel, "period")
    if not (np.isfinite(year) & (year == np.floor(year))).all():
        raise OlderEarningsError("bad_panel", "a period is no whole year")
    # What comes after the boundary isn't looked at, not even to refuse it.
    kept = panel.loc[year <= boundary_year]
    ids = kept["person_id"].to_numpy()
    rows = pd.DataFrame(
        {
            "person": pd.factorize(kept["person_id"], sort=True)[0],
            "year": year[year <= boundary_year].astype(np.int64),
            "age": _numbers(kept, "age") - age_lead,
            "pay": _numbers(kept, "earnings"),
            "weight": _numbers(kept, "weight"),
        }
    )
    age, pay, weight = (
        rows[name].to_numpy() for name in ("age", "pay", "weight")
    )
    person = rows["person"].to_numpy()
    in_law = (age >= FIRST_AGE) & (age < LAST_AGE + 1)
    for what, wrong in (
        ("no person", person < 0),
        ("no age", ~np.isfinite(age)),
        (
            "an age from 65 on that is no whole number",
            in_law & (age != np.floor(age)),
        ),
        (
            "a second row for the person and year",
            rows.duplicated(["person", "year"], keep=False).to_numpy(),
        ),
        ("negative or infinite pay", (pay < 0) | np.isinf(pay)),
        (
            "a negative, infinite or missing weight",
            ~(np.isfinite(weight) & (weight >= 0)),
        ),
    ):
        if wrong.any():
            raise OlderEarningsError(
                "bad_panel",
                f"rows with {what}: {int(wrong.sum())}",
                ids[wrong & (person >= 0)].tolist(),
            )
    # One order for all sums, so that the panel's own order changes no bit.
    return rows.sort_values(["person", "year"], ignore_index=True)


def _amount_before(rows: pd.DataFrame, years: int) -> np.ndarray:
    """Each row's pay so many years before; NaN if missing or no row."""
    pay = rows.set_index(["person", "year"])["pay"]
    before = pd.MultiIndex.from_arrays([rows["person"], rows["year"] - years])
    return pay.reindex(before).to_numpy()


def _relative_pay(
    amount: np.ndarray, year: np.ndarray, wage_index: ProjectedWageIndex
) -> np.ndarray:
    """Divide known amounts by their own year's index; NaN stays NaN."""
    relative = np.full(len(amount), np.nan)
    known = ~np.isnan(amount)
    for one in np.unique(year[known]).tolist():
        try:
            index = float(wage_index.normalization_index(one))
        except KeyError as error:
            raise OlderEarningsError(
                "bad_panel", f"no wage index for {one}"
            ) from error
        if not (np.isfinite(index) and index > 0):
            raise OlderEarningsError(
                "bad_panel", f"the wage index of {one} isn't above 0"
            )
        chosen = known & (year == one)
        relative[chosen] = amount[chosen] / index
    return relative


class _NoEstimate(Exception):
    """Why an equation has no finite estimate."""


def _check_terms(design: np.ndarray, weight: np.ndarray) -> np.ndarray:
    """Return each row times the root of its weight, if its terms differ."""
    weighted = design * np.sqrt(weight)[:, None]
    if np.linalg.matrix_rank(weighted) < design.shape[1]:
        raise _NoEstimate("its terms depend on each other")
    return weighted


def _fit_chance(
    design: np.ndarray, worked: np.ndarray, weight: np.ndarray
) -> np.ndarray:
    """Weighted logit, by Newton's method from 0."""
    _check_terms(design, weight)
    coefficients = np.zeros(design.shape[1])
    for _ in range(_NEWTON_ROUNDS):
        line = design @ coefficients
        # Each chance is computed for itself: as 1 less the other, a small
        # one would round to 0, and its rows would drop out of both sums.
        pay, none = expit(line), expit(-line)
        slope = design.T @ (weight * np.where(worked, none, -pay))
        curvature = design.T @ (design * (weight * pay * none)[:, None])
        try:
            step = np.linalg.solve(curvature, slope)
        except np.linalg.LinAlgError as error:
            raise _NoEstimate("a singular matrix") from error
        coefficients = coefficients + step
        if not np.isfinite(coefficients).all():
            break
        if np.abs(step).max() < _NEWTON_STEP:
            return coefficients
    raise _NoEstimate(f"it doesn't settle in {_NEWTON_ROUNDS} rounds")


def _fit_pay(
    design: np.ndarray, log_pay: np.ndarray, weight: np.ndarray
) -> np.ndarray:
    """Weighted least squares."""
    weighted = _check_terms(design, weight)
    return np.linalg.lstsq(weighted, log_pay * np.sqrt(weight), rcond=None)[0]


def _fit_group(name: str, rows: pd.DataFrame) -> GroupFit:
    """Fit one group's two equations on its rows."""
    terms = GROUP_TERMS[name]
    design = rows[list(terms)].to_numpy(dtype=np.float64)
    weight = rows["weight"].to_numpy()
    worked = rows["pay"].to_numpy() > 0
    log_pay = np.log(rows["pay"].to_numpy()[worked])
    equation = "chance"
    try:
        chance = _fit_chance(design, worked, weight)
        equation = "pay"
        pay = _fit_pay(design[worked], log_pay, weight[worked])
    except (_NoEstimate, np.linalg.LinAlgError) as error:
        raise OlderEarningsError(
            "no_finite_estimate",
            f"group {name!r} has none for its {equation}: {error}",
        ) from error
    return GroupFit(
        chance=dict(zip(terms, chance.tolist(), strict=True)),
        pay=dict(zip(terms, pay.tolist(), strict=True)),
        residuals=log_pay - design[worked] @ pay,
        residual_weights=weight[worked],
        people=int(rows["person"].nunique()),
        workers=int(rows["person"][worked].nunique()),
    )


def fit_older_earnings(
    panel: pd.DataFrame,
    wage_index: ProjectedWageIndex,
    *,
    first_year: int,
    age_lead: int,
    minimum_people: int,
) -> OlderEarningsLaw:
    """Fit the law on the panel's rows of ages 65 to 69.

    ``panel`` is that of ``fit_forward_earnings`` and ``wage_index`` that of
    the generator which the law will stand beside.  Rows from ``first_year``
    to the index's ``boundary_year`` are fitted, odd years too, each at its
    own weight.  Missing pay is unknown, not 0.  A row of weight 0 isn't
    fitted, but still serves as somebody's last or earlier amount.

    ``age_lead`` is how many years the panel's ages run ahead of a run's: 1
    for ``family_earnings_panel``, whose ages are those at the interview, a
    year after the pay.  Each group needs ``minimum_people`` different people
    with pay, and as many without.
    """
    if age_lead not in (0, 1):
        raise ValueError(f"age_lead is 0 or 1, not {age_lead!r}")
    if not minimum_people >= 1:
        raise ValueError(f"minimum_people is 1 or more, not {minimum_people}")
    rows = _checked_rows(panel, wage_index.boundary_year, int(age_lead))
    rows["last"] = _amount_before(rows, PERIOD_STEP)
    rows["earlier"] = _amount_before(rows, 2 * PERIOD_STEP)
    rows = rows[
        rows["age"].between(FIRST_AGE, LAST_AGE) & (rows["year"] >= first_year)
    ]
    fate = np.select(
        [rows["weight"] == 0, rows["pay"].isna(), rows["last"].isna()],
        _COUNTS[:3],
        default=_COUNTS[3],
    )
    counts = {name: int((fate == name).sum()) for name in _COUNTS}

    rows = rows[fate == "used"].copy()
    year = rows["year"].to_numpy()
    amounts = {}
    for name, lag in (("pay", 0), ("last", 1), ("earlier", 2)):
        amounts[name] = _relative_pay(
            rows[name].to_numpy(), year - lag * PERIOD_STEP, wage_index
        )
    last, earlier = amounts["last"], amounts["earlier"]
    members = {
        "both": (last > 0) & (earlier > 0),
        "last": (last > 0) & (earlier == 0),
        "earlier": (last == 0) & (earlier > 0),
        "neither": (last == 0) & (earlier == 0),
        "last_unknown": last > 0,
        "none_unknown": last == 0,
    }
    rows["pay"] = amounts["pay"]
    rows["constant"] = 1.0
    rows["age"] -= CENTRAL_AGE
    for name in ("last", "earlier"):
        # No group that has the term holds anybody with an amount of 0.
        with np.errstate(divide="ignore"):
            rows[name] = np.log(amounts[name])

    for name, chosen in members.items():
        group = rows[chosen]
        for what, some in (
            ("with pay", group["pay"] > 0),
            ("without pay", group["pay"] == 0),
        ):
            people = int(group["person"][some].nunique())
            if people < minimum_people:
                raise OlderEarningsError(
                    "too_few_people",
                    f"group {name!r} has {people} people {what}, fewer than "
                    f"{minimum_people}",
                )
    return OlderEarningsLaw(
        wage_index=wage_index,
        groups={
            name: _fit_group(name, rows[chosen])
            for name, chosen in members.items()
        },
        counts=counts,
    )


# --- The generator ----------------------------------------------------------


def _ages(frame: pd.DataFrame) -> np.ndarray:
    if "age" not in frame:
        raise ValueError("earnings frame is missing column 'age'")
    return pd.to_numeric(frame["age"]).to_numpy(
        dtype=np.float64, na_value=np.nan
    )


@dataclass(frozen=True)
class OlderEarningsGenerator:
    """A model for ``apply_earnings`` with this law for ages 65 to 69.

    Everybody younger, everybody outside the fitted domain and every odd year
    goes to ``base`` with the same frame, year and stream.  From age 70 on,
    ``after_69="leave"`` takes people out of the earnings domain: their
    earnings of 0 then mean that there's no law, not that there's no pay.
    ``after_69="stop"`` refuses to go on instead.

    It has no ``realized_earn_2014_by_person`` on purpose: with one, the
    engine would take it for a bare generator and wrap it again.
    """

    base: Any
    law: OlderEarningsLaw
    after_69: str = field(kw_only=True)

    def __post_init__(self) -> None:
        if self.after_69 not in ("leave", "stop"):
            raise ValueError(
                f"after_69 is 'leave' or 'stop', not {self.after_69!r}"
            )
        base = wrap_earnings_domain(self.base)
        if not isinstance(base, EarningsDomainAdapter):
            raise TypeError("base must be a fitted forward generator")
        if self.law.wage_index != base.generator.wage_index:
            raise OlderEarningsError(
                "wage_path_differs",
                "the law and the base generator need one wage index",
            )
        object.__setattr__(self, "base", base)

    @property
    def domain_person_ids(self) -> frozenset[int]:
        """The base's fitted domain, whatever the people's ages."""
        return self.base.domain_person_ids

    @property
    def earnings_frame_update_columns(self) -> tuple[str, ...]:
        """The base's state columns; this law fills them with NaN."""
        return self.base.earnings_frame_update_columns

    def materialize_initial_frame(self, frame: pd.DataFrame) -> pd.DataFrame:
        """The base's starting frame."""
        return self.base.materialize_initial_frame(frame)

    def validate_domain(self, frame: pd.DataFrame) -> np.ndarray:
        """Say who has a law: the base's check up to 69, nobody from 70."""
        marked = earnings_domain_mask(frame)
        over = _ages(frame) >= LAST_AGE + 1
        if self.after_69 == "stop" and (marked & over).any():
            raise _over_69(frame, marked & over)
        domain = np.zeros(len(frame), dtype=bool)
        domain[~over] = self.base.validate_domain(frame.loc[~over])
        return domain

    def generate(
        self, frame: pd.DataFrame, year: int, rng: np.random.Generator
    ) -> np.ndarray:
        """One person's earnings of ``year``, from this law or the base."""
        if self._is_drawn_here(frame, year):
            return self._draw(frame, year, rng)
        return self.base.generate(frame, year, rng)

    def generate_with_frame_updates(
        self, frame: pd.DataFrame, year: int, rng: np.random.Generator
    ) -> tuple[np.ndarray, Mapping[str, np.ndarray]]:
        """The same for a base that carries state columns of its own."""
        if self._is_drawn_here(frame, year):
            updates = {
                column: np.full(len(frame), np.nan)
                for column in self.earnings_frame_update_columns
            }
            return self._draw(frame, year, rng), updates
        return self.base.generate_with_frame_updates(frame, year, rng)

    def _is_drawn_here(self, frame: pd.DataFrame, year: int) -> bool:
        age = _ages(frame)
        over = age >= LAST_AGE + 1
        if over.any():
            raise _over_69(frame, over)
        if year % PERIOD_STEP != 0:
            return False
        here = self.base.validate_domain(frame) & ~(age < FIRST_AGE)
        if here.any() and len(frame) != 1:
            raise OlderEarningsError(
                "one_person_a_call",
                f"{len(frame)} people share a frame with one of 65 to 69",
                frame.loc[here, "person_id"].tolist(),
            )
        return bool(here.any())

    def _draw(
        self, frame: pd.DataFrame, year: int, rng: np.random.Generator
    ) -> np.ndarray:
        """Draw one person.  Both uniforms are taken, with pay or without."""
        uniforms = rng.random(2)
        try:
            pay = self.law.draw(
                _ages(frame)[0],
                year,
                frame["gen_earn_w2"].iloc[0],
                frame["gen_earn_w4"].iloc[0],
                uniforms,
            )
        except OlderEarningsError as error:
            raise OlderEarningsError(
                error.reason, error.detail, frame["person_id"].tolist()
            ) from error
        return np.asarray([pay], dtype=np.float64)


def _over_69(frame: pd.DataFrame, over: np.ndarray) -> OlderEarningsError:
    return OlderEarningsError(
        "over_69",
        f"people of 70 or over, for whom there's no law: {int(over.sum())}",
        frame.loc[over, "person_id"].tolist(),
    )
