"""Tables count survey respondents, not their copies; all rows INVENTED."""

from __future__ import annotations

import hashlib
import json
from itertools import combinations, permutations

import numpy as np
import pandas as pd
import pytest

from populace_dynamics.estimates import cola_age_profile as a7
from populace_dynamics.estimates import group_breakdown as gb
from populace_dynamics.group_breakdowns import respondents as rp

CONFIG = a7.ColaAgeProfileConfig(draw_indices=(0, 1))
DESIGN = pd.DataFrame({"stratum": [1, 1], "cluster": [1, 2]})
KINDS = ("share", "poverty", "benefit")
BELOW_100 = "ssa_disclosure_below_100"


def _scheme(keys=("total", "sex")):
    return gb.derive_scheme(
        gb.MINT8_SCHEME,
        scheme_id="invented_respondents_test",
        title="INVENTED test composition",
        drop=[d.key for d in gb.MINT8_SCHEME.dimensions if d.key not in keys],
    )


INCOME = "household_income_quintile"
WIDE = ("total", "sex", "age", INCOME)


def _assign(rows, key_columns):
    """Groups by sex, and by age and income if the rows have them."""
    if "income" not in rows.columns:
        return gb.assign_groups(
            rows, _scheme(), {"sex": "sex"}, key_columns=key_columns
        )
    return gb.assign_groups(
        rows,
        _scheme(WIDE),
        {"sex": "sex", "age": "age", INCOME: "income"},
        key_columns=key_columns,
        quintile_partition=("cluster",),
        unclassified_codes={"sex": ("not_asked",)},
    )


