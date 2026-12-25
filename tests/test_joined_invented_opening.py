"""Tests of the made-up start that two benefit programs share.

Everybody here is invented: six people by hand, and files that the model's
own generator makes up.
"""

import sys
from collections import Counter
from dataclasses import replace
from datetime import date
from pathlib import Path

import pandas as pd
import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))

from joined_run import invented_opening as start  # noqa: E402
from joined_run_invented import opening as past  # noqa: E402
from joined_run_invented.families import todays_law  # noqa: E402

from populace_dynamics.from_2024.columns import as_table  # noqa: E402
from populace_dynamics.from_2024.start_invented import (  # noqa: E402
    invented_start,
)
from populace_dynamics.joined.run_calendar import (  # noqa: E402
    JoinedRunError,
    month_index,
    month_reached,
)
from populace_dynamics.joined.yearly_table import (  # noqa: E402
    STAGE_1,
    check_rows,
    check_year,
)

LAW = todays_law()
SEED = 7
TABLES = ("roster", "facts", "marriages", "past_pay", "awards")
CODES = {"married": 1, "separated": 6, "divorced": 5, "widowed": 4}


def person(number, home, sex, born, status, **more):
    """One person by hand; ``more`` holds what isn't the usual case."""
    return {
        "number": number,
        "home": home,
        "sex": sex,
        "born": month_index(*born),
        "status": status,
        "partner": None,
        "pay": 0.0,
        "source_year": 2024,
        "worker_type": "none",
        "first_paid_year": None,
        "family_role": "none",
    } | more


SIX = [
    person(1, 1, "female", (1963, 7), "married", partner=2),
    person(
        2,
        1,
        "male",
        (1970, 3),
        "married",
        partner=1,
        pay=5e4,
        source_year=2022,
    ),
    person(3, 2, "male", (1964, 5), "separated"),
    person(4, 3, "female", (1980, 9), "divorced"),
    person(5, 4, "male", (1978, 1), "divorced"),
    person(6, 5, "female", (1949, 2), "widowed"),
]


def changed(number, **cells):
    """The six with other cells for one of them."""
    return [p | cells if p["number"] == number else p for p in SIX]


def table_of(people):
    """What the projection from 2024 would say about them."""
    rows = []
    for p in people:
        disabled = p["worker_type"] == "disabled_worker"
        retired = p["worker_type"] not in ("none", "disabled_worker")
        separated = p["status"] == "separated"
        year = p["born"] // 12
        rows.append(
            {
                "person_id": p["number"],
                "household_id": p["home"],
                "year": 2024,
                "age": 2024 - year,
                "birth_year": year,
                "sex": p["sex"],
                "weight": 100.0 + p["number"],
                "earnings": p["pay"],
                "marital_status": "married" if separated else p["status"],
                "spouse_person_id": p["partner"],
                "no_link_reason": "separated" if separated else None,
                "monthly_retirement": 1000.0 * retired,
                "monthly_disability": 1000.0 * disabled,
                "monthly_survivors": 0.0,
                "monthly_dependents": 0.0,
                "family_role": p["family_role"],
                "worker_type": p["worker_type"],
                "first_paid_year": p["first_paid_year"],
                "di_entitled": disabled,
                "di_converted": False,
                "di_event": "opening",
                "reports_disability": disabled,
                "source_year": p["source_year"],
                "two_benefits_possible": False,
                "support_clone_index": 0,
            }
        )
    return as_table(pd.DataFrame(rows))


def drawn_of(people):
    """What the yearly loop's program would say about them."""
    return [
        past.Drawn(
            number=p["number"],
            home=p["home"],
            sex=p["sex"],
            weight=100.0 + p["number"],
            born=p["born"],
            code=CODES[p["status"]],
            partner=p["partner"],
            pay=p["pay"],
            retired=p["worker_type"] not in ("none", "disabled_worker"),
            disabled=p["worker_type"] == "disabled_worker",
            survivor=False,
            dependent=False,
        )
        for p in people
    ]


def merged(people=None, *, table=None, drawn=None, **more):
    people = SIX if people is None else people
    options = {"law": LAW, "seed": SEED, "plans_through": 2027} | more
    return start.merge_opening(
        table_of(people) if table is None else table,
        0,
        drawn_of(people) if drawn is None else drawn,
        {p["number"]: f"INV{p['number']}" for p in people},
        **options,
    )


