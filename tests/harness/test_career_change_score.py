"""Earnings growth and persistence in two sets of careers: invented data."""

from __future__ import annotations

import math

import numpy as np
import pandas as pd
import pytest
from scipy.stats import spearmanr

from populace_dynamics.harness.career_change_score import (
    CareerSet,
    CareersNotComparable,
    ScoreSettings,
    score_career_changes,
)

COLUMNS = ["person_id", "year", "age", "sex", "earnings", "weight"]
PAIR_CLASSES = [
    "start_unknown",
    "end_missing",
    "end_unknown",
    "neither",
    "stopped",
    "started",
    "both",
]
MEASURES = [
    "stay",
    "start",
    "growth_mean",
    "growth_sd",
    "persistence",
    "rank_persistence",
]
SIDES = ["reference", "candidate"]
UNKNOWN = float("nan")
LN2 = math.log(2)


def a_set(rows, copied_years=()):
    return CareerSet("a set", "labor income", rows, copied_years)


def careers(rows, name="a set", concept="labor income", copied_years=()):
    frame = pd.DataFrame(rows, columns=COLUMNS)
    return CareerSet(name, concept, frame, copied_years)


def score(
    reference,
    candidate=None,
    *,
    start_years=(2010,),
    horizon=1,
    bands=((25, 34),),
    min_people=1,
    index=None,
):
    """Score with an index of 1 in every year unless the test gives one."""
    return score_career_changes(
        reference,
        reference if candidate is None else candidate,
        ScoreSettings(start_years, horizon, bands, min_people),
        dict.fromkeys(range(2005, 2021), 1.0) if index is None else index,
    )


def cell(result, measure, *, band_low=25, sex="female"):
    cells = result.cells
    found = cells[
        (cells["measure"] == measure)
        & (cells["band_low"] == band_low)
        & (cells["sex"] == sex)
    ]
    assert len(found) == 1
    return found.iloc[0]


def assert_cell(found, reference, candidate):
    assert found["reference"] == pytest.approx(reference, abs=1e-9)
    assert found["candidate"] == pytest.approx(candidate, abs=1e-9)
    assert found["difference"] == pytest.approx(
        candidate - reference, abs=1e-9
    )
    assert found["refusal_reference"] == found["refusal_candidate"] == ""


def assert_refused(found, reason, side="reference"):
    assert found[f"refusal_{side}"] == reason
    assert math.isnan(found[side])
    assert math.isnan(found["difference"])


# --- case 1: every class, a changing weight and an index ------------------


def case_1(f_end=UNKNOWN):
    """Eight women of 34 in 2010; G comes back in 2013 and not in 2012."""
    women = [
        ("A", 20_000, 1, 2012, 44_000, 1),
        ("B", 40_000, 1, 2012, 44_000, 1),
        ("C", 10_000, 2, 2012, 0, 9),
        ("D", 0, 1, 2012, 11_000, 1),
        ("E", 0, 3, 2012, 0, 3),
        ("F", 30_000, 1, 2012, f_end, 1),
        ("G", 12_000, 2, 2013, 50_000, 2),
        ("H", UNKNOWN, 1, 2012, 5_000, 1),
    ]
    rows = []
    for person, start, weight, end_year, end, end_weight in women:
        rows.append((person, 2010, 34, "female", start, weight))
        age = 34 + end_year - 2010
        rows.append((person, end_year, age, "female", end, end_weight))
    return careers(rows)


def score_case_1():
    """F's pay in 2012 is unknown in the reference, known in the candidate."""
    return score(
        case_1(),
        case_1(f_end=33_000),
        horizon=2,
        index={2010: 100, 2012: 110},
    )


def test_case_1_shares_take_the_start_weight_and_leave_unknown_pay_out():
    result = score_case_1()
    assert_cell(cell(result, "stay"), 2 / 4, 3 / 5)
    assert_cell(cell(result, "start"), 1 / 4, 1 / 4)


def test_case_1_growth_is_measured_against_the_index():
    result = score_case_1()
    # A doubles; B stands still, and so does F in the candidate.
    assert_cell(cell(result, "growth_mean"), LN2 / 2, LN2 / 3)
    assert_cell(cell(result, "growth_sd"), LN2 / 2, LN2 * math.sqrt(2) / 3)


def test_case_1_persistence_is_refused_where_all_end_pay_is_equal():
    result = score_case_1()
    persistence = cell(result, "persistence")
    assert_refused(persistence, "no_spread")
    assert persistence["refusal_candidate"] == ""
    start, end = np.log([200, 400, 300]), np.log([400, 400, 300])
    assert persistence["candidate"] == pytest.approx(
        np.corrcoef(start, end)[0, 1], abs=1e-9
    )
    ranks = cell(result, "rank_persistence")
    assert_refused(ranks, "too_few_people")
    # Ranks 1, 3, 2 against 2.5, 2.5, 1.
    assert ranks["candidate"] == pytest.approx(0, abs=1e-9)


