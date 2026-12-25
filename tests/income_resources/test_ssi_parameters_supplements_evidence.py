"""D4 public chart identity only; no source amount is printed or logged."""

import json
from pathlib import Path

import pytest

from populace_dynamics.income_resources.aggregate_tables import (
    TableSpec,
    parse_table,
)
from populace_dynamics.income_resources.ssi.parameters import (
    STATE_SUPPLEMENTS_FROZEN_AT_LAST_REALIZED_YEAR,
    ParameterError,
    frozen_state_supplements,
)

ROOT = Path(__file__).resolve().parents[2]
REGISTRY = (
    ROOT
    / "data"
    / "external"
    / "snapshots"
    / "income_resources_d4_v1"
    / "poms_registry.json"
)


@pytest.mark.parametrize(
    "identifier",
    [
        "poms_si_01415_1999_district_of_columbia_individual_t10",
        "poms_si_01415_2026_california_individual_t02",
        "poms_si_01415_2026_vermont_couple_t35",
    ],
)
def test_published_d4_cells_are_preserved_including_open_choices(
    identifier, capsys, caplog
):
    entry = next(
        r
        for r in json.loads(REGISTRY.read_text())
        if r["identifier"] == identifier
    )
    for key in ("units", "years", "geography"):
        entry[key] = tuple(entry[key])
    spec = TableSpec(**entry)
    source = parse_table(spec, ROOT)
    code = next(
        part.removeprefix("State OS code=")
        for part in source[0].row_key.split(" | ")
        if part.startswith("State OS code=")
    )
    last = spec.selector["nominal_year"]
    args = dict(
        last_realized_year=last,
        state=spec.selector["state"],
        claimant_type=spec.selector["claimant_type"],
        code=code,
    )
    first = frozen_state_supplements(year=last + 1, **args)
    later = frozen_state_supplements(year=last + 73, **args)
    assert bool(first.tables == later.tables)
    expected = tuple(
        c for c in source if f"State OS code={code}" in c.row_key.split(" | ")
    )
    frozen_table = next(
        table for table in first.tables if table.table == identifier
    )
    assert bool(frozen_table.cells == expected)
    assert (
        first.assumptions
        == later.assumptions
        == (STATE_SUPPLEMENTS_FROZEN_AT_LAST_REALIZED_YEAR,)
    )
    assert frozen_table.date_options == tuple(
        spec.selector["date_options"].items()
    )
    if last == 1999:
        assert frozen_table.date_options
        assert all(c.effective_from is None for c in frozen_table.cells)
        # The same State/code also has another published chart. Both survive.
        assert len(first.tables) > 1
    captured = capsys.readouterr()
    assert captured.out == captured.err == caplog.text == ""


@pytest.mark.parametrize("claimant_type", ["individual", "couple"])
def test_iowa_2000_charts_refuse_on_their_d4_registry_date(claimant_type):
    """D4 dates both charts January 1, 2001, from the 2000 page's heading.

    The test follows that date and doesn't settle when the charts' amounts
    took effect.
    """
    (entry,) = (
        entry
        for entry in json.loads(REGISTRY.read_text())
        if entry["selector"].get("state") == "Iowa"
        and entry["selector"].get("nominal_year") == 2000
        and entry["selector"].get("claimant_type") == claimant_type
    )
    assert entry["parser"] == "poms"
    assert entry["selector"]["effective_from"] == "2001-01-01"
    # The chart has code A, so a missing code can't explain the refusal.
    for key in ("units", "years", "geography"):
        entry[key] = tuple(entry[key])
    assert any(
        "State OS code=A" in cell.row_key.split(" | ")
        for cell in parse_table(TableSpec(**entry), ROOT)
    )
    with pytest.raises(ParameterError) as exc:
        frozen_state_supplements(
            last_realized_year=2000,
            year=2000,
            state="Iowa",
            claimant_type=claimant_type,
            code="A",
        )
    assert exc.value.condition == "STATE_SUPPLEMENT_UNAVAILABLE"


def test_2027_seed_does_not_reach_back_to_2026_poms():
    with pytest.raises(ParameterError, match="STATE_SUPPLEMENT_UNAVAILABLE"):
        frozen_state_supplements(
            last_realized_year=2027,
            year=2028,
            state="California",
            claimant_type="individual",
            code="A",
        )
