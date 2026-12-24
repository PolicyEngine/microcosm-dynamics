"""The two-ratio mortality method against realized death probabilities.

Every method and realized table here is invented, except where a test
names the committed Trustees Report tables.
"""

from __future__ import annotations

import csv
import gzip
import importlib.util
import json
import math
from collections import defaultdict
from dataclasses import replace
from functools import cache
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from populace_dynamics.cola_track_a.mortality import (
    Tr2008YearAwareMortality,
    load_tr2008_mortality,
)
from populace_dynamics.data import tr2008, tr2026
from populace_dynamics.two_ratio_mortality_check import (
    RealizedMortality,
    TwoRatioCheckRefused,
    band_table,
    cohort_table,
    compare,
    life_expectancy_table,
    realized_from_trustees_2026,
)

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "report_two_ratio_mortality_check.py"
SOURCES = ROOT / "data" / "external" / "tr2026" / "sources"
SEXES = ("female", "male")
PARTS = ["base_table", "group_rate", "age_pattern", "cap"]
SPLIT = ["gap", *PARTS]
AGES = 120


def table(fill: float, changes: dict[int, float] | None = None, size=AGES):
    out = np.full(size, float(fill))
    for age, value in (changes or {}).items():
        out[age] = value
    return out


def invented_method(qx, ratios, *, cls=Tr2008YearAwareMortality, base=2004):
    by_sex = qx if isinstance(qx, dict) else dict.fromkeys(SEXES, qx)
    padded = {sex: np.append(q, q[-1]) for sex, q in by_sex.items()}
    return cls(
        qx_by_sex=padded,
        ratio_by_year=ratios,
        alternative="INVENTED",
        base_year=base,
    )


def invented_realized(base_q, q_by_year, ratio, *, base=2004):
    return RealizedMortality(
        base_year=base,
        base_q=dict.fromkeys(SEXES, base_q),
        q={(year, sex): q for year, q in q_by_year.items() for sex in SEXES},
        ratio=ratio,
        sources={},
    )


def flat_pair(years=(2010,)):
    """One in two dies at every age, on both sides."""
    ratios = dict.fromkeys(years, (1.0, 1.0))
    return (
        invented_method(table(0.5), ratios),
        invented_realized(
            table(0.5), dict.fromkeys(years, table(0.5)), ratios
        ),
    )


def cell(check, year, sex, age):
    rows = check.cells
    found = rows[
        (rows["year"] == year) & (rows["sex"] == sex) & (rows["age"] == age)
    ]
    assert len(found) == 1
    return found.iloc[0]


def refusal(call, reason, *, year=None, sex=None, age=None):
    with pytest.raises(TwoRatioCheckRefused) as caught:
        call()
    error = caught.value
    assert isinstance(error, ValueError)
    assert (error.reason, error.year, error.sex, error.age) == (
        reason,
        year,
        sex,
        age,
    )


@cache
def committed():
    years = range(2009, 2024)
    realized = realized_from_trustees_2026()
    return realized, compare(load_tr2008_mortality(years), realized, years)


# --- the split ------------------------------------------------------------


@pytest.mark.parametrize("sex", SEXES)
def test_split_uses_the_ratio_of_each_age_group(sex):
    method = invented_method(
        table(0.3, {64: 0.022, 65: 0.022}), {2010: (0.95, 0.9)}
    )
    realized = invented_realized(
        table(0.3, {64: 0.02, 65: 0.02}),
        {2010: table(0.3, {64: 0.0144, 65: 0.0144})},
        {2010: (0.85, 0.8)},
    )
    check = compare(method, realized, [2010])
    at_64, at_65 = (cell(check, 2010, sex, age) for age in (64, 65))
    assert at_64[["b", "r", "n", "R", "q"]].tolist() == [
        *(0.022, 0.95, 0.02, 0.85, 0.0144)
    ]
    assert at_65[["b", "r", "n", "R", "q"]].tolist() == [
        *(0.022, 0.9, 0.02, 0.8, 0.0144)
    ]
    assert at_64["p"] == pytest.approx(0.0209, abs=1e-15)
    assert at_64[SPLIT].tolist() == pytest.approx(
        [0.3725, 0.0953, 0.1112, 0.1660, 0], abs=5.1e-5
    )
    assert at_65[SPLIT].tolist() == pytest.approx(
        [0.3185, 0.0953, 0.1178, 0.1054, 0], abs=5.1e-5
    )


