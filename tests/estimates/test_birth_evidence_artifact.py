"""Byte, arithmetic, and cheap replay pins for the birth-evidence artifact.

The replay tests exercise only a tiny synthetic production boundary.  They do
not load the diagnostic cache or recompute the projection.
"""

from __future__ import annotations

import ast
import hashlib
import json
from collections import Counter
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pandas as pd
import pytest

from populace_dynamics.engine.loop import ProjectionResult
from populace_dynamics.estimates import career, preparation
from populace_dynamics.estimates.publication import (
    COMMON_SUPPORT_AGREEMENT,
    GAP_BLOCK,
)
from populace_dynamics.estimates.runner import (
    DRAW_ROOT_SEEDS,
    FirstReportProjectionDraw,
)
from scripts import first_estimates_birth_evidence as reducer
from tests.estimates.test_first_estimates_fixture import (
    _fixture as _pipeline_fixture,
)
from tests.estimates.test_first_estimates_fixture import (
    _observed as _pipeline_observed,
)
from tests.estimates.test_first_estimates_fixture import (
    _parameters as _pipeline_parameters,
)
from tests.estimates.test_first_estimates_fixture import (
    _schedule as _pipeline_schedule,
)
from tests.estimates.test_first_estimates_fixture import (
    _trajectory as _pipeline_trajectory,
)
from tests.estimates.test_preparation import _full_actual_parameters

ROOT = Path(__file__).resolve().parents[2]
ARTIFACT_PATH = ROOT / "runs" / "first_estimates_birth_evidence_draw0.json"
ARTIFACT_SHA256 = (
    "92c6319bdeb2b02681a7c6ab700fc8df47b43de703054450040dba053ac309a5"
)
CACHE_SHA256 = (
    "3ba147f7666ad77d8f7735969e4329fa7180cef091ad4ee326f35b2834a72068"
)


def _artifact() -> dict[str, Any]:
    return json.loads(ARTIFACT_PATH.read_text(encoding="utf-8"))


def test_reducer_input_identity_matches_reviewed_branch():
    reducer._assert_input_identity()


