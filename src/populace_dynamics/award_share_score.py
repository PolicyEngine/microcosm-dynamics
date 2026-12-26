"""Score a forecast of award shares by age against rows printed later.

Supplement Table 6.B5.1 prints, by sex and entitlement year, the
percentage of retired-worker awards at each age.  This module measures how
far a forecast made from earlier rows lies from the rows printed later, for
the rule of finished runs (:func:`schedule_forecast`) and for a straight
line through earlier years (:func:`trend_forecast`).  It reports the
distance.  It sets no pass or fail.

Finished runs draw whole claim ages and reuse the schedule's last row for
every later year; this scores that rule.  New runs draw months
(``claiming_by_month.py``), with rows up to a named year and the claims at
full retirement age moved to each person's own.  To score them, add up
their months by age into a :class:`ClaimForecast` by hand and name the last
row that was read.

Published rows are read with ``ClaimAgeReference.row`` only.
``claiming.claim_age_distribution`` and ``claiming.claim_age_pmf`` answer
every year after 2022 with the 2022 row, so a score that read them would
compare that row with itself.

Disability conversions are left out of the shares, as in the model's own
claim ages: a disabled worker's benefit "automatically converts" at full
retirement age (footnote b of the table), so nobody chose that age.

Each score carries three labels.  ``REPORT_ONLY``: nothing passes or
fails on it.  ``NOT_HELD_OUT``: the repository already held the rows when
this module was written.  ``NO_RISK_DENOMINATOR``: the shares count people
who claimed, and say nothing about insured people who haven't.

A forecast is shares of one whole.  ``BAD_FORECAST`` stops the score if a
share in a row to be scored isn't a number from 0 to 1, as with shares in
percent, or if the row doesn't add up to 1 within a billionth.  A share below
0 can hide in a right sum, and would misplace more awards than there are.
Shares are added up exactly or in double precision, since shorter floats can
round a wrong sum to 1.

A forecast has shares for a row or a reason why there are none, never both.
The reasons are ``TREND_OUTSIDE_RANGE`` and ``NO_FORECAST``; any other, in any
row, is a ``BAD_FORECAST``.  ``YEAR_NOT_PUBLISHED`` is the score's to say,
since only the outcome shows it.

``BAD_YEARS`` stops a forecast whose last year isn't a whole number, since
nobody can tell what it saw, and a schedule with such a row.  A masked number
is unknown, whatever NumPy keeps behind the mask; in a schedule's shares it is
a ``BAD_SCHEDULE``.
"""

from __future__ import annotations

import hashlib
import math
import operator
from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from fractions import Fraction
from numbers import Rational, Real
from pathlib import Path

import numpy as np
import pandas as pd

from populace_dynamics.claiming import (
    CLAIM_AGES,
    ClaimAgeReference,
)
from populace_dynamics.claiming import _load as _read_reference
from populace_dynamics.engine.steps import ClaimingSchedule

__all__ = [
    "BAD_FORECAST",
    "BAD_SCHEDULE",
    "BAD_TABLE_ROW",
    "BAD_YEARS",
    "CLAIM_GROUPS",
    "FILE_CHANGED",
    "FORECAST_SAW_THE_YEAR",
    "LABELS",
    "LAST_ROW",
    "LINEAR_TREND",
    "NO_FORECAST",
    "OUTCOME_PATH",
    "SCORED",
    "SHARE_MISSING",
    "TREND_OUTSIDE_RANGE",
    "YEAR_NOT_PUBLISHED",
    "AwardShareScoreError",
    "ClaimForecast",
    "ScoreRow",
    "ShareScore",
    "published_outcome",
    "published_shares",
    "schedule_forecast",
    "score_forecast",
    "trend_forecast",
]