def test_split_shows_where_the_method_stops_at_one():
    method = invented_method(table(0.3, {90: 0.8}), {2010: (1.0, 1.5)})
    realized = invented_realized(
        table(0.3, {90: 0.8}),
        {2010: table(0.3, {90: 1.0})},
        {2010: (1.0, 1.5)},
    )
    row = cell(compare(method, realized, [2010]), 2010, "male", 90)
    assert row["p"] == 1.0
    assert row[SPLIT].tolist() == pytest.approx(
        [0, 0, 0, 0.1823, -0.1823], abs=5e-5
    )


def test_split_of_the_committed_tables_for_men_at_65_in_2010():
    realized, check = committed()
    assert realized.ratio[2010] == (248.5 / 270.2, 4641.9 / 5109.7)
    row = cell(check, 2010, "male", 65)
    assert row[["b", "r", "n", "R", "q", *SPLIT]].tolist() == pytest.approx(
        [
            *(0.017976, 1.0127, 0.017954, 0.9084, 0.016123),
            *(0.1214, 0.0012, 0.1086, 0.0115, 0),
        ],
        abs=1e-4,
    )


def test_cells_have_one_row_per_year_sex_and_age_in_order():
    _, check = committed()
    cells = check.cells
    assert cells.columns.tolist() == [
        *("year", "sex", "age", "b", "r", "p", "n", "R", "q"),
        *SPLIT,
    ]
    keys = list(cells[["year", "sex", "age"]].itertuples(index=False))
    assert [tuple(key) for key in keys] == [
        (year, sex, age)
        for year in range(2009, 2024)
        for sex in SEXES
        for age in range(AGES)
    ]
    assert np.abs(cells["gap"] - cells[PARTS].sum(axis=1)).max() < 1e-12


def test_realized_tables_name_their_sources():
    realized, _ = committed()
    assert realized.base_year == 2004
    assert set(realized.q) == {
        (y, s) for y in range(2009, 2024) for s in SEXES
    }
    keys = {
        f"{year} {name}"
        for year in (2004, *range(2009, 2024))
        for name in (*SEXES, "under_65", "65_and_over")
    }
    assert set(realized.sources) == keys
    for key, options in (
        ("2010 male", ("death_probability", 2010, {"sex": "male"})),
        ("2010 under_65", ("asadr", 2010, {"group": "under_65"})),
    ):
        series, year, qualifier = options
        origin = tr2026.value_provenance(series, year, **qualifier)
        text = realized.sources[key]
        for part in (origin.source, origin.source_file, origin.source_sha256):
            assert part in text


# --- the tables -----------------------------------------------------------


def test_band_weighs_ages_by_the_realized_survivors():
    method = invented_method(table(0.5, {65: 1.0}), {2010: (1.0, 1.0)})
    _, realized = flat_pair()
    bands = band_table(
        compare(method, realized, [2010]), periods=((2010, 2010),)
    )
    assert bands.columns.tolist() == [
        *("first_year", "last_year", "sex", "first_age", "last_age"),
        *("method", "realized", "percent"),
    ]
    assert len(bands) == 14
    old = bands["first_age"] == 65
    assert bands.loc[old, "percent"].tolist() == pytest.approx(
        [50.05, 50.05], abs=0.005
    )
    assert (bands.loc[~old, "percent"] == 0).all()
    assert bands.loc[bands["sex"] == "male", "realized"].sum() == (
        pytest.approx(100_000)
    )