def test_post_review_sources_are_outside_historical_reducer_identity():
    assert reducer.POST_REVIEW_SOURCE_EXCLUSIONS == (
        Path("src/populace_dynamics/artifacts.py"),
        Path("src/populace_dynamics/section86.py"),
        Path("src/populace_dynamics/tax_on_benefits.py"),
        Path("src/populace_dynamics/data/asec_firm_size.py"),
        Path("src/populace_dynamics/data/sipp_jobs.py"),
        Path("src/populace_dynamics/firms/banding.py"),
        Path("src/populace_dynamics/firms/targets.py"),
        Path("src/populace_dynamics/data/psid_codebook_extraction.py"),
        Path("src/populace_dynamics/data/psid_covered_earnings_registry.py"),
        Path("src/populace_dynamics/data/psid_job_context.py"),
        Path("src/populace_dynamics/data/psid_job_context_registry.py"),
        Path("src/populace_dynamics/data/psid_missing_reason_authority.py"),
        Path("src/populace_dynamics/data/psid_questionnaire_inventory.py"),
        Path("src/populace_dynamics/data/psid_unit_authority.py"),
        Path("src/populace_dynamics/data/psid_unit_predicate_authority.py"),
        Path("src/populace_dynamics/data/psid_unit_title_authority.py"),
        Path(
            "src/populace_dynamics/data/historical_coverage_rule_validation.py"
        ),
        Path("src/populace_dynamics/estimates/anchor_context_coordinator.py"),
        Path("src/populace_dynamics/estimates/anchor_context_publication.py"),
        Path("src/populace_dynamics/estimates/anchor_context_registry.py"),
        Path("src/populace_dynamics/estimates/anchor_context_rehearsal.py"),
        Path("src/populace_dynamics/estimates/anchor_context_report.py"),
        Path("src/populace_dynamics/graph/__init__.py"),
        Path("src/populace_dynamics/graph/__main__.py"),
        Path("src/populace_dynamics/graph/_compat.py"),
        Path("src/populace_dynamics/graph/model.py"),
        Path("src/populace_dynamics/graph/runtime.py"),
        Path("src/populace_dynamics/graph/synthetic.py"),
        Path("src/populace_dynamics/graph/trajectory.py"),
        Path("src/populace_dynamics/graph/trajectory_accounting.py"),
        Path("src/populace_dynamics/engine/accounting.py"),
        Path("src/populace_dynamics/engine/claiming.py"),
        Path("src/populace_dynamics/engine/entrant_schedule.py"),
        Path("src/populace_dynamics/engine/entrant_domains.py"),
        Path("src/populace_dynamics/open_population/__init__.py"),
        Path("src/populace_dynamics/open_population/newborn.py"),
        Path("src/populace_dynamics/open_population/errors.py"),
        Path("src/populace_dynamics/open_population/live_fertility.py"),
        Path("src/populace_dynamics/open_population/events.py"),
        Path("src/populace_dynamics/open_population/exits.py"),
        Path("src/populace_dynamics/open_population/exit_law.py"),
        Path("src/populace_dynamics/open_population/births.py"),
        Path("src/populace_dynamics/open_population/acs_reader.py"),
        Path("src/populace_dynamics/open_population/acs_bridge.py"),
        Path("src/populace_dynamics/open_population/schedule.py"),
        Path("src/populace_dynamics/open_population/inflow_controls.py"),
        Path("src/populace_dynamics/open_population/harness.py"),
        Path("src/populace_dynamics/open_population/alignment.py"),
        Path("src/populace_dynamics/open_population/gates.py"),
        Path("src/populace_dynamics/open_population/streams.py"),
        Path("src/populace_dynamics/open_population/relational.py"),
        Path("src/populace_dynamics/open_population/conventions.py"),
        Path("src/populace_dynamics/engine/accounting_history.py"),
        Path("src/populace_dynamics/person_identity.py"),
        Path("src/populace_dynamics/forward_earnings_history.py"),
        Path("src/populace_dynamics/covered_wage_history.py"),
        Path("src/populace_dynamics/mortality_observer.py"),
        Path("src/populace_dynamics/closed_cohort_history.py"),
        Path("src/populace_dynamics/assembled_history_observer.py"),
        Path("src/populace_dynamics/compact_cohort_history.py"),
        Path("src/populace_dynamics/axiom_benefit_bridge.py"),
        Path("src/populace_dynamics/data/tr2008.py"),
        Path("src/populace_dynamics/data/social_security_income.py"),
        Path("src/populace_dynamics/cohorts/__init__.py"),
        Path("src/populace_dynamics/cohorts/psid2010.py"),
        Path("src/populace_dynamics/engine/di_entitlement.py"),
        Path("src/populace_dynamics/engine/di_entitlement_rates.py"),
        Path("src/populace_dynamics/scenario_benefits.py"),
        Path("src/populace_dynamics/covered_payroll.py"),
        Path("src/populace_dynamics/estimates/cola_age_profile.py"),
        Path("src/populace_dynamics/cola_track_a/__init__.py"),
        Path("src/populace_dynamics/cola_track_a/adapters.py"),
        Path("src/populace_dynamics/cola_track_a/benefits.py"),
        Path("src/populace_dynamics/cola_track_a/config.py"),
        Path("src/populace_dynamics/cola_track_a/invented.py"),
        Path("src/populace_dynamics/cola_track_a/mortality.py"),
        Path("src/populace_dynamics/cola_track_a/opening.py"),
        Path("src/populace_dynamics/cola_track_a/runner.py"),
        Path("src/populace_dynamics/cola_track_a/statutory.py"),
        Path("src/populace_dynamics/fra68_track/__init__.py"),
        Path("src/populace_dynamics/fra68_track/benefits.py"),
        Path("src/populace_dynamics/fra68_track/config.py"),
        Path("src/populace_dynamics/fra68_track/reform.py"),
        Path("src/populace_dynamics/fra68_track/runner.py"),
        Path("src/populace_dynamics/data/family_income.py"),
        Path("src/populace_dynamics/data/employer_dc.py"),
        Path("src/populace_dynamics/cohorts/age67.py"),
        Path("src/populace_dynamics/estimates/adjusted_poverty.py"),
        Path("src/populace_dynamics/estimates/uniform_cut_tabulation.py"),
        Path("src/populace_dynamics/uniform_cut_track_u/__init__.py"),
        Path("src/populace_dynamics/uniform_cut_track_u/diagnostics.py"),
        Path("src/populace_dynamics/uniform_cut_track_u/invented.py"),
        Path("src/populace_dynamics/uniform_cut_track_u/rows.py"),
        Path("src/populace_dynamics/uniform_cut_track_u/runner.py"),
        Path("src/populace_dynamics/ss/statutory_aime.py"),
        Path("src/populace_dynamics/ss/statutory_delayed_credit.py"),
        Path("src/populace_dynamics/starting_stock/__init__.py"),
        Path("src/populace_dynamics/starting_stock/_numbers.py"),
        Path("src/populace_dynamics/starting_stock/assembly.py"),
        Path("src/populace_dynamics/starting_stock/claim_age.py"),
        Path("src/populace_dynamics/starting_stock/limits.py"),
        Path("src/populace_dynamics/starting_stock/pia.py"),
        Path("src/populace_dynamics/trust_fund_accounts.py"),
        Path("src/populace_dynamics/trust_fund_summary.py"),
        Path("src/populace_dynamics/min_benefit_track_m/__init__.py"),
        Path("src/populace_dynamics/min_benefit_track_m/coverage.py"),
        Path("src/populace_dynamics/min_benefit_track_m/policy.py"),
        Path("src/populace_dynamics/min_benefit_track_m/rules.py"),
        Path("src/populace_dynamics/min_benefit_track_m/specification.py"),
        Path("src/populace_dynamics/min_benefit_track_m/structure.py"),
        Path("src/populace_dynamics/min_benefit_track_m/thresholds.py"),
        Path("src/populace_dynamics/min_benefit_track_m/evaluation.py"),
        Path("src/populace_dynamics/min_benefit_track_m/invented.py"),
        Path("src/populace_dynamics/min_benefit_track_m/pipeline.py"),
        Path("src/populace_dynamics/min_benefit_track_m/tabulation.py"),
        Path("src/populace_dynamics/data/social_security_receipt.py"),
        Path("src/populace_dynamics/data/prior_year_labor_income.py"),
        Path("src/populace_dynamics/min_benefit_track_m/cohort.py"),
        Path("src/populace_dynamics/min_benefit_track_m/careers.py"),
        Path("src/populace_dynamics/min_benefit_track_m/invented_psid.py"),
        Path("src/populace_dynamics/track_b/README.md"),
        Path("src/populace_dynamics/track_b/__init__.py"),
        Path("src/populace_dynamics/track_b/parameters/__init__.py"),
        Path("src/populace_dynamics/track_b/parameters/ret_v1.yaml"),
        Path("src/populace_dynamics/track_b/ret_params.py"),
        Path("src/populace_dynamics/track_b/equality.py"),
        Path("src/populace_dynamics/track_b/replay.py"),
        Path("src/populace_dynamics/track_b/runner.py"),
        Path("src/populace_dynamics/track_a_v2/__init__.py"),
        Path("src/populace_dynamics/track_a_v2/benefits.py"),
        Path("src/populace_dynamics/track_a_v2/estimands.py"),
        Path("src/populace_dynamics/track_a_v2/filing.py"),
        Path("src/populace_dynamics/track_a_v2/histories.py"),
        Path("src/populace_dynamics/track_a_v2/invented.py"),
        Path("src/populace_dynamics/track_a_v2/manifest.py"),
        Path("src/populace_dynamics/track_a_v2/matrix.py"),
        Path("src/populace_dynamics/track_a_v2/membership.py"),
        Path("src/populace_dynamics/track_a_v2/protocol.py"),
        Path("src/populace_dynamics/track_a_v2/runner.py"),
        Path("src/populace_dynamics/track_a_v2/structural.py"),
        Path("src/populace_dynamics/track_a_v2/structural_inputs.py"),
        Path("src/populace_dynamics/track_b/reconstructed.py"),
        Path("src/populace_dynamics/track_b/gross_benefits.py"),
        Path("src/populace_dynamics/track_b/_provenance.py"),
        Path("src/populace_dynamics/track_b/insured_status.py"),
        Path("src/populace_dynamics/track_b/_insured_status_qc.py"),
        Path("src/populace_dynamics/track_b/ret_grace.py"),
        Path("src/populace_dynamics/track_b/ret_ledger.py"),
        Path("src/populace_dynamics/track_b/arf.py"),
        Path("src/populace_dynamics/track_b/recompute.py"),
        Path("src/populace_dynamics/track_b/cpi_1999_payment.py"),
        Path("src/populace_dynamics/track_b/b2.py"),
        Path("src/populace_dynamics/track_b/holdout_registry.py"),
        Path("src/populace_dynamics/engine/forward_earnings_s1_v1.py"),
        Path("src/populace_dynamics/engine/forward_earnings_p2_v1.py"),
        Path("src/populace_dynamics/data/u2_source_registry.py"),
        Path("scripts/capture_track_u2_income_wealth.py"),
        Path("scripts/capture_track_u2_ssi_parameters.py"),
        Path("scripts/capture_track_u2_ssi_sources.py"),
        Path("src/populace_dynamics/uniform_cut_track_u2/__init__.py"),
        Path("src/populace_dynamics/uniform_cut_track_u2/cohort.py"),
        Path("src/populace_dynamics/uniform_cut_track_u2/diagnostics.py"),
        Path("src/populace_dynamics/uniform_cut_track_u2/estimator.py"),
        Path("src/populace_dynamics/uniform_cut_track_u2/identity.py"),
        Path("src/populace_dynamics/uniform_cut_track_u2/invented.py"),
        Path("src/populace_dynamics/uniform_cut_track_u2/loader.py"),
        Path("src/populace_dynamics/uniform_cut_track_u2/memo.py"),
        Path("src/populace_dynamics/uniform_cut_track_u2/parameters.py"),
        Path("src/populace_dynamics/uniform_cut_track_u2/rows.py"),
        Path("src/populace_dynamics/uniform_cut_track_u2/runner.py"),
        Path("src/populace_dynamics/uniform_cut_track_u2/sources.py"),
        Path("src/populace_dynamics/uniform_cut_track_u2/tabulation.py"),
        Path("scripts/track_u2_dry_run.py"),
        Path("scripts/track_u2_structure.py"),
        Path("scripts/track_u2_component_diagnostics.py"),
        Path("scripts/run_track_u2_registered.py"),
        Path("scripts/u2_u1_differential.py"),
        Path("src/populace_dynamics/bridge/__init__.py"),
        Path("src/populace_dynamics/bridge/policyengine_us.py"),
        Path("src/populace_dynamics/bridge/policyengine_us_named.py"),
        Path("src/populace_dynamics/bridge/depletion_cut.py"),
        Path("src/populace_dynamics/bridge/depletion_cut_population.py"),
        Path("src/populace_dynamics/bridge/depletion_cut_population_child.py"),
        Path("src/populace_dynamics/bridge/invented_population.py"),
        Path("src/populace_dynamics/bridge/population.py"),
        Path("src/populace_dynamics/bridge/population_summary.py"),
        Path("src/populace_dynamics/frame_start/__init__.py"),
        Path("src/populace_dynamics/frame_start/columns.py"),
        Path("src/populace_dynamics/frame_start/invented.py"),
        Path("src/populace_dynamics/frame_start/pin.py"),
        Path("src/populace_dynamics/frame_start/reader.py"),
        Path("src/populace_dynamics/data/epuf.py"),
        Path("src/populace_dynamics/harness/epuf_operator.py"),
        Path("src/populace_dynamics/harness/epuf_cells.py"),
        Path("src/populace_dynamics/harness/epuf_gate.py"),
        Path("src/populace_dynamics/harness/epuf_run.py"),
        Path("src/populace_dynamics/harness/epuf_fill_gate.py"),
        Path("src/populace_dynamics/harness/epuf_fill_scoring.py"),
        Path("src/populace_dynamics/estimates/epuf_fill.py"),
        Path("src/populace_dynamics/cohorts/psid2010_epuf_fill.py"),
        Path("src/populace_dynamics/data/tr2026.py"),
        Path("src/populace_dynamics/data/cbo2026.py"),
        Path("src/populace_dynamics/data/life_table.py"),
        Path("src/populace_dynamics/baselines/__init__.py"),
        Path("src/populace_dynamics/baselines/asfr.py"),
        Path("src/populace_dynamics/baselines/base.py"),
        Path("src/populace_dynamics/baselines/cbo2026_long_term.py"),
        Path("src/populace_dynamics/baselines/claim_tables.py"),
        Path("src/populace_dynamics/baselines/common2026.py"),
        Path("src/populace_dynamics/baselines/fertility.py"),
        Path("src/populace_dynamics/baselines/interpolation.py"),
        Path("src/populace_dynamics/baselines/legacy.py"),
        Path("src/populace_dynamics/baselines/realized.py"),
        Path("src/populace_dynamics/baselines/tr2026_intermediate.py"),
        Path("src/populace_dynamics/baselines/track_a.py"),
        Path("src/populace_dynamics/cohorts/group_attributes.py"),
        Path("src/populace_dynamics/data/group_attributes_psid.py"),
        Path("src/populace_dynamics/estimates/group_breakdown.py"),
        Path("src/populace_dynamics/estimates/lifetime_measures.py"),
        Path("src/populace_dynamics/group_breakdowns/__init__.py"),
        Path("src/populace_dynamics/group_breakdowns/common.py"),
        Path("src/populace_dynamics/group_breakdowns/compared_run.py"),
        Path("src/populace_dynamics/group_breakdowns/compared_tables.py"),
        Path("src/populace_dynamics/group_breakdowns/cola.py"),
        Path("src/populace_dynamics/group_breakdowns/fra68.py"),
        Path("src/populace_dynamics/group_breakdowns/source_groups.py"),
        Path("src/populace_dynamics/group_breakdowns/uniform_cut.py"),
        Path("src/populace_dynamics/group_breakdowns/min_benefit.py"),
        Path("src/populace_dynamics/mortality_ses/__init__.py"),
        Path("src/populace_dynamics/mortality_ses/specification.py"),
        Path("src/populace_dynamics/mortality_ses/normalizer.py"),
        Path("src/populace_dynamics/mortality_ses/model.py"),
        Path("src/populace_dynamics/mortality_ses/step.py"),
        # The PSID income and wealth readers (D1a) are opt-in source readers;
        # nothing in the historical projection imports them.
        Path("src/populace_dynamics/data/psid_income_wealth.py"),
        Path("src/populace_dynamics/data/psid_income_wealth_registry.py"),
        Path("src/populace_dynamics/data/psid_setup_verifier.py"),
        Path("src/populace_dynamics/data/psid_work_hours.py"),
        Path("src/populace_dynamics/data/psid_work_hours_registry.py"),
        Path("src/populace_dynamics/data/psid_worker_status.py"),
        Path("src/populace_dynamics/data/psid_completed_schooling.py"),
        Path("src/populace_dynamics/data/psid_worker_status_registry.py"),
        # The income-and-resources aggregate-table readers (D4) are opt-in
        # source readers; nothing in the historical projection imports them.
        Path("src/populace_dynamics/income_resources/__init__.py"),
        Path("src/populace_dynamics/income_resources/aggregate_coverage.py"),
        Path("src/populace_dynamics/income_resources/aggregate_pensions.py"),
        Path("src/populace_dynamics/income_resources/aggregate_poms.py"),
        Path("src/populace_dynamics/income_resources/aggregate_tables.py"),
        # The SSI interface (SSI0) is opt-in; nothing in the historical
        # projection imports it.
        Path("src/populace_dynamics/income_resources/ssi/__init__.py"),
        Path("src/populace_dynamics/income_resources/ssi/_child.py"),
        Path("src/populace_dynamics/income_resources/ssi/contract.py"),
        Path("src/populace_dynamics/income_resources/ssi/dataset_worker.py"),
        Path(
            "src/populace_dynamics/income_resources/ssi/environment_wheels.json"
        ),
        Path("src/populace_dynamics/income_resources/ssi/input_contract.json"),
        Path("src/populace_dynamics/income_resources/ssi/inventory.json"),
        Path("src/populace_dynamics/income_resources/ssi/pin.json"),
        Path("src/populace_dynamics/income_resources/ssi/pinning.py"),
        Path("src/populace_dynamics/income_resources/ssi/records.py"),
        Path("src/populace_dynamics/income_resources/ssi/runner.py"),
        # CE1 coverage rules are opt-in; the historical projection imports none.
        Path("src/populace_dynamics/income_resources/coverage_rules.py"),
        Path("src/populace_dynamics/data/sipp_income.py"),
        Path("src/populace_dynamics/data/sipp_income_registry.py"),
        Path("src/populace_dynamics/acola_track/__init__.py"),
        Path("src/populace_dynamics/acola_track/config.py"),
        Path("src/populace_dynamics/acola_track/nulls.py"),
        Path("src/populace_dynamics/acola_track/runner.py"),
        Path("src/populace_dynamics/acola_track/statistics.py"),
        Path(
            "src/populace_dynamics/income_resources/ssi/parameter_evidence.py"
        ),
        Path("src/populace_dynamics/income_resources/ssi/parameters.py"),
        Path("src/populace_dynamics/income_resources/ssi/example_outcomes.py"),
        Path(
            "src/populace_dynamics/income_resources/ssi/worked_example_answers.json"
        ),
        Path(
            "src/populace_dynamics/income_resources/ssi/worked_example_facts.json"
        ),
        Path("src/populace_dynamics/income_resources/ssi/worked_examples.py"),
        Path("src/populace_dynamics/income_resources/contribution_limits.py"),
        Path("src/populace_dynamics/income_resources/early_distribution.py"),
        Path("src/populace_dynamics/income_resources/pension_cola.py"),
        Path("src/populace_dynamics/income_resources/retirement_resources.py"),
        Path("src/populace_dynamics/income_resources/retirement_rules.py"),
        Path("src/populace_dynamics/data/psid_income_items.py"),
        Path("src/populace_dynamics/data/psid_income_items_registry.py"),
        Path("src/populace_dynamics/data/psid_job_crosswalk.py"),
        Path("src/populace_dynamics/data/psid_job_crosswalk_evidence.py"),
        Path("src/populace_dynamics/data/psid_job_crosswalk_registry.py"),
        Path("src/populace_dynamics/income_resources/starting_wealth.py"),
        Path("src/populace_dynamics/income_resources/rank_ageing.py"),
        Path("src/populace_dynamics/yearly_program_table.py"),
        Path("src/populace_dynamics/data/family_accuracy.py"),
        Path("src/populace_dynamics/data/psid_yearly_labor_income.py"),
        Path(
            "src/populace_dynamics/data/psid_yearly_labor_income_registry.py"
        ),
        Path("src/populace_dynamics/benefit_parameter_path.py"),
        Path("src/populace_dynamics/track_b/quarter_amounts.py"),
        Path("src/populace_dynamics/track_b/insured_career.py"),
        Path("src/populace_dynamics/claim_months.py"),
        Path("src/populace_dynamics/claim_response.py"),
        Path("src/populace_dynamics/claim_table_tests.py"),
        Path("src/populace_dynamics/monthly_claiming.py"),
        Path("src/populace_dynamics/open_population/own_children.py"),
        Path("src/populace_dynamics/open_population/entrant_histories.py"),
        Path("src/populace_dynamics/baselines/labelled_run.py"),
        Path("src/populace_dynamics/harness/career_change_score.py"),
        Path("src/populace_dynamics/open_population/gate_scoring.py"),
        Path("src/populace_dynamics/banded_mortality.py"),
        Path("src/populace_dynamics/survey_exposure.py"),
    )
    assert reducer.POST_REVIEW_SHARED_SOURCE_BLOBS == {
        Path(
            "src/populace_dynamics/artifacts.py"
        ): "c03afa29cbdaf722c2cf62608dbb01f061f6558d",
        Path(
            "src/populace_dynamics/data/asec_firm_size.py"
        ): "dee60e8c330833ef4944dd5033c213915b416fa9",
        Path(
            "src/populace_dynamics/firms/banding.py"
        ): "e488ac266da29d2b5259575be0a7402fdbab73ab",
    }