#: The 2026 edition of the table, with entitlement years to 2025.
OUTCOME_PATH = (
    Path(__file__).resolve().parents[2]
    / "data"
    / "external"
    / "ssa_claim_ages_2026supplement.json"
)
_OUTCOME_SHA256 = (
    "1721f82ae6bc865a1e19f22a9578963032e7b30da9ba3f6f53448ab49fd17210"
)

#: A forecast's rule.
LAST_ROW = "LAST_ROW"
LINEAR_TREND = "LINEAR_TREND"

#: The state of a row in a score.  Only a ``SCORED`` row has numbers.
SCORED = "SCORED"
YEAR_NOT_PUBLISHED = "YEAR_NOT_PUBLISHED"
TREND_OUTSIDE_RANGE = "TREND_OUTSIDE_RANGE"
NO_FORECAST = "NO_FORECAST"
#: What a forecast itself may give as the state of a row without shares.
_REFUSALS = (TREND_OUTSIDE_RANGE, NO_FORECAST)

#: The reason of an :class:`AwardShareScoreError`.
FORECAST_SAW_THE_YEAR = "FORECAST_SAW_THE_YEAR"
SHARE_MISSING = "SHARE_MISSING"
BAD_FORECAST = "BAD_FORECAST"
BAD_TABLE_ROW = "BAD_TABLE_ROW"
BAD_SCHEDULE = "BAD_SCHEDULE"
BAD_YEARS = "BAD_YEARS"
FILE_CHANGED = "FILE_CHANGED"

LABELS = ("REPORT_ONLY", "NOT_HELD_OUT", "NO_RISK_DENOMINATOR")

_SEXES = ("male", "female")
_CONVERSIONS = "disability_conversion"
#: Each group's printed columns, its ages in the schedule, and the age that
#: stands for it in a mean.
_GROUPS = {
    "age62": (("age62",), (62,), 62),
    "age63": (("age63",), (63,), 63),
    "age64": (("age64",), (64,), 64),
    "age65": (
        ("age65_before_fra", "age65_at_fra", "age65_after_fra"),
        (65,),
        65,
    ),
    "age66": (
        ("age66_before_fra", "age66_at_fra", "age66_after_fra"),
        (66,),
        66,
    ),
    "age67_69": (("age67_69",), (67, 68, 69), 68),
    "age70plus": (("age70plus",), (70,), 70),
}
CLAIM_GROUPS = tuple(_GROUPS)
#: How far from 100 a row's printed percentages may add up.
_ROUNDING = Fraction(1, 2)
#: How far from 1 a forecast's shares may add up, for rounding in floats.
_FLOAT_ROUNDING = Fraction(1, 10**9)

#: Shares from the table are fractions, those from a schedule are floats.
Share = Fraction | float


class AwardShareScoreError(ValueError):
    """The input can't be used; ``reason`` is one of the names above."""

    def __init__(self, reason: str, detail: str) -> None:
        super().__init__(f"{reason}: {detail}")
        self.reason = reason


@dataclass(frozen=True)
class ClaimForecast:
    """Shares by (sex, year) and group, or a reason why there are none.

    ``last_year_used`` is the last table year that the forecast read.
    ``refused`` gives a row's reason, one of the module's own.
    """

    rule: str
    last_year_used: int
    shares: Mapping[tuple[str, int], Mapping[str, Share]]
    refused: Mapping[tuple[str, int], str] = field(default_factory=dict)


@dataclass(frozen=True)
class ScoreRow:
    """One sex and year; its numbers are None unless it is ``SCORED``.

    ``difference`` is forecast minus published.  ``misplaced`` is half the
    sum of the absolute differences: the share of awards that would have to
    move to another group for the two to agree.  ``mean_age_gap`` is the
    forecast's mean age minus the published one, in years, with 67 to 69 as
    68 and 70 or older as 70.
    """

    sex: str
    year: int
    state: str
    forecast: Mapping[str, Share] | None = None
    published: Mapping[str, Fraction] | None = None
    difference: Mapping[str, Share] | None = None
    misplaced: Share | None = None
    mean_age_gap: Share | None = None


