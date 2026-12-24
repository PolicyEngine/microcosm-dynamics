"""Execute the captured 1382f(a) module on invented SSI1 step inputs.

This copies RuleSpec unchanged and generates only its companion test cases.
Expected annual amounts come from SSI1's exact statutory step. Agreement is
diagnostic: it does not certify the independent encoding. The recorded hashes
bind both implementations, this generator, the pinned engine executable,
and all generated cases. Before case generation the engine must match its
pinned commit and build digest, and the installed SSI1 must match the
checkout byte for byte. The script compiles the checkout's source itself, so
Python's bytecode cache never supplies the step it records. CI reads the
recorded artifact without requiring Axiom or access to its repositories.

Run with AXIOM_ENCODE_BIN and AXIOM_RULES_ENGINE_BIN_DIR explicitly set. The
second must be the target/release folder of an engine checkout. The encoder's
test command compiles the module and runs its companion cases on the real
engine, with no paid API calls. It does not validate the module. Environment
variables whose names contain KEY, TOKEN or SECRET never reach it.

The 251 cases exclude a zero wage increase with positive CPI. Under
42 U.S.C. 1382f(a), the adjustment applies when Title II benefits increase.
A zero wage increase leaves those benefits unchanged, so SSI1 keeps $1,200
even with 2% CPI. A separate run checks whether RuleSpec reports $1,224.

Success requires exit 0 and a clean JSON pass that counts every case in the
corpus. The corrupted control and the separate zero-wage run must each exit 1,
count one case and report the exact mismatch as the only failure. All three
runs must count one test file and one compiled program. Bisection retains a
witnessed failure even when it needs a whole group of cases.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import random
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from fractions import Fraction
from pathlib import Path
from types import ModuleType
from typing import Any

from populace_dynamics.income_resources.ssi import parameters as implementation

REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
CAPTURE_ROOT = (
    REPOSITORY_ROOT / "data/external/snapshots/income_resources_ssi1_v1"
)
PARAMETERS_PATH = (
    REPOSITORY_ROOT
    / "src/populace_dynamics/income_resources/ssi/parameters.py"
)


def _compiled(source: bytes) -> ModuleType:
    """Run SSI1's source bytes beside its package, without the cache."""
    checked = ModuleType(f"{implementation.__package__}._checked_ssi1")
    checked.__package__ = implementation.__package__
    checked.__file__ = str(PARAMETERS_PATH)
    # Dataclasses look up the module that defines them by name.
    sys.modules[checked.__name__] = checked
    code = compile(source, checked.__file__, "exec", dont_inherit=True)
    exec(code, vars(checked))
    return checked


SOURCE = PARAMETERS_PATH.read_bytes()
_checked = _compiled(SOURCE)
COLABasis = _checked.COLABasis
COLAStep = _checked.COLAStep
annual_amount = _checked.annual_amount
statutory_step = _checked.statutory_step
MODULE_NAME = "rulespec_1382f_a.yaml"
MODULE_SHA256 = (
    "502268310fe317b035772003201f91a2006fab334630e90ead5b2cc591433048"
)
RULESPEC_COMMIT = "fe62a527af2315170d653c413345e27834a5d221"
RULESPEC_TOOLCHAIN_ENGINE_COMMIT = "89571cc2a938707fd60a5489b951135345697296"
PINNED_ENGINE_COMMIT = "363c6a6c56f7ad130996b63f7a09cfd4c3d9b021"
# Checked 2026-12-23. This executable dates from 2026-12-21T16:55:10Z. Its
# checkout is clean and has only ever pointed at PINNED_ENGINE_COMMIT, and
# no tracked file there is newer than the executable.
PINNED_ENGINE_SHA256 = (
    "db64f65ee4a064081701b7c9a3bd0bb8707643bb31061fbb65d24cecf7141903"
)
ENGINE_NAME = "axiom-rules-engine"
DOCUMENTED_ENGINE_OUTPUT = 1224
RANDOM_SEED = 1382
RANDOM_CASE_COUNT = 240
PREFIX = "us:statutes/42/1382f/a#"
RULESPEC_ROOT = Path("rulespec-us/us")
MODULE_RELATIVE_PATH = RULESPEC_ROOT / "statutes/42/1382f/a.yaml"
TEST_RELATIVE_PATH = RULESPEC_ROOT / "statutes/42/1382f/a.test.yaml"


