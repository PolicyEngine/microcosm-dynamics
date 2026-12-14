"""Recorded Axiom differential checks; every generated input is invented.

The recorded run binds the engine executable, exact step, generator and
generated cases. Invented subprocess results exercise the validator checks
and failure minimisation without starting the engine.
"""

import json
import os
import re
import subprocess
import sys
from fractions import Fraction
from pathlib import Path
from unittest.mock import patch

import pytest
import yaml
from hypothesis import given, settings
from hypothesis import strategies as st

from scripts import ssi1_rulespec_differential as differential
from scripts.ssi1_rulespec_differential import (
    CAPTURE_ROOT,
    ENGINE_NAME,
    MODULE_SHA256,
    PARAMETERS_PATH,
    PINNED_ENGINE_COMMIT,
    RANDOM_CASE_COUNT,
    RULESPEC_COMMIT,
    RULESPEC_TOOLCHAIN_ENGINE_COMMIT,
    TEST_RELATIVE_PATH,
    DifferentialSetupError,
    _decimal,
    control_passed,
    engine_environment,
    executable_paths,
    generated_cases,
    generated_test_bytes,
    pinned_module_bytes,
    positive_passed,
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
    assert recorded["engine_commit"] == PINNED_ENGINE_COMMIT
    assert recorded["engine_executable"] == ENGINE_NAME
    assert re.fullmatch("[0-9a-f]{64}", recorded["engine_sha256"])
    assert len(recorded["axiom_encode_commit"]) == 40
    assert recorded["rulespec_us_commit"] == RULESPEC_COMMIT
    assert (
        recorded["rulespec_toolchain_engine_commit"]
        == RULESPEC_TOOLCHAIN_ENGINE_COMMIT
    )
    assert "predates" in recorded["toolchain_note"]
    assert "diagnostic" in recorded["toolchain_note"]
    assert recorded["engine_commit"] in recorded["toolchain_note"]
    assert RULESPEC_TOOLCHAIN_ENGINE_COMMIT in recorded["toolchain_note"]
    assert recorded["credential_environment_removed"] is True
    assert recorded["validator_arguments"] == [
        "validate",
        "--skip-reviewers",
        "--json",
        "us/statutes/42/1382f/a.yaml",
    ]
    assert positive_passed(recorded["validator_result"])


def test_recorded_negative_control_reports_real_engine_value():
    recorded = json.loads(ARTIFACT_PATH.read_text())
    negative = recorded["negative_control_result"]
    first = generated_cases()[0]
    assert negative["generated_test_sha256"] == sha256(
        generated_test_bytes((first,), corrupt_first=True)
    )
    assert negative["case_name"] == first.name
    assert negative["expected_engine_output"] == first.expected()
    assert negative["corrupted_expected_output"] == first.expected() + 12
    assert negative["engine_value_reported"] is True
    assert control_passed(negative, first)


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


INVENTED_MISMATCH = (
    "ci: Test case `INVENTED_carryover` output "
    "`us:statutes/42/1382f/a#amount_after_subsection_a_increase` "
    "expected integer 1332, got decimal 1320."
)
INVENTED_PASS = {"ci_pass": True, "all_passed": True, "errors": []}
INVENTED_FAILURE = {
    "ci_pass": False,
    "all_passed": False,
    "errors": [INVENTED_MISMATCH],
}


def invented_process(code, status):
    return subprocess.CompletedProcess(
        ["INVENTED"], code, json.dumps(status), ""
    )


def invented_result(code, status):
    with patch.object(
        subprocess, "run", return_value=invented_process(code, status)
    ):
        return differential._validate(
            Path("INVENTED_encode"), Path("."), {}, float("inf")
        )


@pytest.fixture
def invented_environment(tmp_path):
    encode = tmp_path / "INVENTED_encode"
    encode.write_bytes(b"INVENTED encode")
    encode.chmod(0o700)
    directory = tmp_path / "INVENTED_engine"
    directory.mkdir()
    return {
        "AXIOM_ENCODE_BIN": str(encode),
        "AXIOM_RULES_ENGINE_BIN_DIR": str(directory),
    }


@pytest.mark.parametrize("problem", ["absent", "directory", "mode", "outside"])
def test_invented_engine_executable_refuses(invented_environment, problem):
    engine = (
        Path(invented_environment["AXIOM_RULES_ENGINE_BIN_DIR"]) / ENGINE_NAME
    )
    if problem == "directory":
        engine.mkdir()
    elif problem == "mode":
        engine.write_bytes(b"INVENTED")
    elif problem == "outside":
        engine.symlink_to(invented_environment["AXIOM_ENCODE_BIN"])
    with pytest.raises(DifferentialSetupError, match="engine executable"):
        executable_paths(invented_environment)


def invented_engine(invented_environment, root):
    engine = (
        Path(invented_environment["AXIOM_RULES_ENGINE_BIN_DIR"]) / ENGINE_NAME
    )
    engine.write_bytes(b"INVENTED engine")
    engine.chmod(0o700)
    (root / differential.MODULE_NAME).write_bytes(pinned_module_bytes())
    return engine


def test_invented_wrong_engine_commit_refuses(invented_environment, tmp_path):
    invented_engine(invented_environment, tmp_path)
    wrong = PINNED_ENGINE_COMMIT[:9] + "0" * 31
    git = subprocess.CompletedProcess(["git"], 0, wrong + "\n", "")
    with patch.object(subprocess, "run", return_value=git) as run:
        with pytest.raises(DifferentialSetupError, match="engine commit"):
            differential.run_differential(
                capture_root=tmp_path, environ=invented_environment
            )
    assert all(args[0][0] == "git" for args, _ in run.call_args_list)
    assert not (tmp_path / ARTIFACT_PATH.name).exists()


@pytest.mark.parametrize("ci_pass", [True, False])
def test_invented_engine_identity_binds_the_run(
    invented_environment, tmp_path, monkeypatch, ci_pass
):
    engine = invented_engine(invented_environment, tmp_path).resolve()
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(differential, "REPOSITORY_ROOT", tmp_path)
    cases = generated_cases()[:2]
    monkeypatch.setattr(differential, "generated_cases", lambda: cases)
    (tmp_path / ".build").mkdir()
    invented_environment["AXIOM_RULES_ENGINE_BIN_DIR"] = engine.parent.name
    replies = [
        subprocess.CompletedProcess(["git"], 0, PINNED_ENGINE_COMMIT, ""),
        subprocess.CompletedProcess(["git"], 0, "a" * 40, ""),
        invented_process(0, dict(INVENTED_PASS, ci_pass=ci_pass)),
        invented_process(1, INVENTED_FAILURE),
    ]
    if not ci_pass:
        replies.extend([invented_process(0, INVENTED_PASS)] * 2)
    with patch.object(subprocess, "run", side_effect=replies) as run:
        record = differential.run_differential(
            capture_root=tmp_path, environ=invented_environment
        )
    assert ("disagreement" in record) == (not ci_pass)
    for _, kwargs in run.call_args_list[2:]:
        env = kwargs["env"]
        assert env["PATH"].split(os.pathsep)[0] == str(engine.parent)
        assert env["AXIOM_RULES_ENGINE_BIN_DIR"] == str(engine.parent)
    assert record["engine_sha256"] == sha256(engine.read_bytes())
    assert record["engine_executable"] == engine.name
    assert record["engine_commit"] == PINNED_ENGINE_COMMIT
    assert PINNED_ENGINE_COMMIT in record["toolchain_note"]
    assert record["negative_control_result"]["engine_value_reported"] is True


@pytest.mark.parametrize(
    "code,status",
    [
        (1, INVENTED_PASS),
        (0, None),
        (0, {}),
        (0, {"ci_pass": True, "all_passed": True}),
        (0, dict(INVENTED_PASS, ci_pass=False)),
        (0, dict(INVENTED_PASS, all_passed=False)),
        (0, dict(INVENTED_PASS, errors="")),
        (0, dict(INVENTED_PASS, errors=["INVENTED failure"])),
    ],
)
def test_invented_positive_requires_clean_pass(code, status):
    assert not positive_passed(invented_result(code, status))


@pytest.mark.parametrize(
    "code,status",
    [
        (None, INVENTED_FAILURE),
        (0, INVENTED_FAILURE),
        (1, None),
        (1, {}),
        (1, dict(INVENTED_FAILURE, ci_pass=True)),
        (1, dict(INVENTED_FAILURE, all_passed=True)),
        (1, dict(INVENTED_FAILURE, errors=INVENTED_MISMATCH)),
        (1, dict(INVENTED_FAILURE, errors=[])),
        (
            1,
            dict(INVENTED_FAILURE, errors=["connection refused on port 1320"]),
        ),
    ],
)
def test_invented_control_requires_specific_failure(code, status):
    assert not control_passed(
        invented_result(code, status), generated_cases()[0]
    )


@given(
    st.sampled_from(
        ["carryover", "amount_after_subsection_a_increase", "1332", "1320"]
    ),
    st.integers(0, 10000),
)
@settings(deadline=None, derandomize=True, max_examples=24)
def test_invented_control_rejects_changed_mismatch(field, number):
    wrong = INVENTED_MISMATCH.replace(field, field + str(number))
    result = invented_result(1, dict(INVENTED_FAILURE, errors=[wrong]))
    assert not control_passed(result, generated_cases()[0])


@pytest.mark.parametrize("invalid", ["positive", "control"])
def test_invented_cli_rejects_invalid_verdicts(invalid, monkeypatch):
    positive = invented_result(
        0, {} if invalid == "positive" else INVENTED_PASS
    )
    failure = INVENTED_FAILURE
    if invalid == "control":
        failure = dict(failure, errors=["connection refused on port 1320"])
    negative = invented_result(1, failure)
    negative["engine_value_reported"] = True
    artifact = {
        "generated_case_count": 1,
        "validator_result": positive,
        "negative_control_result": negative,
    }
    monkeypatch.setattr(sys, "argv", ["INVENTED"])
    with patch.object(differential, "run_differential", return_value=artifact):
        assert differential.main() == 1


def invented_bisection(tree, cases, full_result, failing_half=None):
    path = tree / TEST_RELATIVE_PATH
    path.parent.mkdir(parents=True)
    attempted = []

    def invented_validate(*args, **kwargs):
        attempted.append(path.read_bytes())
        if attempted[-1] == failing_half:
            return invented_process(0, INVENTED_FAILURE)
        return invented_process(0, INVENTED_PASS)

    with patch.object(subprocess, "run", side_effect=invented_validate):
        result = differential._minimise_disagreement(
            cases,
            full_result=full_result,
            encode=Path("INVENTED_encode"),
            tree=tree,
            env={},
            deadline=float("inf"),
        )
    return result, attempted


def test_invented_bisection_keeps_full_failure(tmp_path):
    cases = generated_cases()[:2]
    full = invented_result(1, dict(INVENTED_FAILURE, errors=["INVENTED full"]))
    result, attempted = invented_bisection(tmp_path, cases, full)
    assert attempted == [generated_test_bytes((case,)) for case in cases]
    assert result["corpus_yaml"] == generated_test_bytes(cases).decode()
    assert result["validator_result"] == full
    assert "minimised_case_yaml" not in result


def test_invented_bisection_verifies_the_right_half(tmp_path):
    cases = tuple(reversed(generated_cases()[:2]))
    full = invented_result(1, dict(INVENTED_FAILURE, errors=["INVENTED full"]))
    right = generated_test_bytes(cases[1:])
    result, attempted = invented_bisection(tmp_path, cases, full, right)
    assert attempted[:2] == [generated_test_bytes(cases[:1]), right]
    assert (
        result["original_case_yaml"]
        == result["minimised_case_yaml"]
        == right.decode()
    )
    assert result["validator_result"] == invented_result(0, INVENTED_FAILURE)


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
