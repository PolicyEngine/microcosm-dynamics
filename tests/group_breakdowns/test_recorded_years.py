"""Averages over years on record, and fifths of them; people invented."""

from __future__ import annotations

import math
import random
from fractions import Fraction as F

import pandas as pd
import pytest

from populace_dynamics import career_coverage as cc
from populace_dynamics.estimates import lifetime_measures as lm
from populace_dynamics.group_breakdowns import recorded_years as ry

from ..track_b_gross_benefit_support import published_nawi, ssa_params

PARAMS = ssa_params(wage_base={1951: 1e9})
NAWI = published_nawi()
FLAT = ssa_params(
    nawi=dict.fromkeys(range(1951, 2060), 100.0), wage_base={1951: 1e9}
)
RULE = cc.CoverageRule(
    first_age=22,
    last_age=61,
    least_share=F(4, 5),
    unknown_years=cc.UnknownYears.OWN_MEAN,
    source="test",
)
WHOLE = lm.QuintileScope.WHOLE_POPULATION
KNOWN, UNKNOWN = cc.Origin.KNOWN, cc.Origin.UNKNOWN


def recorded(pid, birth, pay, *, claim_year=None, origins=None):
    origins = origins or {}
    years = {
        year: cc.CareerYear(amount, origins.get(year, KNOWN))
        for year, amount in pay.items()
    }
    return cc.RecordedCareer(
        cc.Person(pid, birth, "female", 1.0), years, claim_year
    )


def complete(items, nawi=NAWI, rule=RULE):
    return {
        item.person.person_id: cc.complete_career(item, rule, nawi)
        for item in items
    }


def table(births, **columns):
    n = len(births)
    return pd.DataFrame(
        {
            "person_id": list(births),
            "birth_year": list(births.values()),
            "sex": ["female"] * n,
            "weight": [1.0] * n,
        }
        | columns
    )


def married(*couples):
    """One marriage in force from the year given, by the first person."""
    return pd.DataFrame(
        [
            {
                "person_id": person,
                "marriage_order": 1,
                "start_year": start,
                "episode_end_year": pd.NA,
                "how_ended": "intact",
                "spouse_person_id": spouse,
            }
            for person, spouse, start in couples
        ],
        columns=[
            "person_id",
            "marriage_order",
            "start_year",
            "episode_end_year",
            "how_ended",
            "spouse_person_id",
        ],
    )


def average(careers, persons, marriages, params=PARAMS, year=2015, rule=RULE):
    return ry.averages_on_record(
        careers, persons, params, marriages, rule, analysis_year=year
    ).set_index("person_id")


# Hand cases -----------------------------------------------------------------

THREE = {2006: 60_000.0, 2008: 60_000.0, 2010: 60_000.0}


def test_six_years_of_forty_are_unclassified():
    filled = {2005: 60_000.0, 2007: 60_000.0, 2009: 60_000.0}
    her = recorded(
        1,
        1950,
        THREE | filled,
        origins=dict.fromkeys(filled, cc.Origin.FILLED),
    )
    careers = complete([her])
    assert careers[1].share_known == F(3, 40)
    assert careers[1].share_filled == F(3, 40)
    out = average(careers, table({1: 1950}), (married(), [1]))
    for name in ry.MEASURES:
        assert math.isnan(out.at[1, name])
        assert out.at[1, f"{name}_reason"] == "coverage_too_low"
    assert out.at[1, "share_known"] == out.at[1, "share_filled"] == 0.075


def test_known_years_without_pay_are_true_zeros():
    pay = dict.fromkeys(range(1972, 2011), 0.0) | THREE
    careers = complete([recorded(1, 1950, pay, claim_year=2011)])
    out = average(careers, table({1: 1950}), (married(), [1]))
    assert out.at[1, "n_ages_covered"] == 39
    assert out.at[1, "own"] == pytest.approx(4_748.30, abs=0.005)
    assert out.at[1, "shared"] == out.at[1, "own"]
    assert out.at[1, "own_reason"] is None


def _couple():
    births = {1: 1950, 2: 1950}
    pay = {1: 40_000.0, 2: 10_000.0}
    careers = complete(
        [
            recorded(pid, 1950, dict.fromkeys(range(1972, 2012), amount))
            for pid, amount in pay.items()
        ],
        FLAT.nawi,
    )
    return careers, table(births)


def test_nobody_without_a_marriage_record_counts_as_never_married():
    # She names him, and nobody has a marriage record for him.
    careers, persons = _couple()
    out = average(careers, persons, (married((2, 1, 1970)), [2]), FLAT)
    assert math.isnan(out.at[1, "shared"])
    assert out.at[1, "shared_reason"] == "marriage_history_unavailable"
    # At 10 percent, 40 years: 100,000 for her, and he had 160,000.
    assert out.at[2, "shared"] * 0.10 * 40 == pytest.approx(100_000)
    assert out.at[1, "own"] == 40_000


def test_a_record_without_a_marriage_is_never_married():
    careers, persons = _couple()
    out = average(careers, persons, (married(), [1, 2]), FLAT)
    assert list(out["shared"]) == [40_000, 10_000]