def test_case_1_counts_hold_every_row_once():
    counts = score_case_1().counts
    assert list(counts.columns) == [
        "set",
        "band_low",
        "band_high",
        "sex",
        "class",
        "rows",
        "weight",
    ]
    reference = counts[counts["set"] == "reference"]
    women = reference[reference["sex"] == "female"].set_index("class")
    assert list(women.index) == [*PAIR_CLASSES, "outside_bands", "other_year"]
    assert list(women["rows"]) == [1, 1, 1, 1, 1, 1, 2, 0, 8]
    assert list(women["weight"]) == [1, 2, 1, 3, 2, 1, 2, 0, 19]
    banded = women.loc[PAIR_CLASSES]
    assert (banded["band_low"] == 25).all()
    assert (banded["band_high"] == 34).all()
    others = women.loc[["outside_bands", "other_year"]]
    assert others[["band_low", "band_high"]].isna().all(axis=None)
    men = reference[reference["sex"] == "male"]
    assert len(men) == 9
    assert (men[["rows", "weight"]] == 0).all(axis=None)
    for _, group in counts.groupby("set"):
        assert group["rows"].sum() == 16
        assert group["weight"].sum() == 31


def test_case_1_cells_name_the_people_behind_each_measure():
    result = score_case_1()
    assert list(result.cells.columns) == [
        "band_low",
        "band_high",
        "sex",
        "measure",
        "reference",
        "candidate",
        "difference",
        "people_reference",
        "people_candidate",
        "refusal_reference",
        "refusal_candidate",
    ]
    assert list(result.cells["measure"]) == MEASURES * 2
    women = result.cells[result.cells["sex"] == "female"]
    assert list(women["people_reference"]) == [3, 2, 2, 2, 2, 2]
    assert list(women["people_candidate"]) == [4, 2, 3, 3, 3, 3]


# --- cases 2 to 4 ---------------------------------------------------------


def test_case_2_difference_is_candidate_minus_reference():
    start = [20_000, 40_000, 80_000, 160_000]
    swapped = [40_000, 20_000, 160_000, 80_000]

    def men(end, name):
        rows = [(i, 2010, 40, "male", pay, 1) for i, pay in enumerate(start)]
        rows += [(i, 2011, 41, "male", pay, 1) for i, pay in enumerate(end)]
        return careers(rows, name)

    result = score(
        men(swapped, "swapped"), men(start, "still"), bands=((35, 44),)
    )
    for measure in ("persistence", "rank_persistence"):
        found = cell(result, measure, band_low=35, sex="male")
        assert_cell(found, 0.6, 1.0)
        assert found["difference"] == pytest.approx(0.4, abs=1e-9)
    assert result.reference_name == "swapped"
    assert result.candidate_name == "still"
    assert result.concept == "labor income"
    assert result.settings == ScoreSettings((2010,), 1, ((35, 44),), 1)


def case_3():
    pay = [(2010, 44, 10_000), (2011, 45, 20_000), (2012, 46, 10_000)]
    return careers([(1, year, age, "female", p, 1) for year, age, p in pay])


def test_case_3_band_comes_from_the_age_in_the_start_year():
    result = score(
        case_3(), start_years=(2010, 2011), bands=((35, 44), (45, 54))
    )
    assert_cell(cell(result, "growth_mean", band_low=35), LN2, LN2)
    assert_cell(cell(result, "growth_mean", band_low=45), -LN2, -LN2)


def test_case_3_two_pairs_of_one_person_are_one_person():
    result = score(
        case_3(), start_years=(2010, 2011), bands=((35, 54),), min_people=2
    )
    found = cell(result, "growth_mean", band_low=35)
    assert_refused(found, "too_few_people")
    assert_refused(found, "too_few_people", side="candidate")
    assert found["people_reference"] == 1


def test_case_4_equal_pay_against_the_index_has_no_spread():
    index = {2010: 1_000, 2011: 1_100, 2012: 1_300}
    rows = [
        (person, year, 30 + year - 2010, "female", level / 3, 1)
        for person in range(4)
        for year, level in index.items()
    ]
    result = score(careers(rows), start_years=(2010, 2011), index=index)
    assert_refused(cell(result, "rank_persistence"), "no_spread")
    assert_refused(cell(result, "persistence"), "no_spread")
    assert_cell(cell(result, "growth_mean"), 0, 0)


@pytest.mark.parametrize("varied", [0, 1])  # start pay, end pay
def test_equal_pay_against_the_index_ties_at_the_start_and_at_the_end(varied):
    index = {2010: 1_000, 2011: 1_100, 2012: 1_300}
    rows = []
    for person, year in enumerate((2010, 2010, 2011, 2011)):
        pay = [index[year] / 3, index[year + 1] / 3]
        pay[varied] = 100 * (person + 1)
        rows.append((person, year, 30, "female", pay[0], 1))
        rows.append((person, year + 1, 31, "female", pay[1], 1))
    result = score(careers(rows), start_years=(2010, 2011), index=index)
    assert_refused(cell(result, "rank_persistence"), "no_spread")
    assert_refused(cell(result, "persistence"), "no_spread")


def test_equal_real_pay_ties_however_it_was_computed():
    """The logs of this pay lie on both sides of a step of 12 decimals."""
    index = {2010: 1_300, 2011: 1_000, 2012: 1_300}
    rows = [
        (person, year, 30 + year - 2010, "female", 23_712 / 7 * level, 1)
        for person in range(4)
        for year, level in index.items()
    ]
    result = score(careers(rows), start_years=(2010, 2011), index=index)
    assert_refused(cell(result, "rank_persistence"), "no_spread")
    assert_refused(cell(result, "persistence"), "no_spread")
    assert_cell(cell(result, "growth_mean"), 0, 0)
    assert_cell(cell(result, "growth_sd"), 0, 0)