def test_bands_add_up_the_years_of_a_period():
    _, check = committed()
    whole = band_table(check)
    assert list(whole.groupby(["first_year", "last_year"]).groups) == [
        (2009, 2019),
        (2020, 2023),
    ]
    single = band_table(check, periods=[(y, y) for y in range(2020, 2024)])
    summed = single.groupby(["sex", "first_age"])[["method", "realized"]].sum()
    late = whole[whole["first_year"] == 2020].set_index(["sex", "first_age"])
    pd.testing.assert_frame_equal(summed, late[["method", "realized"]])


def test_life_expectancy_at_65():
    ratios = {2010: (1.0, 0.8)}
    _, realized = flat_pair()
    table_ = life_expectancy_table(
        compare(invented_method(table(0.5), ratios), realized, [2010])
    )
    assert table_["sex"].tolist() == ["female", "male"]
    assert table_["method"].tolist() == pytest.approx([2.0, 2.0])
    assert table_["realized"].tolist() == pytest.approx([1.5, 1.5])
    assert table_["difference"].tolist() == pytest.approx([0.5, 0.5])


def test_cohort_grows_older_and_moves_through_the_years():
    method = invented_method(table(0.02), {2010: (0.5, 0.8), 2011: (0.5, 0.6)})
    realized = invented_realized(
        table(0.02),
        {2010: table(0.02), 2011: table(0.02)},
        dict.fromkeys((2010, 2011), (1.0, 1.0)),
    )
    cohorts = cohort_table(
        compare(method, realized, [2010, 2011]),
        start_ages=(64,),
        periods=((2010, 2011),),
    )
    assert cohorts["start_age"].tolist() == [64, 64]
    assert cohorts["method"].tolist() == pytest.approx([0.97812] * 2)
    assert cohorts["realized"].tolist() == pytest.approx([0.9604] * 2)
    assert cohorts["difference"].tolist() == pytest.approx([0.01772] * 2)


def test_tables_are_sorted_by_their_keys():
    _, check = committed()
    cohorts = cohort_table(
        check, start_ages=(85, 50), periods=((2009, 2023), (2009, 2019))
    )
    assert cohorts.equals(
        cohorts.sort_values(
            ["first_year", "last_year", "sex", "start_age"], ignore_index=True
        )
    )
    bands = band_table(check, periods=((2020, 2023), (2009, 2019)))
    assert bands.equals(band_table(check))
    assert len(cohort_table(check)) == 2 * 2 * 8


# --- refusals -------------------------------------------------------------


def test_projected_probabilities_are_not_realized():
    refusal(
        lambda: realized_from_trustees_2026(range(2009, 2025)),
        "year_not_realized",
        year=2024,
        sex="female",
    )
    refusal(
        lambda: realized_from_trustees_2026([2010], base_year=2024),
        "year_not_realized",
        year=2024,
        sex="female",
    )


def test_missing_years_and_sexes_are_refused():
    method, realized = flat_pair((2010, 2011))
    refusal(
        lambda: realized_from_trustees_2026([1850]),
        "year_missing",
        year=1850,
        sex="female",
    )
    refusal(
        lambda: compare(method, realized, [2010, 2012]),
        "year_missing",
        year=2012,
    )
    refusal(lambda: compare(method, realized, []), "year_missing")
    without_ratio = replace(realized, ratio={2010: (1.0, 1.0)})
    refusal(
        lambda: compare(method, without_ratio, [2010, 2011]),
        "year_missing",
        year=2011,
    )
    q = {key: v for key, v in realized.q.items() if key != (2011, "male")}
    refusal(
        lambda: compare(method, replace(realized, q=q), [2010, 2011]),
        "year_missing",
        year=2011,
        sex="male",
    )
    base_q = {"male": table(0.5)}
    refusal(
        lambda: compare(method, replace(realized, base_q=base_q), [2010]),
        "year_missing",
        year=2004,
        sex="female",
    )


@pytest.mark.parametrize("make", [band_table, cohort_table])
def test_a_period_with_an_uncovered_year_is_refused(make):
    method, realized = flat_pair((2010, 2012))
    check = compare(method, realized, [2010, 2012])
    refusal(
        lambda: make(check, periods=((2010, 2012),)),
        "year_missing",
        year=2011,
    )
    refusal(
        lambda: make(check, periods=((2012, 2010),)),
        "year_missing",
        year=2012,
    )


