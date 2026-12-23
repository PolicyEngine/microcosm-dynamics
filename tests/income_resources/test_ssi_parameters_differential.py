"""Recorded Axiom differential checks; every generated input is invented.

The recorded run binds the engine executable, exact step, generator and
generated cases, including the separate zero-wage run. Each saved verdict
must agree with the encoder's stdout. Invented Git and encoder replies
exercise the command, the files it reads, the verdict checks and failure
minimisation without starting the engine.
"""

import hashlib
import json
import os
import runpy
import subprocess
import sys
import time
from dataclasses import replace
from datetime import datetime, timezone
from fractions import Fraction
from pathlib import Path
from tempfile import TemporaryDirectory, gettempdir
from types import ModuleType, SimpleNamespace
from unittest.mock import patch

import pytest
import yaml
from hypothesis import example, given, settings
from hypothesis import strategies as st

from populace_dynamics.income_resources import ssi
from populace_dynamics.income_resources.ssi import parameters as implementation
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


def recorded_run(recorded, name):
    run = recorded[name]
    # Python counts 1 == True, so compare the JSON text.
    assert json.dumps(json.loads(run["stdout"]), sort_keys=True) == json.dumps(
        run["json"], sort_keys=True
    )
    return run


def check_toolchain_note(note):
    assert (
        f"The pinned engine {PINNED_ENGINE_COMMIT} comes after the engine "
        f"commit {RULESPEC_TOOLCHAIN_ENGINE_COMMIT} "
    ) in note
    assert "diagnostic" in note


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
    assert recorded["random_seed"] == differential.RANDOM_SEED
    assert recorded["engine_commit"] == PINNED_ENGINE_COMMIT
    assert recorded["engine_executable"] == ENGINE_NAME
    assert recorded["engine_sha256"] == differential.PINNED_ENGINE_SHA256
    assert len(recorded["axiom_encode_commit"]) == 40
    assert recorded["rulespec_us_commit"] == RULESPEC_COMMIT
    assert (
        recorded["rulespec_toolchain_engine_commit"]
        == RULESPEC_TOOLCHAIN_ENGINE_COMMIT
    )
    check_toolchain_note(recorded["toolchain_note"])
    assert recorded["credential_environment_removed"] is True
    assert recorded["schema_version"] == 2
    arguments = recorded["encoder_arguments"]
    # The engine checkout's path belongs to the machine that ran the engine.
    assert Path(arguments.pop(5)).is_absolute()
    assert arguments == [
        "test",
        "--json",
        "--root",
        "rulespec-us/us",
        "--axiom-rules-engine-path",
        "statutes/42/1382f/a.test.yaml",
    ]
    assert positive_passed(
        recorded_run(recorded, "corpus_result"), len(generated_cases())
    )


def test_recorded_negative_control_reports_real_engine_value():
    recorded = json.loads(ARTIFACT_PATH.read_text())
    negative = recorded_run(recorded, "negative_control_result")
    first = generated_cases()[0]
    assert negative["generated_test_sha256"] == sha256(
        generated_test_bytes((first,), corrupt_first=True)
    )
    assert negative["case_name"] == first.name
    assert negative["expected_engine_output"] == first.expected() == 1320
    assert negative["corrupted_expected_output"] == 1332
    assert negative["engine_value_reported"] is True
    assert control_passed(negative, first)


def test_recorded_zero_wage_difference():
    recorded = json.loads(ARTIFACT_PATH.read_text())
    run = recorded_run(recorded, "documented_difference_result")
    case = differential.zero_wage_case()
    assert run["generated_test_sha256"] == sha256(
        generated_test_bytes((case,))
    )
    assert run["case_name"] == case.name
    assert run["ssi1_expected_output"] == case.expected() == 1200
    assert run["expected_engine_output"] == 1224
    assert run["engine_value_reported"] is True
    assert differential.difference_passed(run)


def invented_rates(case):
    """Describe a case's rates, or return None for any other relationship."""
    stated, cpi = case.percentage, case.cpi_percentage
    if case.basis == differential.COLABasis.CPI:
        if cpi is not None:
            return None
        return "positive" if stated > 0 else "zero"
    if stated == cpi:
        return "0 < wage = CPI" if stated > 0 else "wage = CPI = 0"
    if min(stated, cpi) == 0:
        return None
    return "0 < wage < CPI" if stated < cpi else "0 < CPI < wage"


