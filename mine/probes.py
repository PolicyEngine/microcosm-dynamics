"""Cases worked by hand, for the three modules; invented data."""
import importlib.util
import math
import sys
from fractions import Fraction

import numpy as np
import pandas as pd
import pytest
from pandas.testing import assert_frame_equal


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


E = load("t_e", "tests/harness/test_career_change_score.py")
A = load("t_a", "tests/test_award_share_score.py")
G = load("t_g", "tests/open_population/test_gate_scoring.py")
score = A.score

# Earnings ------------------------------------------------------------------


def women(ids="ABCDE"):
    pay = [(10, 30, 2.5), (20, 20, 1.25), (40, 0, 0.75), (0, 5, 0.5), (0, 0, 1.75)]
    rows = []
    for name, (one, two, weight) in zip(ids, pay, strict=True):
        rows += [(name, 2020, 30, "female", one, weight), (name, 2021, 31, "female", two, 9)]
    return pd.DataFrame(rows, columns=E.COLUMNS)


def scored(rows):
    return E.score(E.a_set(rows), start_years=(2020,), index={2020: 2, 2021: 4}, bands=((30, 30),))


FORMS = {
    "plain": lambda f: f,
    "backwards": lambda f: f[::-1],
    "shuffled": lambda f: f.sample(frac=1, random_state=4),
    "nullable": lambda f: f.convert_dtypes(),
    "category": lambda f: f.assign(person_id=f["person_id"].astype("category")),
    "objects": lambda f: f.astype(object),
    "one label": lambda f: f.set_index(pd.Index([0] * len(f))),
    "short": lambda f: f.assign(weight=f["weight"].astype("float32"), earnings=f["earnings"].astype("float32")),
    "small ints": lambda f: f.assign(year=f["year"].astype("int16"), age=f["age"].astype("int8")),
}


@pytest.mark.parametrize("form", FORMS)
def test_earnings_by_hand(form):
    rows = FORMS[form](women())
    before = rows.copy(deep=True)
    one, two = scored(rows), scored(rows)
    assert_frame_equal(rows, before)
    assert_frame_equal(one.cells, two.cells)
    expected = {
        "stay": 3.75 / 4.5,
        "start": 0.5 / 2.25,
        "growth_mean": 2 / 3 * math.log(1.5) - math.log(2) / 3,
        "growth_sd": math.sqrt(2) / 3 * math.log(3),
        "persistence": -1.0,
    }
    # With two pairs, the higher start pay has the lower end pay: exactly -1.
    for name, value in expected.items():
        E.assert_cell(E.cell(one, name, band_low=30), value, value)
    E.assert_refused(E.cell(one, "rank_persistence", band_low=30), "too_few_people")


def test_earnings_ids_that_look_alike():
    # The text "1" and the number 1 are two people; 1 and 1.0 are one.
    rows = women(["1", 1, 2, 3, 4]).astype({"person_id": object})
    assert E.cell(scored(rows), "growth_mean", band_low=30)["people_reference"] == 2
    for ids in ([True, 1, 2, 3, 4], [5, 1, 2, 3, np.False_]):
        with pytest.raises(ValueError, match="person_id holds true"):
            E.a_set(women(ids).astype({"person_id": object}))
    flags = pd.array([True, None] * 5, dtype="boolean")
    with pytest.raises(ValueError, match="earnings holds true"):
        E.a_set(women().assign(earnings=flags))
    with pytest.raises(ValueError, match="holds true"):
        E.a_set(women().assign(source_person_id=pd.Categorical([True, False] * 5)))


def test_earnings_rows_changed_afterwards():
    rows = women()
    held = E.a_set(rows)
    rows["earnings"] = 7.0
    rows.loc[0, "person_id"] = "Z"
    got = E.score(held, start_years=(2020,), index={2020: 2, 2021: 4}, bands=((30, 30),))
    assert_frame_equal(got.cells, scored(women()).cells)


# Awards ----------------------------------------------------------------------


