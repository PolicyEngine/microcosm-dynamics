"""Compare earnings growth and persistence in two sets of careers.

:func:`score_career_changes` takes a reference and a candidate set of
careers, with one row for each person and year, and pairs a person's row in
a start year with the same person's row ``horizon`` years later. By age band
and sex it gives six measures for each set and their difference, and it
counts every row of both sets.

The score is a report and no gate: it says how far apart two sets are, not
whether that is too far. A difference can also come from who is in a cell.

Missing earnings are unknown and stay out of the measures. Earnings of zero
are a year without pay, so a table that writes zero for people whose pay it
never drew has to pass that pay as missing.

Pay ties only with pay in its own cell, among the people of its measure with
a weight above zero, so nobody outside a cell can change its numbers.

An identifier that is empty or only spaces is refused, for the person as for
the respondent: rows without a name would be paired as one person's. True or
false is refused too, there and wherever a number belongs. True equals 1 and
false equals 0, so one person would get another one's pay.
"""

from __future__ import annotations

import math
import operator
from collections.abc import Hashable, Mapping
from dataclasses import dataclass
from itertools import pairwise
from numbers import Real
from typing import NamedTuple

import numpy as np
import pandas as pd

from populace_dynamics.harness.epuf_cells import weighted_spearman
from populace_dynamics.harness.moments import weighted_moments

__all__ = [
    "MEASURES",
    "OTHER_CLASSES",
    "PAIR_CLASSES",
    "SEXES",
    "CareerChangeScore",
    "CareerSet",
    "CareersNotComparable",
    "ScoreSettings",
    "score_career_changes",
]

SEXES: tuple[str, ...] = ("female", "male")
#: What a row in a start year and in a band can be, by start and end pay.
PAIR_CLASSES: tuple[str, ...] = (
    "start_unknown",
    "end_missing",
    "end_unknown",
    "neither",
    "stopped",
    "started",
    "both",
)
#: Where the other rows go: a start year outside all bands, or another year.
OTHER_CLASSES: tuple[str, ...] = ("outside_bands", "other_year")
#: The classes that each measure uses. A share counts the first of its two.
MEASURES: dict[str, tuple[str, ...]] = {
    "stay": ("both", "stopped"),
    "start": ("started", "neither"),
    "growth_mean": ("both",),
    "growth_sd": ("both",),
    "persistence": ("both",),
    "rank_persistence": ("both",),
}
_COLUMNS = ("person_id", "year", "age", "sex", "earnings", "weight")
#: Columns that say that a set holds copies of its respondents.
_COPY_MARKS = ("support_clone_index", "support_channel")
#: Log pay this close to the next lower one ties with it. Equal real pay,
#: computed in two years, differs by about 1e-15. At $10 million a cent
#: exceeds this threshold. At higher amounts sufficiently small differences
#: can tie.
_SAME_LOG_PAY = 1e-10
#: ``weighted_spearman`` gives no correlation for fewer pairs.
_FEWEST_RANKED_PAIRS = 3


class CareersNotComparable(ValueError):
    """A set can't be scored, or not against the other one.

    ``reason`` is ``source_person_missing`` or ``source_person_gaps`` for a
    set whose respondents aren't known, and ``concept_differs``,
    ``years_not_covered``, ``years_copied`` or ``index_year_missing`` for a
    score; ``details`` says what differs, is missing or is copied.
    """

    def __init__(self, reason: str, **details: object) -> None:
        self.reason = reason
        self.details = details
        super().__init__(f"{reason}: {details}")