@dataclass(frozen=True)
class ShareScore:
    """Every row asked for, with the number of rows in each state."""

    rows: tuple[ScoreRow, ...]
    counts: Mapping[str, int]
    mean_misplaced: Share | None
    supplement_year: int
    rule: str
    last_year_used: int
    labels: tuple[str, ...] = field(default=LABELS, init=False)


def _whole_year(year: object) -> int:
    """A year that is a whole number.

    Python would take True for 1, and a masked array for the number that its
    mask hides.
    """
    try:
        if isinstance(year, bool) or np.ma.is_masked(year):
            raise TypeError("true, false or masked")
        return operator.index(year)
    except TypeError as error:
        raise AwardShareScoreError(
            BAD_YEARS, f"{year!r} is no whole year"
        ) from error


def _checked_years(years: Iterable[int], at_least: int = 1) -> tuple[int, ...]:
    # An array without dimensions has the method and still can't be walked.
    try:
        given = tuple(years)
    except TypeError as error:
        raise AwardShareScoreError(
            BAD_YEARS, f"{years!r} aren't years"
        ) from error
    checked = tuple(map(_whole_year, given))
    if len(checked) < at_least or len(set(checked)) != len(checked):
        raise AwardShareScoreError(
            BAD_YEARS, f"need {at_least} or more different years: {checked}"
        )
    return checked


def _table_row(
    reference: ClaimAgeReference, sex: str, year: int
) -> dict | None:
    try:
        return reference.row(sex, year)
    except KeyError:
        return None


def _percentage(value: object, where: str) -> Fraction:
    """A printed number exactly, as the decimal that the table prints."""
    if (
        type(value) not in (int, float)
        or not math.isfinite(value)
        or value < 0
    ):
        raise AwardShareScoreError(BAD_TABLE_ROW, f"{where} is {value!r}")
    return Fraction(str(value))


def published_shares(
    reference: ClaimAgeReference, sex: str, year: int
) -> dict[str, Fraction]:
    """Each group's share of the awards that aren't conversions, 0 to 1."""
    row = _table_row(reference, sex, year)
    if row is None:
        raise AwardShareScoreError(
            BAD_YEARS, f"the table has no row for {sex} {year}"
        )
    columns = {group: names for group, (names, _, _) in _GROUPS.items()}
    columns[_CONVERSIONS] = (_CONVERSIONS,)
    printed = {
        group: [
            row["raw"][name]
            for name in names
            if row["raw"].get(name) is not None
        ]
        for group, names in columns.items()
    }
    missing = [group for group, values in printed.items() if not values]
    if missing:
        raise AwardShareScoreError(
            SHARE_MISSING, f"{sex} {year} has no column for {missing}"
        )
    percent = {}
    for group, values in printed.items():
        where = f"{group} for {sex} {year}"
        percent[group] = sum(_percentage(value, where) for value in values)
        collapsed = _percentage(row["categories"].get(group), where)
        if percent[group] != collapsed:
            raise AwardShareScoreError(
                BAD_TABLE_ROW, f"{where} differs from its categories"
            )
    total = sum(percent.values())
    claims = total - percent[_CONVERSIONS]
    if abs(total - 100) > _ROUNDING or claims == 0:
        raise AwardShareScoreError(
            BAD_TABLE_ROW,
            f"{sex} {year} adds up to {float(total)} percent, "
            f"{float(claims)} without conversions",
        )
    return {group: percent[group] / claims for group in CLAIM_GROUPS}


