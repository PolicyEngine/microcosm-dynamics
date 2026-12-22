#!/usr/bin/env python3
"""Write tests/tier_counts.json: each test module's tier and its tests.

Run it from the repository root after you add, move or drop tests:

    python scripts/count_test_tiers.py            rewrite the file
    python scripts/count_test_tiers.py --totals   print each tier's total

It collects the whole suite and runs none of it.
"""

from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

import pytest

MANIFEST = Path(__file__).resolve().parents[1] / "tests/tier_counts.json"
TIERS = (
    "unit",
    "artifact",
    "integration_psid",
    "reproduction_legacy",
    "oracle_policyengine",
)


class Recorder:
    """A pytest plugin that notes every collected test's module and tier."""

    def __init__(self) -> None:
        self.counts: Counter[tuple[str, str]] = Counter()

    def pytest_collection_finish(self, session: pytest.Session) -> None:
        for item in session.items:
            (tier,) = {m.name for m in item.iter_markers()} & set(TIERS)
            self.counts[item.nodeid.split("::")[0], tier] += 1


def render(counts: Counter[tuple[str, str]]) -> str:
    """The manifest's text, a line for each module, so that two branches
    that change different modules merge without a conflict."""
    rows = [
        f"    {json.dumps(module)}: {json.dumps({tier: count})}"
        for (module, tier), count in sorted(counts.items())
    ]
    head = '{\n  "schema_version": 2,\n  "modules": {\n'
    return head + ",\n".join(rows) + "\n  }\n}\n"


def main() -> int:
    recorder = Recorder()
    code = pytest.main(["--collect-only", "-qq", "tests"], plugins=[recorder])
    if code:
        return int(code)
    totals: Counter[str] = Counter()
    for (_, tier), count in recorder.counts.items():
        totals[tier] += count
    if "--totals" not in sys.argv[1:]:
        MANIFEST.write_text(render(recorder.counts), encoding="utf-8")
    print(*(f"{tier}: {totals[tier]:,}" for tier in TIERS), sep="\n")
    print(f"total: {totals.total():,}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