class DifferentialSetupError(ValueError):
    """An explicit executable path or pinned input is unavailable."""


@dataclass(frozen=True)
class InventedCase:
    """A valid, invented exact-arithmetic input to one statutory branch.

    Take ``basis`` from this script's COLABasis. The installed package has
    its own class, which compares equal, but the compiled step refuses it.
    """

    name: str
    branch: str
    annual_unrounded: Fraction
    percentage: Fraction
    basis: COLABasis
    cpi_percentage: Fraction | None

    def expected(self) -> int:
        """Obtain each case's sole asserted output from SSI1 itself."""
        return statutory_step(
            annual_amount(self.annual_unrounded),
            COLAStep(
                effective_year=2025,
                percentage=self.percentage,
                basis=self.basis,
                cpi_percentage=self.cpi_percentage,
            ),
        ).annual_rounded


def generated_cases() -> tuple[InventedCase, ...]:
    """Return a deterministic corpus, including named branch/basis edges."""
    special = (
        ("carryover", "generic", "1207", "10", COLABasis.CPI, None),
        ("zero", "generic", "1207.19", "0", COLABasis.CPI, None),
        ("exact_multiple", "generic", "1200", "10", COLABasis.CPI, None),
        ("wage_cpi_larger", "generic", "1207", "5", COLABasis.WAGE, "8"),
        ("wage_larger", "generic", "1207", "8", COLABasis.WAGE, "5"),
        ("wage_equal", "generic", "1207", "8", COLABasis.WAGE, "8"),
        ("wage_both_zero", "generic", "1207", "0", COLABasis.WAGE, "0"),
        ("branch_1382_b_1", "b1", "1207", "10", COLABasis.CPI, None),
        ("branch_1382_b_2", "b2", "1811", "5", COLABasis.WAGE, "8"),
        ("branch_b1_zero", "b1", "1207", "0", COLABasis.CPI, None),
        ("branch_b2_zero", "b2", "1811", "0", COLABasis.WAGE, "0"),
    )
    cases = [
        InventedCase(
            "INVENTED_" + name,
            branch,
            Fraction(amount),
            Fraction(percentage),
            basis,
            None if cpi is None else Fraction(cpi),
        )
        for name, branch, amount, percentage, basis, cpi in special
    ]
    rng = random.Random(RANDOM_SEED)
    for index in range(RANDOM_CASE_COUNT):
        basis = COLABasis.CPI if index % 2 == 0 else COLABasis.WAGE
        cases.append(
            InventedCase(
                name=f"INVENTED_seeded_{index:03}",
                branch=("generic", "b1", "b2")[index % 3],
                annual_unrounded=Fraction(rng.randrange(0, 6000001), 100),
                percentage=Fraction(rng.randrange(0, 2501), 100),
                basis=basis,
                cpi_percentage=(
                    None
                    if basis == COLABasis.CPI
                    else Fraction(rng.randrange(0, 2501), 100)
                ),
            )
        )
    return tuple(cases)


def zero_wage_case() -> InventedCase:
    """Keep the documented difference outside the agreement corpus."""
    return InventedCase(
        "INVENTED_zero_wage_positive_cpi",
        "generic",
        Fraction(1200),
        Fraction(0),
        COLABasis.WAGE,
        Fraction(2),
    )


def _decimal(value: Fraction | int | bool) -> str:
    """Serialize terminating exact fractions without binary float coercion."""
    if isinstance(value, bool):
        return "true" if value else "false"
    value = Fraction(value)
    denominator = value.denominator
    places = 0
    for factor in (2, 5):
        exponent = 0
        while denominator % factor == 0:
            denominator //= factor
            exponent += 1
        places = max(places, exponent)
    if denominator != 1:
        raise DifferentialSetupError("nonterminating generated decimal")
    scaled = abs(value.numerator) * 10**places // value.denominator
    digits = str(scaled).rjust(places + 1, "0")
    sign = "-" if value < 0 else ""
    if not places:
        return sign + digits
    return sign + digits[:-places] + "." + digits[-places:]


