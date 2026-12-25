"""Tables count survey respondents, not their copies; all rows INVENTED."""

from __future__ import annotations

import hashlib
import json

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


def _scheme():
    return gb.derive_scheme(
        gb.MINT8_SCHEME,
        scheme_id="invented_respondents_test",
        title="INVENTED test composition",
        drop=[
            d.key
            for d in gb.MINT8_SCHEME.dimensions
            if d.key not in ("total", "sex")
        ],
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
    assignment = gb.assign_groups(
        frame, _scheme(), {"sex": "sex"}, key_columns=("person_id",)
    )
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


def _projection_rows(frame):
    """Two draws of each row; draw 1 pays 1 percent more in both cases."""
    parts = []
    for index in CONFIG.draw_indices:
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
    rows = _projection_rows(frame)
    assignment = gb.assign_groups(
        rows, _scheme(), {"sex": "sex"}, key_columns=("draw", "person_id")
    )
    return gb.tabulate_projection_breakdown(
        rows, assignment, data_provenance=gb.INVENTED, config=config
    )


def _profile(frame, config=CONFIG):
    return a7.tabulate_cola_age_profile(
        _projection_rows(frame), data_provenance=a7.INVENTED, config=config
    )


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


@pytest.mark.parametrize("gap", [None, np.nan, pd.NA, ""])
def test_a_missing_source_is_refused_without_an_id(gap):
    frame = with_copies(people(SIXTY_EACH))
    frame["source_person_id"] = frame["source_person_id"].astype(object)
    frame.at[3, "source_person_id"] = gap
    for call in (rp.respondent_ids, _static, _profile, _projection):
        with pytest.raises(rp.RespondentError) as caught:
            call(frame)
        assert caught.value.code == "SOURCE_PERSON_GAPS"
        assert "INV" not in str(caught.value)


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


# Tables that stay as they were --------------------------------------------------


def _rounded(value):
    """Twelve digits, so that another processor's last bit doesn't count."""
    if isinstance(value, dict):
        return {str(key): _rounded(item) for key, item in value.items()}
    if isinstance(value, list | tuple):
        return [_rounded(item) for item in value]
    return float(f"{value:.12g}") if isinstance(value, float) else value


#: Of these tables on the code before respondents were counted.
OLD_TABLES = "f8ecbe01a0c7e2d6906f58adb15a58455468f09a1f61c87c574cb53719af276e"

#: Of the same tables when everybody has a copy in the own sampling cluster.
COPIED_TABLES = (
    "6bd309efbde7d8e478e8e320ef4f0f28224c6ec6e075b2e3e6a1a10717ebce91"
)


def test_tables_with_copies_in_their_own_cluster_come_out_as_before():
    frame = with_copies(people(SIXTY_EACH, 7))
    text = json.dumps([_rounded(each) for each in _all_tables(frame)])
    assert hashlib.sha256(text.encode()).hexdigest() == COPIED_TABLES


def test_tables_without_copies_come_out_as_before():
    tables = [_rounded(each) for each in _all_tables(people(SIXTY_EACH, 7))]
    text = json.dumps(tables)
    assert '"rows"' not in text and '"respondents"' not in text
    assert hashlib.sha256(text.encode()).hexdigest() == OLD_TABLES
