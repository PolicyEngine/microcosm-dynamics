"""The two programs, and their tables in one shape."""

import json
from pathlib import Path

import numpy as np

from populace_dynamics.mortality_ses import (
    earnings_check as E,
    earnings_check_cases as C,
    earnings_groups as G,
    earnings_model as M,
    earnings_ratios as R,
)
from third import DEFAULTS, OTHER, RUNS, SEXES, Reading, Refused

YEARS = range(2010, 2101)
STOPS = (ValueError, KeyError, IndexError, ZeroDivisionError, StopIteration)
DATA = Path("data/external/tr2026")


class Kept(Reading):
    """My reading, working each step out once."""

    def __init__(self, text, **choices):
        super().__init__(text, **choices)
        self._p, self._s = {}, {}

    def prints(self, sex, run):
        run = run if run == "before_pandemic" else "main"
        if (sex, run) not in self._p:
            self._p[sex, run] = super().prints(sex, run)
        return self._p[sex, run]

    def sizes(self, prints):
        if id(prints) not in self._s:
            self._s[id(prints)] = super().sizes(prints)
        return self._s[id(prints)]


def first_copy(text):
    return R.parse_printed_copy(text, source="invented for a comparison")


def first_tables(text):
    return dict(R.engine_tables(first_copy(text)).coefficients)


def spread(table, groups):
    """An engine table as year, sex, age and group; a listed year holds."""
    listed = sorted(table["year"].unique())
    e = table[
        (table["dimension"] == "lifetime_earnings")
        & (table["category"] != "none")
    ]
    rest = table.drop(e.index)
    assert (rest["log_relative_risk"] == 0).all(), "a number in none"
    at = {year: np.full((2, 121, groups), np.nan) for year in listed}
    for year, category, sex, low, high, number in zip(
        e["year"],
        e["category"],
        e["sex"],
        e["age_lower"],
        e["age_upper"],
        e["log_relative_risk"],
        strict=True,
    ):
        cell = at[year][SEXES.index(sex), low : high + 1, int(category) - 1]
        assert len(cell) and np.isnan(cell).all(), "a cell stands twice"
        cell[:] = number
    out = np.stack([at[max(v for v in listed if v <= y)] for y in YEARS])
    assert not np.isnan(out).any(), "a cell is missing"
    return out


def spread_sizes(table, groups):
    listed = sorted(table["year"].unique())
    at = {year: np.full((2, 121, groups), np.nan) for year in listed}
    for row in table.itertuples(index=False):
        at[row.year][
            SEXES.index(row.sex),
            row.age_lower : row.age_upper + 1,
            int(row.group) - 1,
        ] = row.size
    return np.stack([at[max(v for v in listed if v <= y)] for y in YEARS])


def mine_as_array(reading, run, years):
    """My numbers for some years: year, sex, age, group; None if left out."""
    got = reading.run(run, years)
    if got is None:
        return None
    out = np.zeros((len(years), 2, 121, reading.G))
    for y, year in enumerate(years):
        for s, sex in enumerate(SEXES):
            for age, row in got[year, sex].items():
                out[y, s, age] = row
    return out


def trustees():
    """The Trustees' chances straight from the file; 120 as at 119."""
    file = json.loads((DATA / "tr2026_death_probabilities.json").read_text())
    out = np.empty((len(YEARS), 2, 121))
    for y, year in enumerate(YEARS):
        for s, sex in enumerate(SEXES):
            q = file["sexes"][sex]["q"][str(year)]
            assert len(q) == 120
            out[y, s, :120], out[y, s, 120] = q, q[119]
    return out


def verdict(v):
    cell = {k: getattr(x, "item", lambda x=x: x)() for k, x in v.cell.items()}
    return (
        f"{'pass' if v.passed else 'FAIL'} {v.run} | {v.rule} | size "
        f"{v.size:.3g} | {v.failures} | {cell or ''} {v.note}"
    )


def attempt(work):
    try:
        return work(), ""
    except (*STOPS, Refused, AssertionError) as error:
        return None, f"{type(error).__name__}: {error}"


__all__ = [
    "C", "DEFAULTS", "E", "G", "Kept", "M", "OTHER", "R", "RUNS", "Refused",
    "SEXES", "YEARS", "attempt", "first_copy", "first_tables",
    "mine_as_array", "np", "spread", "spread_sizes", "trustees", "verdict",
]
