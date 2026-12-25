"""Pinned public evidence only; no microdata or population SSI computation.

The modern rounding replay covers January 1984–2027, from July 1983's
published amounts. The $12 rounding amendment took effect October 1, 1982,
before the separate July 1983 increase. The annual carry is exact. These
captures publish SSA's own carry only for 2026 and 2027, limiting the
long replay's cent-level interpretation. PE-US differences remain reported.
"""

import hashlib
import json
import re
import shutil
from fractions import Fraction
from pathlib import Path

import pytest
import yaml
from hypothesis import given, settings
from hypothesis import strategies as st

from populace_dynamics.income_resources.aggregate_tables import (
    CaptureMismatchError,
    normalized_text,
    parse_html,
)
from populace_dynamics.income_resources.ssi import parameter_evidence
from populace_dynamics.income_resources.ssi.parameter_evidence import (
    CAPTURE_DIRECTORY,
    PINNED_CAPTURES,
    ROOT,
    evidence_notes,
    inventory_comparison,
    read_capture,
    read_cola_series,
    read_history,
    seed_unrounded,
)
from populace_dynamics.income_resources.ssi.parameters import (
    COLABasis,
    COLAStep,
    NominalAmounts,
    annual_amount,
    project_parameters,
    statutory_step,
)


def _step(amount, row):
    return statutory_step(
        amount,
        COLAStep(row.year - 1, row.percentage, COLABasis.CPI, None),
    )


