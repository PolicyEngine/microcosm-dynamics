"""Recorded Axiom differential checks; every generated input is invented.

This module reads only committed data/external evidence in CI. It never starts
the engine. The regeneration checks reject a stale run after either the exact
step implementation or its companion-case generator changes.
"""

import json
from fractions import Fraction
from pathlib import Path

import pytest
import yaml
from hypothesis import given, settings
from hypothesis import strategies as st

from scripts.ssi1_rulespec_differential import (
    CAPTURE_ROOT,
    MODULE_SHA256,
    PARAMETERS_PATH,
    PINNED_ENGINE_PREFIX,
    RANDOM_CASE_COUNT,
    RULESPEC_COMMIT,
    RULESPEC_TOOLCHAIN_ENGINE_COMMIT,
    DifferentialSetupError,
    _decimal,
    engine_environment,
    executable_paths,
    generated_cases,
    generated_test_bytes,
    pinned_module_bytes,
    sha256,
)

ARTIFACT_PATH = (
    Path(__file__).resolve().parents[2]
    / "data"
    / "external"
    / "snapshots"
    / "income_resources_ssi1_v1"
    / "rulespec_differential.json"
)

SCRIPT_PATH = (
    Path(__file__).resolve().parents[2]
    / "scripts/ssi1_rulespec_differential.py"
)


def test_recorded_real_engine_differential_matches_current_inputs():
    recorded = json.loads(ARTIFACT_PATH.read_text())
    assert recorded["rulespec_module_sha256"] == sha256(pinned_module_bytes())
    assert recorded["rulespec_module_sha256"] == MODULE_SHA256
    assert recorded["parameters_sha256"] == sha256(
        PARAMETERS_PATH.read_bytes()
    )
    assert recorded["generator_sha256"] == sha256(SCRIPT_PATH.read_bytes())
    assert recorded["generated_test_sha256"] == sha256(generated_test_bytes())
    assert recorded["generated_case_count"] == len(generated_cases())
    assert recorded["random_case_count"] == RANDOM_CASE_COUNT >= 200
    assert recorded["engine_commit"].startswith(PINNED_ENGINE_PREFIX)
    assert len(recorded["engine_commit"]) == 40
    assert len(recorded["axiom_encode_commit"]) == 40
    assert recorded["rulespec_us_commit"] == RULESPEC_COMMIT
    assert (
        recorded["rulespec_toolchain_engine_commit"]
        == RULESPEC_TOOLCHAIN_ENGINE_COMMIT
    )
    assert "predates" in recorded["toolchain_note"]
    assert "diagnostic" in recorded["toolchain_note"]
    assert recorded["credential_environment_removed"] is True
    assert recorded["validator_arguments"] == [
        "validate",
        "--skip-reviewers",
        "--json",
        "us/statutes/42/1382f/a.yaml",
    ]
    assert recorded["validator_result"]["return_code"] == 0
    assert recorded["validator_result"]["json"]["ci_pass"] is True
    assert recorded["validator_result"]["json"]["all_passed"] is True


def test_recorded_negative_control_reports_real_engine_value():
    recorded = json.loads(ARTIFACT_PATH.read_text())
    negative = recorded["negative_control_result"]
    first = generated_cases()[0]
    assert negative["generated_test_sha256"] == sha256(
        generated_test_bytes((first,), corrupt_first=True)
    )
    assert negative["return_code"] != 0
    assert negative["expected_engine_output"] == first.expected()
    assert negative["corrupted_expected_output"] == first.expected() + 12
    assert negative["engine_value_reported"] is True
    assert negative["json"]["ci_pass"] is False
    assert negative["json"]["all_passed"] is False
    output = negative["stdout"] + negative["stderr"]
    assert str(first.expected()) in output


def test_generated_cases_cover_each_branch_and_named_edges():
    cases = generated_cases()
    assert len(cases) >= 200
    assert {case.branch for case in cases} == {"generic", "b1", "b2"}
    names = {case.name for case in cases}
    assert {
        "INVENTED_zero",
        "INVENTED_exact_multiple",
        "INVENTED_wage_cpi_larger",
        "INVENTED_wage_larger",
        "INVENTED_wage_equal",
        "INVENTED_wage_both_zero",
        "INVENTED_branch_1382_b_1",
        "INVENTED_branch_1382_b_2",
    } <= names
    assert len(names) == len(cases)


