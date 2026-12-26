"""Time at risk and deaths of survey members, from interview to interview.

The older count gives somebody the whole calendar year of an interview as
time at risk. Nobody was watched before the interview, and somebody who died
before it couldn't be interviewed, so the fitted chance of dying is too low.
This module counts days from one interview to the next planned one, a
**stretch**:

1. Seen again at any later interview: the whole stretch is at risk, without
   a death.
2. Dead in a known year: the possible days are the days of that year in the
   stretch, from the interview on. The death counts at their middle, and
   time at risk ends there. If no day of the year lies in the stretch, the
   person survived it.
3. Dead within a range of years: each day of the range from the interview on
   is equally likely. The share of them in years that reach into the stretch
   counts as a death, at the middle of the range's days inside it. The rest
   survived the stretch. The whole range has one middle, not one for each
   year. Take somebody seen on 1 October 2019, due on 1 October 2020 and dead
   in 2019 to 2021: 458/823 of a death, all of it in 2020, and 264.2 days at
   risk. A middle for each year would give as much of a death, with 92/823 in
   2019, and 269.3 days at risk.
4. Dead in an unknown year, or not seen again without a death on record: the
   stretch is left out and counted. It isn't survival.

Time is in days over 365.25 and is split at birthdays and at New Year, so
each piece has one age and one calendar year. A death belongs to the piece
that it ends.

What this needs beside the deaths:

- **Interview dates.** A year or a wave is refused, and half a year is no
  substitute: it's right for interviews at midyear only. A time with a time
  zone is refused too, because its day depends on the zone.
- **Birth dates,** as dates. An age on the interview day isn't enough: it
  doesn't say when the next birthday comes.
"""

from __future__ import annotations

import datetime
import math
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from numbers import Integral

import numpy as np
import pandas as pd

from populace_dynamics.engine.steps import AgeSexMortalityModel

__all__ = [
    "DAYS_PER_YEAR",
    "DEAD_YEAR_UNKNOWN",
    "NOT_SEEN_AGAIN",
    "ExposureTable",
    "SurveyExposureError",
    "chances",
    "exposure",
]

DAYS_PER_YEAR = 365.25
#: Why a stretch is left out.
DEAD_YEAR_UNKNOWN = "dead_year_unknown"
NOT_SEEN_AGAIN = "not_seen_again"

_INTERVIEW_COLUMNS = (
    "person_id",
    "sex",
    "birth_date",
    "date",
    "weight",
    "next_planned",
)
_DEATH_COLUMNS = ("person_id", "first_year", "last_year")
_CELL = ["age", "sex", "year"]