def test_a_cent_on_ten_million_dollars_is_no_tie():
    pay = [10_000_000.00, 10_000_000.01, 10_000_000.02]
    rows = [
        (person, 2010 + n, 30 + n, "female", amount, 1)
        for person, amount in enumerate(pay)
        for n in (0, 1)
    ]
    assert_cell(cell(score(careers(rows)), "rank_persistence"), 1, 1)


def test_a_cent_on_two_hundred_million_dollars_is_a_tie():
    start = [200_000_000.00, 200_000_000.01, 200_000_000.02]
    result = score(careers(pairs(*zip(start, (100, 101, 102), strict=True))))
    assert_refused(cell(result, "rank_persistence"), "no_spread")
    assert_refused(cell(result, "persistence"), "no_spread")


def close_pay(step, others=()):
    """Three women; the first two's log pay is ``step`` apart in 2010.

    Their ranks are 1, 2, 3 at the start and 2, 1, 3 at the end, so the
    correlation is 0.5. With a tie at the start it's the root of 0.75.
    """
    women = [(0, 20_000), (step, 10_000), (1, 30_000)]
    rows = []
    for person, (log_pay, end) in enumerate(women):
        start = 10_000 * math.exp(log_pay)
        rows.append((person, 2010, 30, "female", start, 1))
        rows.append((person, 2011, 31, "female", end, 1))
    return careers([*rows, *others])


@pytest.mark.parametrize(
    ("step", "expected"),
    [(0.9e-10, math.sqrt(0.75)), (1.1e-10, 0.5)],
    ids=["below the threshold", "above the threshold"],
)
@pytest.mark.parametrize("turned", [False, True], ids=["start", "end"])
def test_pay_ties_below_the_threshold_only(step, expected, turned):
    held = close_pay(step)
    if turned:  # the same pay, with the years changed over
        rows = held.rows.assign(year=4021 - held.rows["year"], age=30)
        held = a_set(rows)
    result = score(held)
    assert_cell(cell(result, "rank_persistence"), expected, expected)


@pytest.mark.parametrize(
    ("sex", "age", "weight"),
    [("female", 30, 0), ("male", 30, 1), ("female", 40, 1)],
    ids=["weight zero", "a man", "another band"],
)
def test_nobody_outside_a_cell_ties_its_pay(sex, age, weight):
    """Someone's pay lies between that of two women who don't tie."""
    between = 10_000 * math.exp(0.8e-10)
    other = [
        ("other", 2010, age, sex, between, weight),
        ("other", 2011, age + 1, sex, 15_000, weight),
    ]
    result = score(
        close_pay(1.6e-10),
        close_pay(1.6e-10, other),
        bands=((25, 34), (35, 44)),
    )
    assert_cell(cell(result, "rank_persistence"), 0.5, 0.5)
    for measure in ("persistence", "growth_mean", "growth_sd"):
        found = cell(result, measure)
        assert found["reference"] == found["candidate"]


@pytest.mark.parametrize(
    ("sex", "weight"), [("female", 0), ("male", 1)], ids=["zero", "a man"]
)
def test_pay_between_two_women_leaves_their_correlation_at_one(sex, weight):
    women = pairs((40_000, 10), (40_000.000_006, 20), (40_000.000_006, 20))
    other = [
        ("other", 2010, 30, sex, 40_000.000_003, weight),
        ("other", 2011, 31, sex, 15, weight),
    ]
    result = score(careers(women), careers([*women, *other]))
    for measure in ("persistence", "rank_persistence"):
        assert_cell(cell(result, measure), 1, 1)


# --- refusals -------------------------------------------------------------


def pairs(*pay, weights=None):
    """Women of 30 in 2010, each with her pay in 2010 and in 2011."""
    weights = weights or [1] * len(pay)
    rows = []
    for person, (start, end) in enumerate(pay):
        weight = weights[person]
        rows.append((person, 2010, 30, "female", start, weight))
        rows.append((person, 2011, 31, "female", end, weight))
    return rows


def test_too_few_people_refuses_one_side_only():
    small = careers(pairs((10, 20), (20, 10)))
    large = careers(pairs((10, 20), (20, 10), (30, 30)))
    result = score(small, large, min_people=3)
    found = cell(result, "growth_mean")
    assert_refused(found, "too_few_people")
    assert found["refusal_candidate"] == ""
    assert math.isfinite(found["candidate"])
    # Nobody at all in the men's cells.
    men = result.cells[result.cells["sex"] == "male"]
    assert (men["refusal_reference"] == "too_few_people").all()
    assert (men["people_reference"] == 0).all()
    assert men["reference"].isna().all()


def drawn_careers(respondents):
    """Forty rows: 20 drawn women, two years each, from the respondents."""
    pay = [(100 + 7 * n % 50, 100 + 11 * n % 60) for n in range(19)]
    rows = pd.DataFrame(pairs(*pay, (0, 50)), columns=COLUMNS)
    rows["source_person_id"] = [
        f"respondent {person % respondents}" for person in rows["person_id"]
    ]
    assert len(rows) == 40
    return rows