@dataclass(frozen=True, eq=False)
class CareerSet:
    """One set of careers.

    ``concept`` names the pay, such as "labor income"; only sets with the
    same concept can be compared. ``rows`` is copied and holds one row for
    each person and year: ``person_id``, ``year``, ``age``, ``sex``
    ("female" or "male"), ``earnings`` in that year's dollars (missing if
    unknown, 0 for no pay) and ``weight``.

    In a set of drawn careers, one survey respondent can stand behind many
    people. The further column ``source_person_id`` then names each row's
    respondent, and a pair takes that of its start row. Without the column,
    every ``person_id`` is a respondent, unless ``support_clone_index`` or
    ``support_channel`` says that the rows hold copies: such a set is
    refused, and so is one with a gap in ``source_person_id``, where a blank
    is a gap.

    ``copied_years`` names the years whose pay only repeats or averages a
    neighboring year, as where a law draws pay in every second year; it is
    empty if there are none. Between a year and its repeat, pay shows no
    spread in growth and a persistence of 1, so none of these years can be a
    start or end year.
    """

    name: str
    concept: str
    rows: pd.DataFrame
    copied_years: tuple[int, ...]

    def __post_init__(self) -> None:
        for field in ("name", "concept"):
            text = getattr(self, field)
            if not isinstance(text, str) or not text.strip():
                raise ValueError(f"a career set needs a {field}, not {text!r}")
        rows = self.rows.copy()
        _checked_rows(rows)
        years = tuple(_integer(y, "a copied year") for y in self.copied_years)
        object.__setattr__(self, "rows", rows)
        object.__setattr__(self, "copied_years", years)


@dataclass(frozen=True)
class ScoreSettings:
    """What to compare. Nothing has a default.

    ``start_years`` and ``age_bands`` are given in increasing order; a band
    such as ``(25, 34)`` holds both its ends, by the age in the start year.
    A cell with fewer than ``min_people`` different respondents is refused.
    """

    start_years: tuple[int, ...]
    horizon: int
    age_bands: tuple[tuple[int, int], ...]
    min_people: int

    def __post_init__(self) -> None:
        years = tuple(_integer(y, "a start year") for y in self.start_years)
        if not years or any(a >= b for a, b in pairwise(years)):
            raise ValueError(
                f"start_years must hold years in increasing order: {years}"
            )
        bands = tuple(
            tuple(_integer(age, "the end of an age band") for age in band)
            for band in self.age_bands
        )
        if not bands or any(len(b) != 2 or b[0] > b[1] for b in bands):
            raise ValueError(
                f"age_bands must hold pairs of a low and a high age: {bands}"
            )
        if any(a[1] >= b[0] for a, b in pairwise(bands)):
            raise ValueError(
                f"age_bands must increase and share no age: {bands}"
            )
        object.__setattr__(self, "start_years", years)
        object.__setattr__(self, "age_bands", bands)
        for field in ("horizon", "min_people"):
            value = _integer(getattr(self, field), field)
            if value < 1:
                raise ValueError(f"{field} must be 1 or more, not {value}")
            object.__setattr__(self, field, value)


@dataclass(frozen=True, eq=False)
class CareerChangeScore:
    """The measures of both sets by band and sex, and the count of all rows.

    ``cells`` has a line for each band, sex and measure. A refused side is
    NaN and has its reason in ``refusal_reference`` or
    ``refusal_candidate``. ``people_reference`` and ``people_candidate``
    count different respondents, not drawn people. ``counts`` has a line for
    each set, band, sex and class, and for each set and sex the rows outside
    all bands and in years that aren't start years.
    """

    reference_name: str
    candidate_name: str
    concept: str
    settings: ScoreSettings
    cells: pd.DataFrame
    counts: pd.DataFrame