def output_name(case: InventedCase) -> str:
    """Select the actual generic or section-specific captured rule."""
    if case.branch == "generic":
        return "amount_after_subsection_a_increase"
    return (
        "amount_determined_under_section_1382f_for_section_1382_"
        + {"b1": "b_1", "b2": "b_2"}[case.branch]
    )


def _inputs(case: InventedCase) -> dict[str, Fraction | int | bool]:
    if case.branch == "generic":
        rounded_name = "dollar_amount_in_effect_for_month"
        unrounded_name = (
            "unrounded_dollar_amount_that_would_have_been_in_effect_for_"
            "month_but_for_prior_rounding"
        )
    else:
        section = {"b1": "b_1", "b2": "b_2"}[case.branch]
        rounded_name = (
            f"section_1382_{section}_dollar_amount_in_effect_for_month"
        )
        unrounded_name = (
            f"unrounded_section_1382_{section}_dollar_amount_that_would_"
            "have_been_in_effect_for_month_but_for_prior_rounding"
        )
    values: dict[str, Fraction | int | bool] = {
        rounded_name: annual_amount(case.annual_unrounded).annual_rounded,
        unrounded_name: case.annual_unrounded,
        "subchapter_ii_benefit_increase_percentage_for_month": (
            case.percentage / 100
        ),
        "subchapter_ii_increase_was_determined_on_wage_increase_percentage": (
            case.basis == COLABasis.WAGE
        ),
        "cpi_basis_subchapter_ii_increase_percentage_for_month": (
            Fraction(0)
            if case.cpi_percentage is None
            else case.cpi_percentage / 100
        ),
    }
    if case.branch != "generic":
        # Distinct generic inputs catch accidental reuse across legal branches.
        values["dollar_amount_in_effect_for_month"] = 120
        values[
            "unrounded_dollar_amount_that_would_have_been_in_effect_for_"
            "month_but_for_prior_rounding"
        ] = 121
    return values


def generated_test_bytes(
    cases: tuple[InventedCase, ...] | None = None,
    *,
    corrupt_first: bool = False,
) -> bytes:
    """Render companion YAML, never modifying the captured RuleSpec module."""
    selected = generated_cases() if cases is None else cases
    lines = []
    for index, case in enumerate(selected):
        lines.extend([f"- name: {case.name}", "  period: 2026-01", "  input:"])
        for name, value in _inputs(case).items():
            lines.append(f"    {PREFIX}input.{name}: {_decimal(value)}")
        expected = case.expected() + (
            12 if corrupt_first and index == 0 else 0
        )
        lines.extend(
            ["  output:", f"    {PREFIX}{output_name(case)}: {expected}"]
        )
    return ("\n".join(lines) + "\n").encode("utf-8")


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _engine_sha256(engine: Path) -> str:
    digest = hashlib.sha256()
    with engine.open("rb") as executable:
        while block := executable.read(65536):
            digest.update(block)
    return digest.hexdigest()


def pinned_module_bytes(capture_root: Path = CAPTURE_ROOT) -> bytes:
    """Refuse changed bytes before giving the module to the encoder."""
    data = (capture_root / MODULE_NAME).read_bytes()
    if len(data) != 9640 or sha256(data) != MODULE_SHA256:
        raise DifferentialSetupError("captured rulespec module bytes changed")
    return data


def engine_environment(
    environ: dict[str, str], engine_dir: Path
) -> dict[str, str]:
    """Put the engine first on PATH and omit variables by name.

    Omit each variable whose name contains KEY, TOKEN or SECRET, ignoring
    case. Keep every other variable, even one that holds a credential.
    """
    clean = {
        name: value
        for name, value in environ.items()
        if not any(part in name.upper() for part in ("KEY", "TOKEN", "SECRET"))
    }
    clean["PATH"] = str(engine_dir) + os.pathsep + environ.get("PATH", "")
    return clean