def halves(kind):
    return dict.fromkeys(score.CLAIM_GROUPS, kind(0)) | {"age62": kind(0.5), "age70plus": kind(0.5)}


@pytest.mark.parametrize("kind", [float, np.float16, np.float32, np.longdouble, Fraction])
def test_awards_by_hand(tmp_path, kind):
    row = A._score_hand_made(tmp_path, halves(kind)).rows[0]
    assert row.misplaced == pytest.approx(26 / 45, abs=1e-14)
    assert row.mean_age_gap == pytest.approx(17 / 18, abs=1e-12)


def test_awards_years(tmp_path):
    outcome = A._new(tmp_path)
    for last in (np.array(2022), np.int16(2022)):
        got = score.score_forecast(A._that_used(last), outcome, years=(2023,))
        assert got.last_year_used == 2022 and type(got.last_year_used) is int
    for last in (pd.Timestamp("2022-01-01"), pd.NaT, np.array([2022]), Fraction(2022), 2022j, b"2022", np.nan, pd.array([True])[0], np.array(True)):
        assert A._reason(score.score_forecast, A._that_used(last), outcome, years=(2023,)) == score.BAD_YEARS
    for years in ("2023", None, [None], [pd.NA], [np.nan], pd.Series([2023.0]), pd.array([2023, None])):
        assert A._reason(score.score_forecast, A._that_used(2022), outcome, years=years) == score.BAD_YEARS
    got = score.score_forecast(A._that_used(2022), outcome, years=pd.Series([2023, 2024]))
    assert got.counts == {score.SCORED: 2, score.NO_FORECAST: 2}


def test_awards_other_refusals(tmp_path):
    outcome = A._new(tmp_path)
    for flag in (True, np.True_):
        shares = dict.fromkeys(score.CLAIM_GROUPS, 0) | {"age62": flag}
        assert A._reason(A._score_hand_made, tmp_path, shares) == score.BAD_FORECAST
    for missing in (None, np.nan, pd.NA, np.float32("nan"), pd.NaT):
        shares = halves(float) | {"age63": missing}
        assert A._reason(A._score_hand_made, tmp_path, shares) == score.SHARE_MISSING
    for state in (np.str_("SCORED"), True, 0, float("nan"), b"NO_FORECAST"):
        for key in (("female", 2023), ("female", 2020)):
            wrong = score.ClaimForecast(score.LAST_ROW, 2022, {}, {key: state})
            assert A._reason(score.score_forecast, wrong, outcome, years=(2023,)) == score.BAD_FORECAST


def test_awards_the_callers_shares_stay(tmp_path):
    shares = {(sex, 2023): halves(np.float32) for sex in A.SEXES}
    forecast = score.ClaimForecast(score.LAST_ROW, 2022, shares)
    outcome = A._new(tmp_path)
    one = score.score_forecast(forecast, outcome, years=(2023,))
    assert all(type(v) is np.float32 for v in shares["male", 2023].values())
    shares["male", 2023]["age62"] = np.float32(0)
    assert one.rows[0].forecast["age62"] == 0.5
    assert A._reason(score.score_forecast, forecast, outcome, years=(2023,)) == score.BAD_FORECAST


drawn = A.drawn


def test_awards_trend_is_numpys_line(drawn):
    kept = refused = 0
    for one, _ in drawn:
        forecast = score.trend_forecast(one, fit_years=A.EARLIER, years=A.LATER[1:])
        x = np.array(A.EARLIER) - 2021
        for sex in A.SEXES:
            fit = [score.published_shares(one, sex, y) for y in A.EARLIER]
            for year in A.LATER[1:]:
                line = {g: np.polyval(np.polyfit(x, [float(r[g]) for r in fit], 1), year - 2021) for g in score.CLAIM_GROUPS}
                if all(0 <= v <= 1 for v in line.values()):
                    kept += 1
                    A._close(forecast.shares[sex, year], line, 1e-9)
                else:
                    refused += 1
                    assert forecast.refused[sex, year] == score.TREND_OUTSIDE_RANGE
    assert min(kept, refused) >= 50