def test_a_spouse_without_a_career_leaves_the_shared_average_open():
    careers, persons = _couple()
    low = recorded(1, 1950, {1990: 40_000.0})
    careers |= complete([low], FLAT.nawi)
    marriages = (married((1, 2, 1970), (2, 1, 1970)), [1, 2])
    out = average(careers, persons, marriages, FLAT)
    assert out.at[2, "own"] == 10_000
    assert out.at[2, "shared_reason"] == "spouse_coverage_too_low"
    assert out.at[1, "shared_reason"] == "coverage_too_low"
    del careers[1]
    out = average(careers, persons, marriages, FLAT)
    assert out.at[2, "shared_reason"] == "spouse_no_record"
    assert out.at[1, "own_reason"] == "no_record"


def test_the_label_of_years_read_as_zero_stays_with_the_average():
    rule = cc.CoverageRule(22, 61, F(4, 5), cc.UnknownYears.ZERO, "test")
    pay = dict.fromkeys(range(1972, 2008), 10_000.0)
    careers = complete([recorded(1, 1950, pay)], FLAT.nawi, rule)
    out = average(careers, table({1: 1950}), (married(), [1]), FLAT, rule=rule)
    assert out.at[1, "own"] == 9_000
    assert out.at[1, "labels"] == cc.UNKNOWN_YEARS_AS_ZERO


def test_years_after_an_early_claim_are_not_read_as_zero():
    # On disability from 50: ages 50 to 61 are in no record.
    pay = dict.fromkeys(range(1972, 2000), 12_000.0)
    early = recorded(1, 1950, pay, claim_year=2000)
    careers = complete([early], FLAT.nawi)
    out = average(careers, table({1: 1950}), (married(), [1]), FLAT)
    assert math.isnan(out.at[1, "aime"])
    assert out.at[1, "aime_reason"] == "years_before_62_unknown"
    assert out.at[1, "own"] == 12_000


def test_the_first_average_is_that_of_a_full_record():
    pay = {year: NAWI[year] for year in range(1972, 2012)}
    careers = complete([recorded(1, 1950, pay)])
    out = average(careers, table({1: 1950}), (married(), [1]))
    career = pd.DataFrame(
        {"person_id": 1, "year": list(pay), "earnings": list(pay.values())}
    )
    expected = lm.initial_aime_at_62(
        career,
        table({1: 1950}),
        PARAMS,
        analysis_year=2015,
        convention=lm.AIME_CONVENTIONS["mint8_initial_aime"],
    ).frame["aime"]
    assert out.at[1, "aime"] == expected[0]


def test_only_the_married_years_are_shared():
    # Married from 1980, divorced in 1990: ten years at 25,000 each.
    careers, persons = _couple()
    episodes = married((1, 2, 1980), (2, 1, 1980))
    episodes["episode_end_year"] = 1990
    episodes["how_ended"] = "divorce"
    out = average(careers, persons, (episodes, [1, 2]), FLAT)
    assert list(out["shared"]) == [36_250, 13_750]
    assert list(out["own"]) == [40_000, 10_000]


@pytest.mark.parametrize("years, reason", [(32, None), (31, "coverage")])
def test_four_fifths_of_the_years_are_just_enough(years, reason):
    pay = dict.fromkeys(range(1972, 1972 + years), 10_000.0)
    careers = complete([recorded(1, 1950, pay)], FLAT.nawi)
    out = average(careers, table({1: 1950}), (married(), [1]), FLAT)
    assert (out.at[1, "own_reason"] or "").startswith(reason or "")
    assert math.isnan(out.at[1, "own"]) is (reason is not None)


# Refusals ---------------------------------------------------------------------


def _refused(code, function, *args, **kwargs):
    with pytest.raises(ry.RecordedYearsError) as caught:
        function(*args, **kwargs)
    assert caught.value.code == code
    assert "4711" not in str(caught.value)


def test_refusals_by_name_and_without_an_id():
    persons = table({4711: 1950})
    marriages = (married(), [4711])
    pay = dict.fromkeys(range(1972, 2012), 10_000.0)
    good = complete([recorded(4711, 1950, pay)], FLAT.nawi)
    for rule in (None, F(4, 5)):
        _refused(
            "COVERAGE_RULE_MISSING",
            average,
            good,
            persons,
            marriages,
            FLAT,
            rule=rule,
        )
    for bare in (pay, None, recorded(4711, 1950, pay)):
        _refused(
            "ORIGIN_MISSING", average, {4711: bare}, persons, marriages, FLAT
        )
    # The careers of another person, or of another rule.
    _refused(
        "ORIGIN_MISSING",
        average,
        complete([recorded(1, 1950, pay)]) | {4711: good[4711], 1: good[4711]},
        persons,
        marriages,
        FLAT,
    )
    zero = cc.CoverageRule(22, 61, F(1, 2), cc.UnknownYears.ZERO, "test")
    fewer = {year: 1.0 for year in range(1972, 1995)}
    other = complete([recorded(4711, 1950, fewer)], FLAT.nawi, zero)
    _refused("COVERAGE_RULE_MISSING", average, other, persons, marriages, FLAT)