def executable_paths(environ: dict[str, str]) -> tuple[Path, Path]:
    """Require both caller-supplied paths; no host-specific fallback exists."""
    for name in ("AXIOM_ENCODE_BIN", "AXIOM_RULES_ENGINE_BIN_DIR"):
        if not environ.get(name):
            raise DifferentialSetupError(f"{name} is required")
    encode = Path(environ["AXIOM_ENCODE_BIN"]).expanduser().resolve()
    engine = Path(environ["AXIOM_RULES_ENGINE_BIN_DIR"]).expanduser().resolve()
    if not encode.is_file() or not os.access(encode, os.X_OK):
        raise DifferentialSetupError("AXIOM_ENCODE_BIN must be executable")
    if not engine.is_dir():
        raise DifferentialSetupError("AXIOM_RULES_ENGINE_BIN_DIR must exist")
    # The encoder takes a checkout and prefers its target/release build, so any
    # other folder could supply an executable that the encoder never runs.
    if engine.parts[-2:] != ("target", "release"):
        raise DifferentialSetupError(
            "AXIOM_RULES_ENGINE_BIN_DIR must be a target/release folder"
        )
    executable = engine / ENGINE_NAME
    if (
        executable.resolve().parent != engine
        or not executable.is_file()
        or not os.access(executable, os.X_OK)
    ):
        raise DifferentialSetupError(
            f"Require the {ENGINE_NAME} engine executable in {engine}"
        )
    return encode, executable


def _commit(directory: Path, env: dict[str, str]) -> str:
    result = subprocess.run(
        ["git", "-C", str(directory), "rev-parse", "HEAD"],
        env=env,
        check=True,
        capture_output=True,
        text=True,
        timeout=20,
    )
    return result.stdout.strip()


def encoder_command(encode: Path, engine: Path) -> list[str]:
    """Run the companion cases with the engine checkout holding ``engine``.

    The encoder resolves the last path against the root.
    """
    return [
        str(encode),
        "test",
        "--json",
        "--root",
        str(RULESPEC_ROOT),
        "--axiom-rules-engine-path",
        str(engine.parents[2]),
        str(TEST_RELATIVE_PATH.relative_to(RULESPEC_ROOT)),
    ]


def _run_cases(
    command: list[str], tree: Path, env: dict[str, str], deadline: float
) -> dict[str, Any]:
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise TimeoutError("differential exceeded its nine-minute budget")
    result = subprocess.run(
        command,
        cwd=tree,
        env=env,
        capture_output=True,
        text=True,
        timeout=remaining,
        check=False,
    )
    record: dict[str, Any] = {
        "return_code": result.returncode,
        "stdout": result.stdout,
        "stderr": result.stderr,
    }
    try:
        record["json"] = json.loads(result.stdout)
    except json.JSONDecodeError:
        record["json"] = None
    return record


def _counted(result: dict[str, Any], cases: int) -> bool:
    """Require one test file, this many cases and one compiled program."""
    counts = (
        result.get("test_files"),
        result.get("cases"),
        result.get("compiled_programs"),
    )
    # Python counts 1 == True, so check the types too.
    return all(type(count) is int for count in counts) and counts == (
        1,
        cases,
        1,
    )


def positive_passed(record: dict[str, Any], cases: int) -> bool:
    """Require exit 0 and every written case run without failures."""
    result = record.get("json")
    code = record.get("return_code")
    return (
        type(code) is int
        and code == 0
        and isinstance(result, dict)
        and result.get("success") is True
        and _counted(result, cases)
        and result.get("failures") == []
    )


def mismatch_reported(
    record: dict[str, Any],
    case: InventedCase,
    *,
    expected: int,
    reported: int,
) -> bool:
    """Require exit 1, one case run and its amount error as the only failure.

    The encoder exits 1 when it completes a run that has failures.
    """
    result = record.get("json")
    code = record.get("return_code")
    if type(code) is not int or code != 1 or not isinstance(result, dict):
        return False
    output = output_name(case)
    # The encoder prints the engine's answer as a Python dict.
    answer = {
        "kind": "scalar",
        "name": output,
        "id": PREFIX + output,
        "dtype": "decimal",
        "unit": "USD",
        "value": {"kind": "decimal", "value": str(reported)},
    }
    test_file = TEST_RELATIVE_PATH.relative_to(RULESPEC_ROOT)
    mismatch = {
        "file": f"{result.get('root')}/{test_file}",
        "case": case.name,
        "message": f"{PREFIX}{output}: expected {expected}, got {answer}",
    }
    return (
        result.get("success") is False
        and _counted(result, 1)
        and result.get("failures") == [mismatch]
    )


