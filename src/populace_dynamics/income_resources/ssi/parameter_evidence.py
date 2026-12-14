"""Pinned public evidence for SSI1's parameter rule, never SSI computation.

Every public capture reader verifies byte size and SHA-256 before parsing.
SSA tables pass through D4's ``parse_html`` and ``expand_html_table``; no
history is transcribed into Python. January Y uses December Y - 1's COLA.
SSA lists July effective amounts through 1983. The amendment changing
the rounding increment from $1.20 to $12 took effect October 1, 1982
(42 U.S.C. 1382f, amendment note). The January replay starts from the
July 1983 amounts Congress raised separately under 42 U.S.C. 1382f(c).

The captures expose only 2026 and 2027 unrounded annual amounts. A replay
from July 1983 reproduces monthly dollars, but cannot establish SSA's
unpublished annual carry to the cent. This limit stays explicit in tests.
These readers perform no network requests and print or log nothing.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path

from ..aggregate_tables import (
    TableSpec,
    TableStructureError,
    expand_html_table,
    normalized_text,
    parse_html,
    read_verified,
)

ROOT = Path(__file__).resolve().parents[4]
CAPTURE_DIRECTORY = Path("data/external/snapshots/income_resources_ssi1_v1")
# Identity values from the supplied capture manifest, not table contents.
PINNED_CAPTURES = {
    "ssa_ssiamts_wayback.html": (
        "5dc79701ba1dfeed6181a3a0c19eb52a6526dbe36b5be38dd3dca3f2b5050d80",
        40029,
    ),
    "ssa_ssi_determination_wayback.html": (
        "37de8991dd9b32d2a218ea4fc5f93014c8b52c7b615479787cc88505fb4a7f9a",
        34166,
    ),
    "ssa_colaseries_wayback.html": (
        "57b3d8b887b64dee9d3ec9b0e858c04913d4715d1220b7f24cadaad15f45eb57",
        38261,
    ),
    "lii_42_1382f.html": (
        "58078380e67d3c31d5f11c8bdf5e906bc7f8d64e68196ed209db03c0b8778388",
        37179,
    ),
    "lii_42_1382.html": (
        "7611482b9b04a164cd37b2e117e53b2a08ce078a68e205a05f6aa66b3ec128dd",
        273616,
    ),
    "lii_42_1382a.html": (
        "74b802327646240d0a2002f69e39e02ea69edd1160586ef5e3e13ffdf29fa772",
        119778,
    ),
    "lii_42_415.html": (
        "c3262e82e8e674caf43709c522ce60760eafb0b133e1f99221ca7aa97d54ea3a",
        481427,
    ),
    "rulespec_1382f_a.yaml": (
        "502268310fe317b035772003201f91a2006fab334630e90ead5b2cc591433048",
        9640,
    ),
    "rulespec_1382f_a.test.yaml": (
        "a62f596468b9cae9e65222fe0b67886c811d3d5c9c9f093a2e17db823e3f2681",
        3558,
    ),
    "rulespec_1382f_c.yaml": (
        "e908d91c7e6e4c1d52c25b341e0b8ee521ec54d453ba4db9965e8815109fc73a",
        5027,
    ),
}


@dataclass(frozen=True)
class HistoryRow:
    """A row of SSA's monthly table, with its own COLA footnote flags."""

    year: int
    effective_month: int
    individual: Fraction
    couple: Fraction
    percentage: Fraction
    cola_footnotes: tuple[str, ...]


def read_capture(name: str, *, root: Path | None = None) -> bytes:
    """Verify a named capture against identities pinned in code."""
    digest, size = PINNED_CAPTURES[name]
    spec = TableSpec(
        identifier="SSI1_" + name,
        publisher="SSA, Cornell LII or rulespec-us",
        edition="SSI1 supplied capture",
        url="See capture_manifest.txt",
        capture_file=str(CAPTURE_DIRECTORY / name),
        sha256=digest,
        byte_size=size,
        retrieved_at="See capture_manifest.txt",
        units=(),
        years=(),
        geography=("United States",),
        parser="ssi1",
        role="Statutory parameter conformance",
    )
    return read_verified(spec, root or ROOT)


def _document(name: str, root: Path | None):
    return parse_html(read_capture(name, root=root))


def _number(text: str) -> Fraction:
    token = text.replace("$", "").replace(",", "").removesuffix("%")
    if not re.fullmatch(r"\d+(?:\.\d+)?", token):
        raise TableStructureError("SSI1 table has an unrecognized number")
    return Fraction(token)


def _grids(document, width: int):
    # The published layout has tables inside tables. Expand only leaf tables.
    return tuple(
        grid
        for table in document.iter("table")
        if table.find(".//table") is None
        and (grid := expand_html_table(table))
        and len(grid[0]) == width
    )