def test_copies_of_a_respondent_are_one_person():
    rows = drawn_careers(respondents=4)
    plain = a_set(rows[COLUMNS])
    drawn = a_set(rows)
    result = score(plain, drawn, min_people=10)
    for measure in MEASURES:
        found = cell(result, measure)
        if measure == "start":  # one woman starts without pay
            assert found["people_reference"] == found["people_candidate"] == 1
            continue
        assert found["people_reference"] == 19
        assert found["refusal_reference"] == ""
        assert math.isfinite(found["reference"])
        assert found["people_candidate"] == 4
        assert_refused(found, "too_few_people", side="candidate")


def test_the_respondents_change_no_statistic_and_no_count():
    rows = drawn_careers(respondents=4)
    plain = a_set(rows[COLUMNS])
    drawn = a_set(rows)
    result = score(plain, drawn, min_people=1)
    women = result.cells[result.cells["sex"] == "female"]
    assert list(women["reference"]) == list(women["candidate"])
    assert (women["refusal_candidate"] == "").all()
    counts = result.counts.drop(columns="set")
    old, new = (counts[result.counts["set"] == side] for side in SIDES)
    assert old.reset_index(drop=True).equals(new.reset_index(drop=True))


def test_as_many_respondents_as_min_people_are_enough():
    drawn = a_set(drawn_careers(respondents=10))
    found = cell(score(drawn, min_people=10), "persistence")
    assert found["people_reference"] == 10
    assert found["refusal_reference"] == ""
    found = cell(score(drawn, min_people=11), "persistence")
    assert_refused(found, "too_few_people")


@pytest.mark.parametrize("mark", ["support_clone_index", "support_channel"])
def test_copies_of_nobody_known_are_refused(mark):
    rows = drawn_careers(respondents=4).assign(**{mark: 0})
    a_set(rows)
    with pytest.raises(CareersNotComparable) as caught:
        a_set(rows.drop(columns="source_person_id"))
    assert caught.value.reason == "source_person_missing"
    assert caught.value.details == {"marks": [mark]}


@pytest.mark.parametrize(
    "missing", [None, UNKNOWN, pd.NA, "", " \t", b"", b"  "]
)
def test_a_missing_respondent_is_refused(missing):
    rows = drawn_careers(respondents=4)
    rows["source_person_id"] = rows["source_person_id"].astype(object)
    rows.at[3, "source_person_id"] = missing
    with pytest.raises(CareersNotComparable) as caught:
        a_set(rows)
    assert caught.value.reason == "source_person_gaps"
    assert caught.value.details == {"rows": 1}


def test_rank_persistence_needs_three_pairs():
    result = score(careers(pairs((10, 20), (20, 10))))
    assert_refused(cell(result, "rank_persistence"), "too_few_people")
    assert_cell(cell(result, "persistence"), -1, -1)


def test_three_pairs_of_two_people_are_enough_for_ranks():
    pay = {"A": (10, 20, 40), "B": (30, 5, 0)}
    rows = [
        (person, 2010 + n, 30 + n, "female", earnings, 1)
        for person, years in pay.items()
        for n, earnings in enumerate(years)
    ]
    result = score(careers(rows), start_years=(2010, 2011), min_people=2)
    # Pairs (10, 20), (20, 40) and (30, 5): ranks 1, 2, 3 against 2, 3, 1.
    assert_cell(cell(result, "rank_persistence"), -0.5, -0.5)


def test_too_few_people_comes_before_no_spread():
    result = score(careers(pairs((10, 20), (10, 20), (10, 20))), min_people=4)
    for measure in ("persistence", "rank_persistence"):
        assert_refused(cell(result, measure), "too_few_people")


def test_no_spread_when_all_start_pay_or_all_end_pay_is_equal():
    for rows in (
        pairs((10, 20), (10, 30), (10, 40)),
        pairs((20, 10), (30, 10), (40, 10)),
    ):
        result = score(careers(rows))
        assert_refused(cell(result, "persistence"), "no_spread")
        assert_refused(cell(result, "rank_persistence"), "no_spread")
        assert cell(result, "growth_mean")["refusal_reference"] == ""


def test_concept_differs_stops_the_score():
    rows = pairs((10, 20))
    with pytest.raises(CareersNotComparable) as caught:
        score(careers(rows), careers(rows, concept="covered earnings"))
    assert caught.value.reason == "concept_differs"
    assert caught.value.details == {
        "reference": "labor income",
        "candidate": "covered earnings",
    }


@pytest.mark.parametrize("year", [2010, 2011])
@pytest.mark.parametrize("side", ["reference", "candidate"])
def test_years_not_covered_stops_the_score(side, year):
    rows = pairs((10, 20))
    short = careers([row for row in rows if row[1] != year])
    sets = {"reference": careers(rows), "candidate": careers(rows)}
    sets[side] = short
    with pytest.raises(CareersNotComparable) as caught:
        score(**sets)
    assert caught.value.reason == "years_not_covered"
    assert caught.value.details == {"set": side, "years": [year]}