# Fifths -----------------------------------------------------------------------


def _population(seed, n=60, gap=0.1):
    draw = random.Random(seed)
    items, births, couples, history = [], {}, [], []
    for pid in range(1, n + 1):
        births[pid] = 1950
        pay = {
            year: 100.0 * draw.randrange(400)
            for year in range(1972, 2012)
            if draw.random() > gap * draw.random() * 2
        }
        items.append(recorded(pid, 1950, pay))
        if pid % 2 == 0 and draw.random() < 0.7:
            couples += [(pid, pid - 1, 1975), (pid - 1, pid, 1975)]
        if draw.random() < 0.9:
            history.append(pid)
    persons = table(
        births,
        sex=[draw.choice(["male", "female"]) for _ in births],
        weight=[float(draw.randrange(1, 9)) for _ in births],
    )
    return items, persons, (married(*couples), history)


def fifths(items, persons, marriages, measure, **kwargs):
    out = average(complete(items, FLAT.nawi), persons, marriages, FLAT)
    return ry.fifths_on_record(
        out.reset_index(),
        persons,
        measure,
        year=2015,
        scope=WHOLE,
        **kwargs,
    )


@pytest.mark.parametrize("measure", ry.MEASURES)
def test_classified_and_unclassified_weight_add_up(measure):
    items, persons, marriages = _population(3, gap=0.25)
    result = fifths(items, persons, marriages, measure)
    ranked = result.fifth != lm.NOT_COMPUTED
    left = result.unclassified
    assert 5 < ranked.sum() < len(persons)
    assert left["people"].sum() + ranked.sum() == len(persons)
    assert left["weight"].sum() + persons["weight"][
        ranked.to_numpy()
    ].sum() == pytest.approx(persons["weight"].sum())
    assert left["reason"].notna().all()
    assert set(left["age"]) == {65}
    assert "rows" not in left


def test_more_unknown_years_never_classify_anybody():
    draw = random.Random(9)
    moved = 0
    for seed in range(6):
        items, persons, marriages = _population(seed, n=30, gap=0.2)
        fewer = [
            recorded(
                item.person.person_id,
                1950,
                {
                    year: value.amount
                    for year, value in item.years.items()
                    if draw.random() > 0.08
                },
            )
            for item in items
        ]
        for measure in ry.MEASURES:
            before = fifths(items, persons, marriages, measure).fifth
            after = fifths(fewer, persons, marriages, measure).fifth
            open_before = (before == lm.NOT_COMPUTED).to_numpy()
            open_after = (after == lm.NOT_COMPUTED).to_numpy()
            assert not (open_before & ~open_after).any()
            moved += (open_after & ~open_before).sum()
    assert moved > 10


@pytest.mark.parametrize("seed", range(5))
def test_the_averages_agree_with_a_plain_sum(seed):
    items, persons, (episodes, history) = _population(seed, n=40)
    careers = complete(items, FLAT.nawi)
    out = average(careers, persons, (episodes, history), FLAT)
    spouse = dict(
        zip(episodes["person_id"], episodes["spouse_person_id"], strict=True)
    )
    seen = 0
    for pid, career in careers.items():
        if not isinstance(career, cc.Career):
            assert math.isnan(out.at[pid, "own"])
            continue
        own = career.years
        assert out.at[pid, "own"] == pytest.approx(sum(own.values()) / 40)
        partner = careers.get(spouse.get(pid))
        if pid not in history or isinstance(partner, cc.NoCareer):
            assert math.isnan(out.at[pid, "shared"])
            continue
        total = sum(
            (
                (own[year] + partner.years[year]) / 2
                if partner is not None and year >= 1975
                else own[year]
            )
            for year in own
        )
        assert out.at[pid, "shared"] == pytest.approx(total / 40)
        seen += partner is not None
    assert seen > 5


def test_unclassified_people_are_counted_as_respondents():
    items = [recorded(pid, 1950, THREE) for pid in (1, 2, 3)]
    persons = table({1: 1950, 2: 1950, 3: 1950}, source_person_id=[1, 1, 3])
    left = fifths(items, persons, (married(), [1, 2, 3]), "own").unclassified
    assert left.to_dict("records") == [
        {
            "reason": "coverage_too_low",
            "age": 65,
            "sex": "female",
            "people": 2,
            "weight": 3.0,
            "rows": 3,
        }
    ]


def test_people_without_any_pay_are_named_apart():
    pay = dict.fromkeys(range(1972, 2012), 0.0)
    items = [recorded(1, 1950, pay)]
    left = fifths(items, table({1: 1950}), (married(), [1]), "own")
    assert list(left.unclassified["reason"]) == ["known_no_pay"]


def test_another_table_of_people_is_refused():
    items, persons, marriages = _population(1, n=6, gap=0.0)
    out = average(complete(items, FLAT.nawi), persons, marriages, FLAT)
    _refused(
        "PERSONS_DIFFER",
        ry.fifths_on_record,
        out.reset_index(),
        persons.iloc[1:],
        "own",
        year=2015,
        scope=WHOLE,
    )