def _repository_module_paths() -> dict[str, Path]:
    modules: dict[str, Path] = {}
    for source_root, prefix in (
        (ROOT / "src", ()),
        (ROOT / "scripts", ("scripts",)),
    ):
        for path in source_root.rglob("*.py"):
            relative = path.relative_to(source_root).with_suffix("")
            parts = (*prefix, *relative.parts)
            if parts[-1] == "__init__":
                parts = parts[:-1]
            if parts:
                modules[".".join(parts)] = path
    return modules


def _internal_imports(
    module_name: str,
    path: Path,
    module_paths: dict[str, Path],
) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    imports: set[str] = set()
    is_package = path.name == "__init__.py"
    module_parts = module_name.split(".")
    package_parts = module_parts if is_package else module_parts[:-1]
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imports.update(alias.name for alias in node.names)
            continue
        if not isinstance(node, ast.ImportFrom):
            continue
        if node.level:
            keep = len(package_parts) - node.level + 1
            if keep < 0:
                continue
            base_parts = package_parts[:keep]
            if node.module:
                base_parts.extend(node.module.split("."))
            base = ".".join(base_parts)
        else:
            base = node.module or ""
        imports.add(base)
        for alias in node.names:
            candidate = f"{base}.{alias.name}" if base else alias.name
            imports.add(candidate)
    # Importing a leaf executes its parent package initializers too. Include
    # those even when an imported leaf is external or not a tracked module.
    internal = set()
    for imported in imports:
        parts = imported.split(".")
        internal.update(
            parent
            for length in range(1, len(parts) + 1)
            if (parent := ".".join(parts[:length])) in module_paths
        )
    return internal


