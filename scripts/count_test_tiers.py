#!/usr/bin/env python3
"""Write tests/tier_counts.json: each test module's tier and its tests.

Run it after you add, move or drop tests:

    python scripts/count_test_tiers.py            rewrite the file
    python scripts/count_test_tiers.py --totals   print each tier's total

It collects the whole suite and runs none of it. PYTEST_ADDOPTS,
PYTEST_PLUGINS and pyproject.toml's addopts don't apply, and it writes nothing
unless it can count every test that pytest collected.

Run it where populace-fit isn't installed, as on CI. Four modules skip
themselves there, and the policy test expects the file without them. Where it
is installed, the script stops at once, unless you ask for --totals.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections import Counter
from importlib.util import find_spec
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import pytest

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "tests/tier_counts.json"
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
        self.collected: Counter[str] = Counter()
        self.counts: dict[str, Counter[str]] = {}
        self.problems: list[str] = []
        self.skipped: list[str] = []

    def pytest_itemcollected(self, item: pytest.Item) -> None:
        self.collected[item.nodeid] += 1

    def pytest_collectreport(self, report: pytest.CollectReport) -> None:
        if report.skipped:
            self.skipped.append(report.nodeid)

    def pytest_collection_finish(self, session: pytest.Session) -> None:
        kept = Counter(item.nodeid for item in session.items)
        if kept != self.collected:
            self.problems.append(
                f"{(self.collected - kept).total():,} of "
                f"{self.collected.total():,} tests were left out, "
                f"{(kept - self.collected).total():,} added"
            )
        for item in session.items:
            tiers = [m.name for m in item.iter_markers() if m.name in TIERS]
            if len(tiers) == 1:
                module = item.nodeid.split("::")[0]
                self.counts.setdefault(module, Counter())[tiers[0]] += 1
            else:
                self.problems.append(f"{item.nodeid} has tiers {tiers}")


def render(counts: dict[str, Counter[str]]) -> str:
    """The manifest's text, with one line for each module.

    Branches that change modules far apart in the list then merge without
    a conflict. Adding or dropping the last module also changes the line
    before it.
    """
    rows = [
        f"    {json.dumps(module)}: {json.dumps(counts[module], sort_keys=True)}"
        for module in sorted(counts)
    ]
    head = '{\n  "schema_version": 2,\n  "modules": {\n'
    return head + ",\n".join(rows) + "\n  }\n}\n"


def fit_installed() -> bool:
    """Whether Python finds populace.fit, the module in populace-fit."""
    try:
        return find_spec("populace.fit") is not None
    except ModuleNotFoundError:
        return False


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
        allow_abbrev=False,
    )
    parser.add_argument(
        "--totals", action="store_true", help="print totals, write nothing"
    )
    args = parser.parse_args()
    if not args.totals and fit_installed():
        print(
            "Nothing written: populace-fit is installed. Run this where it "
            "isn't, as on CI.",
            file=sys.stderr,
        )
        return 1

    import pytest

    os.chdir(ROOT)
    os.environ.pop("PYTEST_ADDOPTS", None)
    os.environ.pop("PYTEST_PLUGINS", None)
    recorder = Recorder()
    code = pytest.main(
        ["--collect-only", "-qq", "-o", "addopts=", "tests"],
        plugins=[recorder],
    )
    if code:
        print("Nothing written: the collection failed.", file=sys.stderr)
        return int(code)
    if recorder.problems:
        print("Nothing written:", *recorder.problems[:20], sep="\n  ")
        return 1
    if not args.totals:
        MANIFEST.write_text(render(recorder.counts), encoding="utf-8")
    for module in recorder.skipped:
        print(f"skipped while collecting, so not counted: {module}")
    totals = sum(recorder.counts.values(), Counter())
    print(*(f"{tier}: {totals[tier]:,}" for tier in TIERS), sep="\n")
    print(f"total: {totals.total():,}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