def test_generated_cases_cover_each_branch_and_named_edges():
    cases = generated_cases()
    assert len(cases) == 251
    assert not any(
        case.basis == differential.COLABasis.WAGE
        and case.percentage == 0
        and case.cpi_percentage > 0
        for case in cases
    )
    assert {case.branch for case in cases} == {"generic", "b1", "b2"}
    names = {case.name for case in cases}
    assert len(names) == len(cases)
    # Each named case's branch, basis, rates and prior rounding loss.
    cpi, wage = differential.COLABasis.CPI, differential.COLABasis.WAGE
    assert {
        case.name.removeprefix("INVENTED_"): (
            case.branch,
            case.basis,
            invented_rates(case),
            case.annual_unrounded % 12 > 0,
        )
        for case in cases
        if not case.name.startswith("INVENTED_seeded_")
    } == {
        "carryover": ("generic", cpi, "positive", True),
        "zero": ("generic", cpi, "zero", True),
        "exact_multiple": ("generic", cpi, "positive", False),
        "wage_cpi_larger": ("generic", wage, "0 < wage < CPI", True),
        "wage_larger": ("generic", wage, "0 < CPI < wage", True),
        "wage_equal": ("generic", wage, "0 < wage = CPI", True),
        "wage_both_zero": ("generic", wage, "wage = CPI = 0", True),
        "branch_1382_b_1": ("b1", cpi, "positive", True),
        "branch_1382_b_2": ("b2", wage, "0 < wage < CPI", True),
        "branch_b1_zero": ("b1", cpi, "zero", True),
        "branch_b2_zero": ("b2", wage, "wage = CPI = 0", True),
    }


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


INVENTED_ROOT = "/INVENTED/rulespec-us/us"
INVENTED_MISMATCH = {
    "file": INVENTED_ROOT + "/statutes/42/1382f/a.test.yaml",
    "case": "INVENTED_carryover",
    "message": (
        "us:statutes/42/1382f/a#amount_after_subsection_a_increase: "
        "expected 1332, got {'kind': 'scalar', "
        "'name': 'amount_after_subsection_a_increase', "
        "'id': 'us:statutes/42/1382f/a#amount_after_subsection_a_increase', "
        "'dtype': 'decimal', 'unit': 'USD', "
        "'value': {'kind': 'decimal', 'value': '1320'}}"
    ),
}


def without(status, field):
    return {name: value for name, value in status.items() if name != field}


def invented_pass(cases):
    return {
        "success": True,
        "root": INVENTED_ROOT,
        "test_files": 1,
        "cases": cases,
        "compiled_programs": 1,
        "failures": [],
    }


INVENTED_UNRELATED = dict(
    INVENTED_MISMATCH, message="connection refused on port 1320"
)
INVENTED_OTHER_FILE = dict(
    INVENTED_MISMATCH, file=INVENTED_ROOT + "/statutes/42/1382f/b.test.yaml"
)
INVENTED_PASS = invented_pass(1)
INVENTED_FAILURE = dict(
    INVENTED_PASS, success=False, failures=[INVENTED_MISMATCH]
)
INVENTED_DIFFERENCE = dict(
    INVENTED_FAILURE,
    failures=[
        dict(
            INVENTED_MISMATCH,
            case="INVENTED_zero_wage_positive_cpi",
            message=INVENTED_MISMATCH["message"]
            .replace("1332", "1200")
            .replace("1320", "1224"),
        )
    ],
)


INVENTED_WRONG_FAILURE = dict(INVENTED_FAILURE, failures=[INVENTED_UNRELATED])
INVENTED_WARNING = "INVENTED warning\n"


def invented_process(code, status):
    return subprocess.CompletedProcess(
        ["INVENTED"], code, json.dumps(status), INVENTED_WARNING
    )


def invented_result(code, status):
    """Write out the record that such a process should leave."""
    return {
        "return_code": code,
        "stdout": json.dumps(status),
        "stderr": INVENTED_WARNING,
        "json": status,
    }


@pytest.fixture
def invented_environment(tmp_path):
    return make_invented_environment(tmp_path)