def test_different_base_years_are_refused():
    method, realized = flat_pair()
    refusal(
        lambda: compare(method, replace(realized, base_year=2005), [2010]),
        "base_year_differs",
        year=2005,
    )


@pytest.mark.parametrize("size", [119, 121])
def test_a_realized_table_needs_120_ages(size):
    method, realized = flat_pair()
    q = {**realized.q, (2010, "male"): table(0.5, size=size)}
    refusal(
        lambda: compare(method, replace(realized, q=q), [2010]),
        "ages_incomplete",
        year=2010,
        sex="male",
    )
    base_q = {**realized.base_q, "female": table(0.5, size=size)}
    refusal(
        lambda: compare(method, replace(realized, base_q=base_q), [2010]),
        "ages_incomplete",
        year=2004,
        sex="female",
    )


@pytest.mark.parametrize("bad", [math.nan, 0.0, -0.1, 1.1])
def test_unusable_probabilities_are_refused(bad):
    method, realized = flat_pair()
    broken = table(0.5, {70: bad})
    q = {**realized.q, (2010, "male"): broken}
    refusal(
        lambda: compare(method, replace(realized, q=q), [2010]),
        "value_unusable",
        year=2010,
        sex="male",
        age=70,
    )
    base_q = {**realized.base_q, "male": broken}
    refusal(
        lambda: compare(method, replace(realized, base_q=base_q), [2010]),
        "value_unusable",
        year=2004,
        sex="male",
        age=70,
    )


def test_a_zero_probability_of_the_method_is_refused():
    _, realized = flat_pair()
    method = invented_method(table(0.5, {3: 0.0}), {2010: (1.0, 1.0)})
    refusal(
        lambda: compare(method, realized, [2010]),
        "value_unusable",
        year=2004,
        sex="female",
        age=3,
    )


@pytest.mark.parametrize("bad", [0.0, -1.0, math.nan, math.inf])
@pytest.mark.parametrize("place, age", [(0, 0), (1, 65)])
def test_unusable_realized_ratios_are_refused(bad, place, age):
    method, realized = flat_pair()
    pair = [1.0, 1.0]
    pair[place] = bad
    refusal(
        lambda: compare(
            method, replace(realized, ratio={2010: tuple(pair)}), [2010]
        ),
        "value_unusable",
        year=2010,
        age=age,
    )


def test_a_band_without_realized_deaths_is_refused():
    method, _ = flat_pair()
    realized = invented_realized(
        table(0.5), {2010: table(0.5, {70: 1.0})}, {2010: (1.0, 1.0)}
    )
    check = compare(method, realized, [2010])
    refusal(
        lambda: band_table(check, periods=((2010, 2010),)),
        "value_unusable",
        year=2010,
        sex="female",
        age=75,
    )


def test_a_changed_method_is_refused():
    class Changed(Tr2008YearAwareMortality):
        def probabilities_for_year(self, frame, year):
            p = super().probabilities_for_year(frame, year)
            hit = (frame["age"] == 80) & (frame["sex"] == "male")
            return np.where(hit, p * (1 + 1e-8), p)

    _, realized = flat_pair()
    method = invented_method(table(0.5), {2010: (1.0, 1.0)}, cls=Changed)
    refusal(
        lambda: compare(method, realized, [2010]),
        "parts_do_not_add_up",
        year=2010,
        sex="male",
        age=80,
    )


def test_a_cohort_past_the_last_age_is_refused():
    method, realized = flat_pair((2010, 2011))
    check = compare(method, realized, [2010, 2011])
    periods = ((2010, 2011),)
    assert len(cohort_table(check, start_ages=(118,), periods=periods)) == 2
    for age in (119, -1):
        refusal(
            lambda age=age: cohort_table(
                check, start_ages=(age,), periods=periods
            ),
            "cohort_not_covered",
            year=2011 if age == 119 else 2010,
            age=age,
        )