class SurveyExposureError(ValueError):
    """A refusal of this module; ``code`` names the reason."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code


@dataclass(frozen=True)
class ExposureTable:
    """Weighted deaths and person-years, and what was left out.

    Attributes:
        cells: ``deaths`` and ``person_years`` by ``age``, ``sex`` and
            ``year``.
        left_out: ``people``, ``weight`` and ``person_years`` by ``reason``,
            ``age``, ``sex`` and ``year``. A person counts once in a table:
            where the stretch that is left out begins or, if it began before
            ``years``, where it enters them. So ``people`` and ``weight`` of
            tables for different years can't be added. Somebody seen last on
            1 October 2019 and due on 1 October 2020 counts once in the
            table for 2019, once in the one for 2020, and once in the table
            for both years. ``person_years`` can be added.
        years_after_death: Weighted time between a counted death and the end
            of its stretch. With it, time at risk and time left out add up
            to the time between the planned rounds.
        years: The calendar years that the table covers.
        sexes: The sex of everybody with an interview, whether or not there
            is time at risk for it.
        dates_source: Where the interview dates come from.
    """

    cells: pd.DataFrame
    left_out: pd.DataFrame
    years_after_death: float
    years: tuple[int, ...]
    sexes: tuple[str, ...]
    dates_source: str


# ---------------------------------------------------------------------------
# Reading the input
# ---------------------------------------------------------------------------
def _columns(frame: pd.DataFrame, needed: Sequence[str], name: str) -> None:
    missing = [column for column in needed if column not in frame]
    if not missing:
        return
    dates = {"date", "next_planned"} & set(missing)
    raise SurveyExposureError(
        "INTERVIEW_DATES_MISSING" if dates else "COLUMN_MISSING",
        f"{name} have no {missing}",
    )


def _numbers(column: pd.Series) -> np.ndarray:
    """A float for each value, and NaN for one that is missing or no number.

    A category or a text counts by its number. A date isn't a number, nor is
    a missing date, a length of time, a complex number or a true/false
    value, though numpy or pandas would convert them.
    """
    no_number = (bool, np.bool_)
    no_number += (np.datetime64, np.timedelta64, np.complexfloating)
    found = []
    for value in column.tolist():
        try:
            number = float(value)
        except (TypeError, ValueError):
            number = math.nan
        found.append(math.nan if isinstance(value, no_number) else number)
    return np.array(found, dtype=np.float64)


def _dates(frame: pd.DataFrame, column: str, *, gaps: bool) -> np.ndarray:
    """A column of dates as whole days. Years and text aren't dates.

    A time without a time zone belongs to its day. One with a time zone has
    no day of its own: 31 December in one zone is 1 January in another.
    """
    code = (
        "BIRTH_DATE_MISSING"
        if column == "birth_date"
        else "INTERVIEW_DATES_MISSING"
    )
    values = frame[column]
    if not pd.api.types.is_datetime64_dtype(values.dtype):
        found = values[values.notna()].tolist()
        if not all(isinstance(value, datetime.date) for value in found):
            raise SurveyExposureError(
                code, f"{column} holds something that isn't a date"
            )
        if any(getattr(value, "tzinfo", None) is not None for value in found):
            raise SurveyExposureError(
                "TIME_ZONE",
                f"{column} holds a time with a time zone; give the date",
            )
    days = pd.to_datetime(values).to_numpy(dtype="datetime64[D]")
    if not gaps and np.isnat(days).any():
        raise SurveyExposureError(code, f"{column} has gaps")
    return days


def _people(frame: pd.DataFrame, name: str) -> np.ndarray:
    ids = frame["person_id"]
    if ids.isna().any() or not pd.api.types.is_integer_dtype(ids.dtype):
        raise SurveyExposureError(
            "VALUE_INVALID", f"person_id of the {name} isn't whole numbers"
        )
    return ids.to_numpy(dtype=np.int64)


def _read_interviews(interviews: pd.DataFrame) -> pd.DataFrame:
    _columns(interviews, _INTERVIEW_COLUMNS, "interviews")
    weight = _numbers(interviews["weight"])
    if not np.isfinite(weight).all() or (weight < 0).any():
        raise SurveyExposureError("VALUE_INVALID", "a weight isn't a number")
    if interviews["sex"].isna().any():
        raise SurveyExposureError("VALUE_INVALID", "a sex is missing")
    rows = pd.DataFrame(
        {
            "person_id": _people(interviews, "interviews"),
            "sex": interviews["sex"].astype(str).to_numpy(),
            "birth": _dates(interviews, "birth_date", gaps=False),
            "start": _dates(interviews, "date", gaps=False),
            "weight": weight,
            "end": _dates(interviews, "next_planned", gaps=True),
        }
    )
    if (rows["birth"] > rows["start"]).any():
        raise SurveyExposureError(
            "VALUE_INVALID", "an interview comes before the person's birth"
        )
    if "age" in interviews:
        age = _age_on(rows["birth"], rows["start"])
        if not np.array_equal(_numbers(interviews["age"]), age):
            raise SurveyExposureError(
                "AGE_MISMATCH",
                "an age isn't the age on the interview day by birth_date",
            )
    if (rows["end"] <= rows["start"]).any():
        raise SurveyExposureError(
            "STRETCH_BACKWARDS",
            "a next planned round isn't after its interview",
        )
    if rows.duplicated(["person_id", "start"]).any():
        raise SurveyExposureError(
            "PERSON_TWICE", "a person has two interviews on one day"
        )
    fixed = rows.groupby("person_id")[["birth", "sex"]].nunique()
    if (fixed > 1).any(axis=None):
        raise SurveyExposureError(
            "VALUE_INVALID", "a person has two birth dates or two sexes"
        )
    rows = rows.sort_values(["person_id", "start"], ignore_index=True)
    later = rows.groupby("person_id")["start"].shift(-1)
    rows["seen_again"] = later.notna()
    if (rows["seen_again"] & rows["end"].isna()).any():
        raise SurveyExposureError(
            "INTERVIEW_DATES_MISSING",
            "somebody was seen again, but no next round was planned",
        )
    if (rows["end"] > later).any():
        raise SurveyExposureError(
            "STRETCH_OVERLAPS",
            "somebody was seen again before the next planned round; "
            "next_planned has to be the day of that interview",
        )
    return rows


def _read_deaths(deaths: pd.DataFrame) -> pd.DataFrame:
    _columns(deaths, _DEATH_COLUMNS, "deaths")
    if deaths.empty:
        # Nobody is on record as dead. pandas gives empty columns no type.
        deaths = pd.DataFrame(columns=_DEATH_COLUMNS, dtype=np.float64)
        deaths = deaths.astype({"person_id": np.int64})
    rows = pd.DataFrame({"person_id": _people(deaths, "deaths")})
    if rows["person_id"].duplicated().any():
        raise SurveyExposureError(
            "PERSON_TWICE", "a person has two rows of deaths"
        )
    # What is missing is asked first: a missing date converts to a number.
    first, last = (
        deaths[column].isna().to_numpy()
        for column in ("first_year", "last_year")
    )
    if (first != last).any():
        raise SurveyExposureError(
            "VALUE_INVALID", "a range of years has only one end"
        )
    for column in ("first_year", "last_year"):
        values = _numbers(deaths[column])
        whole = np.isfinite(values) & (values == np.floor(values))
        if not (whole | first).all():
            raise SurveyExposureError(
                "VALUE_INVALID", f"{column} has something that isn't a year"
            )
        rows[column] = values
    if (rows["first_year"] > rows["last_year"]).any():
        raise SurveyExposureError(
            "VALUE_INVALID", "a range of years runs backwards"
        )
    return rows


# ---------------------------------------------------------------------------
# Splitting time
# ---------------------------------------------------------------------------
def _year_of(days: np.ndarray) -> np.ndarray:
    whole = np.floor(days).astype(np.int64).astype("datetime64[D]")
    return whole.astype("datetime64[Y]").astype(np.int64) + 1970


def _new_year(year: np.ndarray) -> np.ndarray:
    """1 January of each year, in days since 1970."""
    january = (np.asarray(year, dtype=np.int64) - 1970).astype("datetime64[Y]")
    return january.astype("datetime64[D]").astype(np.int64).astype(float)


def _birthday(birth: np.ndarray, year: np.ndarray) -> np.ndarray:
    """The birthday in ``year``; 29 February falls on 1 March."""
    month = birth.astype("datetime64[M]")
    day = (birth - month.astype("datetime64[D]")).astype(np.int64)
    of_year = month.astype(np.int64) % 12
    start = ((year - 1970) * 12 + of_year).astype("datetime64[M]")
    return start.astype("datetime64[D]").astype(np.int64) + day.astype(float)


def _age_on(birth: pd.Series, day: pd.Series) -> np.ndarray:
    birth = birth.to_numpy(dtype="datetime64[D]")
    days = day.to_numpy(dtype="datetime64[D]").astype(np.int64).astype(float)
    year = _year_of(days)
    born = _year_of(birth.astype(np.int64).astype(float))
    return year - born - (days < _birthday(birth, year))


def _pieces(spans: pd.DataFrame) -> pd.DataFrame:
    """Cut spans of days at birthdays and New Year.

    ``spans`` has ``birth``, ``begin`` and ``stop`` in days, and any other
    columns, which are carried along. Adds ``age``, ``year``, ``time`` in
    years, and whether a piece is the ``first`` or ``last`` of its span.
    """
    left = spans[spans["stop"] > spans["begin"]].copy()
    left["first"] = True
    done = []
    while len(left):
        birth = left["birth"].to_numpy(dtype="datetime64[D]")
        begin = left["begin"].to_numpy(dtype=np.float64)
        year = _year_of(begin)
        birthday = _birthday(birth, year)
        reached = begin >= birthday
        birthday[reached] = _birthday(birth, year + 1)[reached]
        cut = np.minimum(
            np.minimum(_new_year(year + 1), birthday), left["stop"].to_numpy()
        )
        born = _year_of(birth.astype(np.int64).astype(float))
        done.append(
            left.assign(
                age=year - born - 1 + reached,
                year=year,
                time=(cut - begin) / DAYS_PER_YEAR,
                last=cut == left["stop"].to_numpy(),
            )
        )
        left = left.assign(begin=cut, first=False)
        left = left[left["begin"] < left["stop"]]
    if not done:
        return left.assign(age=0, year=0, time=0.0, last=False)
    return pd.concat(done, ignore_index=True)


def _sum(rows: pd.DataFrame, by: list[str], of: list[str]) -> pd.DataFrame:
    """Exact sums, so the order of the rows doesn't matter."""
    if rows.empty:
        return rows[by + of].reset_index(drop=True)
    return rows.groupby(by)[of].agg(math.fsum).reset_index()