def make_invented_environment(tmp_path):
    encode = tmp_path / "INVENTED_encode"
    encode.write_bytes(b"INVENTED encode")
    encode.chmod(0o700)
    directory = tmp_path / "INVENTED_engine/target/release"
    directory.mkdir(parents=True)
    return {
        "AXIOM_ENCODE_BIN": str(encode),
        "AXIOM_RULES_ENGINE_BIN_DIR": str(directory),
        "INVENTED_API_KEY": "INVENTED_SECRET",
        "PATH": "/INVENTED/other",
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


@pytest.mark.parametrize("folder", [".", "release", "target/debug"])
def test_engine_outside_a_release_folder_refuses(
    invented_environment, tmp_path, folder
):
    """The encoder prefers target/release when that build exists."""
    directory = tmp_path / "INVENTED_other" / folder
    directory.mkdir(parents=True)
    engine = directory / ENGINE_NAME
    engine.write_bytes(b"INVENTED")
    engine.chmod(0o700)
    invented_environment["AXIOM_RULES_ENGINE_BIN_DIR"] = str(directory)
    with pytest.raises(DifferentialSetupError, match="target/release"):
        executable_paths(invented_environment)


INVENTED_ENGINE = b"INVENTED engine"


def invented_engine(invented_environment, root):
    engine = (
        Path(invented_environment["AXIOM_RULES_ENGINE_BIN_DIR"]) / ENGINE_NAME
    )
    engine.write_bytes(INVENTED_ENGINE)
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


def assert_invented_setup_refuses(root, env, message):
    with (
        patch.object(
            differential, "_commit", return_value=PINNED_ENGINE_COMMIT
        ),
        patch.object(
            differential, "generated_cases", wraps=generated_cases
        ) as generate,
        patch.object(
            differential,
            "_run_cases",
            side_effect=AssertionError("encoder started"),
        ) as run_cases,
    ):
        with pytest.raises(DifferentialSetupError, match=message):
            differential.run_differential(capture_root=root, environ=env)
        generate.assert_not_called()
        run_cases.assert_not_called()
    assert not (root / ARTIFACT_PATH.name).exists()


@given(st.binary(max_size=100))
@example(b"older build")
@settings(deadline=None, derandomize=True, max_examples=12)
def test_invented_stale_engine_refuses(suffix):
    with TemporaryDirectory() as directory:
        root = Path(directory)
        env = make_invented_environment(root)
        engine = invented_engine(env, root)
        engine.write_bytes(b"INVENTED stale engine " + suffix)
        assert_invented_setup_refuses(root, env, "engine build")


@given(st.binary(max_size=100))
@example(b"older SSI1")
@settings(deadline=None, derandomize=True, max_examples=12)
def test_invented_stale_implementation_refuses(suffix):
    with TemporaryDirectory() as directory:
        root = Path(directory)
        env = make_invented_environment(root)
        engine = invented_engine(env, root)
        installed = root / "INVENTED_parameters.py"
        installed.write_bytes(b"INVENTED installed source " + suffix)
        with (
            patch.object(implementation, "__file__", str(installed)),
            patch.object(
                differential,
                "PINNED_ENGINE_SHA256",
                sha256(engine.read_bytes()),
                create=True,
            ),
        ):
            assert_invented_setup_refuses(root, env, "Installed SSI1")
        with (
            patch.object(
                differential, "SOURCE", differential.SOURCE + b"#" + suffix
            ),
            patch.object(
                differential,
                "PINNED_ENGINE_SHA256",
                sha256(engine.read_bytes()),
            ),
        ):
            assert_invented_setup_refuses(root, env, "SSI1 changed")


def test_invented_stale_bytecode_never_supplies_the_step(monkeypatch):
    """The import may come from a cache, so the script compiles the source.

    The invented stale module reports the checkout's path and ignores every
    increase. The checked step raises an invented $1,200 by 2 percent.
    """
    stale = ModuleType(implementation.__name__)
    vars(stale).update(vars(implementation))
    stale.statutory_step = lambda amount, cola: amount
    monkeypatch.setattr(ssi, "parameters", stale)
    name = differential.statutory_step.__module__
    monkeypatch.setitem(sys.modules, name, sys.modules[name])
    script = runpy.run_path(str(SCRIPT_PATH), run_name="INVENTED_script")
    assert script["implementation"] is stale
    assert script["SOURCE"] == PARAMETERS_PATH.read_bytes()
    case = script["InventedCase"](
        "INVENTED_small_wage",
        "generic",
        Fraction(1200),
        Fraction(1, 20),
        script["COLABasis"].WAGE,
        Fraction(2),
    )
    assert case.expected() == 1224


INVENTED_ENCODE_COMMIT = "a" * 40


def invented_machine(root, environment, replies):
    """Answer Git and the encoder, and note what each encoder run reads.

    Each expected folder, command and variable is built here from the
    invented paths. The files are read during the run, because the script
    rewrites the cases between runs and deletes the tree at the end.
    """
    root = root.resolve()
    checkout = root / "INVENTED_engine"
    release = str(checkout / "target/release")
    git = {
        ("git", "-C", folder, "rev-parse", "HEAD"): commit
        for folder, commit in (
            (release, PINNED_ENGINE_COMMIT),
            (str(root), INVENTED_ENCODE_COMMIT),
        )
    }
    encoder = [
        str(root / "INVENTED_encode"),
        "test",
        "--json",
        "--root",
        "rulespec-us/us",
        "--axiom-rules-engine-path",
        str(checkout),
        "statutes/42/1382f/a.test.yaml",
    ]
    variables = {
        "AXIOM_ENCODE_BIN": environment["AXIOM_ENCODE_BIN"],
        "AXIOM_RULES_ENGINE_BIN_DIR": release,
        "PATH": release + os.pathsep + "/INVENTED/other",
    }
    replies = iter(replies)
    noted = []

    def invented_run(command, *, env, timeout=None, cwd=None, **kwargs):
        assert env == variables
        if tuple(command) in git:
            # A hung Git lookup must not hold up the run.
            assert timeout == 20
            return subprocess.CompletedProcess(
                command, 0, git[tuple(command)] + "\n", ""
            )
        assert command == encoder
        # The encoder refuses a scratch tree inside another repository.
        assert cwd.resolve().parent == Path(gettempdir()).resolve()
        folder = cwd / "rulespec-us/us/statutes/42/1382f"
        assert (folder / "a.yaml").read_bytes() == pinned_module_bytes()
        noted.append(
            SimpleNamespace(
                cases=(folder / "a.test.yaml").read_bytes(),
                scratch=cwd,
                timeout=timeout,
            )
        )
        return next(replies)

    return encoder, noted, invented_run


@pytest.mark.parametrize(
    "success,counted,reported",
    [(True, 2, True), (False, 2, True), (True, 1, True), (True, 2, False)],
)
def test_invented_engine_identity_binds_the_run(
    invented_environment, tmp_path, monkeypatch, success, counted, reported
):
    """The saved record names what ran, what it read and what it answered."""
    engine = invented_engine(invented_environment, tmp_path).resolve()
    monkeypatch.chdir(tmp_path)
    cases = generated_cases()[:2]
    monkeypatch.setattr(differential, "generated_cases", lambda: cases)
    monkeypatch.setattr(
        differential, "PINNED_ENGINE_SHA256", sha256(INVENTED_ENGINE)
    )
    invented_environment["AXIOM_RULES_ENGINE_BIN_DIR"] = str(
        engine.parent.relative_to(tmp_path.resolve())
    )
    corpus = dict(invented_pass(counted), success=success)
    control = INVENTED_FAILURE if reported else INVENTED_WRONG_FAILURE
    difference = INVENTED_DIFFERENCE if reported else INVENTED_WRONG_FAILURE
    replies = [
        invented_process(0, corpus),
        invented_process(1, control),
        invented_process(1, difference),
    ]
    written = [
        generated_test_bytes(cases),
        generated_test_bytes(cases[:1], corrupt_first=True),
        generated_test_bytes((differential.zero_wage_case(),)),
    ]
    digests = [sha256(data) for data in written]
    passed = success and counted == len(cases)
    if not passed:
        replies.extend([invented_process(0, INVENTED_PASS)] * 2)
        written.extend(generated_test_bytes((case,)) for case in cases)
    encoder, noted, invented_run = invented_machine(
        tmp_path, invented_environment, replies
    )
    began = datetime.now(timezone.utc)
    with patch.object(subprocess, "run", side_effect=invented_run):
        record = differential.run_differential(
            capture_root=tmp_path, environ=invented_environment
        )
    assert [run.cases for run in noted] == written
    assert not any(run.scratch.exists() for run in noted)
    saved = json.loads((tmp_path / ARTIFACT_PATH.name).read_text())
    assert saved == record
    generated = datetime.fromisoformat(saved.pop("generated_utc"))
    assert began <= generated <= datetime.now(timezone.utc)
    check_toolchain_note(saved.pop("toolchain_note"))
    if not passed:
        # Neither half failed, so the whole corpus stays the witness.
        assert "neither half" in saved["disagreement"].pop("method")
        assert saved.pop("disagreement") == {
            "corpus_yaml": written[0].decode(),
            "encoder_result": invented_result(0, corpus),
        }
    expected = {
        "schema_version": 2,
        "rulespec_us_commit": RULESPEC_COMMIT,
        "rulespec_module_sha256": MODULE_SHA256,
        "parameters_sha256": sha256(PARAMETERS_PATH.read_bytes()),
        "generator_sha256": sha256(SCRIPT_PATH.read_bytes()),
        "generated_test_sha256": digests[0],
        "generated_case_count": 2,
        "random_seed": differential.RANDOM_SEED,
        "random_case_count": RANDOM_CASE_COUNT,
        "engine_commit": PINNED_ENGINE_COMMIT,
        "engine_executable": "axiom-rules-engine",
        "engine_sha256": sha256(INVENTED_ENGINE),
        "axiom_encode_commit": INVENTED_ENCODE_COMMIT,
        "rulespec_toolchain_engine_commit": RULESPEC_TOOLCHAIN_ENGINE_COMMIT,
        "credential_environment_removed": True,
        "encoder_arguments": encoder[1:],
        "corpus_result": invented_result(0, corpus),
        "negative_control_result": {
            **invented_result(1, control),
            "case_name": "INVENTED_carryover",
            "generated_test_sha256": digests[1],
            "corrupted_expected_output": 1332,
            "expected_engine_output": 1320,
            "engine_value_reported": reported,
        },
        "documented_difference_result": {
            **invented_result(1, difference),
            "case_name": "INVENTED_zero_wage_positive_cpi",
            "generated_test_sha256": digests[2],
            "ssi1_expected_output": 1200,
            "expected_engine_output": 1224,
            "engine_value_reported": reported,
        },
    }
    # Python counts 1 == True, so compare the JSON text.
    assert json.dumps(saved, sort_keys=True) == json.dumps(
        expected, sort_keys=True
    )


def test_invented_timeout_keeps_all_three_runs(
    invented_environment, tmp_path, monkeypatch
):
    """The encoder runs share nine minutes, and bisection can use them up."""
    invented_engine(invented_environment, tmp_path)
    monkeypatch.setattr(
        differential, "PINNED_ENGINE_SHA256", sha256(INVENTED_ENGINE)
    )
    clock = [1000]
    monkeypatch.setattr(
        differential, "time", SimpleNamespace(monotonic=lambda: clock[0])
    )

    def slow_replies():
        for status in (
            INVENTED_WRONG_FAILURE,
            INVENTED_FAILURE,
            INVENTED_DIFFERENCE,
        ):
            clock[0] += 180
            yield invented_process(1, status)

    _, noted, invented_run = invented_machine(
        tmp_path, invented_environment, slow_replies()
    )
    with patch.object(subprocess, "run", side_effect=invented_run):
        with pytest.raises(TimeoutError, match="nine-minute"):
            differential.run_differential(
                capture_root=tmp_path, environ=invented_environment
            )
    assert [run.timeout for run in noted] == [540, 360, 180]
    saved = json.loads((tmp_path / ARTIFACT_PATH.name).read_text())
    assert saved["corpus_result"]["json"] == INVENTED_WRONG_FAILURE
    assert saved["negative_control_result"]["engine_value_reported"] is True
    assert (
        saved["documented_difference_result"]["engine_value_reported"] is True
    )
    assert "disagreement" not in saved


@pytest.mark.parametrize("code", [0, 1])
def test_commit_is_git_reply_or_an_error(tmp_path, code):
    """A real process prints an invented commit, then succeeds or fails."""
    git = tmp_path / "git"
    git.write_text(f"#!/bin/sh\necho INVENTED_commit\nexit {code}\n")
    git.chmod(0o700)
    env = {"PATH": str(tmp_path)}
    if code:
        with pytest.raises(subprocess.CalledProcessError):
            differential._commit(tmp_path, env)
    else:
        assert differential._commit(tmp_path, env) == "INVENTED_commit"


@pytest.mark.parametrize(
    "text,parsed", [('{"cases": 1}', {"cases": 1}), ("INVENTED crash", None)]
)
def test_encoder_reply_is_recorded_as_printed(tmp_path, text, parsed):
    """A real process shows which folder, variables and streams it gets."""
    program = 'pwd -P >&2; echo "$INVENTED_TEXT"; exit 3'
    record = differential._run_cases(
        ["/bin/sh", "-c", program],
        tmp_path,
        {"INVENTED_TEXT": text},
        time.monotonic() + 60,
    )
    assert record == {
        "return_code": 3,
        "stdout": text + "\n",
        "stderr": f"{tmp_path.resolve()}\n",
        "json": parsed,
    }


@pytest.mark.parametrize(
    "code,status",
    [
        (1, INVENTED_PASS),
        (2, INVENTED_PASS),
        (-9, INVENTED_PASS),
        (0, None),
        (0, {}),
        (0, without(INVENTED_PASS, "success")),
        (0, without(INVENTED_PASS, "test_files")),
        (0, without(INVENTED_PASS, "cases")),
        (0, without(INVENTED_PASS, "compiled_programs")),
        (0, without(INVENTED_PASS, "failures")),
        (0, dict(INVENTED_PASS, success=False)),
        (0, dict(INVENTED_PASS, success=1)),
        (0, dict(INVENTED_PASS, failures="")),
        (0, dict(INVENTED_PASS, failures=["INVENTED failure"])),
        (0, dict(INVENTED_PASS, test_files=2)),
        (0, dict(INVENTED_PASS, test_files=True)),
        (0, dict(INVENTED_PASS, cases=True)),
        (0, dict(INVENTED_PASS, compiled_programs=0)),
        (0, dict(INVENTED_PASS, compiled_programs=2)),
        (0, dict(INVENTED_PASS, compiled_programs=True)),
    ],
)
def test_invented_positive_requires_clean_pass(code, status):
    assert not positive_passed(invented_result(code, status), 1)


@given(st.integers(0, 300), st.integers(1, 300))
@example(251, 251)
@example(250, 251)
@settings(deadline=None, derandomize=True, max_examples=24)
def test_invented_positive_requires_every_written_case(counted, written):
    run = invented_result(0, invented_pass(counted))
    assert positive_passed(run, written) == (counted == written)


@pytest.mark.parametrize(
    "code,status",
    [
        (None, INVENTED_FAILURE),
        (0, INVENTED_FAILURE),
        (2, INVENTED_FAILURE),
        (-9, INVENTED_FAILURE),
        (1, None),
        (1, {}),
        (1, dict(INVENTED_FAILURE, success=True)),
        (1, dict(INVENTED_FAILURE, success=0)),
        (1, dict(INVENTED_FAILURE, failures=INVENTED_MISMATCH)),
        (1, dict(INVENTED_FAILURE, failures=[])),
        (1, dict(INVENTED_FAILURE, failures=[INVENTED_MISMATCH] * 2)),
        (1, dict(INVENTED_FAILURE, failures=[INVENTED_UNRELATED])),
        (1, dict(INVENTED_FAILURE, failures=[INVENTED_OTHER_FILE])),
        (1, dict(INVENTED_FAILURE, test_files=2)),
        (1, dict(INVENTED_FAILURE, cases=0)),
        (1, dict(INVENTED_FAILURE, cases=2)),
        (1, dict(INVENTED_FAILURE, cases=True)),
        (1, dict(INVENTED_FAILURE, compiled_programs=0)),
        (1, dict(INVENTED_FAILURE, compiled_programs=True)),
        (1, dict(INVENTED_FAILURE, root="/INVENTED/elsewhere")),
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
    wrong = {
        name: text.replace(field, field + str(number))
        for name, text in INVENTED_MISMATCH.items()
    }
    result = invented_result(1, dict(INVENTED_FAILURE, failures=[wrong]))
    assert not control_passed(result, generated_cases()[0])


@pytest.mark.parametrize("code", [False, True])
def test_invented_boolean_exit_refuses(code):
    if code:
        assert not control_passed(
            invented_result(code, INVENTED_FAILURE), generated_cases()[0]
        )
    else:
        assert not positive_passed(invented_result(code, INVENTED_PASS), 1)


@pytest.mark.parametrize(
    "name,code,status",
    [
        ("corpus_result", 0, INVENTED_PASS),
        ("negative_control_result", 1, INVENTED_FAILURE),
        ("documented_difference_result", 1, INVENTED_DIFFERENCE),
    ],
)
@given(reason=st.text())
@example(reason="unrelated failure")
@settings(deadline=None, derandomize=True, max_examples=12)
def test_invented_contradictory_stdout_refuses(name, code, status, reason):
    run = invented_result(code, status)
    assert recorded_run({name: run}, name) == run
    for field, kind in (("success", int), ("test_files", bool)):
        retyped = dict(status, **{field: kind(status[field])})
        assert retyped == status
        with pytest.raises(AssertionError):
            recorded_run({name: dict(run, stdout=json.dumps(retyped))}, name)
    run["stdout"] = json.dumps({"failures": [reason]})
    with pytest.raises(AssertionError):
        recorded_run({name: run}, name)


@given(st.integers())
@example(1224)
@example(1200)
@settings(deadline=None, derandomize=True, max_examples=24)
def test_invented_difference_requires_exact_mismatch(reported):
    failure = dict(INVENTED_DIFFERENCE["failures"][0])
    failure["message"] = failure["message"].replace("1224", str(reported))
    for failures in ([failure], [failure, INVENTED_UNRELATED]):
        run = invented_result(1, dict(INVENTED_DIFFERENCE, failures=failures))
        assert differential.difference_passed(run) == (
            reported == 1224 and len(failures) == 1
        )


class InventedDigest:
    """Give the invented engine the pinned build's digest, and no other."""

    real = staticmethod(hashlib.sha256)

    def __init__(self, data=b""):
        self.data = data

    def update(self, block):
        self.data += block

    def hexdigest(self):
        if self.data == INVENTED_ENGINE:
            return differential.PINNED_ENGINE_SHA256
        return self.real(self.data).hexdigest()


@pytest.mark.parametrize("passed", [True, False])
def test_invented_command_line_run(
    invented_environment, tmp_path, monkeypatch, passed
):
    """Start the script as the shell does, and read each file it writes."""
    invented_engine(invented_environment, tmp_path)
    reference = differential.InventedCase(
        "INVENTED_zero_wage_positive_cpi",
        "generic",
        Fraction(1200),
        Fraction(0),
        differential.COLABasis.WAGE,
        Fraction(2),
    )
    assert differential.zero_wage_case() == reference
    assert reference.expected() == 1200
    difference = INVENTED_DIFFERENCE if passed else INVENTED_FAILURE
    _, noted, invented_run = invented_machine(
        tmp_path,
        invented_environment,
        [
            invented_process(0, invented_pass(251)),
            invented_process(1, INVENTED_FAILURE),
            invented_process(1, difference),
        ],
    )
    name = differential.statutory_step.__module__
    monkeypatch.setitem(sys.modules, name, sys.modules[name])
    monkeypatch.setattr(hashlib, "sha256", InventedDigest)
    monkeypatch.setattr(
        sys, "argv", ["INVENTED", "--capture-root", str(tmp_path)]
    )
    with (
        patch.dict(os.environ, invented_environment, clear=True),
        patch.object(subprocess, "run", side_effect=invented_run),
        pytest.raises(SystemExit) as stopped,
    ):
        runpy.run_path(str(SCRIPT_PATH), run_name="__main__")
    assert stopped.value.code == (0 if passed else 1)
    assert [run.cases for run in noted] == [
        generated_test_bytes(),
        generated_test_bytes(generated_cases()[:1], corrupt_first=True),
        generated_test_bytes((reference,)),
    ]
    saved = json.loads((tmp_path / ARTIFACT_PATH.name).read_text())
    assert (
        saved["documented_difference_result"]["engine_value_reported"]
        is passed
    )


@pytest.mark.parametrize("basis", list(implementation.COLABasis))
def test_invented_case_refuses_the_installed_basis(basis):
    """The two classes compare equal, so only their type tells them apart."""
    own = differential.COLABasis(basis.value)
    assert own == basis and type(own) is not type(basis)
    cpi = None if own == differential.COLABasis.CPI else Fraction(2)
    case = differential.InventedCase(
        "INVENTED_basis", "generic", Fraction(1200), Fraction(2), own, cpi
    )
    assert case.expected() == 1224
    with pytest.raises(ValueError, match="^INVALID_BASIS: "):
        replace(case, basis=basis).expected()


@pytest.mark.parametrize(
    "invalid", [None, "positive", "count", "control", "difference"]
)
def test_invented_cli_rejects_invalid_verdicts(invalid, monkeypatch, capsys):
    written = 251
    status = invented_pass(written - 1 if invalid == "count" else written)
    positive = invented_result(0, {} if invalid == "positive" else status)
    failure = INVENTED_FAILURE
    if invalid == "control":
        failure = INVENTED_WRONG_FAILURE
    negative = invented_result(1, failure)
    negative["engine_value_reported"] = True
    difference = invented_result(
        1, INVENTED_FAILURE if invalid == "difference" else INVENTED_DIFFERENCE
    )
    difference["engine_value_reported"] = True
    artifact = {
        "documented_difference_result": difference,
        "generated_case_count": written,
        "corpus_result": positive,
        "negative_control_result": negative,
    }
    monkeypatch.setattr(sys, "argv", ["INVENTED"])
    with patch.object(
        differential, "run_differential", return_value=artifact
    ) as run:
        assert differential.main() == (0 if invalid is None else 1)
    run.assert_called_once_with(capture_root=ARTIFACT_PATH.parent)
    assert json.loads(capsys.readouterr().out) == {
        "generated_case_count": written,
        "positive_passed": invalid not in ("positive", "count"),
        "negative_control_passed": invalid != "control",
        "documented_difference_passed": invalid != "difference",
    }


@pytest.mark.parametrize(
    "error",
    [
        subprocess.CalledProcessError(128, ["INVENTED"]),
        subprocess.TimeoutExpired(["INVENTED"], 20),
        TimeoutError("INVENTED"),
    ],
)
def test_invented_cli_reports_an_unfinished_run(error, monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["INVENTED"])
    with patch.object(differential, "run_differential", side_effect=error):
        with pytest.raises(SystemExit) as stopped:
            differential.main()
    assert stopped.value.code == 2
    printed = capsys.readouterr()
    assert printed.out == "" and str(error) in printed.err


def invented_bisection(tree, cases, full_result, answers):
    """Bisect with an encoder that passes any file not in ``answers``."""
    path = tree / TEST_RELATIVE_PATH
    path.parent.mkdir(parents=True)
    attempted = []

    def invented_run(*args, **kwargs):
        attempted.append(path.read_bytes())
        written = len(yaml.safe_load(attempted[-1]))
        return invented_process(
            *answers.get(attempted[-1], (0, invented_pass(written)))
        )

    with patch.object(subprocess, "run", side_effect=invented_run):
        result = differential._minimise_disagreement(
            cases,
            full_result=full_result,
            command=["INVENTED_encode"],
            tree=tree,
            env={},
            deadline=float("inf"),
        )
    return result, attempted


def test_invented_bisection_keeps_full_failure(tmp_path):
    cases = generated_cases()[:2]
    full = invented_result(1, dict(INVENTED_FAILURE, cases=2))
    result, attempted = invented_bisection(tmp_path, cases, full, {})
    assert attempted == [generated_test_bytes((case,)) for case in cases]
    assert result["corpus_yaml"] == generated_test_bytes(cases).decode()
    assert result["encoder_result"] == full
    assert "minimised_case_yaml" not in result


@pytest.mark.parametrize("position", range(4))
def test_invented_bisection_finds_the_failing_case(tmp_path, position):
    cases = generated_cases()[:4]
    full = invented_result(1, dict(INVENTED_FAILURE, cases=4))
    halves = [generated_test_bytes(half) for half in (cases[:2], cases[2:])]
    singles = [generated_test_bytes((case,)) for case in cases]
    side = position // 2
    result, attempted = invented_bisection(
        tmp_path,
        cases,
        full,
        {
            halves[side]: (1, dict(INVENTED_FAILURE, cases=2)),
            singles[position]: (1, INVENTED_FAILURE),
        },
    )
    tried = halves[: side + 1] + singles[2 * side : position + 1]
    assert attempted[: len(tried)] == tried
    assert (
        result["original_case_yaml"]
        == result["minimised_case_yaml"]
        == singles[position].decode()
    )
    assert result["encoder_result"] == invented_result(1, INVENTED_FAILURE)


def test_invented_bisection_counts_every_case_in_a_half(tmp_path):
    """Two passing cases clear the left pair. One doesn't clear the right."""
    cases = generated_cases()[:4]
    full = invented_result(1, dict(INVENTED_FAILURE, cases=4))
    right = generated_test_bytes(cases[2:])
    result, attempted = invented_bisection(
        tmp_path, cases, full, {right: (0, invented_pass(1))}
    )
    assert attempted == [
        generated_test_bytes(cases[:2]),
        right,
        generated_test_bytes(cases[2:3]),
        generated_test_bytes(cases[3:]),
    ]
    assert result["corpus_yaml"] == right.decode()
    assert result["encoder_result"] == invented_result(0, invented_pass(1))


def test_invented_failure_shrinks_to_smaller_amounts(tmp_path):
    """Keep each smaller amount that still fails, with its own reply."""
    case = differential.InventedCase(
        "INVENTED_shrunk",
        "generic",
        Fraction(1207),
        Fraction(1),
        differential.COLABasis.WAGE,
        Fraction(8),
    )
    cent = Fraction(1, 100)
    twelve = replace(case, annual_unrounded=Fraction(12))
    smallest = replace(twelve, cpi_percentage=cent)
    first, last = (
        (1, dict(INVENTED_FAILURE, failures=[f"INVENTED {name}"]))
        for name in ("first", "last")
    )
    result, attempted = invented_bisection(
        tmp_path,
        (case,),
        invented_result(1, INVENTED_FAILURE),
        {
            generated_test_bytes((twelve,)): first,
            generated_test_bytes((smallest,)): last,
        },
    )
    # 0, 0.01, 1 and 12 are tried only while below the current value.
    assert attempted == [
        generated_test_bytes((tried,))
        for tried in (
            replace(case, annual_unrounded=Fraction(0)),
            replace(case, annual_unrounded=cent),
            replace(case, annual_unrounded=Fraction(1)),
            twelve,
            replace(twelve, percentage=Fraction(0)),
            replace(twelve, percentage=cent),
            replace(twelve, cpi_percentage=Fraction(0)),
            smallest,
        )
    ]
    assert "shrinking" in result.pop("method")
    assert result == {
        "original_case_yaml": generated_test_bytes((case,)).decode(),
        "minimised_case_yaml": generated_test_bytes((smallest,)).decode(),
        "encoder_result": invented_result(*last),
    }


def test_engine_environment_removes_credentials_and_prepends_engine():
    environment = engine_environment(
        {
            "PATH": "/INVENTED/other",
            "OPENAI_API_KEY": "INVENTED_SECRET",
            "ANTHROPIC_API_KEY": "INVENTED_SECRET",
            "AXIOM_APIKEY": "INVENTED_SECRET",
            "INVENTED_TOKEN": "INVENTED_SECRET",
            "invented_token_in_lower_case": "INVENTED_SECRET",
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
