"""Write the disabled workers' deaths check to a new JSON file.

A report, without pass or fail: the deaths that the model's rates give for
Social Security's published rolls of disabled workers, beside the deaths of
Table 50 for 2007, 2008 and 2023.  See
:mod:`populace_dynamics.disabled_worker_deaths_check`.  Everybody's chances
are those of the 2026 Trustees Report, by exact age like the table of 2000
that they are set over; the output says so as ``footing``.  Run from the
repository root::

    .venv/bin/python scripts/report_disabled_worker_deaths.py --out FILE

An existing file is never written over, and nothing is printed but its name.
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from populace_dynamics.data import tr2026  # noqa: E402
from populace_dynamics.disabled_worker_deaths_check import (  # noqa: E402
    YEARS,
    compare_disabled_worker_deaths,
    read_rolls,
)
from populace_dynamics.engine.di_entitlement_rates import (  # noqa: E402
    SEXES,
    load_di_entitlement_rates,
)
from populace_dynamics.projected_deaths_check import LABEL  # noqa: E402

POPULATION_NAME = "trustees_2026"
#: Of the Trustees' chances and of the table of 2000 inside the rates.
FOOTING = "exact_age"


def build_report() -> dict[str, Any]:
    """The report's contents, with every source and its hash."""
    rolls = read_rolls()
    rates = load_di_entitlement_rates()
    cells = [(year, sex) for year in YEARS for sex in SEXES]
    result = compare_disabled_worker_deaths(
        rolls,
        rates,
        population={cell: tr2026.death_probability(*cell) for cell in cells},
        population_footing=FOOTING,
        population_name=POPULATION_NAME,
        footing_2000=FOOTING,
    )
    population = {
        f"{year} {sex}": dataclasses.asdict(
            tr2026.value_provenance("death_probability", year, sex=sex)
        )
        for year, sex in cells
    }
    return {
        "label": LABEL,
        "population_name": result.population_name,
        "footing": result.footing,
        "rates_spec": rates.spec.as_dict(),
        "sources": {
            "rolls": dict(rolls.sources),
            "rates": dict(rates.provenance),
            "population": population,
        },
        "cells": result.cells.to_dict("records"),
        "totals": result.totals.to_dict("records"),
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, required=True, help="a new file")
    out = parser.parse_args(argv).out
    if out.exists():
        parser.error(f"{out} exists already")
    text = json.dumps(
        build_report(), indent=2, sort_keys=True, allow_nan=False
    )
    with out.open("x", encoding="utf-8") as stream:
        stream.write(text + "\n")
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