def row(table, number):
    return table.set_index("person_id").loc[number]


def pay_of(opening, number):
    rows = opening.past_pay
    return rows[rows["person_id"] == number].set_index("year")


def refusal(code, *args, **options):
    with pytest.raises(JoinedRunError) as caught:
        merged(*args, **options)
    assert caught.value.code == code
    return str(caught.value)


def left_out(opening):
    return opening.left_out.set_index("what")["people"].to_dict()


# By hand


def test_a_separated_man_stays_married_and_gets_no_former_wife():
    opening = merged()
    man = row(opening.roster, 3)
    assert man["marital_status"] == "married"
    assert man["no_link_reason"] == "separated"
    assert 3 not in set(opening.marriages["person_id"])
    assert left_out(opening)[start.NO_LINKED_SPOUSE] == 1


def test_the_couple_and_the_divorced_pair_have_two_rows_each():
    rows = merged().marriages
    couples = rows[rows["ended"] == ""]
    former = rows[rows["ended"] == "divorce"]
    assert set(couples["person_id"]) == {1, 2}
    assert couples["end_month"].isna().all()
    assert set(former["person_id"]) == {4, 5}
    assert former["end_month"].notna().all()
    assert (former["end_month"] // 12 > former["start_month"] // 12).all()
    # The younger of the couple turns 19 in 1989.
    assert couples["start_month"].between(12 * 1989, 12 * 2022 + 11).all()
    for part in (couples, former):
        assert part["start_month"].nunique() == 1
    assert rows["known"].all()


def test_a_widow_of_75_without_an_own_amount_never_claims():
    opening = merged()
    widow = row(opening.roster, 6)
    assert widow["claim_plan"] == "never"
    assert not widow["claimed"]
    assert pd.isna(widow["claim_age_months"])
    assert pd.isna(widow["claim_at_fra"])
    assert left_out(opening)[start.NO_LATE_SPOUSE] == 1


def test_an_unpaid_woman_of_61_plans_a_claim():
    woman = row(merged().roster, 1)
    assert woman["claim_plan"] == "drawn"
    assert woman["claim_age_months"] in range(744, 841, 12)
    assert not woman["claimed"]


def test_nobody_plans_who_is_not_62_by_the_end_of_the_plans():
    assert pd.isna(row(merged().roster, 2)["claim_plan"])
    assert row(merged(plans_through=2032).roster, 2)["claim_plan"] == "drawn"
    assert pd.isna(row(merged(plans_through=2031).roster, 2)["claim_plan"])
    assert pd.isna(row(merged(plans_through=2024).roster, 1)["claim_plan"])


def test_planned_ages_follow_the_shares():
    ages = [start.planned_age(SEED, number) for number in range(20_000)]
    found = Counter(ages)
    assert set(found) == set(past.CLAIM_AGES)
    for age, percent in past.CLAIM_AGES.items():
        assert found[age] / 200 == pytest.approx(percent, abs=1)
    # The first age in rising order whose shares sum to more than the word.
    pick = past.word(SEED, "claim plan", 1) % 100
    limits = {30: 62, 40: 63, 50: 64, 60: 65, 70: 66, 90: 67, 93: 68, 95: 69}
    by_hand = next((a for n, a in limits.items() if pick < n), 70)
    assert start.planned_age(SEED, 1) == by_hand


def test_pay_of_2022_is_raised_to_dollars_of_2024():
    before = table_of(SIX)
    opening = merged(table=before)
    assert row(opening.facts, 2)["earnings"] == pytest.approx(54_080)
    assert row(opening.roster, 2)["earnings"] == pytest.approx(54_080)
    last = pay_of(opening, 2).loc[2024]
    assert last["labor"] == pytest.approx(54_080)
    assert last["labor_origin"] == "reported"
    assert "PAY_TO_2024_BY_WAGE_INDEX" in last["labor_note"]
    assert row(opening.first_table, 2)["earnings"] == 50_000
    assert opening.first_table is before
    pd.testing.assert_frame_equal(before, table_of(SIX))
    assert left_out(opening)[start.RAISED_PAY] == 1


def test_pay_of_2024_stays_as_it_is():
    opening = merged(changed(2, source_year=2024))
    last = pay_of(opening, 2).loc[2024]
    assert last["labor"] == 50_000
    assert pd.isna(last["labor_note"])


def test_past_pay_runs_from_15_and_is_made_up_from_22():
    pay = pay_of(merged(), 4)
    assert list(pay.index) == list(range(1995, 2025))
    young = pay.loc[:2001]
    assert (young["labor"] == 0).all()
    assert set(young["labor_note"]) == {"made up: no pay before 22"}
    assert (pay.loc[2002:2023, "labor"] > 0).all()
    assert set(pay.loc[:2023, "labor_origin"]) == {"filled"}
    assert pay.loc[:2023, "labor_note"].notna().all()
    assert pay.loc[2024, "labor"] == 0


@pytest.mark.parametrize(("age", "rows"), [(19, 5), (15, 1), (14, 1)])
def test_the_files_pay_counts_at_any_age(age, rows):
    people = changed(4, born=month_index(2024 - age, 9), pay=9e3)
    opening = merged(people)
    pay = pay_of(opening, 4)
    assert len(pay) == rows
    assert pay.loc[2024, "labor"] == 9_000
    assert pay.loc[2024, "labor_origin"] == "reported"
    assert left_out(opening)[start.YOUNG_PAY] == 1


def number_with_award_in(month):
    """Somebody of 26 can only have an award of 2024: whose is in ``month``?"""
    numbers = range(100, 1000)
    want = month_index(2024, month)
    return next(
        n for n in numbers if past.event_month(SEED, "award", 2024, n) == want
    )


def test_an_award_of_december_2024_moves_to_november():
    number = number_with_award_in(12)
    man = person(
        number, 9, "male", (1998, 4), "divorced", worker_type="disabled_worker"
    )
    opening = merged([*SIX, man])
    award = row(opening.awards, number)["award_month"]
    assert award == month_index(2024, 11)
    assert row(opening.roster, number)["di_award_year"] == 2024
    assert row(opening.roster, number)["di_award_age"] == 26
    assert left_out(opening)[start.MOVED_AWARD] == 1
    other = number_with_award_in(6)
    opening = merged([*SIX, man | {"number": other}])
    assert row(opening.awards, other)["award_month"] == month_index(2024, 6)
    assert left_out(opening)[start.MOVED_AWARD] == 0


def test_somebody_disabled_at_25_has_an_award_in_2024():
    man = changed(5, born=month_index(1999, 1), worker_type="disabled_worker")
    opening = merged(man)
    assert list(opening.awards["person_id"]) == [5]
    assert row(opening.awards, 5)["award_month"] // 12 == 2024
    assert row(opening.facts, 5)["di_award_age"] == 25


def test_a_disabled_person_of_63_has_a_plan_that_does_not_count_yet():
    opening = merged(
        changed(3, born=month_index(1961, 5), worker_type="disabled_worker")
    )
    man = row(opening.roster, 3)
    assert man["claim_plan"] == "drawn"
    assert man["claim_age_months"] in range(768, 841, 12)
    assert not man["claimed"]
    award = row(opening.awards, 3)["award_month"] // 12
    pay = pay_of(opening, 3)["labor"]
    assert (pay.loc[1983 : award - 1] > 0).all()
    assert (pay.loc[award:] == 0).all()


def retired(**cells):
    """The widow with an own benefit, first paid in the year of the claim."""
    people = changed(6, worker_type="retired_worker")
    age = past.claim_age(drawn_of(people)[5], SEED)
    return changed(
        6, worker_type="retired_worker", first_paid_year=1949 + age, **cells
    )


def test_a_retired_worker_has_claimed_in_the_first_paid_year():
    people = retired()
    first = people[5]["first_paid_year"]
    opening = merged(people)
    widow = row(opening.roster, 6)
    assert widow["claim_plan"] == "file"
    assert widow["claimed"]
    assert widow["claim_age_months"] == 12 * (first - 1949)
    assert widow["claim_year"] == first
    pay = pay_of(opening, 6)["labor"]
    assert (pay.loc[1971 : first - 1] > 0).all()
    assert (pay.loc[first:] == 0).all()
    notes = pay_of(opening, 6)["labor_note"]
    assert set(notes.loc[1971 : first - 1]) == {"made up: a career from 22 on"}
    ended = {"made up: no pay from the award or the claim on"}
    assert set(notes.loc[first:2023]) == ended


@pytest.mark.parametrize(
    "kind", ["two_worker_amounts", "retirement_before_62"]
)
def test_other_retirement_dollars_are_a_claim_without_a_month(kind):
    man = row(merged(changed(3, worker_type=kind)).roster, 3)
    assert man["claim_plan"] == "file"
    assert man["claimed"]
    assert pd.isna(man["claim_age_months"])
    assert pd.isna(man["claim_at_fra"])


def without_a_claim_month(kind="two_worker_amounts", **cells):
    """A woman of 66 in the place of the separated man."""
    usual = {"sex": "female", "born": month_index(1958, 5), "pay": 3e4}
    return changed(3, **(usual | {"worker_type": kind} | cells))


def test_an_unknown_claim_month_leaves_past_pay_alone(monkeypatch):
    """She has pay in 2022 to 2024, and a known month could change each."""
    whole = start.career

    def late(seed, person, *rest):
        lines = whole(seed, person, *rest)
        return [
            (i, year, pay if i != 3 or year >= 2022 else 0.0)
            for i, year, pay in lines
        ]

    monkeypatch.setattr(start, "career", late)
    opening = merged(without_a_claim_month())
    pay = pay_of(opening, 3)["labor"]
    assert list(pay.index[pay > 0]) == [2022, 2023, 2024]
    line = opening.left_out.set_index("what").loc[start.NO_CLAIM_MONTH]
    assert line.tolist() == [1, 103.0, 3]
    later = start.later_pay(opening, 2025, {3: 31_000.0, 4: 40_000.0})
    check_rows("past_pay", later)
    assert set(later["labor_origin"]) == {"projected"}
    later = later.set_index("person_id")
    assert later["year"].tolist() == [2025, 2025]
    assert later["labor"].to_dict() == {3: 0.0, 4: 40_000.0}
    assert later.loc[3, "labor_note"] == "claimed_month_unknown"
    assert pd.isna(later.loc[4, "labor_note"])


@pytest.mark.parametrize(
    ("cells", "years"),
    [
        # Pay from the year of 62, 2020, to 2024, and 0 in the file's year.
        ({}, 5),
        ({"pay": 0.0}, 4),
        ({"born": month_index(1962, 12)}, 1),
        # Under 62 no month of a claim is possible yet.
        ({"born": month_index(1963, 1), "kind": "retirement_before_62"}, 0),
    ],
)
def test_years_of_pay_that_a_claim_month_could_change(cells, years):
    out = merged(without_a_claim_month(**cells)).left_out
    line = out.set_index("what").loc[start.NO_CLAIM_MONTH]
    assert line.tolist() == [1, 103.0, years]
    assert out["years"].notna().sum() == 1


def test_a_known_claim_month_is_not_in_the_line():
    opening = merged(retired())
    line = opening.left_out.set_index("what").loc[start.NO_CLAIM_MONTH]
    assert line.tolist() == [0, 0.0, 0]
    later = start.later_pay(opening, 2025, {6: 5.0})
    assert later["labor"].tolist() == [5.0]


def test_later_pay_refuses_years_of_the_past_and_unknown_pay():
    opening = merged(without_a_claim_month())
    for code, year, pay in (
        ("WRONG_YEAR", 2024, {3: 1.0}),
        ("EARNINGS_MISSING", 2025, {4: float("nan")}),
        ("EARNINGS_MISSING", 2025, {3: None}),
        ("EARNINGS_NEGATIVE", 2025, {4: -1.0}),
    ):
        with pytest.raises(JoinedRunError) as caught:
            start.later_pay(opening, year, pay)
        assert caught.value.code == code


def test_a_claim_at_full_retirement_age_says_so():
    # Full retirement age is 65 for births up to 1937, 66 for 1943 to 1954 and
    # 67 from 1960 on.
    found = set()
    for number in range(100, 140):
        woman = person(number, 9, "female", (1960, 7), "divorced")
        plan = row(merged([woman]).roster, number)
        assert plan["claim_at_fra"] == (plan["claim_age_months"] == 804)
        found.add(plan["claim_at_fra"])
    assert found == {True, False}


def test_full_retirement_age_goes_by_the_year_of_birth():
    """It's 66 for somebody born in 1950 and 67 from 1960 on."""
    found = set()
    for number in range(100, 140):
        woman = person(
            *(number, 9, "female", (1950, 7), "divorced"),
            worker_type="retired_worker",
        )
        age = past.claim_age(drawn_of([woman])[0], SEED)
        plan = row(
            merged([woman | {"first_paid_year": 1950 + age}]).roster, number
        )
        assert plan["claim_at_fra"] == (age == 66)
        found.add(age)
    assert {66, 67} <= found


@pytest.mark.parametrize(("born", "pairs"), [(1994, 1), (1995, 0)])
def test_the_divorced_are_paired_off_from_30_on(born, pairs):
    opening = merged(changed(4, born=month_index(born, 12)))
    assert (opening.marriages["ended"] == "divorce").sum() == 2 * pairs
    assert left_out(opening)[start.NO_FORMER_SPOUSE] == 2 - 2 * pairs


def test_birth_dates_ids_and_plan_months():
    opening = merged()
    woman = row(opening.roster, 1)
    assert tuple(woman[["birth_year", "birth_month", "birth_day"]]) == (
        1963,
        7,
        2,
    )
    assert woman["birth_date_drawn"]
    assert woman["source_person_id"] == "INV1"
    claim = month_reached(date(1963, 7, 2), int(woman["claim_age_months"]))
    assert woman["claim_year"] == claim // 12


def test_parents_come_as_a_pair_or_not_at_all():
    child = person(20, 1, "female", (2009, 4), "divorced")
    orphan = person(21, 5, "male", (2015, 4), "divorced")
    single = person(22, 3, "male", (2012, 4), "divorced")
    opening = merged([*SIX, child, orphan, single])
    names = ["parent_person_id", "second_parent_person_id"]
    assert list(row(opening.roster, 20)[names]) == [1, 2]
    # The widow is 66 years older than the boy in her home.
    assert row(opening.roster, 21)[names].isna().all()
    assert row(opening.roster, 22)[names[0]] == 4
    assert pd.isna(row(opening.roster, 22)[names[1]])
    assert left_out(opening)[start.NO_PARENTS] == 1


# What it refuses


def test_other_people_are_refused_with_their_number():
    text = refusal("OTHER_PEOPLE", drawn=drawn_of(SIX[:-1]))
    assert "only in the first table: 1" in text
    refusal("OTHER_PEOPLE", table=table_of(SIX[:-1]))
    text = refusal("OTHER_PEOPLE", drawn=drawn_of([*SIX, SIX[0]]))
    assert "twice" in text


@pytest.mark.parametrize(
    ("what", "cells"),
    [
        ("sex", {"sex": "male"}),
        ("birth_year", {"born": 12 * 1981}),
        ("household_id", {"home": 77}),
        ("spouse_person_id", {"partner": 5}),
    ],
)
def test_other_facts_are_refused_by_name(what, cells):
    text = refusal("OTHER_PEOPLE", drawn=drawn_of(changed(4, **cells)))
    assert f"{what}: 1" in text


def test_another_weight_is_refused():
    drawn = drawn_of(SIX)
    drawn[3] = drawn[3]._replace(weight=1.0)
    assert "weight: 1" in refusal("OTHER_PEOPLE", drawn=drawn)


def test_a_claim_that_the_first_table_does_not_pay_is_refused():
    """Else an unpaid man of 65 would have claimed, by the drawn people."""
    people = changed(3, born=month_index(1959, 5))
    drawn = drawn_of(people)
    drawn[2] = drawn[2]._replace(retired=True)
    text = refusal("OTHER_PEOPLE", people, drawn=drawn)
    assert "retirement benefit among the drawn alone: 1" in text


@pytest.mark.parametrize("name", ["worker_type", "family_role"])
@pytest.mark.parametrize("word", ["uncle", None])
def test_unknown_words_are_refused(name, word):
    table = table_of(SIX)
    table.loc[1, name] = word
    assert f"{name}: 1" in refusal("BAD_WORD", table=table)


def test_people_without_a_source_number_are_refused():
    with pytest.raises(JoinedRunError, match="OTHER_PEOPLE.*source_person_id"):
        start.merge_opening(
            table_of(SIX),
            0,
            drawn_of(SIX),
            {1: "INV1"},
            law=LAW,
            seed=SEED,
            plans_through=2027,
        )


@pytest.mark.parametrize("year", [None, 2000])
def test_another_first_paid_year_is_refused(year):
    people = [
        p | {"first_paid_year": year} if p["number"] == 6 else p
        for p in retired()
    ]
    assert "1" in refusal("CLAIM_YEAR_DIFFERS", people)


def test_short_plans_and_missing_wage_indexes_are_refused():
    refusal("PLANS_TOO_SHORT", plans_through=2023)
    for year in (2022, 2024):
        nawi = {y: v for y, v in LAW.nawi.items() if y != year}
        text = refusal("INDEX_MISSING", law=replace(LAW, nawi=nawi))
        assert str(year) in text
    # Nobody's pay is of 2023, so nobody needs that year's index.
    merged(law=replace(LAW, nawi={2022: 1.0, 2024: 1.0}))


def test_a_file_from_after_the_start_is_refused():
    refusal("SOURCE_YEAR_AFTER_START", changed(2, source_year=2025))


# The invented file


@pytest.fixture(scope="module")
def small():
    return start.invented_opening(60, 10, LAW, plans_through=2027)


@pytest.fixture(scope="module")
def large():
    return start.invented_opening(400, 5, LAW, plans_through=2027)


def counts(opening):
    roster, out = opening.roster, left_out(opening)
    plans = roster["claim_plan"].value_counts()
    reasons = roster["no_link_reason"].value_counts()
    drawn = roster[roster["claim_plan"] == "drawn"]
    rows = opening.marriages
    return {
        "people": len(roster),
        "links dropped": opening.links_dropped,
        "couples": int((rows["ended"] == "").sum()) // 2,
        "absent": reasons["spouse_absent"],
        "separated": reasons["separated"],
        "file": plans["file"],
        "disabled": len(opening.awards),
        "drawn": plans["drawn"],
        "never": plans["never"],
        "claims to 2027": int(drawn["claim_year"].between(2025, 2027).sum()),
        "divorced": int((roster["marital_status"] == "divorced").sum()),
        "no former spouse": out[start.NO_FORMER_SPOUSE],
        "under 18": int((roster["age"] < 18).sum()),
        "no parents": out[start.NO_PARENTS],
        "on others' records": out[start.OTHERS_RECORD],
        "past pay": len(opening.past_pay),
    }


def test_the_small_file_has_the_expected_counts(small):
    assert counts(small) == {
        "people": 197,
        "links dropped": 0,
        "couples": 23,
        "absent": 17,
        "separated": 6,
        "file": 24,
        "disabled": 2,
        "drawn": 7,
        "never": 3,
        "claims to 2027": 4,
        "divorced": 8,
        "no former spouse": 2,
        "under 18": 99,
        "no parents": 65,
        "on others' records": 11,
        "past pay": 3529,
    }
    awards = small.awards.set_index("person_id")["award_month"].to_dict()
    assert awards == {
        100006: month_index(1999, 12),
        100045: month_index(2023, 4),
    }


def test_the_large_file_has_the_expected_counts(large):
    assert counts(large) == {
        "people": 1405,
        "links dropped": 0,
        "couples": 158,
        "absent": 93,
        "separated": 87,
        "file": 262,
        "disabled": 21,
        "drawn": 43,
        "never": 74,
        "claims to 2027": 27,
        "divorced": 75,
        "no former spouse": 15,
        "under 18": 673,
        "no parents": 482,
        "on others' records": 66,
        "past pay": 33097,
    }


def test_two_files_of_different_seeds_are_refused():
    table, _ = invented_start(60, 10, LAW)
    tables = past.draw_invented_frame(n_households=60, seed=11)
    drawn = past.drawn_people(tables, 11)
    ids = {p.number: "INV" for p in drawn}
    ids |= dict.fromkeys(table["person_id"], "INV")
    options = {"law": LAW, "seed": 10, "plans_through": 2027}
    with pytest.raises(JoinedRunError, match="OTHER_PEOPLE"):
        start.merge_opening(table, 0, drawn, ids, **options)


def test_what_is_left_out_has_people_and_weight(small):
    out = small.left_out
    assert list(out.columns) == ["what", "people", "weight", "years"]
    assert len(out) == 9
    # The made-up file has nobody whose claim month is unknown.
    last = out.set_index("what").loc[start.NO_CLAIM_MONTH]
    assert last.tolist() == [0, 0.0, 0]
    roster = small.roster
    widowed = roster[roster["marital_status"] == "widowed"]
    line = out.set_index("what").loc[start.NO_LATE_SPOUSE]
    assert line["people"] == len(widowed)
    assert line["weight"] == pytest.approx(widowed["weight"].sum())


def test_the_order_of_rows_does_not_count():
    seed, homes = 3, 60
    first, dropped = invented_start(homes, seed, LAW)
    tables = past.draw_invented_frame(n_households=homes, seed=seed)
    drawn = past.drawn_people(tables, seed)
    source = past.person_table(tables).set_index("person_id")
    source = source["source_person_id"]
    options = {"law": LAW, "seed": seed, "plans_through": 2027}
    plain = start.merge_opening(first, dropped, drawn, source, **options)
    mixed = start.merge_opening(
        first.sample(frac=1, random_state=1),
        dropped,
        pd.Series(range(len(drawn)))
        .sample(frac=1, random_state=2)
        .map(drawn.__getitem__)
        .tolist(),
        source.sample(frac=1, random_state=3),
        **options,
    )
    for name in (*TABLES, "left_out"):
        one, other = getattr(plain, name), getattr(mixed, name)
        keys = [k for k in ("what", "person_id", "year") if k in one]
        keys += [k for k in ("start_month",) if k in one]
        pd.testing.assert_frame_equal(
            one.sort_values(keys, ignore_index=True),
            other.sort_values(keys, ignore_index=True),
        )


@pytest.mark.parametrize("seed", range(20))
def test_every_table_holds_its_rules(seed):
    opening = start.invented_opening(60, seed, LAW, plans_through=2027)
    first, _ = invented_start(60, seed, LAW)
    pd.testing.assert_frame_equal(opening.first_table, first)
    check_year(opening.roster, 2024, groups=STAGE_1)
    for name in ("facts", "marriages", "past_pay", "awards"):
        check_rows(name, getattr(opening, name))
    people = set(first["person_id"])
    assert set(opening.roster["person_id"]) == people
    assert set(opening.facts["person_id"]) == people

    rows = opening.marriages
    sides = {
        (r.person_id, r.spouse_person_id): (
            r.start_month,
            r.end_month,
            r.ended,
        )
        for r in rows.fillna({"end_month": -1}).itertuples()
    }
    assert len(sides) == len(rows)
    for (one, other), marriage in sides.items():
        assert sides[other, one] == marriage
    for _, own in rows.sort_values("start_month").groupby("person_id"):
        ends = own["end_month"].tolist()
        starts = own["start_month"].tolist()
        for end, following in zip(ends, starts[1:], strict=False):
            assert end <= following


# The other program's own book


@pytest.mark.parametrize(("homes", "seed"), [(60, 10), (400, 5), (60, 4)])
def test_the_yearly_loop_starts_with_the_same_past(homes, seed):
    ours = start.invented_opening(homes, seed, LAW, plans_through=2027)
    script = past.ten_families()
    _, theirs = past.drawn_opening(seed, script, homes)
    people = theirs.book.people
    file = set(ours.roster["person_id"])
    people = people[people["person_id"].isin(file)].set_index("person_id")
    assert set(people.index) == file

    roster = ours.roster.set_index("person_id")
    born = 12 * roster["birth_year"] + roster["birth_month"] - 1
    assert born.to_dict() == people["birth_month"].to_dict()

    def weddings(rows):
        rows = rows[rows["ended"].eq("") & rows["person_id"].isin(file)]
        pairs = zip(rows["person_id"], rows["spouse_person_id"], strict=True)
        return dict(zip(pairs, rows["start_month"], strict=True))

    assert weddings(ours.marriages) == weddings(theirs.book.marriages)
    assert weddings(ours.marriages)

    old = roster["di_entitled"] & (roster["age"] >= 26)
    awards = ours.awards.set_index("person_id")["award_month"]
    # The other program doesn't move an award of December 2024.
    latest = month_index(2024, 11)
    want = people["award_month"].dropna().clip(upper=latest)
    assert awards[awards.index.isin(roster.index[old])].to_dict() == (
        want.astype("int64").to_dict()
    )