def test_a_year_with_rows_of_unknown_pay_is_covered():
    result = score(careers(pairs((10, UNKNOWN))))
    counts = result.counts[result.counts["class"] == "end_unknown"]
    assert counts["rows"].sum() == 2  # one in each set
    assert_refused(cell(result, "stay"), "too_few_people")


@pytest.mark.parametrize("year", [2010, 2011])
def test_index_year_missing_stops_the_score(year):
    index = {2010: 1.0, 2011: 1.0}
    del index[year]
    with pytest.raises(CareersNotComparable) as caught:
        score(careers(pairs((10, 20))), index=index)
    assert caught.value.reason == "index_year_missing"
    assert caught.value.details == {"years": [year]}


def every_second_year(copied_years):
    """Pay drawn in 2010 and 2012, each time repeated in the next year."""
    drawn_pay = {2010: (100, 200, 400, 800), 2012: (200, 100, 800, 400)}
    rows = [
        (person, year + n, 30 + year + n - 2010, "female", amount, 1)
        for year, amounts in drawn_pay.items()
        for person, amount in enumerate(amounts)
        for n in (0, 1)
    ]
    return careers(rows, copied_years=copied_years)


@pytest.mark.parametrize("side", SIDES)
@pytest.mark.parametrize(
    ("starts", "copied"),
    [((2010,), [2011]), ((2011,), [2011]), ((2010, 2012), [2011, 2013])],
    ids=["at the end", "at the start", "two end years"],
)
def test_a_copied_start_or_end_year_stops_the_score(side, starts, copied):
    sets = dict.fromkeys(SIDES, every_second_year(()))
    sets[side] = every_second_year((2011, 2013))
    with pytest.raises(CareersNotComparable) as caught:
        score(**sets, start_years=starts)
    assert caught.value.reason == "years_copied"
    assert caught.value.details == {"set": side, "years": copied}


def test_the_years_that_were_drawn_are_scored():
    result = score(every_second_year((2011, 2013)), horizon=2)
    for measure in ("persistence", "rank_persistence"):
        assert_cell(cell(result, measure), 0.6, 0.6)


def test_a_set_has_to_say_which_years_are_copied():
    rows = pd.DataFrame(pairs((10, 20)), columns=COLUMNS)
    with pytest.raises(TypeError, match="copied_years"):
        CareerSet("a set", "labor income", rows)
    assert a_set(rows, [2011]).copied_years == (2011,)
    assert_plain_value_error(lambda: a_set(rows, (2010.5,)))
    assert_plain_value_error(lambda: a_set(rows, (True,)))


def assert_plain_value_error(call):
    with pytest.raises(ValueError) as caught:
        call()
    assert type(caught.value) is ValueError


#: Each pair is equal in Python, and pandas takes it for one value.
FLAGS = [(True, 1), (False, 0), (np.True_, 1), (np.False_, 0)]


@pytest.mark.parametrize(("flag", "number"), FLAGS)
def test_true_or_false_names_no_person(flag, number):
    """A flag would be paired with the pay of the person 1 or 0."""
    rows = pd.DataFrame(
        [
            (7, 2010, 30, "female", 10, 3),
            (number, 2011, 31, "female", 40, 3),
            (2, 2010, 30, "female", 20, 1),
            (2, 2011, 31, "female", 40, 1),
        ],
        columns=COLUMNS,
    )
    found = cell(score(a_set(rows)), "growth_mean")
    assert found["people_reference"] == 1
    assert found["reference"] == pytest.approx(LN2, abs=1e-9)
    rows["person_id"] = pd.Series([flag, number, 2, 2], dtype=object)
    with pytest.raises(ValueError, match="^person_id") as caught:
        a_set(rows)
    assert type(caught.value) is ValueError
    named = rows.assign(source_person_id=["a", "b", "c", "c"])
    assert_plain_value_error(lambda: a_set(named))


@pytest.mark.parametrize(("flag", "number"), FLAGS)
def test_true_or_false_names_no_respondent(flag, number):
    """Two respondents would count as one."""
    rows = pd.DataFrame(pairs((10, 20), (20, 10)), columns=COLUMNS)
    rows["source_person_id"] = [7, 7, number, number]
    found = cell(score(a_set(rows), min_people=2), "growth_mean")
    assert found["people_reference"] == 2
    named = pd.Series([flag, flag, number, number], dtype=object)
    with pytest.raises(ValueError, match="^source_person_id") as caught:
        a_set(rows.assign(source_person_id=named))
    assert type(caught.value) is ValueError


@pytest.mark.parametrize("dtype", [bool, "boolean", object, "category"])
@pytest.mark.parametrize("column", ["person_id", "source_person_id"])
def test_a_whole_column_of_true_or_false_names_nobody(column, dtype):
    rows = pd.DataFrame(pairs((10, 20), (20, 10)), columns=COLUMNS)
    flags = pd.Series([True, True, False, False], dtype=dtype)
    with pytest.raises(ValueError, match=f"^{column}"):
        a_set(rows.assign(**{column: flags}))


@pytest.mark.parametrize("column", ["year", "age", "earnings", "weight"])
def test_a_whole_column_of_true_or_false_holds_no_numbers(column):
    rows = pd.DataFrame(pairs((10, 20), (20, 10)), columns=COLUMNS)
    flags = pd.Series([True, False, True, False])
    assert_plain_value_error(lambda: a_set(rows.assign(**{column: flags})))