# ---------------------------------------------------------------------------
# The count
# ---------------------------------------------------------------------------
def exposure(
    interviews: pd.DataFrame,
    deaths: pd.DataFrame,
    *,
    years: Iterable[int],
    dates_source: str,
) -> ExposureTable:
    """Deaths and time at risk by age, sex and calendar year.

    ``interviews`` has one row for each interview: ``person_id``, ``sex``,
    ``birth_date``, ``date``, ``weight`` and ``next_planned``, the day of the
    next round for that person (missing after the last round). For somebody
    who was seen at the next round it's the day of that interview. An
    ``age`` column is checked against ``birth_date`` and can't replace it.

    ``deaths`` has one row for each person who died: ``person_id``,
    ``first_year`` and ``last_year``. They are equal for an exact year, and
    both are missing for "dead, year unknown". One of them alone is refused.
    The table can be empty.

    ``years`` are the calendar years that the table covers. ``dates_source``
    says where the interview dates come from.
    """
    if not isinstance(dates_source, str) or not dates_source.strip():
        raise SurveyExposureError(
            "DATES_SOURCE_MISSING", "say where the interview dates come from"
        )
    years = list(years)
    if not years or not all(
        isinstance(year, Integral) and not isinstance(year, bool)
        for year in years
    ):
        raise SurveyExposureError(
            "YEARS_INVALID", "years has to hold calendar years"
        )
    covered = sorted(set(years))
    rows = _read_interviews(interviews)
    sexes = tuple(sorted(set(rows["sex"])))
    dead = _read_deaths(deaths)
    rows = rows.merge(dead.assign(dead=True), on="person_id", how="left")
    rows["dead"] = rows["dead"].notna()
    if (rows["last_year"] < rows["start"].dt.year).any():
        raise SurveyExposureError(
            "DEATH_BEFORE_INTERVIEW",
            "somebody died in an earlier year than an interview",
        )
    rows = rows[rows["end"].notna()].copy()
    for column in ("start", "end"):
        rows[column] = (
            rows[column]
            .to_numpy(dtype="datetime64[D]")
            .astype(np.int64)
            .astype(np.float64)
        )
    rows["reason"] = ""
    gone = ~rows["seen_again"]
    rows.loc[gone & ~rows["dead"], "reason"] = NOT_SEEN_AGAIN
    unknown = gone & rows["dead"] & rows["first_year"].isna()
    rows.loc[unknown, "reason"] = DEAD_YEAR_UNKNOWN

    # The days on which the person can have died, from the interview on.
    rows["share"] = 0.0
    rows["death"] = rows["end"]
    dated = rows[gone & rows["first_year"].notna()]
    start, end = dated["start"].to_numpy(), dated["end"].to_numpy()
    first = np.maximum(start, _new_year(dated["first_year"].to_numpy()))
    after = _new_year(dated["last_year"].to_numpy() + 1)
    reaching = _new_year(_year_of(end - 1) + 1)
    share = np.maximum(np.minimum(after, reaching) - first, 0.0)
    rows.loc[dated.index, "share"] = share / (after - first)
    rows.loc[dated.index, "death"] = np.where(
        share > 0, (first + np.minimum(after, end)) / 2, end
    )

    def spans(chosen: pd.Series, begin, stop, weight) -> pd.DataFrame:
        found = rows[chosen]
        return found.assign(
            begin=found[begin], stop=found[stop], piece_weight=weight[chosen]
        )

    counted = rows["reason"] == ""
    dies = counted & (rows["share"] > 0)
    dying = rows["weight"] * rows["share"]
    living = rows["weight"] - dying
    at_risk = _pieces(
        pd.concat(
            [
                spans(counted, "start", "end", living).assign(dies=False),
                spans(dies, "start", "death", dying).assign(dies=True),
            ]
        )
    )
    after_death = _pieces(spans(dies, "death", "end", dying))
    out = _pieces(spans(~counted, "start", "end", rows["weight"]))
    # Somebody who surely died leaves no surviving part: no empty cells.
    at_risk = at_risk[at_risk["piece_weight"] > 0]

    def inside(pieces: pd.DataFrame) -> pd.DataFrame:
        pieces = pieces[pieces["year"].isin(covered)].copy()
        pieces["person_years"] = pieces["piece_weight"] * pieces["time"]
        return pieces

    at_risk, after_death, out = map(inside, (at_risk, after_death, out))
    at_risk["deaths"] = np.where(
        at_risk["dies"] & at_risk["last"], at_risk["piece_weight"], 0.0
    )
    # A stretch that began before the covered years counts where it enters.
    out = out.sort_values(["person_id", "start", "begin"])
    entering = ~out.duplicated(["person_id", "start"])
    out["people"] = entering.astype(np.int64)
    out["weight"] = np.where(entering, out["weight"], 0.0)
    left_out = _sum(
        out, ["reason", *_CELL], ["people", "weight", "person_years"]
    )
    return ExposureTable(
        cells=_sum(at_risk, _CELL, ["deaths", "person_years"]),
        left_out=left_out.astype({"people": np.int64}),
        years_after_death=math.fsum(after_death["person_years"]),
        years=tuple(int(year) for year in covered),
        sexes=sexes,
        dates_source=dates_source,
    )