def read_history(*, root: Path | None = None) -> tuple[HistoryRow, ...]:
    """Parse SSA's 1975–2027 monthly amounts and COLA column."""
    document = _document("ssa_ssiamts_wayback.html", root)
    rows = []
    for grid in _grids(document, 4):
        if tuple(cell.text for cell in grid[0]) != (
            "Year",
            "COLA",
            "Eligible individual",
            "Eligible couple",
        ):
            continue
        for row in grid[1:]:
            if not re.fullmatch(r"\d{4}", row[0].text):
                raise TableStructureError("SSI1 history year is invalid")
            year = int(row[0].text)
            rows.append(
                HistoryRow(
                    year,
                    7 if year <= 1983 else 1,
                    _number(row[2].text),
                    _number(row[3].text),
                    _number(row[1].text),
                    row[1].flags,
                )
            )
    if tuple(row.year for row in rows) != tuple(range(1975, 2028)):
        raise TableStructureError("SSI1 history coverage changed")
    return tuple(rows)


def read_cola_series(*, root: Path | None = None) -> dict[int, Fraction]:
    """Read percentages indexed by the Social Security effective year."""
    document = _document("ssa_colaseries_wayback.html", root)
    result = {}
    for grid in _grids(document, 2):
        if tuple(cell.text for cell in grid[0]) != ("Year", "COLA"):
            continue
        for row in grid[1:]:
            year = int(row[0].text)
            if year in result:
                raise TableStructureError("SSI1 COLA year is duplicated")
            result[year] = _number(row[1].text)
    if tuple(result) != tuple(range(1975, 2027)):
        raise TableStructureError("SSI1 COLA coverage changed")
    return result


def seed_unrounded(
    year: int, *, root: Path | None = None
) -> dict[str, Fraction]:
    """Read each series' published annual carry for explicit 2026 or 2027."""
    if (
        isinstance(year, bool)
        or not isinstance(year, int)
        or year not in (2026, 2027)
    ):
        raise ValueError("SSI1_SEED_YEAR_UNAVAILABLE")
    document = _document("ssa_ssi_determination_wayback.html", root)
    tables = [
        grid for grid in _grids(document, 4) if grid[0][0].text == "Recipient"
    ]
    if len(tables) != 1:
        raise TableStructureError("SSI1 calculation table is missing")
    grid = tables[0]
    if tuple(cell.text for cell in grid[1][1:3]) != ("2026", "2027"):
        raise TableStructureError("SSI1 seed headings changed")
    names = {
        "Eligible individual": "individual",
        "Eligible couple": "couple",
        "Essential person": "essential_person",
    }
    result = {
        names[row[0].text]: _number(row[year - 2025].text) for row in grid[2:5]
    }
    if set(result) != set(names.values()):
        raise TableStructureError("SSI1 seed series changed")
    return result


def evidence_notes(*, root: Path | None = None) -> dict[str, str]:
    """Retain source explanations of dates, rounding and January 2000."""
    history = _document("ssa_ssiamts_wayback.html", root)
    cola = _document("ssa_colaseries_wayback.html", root)
    statute = _document("lii_42_1382f.html", root)

    def passage(document, tag, contains):
        found = [
            normalized_text(el)
            for el in document.iter(tag)
            if contains in normalized_text(el)
        ]
        if not found:
            raise TableStructureError("SSI1 source note is missing")
        return min(found, key=len)

    return {
        "history_effective_months": passage(history, "p", "For 1976-1983"),
        "cola_effective_months": passage(cola, "p", "payable for June"),
        "ssi_follows_social_security": passage(
            cola, "p", "following the effective month"
        ),
        "january_2000_footnote_c": passage(
            history, "small", "Originally determined"
        ),
        "december_1999_footnote_a": passage(
            cola, "small", "The COLA for December 1999"
        ),
        "rounding_amendment": passage(
            statute, "p", "increased base for rounding-off"
        ),
        "rounding_effective_date": passage(
            statute, "div", "shall become effective on October 1, 1982"
        ),
    }


def inventory_comparison(*, root: Path | None = None) -> dict:
    """Compare every overlapping PE-US year; preserve differences explicitly."""
    root = root or ROOT
    # SSI0's inventory is an already committed public parameter artifact.
    inventory = json.loads(
        (
            root / "src/populace_dynamics/income_resources/ssi/inventory.json"
        ).read_text(),
        parse_float=Fraction,
    )
    entries = inventory["parameters"]
    history = {row.year: row for row in read_history(root=root)}
    comparisons = []
    for series in ("individual", "couple"):
        entry = next(
            item
            for item in entries
            if item["name"] == f"gov.ssa.ssi.amount.{series}"
        )
        for date, value in entry["values"].items():
            year = int(date[:4])
            if year not in history:
                continue
            published = getattr(history[year], series)
            comparisons.append(
                {
                    "series": series,
                    "year": year,
                    "ssa_effective_month": history[year].effective_month,
                    "pe_us_date": date,
                    "ssa": str(published),
                    "pe_us": str(Fraction(value)),
                    "equal": published == value,
                }
            )
    return {
        "comparison_count": len(comparisons),
        "comparisons": comparisons,
        "differences": [row for row in comparisons if not row["equal"]],
    }