@pytest.mark.parametrize("flag", [True, False, np.True_])
@pytest.mark.parametrize(
    "column",
    ["person_id", "source_person_id", "year", "age", "earnings", "weight"],
)
def test_true_or_false_is_found_in_the_last_row_too(column, flag):
    rows = pd.DataFrame(pairs((10, 20), (20, 10)), columns=COLUMNS)
    rows["source_person_id"] = [5, 5, 6, 6]
    a_set(rows)
    rows[column] = rows[column].astype(object)
    rows.loc[3, column] = flag
    with pytest.raises(ValueError, match=f"^{column} holds true or false"):
        a_set(rows)


@pytest.mark.parametrize("named", ["person_id", "source_person_id"])
def test_a_text_and_a_number_that_look_alike_are_two_people(named):
    rows = pd.DataFrame(pairs((10, 20), (20, 10)), columns=COLUMNS)
    rows[named] = pd.Series(["1", "1", 1, 1.0], dtype=object)
    found = cell(score(a_set(rows), min_people=2), "growth_mean")
    assert found["people_reference"] == 2


@pytest.mark.parametrize("column", COLUMNS)
def test_a_missing_column_is_refused(column):
    rows = pd.DataFrame(pairs((10, 20)), columns=COLUMNS)
    assert_plain_value_error(lambda: a_set(rows.drop(columns=column)))


@pytest.mark.parametrize("column", [*COLUMNS, "source_person_id"])
def test_a_column_that_is_there_twice_is_refused(column):
    rows = pd.DataFrame(pairs((10, 20)), columns=COLUMNS)
    rows["source_person_id"] = "a"
    twice = pd.concat([rows, rows[[column]]], axis=1)
    assert_plain_value_error(lambda: a_set(twice))


@pytest.mark.parametrize(
    ("column", "value"),
    [
        ("person_id", None),
        ("year", None),
        ("year", 2010.5),
        ("age", None),
        ("age", 30.5),
        ("age", math.inf),
        ("sex", None),
        ("sex", "women"),
        ("sex", "male"),  # her other row says female
        ("earnings", -1),
        ("earnings", math.inf),
        ("earnings", "some"),
        ("weight", None),
        ("weight", -1),
        ("weight", math.inf),
        # True is 1 to Python, and no number here.
        ("year", True),
        ("age", True),
        ("earnings", True),
        ("earnings", False),
        ("weight", True),
        ("weight", np.True_),
    ],
)
def test_a_malformed_row_is_refused(column, value):
    rows = pd.DataFrame(pairs((10, 20), (30, 40)), columns=COLUMNS)
    a_set(rows)
    rows[column] = rows[column].astype(object)
    rows.loc[0, column] = value
    assert_plain_value_error(lambda: a_set(rows))


@pytest.mark.parametrize("blank", ["", " ", "\t\n", b"", b"  "])
def test_a_blank_person_is_refused(blank):
    """Two people without a name would be paired as one."""
    rows = pd.DataFrame(
        [
            (blank, 2010, 30, "female", 10, 1),
            (blank, 2011, 31, "female", 20, 1),
            ("B", 2010, 30, "female", 10, 1),
            ("B", 2011, 31, "female", 20, 1),
        ],
        columns=COLUMNS,
    )
    with pytest.raises(ValueError, match="person_id") as caught:
        a_set(rows)
    assert type(caught.value) is ValueError
    named = rows.assign(source_person_id=["a", "a", "B", "B"])
    assert_plain_value_error(lambda: a_set(named))


def test_a_blank_person_is_named_before_two_rows_for_one():
    rows = pd.DataFrame(pairs((10, 20), (20, 10)), columns=COLUMNS)
    with pytest.raises(ValueError, match="person_id"):
        a_set(rows.assign(person_id=" "))


def test_two_rows_for_a_person_and_year_are_refused():
    rows = pairs((10, 20))
    other_pay = (0, 2010, 30, "female", 15, 1)
    assert_plain_value_error(lambda: careers([*rows, rows[0]]))
    assert_plain_value_error(lambda: careers([*rows, other_pay]))


@pytest.mark.parametrize("blank", ["", "  ", None])
def test_a_set_without_a_name_or_concept_is_refused(blank):
    rows = pairs((10, 20))
    assert_plain_value_error(lambda: careers(rows, name=blank))
    assert_plain_value_error(lambda: careers(rows, concept=blank))


@pytest.mark.parametrize(
    "change",
    [
        {"start_years": ()},
        {"start_years": (2010, 2010)},
        {"start_years": (2011, 2010)},
        {"start_years": (2010.5,)},
        {"age_bands": ()},
        {"age_bands": ((25, 34), (25, 34))},
        {"age_bands": ((34, 25),)},
        {"age_bands": ((35, 44), (25, 34))},
        {"age_bands": ((25, 34), (34, 44))},
        {"age_bands": ((25, 34, 44),)},
        {"age_bands": ((25, 34.5),)},
        {"horizon": 0},
        {"horizon": 1.5},
        {"min_people": 0},
        {"min_people": 1.5},
        {"start_years": (True, 2010)},
        {"horizon": True},
        {"age_bands": ((False, True),)},
        {"min_people": True},
        {"min_people": np.True_},
    ],
)
def test_malformed_settings_are_refused(change):
    good = {
        "start_years": (2010, 2011),
        "horizon": 1,
        "age_bands": ((25, 34), (35, 44)),
        "min_people": 1,
    }
    ScoreSettings(**good)
    assert_plain_value_error(lambda: ScoreSettings(**{**good, **change}))


