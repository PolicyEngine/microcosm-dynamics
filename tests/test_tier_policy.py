"""Regression test for the collection-time pytest tier policy."""

import json
import os
import shutil
import subprocess
import sys
from collections import Counter
from pathlib import Path

import pytest

MANIFEST_PATH = Path(__file__).with_name("tier_counts.json")
SCRIPT = Path(__file__).parents[1] / "scripts/count_test_tiers.py"
REPLAY = "tests/test_replay_amendment11" + "_no_movement.py"


def test__given_collected_suite__then_tiers_match_policy_manifest(
    tier_policy_collection,
):
    """Every test has one tier and committed counts expose tier drift."""
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    tier_names = tier_policy_collection["tier_names"]
    inventory = tier_policy_collection["items"]

    assert set(manifest) == {"schema_version", "modules"}
    assert manifest["schema_version"] == 2

    invalid = {
        nodeid: markers for nodeid, markers in inventory if len(markers) != 1
    }
    assert not invalid, f"Tests without exactly one tier marker: {invalid}"

    counts: dict[str, Counter] = {}
    for nodeid, markers in inventory:
        module = nodeid.split("::")[0]
        counts.setdefault(module, Counter())[markers[0]] += 1
    collected = {module: dict(count) for module, count in counts.items()}
    committed = manifest["modules"]
    drift = {
        module: {
            "collected": collected.get(module, "missing"),
            "committed": committed.get(module, "missing"),
        }
        for module in sorted(collected.keys() | committed.keys())
        if module not in collected
        or collected[module] != committed.get(module)
    }
    assert not drift, (
        "If you meant to add, move or drop these tests, run "
        "scripts/count_test_tiers.py. Run it and this test where "
        f"populace-fit isn't installed, as on CI: {drift}"
    )
    assert {markers[0] for _, markers in inventory} == set(tier_names)

    replay_module = "replay_amendment11" + "_no_movement.py"
    replay_markers = {
        markers for nodeid, markers in inventory if replay_module in nodeid
    }
    assert replay_markers == {("artifact",)}


@pytest.mark.parametrize(
    ("committed", "message"),
    [
        ({REPLAY: {"artifact": 1}}, "^assert .*'unit'"),
        (
            {REPLAY: {"artifact": 1}, "tests/test_gone.py": {"unit": 1}},
            "this test where populace-fit isn't installed.*"
            "test_gone.py': {'collected': 'missing', 'committed': {'unit': 1}",
        ),
        ({}, "'collected': {'artifact': 1}, 'committed': 'missing'"),
    ],
)
def test__given_empty_tier__then_policy_test_fails(
    monkeypatch, tmp_path, committed, message
):
    """A tier without tests fails, after any module that's on one side only."""
    manifest = tmp_path / "tier_counts.json"
    manifest.write_text(
        json.dumps({"schema_version": 2, "modules": committed}),
        encoding="utf-8",
    )
    monkeypatch.setitem(globals(), "MANIFEST_PATH", manifest)
    collection = {
        "tier_names": ("artifact", "unit"),
        "items": ((f"{REPLAY}::test_it", ("artifact",)),),
    }
    with pytest.raises(AssertionError, match=message):
        test__given_collected_suite__then_tiers_match_policy_manifest(
            collection
        )


def run_script(project, *options):
    """Run a copy of the counting script in project, on project's modules."""
    (project / "scripts").mkdir()
    script = shutil.copy(SCRIPT, project / "scripts")
    return subprocess.run(
        [sys.executable, script, *options],
        env={**os.environ, "PYTHONPATH": str(project)},
        capture_output=True,
        text=True,
    )


@pytest.mark.parametrize(
    ("option", "code"),
    [("-h", 0), ("--help", 0), ("--total", 2), ("--other", 2), ("tests", 2)],
)
def test__given_help_or_unknown_option__then_script_skips_pytest(
    tmp_path, option, code
):
    """The script prints its usage and ends before it imports pytest."""
    (tmp_path / "pytest.py").write_text("raise SystemExit('imported')\n")
    result = run_script(tmp_path, option)
    assert result.returncode == code, result.stderr
    assert "usage: " in (result.stderr if code else result.stdout)


@pytest.mark.parametrize(
    ("installed", "options", "code", "written"),
    [
        (False, [], 0, True),
        (False, ["--totals"], 0, False),
        (True, [], 1, False),
        (True, ["--totals"], 0, False),
    ],
)
def test__given_populace_fit__then_script_only_prints_totals(
    tmp_path, installed, options, code, written
):
    """The script writes only where populace-fit isn't installed."""
    (tmp_path / "populace").mkdir()
    (tmp_path / "populace/__init__.py").touch()
    if installed:
        (tmp_path / "populace/fit.py").touch()
    (tmp_path / "pytest.ini").write_text("[pytest]\nmarkers = unit\n")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests/test_one.py").write_text(
        "import pytest\n\n\n@pytest.mark.unit\ndef test_one():\n    pass\n"
    )
    result = run_script(tmp_path, *options)
    assert result.returncode == code, result.stderr
    assert (tmp_path / "tests/tier_counts.json").exists() == written
    assert ("total: 1" in result.stdout) == (code == 0)
    assert ("populace-fit is installed" in result.stderr) == (code == 1)