@pytest.mark.parametrize(
    "statement",
    [
        "import sample.leaf",
        "from sample.leaf import function",
        "from sample import leaf",
        "import sample.untracked_extension",
    ],
)
def test_source_reachability_includes_implicit_package_initializers(
    tmp_path, statement
):
    package = tmp_path / "__init__.py"
    leaf = tmp_path / "leaf.py"
    hidden = tmp_path / "hidden.py"
    consumer = tmp_path / "consumer.py"
    package.write_text("from . import hidden\n")
    leaf.write_text("def function(): pass\n")
    hidden.write_text("")
    consumer.write_text(statement + "\n")
    modules = {
        "consumer": consumer,
        "sample": package,
        "sample.leaf": leaf,
        "sample.hidden": hidden,
    }
    reachable = set()
    pending = ["consumer"]
    while pending:
        name = pending.pop()
        if name in reachable:
            continue
        reachable.add(name)
        pending.extend(
            _internal_imports(name, modules[name], modules) - reachable
        )
    assert {"sample", "sample.hidden"}.issubset(reachable)
    assert "sample.untracked_extension" not in reachable


def test_post_review_exclusions_are_unreachable_from_birth_evidence():
    module_paths = _repository_module_paths()
    root_module = "scripts.first_estimates_birth_evidence"
    psid_exclusions = {
        "populace_dynamics.data.psid_codebook_extraction",
        "populace_dynamics.data.psid_covered_earnings_registry",
        "populace_dynamics.data.psid_job_context",
        "populace_dynamics.data.psid_job_context_registry",
        "populace_dynamics.data.psid_job_crosswalk",
        "populace_dynamics.data.psid_job_crosswalk_evidence",
        "populace_dynamics.data.psid_job_crosswalk_registry",
        "populace_dynamics.data.psid_missing_reason_authority",
        "populace_dynamics.data.psid_questionnaire_inventory",
    }
    assert root_module in module_paths
    track_b_modules = {
        "populace_dynamics.track_b",
        "populace_dynamics.track_b.parameters",
        "populace_dynamics.track_b.ret_params",
        "populace_dynamics.track_b.equality",
        "populace_dynamics.track_b.replay",
        "populace_dynamics.track_b.runner",
        "populace_dynamics.track_b.reconstructed",
        "populace_dynamics.track_b.gross_benefits",
        "populace_dynamics.track_b._provenance",
        "populace_dynamics.track_b.insured_status",
        "populace_dynamics.track_b._insured_status_qc",
        "populace_dynamics.track_b.ret_grace",
        "populace_dynamics.track_b.ret_ledger",
        "populace_dynamics.track_b.arf",
        "populace_dynamics.track_b.recompute",
        "populace_dynamics.track_b.cpi_1999_payment",
        "populace_dynamics.track_b.b2",
        "populace_dynamics.track_b.holdout_registry",
        "populace_dynamics.engine.forward_earnings_s1_v1",
        "populace_dynamics.engine.forward_earnings_p2_v1",
    }
    assert track_b_modules.issubset(module_paths)
    u2_registry = "populace_dynamics.data.u2_source_registry"
    assert u2_registry in module_paths
    u2_captures = {
        "scripts.capture_track_u2_income_wealth",
        "scripts.capture_track_u2_ssi_parameters",
        "scripts.capture_track_u2_ssi_sources",
    }
    assert u2_captures.issubset(module_paths)
    u2_milestone2 = {
        "populace_dynamics.uniform_cut_track_u2",
        "populace_dynamics.uniform_cut_track_u2.cohort",
        "populace_dynamics.uniform_cut_track_u2.diagnostics",
        "populace_dynamics.uniform_cut_track_u2.estimator",
        "populace_dynamics.uniform_cut_track_u2.identity",
        "populace_dynamics.uniform_cut_track_u2.invented",
        "populace_dynamics.uniform_cut_track_u2.loader",
        "populace_dynamics.uniform_cut_track_u2.memo",
        "populace_dynamics.uniform_cut_track_u2.parameters",
        "populace_dynamics.uniform_cut_track_u2.rows",
        "populace_dynamics.uniform_cut_track_u2.runner",
        "populace_dynamics.uniform_cut_track_u2.sources",
        "populace_dynamics.uniform_cut_track_u2.tabulation",
        "scripts.track_u2_dry_run",
        "scripts.track_u2_structure",
        "scripts.track_u2_component_diagnostics",
        "scripts.run_track_u2_registered",
        "scripts.u2_u1_differential",
    }
    assert u2_milestone2.issubset(module_paths)
    assert psid_exclusions.issubset(module_paths)
    graph_exclusions = {
        name
        for name in module_paths
        if name == "populace_dynamics.graph"
        or name.startswith("populace_dynamics.graph.")
    }
    assert graph_exclusions
    assert "populace_dynamics.graph.trajectory_accounting" in graph_exclusions
    module_by_path = {
        path.resolve(): module_name
        for module_name, path in module_paths.items()
    }
    dynamic_identity_roots = {
        module_by_path[(ROOT / path).resolve()]
        for path in reducer.PRODUCTION_SOURCE_PATHS
        if (ROOT / path).is_file()
    }
    assert {
        "scripts.registered_m6_candidate3_inputs",
        "scripts.registered_m6_candidate2_inputs",
        "scripts.registered_m6_inputs",
    }.issubset(dynamic_identity_roots)

    reachable: set[str] = set()
    pending = [root_module, *sorted(dynamic_identity_roots)]
    while pending:
        module_name = pending.pop()
        if module_name in reachable:
            continue
        reachable.add(module_name)
        pending.extend(
            _internal_imports(
                module_name,
                module_paths[module_name],
                module_paths,
            )
            - reachable
        )

    track_a_v2_modules = {
        "populace_dynamics.track_a_v2",
        "populace_dynamics.track_a_v2.benefits",
        "populace_dynamics.track_a_v2.estimands",
        "populace_dynamics.track_a_v2.filing",
        "populace_dynamics.track_a_v2.histories",
        "populace_dynamics.track_a_v2.invented",
        "populace_dynamics.track_a_v2.manifest",
        "populace_dynamics.track_a_v2.matrix",
        "populace_dynamics.track_a_v2.membership",
        "populace_dynamics.track_a_v2.protocol",
        "populace_dynamics.track_a_v2.runner",
        "populace_dynamics.track_a_v2.structural",
        "populace_dynamics.track_a_v2.structural_inputs",
    }
    assert track_a_v2_modules.issubset(module_paths)
    assert track_a_v2_modules.isdisjoint(
        reachable
    ), "Track A v2 became reachable from the historical birth reducer"

    assert psid_exclusions.isdisjoint(reachable), (
        "historically excluded PSID modules became reachable from the "
        f"birth-evidence reducer: {sorted(psid_exclusions & reachable)}"
    )
    assert track_b_modules.isdisjoint(reachable)
    assert u2_registry not in reachable
    assert u2_captures.isdisjoint(reachable)
    assert u2_milestone2.isdisjoint(reachable), (
        "U2 milestone-2 modules became reachable from the birth-evidence "
        f"reducer: {sorted(u2_milestone2 & reachable)}"
    )
    bridge_modules = {
        "populace_dynamics.bridge",
        "populace_dynamics.bridge.policyengine_us",
        "populace_dynamics.bridge.depletion_cut",
        "populace_dynamics.bridge.depletion_cut_population",
        "populace_dynamics.bridge.depletion_cut_population_child",
        "populace_dynamics.bridge.invented_population",
        "populace_dynamics.bridge.population",
        "populace_dynamics.bridge.population_summary",
    }
    assert bridge_modules.issubset(module_paths)
    assert bridge_modules.isdisjoint(reachable), (
        "the opt-in PolicyEngine-US bridge became reachable from the "
        f"birth-evidence reducer: {sorted(bridge_modules & reachable)}"
    )
    frame_start_modules = {
        "populace_dynamics.frame_start",
        "populace_dynamics.frame_start.columns",
        "populace_dynamics.frame_start.invented",
        "populace_dynamics.frame_start.pin",
        "populace_dynamics.frame_start.reader",
    }
    assert frame_start_modules.issubset(module_paths)
    assert frame_start_modules.isdisjoint(reachable), (
        "the opt-in frame reader became reachable from the birth-evidence "
        f"reducer: {sorted(frame_start_modules & reachable)}"
    )
    epuf_modules = {
        "populace_dynamics.data.epuf",
        "populace_dynamics.harness.epuf_operator",
        "populace_dynamics.harness.epuf_cells",
        "populace_dynamics.harness.epuf_gate",
        "populace_dynamics.harness.epuf_run",
        "populace_dynamics.harness.epuf_fill_gate",
        "populace_dynamics.harness.epuf_fill_scoring",
        "populace_dynamics.estimates.epuf_fill",
        "populace_dynamics.cohorts.psid2010_epuf_fill",
    }
    assert epuf_modules.issubset(module_paths)
    assert epuf_modules.isdisjoint(reachable), (
        "the opt-in EPUF modules became reachable from the birth-evidence "
        f"reducer: {sorted(epuf_modules & reachable)}"
    )
    starting_stock_modules = {
        "populace_dynamics.starting_stock",
        "populace_dynamics.starting_stock._numbers",
        "populace_dynamics.starting_stock.assembly",
        "populace_dynamics.starting_stock.claim_age",
        "populace_dynamics.starting_stock.limits",
        "populace_dynamics.starting_stock.pia",
    }
    assert starting_stock_modules.issubset(module_paths)
    assert starting_stock_modules.isdisjoint(reachable), (
        "the opt-in starting-stock modules became reachable from the "
        f"birth-evidence reducer: {sorted(starting_stock_modules & reachable)}"
    )
    income_wealth_modules = {
        "populace_dynamics.data.psid_income_wealth",
        "populace_dynamics.data.psid_income_wealth_registry",
        "populace_dynamics.data.psid_income_items",
        "populace_dynamics.data.psid_income_items_registry",
    }
    assert income_wealth_modules.issubset(module_paths)
    assert income_wealth_modules.isdisjoint(reachable), (
        "the opt-in PSID income and wealth readers became reachable from "
        "the birth-evidence reducer: "
        f"{sorted(income_wealth_modules & reachable)}"
    )
    hours_worker_status_modules = {
        "populace_dynamics.data.psid_setup_verifier",
        "populace_dynamics.data.psid_work_hours",
        "populace_dynamics.data.psid_work_hours_registry",
        "populace_dynamics.data.psid_worker_status",
        "populace_dynamics.data.psid_worker_status_registry",
    }
    assert hours_worker_status_modules.issubset(module_paths)
    assert hours_worker_status_modules.isdisjoint(reachable), (
        "the opt-in PSID hours and worker-status readers became "
        "reachable from the birth-evidence reducer: "
        f"{sorted(hours_worker_status_modules & reachable)}"
    )
    aggregate_table_modules = {
        "populace_dynamics.income_resources",
        "populace_dynamics.income_resources.aggregate_coverage",
        "populace_dynamics.income_resources.aggregate_pensions",
        "populace_dynamics.income_resources.aggregate_poms",
        "populace_dynamics.income_resources.aggregate_tables",
    }
    assert aggregate_table_modules.issubset(module_paths)
    assert aggregate_table_modules.isdisjoint(reachable), (
        "the opt-in aggregate-table readers became reachable from the "
        "birth-evidence reducer: "
        f"{sorted(aggregate_table_modules & reachable)}"
    )
    ssi_modules = {
        "populace_dynamics.income_resources",
        "populace_dynamics.income_resources.ssi",
        "populace_dynamics.income_resources.ssi._child",
        "populace_dynamics.income_resources.ssi.contract",
        "populace_dynamics.income_resources.ssi.dataset_worker",
        "populace_dynamics.income_resources.ssi.example_outcomes",
        "populace_dynamics.income_resources.ssi.parameter_evidence",
        "populace_dynamics.income_resources.ssi.parameters",
        "populace_dynamics.income_resources.ssi.pinning",
        "populace_dynamics.income_resources.ssi.records",
        "populace_dynamics.income_resources.ssi.runner",
        "populace_dynamics.income_resources.ssi.worked_examples",
    }
    assert ssi_modules.issubset(module_paths)
    assert ssi_modules.isdisjoint(reachable), (
        "the opt-in SSI interface became reachable from the "
        "birth-evidence reducer: "
        f"{sorted(ssi_modules & reachable)}"
    )
    coverage_rule_modules = {
        "populace_dynamics.income_resources",
        "populace_dynamics.income_resources.coverage_rules",
    }
    assert coverage_rule_modules.issubset(module_paths)
    assert coverage_rule_modules.isdisjoint(reachable), (
        "the opt-in CE1 coverage rules became reachable from the "
        f"birth-evidence reducer: {sorted(coverage_rule_modules & reachable)}"
    )
    sipp_income_modules = {
        "populace_dynamics.data.sipp_income",
        "populace_dynamics.data.sipp_income_registry",
    }
    assert sipp_income_modules.issubset(module_paths)
    assert sipp_income_modules.isdisjoint(reachable), (
        "the opt-in SIPP income readers became reachable from the "
        "birth-evidence reducer: "
        f"{sorted(sipp_income_modules & reachable)}"
    )
    income_resources_modules = {
        "populace_dynamics.income_resources",
        "populace_dynamics.income_resources.contribution_limits",
        "populace_dynamics.income_resources.early_distribution",
        "populace_dynamics.income_resources.pension_cola",
        "populace_dynamics.income_resources.retirement_resources",
        "populace_dynamics.income_resources.retirement_rules",
    }
    assert income_resources_modules.issubset(module_paths)
    assert income_resources_modules.isdisjoint(reachable), (
        "the opt-in income-and-resources modules became reachable from "
        "the birth-evidence reducer: "
        f"{sorted(income_resources_modules & reachable)}"
    )
    assert graph_exclusions.isdisjoint(reachable), (
        "opt-in graph modules became reachable from the birth-evidence "
        f"reducer: {sorted(graph_exclusions & reachable)}"
    )
    assert "populace_dynamics.engine.accounting" in module_paths
    assert "populace_dynamics.engine.accounting" not in reachable
    assert "populace_dynamics.engine.accounting_history" in module_paths
    assert "populace_dynamics.engine.accounting_history" not in reachable
    assert "populace_dynamics.engine" in reachable
    successor = "populace_dynamics.engine.claiming"
    assert successor in module_paths
    assert successor not in reachable
    entrant_modules = {
        "populace_dynamics.engine.entrant_schedule",
        "populace_dynamics.engine.entrant_domains",
    }
    assert entrant_modules.issubset(module_paths)
    assert entrant_modules.isdisjoint(reachable)
    # The set grows by itself, so a new part's module gets this check unasked.
    open_population_modules = {
        name
        for name in module_paths
        if name == "populace_dynamics.open_population"
        or name.startswith("populace_dynamics.open_population.")
    }
    assert (
        "populace_dynamics.open_population.harness" in open_population_modules
    )
    assert open_population_modules.isdisjoint(reachable), (
        "the opt-in open-population package became reachable from the "
        f"birth-evidence reducer: {sorted(open_population_modules & reachable)}"
    )
    history_modules = {
        "populace_dynamics.person_identity",
        "populace_dynamics.forward_earnings_history",
        "populace_dynamics.covered_wage_history",
        "populace_dynamics.mortality_observer",
        "populace_dynamics.closed_cohort_history",
        "populace_dynamics.assembled_history_observer",
        "populace_dynamics.compact_cohort_history",
    }
    assert history_modules.issubset(module_paths)
    assert history_modules.isdisjoint(reachable), (
        "opt-in identity and history modules became reachable from the "
        f"birth-evidence reducer: {sorted(history_modules & reachable)}"
    )
    benefit_bridge = "populace_dynamics.axiom_benefit_bridge"
    assert benefit_bridge in module_paths
    assert benefit_bridge not in reachable, (
        "the opt-in Axiom benefit bridge became reachable from the "
        "birth-evidence reducer"
    )
    tr2008_reader = "populace_dynamics.data.tr2008"
    assert tr2008_reader in module_paths
    assert tr2008_reader not in reachable, (
        "the opt-in TR2008 parameter reader became reachable from the "
        "birth-evidence reducer"
    )
    cohort_modules = {
        "populace_dynamics.data.social_security_income",
        "populace_dynamics.cohorts",
        "populace_dynamics.cohorts.psid2010",
    }
    assert cohort_modules.issubset(module_paths)
    assert cohort_modules.isdisjoint(reachable), (
        "opt-in starting-cohort modules became reachable from the "
        f"birth-evidence reducer: {sorted(cohort_modules & reachable)}"
    )
    di_entitlement_modules = {
        "populace_dynamics.engine.di_entitlement",
        "populace_dynamics.engine.di_entitlement_rates",
    }
    assert di_entitlement_modules.issubset(module_paths)
    leaked = sorted(di_entitlement_modules & reachable)
    assert not leaked, (
        "the opt-in SSDI entitlement modules became reachable from the "
        f"birth-evidence reducer: {leaked}"
    )
    tabulation = "populace_dynamics.estimates.cola_age_profile"
    assert tabulation in module_paths
    assert tabulation not in reachable, (
        "the exercise-1 COLA tabulation became reachable from the "
        "birth-evidence reducer"
    )
    assert "populace_dynamics.engine.steps" in reachable
    mortality_ses_modules = {
        name
        for name in module_paths
        if name == "populace_dynamics.mortality_ses"
        or name.startswith("populace_dynamics.mortality_ses.")
    }
    assert len(mortality_ses_modules) == 5
    assert mortality_ses_modules.isdisjoint(
        reachable
    ), "SM1 became reachable from the historical birth-evidence reducer"
    scenario_module = "populace_dynamics.scenario_benefits"
    assert scenario_module in module_paths
    assert scenario_module not in reachable, (
        "the opt-in scenario COLA benefit module became reachable from the "
        "birth-evidence reducer"
    )
    assert "populace_dynamics.estimates.ledgers" in reachable
    track_a_modules = {"populace_dynamics.cola_track_a"} | {
        f"populace_dynamics.cola_track_a.{name}"
        for name in (
            "adapters",
            "benefits",
            "config",
            "invented",
            "mortality",
            "opening",
            "runner",
            "statutory",
        )
    }
    assert track_a_modules.issubset(module_paths)
    assert track_a_modules.isdisjoint(reachable), (
        "the opt-in Track A assembly became reachable from the "
        f"birth-evidence reducer: {sorted(track_a_modules & reachable)}"
    )
    acola_modules = {"populace_dynamics.acola_track"} | {
        f"populace_dynamics.acola_track.{name}"
        for name in ("config", "nulls", "runner", "statistics")
    }
    assert acola_modules.issubset(module_paths)
    assert acola_modules.isdisjoint(reachable), (
        "the opt-in Registration 18 assembly became reachable from the "
        f"birth-evidence reducer: {sorted(acola_modules & reachable)}"
    )
    fra68_modules = {"populace_dynamics.fra68_track"} | {
        f"populace_dynamics.fra68_track.{name}"
        for name in ("benefits", "config", "reform", "runner")
    }
    assert fra68_modules.issubset(module_paths)
    assert fra68_modules.isdisjoint(reachable), (
        "the opt-in exercise-3 (FRA to 68) assembly became reachable from "
        f"the birth-evidence reducer: {sorted(fra68_modules & reachable)}"
    )
    assert "populace_dynamics.covered_payroll" in module_paths
    assert "populace_dynamics.covered_payroll" not in reachable, (
        "the opt-in F2a covered-payroll arithmetic became reachable "
        "from the birth-evidence reducer"
    )
    track_u_modules = {
        "populace_dynamics.data.family_income",
        "populace_dynamics.data.employer_dc",
        "populace_dynamics.cohorts.age67",
        "populace_dynamics.estimates.adjusted_poverty",
        "populace_dynamics.estimates.uniform_cut_tabulation",
        "populace_dynamics.uniform_cut_track_u",
        "populace_dynamics.uniform_cut_track_u.diagnostics",
        "populace_dynamics.uniform_cut_track_u.invented",
        "populace_dynamics.uniform_cut_track_u.rows",
        "populace_dynamics.uniform_cut_track_u.runner",
    }
    assert track_u_modules.issubset(module_paths)
    assert track_u_modules.isdisjoint(reachable), (
        "the opt-in Track U layer became reachable from the "
        f"birth-evidence reducer: {sorted(track_u_modules & reachable)}"
    )
    assert "populace_dynamics.trust_fund_accounts" in module_paths
    assert "populace_dynamics.trust_fund_accounts" not in reachable, (
        "the opt-in F4 trust-fund-accounts module became reachable "
        "from the birth-evidence reducer"
    )
    assert "populace_dynamics.trust_fund_summary" in module_paths
    assert "populace_dynamics.trust_fund_summary" not in reachable, (
        "the opt-in F4 trust-fund-summary module became reachable "
        "from the birth-evidence reducer"
    )
    statutory_ss_modules = {
        "populace_dynamics.ss.statutory_aime",
        "populace_dynamics.ss.statutory_delayed_credit",
    }
    assert statutory_ss_modules.issubset(module_paths)
    assert "populace_dynamics.ss.benefits" in reachable
    assert statutory_ss_modules.isdisjoint(reachable), (
        "an opt-in statutory SS reference became reachable from the "
        f"birth-evidence reducer: {sorted(statutory_ss_modules & reachable)}"
    )
    track_m_modules = (
        {"populace_dynamics.min_benefit_track_m"}
        | {
            f"populace_dynamics.min_benefit_track_m.{name}"
            for name in (
                "careers",
                "cohort",
                "coverage",
                "evaluation",
                "invented",
                "invented_psid",
                "pipeline",
                "policy",
                "rules",
                "specification",
                "structure",
                "tabulation",
                "thresholds",
            )
        }
        | {
            "populace_dynamics.data.social_security_receipt",
            "populace_dynamics.data.prior_year_labor_income",
        }
    )
    assert track_m_modules.issubset(module_paths)
    assert track_m_modules.isdisjoint(reachable), (
        "the opt-in Track M layer became reachable from the "
        f"birth-evidence reducer: {sorted(track_m_modules & reachable)}"
    )


