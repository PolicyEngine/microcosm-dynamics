"""The script that writes tier_counts.json, run on a small invented suite."""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from tests import test_tier_policy as policy

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/count_test_tiers.py"
CONFTEST = """
import os
import pytest

@pytest.hookimpl(tryfirst=True)
def pytest_collection_modifyitems(items):
    if os.environ.get("SWAP_ONE"):
        old = items[0]
        items[0] = type(old).from_parent(
            old.parent, name="test_new", callobj=old.obj
        )
    for item in items:
        artifact = "test_b" in item.nodeid or "last" in item.name
        item.add_marker("artifact" if artifact else "unit")
    if os.environ.get("DROP_ONE"):
        del items[0]
"""
WRITTEN = """{
  "schema_version": 2,
  "modules": {
    "tests/test_a.py": {"artifact": 1, "unit": 3},
    "tests/test_b.py": {"artifact": 1}
  }
}
"""
TOTALS = [
    "unit: 3",
    "artifact: 2",
    "integration_psid: 0",
    "reproduction_legacy: 0",
    "oracle_policyengine: 0",
    "total: 5",
]


@pytest.fixture
def suite(tmp_path):
    """Five tests in two modules, one of which holds two tiers.

    Its populace package has no fit module, so populace-fit isn't installed.
    """
    (tmp_path / "populace").mkdir()
    (tmp_path / "populace/__init__.py").touch()
    (tmp_path / "scripts").mkdir()
    shutil.copy(SCRIPT, tmp_path / "scripts")
    (tmp_path / "pytest.ini").write_text("[pytest]\n")
    tests = tmp_path / "tests"
    tests.mkdir()
    (tests / "conftest.py").write_text(CONFTEST)
    (tests / "test_a.py").write_text(
        "import pytest\n"
        "@pytest.mark.parametrize('n', [1, 2])\n"
        "def test_first(n): pass\n"
        "def test_second(): raise SystemExit('the suite ran')\n"
        "def test_last(): pass\n"
    )
    (tests / "test_b.py").write_text("def test_only(): pass\n")
    (tests / "tier_counts.json").write_text("before")
    return tmp_path


def count(suite, *args, **env):
    """Run the script from another folder. Return its result and the file."""
    done = subprocess.run(
        [sys.executable, str(suite / "scripts/count_test_tiers.py"), *args],
        cwd=suite.parent,
        env=os.environ | {"PYTHONPATH": str(suite)} | env,
        capture_output=True,
        text=True,
    )
    return done, (suite / "tests/tier_counts.json").read_text()


def test_writes_one_line_for_each_module(suite):
    done, written = count(suite)
    assert done.returncode == 0, done.stderr
    assert written == WRITTEN
    assert json.loads(written)["modules"]["tests/test_a.py"]["unit"] == 3
    assert done.stdout.splitlines()[-6:] == TOTALS


def test_totals_writes_nothing(suite):
    done, written = count(suite, "--totals")
    assert (done.returncode, written) == (0, "before")
    assert done.stdout.splitlines()[-6:] == TOTALS


def test_inherited_options_leave_no_test_out(suite):
    (suite / "pytest.ini").write_text("[pytest]\naddopts = -k first\n")
    (suite / "leave_out_b.py").write_text(
        "def pytest_ignore_collect(collection_path):\n"
        "    return collection_path.name == 'test_b.py' or None\n"
    )
    done, written = count(
        suite,
        PYTEST_ADDOPTS="-m unit --ignore=tests/test_b.py",
        PYTEST_PLUGINS="leave_out_b",
        PYTHONPATH=str(suite),
    )
    assert (done.returncode, written) == (0, WRITTEN)


@pytest.mark.parametrize("change, added", [("DROP_ONE", 0), ("SWAP_ONE", 1)])
def test_a_missing_test_writes_nothing(suite, change, added):
    done, written = count(suite, **{change: "yes"})
    assert (done.returncode, written) == (1, "before")
    assert f"1 of 5 tests were left out, {added} added" in done.stdout


@pytest.mark.parametrize("mark", ["unit", "artifact"])
def test_a_second_tier_marker_writes_nothing(suite, mark):
    (suite / "tests/test_c.py").write_text(
        f"import pytest\n@pytest.mark.{mark}\ndef test_twice(): pass\n"
    )
    done, written = count(suite)
    assert (done.returncode, written) == (1, "before")
    assert "tests/test_c.py::test_twice has tiers" in done.stdout


