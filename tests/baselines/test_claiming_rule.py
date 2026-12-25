"""Which claiming step the invented Track A projection uses."""

from __future__ import annotations

import copy
import dataclasses

import pytest

from populace_dynamics.baselines import (
    build_track_a_inputs,
    get_baseline,
    invented_track_a_cohorts,
    project_track_a,
    track_a_config_for,
)
from populace_dynamics.claim_months import EVEN_11, EVEN_12, quiet_months
from populace_dynamics.claim_table_tests import load_2026_table
from populace_dynamics.claiming_by_month import (
    ClaimingPlanError,
    MonthlyClaims,
)
from populace_dynamics.cola_track_a.config import TrackAConfig

from .test_invented_smoke import invented_base_params

EVEN = dict.fromkeys((62, 63, 64, 65, 67, 68, 69), EVEN_12) | {66: EVEN_11}


def _inputs(name):
    baseline = get_baseline(name)
    config = track_a_config_for(
        TrackAConfig(reference_year=2023, draw_indices=(0,), rows=("R0",)),
        baseline,
    )
    inputs = build_track_a_inputs(
        config,
        baseline,
        data_provenance="invented",
        base_params=invented_base_params(),
    )
    return inputs, config


@pytest.fixture(scope="module")
def tr2026():
    return _inputs("tr2026_intermediate")


@pytest.fixture(scope="module")
def tr2008():
    return _inputs("tr2008_intermediate")


@pytest.fixture(scope="module")
def monthly():
    table = load_2026_table()
    rows = {
        (sex, year): quiet_months(
            table.row(sex, year)["raw"],
            EVEN,
            first_age=744,
            source=f"6.B5.1, {sex}, {year}",
        )
        for sex in ("male", "female")
        for year in range(2009, 2021)
    }
    return MonthlyClaims(rows, last_row=2020, seed=1)


def refusal(code):
    return pytest.raises(ClaimingPlanError, match=f"^{code}: ")


def test_a_2026_baseline_has_no_default_rule(tr2026):
    with refusal("CLAIMING_RULE_UNSTATED"):
        project_track_a(*tr2026)


def test_the_legacy_baseline_takes_only_the_old_step(tr2008, monthly):
    with refusal("CLAIMING_RULE_NOT_LEGACY"):
        project_track_a(*tr2008, claiming="by_month", monthly_claims=monthly)
    silent = project_track_a(*tr2008)
    named = project_track_a(*tr2008, claiming="old_whole_ages")
    for wave, result in silent.items():
        assert result.panel.equals(named[wave].panel)


def test_a_rule_is_known_and_complete(tr2026, monthly):
    with refusal("CLAIMING_RULE_UNKNOWN"):
        project_track_a(*tr2026, claiming="monthly")
    with refusal("MONTHLY_CLAIMS_MISPLACED"):
        project_track_a(*tr2026, claiming="by_month")
    with refusal("MONTHLY_CLAIMS_MISPLACED"):
        project_track_a(
            *tr2026, claiming="old_whole_ages", monthly_claims=monthly
        )


def test_the_record_names_the_rule(tr2026, monthly):
    inputs, config = tr2026
    before = copy.deepcopy(dict(inputs.provenance))
    record = {}
    project_track_a(
        inputs, config, claiming="old_whole_ages", run_record=record
    )
    named = record["inputs_provenance"]["baseline"]
    assert named["claiming_rule"] == "old_whole_ages"
    assert "claiming_last_row" not in named
    project_track_a(
        inputs,
        config,
        claiming="by_month",
        monthly_claims=monthly,
        run_record=record,
    )
    named = record["inputs_provenance"]["baseline"]
    assert named["claiming_rule"] == "by_month"
    assert named["claiming_last_row"] == 2020
    assert set(named["claiming_birth_dates"].values()) == {"BIRTH_DATE_DRAWN"}
    # The runner reads the inputs' own record, and always uses the old step.
    assert dict(inputs.provenance) == before


def _law(inputs, brackets):
    return dataclasses.replace(
        inputs,
        params=dataclasses.replace(
            inputs.params, fra_months_by_birth_year=brackets
        ),
    )


def test_by_month_stops_at_a_missing_row_or_age(tr2026, monthly):
    inputs, config = tr2026
    late = {k: v for k, v in monthly.months.items() if k[1] > 2012}
    with refusal("ROW_MISSING"):
        project_track_a(
            inputs,
            config,
            claiming="by_month",
            monthly_claims=dataclasses.replace(monthly, months=late),
        )
    with refusal("FRA_MISSING"):
        project_track_a(
            _law(inputs, [(1900, 790), (1960, 804)]),
            config,
            claiming="by_month",
            monthly_claims=monthly,
        )


def test_by_month_puts_the_new_step_into_the_projection(tr2026, monthly):
    """The invented law has an FRA of 66 for all births before 1955."""
    inputs, config = tr2026
    logs = {}
    results = project_track_a(
        inputs,
        config,
        claiming="by_month",
        monthly_claims=monthly,
        claim_log=logs,
    )
    for wave, result in results.items():
        last = result.slices[-1]
        drawn = last[last["claim_age_months"].notna()]
        assert len(drawn) > 0 and drawn["claim_age_months"].min() >= 744
        assert set(logs[wave]) == {
            int(x["year"].iloc[0]) for x in result.slices[1:]
        }


def test_a_birth_month_without_a_day_is_not_drawn_over(tr2026, monthly):
    inputs, config = tr2026
    cohorts = {
        wave: dataclasses.replace(
            cohort, initial_slice=cohort.initial_slice.assign(birth_month=6)
        )
        for wave, cohort in invented_track_a_cohorts(
            config, get_baseline("tr2026_intermediate")
        ).items()
    }
    with refusal("BIRTH_DATE_MISSING"):
        project_track_a(
            inputs,
            config,
            cohorts=cohorts,
            claiming="by_month",
            monthly_claims=monthly,
        )