def test_every_open_population_module_is_an_exact_exclusion():
    """A module the tuple misses fails here by name."""
    package = ROOT / "src" / "populace_dynamics" / "open_population"
    modules = {
        path.relative_to(ROOT) for path in sorted(package.rglob("*.py"))
    }
    assert Path("src/populace_dynamics/open_population/harness.py") in modules
    missing = modules - set(reducer.POST_REVIEW_SOURCE_EXCLUSIONS)
    assert not missing, sorted(missing)


def test_reducer_accepts_explicit_unresolved_upstream_boundary():
    records = (
        career.BirthYearRecord(
            1,
            1950,
            career.BirthSource.EXACT_MARRIAGE,
        ),
        career.BirthYearRecord(
            2,
            None,
            career.BirthSource.UNRESOLVED,
        ),
    )

    years, sources, unresolved = reducer._split_upstream_birth_records(
        records,
        {1, 2, 3},
    )

    assert years == {1: 1950}
    assert sources == {1: "exact_marriage"}
    assert unresolved == frozenset({2, 3})


def test_replay_adapter_matches_frozen_birth_source_rows():
    frozen_rows = {
        "derived_projection_age": 4_077,
        "unresolved": 2_315,
    }
    artifact_rows = _artifact()["birth_source_law"]["initially_unresolved"][
        "corrected_counts_by_class"
    ]
    assert {key: artifact_rows[key] for key in frozen_rows} == frozen_rows

    person_ids = list(range(1, 6_393))
    seed = pd.DataFrame(
        {
            "person_id": person_ids,
            "year": [2014] * 6_392,
            "anchor_wave": [2015] * 6_392,
            "age": [2] * 4_077 + [1] * 2_298 + [999] * 17,
        }
    )
    records = career.derive_birth_years(
        pd.DataFrame(columns=["person_id", "birth_year"]),
        pd.DataFrame(columns=["person_id", "period", "age"]),
        seed_coordinates=seed,
        required_person_ids=person_ids,
    )
    observed_rows = Counter(record.source.value for record in records)

    assert dict(observed_rows) == frozen_rows


