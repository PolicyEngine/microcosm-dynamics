"""Invented POMS charts only; every amount below is an invented fixture."""

import json
from dataclasses import asdict, replace
from datetime import date
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import pytest
from hypothesis import example, given, settings
from hypothesis import strategies as st

from populace_dynamics.income_resources.aggregate_poms import (
    describe_poms_tables,
    parse_poms,
)
from populace_dynamics.income_resources.aggregate_tables import (
    CaptureMismatchError,
    TableSpec,
)
from populace_dynamics.income_resources.ssi import parameters as p


def invented_poms(
    root,
    *,
    ambiguous=False,
    value=123,
    effective=date(2030, 1, 1),
    section=2030,
):
    date_text = (
        "August 1, 2029 retroactive to January 1, 2030"
        if ambiguous
        else effective.strftime("%m/%d/%Y")
    )
    payload = (
        "<p>Effective Dates: 02/03/2040 - Present</p>"
        "<h3>B. Description of supplements for California</h3>"
        "<table><tr><th>Code</th><th>Definition</th></tr>"
        "<tr><td>A/B</td><td>Invented independent arrangement</td></tr>"
        "</table>"
        f"<p>Monthly payment levels effective {date_text}</p>"
        "<h4>a. Individual payment levels for California</h4><table>"
        "<tr><th>Federal Code</th><th>State OS Code</th><th>Category</th>"
        "<th>FBR</th><th>State Supplement Level</th>"
        "<th>Total Payment Levels</th></tr>"
        "<tr><td>A</td><td>A or B</td><td>Aged</td>"
        f"<td>{value}<sup>x</sup></td><td>(D)</td><td></td></tr>"
        "<tr><td>B</td><td>C</td><td></td>"
        "<td>100</td><td>10</td><td>110</td></tr></table>"
    ).encode()
    selector = describe_poms_tables(payload)[0]
    selector["nominal_year"] = section
    spec = TableSpec(
        identifier=f"INVENTED_POMS_{section}",
        publisher="INVENTED publisher",
        edition="INVENTED edition",
        url="https://example.invalid/INVENTED",
        capture_file=f"INVENTED_poms_{section}.html",
        sha256=sha256(payload).hexdigest(),
        byte_size=len(payload),
        retrieved_at="2040-02-03T00:00:00Z",
        units=("USD per month",),
        years=(2029, 2030) if ambiguous else (effective.year,),
        geography=("California",),
        parser="poms",
        role="INVENTED chart",
        selector=selector,
    )
    registry = root / p._POMS_REGISTRY
    registry.parent.mkdir(parents=True, exist_ok=True)
    registry.write_text(json.dumps([asdict(spec)]))
    (root / spec.capture_file).write_bytes(payload)
    return spec, payload


def frozen(root, year=2031, **kwargs):
    request = dict(
        root=root,
        year=year,
        last_realized_year=2030,
        state="California",
        claimant_type="individual",
        code="A",
    )
    return p.frozen_state_supplements(**{**request, **kwargs})


@settings(deadline=None, max_examples=30, derandomize=True)
@given(
    later=st.integers(2031, 9999),
    value=st.integers(0, 1000000),
    ambiguous=st.booleans(),
)
def test_invented_supplements_freeze_every_cell(later, value, ambiguous):
    with TemporaryDirectory(prefix="ssi1-invented-") as directory:
        root = Path(directory)
        spec, payload = invented_poms(root, value=value, ambiguous=ambiguous)
        source = parse_poms(spec, payload)[:3]
        result = frozen(root, later)
        baseline = frozen(root, 2030)
        assert bool(result.cells == source == baseline.cells)
        assert result.tables == baseline.tables
        assert result.assumptions == (
            p.STATE_SUPPLEMENTS_FROZEN_AT_LAST_REALIZED_YEAR,
        )
        assert result.year == later
        assert result.last_realized_year == 2030
        assert result == frozen(root, later)


@settings(deadline=None, max_examples=20, derandomize=True)
@given(effective=st.dates(date(2031, 1, 1), date(2039, 12, 31)))
@example(effective=date(2031, 1, 1))
def test_invented_future_chart_refuses_without_fallback(effective):
    with TemporaryDirectory(prefix="ssi1-invented-") as directory:
        root = Path(directory)
        prior, _ = invented_poms(
            root, section=2029, effective=date(2029, 1, 1)
        )
        future, _ = invented_poms(root, effective=effective)
        assert future.selector["effective_from"] == effective.isoformat()
        (root / p._POMS_REGISTRY).write_text(
            json.dumps([asdict(prior), asdict(future)])
        )
        for year in (2030, 2040):
            with pytest.raises(p.ParameterError) as exc:
                frozen(root, year)
            assert exc.value.condition == "STATE_SUPPLEMENT_UNAVAILABLE"