# --- properties -----------------------------------------------------------


@cache
def drawn_pairs():
    rng = np.random.default_rng(20261224)
    pairs = []
    for _ in range(200):
        qx = {sex: rng.uniform(0.0005, 0.95, AGES) for sex in SEXES}
        ratios = {
            year: tuple(rng.uniform(0.6, 1.4, 2)) for year in (2010, 2011)
        }
        realized = RealizedMortality(
            base_year=2004,
            base_q={sex: rng.uniform(0.0005, 0.95, AGES) for sex in SEXES},
            q={
                (year, sex): rng.uniform(0.0005, 0.95, AGES)
                for year in (2010, 2011)
                for sex in SEXES
            },
            ratio={
                year: tuple(rng.uniform(0.6, 1.4, 2)) for year in (2010, 2011)
            },
            sources={},
        )
        pairs.append((qx, ratios, realized, float(rng.uniform(0.5, 0.99))))
    return pairs


def moved(before, after, column, by, where):
    change = after.cells[column] - before.cells[column]
    expected = np.where(where, by, 0.0)
    assert np.abs(change - expected).max() < 1e-12


def old_ages_of_2011(check):
    return (check.cells["year"] == 2011) & (check.cells["age"] >= 65)


def test_scaling_one_years_method_ratio_moves_gap_and_group_rate():
    years = [2010, 2011]
    capped_seen = 0
    for qx, ratios, realized, c in drawn_pairs():
        before = compare(invented_method(qx, ratios), realized, years)
        scaled = {**ratios, 2011: (ratios[2011][0], ratios[2011][1] * c)}
        after = compare(invented_method(qx, scaled), realized, years)
        where = old_ages_of_2011(before)
        capped = (before.cells["cap"] < 0) | (after.cells["cap"] < 0)
        capped_seen += int((capped & where).sum())
        moved(before, after, "group_rate", math.log(c), where)
        free = ~(capped & where)
        change = (after.cells["gap"] - before.cells["gap"])[free]
        expected = np.where(where, math.log(c), 0.0)[free]
        assert np.abs(change - expected).max() < 1e-12
        for column in ("base_table", "age_pattern"):
            moved(before, after, column, 0.0, where)
        assert (
            before.cells["cap"][free] - after.cells["cap"][free]
        ).abs().max() < 1e-12
    assert capped_seen > 0


def test_scaling_realized_inputs_moves_only_the_split():
    years = [2010, 2011]
    for qx, ratios, realized, c in drawn_pairs():
        method = invented_method(qx, ratios)
        before = compare(method, realized, years)
        everywhere = np.ones(len(before.cells), dtype=bool)
        base_q = {sex: q * c for sex, q in realized.base_q.items()}
        after = compare(method, replace(realized, base_q=base_q), years)
        moved(before, after, "base_table", -math.log(c), everywhere)
        moved(before, after, "age_pattern", math.log(c), everywhere)
        for column in ("gap", "group_rate", "cap"):
            moved(before, after, column, 0.0, everywhere)

        low, high = realized.ratio[2011]
        ratio = {**realized.ratio, 2011: (low, high * c)}
        after = compare(method, replace(realized, ratio=ratio), years)
        where = old_ages_of_2011(before)
        moved(before, after, "group_rate", -math.log(c), where)
        moved(before, after, "age_pattern", math.log(c), where)
        for column in ("gap", "base_table", "cap"):
            moved(before, after, column, 0.0, where)