def test_every_generated_expected_amount_comes_from_the_step():
    parsed = yaml.safe_load(generated_test_bytes())
    for entry, case in zip(parsed, generated_cases(), strict=True):
        assert entry["name"] == case.name
        assert list(entry["output"].values()) == [case.expected()]
        assert case.expected() % 12 == 0


def test_captured_companion_format_has_four_original_cases():
    data = (CAPTURE_ROOT / "rulespec_1382f_a.test.yaml").read_bytes()
    assert sha256(data) == (
        "a62f596468b9cae9e65222fe0b67886c811d3d5c9c9f093a2e17db823e3f2681"
    )
    parsed = yaml.safe_load(data)
    assert len(parsed) == 4
    assert all(
        {"name", "period", "input", "output"} <= row.keys() for row in parsed
    )


def test_case_generation_is_deterministic():
    assert generated_cases() == generated_cases()
    assert generated_test_bytes() == generated_test_bytes()


@given(st.integers(min_value=-10000000, max_value=10000000))
@settings(deadline=None, derandomize=True)
def test_generated_decimal_serialization_is_exact(invented_cents):
    value = Fraction(invented_cents, 100)
    assert Fraction(_decimal(value)) == value


def test_nonterminating_generated_decimal_refuses():
    with pytest.raises(DifferentialSetupError, match="nonterminating"):
        _decimal(Fraction(1, 3))


@pytest.mark.parametrize(
    "environment,missing",
    [
        ({}, "AXIOM_ENCODE_BIN"),
        (
            {"AXIOM_ENCODE_BIN": "/INVENTED/encode"},
            "AXIOM_RULES_ENGINE_BIN_DIR",
        ),
    ],
)
def test_executables_have_no_default(environment, missing):
    with pytest.raises(DifferentialSetupError, match=missing):
        executable_paths(environment)


def test_missing_encode_executable_refuses(tmp_path):
    with pytest.raises(DifferentialSetupError, match="must be executable"):
        executable_paths(
            {
                "AXIOM_ENCODE_BIN": str(tmp_path / "INVENTED_missing"),
                "AXIOM_RULES_ENGINE_BIN_DIR": str(tmp_path),
            }
        )


def test_nonexecutable_encode_refuses(tmp_path):
    invented = tmp_path / "INVENTED_nonexecutable"
    invented.write_text("INVENTED")
    with pytest.raises(DifferentialSetupError, match="must be executable"):
        executable_paths(
            {
                "AXIOM_ENCODE_BIN": str(invented),
                "AXIOM_RULES_ENGINE_BIN_DIR": str(tmp_path),
            }
        )


def test_missing_engine_directory_refuses(tmp_path):
    invented = tmp_path / "INVENTED_executable"
    invented.write_text("INVENTED")
    invented.chmod(0o700)
    with pytest.raises(DifferentialSetupError, match="must exist"):
        executable_paths(
            {
                "AXIOM_ENCODE_BIN": str(invented),
                "AXIOM_RULES_ENGINE_BIN_DIR": str(
                    tmp_path / "INVENTED_missing"
                ),
            }
        )


def test_engine_environment_removes_credentials_and_prepends_engine():
    environment = engine_environment(
        {
            "PATH": "/INVENTED/other",
            "OPENAI_API_KEY": "INVENTED_SECRET",
            "ANTHROPIC_API_KEY": "INVENTED_SECRET",
            "AXIOM_APIKEY": "INVENTED_SECRET",
            "INVENTED_TOKEN": "INVENTED_SECRET",
            "INVENTED_SECRET": "INVENTED_SECRET",
            "INVENTED_ORDINARY": "retained",
        },
        Path("/INVENTED/engine"),
    )
    assert environment == {
        "PATH": "/INVENTED/engine:/INVENTED/other",
        "INVENTED_ORDINARY": "retained",
    }


def test_changed_rulespec_bytes_refuse(tmp_path):
    (tmp_path / "rulespec_1382f_a.yaml").write_bytes(b"INVENTED changed bytes")
    with pytest.raises(DifferentialSetupError, match="bytes changed"):
        pinned_module_bytes(tmp_path)