def test_invented_chart_effective_on_december_31_is_available(tmp_path):
    invented_poms(tmp_path, effective=date(2030, 12, 31))
    assert frozen(tmp_path).cells[0].effective_from == "2030-12-31"


def test_invented_missing_cells_footnotes_and_dates_survive(tmp_path):
    spec, payload = invented_poms(tmp_path, ambiguous=True)
    result = frozen(tmp_path)
    source = parse_poms(spec, payload)[:3]
    assert bool(result.cells == source)
    assert result.cells[0].footnote_flags == ("x", "ambiguous_effective_date")
    assert result.cells[1].value is None
    assert "suppressed" in result.cells[1].footnote_flags
    assert result.cells[2].value is None
    assert all(cell.year is None for cell in result.cells)
    assert all(cell.effective_from is None for cell in result.cells)
    assert result.tables[0].date_options == (
        ("source_date_1", "2029-08-01"),
        ("source_date_2", "2030-01-01"),
    )


def test_invented_joint_codes_and_undefined_definition_stay_open(tmp_path):
    invented_poms(tmp_path)
    assert bool(
        frozen(tmp_path, code="A").cells == frozen(tmp_path, code="B").cells
    )
    undefined = frozen(tmp_path, code="C")
    assert undefined.tables[0].living_arrangement_definition is None
    assert all("missing_category" in c.footnote_flags for c in undefined.cells)


@pytest.mark.parametrize(
    "changes,condition",
    [
        ({"year": 2029}, "YEAR_BEFORE_SEED"),
        (
            {"last_realized_year": 2031, "year": 2032},
            "STATE_SUPPLEMENT_UNAVAILABLE",
        ),
        ({"state": "Nevada"}, "STATE_SUPPLEMENT_UNAVAILABLE"),
        ({"state": "Maine"}, "STATE_SUPPLEMENT_UNAVAILABLE"),
        ({"code": "Z"}, "STATE_SUPPLEMENT_UNAVAILABLE"),
        ({"claimant_type": "couple"}, "STATE_SUPPLEMENT_UNAVAILABLE"),
        ({"code": ""}, "STATE_SUPPLEMENT_UNAVAILABLE"),
        ({"state": None}, "STATE_SUPPLEMENT_UNAVAILABLE"),
        ({"year": True}, "INVALID_YEAR"),
        ({"last_realized_year": 2030.0}, "INVALID_YEAR"),
    ],
)
def test_invented_missing_chart_never_uses_an_earlier_one(
    tmp_path, changes, condition
):
    invented_poms(tmp_path)
    with pytest.raises(p.ParameterError) as exc:
        frozen(tmp_path, **changes)
    assert exc.value.condition == condition


def test_invented_state_administered_reference_is_not_a_payment_chart(
    tmp_path,
):
    spec, _ = invented_poms(tmp_path)
    registry = tmp_path / p._POMS_REGISTRY
    registry.write_text(
        json.dumps([asdict(replace(spec, record_kind="reference"))])
    )
    with pytest.raises(p.ParameterError, match="STATE_SUPPLEMENT_UNAVAILABLE"):
        frozen(tmp_path)


def test_invented_chart_and_definitions_share_one_read(tmp_path):
    spec, _ = invented_poms(tmp_path)
    capture = (tmp_path / spec.capture_file).resolve()
    read = Path.read_bytes
    with patch.object(
        Path, "read_bytes", autospec=True, side_effect=read
    ) as reads:
        result = frozen(tmp_path)
    reads.assert_called_once_with(capture)
    assert result.cells
    assert result.tables[0].living_arrangement_definition == (
        "Invented independent arrangement"
    )


def test_invented_frozen_source_refuses_changed_bytes(tmp_path):
    spec, payload = invented_poms(tmp_path)
    (tmp_path / spec.capture_file).write_bytes(payload + b" ")
    with pytest.raises(CaptureMismatchError):
        frozen(tmp_path)


def test_invented_frozen_result_and_parser_print_no_amounts(
    tmp_path, capsys, caplog
):
    invented_poms(tmp_path, value=654321)
    result = frozen(tmp_path)
    assert result.cells
    assert "654321" not in repr(result)
    # The cells stay out of the repr, not only their amounts.
    assert "AggregateCell" not in repr(result)
    captured = capsys.readouterr()
    assert captured.out == captured.err == caplog.text == ""