def test_replay_mode_runs_production_preparation_for_frozen_row_subset(
    monkeypatch,
):
    document = _pipeline_fixture()
    trajectory = _pipeline_trajectory(document)
    initial = pd.DataFrame(document["initial_population"])
    initial["anchor_wave"] = 2015
    age_at_start = trajectory.loc[trajectory["year"] == 2014].set_index(
        "person_id"
    )["age"]
    initial["age"] = initial["person_id"].map(age_at_start)

    marriage = pd.DataFrame(document["marriage_history"])
    marriage_births = marriage.set_index("person_id")["birth_year"]
    scheduled = {}
    for anchor_wave, rows in document["scheduled_entries_by_year"].items():
        frame = pd.DataFrame(rows)
        frame["anchor_wave"] = int(anchor_wave)
        frame["age"] = frame["year"] - frame["person_id"].map(marriage_births)
        scheduled[int(anchor_wave)] = frame

    holdout_ids = frozenset(
        int(value)
        for value in (
            *initial["person_id"],
            *(
                person_id
                for frame in scheduled.values()
                for person_id in frame["person_id"]
            ),
        )
    )
    synthetic_ids = {
        int(person_id) for person_id in document["synthetic_birth_years"]
    }
    population = SimpleNamespace(
        initial_slice=initial,
        scheduled_entries_by_year=scheduled,
        holdout_ids=holdout_ids,
        reserved_real_ids=holdout_ids - synthetic_ids,
        earnings_domain_ids=frozenset(document["earnings_domain_ids"]),
    )
    projection = ProjectionResult(
        slices=tuple(
            trajectory.loc[trajectory["year"] == year].copy()
            for year in range(2014, 2023)
        ),
        traces=(),
        draw_index=0,
    )
    draw = FirstReportProjectionDraw(
        draw_index=0,
        root_seed=DRAW_ROOT_SEEDS[0],
        projection=projection,
        collector={},
    )
    inputs = SimpleNamespace(
        earnings_panel=_pipeline_observed(document),
        refit_inputs=SimpleNamespace(
            claiming_reference=object(),
            family_context=SimpleNamespace(marriage_records=marriage),
        ),
    )
    loaded = reducer.LoadedDraw(
        inputs=inputs,
        phase=SimpleNamespace(population=population),
        draw=draw,
        execution={},
    )
    parameters = replace(
        _pipeline_parameters(document),
        provenance=_full_actual_parameters().provenance,
    )
    frozen_rows = {
        "birth_source.derived_projection_age": 0,
        "birth_source.unresolved": 0,
        "candidate_funnel.canonical_candidates": 8,
        "inclusion.baseline": 3,
        "inclusion.birth_minus_1": 2,
        "inclusion.birth_plus_1": 3,
    }
    preparation_calls = []
    production_prepare = preparation._prepare_first_report_draw_for_test

    def prepare(batch, replay_draw, *, parameters):
        preparation_calls.append((replay_draw, parameters))
        return production_prepare(
            batch,
            replay_draw,
            parameters=parameters,
        )

    monkeypatch.setattr(
        preparation,
        "reconstruct_claiming_schedule",
        lambda _inputs: _pipeline_schedule(document),
    )
    monkeypatch.setattr(
        preparation,
        "_prepare_first_report_draw_for_test",
        prepare,
    )
    monkeypatch.setattr(
        reducer,
        "_artifact_implementation_replay_rows",
        lambda: frozen_rows,
    )
    monkeypatch.setattr(reducer, "IMPLEMENTATION_REPLAY_ROWS", frozen_rows)

    replay = reducer._run_implementation_replay(loaded, parameters)

    assert preparation_calls == [(draw, parameters)]
    assert replay == {
        "draw_index": 0,
        "reviewed_implementation_commit": (
            reducer.REVIEWED_IMPLEMENTATION_COMMIT
        ),
        "rows": frozen_rows,
        "status": "matched",
    }