def test_the_method_as_realized_shows_no_difference():
    years = [2010, 2011]
    for qx, ratios, _, _ in drawn_pairs():
        method = invented_method(qx, ratios)
        q = {}
        for year in years:
            for sex in SEXES:
                frame = pd.DataFrame({"age": range(AGES), "sex": sex})
                q[year, sex] = method.probabilities_for_year(frame, year)
        if any((values >= 1).any() for values in q.values()):
            # Nobody outlives a probability of one, so a later band
            # would have no deaths; keep this property to open tables.
            q = {key: np.minimum(v, 0.95) for key, v in q.items()}
            qx = {
                sex: np.minimum(v, 0.95 / 1.4 / 1.0001)
                for sex, v in qx.items()
            }
            method = invented_method(qx, ratios)
            q = {
                (year, sex): method.probabilities_for_year(
                    pd.DataFrame({"age": range(AGES), "sex": sex}), year
                )
                for year in years
                for sex in SEXES
            }
        same = RealizedMortality(
            base_year=2004, base_q=qx, q=q, ratio=ratios, sources={}
        )
        check = compare(method, same, years)
        periods = ((2010, 2011),)
        assert check.cells["gap"].abs().max() < 1e-12
        assert band_table(check, periods)["percent"].abs().max() < 1e-12
        for made in (
            life_expectancy_table(check),
            cohort_table(check, periods=periods),
        ):
            assert made["difference"].abs().max() < 1e-12


# --- the actuaries' own life tables ---------------------------------------


@cache
def actuaries_tables():
    """``l(x)`` and ``d(x)`` as printed, by year, sex and age."""
    survivors = defaultdict(dict)
    deaths = defaultdict(dict)
    for code, sex in (("F", "female"), ("M", "male")):
        name = f"PerLifeTables_{code}_Hist_TR2026.csv.gz"
        with gzip.open(SOURCES / name, "rt", encoding="utf-8") as handle:
            rows = list(csv.reader(handle))
        assert rows[4][:5] == ["Year", "x", "q(x)", "l(x)", "d(x)"]
        for row in rows[5:]:
            if row and 2009 <= int(row[0]) <= 2023:
                key = int(row[0]), sex
                survivors[key][int(row[1])] = float(row[3])
                deaths[key][int(row[1])] = float(row[4])
    assert len(survivors) == 30
    return survivors, deaths


def test_realized_deaths_match_the_actuaries_life_tables():
    _, check = committed()
    _, deaths = actuaries_tables()
    bands = band_table(check, periods=[(y, y) for y in range(2009, 2024)])
    assert len(bands) == 15 * 2 * 7
    for row in bands.itertuples():
        printed = deaths[row.first_year, row.sex]
        total = sum(printed[a] for a in range(row.first_age, row.last_age + 1))
        assert abs(row.realized - total) <= 4


def test_realized_cohorts_match_the_actuaries_life_tables():
    _, check = committed()
    survivors, _ = actuaries_tables()
    cohorts = cohort_table(check)
    assert len(cohorts) == 32
    for row in cohorts.itertuples():
        share = 1.0
        for k, year in enumerate(range(row.first_year, row.last_year + 1)):
            printed = survivors[year, row.sex]
            age = row.start_age + k
            share *= printed[age + 1] / printed[age]
        assert row.realized == pytest.approx(share, abs=1e-4)


# --- the script -----------------------------------------------------------


def load_script():
    spec = importlib.util.spec_from_file_location("two_ratio_report", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_script_writes_the_same_report_twice(tmp_path):
    main = load_script().main
    first, second = tmp_path / "a.json", tmp_path / "b.json"
    main(["--out", str(first)])
    main(["--out", str(second)])
    assert first.read_bytes() == second.read_bytes()
    with pytest.raises(FileExistsError):
        main(["--out", str(first)])
    assert first.read_bytes() == second.read_bytes()

    report = json.loads(first.read_text(encoding="utf-8"))
    realized, check = committed()
    assert len(report["cells"]) == len(check.cells)
    assert len(report["bands"]) == 28
    assert len(report["life_expectancy"]) == 30
    assert len(report["cohorts"]) == 32
    assert report["sources"] == realized.sources
    assert report["file_sha256"] == {
        "tr2008": dict(tr2008.FILE_SHA256),
        "tr2026": dict(tr2026.FILE_SHA256),
    }
    assert report["standing"] == ("Report only: no threshold, no pass or fail")
    text = first.read_text(encoding="utf-8")
    assert text == json.dumps(report, indent=1, sort_keys=True) + "\n"