def control_passed(record: dict[str, Any], case: InventedCase) -> bool:
    actual = case.expected()
    return mismatch_reported(
        record, case, expected=actual + 12, reported=actual
    )


def difference_passed(record: dict[str, Any]) -> bool:
    case = zero_wage_case()
    return mismatch_reported(
        record,
        case,
        expected=case.expected(),
        reported=DOCUMENTED_ENGINE_OUTPUT,
    )


def _minimise_disagreement(
    cases: tuple[InventedCase, ...],
    *,
    full_result: dict[str, Any],
    command: list[str],
    tree: Path,
    env: dict[str, str],
    deadline: float,
) -> dict[str, Any]:
    """Bisect a failing corpus, then shrink a valid exact input greedily."""
    test_path = tree / TEST_RELATIVE_PATH

    def fails(selected: tuple[InventedCase, ...]) -> dict[str, Any] | None:
        test_path.write_bytes(generated_test_bytes(selected))
        record = _run_cases(command, tree, env, deadline)
        return None if positive_passed(record, len(selected)) else record

    remaining = cases
    failure = full_result
    while len(remaining) > 1:
        midpoint = len(remaining) // 2
        left, right = remaining[:midpoint], remaining[midpoint:]
        for half in (left, right):
            result = fails(half)
            if result is not None:
                remaining, failure = half, result
                break
        else:
            return {
                "corpus_yaml": generated_test_bytes(remaining).decode(),
                "encoder_result": failure,
                "method": "neither half reproduced the corpus failure",
            }
    case = remaining[0]
    original = generated_test_bytes((case,)).decode()
    for field in ("annual_unrounded", "percentage", "cpi_percentage"):
        value = getattr(case, field)
        if value is None:
            continue
        for smaller in (
            Fraction(0),
            Fraction(1, 100),
            Fraction(1),
            Fraction(12),
        ):
            if smaller >= value:
                continue
            candidate = replace(case, **{field: smaller})
            result = fails((candidate,))
            if result is not None:
                case, value, failure = candidate, smaller, result
    return {
        "original_case_yaml": original,
        "minimised_case_yaml": generated_test_bytes((case,)).decode(),
        "encoder_result": failure,
        "method": "case bisection, then greedy exact numeric shrinking",
    }