def chances(
    table: ExposureTable, bands: Sequence[tuple[int, int]]
) -> dict[tuple[str, str], float]:
    """The yearly chance of dying by age band and sex.

    ``1 - exp(-deaths / person_years)``, as ``engine.refit`` turns a rate
    into a chance. Bands are inclusive, and a last band up to 120 or more
    holds everybody above it too, as its label says ("85+"). The keys are
    those of ``AgeSexMortalityModel.probability``.

    Each sex in ``table.sexes`` needs time at risk in every band. A sex
    without it is refused by name, also when all its people were left out.
    So is a cell without a whole age, a known sex, deaths or time, which no
    band would count.
    """
    bands = tuple(bands)
    if not bands:
        raise SurveyExposureError("BANDS_INVALID", "there is no band")
    previous = -1
    for lower, upper in bands:
        if lower <= previous or upper < lower:
            raise SurveyExposureError(
                "BANDS_INVALID", "bands have to rise without overlapping"
            )
        previous = upper
    cells = table.cells
    age, deaths, years = (
        _numbers(cells[column]) for column in ("age", "deaths", "person_years")
    )
    known = (age >= 0) & (age == np.floor(age)) & np.isfinite(age)
    known = known & np.isfinite(deaths) & np.isfinite(years)
    if not (known & cells["sex"].isin(table.sexes).to_numpy()).all():
        raise SurveyExposureError(
            "VALUE_INVALID",
            "a cell has no whole age, known sex, deaths or person-years",
        )
    result = {}
    for sex in table.sexes or ("",):
        for lower, upper in bands:
            label = AgeSexMortalityModel.band_label(lower, upper)
            # ``previous`` is the last band's upper end by now.
            top = math.inf if upper == previous and upper >= 120 else upper
            band = (cells["sex"] == sex).to_numpy()
            band = band & (age >= lower) & (age <= top)
            time = math.fsum(years[band])
            if time <= 0:
                raise SurveyExposureError(
                    "BAND_WITHOUT_TIME", f"no time at risk in {label} {sex}"
                )
            result[(label, sex)] = -math.expm1(-math.fsum(deaths[band]) / time)
    return result
