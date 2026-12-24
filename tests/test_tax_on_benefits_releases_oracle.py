"""Both releases, live, against the committed record and the statute.

Needs an interpreter for each release: ``POPULACE_DYNAMICS_PE_US_PYTHON``
for 2.61.0 and ``POPULACE_DYNAMICS_PE_US_CURRENT_PYTHON`` for the release
in ``docs/design/tax_on_benefits_current_release.json``. All units are
invented. ``section86.py`` codes 26 U.S.C. 86 without the engine.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pytest

from populace_dynamics.bridge import policyengine_us as bridge
from populace_dynamics.bridge import policyengine_us_named as named_bridge
from populace_dynamics.section86 import section86_inclusions
from tests.test_section86_oracle import (
    _assert_float32_close,
    _boundary_units,
    _situation,
)

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import compare_tax_on_benefits_releases as c  # noqa: E402

PYTHONS = {
    "old": os.environ.get("POPULACE_DYNAMICS_PE_US_PYTHON"),
    "new": os.environ.get("POPULACE_DYNAMICS_PE_US_CURRENT_PYTHON"),
}
pytestmark = pytest.mark.skipif(
    not all(PYTHONS.values()), reason="needs an interpreter for each release"
)


def _release(side):
    if side == "old":
        return c.PINNED
    return c.read_release(c.CURRENT_RELEASE_PATH)


@pytest.mark.parametrize("side", ["old", "new"])
def test_first_unit_of_the_record_comes_back(side):
    release, python = _release(side), PYTHONS[side]
    core = bridge.inspect_installation(python).core_version
    assert core == release.core_version
    record = json.loads(c.RECORD_PATH.read_text())
    first = c.worked_units()[0]
    expected = c.read_outcomes(record["outcomes"][side])[first.name]
    assert c.run_unit(first, release, python) == expected


@pytest.mark.parametrize("year", [2024, 2026])
@pytest.mark.parametrize("side", ["old", "new"])
def test_taxable_benefits_at_the_thresholds(side, year):
    release = _release(side)
    units = _boundary_units()
    cases = [
        bridge.RunCase(
            f"unit_{index}",
            _situation(unit, f"unit_{index}", year),
            expected_state="TX",
        )
        for index, unit in enumerate(units)
    ]
    result = named_bridge.run_policyengine_us_variables(
        cases,
        year=year,
        variables=(
            "tax_unit_taxable_social_security_pre_1993",
            "tax_unit_taxable_social_security",
        ),
        python=PYTHONS[side],
        required_version=release.version,
        expected_package_record_digest=release.package_record_digest,
    )
    assert len(units) == 24
    for case, unit in zip(cases, units, strict=True):
        # The unit's own benefits and income, not the engine's.
        statute = section86_inclusions(
            unit.benefits,
            unit.modified_agi,
            unit.status,
            lived_apart_all_year=True,
        )
        values = result.runs[case.case_id].values
        for variable, amount in (
            ("tax_unit_taxable_social_security_pre_1993", statute.pre_1993),
            ("tax_unit_taxable_social_security", statute.current),
        ):
            (actual,) = values[variable]
            _assert_float32_close(actual, amount, f"{year}/{unit!r}")