def run_differential(
    *,
    capture_root: Path = CAPTURE_ROOT,
    environ: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Record the corpus, corrupted control and documented difference."""
    source_env = dict(os.environ if environ is None else environ)
    encode, engine = executable_paths(source_env)
    env = engine_environment(source_env, engine.parent)
    env["AXIOM_RULES_ENGINE_BIN_DIR"] = str(engine.parent)
    engine_commit = _commit(engine.parent, env)
    if engine_commit != PINNED_ENGINE_COMMIT:
        raise DifferentialSetupError(
            f"Unexpected engine commit {engine_commit}"
        )
    engine_digest = _engine_sha256(engine)
    if engine_digest != PINNED_ENGINE_SHA256:
        raise DifferentialSetupError(
            f"Unexpected engine build {engine_digest}"
        )
    source = Path(implementation.__file__).read_bytes()
    if source != PARAMETERS_PATH.read_bytes():
        raise DifferentialSetupError("Installed SSI1 differs from checkout")
    if source != SOURCE:
        raise DifferentialSetupError("SSI1 changed after the script began")
    module = pinned_module_bytes(capture_root)
    command = encoder_command(encode, engine)
    cases = generated_cases()
    tests = generated_test_bytes(cases)
    deadline = time.monotonic() + 540
    artifact: dict[str, Any] = {
        "schema_version": 2,
        "generated_utc": datetime.now(timezone.utc).isoformat(),
        "rulespec_us_commit": RULESPEC_COMMIT,
        "rulespec_module_sha256": sha256(module),
        "parameters_sha256": sha256(SOURCE),
        "generator_sha256": sha256(Path(__file__).read_bytes()),
        "generated_test_sha256": sha256(tests),
        "generated_case_count": len(cases),
        "random_seed": RANDOM_SEED,
        "random_case_count": RANDOM_CASE_COUNT,
        "engine_commit": engine_commit,
        "engine_executable": engine.name,
        "engine_sha256": engine_digest,
        "axiom_encode_commit": _commit(encode.parent, env),
        "rulespec_toolchain_engine_commit": RULESPEC_TOOLCHAIN_ENGINE_COMMIT,
        "toolchain_note": (
            f"The pinned engine {engine_commit} comes after the engine "
            f"commit {RULESPEC_TOOLCHAIN_ENGINE_COMMIT} pinned by "
            "rulespec-us. "
            "Agreement is diagnostic only."
        ),
        "credential_environment_removed": True,
        "encoder_arguments": command[1:],
    }
    capture_root.mkdir(parents=True, exist_ok=True)
    output_path = capture_root / "rulespec_differential.json"
    # The encoder refuses a rulespec-us folder inside another git repository,
    # so the scratch tree stays out of this one.
    with tempfile.TemporaryDirectory(prefix="ssi1-rulespec-") as scratch:
        tree = Path(scratch)
        module_path = tree / MODULE_RELATIVE_PATH
        module_path.parent.mkdir(parents=True)
        module_path.write_bytes(module)
        test_path = tree / TEST_RELATIVE_PATH
        test_path.write_bytes(tests)
        artifact["corpus_result"] = _run_cases(command, tree, env, deadline)
        negative = generated_test_bytes((cases[0],), corrupt_first=True)
        test_path.write_bytes(negative)
        negative_result = _run_cases(command, tree, env, deadline)
        actual = cases[0].expected()
        negative_result.update(
            {
                "case_name": cases[0].name,
                "generated_test_sha256": sha256(negative),
                "corrupted_expected_output": actual + 12,
                "expected_engine_output": actual,
                "engine_value_reported": control_passed(
                    negative_result, cases[0]
                ),
            }
        )
        artifact["negative_control_result"] = negative_result
        case = zero_wage_case()
        difference_bytes = generated_test_bytes((case,))
        test_path.write_bytes(difference_bytes)
        difference = _run_cases(command, tree, env, deadline)
        difference.update(
            {
                "case_name": case.name,
                "generated_test_sha256": sha256(difference_bytes),
                "ssi1_expected_output": case.expected(),
                "expected_engine_output": DOCUMENTED_ENGINE_OUTPUT,
                "engine_value_reported": difference_passed(difference),
            }
        )
        artifact["documented_difference_result"] = difference
        # Preserve all three runs even if shrinking is interrupted.
        output_path.write_text(json.dumps(artifact, indent=2) + "\n")
        if not positive_passed(artifact["corpus_result"], len(cases)):
            artifact["disagreement"] = _minimise_disagreement(
                cases,
                full_result=artifact["corpus_result"],
                command=command,
                tree=tree,
                env=env,
                deadline=deadline,
            )
            output_path.write_text(json.dumps(artifact, indent=2) + "\n")
    return artifact


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--capture-root", type=Path, default=CAPTURE_ROOT)
    args = parser.parse_args()
    try:
        artifact = run_differential(capture_root=args.capture_root)
    except (
        DifferentialSetupError,
        FileNotFoundError,
        PermissionError,
        subprocess.SubprocessError,
        TimeoutError,
    ) as exc:
        parser.exit(2, f"SSI1 differential refused: {exc}\n")
    cases = generated_cases()
    positive_ok = positive_passed(artifact["corpus_result"], len(cases))
    negative = artifact["negative_control_result"]
    negative_ok = control_passed(negative, cases[0])
    difference = artifact["documented_difference_result"]
    difference_ok = difference_passed(difference)
    print(
        json.dumps(
            {
                "generated_case_count": artifact["generated_case_count"],
                "positive_passed": positive_ok,
                "negative_control_passed": negative_ok,
                "documented_difference_passed": difference_ok,
            }
        )
    )
    return 0 if positive_ok and negative_ok and difference_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
