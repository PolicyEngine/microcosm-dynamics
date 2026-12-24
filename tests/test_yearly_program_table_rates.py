"""Compare the disability share with SSA's published trust-fund rates."""

from __future__ import annotations

import json
from fractions import Fraction
from pathlib import Path

import pytest

from populace_dynamics.yearly_program_table import (
    YearsError,
    disability_share,
)

RATES = (
    Path(__file__).resolve().parents[1]
    / "data"
    / "external"
    / "ssa_oasdi_tax_rates_2026.json"
)


def _percent(value):
    return Fraction(str(value)) / 100


@pytest.mark.parametrize("year", range(2013, 2031))
def test_share_equals_the_published_rates(year):
    rows = [
        row
        for row in json.loads(RATES.read_text())["rows"]
        if row["first_year"] <= year
        and (row["last_year"] is None or year <= row["last_year"])
    ]
    assert len(rows) == 1
    each = _percent(rows[0]["employee_employer_each"]["di"])
    assert disability_share(year) == 2 * each
    assert disability_share(year) == _percent(rows[0]["self_employed"]["di"])


def test_years_before_2013_are_refused():
    for year in (2012, True, 2020.0):
        with pytest.raises(YearsError):
            disability_share(year)