def _schedule_shares(
    schedule: ClaimingSchedule, sex: str, year: int
) -> dict[str, float]:
    try:
        ages, probability = schedule.distribution(sex, year)
    except (KeyError, TypeError, ValueError) as error:
        raise AwardShareScoreError(BAD_SCHEDULE, str(error)) from error
    if tuple(ages.tolist()) != CLAIM_AGES:
        raise AwardShareScoreError(
            BAD_SCHEDULE, f"{sex} {year} has the ages {ages.tolist()}"
        )
    mass = dict(zip(CLAIM_AGES, probability.tolist(), strict=True))
    # Rounding can lift a sum of floats a hair above 1.
    return {
        group: min(1.0, sum(mass[age] for age in group_ages))
        for group, (_, group_ages, _) in _GROUPS.items()
    }


def schedule_forecast(
    schedule: ClaimingSchedule, *, years: Iterable[int]
) -> ClaimForecast:
    """The model's rule: the schedule's nearest row, so its last one later.

    Every row of the schedule is checked, also those that no year uses.
    """
    years = _checked_years(years)
    last: dict[str, int] = {}
    for sex, key in schedule.pmf:
        year = _whole_year(key)
        last[sex] = max(year, last.get(sex, year))
    if not set(_SEXES) <= set(last) or len(set(last.values())) != 1:
        raise AwardShareScoreError(
            BAD_SCHEDULE, f"needs one last year for both sexes: {last}"
        )
    for (sex, year), row in schedule.pmf.items():
        _schedule_shares(schedule, sex, year)
        # The schedule reads the number behind a mask.
        if any(np.ma.is_masked(row[age]) for age in CLAIM_AGES):
            raise AwardShareScoreError(
                BAD_SCHEDULE, f"{sex} {year} has a masked share"
            )
    return ClaimForecast(
        rule=LAST_ROW,
        last_year_used=last["male"],
        shares={
            (sex, year): _schedule_shares(schedule, sex, year)
            for sex in _SEXES
            for year in years
        },
    )


def trend_forecast(
    reference: ClaimAgeReference,
    *,
    fit_years: Iterable[int],
    years: Iterable[int],
) -> ClaimForecast:
    """An exact least-squares line through the shares of the fit years.

    A year with a share below 0 or above 1 in any group is refused, never
    clipped.
    """
    fit_years = _checked_years(fit_years, at_least=3)
    years = _checked_years(years)
    middle = Fraction(sum(fit_years), len(fit_years))
    spread = sum((year - middle) ** 2 for year in fit_years)
    shares: dict[tuple[str, int], dict[str, Fraction]] = {}
    refused: dict[tuple[str, int], str] = {}
    for sex in _SEXES:
        fit = {
            year: published_shares(reference, sex, year) for year in fit_years
        }
        level = {
            group: sum(row[group] for row in fit.values()) / len(fit)
            for group in CLAIM_GROUPS
        }
        slope = {
            group: sum((y - middle) * row[group] for y, row in fit.items())
            / spread
            for group in CLAIM_GROUPS
        }
        for year in years:
            line = {
                group: level[group] + slope[group] * (year - middle)
                for group in CLAIM_GROUPS
            }
            if all(0 <= share <= 1 for share in line.values()):
                shares[sex, year] = line
            else:
                refused[sex, year] = TREND_OUTSIDE_RANGE
    return ClaimForecast(LINEAR_TREND, max(fit_years), shares, refused)


def _is_missing(share: object) -> bool:
    if share is None or share is pd.NA:
        return True
    # An array compared with itself gives an array, not a yes or no.
    return isinstance(share, Real) and share != share


def _plain(share: Real) -> Share:
    """An exact share as a fraction, any other as Python's own float."""
    if isinstance(share, Rational):
        return Fraction(int(share.numerator), int(share.denominator))
    return float(share)


def _check_refusals(forecast: ClaimForecast) -> None:
    """Every reason is a known one and stands where there are no shares."""
    for key, state in forecast.refused.items():
        if not isinstance(state, str) or state not in _REFUSALS:
            raise AwardShareScoreError(
                BAD_FORECAST, f"{state!r} is no reason to refuse {key}"
            )
        if key in forecast.shares:
            raise AwardShareScoreError(
                BAD_FORECAST, f"{key} has shares and is refused as {state}"
            )