def test_revision_10_1_candidate_share_recomputes_from_artifact_counts():
    candidates = _artifact()["candidate_funnel"]["canonical_candidates"]
    by_source = candidates["counts_by_birth_source"]
    age_derived = (
        by_source["inferred_period_age"] + by_source["derived_projection_age"]
    )
    candidate_count = candidates["count"]
    share = age_derived / candidate_count

    assert (age_derived, candidate_count) == (2_892, 3_083)
    assert share == pytest.approx(0.938047356471)
    published = next(
        row["disclosure"]
        for row in GAP_BLOCK
        if row["disclosure"].startswith("**Birth-timing sensitivity")
    )
    assert (
        f"{age_derived:,} of {candidate_count:,} candidates ({share:.1%})"
        in published
    )


def test_birth_evidence_artifact_byte_schema_and_execution_pin():
    raw = ARTIFACT_PATH.read_bytes()
    artifact = json.loads(raw)
    canonical = (
        json.dumps(
            artifact,
            allow_nan=False,
            separators=(",", ":"),
            sort_keys=True,
        )
        + "\n"
    ).encode()

    assert raw == canonical
    assert hashlib.sha256(raw).hexdigest() == ARTIFACT_SHA256
    assert artifact["schema_version"] == "first_estimates_birth_evidence.v2"
    assert set(artifact) == {
        "benefit_ledger_sensitivity",
        "birth_source_law",
        "candidate_funnel",
        "common_support_agreement",
        "execution",
        "inclusion_sensitivity",
        "input_identity",
        "oracle_reconciliation",
        "revenue_person_year_evidence",
        "schema_version",
    }

    execution = artifact["execution"]
    assert execution["artifact_source"] == "sha256_pinned_diagnostic_pickle"
    assert execution["data_path"] == "diagnostic_pickle_cache"
    assert execution["cache"]["sha256"] == CACHE_SHA256
    assert execution["cache"]["size_bytes"] == 7_133_539_989
    assert execution["canonical_artifact_command"].endswith(
        execution["cache"]["path"]
    )
    assert execution["cache_independent_regeneration_command"].endswith(
        "--regenerate"
    )