@pytest.mark.parametrize("year", [2011, 1990])  # 1990 isn't needed
@pytest.mark.parametrize("value", [0, -1, math.inf, UNKNOWN, None, True])
def test_an_index_value_must_be_positive_and_finite(value, year):
    index = {2010: 1.0, 2011: 1.0, year: value}
    assert_plain_value_error(
        lambda: score(careers(pairs((10, 20))), index=index)
    )


@pytest.mark.parametrize("flag", [True, False, np.True_])
def test_true_or_false_is_no_year_of_the_index(flag):
    index = {2010: 1.0, 2011: 1.0, flag: 1.0}
    assert_plain_value_error(
        lambda: score(careers(pairs((10, 20))), index=index)
    )


# --- how rows are held ----------------------------------------------------


def test_a_set_keeps_its_own_copy_and_the_score_changes_nothing():
    rows = pd.DataFrame(pairs((10, 20), (30, 40)), columns=COLUMNS)
    kept = a_set(rows)
    before = rows.copy()
    first = score(kept)
    rows["earnings"] = 0
    pd.testing.assert_frame_equal(kept.rows, before)
    pd.testing.assert_frame_equal(score(kept).cells, first.cells)


def test_rows_of_weight_zero_enter_the_counts_only():
    pay = ((10, 20), (20, 10), (30, 30), (5, 500), (5, 0), (0, 5))
    whole = careers(pairs(*pay[:3]))
    padded = careers(pairs(*pay, weights=[1, 1, 1, 0, 0, 0]))
    result = score(whole, padded)
    women = result.cells[result.cells["sex"] == "female"]
    for column in ("", "people_", "refusal_"):
        assert list(women[f"{column}reference"].astype(str)) == list(
            women[f"{column}candidate"].astype(str)
        )
    assert cell(result, "start")["refusal_candidate"] == "too_few_people"
    counts = result.counts[result.counts["set"] == "candidate"]
    women = counts[counts["sex"] == "female"].set_index("class")
    assert women.loc["both", "rows"] == 4
    assert women.loc["both", "weight"] == 3
    assert women.loc["stopped", "rows"] == women.loc["started", "rows"] == 1


def test_weights_count_with_their_fractions():
    """Cut to whole numbers, these weights give a half and a growth of ln 2."""
    one_stops = careers(pairs((10, 20), (10, 0), weights=[1.5, 1.25]))
    assert_cell(cell(score(one_stops), "stay"), 6 / 11, 6 / 11)
    one_starts = careers(pairs((0, 20), (0, 0), weights=[1.5, 1.25]))
    assert_cell(cell(score(one_starts), "start"), 6 / 11, 6 / 11)
    one_grows = score(careers(pairs((10, 20), (10, 10), weights=[1.5, 0.5])))
    mean, sd = 0.75 * LN2, math.sqrt(3) / 4 * LN2
    assert_cell(cell(one_grows, "growth_mean"), mean, mean)
    assert_cell(cell(one_grows, "growth_sd"), sd, sd)
    assert cell(one_grows, "growth_mean")["people_reference"] == 2


def test_a_band_holds_both_its_ends():
    rows = [
        (age, year, age + year - 2010, "female", 10, 1)
        for age in (24, 25, 34, 35)
        for year in (2010, 2011)
    ]
    counts = score(careers(rows)).counts
    women = counts[(counts["set"] == "reference") & (counts["sex"] != "male")]
    women = women.set_index("class")["rows"]
    assert women["both"] == 2
    assert women["outside_bands"] == 2
    assert women["other_year"] == 4


def test_a_band_can_hold_a_single_age():
    rows = [
        (age, 2010 + n, age + n, "female", 10, 1)
        for age in (29, 30, 31)
        for n in (0, 1)
    ]
    result = score(careers(rows), bands=((30, 30),))
    assert cell(result, "stay", band_low=30)["people_reference"] == 1


@pytest.mark.parametrize("missing", [None, UNKNOWN, pd.NA])
def test_unknown_pay_is_whatever_pandas_calls_missing(missing):
    rows = pd.DataFrame(pairs((10, 15), (10, 20)), columns=COLUMNS)
    rows["earnings"] = rows["earnings"].astype(object)
    rows.loc[1, "earnings"] = missing
    result = score(a_set(rows))
    assert_cell(cell(result, "growth_mean"), LN2, LN2)
    counts = result.counts.set_index("class").loc["end_unknown"]
    assert counts["rows"].sum() == 2  # one in each set


# --- drawn careers --------------------------------------------------------

DRAWN_BANDS = ((25, 34), (35, 44), (45, 60))
DRAWN_INDEX = {year: 100 * 1.03 ** (year - 2008) for year in range(2008, 2016)}