def people(sexes, seed=0, decreases=None):
    """One row for each respondent, two to a family; weights are even."""
    draw = np.random.default_rng(seed)
    n = len(sexes)
    base = draw.integers(500, 3_000, n).astype(float)
    if decreases is None:
        cut = draw.random(n) < 0.4
    else:
        cut = np.arange(n) < decreases
    return pd.DataFrame(
        {
            "person_id": np.arange(n),
            "family_unit_id": np.arange(n) // 2,
            "weight": 2.0 * draw.integers(1, 50, n),
            "sex": sexes,
            "birth_year": 1960,
            "stratum": 1,
            "cluster": 1 + (np.arange(n) // 2) % 2,
            "indicator": draw.random(n) < 0.3,
            "poor_baseline": draw.random(n) < 0.3,
            "poor_reform": draw.random(n) < 0.4,
            "benefit_base": base,
            "benefit_reform": np.where(cut, 0.9 * base, base),
        }
    )


def with_groups(frame, seed=0):
    """Ages and incomes too; some of each, and of sex, are unclassified."""
    draw = np.random.default_rng(1_000 + seed)
    n = len(frame)
    sexes = frame["sex"].to_numpy(dtype=object).copy()
    sexes[draw.random(n) < 0.1] = None
    sexes[draw.random(n) < 0.1] = "not_asked"
    income = draw.integers(10, 60, n) * 1_000.0
    income[draw.random(n) < 0.1] = np.nan
    return frame.assign(sex=sexes, age=draw.integers(55, 95, n), income=income)


def with_copies(frame, copied=None, times=2, share_weight=False):
    """``times`` rows for each respondent of ``copied``, new ids for each."""
    frame = frame.assign(
        source_person_id=[f"INV{i:05d}" for i in frame["person_id"]],
        support_clone_index=0,
    )
    copied = np.ones(len(frame), bool) if copied is None else copied
    parts = [frame]
    for index in range(1, times):
        copy = frame[copied].copy()
        copy["person_id"] += 10_000 * index
        copy["family_unit_id"] += 10_000 * index
        copy["support_clone_index"] = index
        parts.append(copy)
    out = pd.concat(parts, ignore_index=True)
    if share_weight:
        out["weight"] /= times
    return out


def _static(frame, kind="share", **options):
    frame = frame.reset_index(drop=True)
    frame.attrs["provenance_kind"] = gb.INVENTED
    assignment = _assign(frame, ("person_id",))
    options = {
        "design": DESIGN,
        "data_provenance": gb.INVENTED,
        **options,
    }
    if kind == "share":
        return gb.tabulate_share_breakdown(
            frame, assignment, indicator_column="indicator", **options
        )
    if kind == "poverty":
        return gb.tabulate_poverty_breakdown(frame, assignment, **options)
    return gb.tabulate_static_benefit_breakdown(frame, assignment, **options)


def _projection_rows(frame, draws=CONFIG.draw_indices):
    """Two draws of each row; draw 1 pays 1 percent more in both cases."""
    parts = []
    for index in draws:
        part = frame.copy()
        part.insert(0, "draw", index)
        for scenario in ("base", "reform"):
            part[f"benefit_{scenario}"] *= 1 + index / 100
            part[f"beneficiary_{scenario}"] = True
        part["benefit_components"] = [
            {"retired_worker": {"base": base, "reform": reform}}
            for base, reform in zip(
                part["benefit_base"], part["benefit_reform"], strict=True
            )
        ]
        parts.append(part)
    return pd.concat(parts, ignore_index=True)


def _projection(frame, config=CONFIG):
    return _project(_projection_rows(frame), config)


def _project(rows, config=CONFIG):
    return gb.tabulate_projection_breakdown(
        rows,
        _assign(rows, ("draw", "person_id")),
        data_provenance=gb.INVENTED,
        config=config,
    )


def _profile(frame, config=CONFIG):
    return _profile_of(_projection_rows(frame), config)


def _profile_of(rows, config=CONFIG):
    return a7.tabulate_cola_age_profile(
        rows, data_provenance=a7.INVENTED, config=config
    )


def _without_benefit(rows, mask, scenarios=("base", "reform")):
    """The rows of ``mask`` get nothing in these scenarios."""
    rows = rows.copy()
    for scenario in scenarios:
        rows.loc[mask, f"benefit_{scenario}"] = 0.0
        rows.loc[mask, f"beneficiary_{scenario}"] = False
    rows["benefit_components"] = [
        {"retired_worker": {"base": base, "reform": reform}}
        for base, reform in zip(
            rows["benefit_base"], rows["benefit_reform"], strict=True
        )
    ]
    return rows


def _all_tables(frame):
    yield from (_static(frame, kind).as_dict() for kind in KINDS)
    yield _projection(frame).as_dict()
    yield _profile(frame)


def _group_tables(frame):
    yield from (_static(frame, kind) for kind in KINDS)
    yield _projection(frame)


SIXTY_EACH = ["female"] * 60 + ["male"] * 60


# Hand cases -----------------------------------------------------------------


def test_sixty_respondents_and_their_copies_stay_below_100():
    for table in _group_tables(with_copies(people(SIXTY_EACH))):
        sex = table.dimension("sex")
        assert sex.ssa_subgroup_suppressed
        assert len(sex.suppressed_by) == 2
        for cell in sex.cells:
            assert cell.flags[BELOW_100]
            assert cell.counts["unweighted_n"] == 60
            for statistic in cell.statistics:
                assert (statistic.unweighted_n, statistic.rows) == (60, 120)
                assert statistic.as_dict()["rows"] == 120


def test_a_hundred_respondents_print_with_their_rows_beside():
    frame = with_copies(people(["female"] * 100), np.arange(100) < 40)
    for table in _group_tables(frame):
        cell = table.cell("sex", "female")
        assert not cell.flags[BELOW_100]
        assert cell.counts["unweighted_n"] == 100
        for statistic in cell.statistics:
            assert (statistic.unweighted_n, statistic.rows) == (100, 140)
    profile = _profile(frame)
    (cells,) = [
        group["cells"]
        for group in profile["groups"]
        if group["cells"][0]["n_base"]
    ]
    for cell in cells:
        for name in ("n_base", "n_reform", "n_alternative"):
            assert cell[name] == 100
            assert cell["rows"][name] == 140
    assert profile["input_summary"]["n_persons"] == 100


def test_nine_respondents_with_a_decrease_are_a_small_numerator():
    frame = with_copies(people(["female"] * 200, decreases=9))
    flag = "ssa_numerator_1_to_9"
    for table in (_static(frame, "benefit"), _projection(frame)):
        cell = table.cell("sex", "female")
        assert cell.flags[flag]
        assert cell.statistic(gb.PERCENT_DECREASE).flags[flag]
        assert not cell.flags[BELOW_100]
    static = _static(frame, "benefit").cell("sex", "female").counts
    assert static["numerators"]["n_decrease"] == 9
    assert static["rows"]["n_decrease"] == 18


def _raise_for_the_first(n, frame):
    """The first ``n`` respondents go from $100 to $101, the others stay."""
    raised = frame["person_id"] % 10_000 < n
    return frame.assign(
        weight=1.0,
        benefit_base=100.0,
        benefit_reform=np.where(raised, 101.0, 100.0),
    )


@pytest.mark.parametrize(("n", "small"), [(9, True), (10, False)])
def test_nine_respondents_with_an_increase_are_a_small_numerator(n, small):
    frame = _raise_for_the_first(n, with_copies(people(["female"] * 200)))
    # Draw 1 pays the same amounts as draw 0 here.
    rows = _raise_for_the_first(n, _projection_rows(frame))
    rows = _without_benefit(rows, np.zeros(len(rows), dtype=bool))
    flag = "ssa_numerator_1_to_9"
    static = _static(frame, "benefit").cell("sex", "female")
    projected = _project(rows).cell("sex", "female")
    for cell in (static, projected):
        assert cell.flags.get(flag, False) is small
        assert cell.statistic(gb.PERCENT_INCREASE).flags[flag] is small
        assert cell.statistic(gb.PERCENT_DECREASE).flags[flag] is False
        assert cell.statistic(gb.PERCENT_INCREASE).value == n / 2
    assert static.counts["numerators"] == {"n_decrease": 0, "n_increase": n}
    assert static.counts["rows"]["n_increase"] == 2 * n
    assert projected.counts["rows"]["n_increase"] == [2 * n, 2 * n]


def test_people_in_poverty_are_counted_as_respondents():
    frame = with_copies(people(["female"] * 100))
    own = frame["person_id"] % 10_000
    frame = frame.assign(poor_baseline=own < 9, poor_reform=own < 12)
    counts = _static(frame, "poverty").cell("sex", "female").counts
    poor = {"n_poor_current_law": 9, "n_poor_proposal": 12}
    assert counts["numerators"] == poor
    assert counts["rows"] == {
        "unweighted_n": 200,
        "n_poor_current_law": 18,
        "n_poor_proposal": 24,
    }


def test_unclassified_people_are_counted_as_respondents_too():
    # 30 of 90 have no sex on record, and everybody has a copy.
    sexes = ["female"] * 60 + [None] * 30
    for table in _group_tables(with_copies(people(sexes))):
        unclassified = table.dimension("sex").unclassified
        for counts in unclassified.get("per_draw", [unclassified]):
            names = set(counts["rows"])
            assert names
            assert {counts[name] for name in names} == {30}
            assert {counts["rows"][name] for name in names} == {60}


def test_reasons_count_each_respondent_once_for_each_reason():
    # Respondent 0 has no sex on record, respondent 1's copy wasn't asked.
    # Ages under 60 lie outside the bands, and respondent 2 has no income.
    frame = people(["female"] * 4).assign(
        age=[50, 65, 65, 65], income=[1.0, 2.0, np.nan, 4.0]
    )
    frame["sex"] = [None, None, "female", "female"]
    frame = with_copies(frame)
    frame.loc[frame["person_id"] == 10_001, "sex"] = "not_asked"
    reasons = {
        "total": ({}, {}),
        "sex": (
            {"code:not_asked": 1, "missing": 2},
            {"code:not_asked": 1, "missing": 3},
        ),
        "age": ({"outside_bands": 1}, {"outside_bands": 2}),
        INCOME: ({"missing": 1}, {"missing": 2}),
    }
    for table in _group_tables(frame):
        # A projection holds each row once in each of two draws.
        draws = 2 if table.kind == gb.PROJECTION_KIND else 1
        for listed in table.assignment["dimensions"]:
            key = listed["key"]
            respondents, rows = reasons[key]
            assert table.dimension(key).unclassified["reasons"] == respondents
            # The assignment is about rows, and says so.
            assert listed["unclassified_reasons"] == {
                reason: draws * times for reason, times in rows.items()
            }
    plain = frame.drop(columns=["source_person_id", "support_clone_index"])
    for table in _group_tables(plain):
        draws = 2 if table.kind == gb.PROJECTION_KIND else 1
        for key, (_, rows) in reasons.items():
            assert table.dimension(key).unclassified["reasons"] == {
                reason: draws * times for reason, times in rows.items()
            }


def _pay(rows, base, reform):
    """Rows of a projection with these amounts; nobody is paid $0."""
    rows = rows.assign(
        benefit_base=np.asarray(base, dtype=float),
        benefit_reform=np.asarray(reform, dtype=float),
    )
    for scenario in ("base", "reform"):
        rows[f"beneficiary_{scenario}"] = rows[f"benefit_{scenario}"] > 0
    return _without_benefit(rows, np.zeros(len(rows), dtype=bool))


@pytest.mark.parametrize("backwards", [False, True])
@pytest.mark.parametrize(
    ("first", "second", "inside"),
    [(1000, 0, 1), (0, 1000, 1), (0, 0, 0), (1000, 1000, 2)],
)
def test_reasons_count_only_people_with_a_benefit(
    first, second, inside, backwards
):
    # Two respondents have no sex on record, and each has a copy.
    frame = with_copies(people([None, None, "female", "male"]))
    amounts = np.tile([first, second, 500.0, 500.0], 2)
    frame = frame.assign(benefit_base=amounts, benefit_reform=amounts)
    if backwards:
        frame = frame[::-1].reset_index(drop=True)
    rows = _projection_rows(frame)
    rows = _pay(rows, rows["benefit_base"], rows["benefit_reform"])
    static = _static(frame, "benefit").dimension("sex").unclassified
    projected = _project(rows).dimension("sex").unclassified
    expected = {"missing": inside} if inside else {}
    assert static["reasons"] == projected["reasons"] == expected
    assert static["n_rows"] == 4
    assert static["unweighted_n"] == inside
    assert static["rows"]["unweighted_n"] == 2 * inside
    assert {each["n_current_law"] for each in projected["per_draw"]} == {
        inside
    }
    # Everybody is in the population of a share and of a poverty rate.
    for kind in ("share", "poverty"):
        unclassified = _static(frame, kind).dimension("sex").unclassified
        assert unclassified["reasons"] == {"missing": 2}
    # Without a source the rows count, with or without a benefit.
    plain = frame.drop(columns=["source_person_id", "support_clone_index"])
    unclassified = _static(plain, "benefit").dimension("sex").unclassified
    assert unclassified["reasons"] == {"missing": 4}


ZERO_TOO = a7.FLAGGED_RECIPIENT_INCLUDING_ZERO


@pytest.mark.parametrize(
    ("basis", "rule", "base", "reform", "inside"),
    [
        # A beneficiary with $0 is in a population only by this rule.
        (a7.SCENARIO_SPECIFIC, ZERO_TOO, 0.0, None, 2),
        (a7.SCENARIO_SPECIFIC, a7.POSITIVE_BENEFIT, 0.0, None, 0),
        # A benefit before the change is enough for a decrease.
        (a7.COMMON_RECIPIENTS, a7.POSITIVE_BENEFIT, 900.0, None, 2),
        # A benefit with the change only counts where scenarios differ.
        (a7.SCENARIO_SPECIFIC, a7.POSITIVE_BENEFIT, None, 900.0, 2),
        (a7.COMMON_RECIPIENTS, a7.POSITIVE_BENEFIT, None, 900.0, 0),
        (a7.BASELINE_RECIPIENTS, a7.POSITIVE_BENEFIT, None, 900.0, 0),
    ],
)
def test_reasons_of_a_projection_follow_its_populations(
    basis, rule, base, reform, inside
):
    config = a7.ColaAgeProfileConfig(
        draw_indices=(0, 1),
        allow_membership_difference=True,
        membership_basis=basis,
        recipient_rule=rule,
    )
    rows = _projection_rows(with_copies(people([None, None, "female"])))
    unknown = (rows["person_id"] % 10_000 < 2).to_numpy()
    # None stands for somebody who is no beneficiary.
    for scenario, amount in (("base", base), ("reform", reform)):
        rows.loc[unknown, f"benefit_{scenario}"] = amount or 0.0
        rows.loc[unknown, f"beneficiary_{scenario}"] = amount is not None
    rows = _without_benefit(rows, np.zeros(len(rows), dtype=bool))
    unclassified = _project(rows, config).dimension("sex").unclassified
    assert unclassified["reasons"] == ({"missing": inside} if inside else {})


def test_reasons_agree_with_plain_python():
    draw = np.random.default_rng(21)
    left_out = only_reform = 0
    for seed in range(20):
        frame = with_groups(people(["female"] * 60, seed), seed)
        frame = with_copies(frame, draw.random(60) < 0.6)
        n = len(frame)
        base = draw.choice([0.0, 0.0, 800.0, 900.0], n)
        reform = np.where(draw.random(n) < 0.8, base, 700.0)
        frame = frame.assign(benefit_base=base, benefit_reform=reform)
        rows = _projection_rows(frame)
        # Who has a benefit differs between the draws too.
        off = draw.random(len(rows)) < 0.3
        rows = _pay(
            rows,
            np.where(off, 0, rows["benefit_base"]),
            np.where(off, 0, rows["benefit_reform"]),
        )
        projected = _project(rows, SCENARIOS_DIFFER)
        for table, source, either in (
            (_static(frame, "benefit"), frame, False),
            (projected, rows, True),
        ):
            found = {}
            for row in source.to_dict("records"):
                sex = row["sex"]
                if sex == "female":
                    continue
                reason = "missing" if sex != "not_asked" else "code:not_asked"
                paid = row["benefit_base"] > 0
                only_reform += not paid and row["benefit_reform"] > 0
                if paid or (either and row["benefit_reform"] > 0):
                    who = found.setdefault(reason, set())
                    who.add(row["source_person_id"])
                else:
                    left_out += 1
            assert table.dimension("sex").unclassified["reasons"] == {
                reason: len(who) for reason, who in found.items()
            }
    assert left_out and only_reform


def _weights_by_draw(weights):
    """Three respondents, two rows each; ``weights`` by draw, then row.

    The first three rows are the respondents', the others their copies'.
    ``None`` leaves the row out of the draw.
    """
    frame = with_copies(people(["female"] * 3))
    rows = _projection_rows(frame, range(len(weights)))
    rows["weight"] = [weight for draw in weights for weight in draw]
    return rows[rows["weight"].notna()].reset_index(drop=True)


@pytest.mark.parametrize(
    ("first", "second", "varies", "same_people"),
    [
        # Each row weighs 1 in one draw and 2 in the other.
        ([1.0] * 6, [2.0] * 6, 3, True),
        # Only the last respondent weighs more, by one of two rows.
        ([1.0] * 6, [1.0] * 5 + [2.0], 1, True),
        # A small change is one too.
        ([1.0] * 6, [1.0] * 5 + [1.000001], 1, True),
        # The same total, shared in another way or by one row less.
        ([1.0, 1.0, 1.0, 3.0, 3.0, 3.0], [2.0] * 6, 0, True),
        ([1.0] * 6, [2.0, 2.0, 2.0, None, None, None], 0, True),
        # 0.1 + 0.7 isn't 0.8 in the last digit.
        ([0.1] * 3 + [0.7] * 3, [0.8] * 3 + [None] * 3, 0, True),
        # The last respondent isn't in the second draw.
        ([1.0] * 6, [1.0, 1.0, None, 1.0, 1.0, None], 0, False),
    ],
)
def test_the_profile_compares_respondents_between_draws(
    first, second, varies, same_people
):
    rows = _weights_by_draw([first, second])
    summary = _profile_of(rows)["input_summary"]
    assert summary["n_persons"] == 3
    assert summary["n_persons_weight_varies_across_draws"] == varies
    assert summary["person_sets_identical_across_draws"] is same_people


def test_the_profile_compares_each_draw_and_not_only_two():
    config = a7.ColaAgeProfileConfig(draw_indices=(0, 1, 2))
    # Two respondents weigh more in the middle draw only, and the last one
    # isn't in the last draw.
    middle, last = [2.0, 2.0, 1.0] * 2, [1.0, 1.0, None] * 2
    for weights, varies, same_people in (
        ([[1.0] * 6, middle, [1.0] * 6], 2, True),
        ([[1.0] * 6, [1.0] * 6, last], 0, False),
    ):
        rows = _weights_by_draw(weights)
        summary = _profile_of(rows, config)["input_summary"]
        assert summary["n_persons"] == 3
        assert summary["n_persons_weight_varies_across_draws"] == varies
        assert summary["person_sets_identical_across_draws"] is same_people


def test_without_a_source_the_profile_compares_rows_between_draws():
    marks = list(rp.RESPONDENT_COLUMNS[:2])
    rows = _weights_by_draw([[1.0] * 6, [2.0] * 5 + [None]])
    summary = _profile_of(rows.drop(columns=marks))["input_summary"]
    assert summary["n_persons"] == 6
    assert summary["n_persons_weight_varies_across_draws"] == 5
    assert summary["person_sets_identical_across_draws"] is False


SCENARIOS_DIFFER = a7.ColaAgeProfileConfig(
    draw_indices=(0, 1), allow_membership_difference=True
)


def test_the_smallest_count_brings_the_rows_of_its_own_draw():
    # Draw 0: two respondents in four rows. Draw 1: three in three rows.
    rows = _projection_rows(with_copies(people(["female"] * 3)))
    third = rows["source_person_id"] == "INV00002"
    copy = rows["support_clone_index"] == 1
    out = np.where(rows["draw"] == 0, third, copy)
    cell = _project(_without_benefit(rows, out)).cell("sex", "female")
    assert cell.counts["rows"]["n_current_law"] == [4, 3]
    for statistic in cell.statistics:
        assert (statistic.unweighted_n, statistic.rows) == (2, 4)


def test_the_ratio_takes_count_and_rows_from_one_scenario():
    # In both draws: two respondents in four rows under current law, and
    # three respondents in three rows with the change.
    rows = _projection_rows(with_copies(people(["female"] * 3)))
    third = rows["source_person_id"] == "INV00002"
    copy = rows["support_clone_index"] == 1
    rows = _without_benefit(rows, third, ("base",))
    rows = _without_benefit(rows, copy, ("reform",))
    cell = _project(rows, SCENARIOS_DIFFER).cell("sex", "female")
    ratio = cell.statistic(gb.RATIO_OF_SCENARIO_MEANS)
    assert (ratio.unweighted_n, ratio.rows) == (2, 4)
    assert ratio.uncertainty["unweighted_n_per_draw"] == [2, 2]


def test_the_smallest_count_and_its_rows_agree_with_plain_python():
    draw = np.random.default_rng(12)
    ties = apart = 0
    for seed in range(40):
        n = int(draw.integers(2, 7))
        rows = _projection_rows(
            with_copies(people(["female"] * n, seed), draw.random(n) < 0.6)
        )
        for scenario in ("base", "reform"):
            out = np.zeros(len(rows), dtype=bool)
            for index in CONFIG.draw_indices:
                # Some respondents drop out, or most of the copies do.
                who = rows["source_person_id"].isin(
                    [f"INV{i:05d}" for i in range(n) if draw.random() < 0.3]
                )
                if draw.random() < 0.5:
                    who = (rows["support_clone_index"] == 1) & (
                        draw.random(len(rows)) < 0.9
                    )
                out |= (who & (rows["draw"] == index)).to_numpy()
            rows = _without_benefit(rows, out, (scenario,))
        cell = _project(rows, SCENARIOS_DIFFER).cell("sex", "female")
        found = []
        for index in CONFIG.draw_indices:
            for scenario in ("base", "reform"):
                who = [
                    row["source_person_id"]
                    for row in rows.to_dict("records")
                    if row["draw"] == index and row[f"benefit_{scenario}"] > 0
                ]
                found.append((len(set(who)), len(who)))
        fewest = min(count for count, _ in found)
        of_these = {held for count, held in found if count == fewest}
        ties += len(of_these) > 1
        apart += min(of_these) > min(held for _, held in found)
        ratio = cell.statistic(gb.RATIO_OF_SCENARIO_MEANS)
        assert (ratio.unweighted_n, ratio.rows) == (fewest, min(of_these))
    # Both happen: a tie, and fewer rows beside a count that isn't smallest.
    assert ties and apart


@pytest.mark.parametrize("mark", rp.COPY_MARKS)
def test_copies_of_nobody_known_are_refused(mark):
    frame = people(SIXTY_EACH).assign(**{mark: 0})
    calls = [
        lambda: rp.respondent_ids(frame),
        lambda: _projection(frame),
        lambda: _profile(frame),
        *(lambda kind=kind: _static(frame, kind) for kind in KINDS),
    ]
    for call in calls:
        with pytest.raises(rp.RespondentError) as caught:
            call()
        assert caught.value.code == "SOURCE_PERSON_MISSING"


#: Kinds of blanks: space, tab, line end, no-break, wide and zero-width
#: space, a byte-order mark and a null character, line and paragraph ends.
BLANKS = (
    *(" ", "\t", "\r\n", "\u00a0", "\u3000", "\u200b", "\ufeff", "\x00"),
    *("\u2028", "\u2029"),
)
BYTE_BLANKS = (b" ", b"\t \r\n", b"\x00", b"\xa0", "\u3000".encode())
ALL_TABLES = (rp.respondent_ids, _static, _profile, _projection)


def _refused(call, frame, code):
    with pytest.raises(rp.RespondentError) as caught:
        call(frame)
    assert caught.value.code == code
    assert "INV" not in str(caught.value)
    return str(caught.value)


def _with_source(frame, change):
    """The frame with other source ids: ``change`` of the row and its id."""
    ids = [change(*each) for each in enumerate(frame["source_person_id"])]
    return frame.assign(source_person_id=pd.Series(ids, dtype=object))


@pytest.mark.parametrize(
    "gap",
    [None, np.nan, pd.NA, "", b"", *BLANKS, " \t\u00a0", *BYTE_BLANKS],
    ids=ascii,
)
def test_a_missing_source_is_refused_without_an_id(gap):
    frame = with_copies(people(SIXTY_EACH))
    frame = _with_source(frame, lambda row, own: gap if row == 3 else own)
    for call in ALL_TABLES:
        # A projection holds each row in two draws.
        twice = call in (_profile, _projection)
        message = _refused(call, frame, "SOURCE_PERSON_GAPS")
        assert ("2 of 480 rows" if twice else "1 of 240 rows") in message
    if not isinstance(gap, bytes):
        text = frame["source_person_id"].astype("string")
        for kind in ("string", "category"):
            typed = frame.assign(source_person_id=text.astype(kind))
            _refused(rp.respondent_codes, typed, "SOURCE_PERSON_GAPS")


@pytest.mark.parametrize("blank", [*BLANKS, *BYTE_BLANKS], ids=ascii)
def test_two_sources_that_differ_by_blanks_are_refused(blank):
    def same(own):
        return own.encode() if isinstance(blank, bytes) else own

    frame = with_copies(people(SIXTY_EACH))
    # Row 123 is the copy of respondent 3, and row 124 the one of 4.
    for pad in (
        lambda own: own + blank,
        lambda own: blank + own,
        lambda own: blank + own + blank,
    ):
        for some, number in (({123}, 2), ({123, 124}, 4)):
            padded = _with_source(
                frame,
                lambda row, own, some=some, pad=pad: (
                    pad(same(own)) if row in some else same(own)
                ),
            )
            for call in ALL_TABLES:
                message = _refused(call, padded, "SOURCE_PERSON_ALIKE")
                assert f"{number} different ids" in message


def test_padding_of_bytes_makes_no_respondent():
    # In Latin-1 these ids end in a letter, and A0 is a no-break space.
    # C2 A0 alone would be such a space in UTF-8, too.
    frame = with_copies(people(["female"] * 99, decreases=9))
    frame = _with_source(frame, lambda _, own: own.encode() + b"\xc2")
    cell = _static(frame, "benefit").cell("sex", "female")
    assert cell.counts["unweighted_n"] == 99
    assert cell.counts["numerators"]["n_decrease"] == 9
    # Row 102 is the copy of respondent 3, whose benefit goes down.
    padded = _with_source(
        frame, lambda row, own: own + b"\xa0" if row == 102 else own
    )
    for each in (padded, padded[::-1].reset_index(drop=True)):
        for call in ALL_TABLES:
            message = _refused(call, each, "SOURCE_PERSON_ALIKE")
            assert "2 different ids" in message


def test_ids_of_bytes_are_read_like_a_column_of_text():
    """Each pair of short ids: as bytes, and as text in one encoding."""
    # In UTF-8, C2 A0 is a no-break space and C3 A0 a letter.
    signs = (b"A", b" ", b"\xc2", b"\xc3", b"\xa0")
    short = [b"", *signs, *(a + b for a in signs for b in signs)]
    ids = [*short, *(b"A" + each for each in short if len(each) == 2)]

    def outcome(cells):
        column = pd.Series(cells, dtype=object)
        frame = pd.DataFrame({rp.SOURCE_PERSON: column})
        try:
            return rp.respondent_codes(frame).tolist()
        except rp.RespondentError as refusal:
            return str(refusal)

    seen = set()
    for pair in combinations(ids, 2):
        try:
            text = [each.decode("utf-8") for each in pair]
            encoding = "utf-8"
        except UnicodeDecodeError:
            text = [each.decode("latin-1") for each in pair]
            encoding = "latin-1"
        found = outcome(pair)
        assert found == outcome(text), pair
        assert found == outcome(pair[::-1]), pair
        seen.add((encoding, found if isinstance(found, str) else "two"))
    # In each encoding: two people, one gap, two gaps, and two alike.
    assert len(seen) == 8


def test_blanks_that_part_no_respondent_change_no_table():
    frame = with_copies(people(SIXTY_EACH))
    tables = list(_all_tables(frame))
    for change in (
        lambda _, own: own + "  ",
        lambda _, own: f"\t{own}".encode(),
        # Each respondent with a padding of its own, the same on each copy.
        lambda _, own: own + " " * (int(own[3:]) % 3),
        # Blanks inside an id belong to it.
        lambda _, own: f"INV {own[3:]}",
    ):
        assert list(_all_tables(_with_source(frame, change))) == tables
    inside = _with_source(frame, lambda _, own: own)
    inside.loc[3, "source_person_id"] = "INV 00003"
    assert rp.count_respondents(inside, np.ones(len(inside), bool)) == 121


def test_whole_numbers_name_respondents_too():
    frame = with_copies(people(SIXTY_EACH))
    numbers = frame.assign(
        source_person_id=frame["source_person_id"].str[3:].astype(int)
    )
    assert list(_all_tables(numbers)) == list(_all_tables(frame))


#: Two clusters in each of two strata.
FOUR_CLUSTERS = pd.DataFrame(
    {"stratum": [1, 1, 2, 2], "cluster": [1, 2, 1, 2]}
)


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("column", ["cluster", "stratum"])
def test_copies_in_another_sampling_cluster_are_refused(column, kind):
    frame = with_copies(people(SIXTY_EACH))
    copies = frame["support_clone_index"] == 1
    frame.loc[copies, column] = 3 - frame.loc[copies, column]
    with pytest.raises(rp.RespondentError) as caught:
        _static(frame, kind, design=FOUR_CLUSTERS)
    assert caught.value.code == "RESPONDENT_IN_TWO_CLUSTERS"
    assert "120 respondents" in str(caught.value)
    assert "INV" not in str(caught.value)


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("column", ["cluster", "stratum"])
def test_one_respondent_in_two_clusters_is_enough(column, kind):
    frame = with_copies(people(SIXTY_EACH))
    copy = frame.index[frame["person_id"] == 10_007]
    frame.loc[copy, column] = 3 - frame.loc[copy, column]
    with pytest.raises(rp.RespondentError) as caught:
        _static(frame, kind, design=FOUR_CLUSTERS)
    assert caught.value.code == "RESPONDENT_IN_TWO_CLUSTERS"
    assert ": 1 respondents" in str(caught.value)


def test_the_flag_for_1_to_9_cases_is_only_on_decrease_and_increase():
    frame = people(["female"] * 200, decreases=9)
    frame["indicator"] = np.arange(200) < 9
    frame["poor_baseline"] = frame["poor_reform"] = np.arange(200) < 9
    for each in (frame, with_copies(frame)):
        for table in _group_tables(each):
            flagged = {
                statistic.statistic
                for statistic in table.cell("sex", "female").statistics
                if "ssa_numerator_1_to_9" in statistic.flags
            }
            benefit = table.kind in (
                gb.PROJECTION_KIND,
                gb.STATIC_BENEFIT_KIND,
            )
            assert flagged == (
                {gb.PERCENT_DECREASE, gb.PERCENT_INCREASE}
                if benefit
                else set()
            )


def test_row_mappings_are_read_like_a_frame():
    rows = _projection_rows(with_copies(people(SIXTY_EACH)))
    options = {"data_provenance": a7.INVENTED, "config": CONFIG}
    records = rows.to_dict("records")
    assert a7.tabulate_cola_age_profile(
        records, **options
    ) == a7.tabulate_cola_age_profile(rows, **options)
    del records[5]["source_person_id"]
    with pytest.raises(rp.RespondentError, match="SOURCE_PERSON_GAPS"):
        a7.tabulate_cola_age_profile(records, **options)


# Splits -----------------------------------------------------------------------


def test_units_that_share_a_respondent_go_together():
    codes = np.array([0, 1, 1, 2, 2, 3])
    assert rp.linked_units([5, 4, 3, 3, 2, 9], codes) == [5, 2, 2, 2, 2, 9]
    assert rp.linked_units(["b", "a"], np.array([0, 0])) == ["a", "a"]
    assert rp.linked_units([5, 4], None) == [5, 4]
    # One unit shares a respondent with each of two others. All three go
    # together, in whichever order the rows come.
    rows = [(5, 0), (3, 0), (5, 1), (4, 1)]
    for each in permutations(rows):
        units, shared = zip(*each, strict=True)
        assert rp.linked_units(units, np.array(shared)) == [3, 3, 3, 3]


@pytest.mark.parametrize(
    "unit", [gb.FAMILY_UNIT, gb.PERSON, gb.FAMILY_UNIT_LINKED_BY_PERSON]
)
def test_halves_of_copied_people_differ_as_without_copies(unit):
    # The copy of a respondent carries half the weight, so over 200 splits
    # each gap is the one of the table without copies.
    frame = people(SIXTY_EACH, seed=4)
    seeds = tuple(range(200))
    plain, copied = (
        _static(each, floor_seeds=seeds, floor_split_unit=unit)
        .cell("total", "total")
        .statistic(gb.SHARE)
        .uncertainty["floor"]["mean"]
        for each in (frame, with_copies(frame, share_weight=True))
    )
    assert plain > 0
    assert copied == pytest.approx(plain, rel=1e-9)


@pytest.mark.parametrize("unit", [a7.FAMILY_UNIT, a7.PERSON])
def test_halves_of_copied_people_agree_in_projections(unit):
    config = a7.ColaAgeProfileConfig(
        draw_indices=(0, 1),
        floor_split_unit=unit,
        floor_seeds=tuple(range(40)),
    )
    frame = people(SIXTY_EACH, seed=5)
    copies = with_copies(frame, share_weight=True)
    plain, copied = (
        _projection(each, config)
        .cell("total", "total")
        .statistic(gb.PERCENT_DECREASE)
        .uncertainty["floor"]["mean"]
        for each in (frame, copies)
    )
    assert plain > 0
    assert copied == pytest.approx(plain, rel=1e-9)
    floors = [
        next(
            group[a7.RATIO_OF_SCENARIO_MEANS]["floor"]["mean"]
            for group in _profile(each, config)["groups"]
            if group["cells"][0]["n_base"]
        )
        for each in (frame, copies)
    ]
    assert floors[1] == pytest.approx(floors[0], rel=1e-9)


@pytest.mark.parametrize(
    ("unit", "together"),
    [
        (gb.FAMILY_UNIT, True),
        (gb.FAMILY_UNIT_LINKED_BY_PERSON, True),
        (gb.PERSON, False),
    ],
)
def test_only_a_split_by_family_keeps_a_couple_together(unit, together):
    # A couple with a copy of each. Only the first of them has a benefit
    # or gets less, so a split that parts the couple has a gap.
    frame = with_copies(people(["female"] * 2, decreases=1))
    frame["indicator"] = frame["person_id"] % 10_000 == 0
    seeds = tuple(range(20))
    tables = [
        _static(frame, floor_seeds=seeds, floor_split_unit=unit).cell(
            "total", "total"
        )
    ]
    if unit != gb.FAMILY_UNIT_LINKED_BY_PERSON:
        config = a7.ColaAgeProfileConfig(
            draw_indices=(0, 1), floor_split_unit=unit, floor_seeds=seeds
        )
        tables.append(_projection(frame, config).cell("total", "total"))
    names = (gb.SHARE, gb.PERCENT_DECREASE)[: len(tables)]
    for cell, name in zip(tables, names, strict=True):
        floor = cell.statistic(name).uncertainty["floor"]
        if together:
            assert floor["mean"] is None
            assert list(floor["dropped_seeds"]) == list(seeds)
        else:
            assert set(floor["values"]) == {100.0}


def test_the_note_says_what_a_split_keeps_together():
    for table in _group_tables(with_copies(people(SIXTY_EACH))):
        note = table.as_dict()["conventions"]["respondents"]
        assert "a respondent and all copies fall on one side of a" in note
        assert "a split by family, the default, also keeps" in note
        assert "together with their families" not in note


# Properties -------------------------------------------------------------------


def _agree(left, right, path=()):
    """The same table but for what tells of rows and copies."""
    if isinstance(left, dict):
        added = set(right) - set(left)
        assert added <= {"rows", "respondents"}, path
        assert not set(left) - set(right), path
        for key, value in left.items():
            if key in {
                "assignment",
                "n_rows",
                "n_rows_per_draw",
                "n_rows_by_age_group",
                "n_recipient_rows",
                "n_current_law_rows",
                "n_population_rows",
                "n_family_units",
                "extra_columns_ignored",
                "design_se",
            }:
                continue
            if key == "unweighted_n" and isinstance(value, str):
                continue
            _agree(value, right[key], (*path, key))
    elif isinstance(left, list | tuple):
        assert len(left) == len(right), path
        for index, (a, b) in enumerate(zip(left, right, strict=True)):
            _agree(a, b, (*path, index))
    elif isinstance(left, float):
        assert right == pytest.approx(left, rel=1e-9, abs=1e-9), path
    else:
        assert left == right, path


@pytest.mark.parametrize("times", [2, 3, 4])
def test_copies_with_shared_weight_change_no_number_and_no_flag(times):
    frame = people(["female"] * 70 + ["male"] * 130, seed=times)
    copies = with_copies(frame, times=times, share_weight=True)
    for plain, copied in zip(
        _all_tables(frame), _all_tables(copies), strict=True
    ):
        _agree(plain, copied)


def test_counts_agree_with_sets_of_ids_in_plain_python():
    draw = np.random.default_rng(11)
    for seed in range(50):
        n = int(draw.integers(2, 40))
        sexes = draw.choice(["female", "male"], n).tolist()
        frame = with_copies(people(sexes, seed), draw.random(n) < 0.5)
        frame = frame.sample(frac=1, random_state=seed)
        cells = _static(frame).dimension("sex").cells
        for cell in cells:
            members, receiving = set(), set()
            rows = 0
            for row in frame.to_dict("records"):
                if row["sex"] == cell.category:
                    rows += 1
                    members.add(row["source_person_id"])
                    if row["indicator"]:
                        receiving.add(row["source_person_id"])
            assert cell.counts["unweighted_n"] == len(members)
            assert cell.counts["rows"]["unweighted_n"] == rows
            assert cell.counts["numerators"]["n_indicator"] == len(receiving)
            mask = (frame["sex"] == cell.category).to_numpy()
            assert rp.count_respondents(frame, mask) == len(members)


def _unordered(table):
    """A table without what follows the order of the rows by design."""
    assignment = table.get("assignment")
    if assignment:
        assert assignment.pop("key_digest")
        for dimension in assignment["dimensions"]:
            dimension.get("quintile_partitions", []).sort(
                key=lambda each: each["partition"]["cluster"]
            )
    return table


def _differences(left, right, path=()):
    """Numbers with a point that differ; everything else has to agree."""
    assert type(left) is type(right), path
    if isinstance(left, dict):
        assert list(left) == list(right), path
        for key in left:
            yield from _differences(left[key], right[key], (*path, key))
    elif isinstance(left, list | tuple):
        assert len(left) == len(right), path
        for index, pair in enumerate(zip(left, right, strict=True)):
            yield from _differences(*pair, (*path, index))
    elif isinstance(left, float) and left != right:
        assert right == pytest.approx(left, rel=1e-9, abs=1e-12), path
        yield path
    else:
        assert left == right, path


@pytest.mark.parametrize("copied", [True, False])
def test_the_order_of_the_rows_changes_no_count_and_no_flag(copied):
    moved = set()
    for seed in range(4):
        frame = with_groups(people(["female"] * 50 + ["male"] * 49, seed))
        # Sevenths don't add up exactly, so a sum depends on the order.
        frame["weight"] /= 7
        if copied:
            frame = with_copies(frame, np.arange(99) % 3 > 0)
        mixed = frame.sample(frac=1, random_state=seed)
        for name, first, second in zip(
            (*KINDS, "projection", "profile"),
            _all_tables(frame),
            _all_tables(mixed),
            strict=True,
        ):
            found = _differences(_unordered(first), _unordered(second))
            moved |= {(name, path[-1]) for path in found}
    # The amounts of a projection come from exact sums.
    assert moved
    assert {name for name, _ in moved} <= set(KINDS)


def test_the_order_of_the_rows_changes_no_refusal():
    whole = with_copies(people(SIXTY_EACH))
    source = whole.columns.get_loc("source_person_id")
    gap, alike, crossed = whole.copy(), whole.copy(), whole.copy()
    gap.iloc[[3, 200], source] = " "
    alike.iloc[[123, 140], source] += " "
    # The copies of respondents 5 and 11.
    crossed.loc[[125, 131], "cluster"] = [
        3 - cluster for cluster in crossed.loc[[125, 131], "cluster"]
    ]
    for frame, code in (
        (gap, "SOURCE_PERSON_GAPS"),
        (alike, "SOURCE_PERSON_ALIKE"),
        (crossed, "RESPONDENT_IN_TWO_CLUSTERS"),
    ):
        messages = {
            _refused(_static, frame.sample(frac=1, random_state=seed), code)
            for seed in range(5)
        }
        assert len(messages) == 1


# Tables that stay as they were --------------------------------------------------


def _rounded(value):
    """Twelve digits, so that another processor's last bit doesn't count.

    So a smaller change doesn't show in the saved hashes below.
    """
    if isinstance(value, dict):
        return {str(key): _rounded(item) for key, item in value.items()}
    if isinstance(value, list | tuple):
        return [_rounded(item) for item in value]
    return float(f"{value:.12g}") if isinstance(value, float) else value


#: Of these tables on the code before respondents were counted.
OLD_TABLES = "f8ecbe01a0c7e2d6906f58adb15a58455468f09a1f61c87c574cb53719af276e"

#: Of the same tables when everybody has a copy in the own sampling cluster,
#: without the note on respondents, whose words can change.
COPIED_TABLES = (
    "85bbbda4c08c62a44ce64867ad11ac3c30ebfb6189faf069d40dfa5a9528a78b"
)


def test_tables_with_copies_in_their_own_cluster_come_out_as_before():
    frame = with_copies(people(SIXTY_EACH, 7))
    tables = [_rounded(each) for each in _all_tables(frame)]
    notes = [each["conventions"].pop("respondents", "") for each in tables]
    assert [bool(note) for note in notes] == [True] * 4 + [False]
    text = json.dumps(tables)
    assert hashlib.sha256(text.encode()).hexdigest() == COPIED_TABLES


#: Of the tables of ``_uneven_tables`` on the code before respondents were
#: counted in them.
OLD_UNEVEN_TABLES = (
    "680bca939e88d77c0dd49e700b70bbbc57d33b5e1fd4d3abbff1214a2f2d5bc8"
)


def _uneven_tables(seed=9, change=lambda frame: frame):
    """No source ids, but all that is counted by respondent with them.

    There are unclassified people for each reason, weights that differ
    between the draws, somebody who is in one draw only, and people with a
    benefit in one draw or one scenario only.
    """
    frame = change(with_groups(people(SIXTY_EACH, seed), seed))
    yield from (_static(frame, kind).as_dict() for kind in KINDS)
    draw = np.random.default_rng(seed)
    rows = _projection_rows(frame)
    rows["weight"] *= np.where(draw.random(len(rows)) < 0.2, 3, 1)
    rows = rows.drop(index=[130, 171]).reset_index(drop=True)
    rows = _without_benefit(rows, draw.random(len(rows)) < 0.2)
    yield _project(rows).as_dict()
    yield _profile_of(rows)
    for scenario in ("base", "reform"):
        out = draw.random(len(rows)) < 0.1
        rows = _without_benefit(rows, out, (scenario,))
    yield _project(rows, SCENARIOS_DIFFER).as_dict()
    yield _profile_of(rows, SCENARIOS_DIFFER)


def test_uneven_tables_without_copies_come_out_as_before():
    tables = [_rounded(each) for each in _uneven_tables()]
    summary = tables[4]["input_summary"]
    assert summary["n_persons_weight_varies_across_draws"] > 0
    assert summary["person_sets_identical_across_draws"] is False
    text = json.dumps(tables)
    for reason in ("code:not_asked", "missing", "outside_bands"):
        assert f'"{reason}": ' in text
    assert '"rows"' not in text and '"respondents"' not in text
    assert hashlib.sha256(text.encode()).hexdigest() == OLD_UNEVEN_TABLES


def test_tables_without_copies_come_out_as_before():
    tables = [_rounded(each) for each in _all_tables(people(SIXTY_EACH, 7))]
    text = json.dumps(tables)
    assert '"rows"' not in text and '"respondents"' not in text
    assert hashlib.sha256(text.encode()).hexdigest() == OLD_TABLES


def _without_marks(value):
    """Without what a table with source ids tells differently."""
    marks = ("rows", "respondents", "reasons", "extra_columns_ignored")
    if isinstance(value, dict):
        return {
            key: _without_marks(item)
            for key, item in value.items()
            if key not in marks
        }
    if isinstance(value, list | tuple):
        return [_without_marks(item) for item in value]
    return value


@pytest.mark.parametrize("seed", range(3))
def test_a_source_for_each_row_changes_no_last_digit(seed):
    """Unrounded, as both are made on one machine in one run."""

    def plain(frame):
        # Sevenths don't add up exactly, so last digits are at stake.
        return frame.assign(weight=frame["weight"] / 7)

    def named(frame):
        return with_copies(plain(frame), np.zeros(len(frame), dtype=bool))

    frame = people(SIXTY_EACH, seed)
    without = [*_all_tables(plain(frame)), *_uneven_tables(seed, plain)]
    with_source = [*_all_tables(named(frame)), *_uneven_tables(seed, named)]
    for left, right in zip(without, with_source, strict=True):
        assert json.dumps(left) != json.dumps(right)
        # Floats are written with all digits here.
        left, right = _without_marks(left), _without_marks(right)
        assert json.dumps(left) == json.dumps(right)
