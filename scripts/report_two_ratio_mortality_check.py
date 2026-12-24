"""Write the two-ratio mortality method's gaps to realized deaths.

Compares the 2008-information mortality of the projections with the 2026
Trustees Report's historical probabilities for 2009 to 2023, and writes
one JSON file.  Run from the repository root, with a new file outside it::

    python scripts/report_two_ratio_mortality_check.py --out FILE
"""

from __future__ import annotations

import argparse
import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from populace_dynamics.cola_track_a.mortality import load_tr2008_mortality
from populace_dynamics.data import tr2008, tr2026
from populace_dynamics.two_ratio_mortality_check import (
    band_table,
    cohort_table,
    compare,
    life_expectancy_table,
    realized_from_trustees_2026,
)

YEARS = range(2009, 2024)
STANDING = "Report only: no threshold, no pass or fail"


def build_report() -> dict[str, Any]:
    """The four tables as records, with their sources."""
    realized = realized_from_trustees_2026(YEARS)
    check = compare(load_tr2008_mortality(YEARS), realized, YEARS)
    return {
        "standing": STANDING,
        "cells": check.cells.to_dict("records"),
        "bands": band_table(check).to_dict("records"),
        "life_expectancy": life_expectancy_table(check).to_dict("records"),
        "cohorts": cohort_table(check).to_dict("records"),
        "sources": dict(realized.sources),
        "file_sha256": {
            "tr2008": dict(tr2008.FILE_SHA256),
            "tr2026": dict(tr2026.FILE_SHA256),
        },
    }


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--out", type=Path, required=True, metavar="FILE")
    out = parser.parse_args(argv).out
    if out.exists():
        raise FileExistsError(f"{out} exists already")
    text = json.dumps(
        build_report(), indent=1, sort_keys=True, allow_nan=False
    )
    with out.open("x", encoding="utf-8") as handle:
        handle.write(text + "\n")


if __name__ == "__main__":
    main()