# Gates -----------------------------------------------------------------------


def one_cell_score(tolerance, **draws):
    cells = [G._cell("a")]
    plan = G._plan(cells, allowances=G._allowances({"a": tolerance}), design=G.ReplicateDesign(4, 0.25, G.INVENTED))
    return G._line(G.score_gate(plan, pd.DataFrame(cells), G._values(**draws)), "a")


def test_gate_by_hand():
    draws = {"a": (100, [100] * 18 + [120], [99, 101, 99, 101])}
    line = one_cell_score(11.0, **draws)
    assert line[["distance", "simulation_error", "design_variance"]].tolist() == pytest.approx([1, 1, 1])
    assert line[["lower", "upper"]].tolist() == pytest.approx([-1.81665, 3.81665], abs=1e-5)
    assert line["verdict"] == "inside"
    assert one_cell_score(10.0, **draws)["reason"] == "simulation_error"


def big_plan():
    cells = [
        G._cell("diff", reference=1e6),
        G._survey("people", measure="difference", reference=100.0, reference_variance=1.0),
        G._survey("zlog", reference=200.0, reference_variance=100.0),
        G._cell("aside", eligible=False, reason="too_few"),
    ]
    rule = G._rule(G.Comparison.TWO_HALVES, ceiling=50.0)
    plan = G._plan(
        cells,
        survey_rules={"difference": rule, "log_ratio": rule},
        survey_spread=pd.DataFrame({"cell": ["people", "zlog"], "level": [100.0, 200.0], "variance": [1.0, 100.0]}),
        allowances=G._allowances({"diff": 0.05}),
        design=G.ReplicateDesign(6, 0.25, G.INVENTED),
        degrees=6,
    )
    return cells, plan


#: sd of a design move, sd of a seed draw, reference variance.
SPREADS = {"diff": (0.9e-3, 0.4e-3, 0.0), "people": (0.8, 0.5, 1.0), "zlog": (0.02, 0.01, 0.0025)}


def big_noise():
    planned = {"diff": (1e6, 1e6), "people": (100.0, 90.0), "zlog": (200.0, 180.0)}
    return pd.DataFrame(
        [
            {
                "cell": name,
                "reference": planned[name][0],
                "run": planned[name][1],
                "reference_variance": None if name == "diff" else ref,
                "design_variance": 6 * 0.25 * move**2,
                "seed_variance": one**2,
            }
            for name, (move, one, ref) in SPREADS.items()
        ]
    )


ERRORS = {"true": (0.0, 0.0, 0.0), "off": (0.0, 3.0, 0.1), "far": (0.02, 9.0, 0.0)}


def big_profiles():
    return pd.DataFrame(
        [
            {"profile": name, "cell": cell, "distance": error}
            for name, errors in ERRORS.items()
            for cell, error in zip(SPREADS, errors, strict=True)
        ]
    )


def verdicts(rates, profile):
    lines = rates[rates["profile"] == profile]
    return dict(zip(lines["verdict"], lines["share"], strict=True))