def drawn(seed, people=600):
    """Careers with zeros, unknowns, gaps and weights in quarters to 3."""
    rng = np.random.default_rng(seed)
    rows = []
    for person in range(people):
        sex = ("female", "male")[rng.integers(2)]
        birth = 2008 - rng.integers(20, 62)
        level = rng.normal(10.5, 0.6)
        for year in DRAWN_INDEX:
            kind = rng.random()
            if kind < 0.15:
                continue
            pay = round(math.exp(level + rng.normal(0, 0.4)), -2)
            if kind < 0.30:
                pay = 0.0
            elif kind < 0.40:
                pay = UNKNOWN
            weight = rng.integers(13) / 4
            rows.append((person, year, year - birth, sex, pay, weight))
    rng.shuffle(rows)
    return careers(rows)


def score_drawn():
    settings = {"start_years": (2009, 2010, 2012), "horizon": 2}
    sets = {"reference": drawn(20261224), "candidate": drawn(4)}
    return sets, score(
        **sets, **settings, bands=DRAWN_BANDS, index=DRAWN_INDEX
    )


def by_dictionary(rows, low, high, sex):
    """Each pair's class, weight and pay, found one person at a time."""
    pay = {(r.person_id, r.year): r.earnings for r in rows.itertuples()}
    found = []
    for r in rows.itertuples():
        if r.year not in (2009, 2010, 2012) or r.sex != sex:
            continue
        if not low <= r.age <= high:
            continue
        end = pay.get((r.person_id, r.year + 2), "no row")
        if math.isnan(r.earnings):
            held = "start_unknown"
        elif end == "no row":
            held = "end_missing"
        elif math.isnan(end):
            held = "end_unknown"
        elif r.earnings == 0:
            held = "started" if end > 0 else "neither"
        else:
            held = "both" if end > 0 else "stopped"
        x = y = None
        if held == "both":
            x = math.log(r.earnings / DRAWN_INDEX[r.year])
            y = math.log(end / DRAWN_INDEX[r.year + 2])
        found.append((held, r.weight, x, y))
    return found


def test_counts_add_up_to_every_row_and_all_weight():
    sets, result = score_drawn()
    for side, career_set in sets.items():
        counts = result.counts[result.counts["set"] == side]
        assert (counts["rows"] > 0).all()
        assert counts["rows"].sum() == len(career_set.rows)
        assert counts["weight"].sum() == career_set.rows["weight"].sum()


def test_scores_match_pairs_found_by_dictionary_and_plain_statistics():
    sets, result = score_drawn()
    for side, career_set in sets.items():
        for low, high in DRAWN_BANDS:
            for sex in ("female", "male"):
                found = by_dictionary(career_set.rows, low, high, sex)
                counts = result.counts[
                    (result.counts["set"] == side)
                    & (result.counts["band_low"] == low)
                    & (result.counts["sex"] == sex)
                ].set_index("class")
                for held in PAIR_CLASSES:
                    weights = [w for name, w, _, _ in found if name == held]
                    assert counts.loc[held, "rows"] == len(weights)
                    assert counts.loc[held, "weight"] == sum(weights)

                # Weights are in quarters, so four times one is a count.
                repeated = [
                    pair for pair in found for _ in range(int(4 * pair[1]))
                ]
                names = [name for name, _, _, _ in repeated]
                x = np.array([x for _, _, x, _ in repeated if x is not None])
                y = np.array([y for _, _, _, y in repeated if y is not None])
                stayed, stopped, started, neither = (
                    names.count(held)
                    for held in ("both", "stopped", "started", "neither")
                )
                assert len(x) == len(y) == stayed > 20
                expected = {
                    "stay": stayed / (stayed + stopped),
                    "start": started / (started + neither),
                    "growth_mean": np.mean(y - x),
                    "growth_sd": np.std(y - x),
                    "persistence": np.corrcoef(x, y)[0, 1],
                    "rank_persistence": spearmanr(x, y).statistic,
                }
                for measure, value in expected.items():
                    ours = cell(result, measure, band_low=low, sex=sex)[side]
                    assert ours == pytest.approx(value, abs=1e-9), measure


def planted(persistence, seed):
    """20,000 women whose log pay follows a first-order process."""
    rng = np.random.default_rng(seed)
    people = 20_000
    v = 0.6 * rng.standard_normal(people)
    years = []
    for year in (2010, 2011, 2012):
        if year > 2010:
            shock = 0.6 * math.sqrt(1 - persistence**2)
            v = persistence * v + shock * rng.standard_normal(people)
        years.append(
            pd.DataFrame(
                {
                    "person_id": np.arange(people),
                    "year": year,
                    "age": 30 + year - 2010,
                    "sex": "female",
                    "earnings": 40_000 * np.exp(v),
                    "weight": 1,
                }
            )
        )
    return CareerSet("drawn", "labor income", pd.concat(years), ())


def test_a_planted_change_in_persistence_shows():
    reference, candidate = planted(0.9, seed=1), planted(0.7, seed=2)
    next_year = score(reference, candidate, start_years=(2010, 2011))
    found = cell(next_year, "persistence")
    assert found["people_reference"] == 20_000
    assert found["difference"] == pytest.approx(-0.20, abs=0.03)
    in_two_years = cell(score(reference, candidate, horizon=2), "persistence")
    assert in_two_years["difference"] == pytest.approx(-0.32, abs=0.03)
