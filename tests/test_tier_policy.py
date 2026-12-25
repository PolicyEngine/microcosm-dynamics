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
    found = {markers[0] for _, markers in inventory}
    empty = set(tier_names) - found
    assert found == set(tier_names), f"Tiers without tests: {empty}"

    replay_module = "replay_amendment11" + "_no_movement.py"
    replay_markers = {
        markers for nodeid, markers in inventory if replay_module in nodeid
    }
    assert replay_markers == {("artifact",)}