def _cents(value):
    return Fraction((value * 100 + Fraction(1, 2)) // 1, 100)


WAYBACK = "https://web.archive.org/web/"
SSA_COLA = "id_/https://www.ssa.gov/oact/cola/"
CORNELL = "https://www.law.cornell.edu/uscode/text/42/"
RULESPEC = (
    "https://raw.githubusercontent.com/TheAxiomFoundation/rulespec-us/"
    "fe62a527af2315170d653c413345e27834a5d221/us/statutes/42/1382f/"
)
CAPTURE_URLS = {
    "ssa_ssiamts_wayback.html": (
        f"{WAYBACK}20261026012916{SSA_COLA}SSIamts.html"
    ),
    "ssa_colaseries_wayback.html": (
        f"{WAYBACK}20261027014124{SSA_COLA}colaseries.html"
    ),
    "ssa_ssi_determination_wayback.html": (
        f"{WAYBACK}20261026002956{SSA_COLA}SSI.html"
    ),
    "lii_42_1382.html": f"{CORNELL}1382",
    "lii_42_1382a.html": f"{CORNELL}1382a",
    "lii_42_1382f.html": f"{CORNELL}1382f",
    "lii_42_415.html": f"{CORNELL}415",
    "rulespec_1382f_a.yaml": f"{RULESPEC}a.yaml",
    "rulespec_1382f_a.test.yaml": f"{RULESPEC}a.test.yaml",
    "rulespec_1382f_c.yaml": f"{RULESPEC}c.yaml",
}


def test_all_captures_match_the_manifest_and_code_pins():
    """Check each capture's bytes and the URL the manifest lists for it.

    The test checks only the date and format of each retrieval time.
    """
    manifest_path = (
        ROOT
        / "data"
        / "external"
        / "snapshots"
        / "income_resources_ssi1_v1"
        / "capture_manifest.txt"
    )
    lines = manifest_path.read_text().splitlines()
    entries = [
        line.split() for line in lines if line and not line.startswith("#")
    ]
    assert {entry[3] for entry in entries} == set(PINNED_CAPTURES)
    for retrieved, digest, size, name in entries:
        raw = read_capture(name)
        assert (digest, int(size)) == PINNED_CAPTURES[name]
        assert hashlib.sha256(raw).hexdigest() == digest
        assert len(raw) == int(size)
        assert re.fullmatch(r"2026-11-06T\d{2}:\d{2}:\d{2}Z", retrieved)
    listed = {}
    url = None
    for line in lines:
        if line.startswith("# URL "):
            assert url is None
            url = line.removeprefix("# URL ")
        elif line and not line.startswith("#"):
            listed[line.split()[3]] = url
            url = None
    assert listed == CAPTURE_URLS
    manifest = "\n".join(lines)
    assert "www.ssa.gov refused plain requests" in manifest
    assert manifest.count("# URL ") == len(PINNED_CAPTURES)
    assert manifest.count("id_/") == 3
    assert (
        "* -text"
        in (ROOT / CAPTURE_DIRECTORY / ".gitattributes")
        .read_text()
        .splitlines()
    )


@pytest.mark.parametrize("name", sorted(PINNED_CAPTURES))
@pytest.mark.parametrize("change", ["same_size", "extra_byte"])
def test_changed_capture_bytes_refuse_before_parsing(tmp_path, name, change):
    raw = read_capture(name)
    target = tmp_path / CAPTURE_DIRECTORY / name
    target.parent.mkdir(parents=True)
    target.write_bytes(
        (bytes([raw[0] ^ 1]) + raw[1:])
        if change == "same_size"
        else raw + b" "
    )
    with pytest.raises(
        CaptureMismatchError, match="Capture identity mismatch"
    ):
        read_capture(name, root=tmp_path)


def test_every_january_1984_through_2027_matches_both_published_series():
    history = read_history()
    cola_series = read_cola_series()
    base = next(row for row in history if row.year == 1983)
    assert base.effective_month == 7
    assert base.cola_footnotes == ("b",)
    amounts = {
        series: annual_amount(getattr(base, series) * 12)
        for series in ("individual", "couple")
    }
    checked = []
    for row in history:
        if row.year <= 1983:
            continue
        checked.append(row.year)
        assert row.effective_month == 1
        assert row.percentage == cola_series[row.year - 1]
        for series in amounts:
            amounts[series] = _step(amounts[series], row)
            assert amounts[series].monthly == getattr(row, series), (
                row.year,
                series,
            )
    assert checked == list(range(1984, 2028))


@settings(deadline=None, derandomize=True)
@given(st.integers(min_value=1984, max_value=2027))
def test_december_to_january_convention_row_by_row(year):
    history = {row.year: row for row in read_history()}
    series = read_cola_series()
    assert history[year].effective_month == 1
    assert history[year].percentage == series[year - 1]


def test_both_sources_explain_the_effective_month_convention():
    notes = evidence_notes()
    assert "For 1976-1983" in notes["history_effective_months"]
    assert "July of the stated year" in notes["history_effective_months"]
    assert "For 1984 and later" in notes["history_effective_months"]
    assert "effective for January" in notes["history_effective_months"]
    assert "payable for June" in notes["cola_effective_months"]
    assert "payable for December" in notes["cola_effective_months"]
    assert (
        "following the effective month" in notes["ssi_follows_social_security"]
    )
    assert (
        "multiple of $1.20 to a multiple of $12.00"
        in notes["rounding_amendment"]
    )
    assert "October 1, 1982" in notes["rounding_effective_date"]


def test_july_1983_addition_is_statutory_and_is_not_the_december_cola():
    statute = read_capture("lii_42_1382f.html").decode()
    # The capture's paragraphs (c)(1) and (c)(2) state annual additions.
    assert "July 1, 1983" in statute
    assert "increased by $240" in statute
    assert "increased by $360" in statute
    module = yaml.safe_load(read_capture("rulespec_1382f_c.yaml"))
    additions = {
        rule["name"]: int(rule["versions"][0]["formula"])
        for rule in module["rules"]
    }
    assert additions == {
        "dollar_amount_increase_for_section_1382_a_1_a_and_b_1": 240,
        "dollar_amount_increase_for_public_law_93_66_section_211_a_1_a": 120,
        "dollar_amount_increase_for_section_1382_a_2_a_and_b_2": 360,
    }
    history = {row.year: row for row in read_history()}
    assert history[1983].percentage != read_cola_series()[1983]
    previous = history[1982]
    assert history[1983].individual * 12 == previous.individual * 12 + 240
    assert history[1983].couple * 12 == previous.couple * 12 + 360


def test_january_2000_uses_ssa_footnote_c_effective_2_point_5_percent():
    history = {row.year: row for row in read_history()}
    row = history[2000]
    assert row.cola_footnotes == ("c",)
    assert row.percentage == Fraction("2.5")
    assert read_cola_series()[1999] == row.percentage
    notes = evidence_notes()
    for name in ("january_2000_footnote_c", "december_1999_footnote_a"):
        assert "2.4 percent" in notes[name]
        assert "106-554" in notes[name]
        assert "effectively now 2.5 percent" in notes[name]


@pytest.mark.parametrize(
    "series", ["individual", "couple", "essential_person"]
)
def test_2026_carry_reproduces_ssa_2027_to_the_cent_for_each_series(series):
    base = seed_unrounded(2026)[series]
    expected = seed_unrounded(2027)[series]
    step = COLAStep(2026, read_cola_series()[2026], COLABasis.CPI, None)
    result = statutory_step(annual_amount(base), step)
    assert _cents(result.annual_unrounded) == expected
    assert result.monthly == expected // 12


@pytest.mark.parametrize("year", [2025, 2028, True, 2026.0, "2026", None])
def test_seed_year_has_no_default_or_fallback(year):
    with pytest.raises(ValueError, match="SSI1_SEED_YEAR_UNAVAILABLE"):
        seed_unrounded(year)


def test_long_replay_preserves_monthly_match_and_exposes_cent_carry_limit():
    history = read_history()
    base = next(row for row in history if row.year == 1983)
    differences = {}
    for series in ("individual", "couple"):
        result = annual_amount(getattr(base, series) * 12)
        for row in history:
            if row.year >= 1984:
                result = _step(result, row)
        published = seed_unrounded(2027)[series]
        differences[series] = _cents(result.annual_unrounded) - published
        assert result.monthly == published // 12
    # SSA's annual carry is not published year by year in these captures.
    assert differences == {
        "individual": Fraction("-0.02"),
        "couple": Fraction("-0.01"),
    }


def test_every_overlapping_pe_us_year_is_compared_and_differences_reported(
    tmp_path,
):
    comparison = inventory_comparison()
    assert comparison["comparison_count"] == 104
    pairs = [(row["series"], row["year"]) for row in comparison["comparisons"]]
    # A sorted list, unlike a set, also catches a repeated pair.
    assert sorted(pairs) == [
        (series, year)
        for series in ("couple", "individual")
        for year in range(1975, 2027)
    ]
    assert comparison["differences"] == []
    # Before 1984 the SSA row is July while the PE-US inventory label is January.
    earlier = [row for row in comparison["comparisons"] if row["year"] < 1984]
    assert all(
        row["ssa_effective_month"] == 7
        and row["pe_us_date"].endswith("-01-01")
        for row in earlier
    )
    # An invented $995 in the inventory must surface as the only difference.
    inventory_path = Path(
        "src/populace_dynamics/income_resources/ssi/inventory.json"
    )
    history_path = CAPTURE_DIRECTORY / "ssa_ssiamts_wayback.html"
    for path in (inventory_path, history_path):
        (tmp_path / path).parent.mkdir(parents=True)
        shutil.copyfile(ROOT / path, tmp_path / path)
    inventory = json.loads((ROOT / inventory_path).read_text())
    (individual,) = (
        entry
        for entry in inventory["parameters"]
        if entry["name"] == "gov.ssa.ssi.amount.individual"
    )
    assert individual["values"]["2026-01-01"] == 994
    individual["values"]["2026-01-01"] = 995
    (tmp_path / inventory_path).write_text(json.dumps(inventory))
    changed = inventory_comparison(root=tmp_path)
    difference = {
        "series": "individual",
        "year": 2026,
        "ssa_effective_month": 1,
        "pe_us_date": "2026-01-01",
        "ssa": "994",
        "pe_us": "995",
        "equal": False,
    }
    assert changed["differences"] == [difference]
    assert changed["comparison_count"] == 104
    assert changed["comparisons"] == [
        difference if pair == ("individual", 2026) else row
        for pair, row in zip(pairs, comparison["comparisons"], strict=True)
    ]


def _statutory_section(capture, anchor_name):
    tree = parse_html(read_capture(capture))
    parents = {child: parent for parent in tree.iter() for child in parent}
    anchor = next(el for el in tree.iter("a") if el.get("name") == anchor_name)
    return normalized_text(parents[anchor])


def test_nominal_parameters_have_the_captured_statutory_annual_scale():
    resources = _statutory_section("lii_42_1382.html", "a_3")
    general = _statutory_section("lii_42_1382a.html", "b_2_A")
    earned = _statutory_section("lii_42_1382a.html", "b_4_C")
    nominal = NominalAmounts()
    assert f"to ${nominal.resource_couple:,} on January 1, 1989" in resources
    assert (
        f"to ${nominal.resource_individual:,} on January 1, 1989" in resources
    )
    assert f"first ${nominal.general_annual} per year" in general
    assert f"first ${nominal.earned_annual} per year" in earned
    assert "proportionately smaller amounts for shorter periods" in general
    assert "proportionately smaller amounts for shorter periods" in earned
    assert "plus one-half of the remainder" in earned
    assert nominal.earned_share == Fraction(1, 2)
    assert Fraction(nominal.general_annual, 12) == 20
    assert Fraction(nominal.earned_annual, 12) == 65


def test_statute_restores_rounding_loss_and_uses_cpi_override_on_wage_basis():
    rule = _statutory_section("lii_42_1382f.html", "a")
    assert "but for the rounding" in rule
    assert "next lower multiple of $12" in rule
    assert (
        "wage increase percentage rather than the CPI increase percentage"
        in rule
    )
    assert "if greater" in rule
    # 1382f(a)'s reference is the subchapter II determination under 415(i).
    quarter = _statutory_section("lii_42_415.html", "i_1_A")
    assert (
        "calendar quarter ending on September 30 in each year after 1982"
        in quarter
    )


def test_installed_projection_reads_explicit_checkout(monkeypatch, tmp_path):
    monkeypatch.setattr(parameter_evidence, "ROOT", tmp_path)
    (row,) = project_parameters(
        last_realized_year=2026,
        cola_path=[COLAStep(2026, 3, "cpi", None)],
        root=ROOT,
    )
    for series, seed in seed_unrounded(2026, root=ROOT).items():
        assert getattr(row, series).annual_unrounded == seed * 103 / 100


def test_projection_from_2026_reads_real_seeds_and_reproduces_2027():
    projected = project_parameters(
        last_realized_year=2026,
        cola_path=(
            COLAStep(2026, read_cola_series()[2026], COLABasis.CPI, None),
        ),
    )
    assert len(projected) == 1
    result = projected[0]
    assert result.year == 2027
    history = next(row for row in read_history() if row.year == result.year)
    carry = seed_unrounded(2027)
    for series in ("individual", "couple", "essential_person"):
        amount = getattr(result, series)
        assert _cents(amount.annual_unrounded) == carry[series]
        assert amount.monthly == carry[series] // 12
        if series != "essential_person":
            assert amount.monthly == getattr(history, series)


@pytest.mark.parametrize("last_realized_year", [2026, 2027])
def test_projection_uses_the_explicit_realized_seed_under_zero_cola(
    last_realized_year,
):
    projected = project_parameters(
        last_realized_year=last_realized_year,
        cola_path=(COLAStep(last_realized_year, 0, COLABasis.CPI, None),),
    )
    assert len(projected) == 1
    result = projected[0]
    assert result.year == last_realized_year + 1
    carry = seed_unrounded(last_realized_year)
    for series in ("individual", "couple", "essential_person"):
        assert getattr(result, series) == annual_amount(carry[series])