def score_career_changes(
    reference: CareerSet,
    candidate: CareerSet,
    settings: ScoreSettings,
    wage_index: Mapping[int, float],
) -> CareerChangeScore:
    """Score the candidate's pay changes against the reference's.

    ``wage_index`` maps every start and end year to a wage level; growth and
    persistence are measured on pay over its year's index.
    """
    index = _checked_index(wage_index)
    if reference.concept != candidate.concept:
        raise CareersNotComparable(
            "concept_differs",
            reference=reference.concept,
            candidate=candidate.concept,
        )
    starts = settings.start_years
    needed = sorted({*starts, *(year + settings.horizon for year in starts)})
    sets = {"reference": reference, "candidate": candidate}
    sides = {side: _checked_rows(held.rows) for side, held in sets.items()}
    for side, rows in sides.items():
        covered = set(rows["year"])
        absent = [year for year in needed if year not in covered]
        if absent:
            raise CareersNotComparable(
                "years_not_covered", set=side, years=absent
            )
        copied = [year for year in needed if year in sets[side].copied_years]
        if copied:
            raise CareersNotComparable("years_copied", set=side, years=copied)
    absent = [year for year in needed if year not in index]
    if absent:
        raise CareersNotComparable("index_year_missing", years=absent)

    classified = {
        side: _classified(rows, settings, index)
        for side, rows in sides.items()
    }
    return CareerChangeScore(
        reference_name=reference.name,
        candidate_name=candidate.name,
        concept=reference.concept,
        settings=settings,
        cells=_cells(classified, settings),
        counts=_counts(classified, settings),
    )


def _is_flag(value: object) -> bool:
    """True or false, which Python and pandas take for 1 or 0."""
    return isinstance(value, (bool, np.bool_))


def _refuse_flags(rows: pd.DataFrame, column: str) -> None:
    values = rows[column]
    if isinstance(values, pd.DataFrame):
        raise ValueError(f"the career rows have two columns {column}")
    if values.dtype.kind in "bO" and any(map(_is_flag, values)):
        raise ValueError(f"{column} holds true or false")


def _integer(value: object, what: str) -> int:
    if _is_flag(value):
        raise ValueError(f"{what} must be a whole number, not {value!r}")
    try:
        return operator.index(value)
    except TypeError as error:
        raise ValueError(
            f"{what} must be a whole number, not {value!r}"
        ) from error


def _checked_index(wage_index: Mapping[int, float]) -> dict[Hashable, float]:
    index = dict(wage_index.items())
    for year, value in index.items():
        if _is_flag(year):
            raise ValueError(f"{year!r} is no year of the wage index")
        if (
            _is_flag(value)
            or not isinstance(value, Real)
            or not 0 < value < math.inf
        ):
            raise ValueError(
                f"the wage index must be positive and finite, not {value!r} "
                f"in {year}"
            )
    return index


def _numbers(rows: pd.DataFrame, column: str) -> np.ndarray:
    """A column as floats, with NaN for whatever is missing."""
    _refuse_flags(rows, column)
    try:
        return rows[column].to_numpy(dtype=np.float64, na_value=np.nan)
    except (TypeError, ValueError) as error:
        raise ValueError(f"{column} holds something but numbers") from error


def _unnamed(identifiers: pd.Series) -> pd.Series:
    """Which identifiers are missing, empty or only spaces."""
    return identifiers.isna() | identifiers.map(
        lambda name: isinstance(name, (str, bytes)) and not name.strip()
    ).astype(bool)


def _respondents(rows: pd.DataFrame) -> pd.Series:
    """The respondent behind each row; copies are no evidence of many."""
    if "source_person_id" not in rows.columns:
        marks = [mark for mark in _COPY_MARKS if mark in rows.columns]
        if marks:
            raise CareersNotComparable("source_person_missing", marks=marks)
        return rows["person_id"]
    source = rows["source_person_id"]
    gaps = _unnamed(source)
    if gaps.any():
        raise CareersNotComparable("source_person_gaps", rows=int(gaps.sum()))
    _refuse_flags(rows, "source_person_id")
    return source