def _score_row(
    forecast: ClaimForecast, outcome: ClaimAgeReference, sex: str, year: int
) -> ScoreRow:
    if _table_row(outcome, sex, year) is None:
        return ScoreRow(sex, year, YEAR_NOT_PUBLISHED)
    if (sex, year) in forecast.refused:
        return ScoreRow(sex, year, forecast.refused[sex, year])
    if (sex, year) not in forecast.shares:
        return ScoreRow(sex, year, NO_FORECAST)
    given = forecast.shares[sex, year]
    missing = [
        group
        for group in CLAIM_GROUPS
        if group not in given or _is_missing(given[group])
    ]
    if missing:
        raise AwardShareScoreError(
            SHARE_MISSING, f"the forecast for {sex} {year} lacks {missing}"
        )
    for group in CLAIM_GROUPS:
        share = given[group]
        if (
            isinstance(share, bool)
            or not isinstance(share, Real)
            or not 0 <= share <= 1
        ):
            raise AwardShareScoreError(
                BAD_FORECAST,
                f"the forecast for {sex} {year} has {share} for {group}, "
                "not a share from 0 to 1",
            )
    # Shorter floats would round what they add up to.
    given = {group: _plain(given[group]) for group in CLAIM_GROUPS}
    exact = all(isinstance(share, Fraction) for share in given.values())
    total = (sum if exact else math.fsum)(given.values())
    if abs(total - 1) > _FLOAT_ROUNDING:
        raise AwardShareScoreError(
            BAD_FORECAST,
            f"the forecast for {sex} {year} adds up to {float(total)}, not 1",
        )
    published = published_shares(outcome, sex, year)
    difference = {
        group: given[group] - published[group] for group in CLAIM_GROUPS
    }
    return ScoreRow(
        sex=sex,
        year=year,
        state=SCORED,
        forecast=given,
        published=published,
        difference=difference,
        misplaced=sum(abs(gap) for gap in difference.values()) / 2,
        mean_age_gap=sum(
            age * difference[group] for group, (_, _, age) in _GROUPS.items()
        ),
    )


def score_forecast(
    forecast: ClaimForecast,
    outcome: ClaimAgeReference,
    *,
    years: Iterable[int],
) -> ShareScore:
    """Compare a forecast with the outcome's rows, men first.

    A sex and year without a score keeps its row, with the reason as its
    state, and stays out of ``mean_misplaced``.
    """
    years = _checked_years(years)
    last_year_used = _whole_year(forecast.last_year_used)
    if last_year_used >= min(years):
        raise AwardShareScoreError(
            FORECAST_SAW_THE_YEAR,
            f"it used rows to {last_year_used}, and the first year to score "
            f"is {min(years)}",
        )
    _check_refusals(forecast)
    rows = tuple(
        _score_row(forecast, outcome, sex, year)
        for sex in _SEXES
        for year in years
    )
    misplaced = [row.misplaced for row in rows if row.state == SCORED]
    return ShareScore(
        rows=rows,
        counts=dict(Counter(row.state for row in rows)),
        mean_misplaced=(
            sum(misplaced) / len(misplaced) if misplaced else None
        ),
        supplement_year=outcome.supplement_year,
        rule=forecast.rule,
        last_year_used=last_year_used,
    )


def published_outcome(path: Path | str = OUTCOME_PATH) -> ClaimAgeReference:
    """The 2026 edition, if the file is the one committed for this score.

    Each call reads the file again.  ``load_claim_age_reference`` hands every
    caller the same rows, so a change to them would reach this score too.
    """
    digest = hashlib.sha256(Path(path).read_bytes()).hexdigest()
    if digest != _OUTCOME_SHA256:
        raise AwardShareScoreError(
            FILE_CHANGED, f"{Path(path).name} has SHA-256 {digest}"
        )
    return _read_reference(Path(path))
