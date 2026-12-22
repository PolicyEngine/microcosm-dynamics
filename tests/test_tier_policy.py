"""Regression test for the collection-time pytest tier policy."""

import json
from collections import Counter
from pathlib import Path

MANIFEST_PATH = Path(__file__).with_name("tier_counts.json")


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
    assert {markers[0] for _, markers in inventory} == set(tier_names)

    actual: dict[str, Counter] = {}
    for nodeid, markers in inventory:
        module = nodeid.split("::")[0]
        actual.setdefault(module, Counter())[markers[0]] += 1
    committed = manifest["modules"]
    drift = {
        module: {
            "collected": dict(actual.get(module, {})),
            "committed": committed.get(module, {}),
        }
        for module in sorted(actual.keys() | committed.keys())
        if dict(actual.get(module, {})) != committed.get(module, {})
    }
    assert not drift, f"Run scripts/count_test_tiers.py: {drift}"

    replay_module = "replay_amendment11" + "_no_movement.py"
    replay_markers = {
        markers for nodeid, markers in inventory if replay_module in nodeid
    }
    assert replay_markers == {("artifact",)}