@pytest.mark.parametrize("profile", ERRORS)
def test_power_is_the_share_of_scored_gates(profile):
    cells, plan = big_plan()
    rng = np.random.default_rng(81)
    gates = 1500
    counts = dict.fromkeys(("inside", "outside", "too_imprecise"), 0)
    for _ in range(gates):
        frame = pd.DataFrame(cells).set_index("cell")
        draws = {"aside": (*G.DRAWS[:2], [104.0, 100.0, 103.0, 101.0, 102.0, 99.0])}
        for (name, (move, one, ref)), error in zip(SPREADS.items(), ERRORS[profile], strict=True):
            base = {"diff": 1e6, "people": 100.0, "zlog": 200.0}[name]
            noise = rng.normal() * math.sqrt(ref)
            run = error + rng.normal() * math.sqrt(1.5) * move
            chance = run + rng.normal(size=20) * one
            design = chance[0] + rng.normal(size=6) * move
            both = np.concatenate([chance, design])
            if name == "zlog":
                values, reference = base * np.exp(both), base * math.exp(noise)
                frame.loc[name, "reference_variance"] = ref * reference**2
            else:
                values, reference = base + both, base + noise
            frame.loc[name, "reference"] = reference
            values = values.tolist()
            draws[name] = (values[0], values[1:20], values[20:])
        got = G.score_gate(plan, frame.reset_index(), G._values(**draws))
        counts[got.verdict] += 1
    # The run's level is 90 to 100 percent of the reference's, far from rounding.
    rates = G.pass_rates(plan, big_noise(), big_profiles(), seed_repeats=19, trials=40_000, seed=5)
    found = verdicts(rates, profile)
    print(profile, found, {k: v / gates for k, v in counts.items()})
    for name, count in counts.items():
        assert found[name] == pytest.approx(count / gates, abs=0.045)


def test_power_in_any_order_and_type():
    _, plan = big_plan()
    noise, profiles = big_noise(), big_profiles()
    kept = noise.copy(deep=True), profiles.copy(deep=True)
    arguments = {"seed_repeats": 19, "trials": 3000, "seed": 5}
    first = G.pass_rates(plan, noise, profiles, **arguments)
    assert_frame_equal(noise, kept[0])
    assert_frame_equal(profiles, kept[1])
    assert_frame_equal(first, G.pass_rates(plan, noise, profiles, **arguments))
    forms = [
        noise[::-1],
        noise[[*noise.columns[::-1]]],
        noise.astype(object),
        noise.convert_dtypes(),
        noise.astype({"run": "float32", "reference": "int32"}),
        noise.set_index(pd.Index([3, 3, 3])),
    ]
    for form in forms:
        assert_frame_equal(first, G.pass_rates(plan, form, profiles, **arguments))
    assert_frame_equal(first, G.pass_rates(plan, noise, profiles, seed_repeats=np.int64(19), trials=np.int64(3000), seed=np.int64(5)))
    with pytest.raises(G.InvalidGateTable):
        G.pass_rates(plan, noise[:2], profiles, **arguments)
    with pytest.raises(G.LevelMissing):
        G.pass_rates(plan, noise.assign(run=[1e6, 90.0, None]), profiles, **arguments)
    for wrong in ("90", True, np.True_, [90.0]):
        with pytest.raises(G.InvalidGateTable):
            G.pass_rates(plan, noise.assign(run=pd.Series([1e6, 90.0, wrong], dtype=object)), profiles, **arguments)


def test_reported_logs():
    aside = {"measure": "log_ratio", "eligible": False, "reason": "too_few"}
    few = (1e-8, [1e-8] * 18, [1e-8] * 4)
    names = ["none", "nan", "inf", "zero_and_nan", "no_reference"]
    cells = [G._cell("a")] + [G._cell(n, **aside, reference=None if n == "no_reference" else 100.0) for n in names]
    plan = G._plan(cells, allowances=G._allowances({"a": 10.0}))
    draws = {
        "none": (few[0], [*few[1], 1e-8], few[2]),
        "nan": (few[0], [*few[1], None], few[2]),
        "inf": (few[0], [*few[1], math.inf], few[2]),
        "zero_and_nan": (0.0, [*few[1], None], few[2]),
        "no_reference": (few[0], [*few[1], 0.0], few[2]),
    }
    table = G.score_gate(plan, pd.DataFrame(cells), G._values(a=G.DRAWS, **draws)).table.set_index("cell")
    print(table.loc[names, ["distance", "simulation_error", "design_variance", "reason"]].to_string())
    assert table.loc["none", "distance"] == pytest.approx(math.log(1e-10))
    for name in names[1:]:
        assert math.isnan(table.loc[name, "distance"]) and math.isnan(table.loc[name, "simulation_error"])
    assert table.loc[["zero_and_nan", "no_reference"], "reason"].tolist() == ["too_few; no_log_ratio"] * 2