def _checked_rows(rows: pd.DataFrame) -> pd.DataFrame:
    """The columns that the score uses, or a ValueError for malformed rows."""
    absent = [column for column in _COLUMNS if column not in rows.columns]
    if absent:
        raise ValueError(f"the career rows lack the column(s) {absent}")
    if _unnamed(rows["person_id"]).any():
        raise ValueError("every career row needs a person_id, and no blank")
    _refuse_flags(rows, "person_id")
    checked = pd.DataFrame(
        {
            "person": pd.factorize(rows["person_id"])[0],
            "respondent": pd.factorize(_respondents(rows))[0],
            "year": _numbers(rows, "year"),
            "age": _numbers(rows, "age"),
            "sex": rows["sex"].to_numpy(dtype=object),
            "pay": _numbers(rows, "earnings"),
            "weight": _numbers(rows, "weight"),
        }
    )
    for column in ("year", "age"):
        value = checked[column]
        if not (np.isfinite(value) & (value == np.floor(value))).all():
            raise ValueError(f"{column} must be a whole number in every row")
    if not checked["sex"].isin(SEXES).all():
        raise ValueError(f"sex must be one of {SEXES} in every row")
    if ((checked["pay"] < 0) | np.isinf(checked["pay"])).any():
        raise ValueError("earnings must be 0 or more and finite, or missing")
    if not (np.isfinite(checked["weight"]) & (checked["weight"] >= 0)).all():
        raise ValueError("weight must be 0 or more and finite in every row")
    if checked.duplicated(["person", "year"]).any():
        raise ValueError("a person has two rows for the same year")
    if (checked.groupby("person")["sex"].nunique() > 1).any():
        raise ValueError("a person's sex changes between rows")
    return checked


def _tied(values: np.ndarray) -> np.ndarray:
    """The values; one as close as ``_SAME_LOG_PAY`` to the next lower one
    takes the same value.
    """
    order = np.argsort(values, kind="stable")
    ascending = values[order]
    first = np.diff(ascending, prepend=-np.inf) > _SAME_LOG_PAY
    tied = np.empty_like(values)
    tied[order] = ascending[first][np.cumsum(first) - 1]
    return tied


def _classified(
    rows: pd.DataFrame, settings: ScoreSettings, index: dict[Hashable, float]
) -> pd.DataFrame:
    """Every row's band and class, and x and y where both years have pay.

    Band, sex and weight are those of the row itself, so a pair takes them
    from its start row. ``band`` is a position in ``settings.age_bands``, or
    -1 for a row in none of the ``PAIR_CLASSES``.
    """
    person, year = rows["person"], rows["year"]
    end_year = year + settings.horizon
    end_row = pd.MultiIndex.from_arrays([person, year]).get_indexer(
        pd.MultiIndex.from_arrays([person, end_year])
    )
    start_pay = rows["pay"].to_numpy()
    end_pay = np.where(end_row >= 0, start_pay[end_row], np.nan)

    band = np.full(len(rows), -1)
    for position, (low, high) in enumerate(settings.age_bands):
        band[rows["age"].between(low, high).to_numpy()] = position
    is_start = year.isin(settings.start_years).to_numpy()
    # The first condition that holds decides, in the order of the classes.
    held = np.select(
        [
            ~is_start,
            band < 0,
            np.isnan(start_pay),
            end_row < 0,
            np.isnan(end_pay),
            (start_pay == 0) & (end_pay == 0),
            end_pay == 0,
            start_pay == 0,
        ],
        [
            "other_year",
            "outside_bands",
            "start_unknown",
            "end_missing",
            "end_unknown",
            "neither",
            "stopped",
            "started",
        ],
        default="both",
    )
    band[~is_start] = -1
    both = held == "both"

    def log_real_pay(pay: np.ndarray, years: pd.Series) -> np.ndarray:
        real = np.full(len(rows), np.nan)
        levels = np.array([index[y] for y in years[both]], dtype=np.float64)
        real[both] = np.log(pay[both] / levels)
        return real

    return pd.DataFrame(
        {
            "respondent": rows["respondent"],
            "sex": rows["sex"],
            "weight": rows["weight"],
            "band": band,
            "class": held,
            "x": log_real_pay(start_pay, year),
            "y": log_real_pay(end_pay, end_year),
        }
    )