def test_a_failed_import_writes_nothing(suite):
    (suite / "tests/test_c.py").write_text("import no_such_module\n")
    done, written = count(suite)
    assert (done.returncode, written) == (2, "before")


def test_a_module_skipped_while_collecting_is_named(suite):
    (suite / "tests/test_c.py").write_text(
        "import pytest\npytest.skip('not here', allow_module_level=True)\n"
    )
    done, written = count(suite)
    assert (done.returncode, written) == (0, WRITTEN)
    assert "not counted: tests/test_c.py" in done.stdout


@pytest.mark.parametrize(
    "option, code",
    [
        ("-h", 0),
        ("--help", 0),
        ("--other --help", 0),
        ("--total", 2),
        ("--other", 2),
        ("tests", 2),
        ("--totals --other", 2),
        ("--other --totals", 2),
    ],
)
def test_help_and_unknown_options_stop_before_pytest(suite, option, code):
    (suite / "pytest.py").write_text("raise SystemExit('imported')\n")
    done, written = count(suite, *option.split())
    assert (done.returncode, written) == (code, "before"), done.stderr
    assert "usage: " in (done.stderr if code else done.stdout)
    if code == 0:
        assert "Write tests/tier_counts.json: each test" in done.stdout
        assert "print totals, write nothing" in done.stdout


@pytest.mark.parametrize("options, code", [([], 1), (["--totals"], 0)])
def test_only_totals_run_where_populace_fit_is_installed(suite, options, code):
    (suite / "populace/fit.py").touch()
    if code:
        (suite / "pytest.py").write_text("raise SystemExit('imported')\n")
    done, written = count(suite, *options)
    assert (done.returncode, written) == (code, "before"), done.stderr
    assert ("populace-fit is installed" in done.stderr) == (code == 1)
    assert done.stdout.splitlines()[-6:] == ([] if code else TOTALS)


def test_counts_where_no_populace_package_is_installed(suite):
    """Python raises this error when the package is missing altogether."""
    (suite / "populace/__init__.py").write_text(
        "raise ModuleNotFoundError(\"No module named 'populace'\", "
        "name='populace')\n"
    )
    done, written = count(suite)
    assert (done.returncode, written) == (0, WRITTEN), done.stderr


def check_policy(monkeypatch, tmp_path, modules, tier_names, tests):
    """Run the policy test on invented counts and a one-tier collection."""
    manifest = tmp_path / "tier_counts.json"
    manifest.write_text(json.dumps({"schema_version": 2, "modules": modules}))
    monkeypatch.setattr(policy, "MANIFEST_PATH", manifest)
    names = [f"tests/test_a.py::test_{n}" for n in range(tests)]
    collection = {
        "tier_names": tier_names,
        "items": [(name, ("unit",)) for name in names],
    }
    check = "test__given_collected_suite__then_tiers_match_policy_manifest"
    getattr(policy, check)(collection)


@pytest.mark.parametrize(
    "modules",
    [
        {"tests/test_a.py": {"unit": 5}, "tests/test_gone.py": {}},
        {"tests/test_a.py": {"unit": 5}, "tests/test_gone.py": None},
        {"tests/test_a.py": {"artifact": 5}},
        {"tests/test_a.py": {"unit": 6}},
        {"tests/test_a.py": {}},
        {},
    ],
)
def test_policy_names_a_module_that_differs(monkeypatch, tmp_path, modules):
    with pytest.raises(AssertionError, match="tests/test_(a|gone).py"):
        check_policy(monkeypatch, tmp_path, modules, ("unit",), 5)


@pytest.mark.parametrize(
    "modules, message",
    [
        ({"tests/test_a.py": {"unit": 1}}, "without tests: {'artifact'}"),
        (
            {"tests/test_a.py": {"unit": 1}, "tests/test_z.py": {"unit": 2}},
            "this test where populace-fit isn't installed.*"
            "test_z.py': {'collected': 'missing', 'committed': {'unit': 2}",
        ),
        (
            {},
            "tests/test_a.py': "
            "{'collected': {'unit': 1}, 'committed': 'missing'",
        ),
    ],
)
def test_policy_fails_on_an_empty_tier(
    monkeypatch, tmp_path, modules, message
):
    """It names a module that's on one side only before the empty tier."""
    with pytest.raises(AssertionError, match=message):
        check_policy(monkeypatch, tmp_path, modules, ("artifact", "unit"), 1)