def test_birth_evidence_artifact_count_tables_reconcile():
    artifact = _artifact()
    birth = artifact["birth_source_law"]
    whole = birth["whole_population"]
    unresolved = birth["initially_unresolved"]

    assert sum(whole["counts_by_class"].values()) == whole["count"] == 30_482
    assert (
        sum(unresolved["corrected_counts_by_class"].values())
        == unresolved["count"]
        == 6_392
    )
    assert sum(unresolved["age_code_counts"].values()) == unresolved["count"]
    assert birth["seed_coordinate"]["derived_birth_asserted_bounds"] == [
        1889,
        2016,
    ]
    assert birth["seed_coordinate"]["derived_birth_observed_range"] == [
        1914,
        2016,
    ]
    assert birth["seed_coordinate"]["derived_birth_per_row_assertion"] == {
        "asserted_rows": 4_077,
        "passed": True,
        "rule": "seed_year - 125 <= birth_year <= seed_year - 2",
    }

    candidate_count = artifact["candidate_funnel"]["canonical_candidates"][
        "count"
    ]
    sensitivity = artifact["inclusion_sensitivity"]
    coherent = artifact["benefit_ledger_sensitivity"][
        "coherent_shift_stress_scenarios"
    ]
    full_scenarios = coherent["full_scenario_ledger"]["scenarios"]
    expected_included = {
        "baseline": 1_514,
        "birth_minus_1": 1_520,
        "birth_plus_1": 1_240,
    }
    for name, scenario in sensitivity["scenarios"].items():
        counts = scenario["ordered_stage_d_counts"]
        by_source = scenario["ordered_stage_d_counts_by_birth_source"]
        assert sum(counts.values()) == candidate_count == 3_083
        for source_counts in by_source.values():
            assert sum(source_counts.values()) >= 0
        for outcome, count in counts.items():
            assert (
                sum(
                    source_counts[outcome]
                    for source_counts in by_source.values()
                )
                == count
            )
        assert counts["included"] == expected_included[name]
        assert (
            full_scenarios[name]["complete_included_set_count"]
            == counts["included"]
        )

    overall = sensitivity["overall_inclusion"]
    expected_flows = {
        "birth_minus_1": (16, 10),
        "birth_plus_1": (5, 279),
    }
    baseline_included = expected_included["baseline"]
    for name, (expected_inbound, expected_outbound) in expected_flows.items():
        direction = overall["directions"][name]
        changes = direction["neutral_inclusion_changes"]
        inbound = changes["inbound_to_included"]["count"]
        outbound = changes["outbound_from_included"]["count"]
        assert (inbound, outbound) == (
            expected_inbound,
            expected_outbound,
        )
        assert inbound + outbound == direction["inclusion_flip_count"]
        assert (
            baseline_included + inbound - outbound == expected_included[name]
        )
        ledger_changes = full_scenarios[name][
            "included_set_changes_from_baseline"
        ]
        assert ledger_changes["inbound_to_included"] == inbound
        assert ledger_changes["outbound_from_included"] == outbound
        assert ledger_changes["reconciled_count"] == expected_included[name]

    predicates = sensitivity["predicates"]
    for predicate in predicates.values():
        for direction in predicate["directions"].values():
            assert (
                sum(direction["flip_count_by_origin"].values())
                == direction["flip_count"]
            )
            assert (
                sum(
                    direction[
                        "inclusion_changing_flip_count_by_origin"
                    ].values()
                )
                == direction["inclusion_changing_flip_count"]
            )
            changes = direction["neutral_inclusion_changes"]
            assert (
                changes["inbound_to_included"]["count"]
                + changes["outbound_from_included"]["count"]
                == direction["inclusion_changing_flip_count"]
            )
    chronology = predicates["chronology"]
    assert (
        chronology["directions"]["birth_minus_1"]["neutral_inclusion_changes"][
            "inbound_to_included"
        ]["count"]
        == 16
    )
    assert (
        chronology["directions"]["birth_plus_1"]["neutral_inclusion_changes"][
            "outbound_from_included"
        ]["count"]
        == 278
    )
    assert chronology["origin_assertion"] == {
        "asserted_flip_directions": 600,
        "assertion": (
            "Every measured chronology predicate flip is modeled_award."
        ),
        "observed_counts_by_origin": {
            "modeled_award": 600,
            "opening_backfill": 0,
        },
        "passed": True,
    }
    assert (
        predicates["coverage"]["directions"]["birth_plus_1"][
            "neutral_inclusion_changes"
        ]["outbound_from_included"]["count"]
        == 1
    )

    fixed = coherent["fixed_clause2_cohort"]
    assert fixed["cohort"]["count"] == 1_440
    assert fixed["semantics"]["baseline_included_non_clause2_not_priced"] == 74
    assert fixed["cohort"]["count"] + 74 == baseline_included
    assert fixed["semantics"]["scenario_inbound_not_priced"] == {
        "birth_minus_1": 16,
        "birth_plus_1": 5,
    }
    for scenario in fixed["scenarios"].values():
        assert (
            scenario["retained_after_inclusion_rerun"]
            + scenario["excluded_after_inclusion_rerun"]
            == fixed["cohort"]["count"]
        )

    baseline_total = full_scenarios["baseline"][
        "weighted_annualized_benefit_total"
    ]["amount"]
    for scenario in full_scenarios.values():
        annual = scenario["weighted_annualized_benefit_by_year"]
        total = scenario["weighted_annualized_benefit_total"]
        assert total["amount"] == pytest.approx(
            sum(row["amount"] for row in annual.values()),
            abs=0.001,
        )
        assert total["delta_from_baseline"] == pytest.approx(
            total["amount"] - baseline_total,
            abs=0.001,
        )
        assert total["sum_of_per_year_deltas"] == pytest.approx(
            sum(row["delta_from_baseline"] for row in annual.values()),
            abs=0.001,
        )
        assert total["person_contribution_sum"] == pytest.approx(
            total["amount"],
            abs=0.001,
        )

    agreement = artifact["common_support_agreement"]
    production_copy = {
        key: value
        for key, value in COMMON_SUPPORT_AGREEMENT.items()
        if key not in {"evidence_reference", "interpretation"}
    }
    assert production_copy == agreement
    assert COMMON_SUPPORT_AGREEMENT["evidence_reference"] == {
        "path": "runs/first_estimates_birth_evidence_draw0.json",
        "sha256": ARTIFACT_SHA256,
        "schema_version": "first_estimates_birth_evidence.v2",
        "section": "common_support_agreement",
    }
    assert agreement["common_support_count"] == 4_518
    endpoint_expectations = {
        "exact": {
            "clause2": 2_307,
            "clause3": 2_299,
            "cells": (1_916, 391, 383, 1_828),
            "method": "chi_square_continuity_corrected",
            "p_value": 0.8013426797762091,
        },
        "within_plus_or_minus_1": {
            "clause2": 4_516,
            "clause3": 4_508,
            "cells": (4_507, 9, 1, 1),
            "method": "exact_two_sided_binomial",
            "p_value": 0.021484375,
        },
    }
    cell_keys = (
        "clause2_match__clause3_match",
        "clause2_match__clause3_mismatch",
        "clause2_mismatch__clause3_match",
        "clause2_mismatch__clause3_mismatch",
    )
    for name, expected in endpoint_expectations.items():
        table = agreement["endpoints"][name]
        cells = table["mcnemar_2x2_cells"]
        assert tuple(cells[key] for key in cell_keys) == expected["cells"]
        assert sum(cells.values()) == table["denominator"] == 4_518
        assert (
            cells[cell_keys[0]] + cells[cell_keys[1]]
            == table["clause2_inferred_period_age"]["match_count"]
            == expected["clause2"]
        )
        assert (
            cells[cell_keys[0]] + cells[cell_keys[2]]
            == table["clause3_seed_age"]["match_count"]
            == expected["clause3"]
        )
        assert table["discordant_pairs"] == {
            "clause2_only": cells[cell_keys[1]],
            "clause3_only": cells[cell_keys[2]],
        }
        reported = table["paired_tests"]["reported_test"]
        assert reported["method_key"] == expected["method"]
        assert reported["p_value"] == pytest.approx(expected["p_value"])

    anchor_expected = {
        "2015": (3_645, 1_908, 1_932),
        "2017": (601, 254, 215),
        "2019": (272, 145, 152),
    }
    anchor_tables = agreement["exact_endpoint_by_anchor_wave"]
    for wave, (
        denominator,
        clause2_count,
        clause3_count,
    ) in anchor_expected.items():
        table = anchor_tables[wave]
        cells = table["mcnemar_2x2_cells"]
        assert sum(cells.values()) == table["denominator"] == denominator
        assert (
            cells[cell_keys[0]] + cells[cell_keys[1]]
            == table["clause2_inferred_period_age"]["match_count"]
            == clause2_count
        )
        assert (
            cells[cell_keys[0]] + cells[cell_keys[2]]
            == table["clause3_seed_age"]["match_count"]
            == clause3_count
        )
    assert (
        sum(table["denominator"] for table in anchor_tables.values())
        == agreement["common_support_count"]
    )
    reported_2017 = anchor_tables["2017"]["paired_tests"]["reported_test"]
    assert reported_2017["method_key"] == "chi_square_continuity_corrected"
    assert reported_2017["p_value"] == pytest.approx(0.000046206995513884114)

    revenue = artifact["revenue_person_year_evidence"]
    assert revenue["groups"] == {
        "combined": {
            "in_window_rows": 43_044,
            "people": 6_392,
            "zero_earnings_rows": 43_044,
        },
        "derived_projection_age": {
            "in_window_rows": 28_978,
            "people": 4_077,
            "zero_earnings_rows": 28_978,
        },
        "unresolved": {
            "in_window_rows": 14_066,
            "people": 2_315,
            "zero_earnings_rows": 14_066,
        },
    }
    assert revenue["reconciliation"] == {
        "in_window_rows_sum": 28_978 + 14_066,
        "passed": True,
        "people_sum": 4_077 + 2_315,
        "zero_earnings_rows_sum": 28_978 + 14_066,
    }

    oracle = artifact["oracle_reconciliation"]
    assert oracle["matched_rows"] == len(oracle["rows"]) == 37
    assert all(
        row["match"] and row["ours"] == row["oracle"] for row in oracle["rows"]
    )