def _counts(
    classified: dict[str, pd.DataFrame], settings: ScoreSettings
) -> pd.DataFrame:
    keys = [
        (band, sex, held)
        for band in range(len(settings.age_bands))
        for sex in SEXES
        for held in PAIR_CLASSES
    ]
    keys += [(-1, sex, held) for sex in SEXES for held in OTHER_CLASSES]
    lines = []
    for side, rows in classified.items():
        weights = rows.groupby(["band", "sex", "class"])["weight"]
        size, total = weights.size().to_dict(), weights.sum().to_dict()
        for key in keys:
            band, sex, held = key
            low, high = (
                settings.age_bands[band] if band >= 0 else (pd.NA, pd.NA)
            )
            lines.append(
                {
                    "set": side,
                    "band_low": low,
                    "band_high": high,
                    "sex": sex,
                    "class": held,
                    "rows": size.get(key, 0),
                    "weight": total.get(key, 0.0),
                }
            )
    return pd.DataFrame(lines).astype(
        {"band_low": "Int64", "band_high": "Int64"}
    )


def _cells(
    classified: dict[str, pd.DataFrame], settings: ScoreSettings
) -> pd.DataFrame:
    weighted = {
        side: rows[rows["weight"] > 0] for side, rows in classified.items()
    }
    lines = []
    for band, (low, high) in enumerate(settings.age_bands):
        for sex in SEXES:
            groups = [
                rows[(rows["band"] == band) & (rows["sex"] == sex)]
                for rows in weighted.values()
            ]
            for measure in MEASURES:
                old, new = (
                    _measured(rows, measure, settings.min_people)
                    for rows in groups
                )
                lines.append(
                    {
                        "band_low": low,
                        "band_high": high,
                        "sex": sex,
                        "measure": measure,
                        "reference": old.value,
                        "candidate": new.value,
                        "difference": new.value - old.value,
                        "people_reference": old.people,
                        "people_candidate": new.people,
                        "refusal_reference": old.refusal,
                        "refusal_candidate": new.refusal,
                    }
                )
    return pd.DataFrame(lines)


class _Measured(NamedTuple):
    """A measure's value, its respondents and why it's refused, if so."""

    value: float
    people: int
    refusal: str = ""


def _measured(rows: pd.DataFrame, measure: str, min_people: int) -> _Measured:
    classes = MEASURES[measure]
    rows = rows[rows["class"].isin(classes)]
    people = rows["respondent"].nunique()
    too_few_pairs = (
        measure == "rank_persistence" and len(rows) < _FEWEST_RANKED_PAIRS
    )
    if people < min_people or too_few_pairs:
        return _Measured(math.nan, people, "too_few_people")

    weight = rows["weight"].to_numpy()
    if len(classes) == 2:
        counted = (rows["class"] == classes[0]).to_numpy()
        share = float(weight[counted].sum() / weight.sum())
        return _Measured(share, people)

    # Ties are settled here, where only this cell's people are left.
    x, y = (_tied(rows[pay].to_numpy()) for pay in ("x", "y"))
    if measure in ("growth_mean", "growth_sd"):
        growth = weighted_moments(y - x, weight)
        return _Measured(growth[measure.removeprefix("growth_")], people)
    # The rank correlation of a constant can come out as a number.
    if (x == x[0]).all() or (y == y[0]).all():
        return _Measured(math.nan, people, "no_spread")
    if measure == "rank_persistence":
        return _Measured(weighted_spearman(x, y, weight), people)
    start, end = weighted_moments(x, weight), weighted_moments(y, weight)
    covariance = np.average(
        (x - start["mean"]) * (y - end["mean"]), weights=weight
    )
    return _Measured(float(covariance / (start["sd"] * end["sd"])), people)
