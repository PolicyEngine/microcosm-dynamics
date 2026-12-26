"""The cases of the first outside review, each worked out by hand.

Everybody is invented, and the increases are zero, so an amount moves only
with an event. A widow(er)'s cut at 60 is 28.5 percent, and it shrinks evenly
over the 84 months to 67 for births from 1962 on, 42 U.S.C. 402(q)(1).
"""

from __future__ import annotations

from dataclasses import replace
from functools import partial
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest
from from_2024_figures import InventedTables, recovery_rates
from test_from_2024_runner import project
from test_from_2024_start_invented import LAW, benefits, reader_rows
from test_from_2024_widowing import answer

from populace_dynamics.engine.di_entitlement_rates import (
    load_di_entitlement_rates,
)
from populace_dynamics.from_2024.columns import (
    check_changes,
    check_table,
    copy_partners,
)
from populace_dynamics.from_2024.deaths import death_step, disabled_chances
from populace_dynamics.from_2024.start_invented import first_table
from populace_dynamics.from_2024.yearly_tables import (
    MissingFigureError,
    YearlyTables,
)

FLAT = {2024: 0.0, 2025: 0.0, 2026: 0.0}
KINDS = ("retirement", "disability", "survivors", "dependents")


def opening(*rows: dict) -> pd.DataFrame:
    """The table of 2024 for these people of the file, numbered from 1."""
    persons = reader_rows(*rows)
    persons["is_female"] = [row.get("female", True) for row in rows]
    return first_table(persons, benefits(persons), LAW.fra_months)[0]


def cells(table: pd.DataFrame, number: int, **values) -> pd.DataFrame:
    """The table with other cells for one person."""
    for column, value in values.items():
        table.loc[table["person_id"] == number, column] = value
    return table


def go(table: pd.DataFrame, **others):
    return project(table, tables=InventedTables(FLAT), **others)


def paid(done, number: int, *kinds: str) -> list[float]:
    """The sum of these amounts by year, or of all four."""
    names = [f"monthly_{kind}" for kind in kinds or KINDS]
    return [
        table.set_index("person_id").loc[number, names].sum()
        for table in done.tables.values()
    ]


def cell(done, number: int, year: int, column: str):
    return done.tables[year].set_index("person_id").at[number, column]


# A child in care -----------------------------------------------------------

#: He was born in 1950 and claimed at 63, so 1,600 are 80 percent of 2,000.
HUSBAND = {"age": 74, "code": 1, "spouse": 1, "retirement": 1600.0}
HUSBAND |= {"female": False}
CHILD = {"age": 10, "dependents": 1000.0}


def test_a_wife_without_a_payment_has_a_child_in_care():
    """She is 59, and he dies in 2025. At 60 she has 75 percent of 2,000.

    Without the child it's 71.5 percent, 1,430. The amount is a mother's,
    402(g)(2), below which 402(q)(5)(D) allows no cut for age.
    """
    wife = {"age": 59, "code": 1, "spouse": 2}
    done = go(opening(wife, HUSBAND, CHILD), deaths={2025: [2]})
    assert paid(done, 1) == pytest.approx([0, 1500, 1500, 1500])
    assert cell(done, 1, 2024, "family_role") == "none"
    assert cell(done, 1, 2025, "family_role") == "adult"
    for year in done.tables:
        assert cell(done, 1, year, "care_child_person_id") == 3
        assert cell(done, 1, year, "care_record") == "partner"


def test_a_carer_who_waits_for_60_still_has_the_child_in_care():
    """At 58 she loses the 500 of a wife with a child in care, and waits."""
    wife = {"age": 58, "code": 1, "spouse": 2, "dependents": 500.0}
    done = go(opening(wife, HUSBAND, CHILD), deaths={2025: [2]})
    assert paid(done, 1) == pytest.approx([500, 0, 1500, 1500])


def test_a_child_who_turns_16_before_60_gives_nothing():
    wife = {"age": 58, "code": 1, "spouse": 2}
    child = CHILD | {"age": 14}
    done = go(opening(wife, HUSBAND, child), deaths={2025: [2]})
    # The child is 16 in 2026: 2,000 x 71.5%.
    assert paid(done, 1) == pytest.approx([0, 0, 1430, 1430])
    assert pd.isna(cell(done, 1, 2026, "care_child_person_id"))
    assert pd.isna(cell(done, 1, 2026, "care_record"))


@pytest.mark.parametrize(
    "others",
    [
        # The child isn't paid, so nothing shows an entitlement.
        [CHILD | {"dependents": 0.0}],
        # A grandfather's record could pay the child, too.
        [CHILD, {"age": 74, "code": 4, "retirement": 900.0}],
        # The child is paid after somebody else's death.
        [CHILD | {"dependents": 0.0, "survivors": 1000.0}],
    ],
)
def test_a_child_of_an_unknown_record_is_flagged(others):
    """She keeps the full cut, and the run counts her."""
    wife = {"age": 59, "code": 1, "spouse": 2}
    done = go(opening(wife, HUSBAND, *others), deaths={2025: [2]})
    assert cell(done, 1, 2024, "care_child_person_id") == 3
    assert cell(done, 1, 2024, "care_record") == "unknown"
    assert paid(done, 1) == pytest.approx([0, 1430, 1430, 1430])
    counts = done.left_out.set_index(["line", "year"])["people"]
    flagged = counts["survivors with a child in care, record unknown"]
    assert flagged.tolist() == [0, 1, 1, 1]


def widower(**others) -> pd.DataFrame:
    """59 and disabled, with a wife of 74 whose full benefit is 2,000."""
    him = {"age": 59, "code": 1, "spouse": 2, "female": False}
    her = {"age": 74, "code": 1, "spouse": 1, "retirement": 1600.0}
    return opening(him | others, her, CHILD)


def test_a_recovery_leaves_the_child_in_care():
    """100 of his own beside 1,400, and 1,500 when his own ends at 61."""
    done = go(
        widower(disability=100.0),
        deaths={2025: [2]},
        di_rates=recovery_rates(men=[60]),
    )
    assert paid(done, 1) == pytest.approx([100, 1500, 1500, 1500])
    assert paid(done, 1, "survivors") == pytest.approx([0, 1400, 1500, 1500])
    assert cell(done, 1, 2027, "care_child_person_id") == 3


def test_a_conversion_leaves_the_child_in_care():
    """Born in 1959, he reaches full retirement age in May 2026."""
    done = go(widower(age=65, disability=100.0), deaths={2025: [2]})
    assert cell(done, 1, 2026, "di_conversion_year") == 2026
    assert cell(done, 1, 2027, "care_child_person_id") == 3
    first, *later = paid(done, 1)[1:]
    assert later == [first] * 2


# The start of a delayed benefit --------------------------------------------


def disabled_wife(age: int) -> pd.DataFrame:
    """She has 1,000 of her own, and her husband all of his 2,000."""
    her = {"age": age, "code": 1, "spouse": 2, "disability": 1000.0}
    table = opening(her, HUSBAND)
    return cells(table, 2, monthly_retirement=2000.0, claim_factor=1.0)


def test_a_delayed_benefit_keeps_the_cut_of_its_start():
    """She waits at 60, starts at 61 and recovers at 62.

    At 60 the new benefit is 2,000 - 28.5% x 1,000 - 1,000 = 715, below 730.
    At 61, 72 of 84 months early, it's 1,000 x (1 - 28.5% x 72/84) = 755.71.
    Once her own has ended the cut of 61 falls on all of it: 2,000 x (1 -
    28.5% x 72/84) = 1,511.43, and not the 1,430 of 60.
    """
    first = disabled_wife(59)
    first = cells(first, 1, monthly_survivors=730.0, family_role="adult")
    done = go(
        first,
        deaths={2025: [2]},
        di_rates=recovery_rates(women=[61]),
    )
    survivors = paid(done, 1, "survivors")
    assert survivors == pytest.approx([730, 730, 755.714286, 1511.428571])
    assert paid(done, 1, "disability") == [1000, 1000, 1000, 0]
    started = [
        cell(done, 1, year, "survivor_started_year") for year in done.tables
    ]
    assert started[2:] == [2026, 2026]
    assert pd.isna(started[0]) and pd.isna(started[1])


def test_a_start_under_60_ends_with_the_recovery_and_begins_again():
    """She starts at 58, recovers at 59 and starts anew at 60."""
    done = go(
        disabled_wife(57),
        deaths={2025: [2]},
        di_rates=recovery_rates(women=[58]),
    )
    assert paid(done, 1, "survivors") == pytest.approx([0, 715, 0, 1430])
    started = [
        cell(done, 1, year, "survivor_started_year") for year in done.tables
    ]
    assert [None if pd.isna(year) else year for year in started] == [
        *(None, 2025, None, 2027)
    ]


# Born in 1960: 66 years and 8 months for a widow, 416(l), and 67 for her own
# benefit. At 65 she is 20 of 80 months early, a cut of 7.125 percent.


def test_a_widow_born_in_1960_has_two_full_retirement_ages():
    """The cut stays on the excess until her own benefit converts at 67.

    2,000 - 7.125% x 1,000 = 1,928.75, in 2026 as well, and in 2027, when
    both ages have passed. With 24 of 84 months it would be 1,918.57.
    """
    done = go(disabled_wife(64), deaths={2025: [2]})
    assert paid(done, 1) == pytest.approx([1000, 1928.75, 1928.75, 1928.75])
    assert cell(done, 1, 2026, "monthly_disability") == 1000
    assert cell(done, 1, 2027, "di_conversion_year") == 2027


def test_months_of_disability_take_nothing_off_a_widows_cut():
    """402(q)(7) leaves them out for a worker's own benefit alone.

    She recovers at 66: 2,000 less the cut of all 20 months, 7.125 percent.
    A credit for the 12 beside her disability would leave 8, and 1,943.
    """
    done = go(
        disabled_wife(64),
        deaths={2025: [2]},
        di_rates=recovery_rates(women=[65]),
    )
    assert paid(done, 1) == pytest.approx([1000, 1928.75, 1857.50, 1857.50])


# Two amounts on other people's records -------------------------------------


@pytest.mark.parametrize(
    ("earlier", "dependents", "full", "survivors"),
    [
        # The reviewer's case: 1,600 is the largest of 1,200, 700 and 1,600.
        (1200.0, 700.0, 1600.0, 1600.0),
        # The earlier amount is the largest, and nothing is added to it.
        (1200.0, 700.0, 1000.0, 1200.0),
    ],
)
def test_two_amounts_on_other_records_are_not_added(
    earlier, dependents, full, survivors
):
    """Only the largest is paid, 402(k)(2). She is 70, so nothing is cut."""
    wife = {"age": 70, "code": 1, "spouse": 2}
    first = opening(wife, HUSBAND)
    first = cells(
        first,
        1,
        monthly_survivors=earlier,
        monthly_dependents=dependents,
        family_role="adult",
    )
    first = cells(
        first,
        2,
        monthly_retirement=full,
        full_benefit=full,
        claim_factor=1.0,
    )
    done = go(first, deaths={2025: [2]})
    assert paid(done, 1) == pytest.approx(
        [earlier + dependents, survivors, survivors, survivors]
    )
    counts = done.left_out.set_index(["line", "year"])["people"]
    both = counts["paid as a survivor and as a dependent at once"]
    assert both.tolist() == [1, 0, 0, 0]


# Recovery beside death ----------------------------------------------------


def published(rates=None) -> dict:
    """The published figures and the run's own step for deaths."""
    tables = YearlyTables.published(
        SimpleNamespace(wage_base={}, pe_us_revision="none")
    )
    rates = rates or load_di_entitlement_rates()
    step = partial(death_step, tables=tables, rates=rates)
    return {"tables": tables, "di_rates": rates, "death_step": step}


@pytest.mark.filterwarnings("ignore:.*expected deaths:RuntimeWarning")
def test_a_death_takes_no_second_share_of_the_recoveries():
    """A man of 50 dies with a chance of 0.0279371, by the published figures.

    He recovers with one of 0.00816725, deaths counted. Among survivors that
    is 0.00816725 / (1 - 0.0279371) = 0.00840197. His draw is 0.00821252, so
    he recovers, and it would not be enough for the chance as published.
    """
    disabled = {"age": 50, "female": False, "disability": 1000.0}
    other = {"age": 50, "female": False, "household_id": 2}
    first = opening(disabled, other)
    first["weight"] = [1.0, 10.0]
    done = project(first, seed=11868, last=2025, **published())
    assert cell(done, 1, 2025, "di_event") == "recovery"
    assert paid(done, 1) == [1000, 0]


def test_a_recovery_and_a_death_that_exceed_1_are_refused():
    """Every man of 50 recovers, and some of them die."""
    rates = load_di_entitlement_rates()
    sure = rates.recovery_attained.copy()
    sure[1, 50] = 1.0
    figures = published(replace(rates, recovery_attained=sure))
    first = opening({"age": 50, "female": False, "disability": 1000.0})
    with pytest.raises(ValueError, match="2025, male, 50: .* more than 1"):
        project(first, **figures)
    # With no deaths at that age the two add up to 1, which is allowed.
    none = rates.death_attained.copy()
    none[1, 50] = 0.0
    figures = published(
        replace(rates, recovery_attained=sure, death_attained=none)
    )
    done = project(first, **figures)
    assert cell(done, 1, 2025, "di_event") == "recovery"
    # Nobody else is there, so other pairs don't matter.
    project(
        opening({"age": 51, "female": False, "disability": 1000.0}),
        **published(replace(rates, recovery_attained=sure)),
    )


@pytest.mark.filterwarnings("ignore:.*expected deaths:RuntimeWarning")
def test_the_chance_among_survivors_is_the_deaths_steps_own():
    """What the deaths step logs for the dead is what the run divides by."""
    figures, deaths = published(), {}
    step = partial(figures["death_step"], death_log=deaths)
    seen = {}
    rows = [
        {"age": 25 + n % 40, "female": n % 2 == 0, "disability": 900.0}
        | {"household_id": n + 1}
        for n in range(3000)
    ]
    project(opening(*rows), **(figures | {"death_step": step}))
    for year, log in deaths.items():
        chance = disabled_chances(year, figures["tables"], figures["di_rates"])
        for row in log[log["di_entitled"]].itertuples():
            sex = int(row.sex == "male")
            seen[year, sex, row.start_age] = row.q_applied
            assert chance[sex, row.start_age] == pytest.approx(
                row.q_applied, rel=1e-12
            )
    assert len(seen) > 50
    first = disabled_chances(2025, figures["tables"], figures["di_rates"])
    assert first[1, 50] == pytest.approx(0.0279371, abs=5e-8)


# Wrong inputs that got through --------------------------------------------


def bea(**wrong) -> pd.DataFrame:
    """Bea and Ben, both alive and married to each other, with other cells."""
    wife = {"age": 70, "code": 1, "spouse": 2, "dependents": 1000.0}
    first = copy_partners(opening(wife, HUSBAND, CHILD))
    kinds = first.dtypes
    return cells(first, 1, **wrong).astype(kinds)


@pytest.mark.parametrize(
    ("wrong", "rule"),
    [
        # The reviewer's case: her living husband is recorded as dead.
        ({"partner_died_year": 2024, "late_spouse_person_id": 2}, "wasn't"),
        (
            {"partner_died_year": 2024, "late_spouse_person_id": 2},
            "a late spouse who is alive",
        ),
        ({"partner_died_year": 2024}, "beside a living spouse"),
        ({"late_spouse_person_id": 9}, "a late spouse without the year"),
    ],
)
def test_a_living_husband_recorded_as_dead_is_refused(wrong, rule):
    check_table(bea())
    if "partner_died_year" in wrong:
        wrong = wrong | {"survivor_outcome": "waiting"}
    first = bea(**wrong)
    with pytest.raises(ValueError, match=rule):
        check_table(first)
    with pytest.raises(ValueError, match=rule):
        go(first)


def test_a_death_in_a_later_year_is_refused():
    widow = opening({"age": 70, "code": 4, "survivors": 900.0}, {"age": 30})
    cells(widow, 1, late_spouse_person_id=9, survivor_outcome="waiting")
    cells(widow, 1, partner_claim_state="paid")
    check_table(cells(widow, 1, partner_died_year=2024))
    with pytest.raises(ValueError, match="death after this year"):
        check_table(cells(widow, 1, partner_died_year=2025))
    with pytest.raises(ValueError, match="a late spouse who is alive"):
        check_table(
            cells(widow, 1, partner_died_year=2024, late_spouse_person_id=2)
        )


@pytest.mark.parametrize(
    ("number", "wrong", "rule"),
    [
        # A carer who names herself, and a child who is too old for it.
        (1, {"care_child_person_id": 1}, "in care who is the carer"),
        (3, {"age": 16, "birth_year": 2008}, "in care who is 16 or over"),
        # One row of another year, with the age that fits that year.
        (3, {"year": 2025, "age": 11}, "more than one year"),
        # Somebody with a disability benefit called a retired worker.
        (4, {"worker_type": "retired_worker"}, "another worker_type"),
        (2, {"worker_type": "disabled_worker"}, "another worker_type"),
        (5, {"worker_type": "none"}, "another worker_type"),
        (1, {"worker_type": "two_worker_amounts"}, "another worker_type"),
    ],
)
def test_other_wrong_inputs_are_refused(number, wrong, rule):
    def home(**more):
        return opening(
            {"age": 59, "code": 1, "spouse": 2},
            HUSBAND,
            CHILD,
            {"age": 50, "disability": 900.0},
            {"age": 61, "retirement": 300.0},
        )

    check_table(copy_partners(home()))
    with pytest.raises(ValueError, match=rule):
        check_table(copy_partners(cells(home(), number, **wrong)))


# The list of changes ------------------------------------------------------


@pytest.fixture(scope="module")
def widowed_year():
    """2025, in which a woman of 74 loses her husband and Kim turns 18."""
    wife = {"age": 73, "code": 1, "spouse": 2, "dependents": 500.0}
    kim = {"age": 17, "dependents": 300.0, "household_id": 2}
    done = go(opening(wife, HUSBAND, kim), deaths={2025: [2]}, last=2025)
    before, after = done.tables[2024], done.tables[2025]
    return before, after, done.changes[2025]


def test_numbers_that_are_not_whole_are_refused(widowed_year):
    """Half of one added to each number names nobody. It isn't cut off."""
    before, after, changes = widowed_year
    check_changes(before, after, 0.0, changes)
    check_changes(before, after, 0.0, changes.astype({"person_id": "Int64"}))
    for column in ("person_id", "year"):
        wrong = changes.assign(**{column: changes[column] + 0.5})
        with pytest.raises(ValueError, match=f"a {column} that isn't a whole"):
            check_changes(before, after, 0.0, wrong)
    large = changes.astype({"person_id": object})
    large.loc[0, "person_id"] = None
    with pytest.raises(ValueError, match="a person_id that isn't a whole"):
        check_changes(before, after, 0.0, large)


@pytest.mark.parametrize(
    ("right", "wrong"),
    [
        ("widowed", "reached_18"),
        ("widowed", "kept"),
        ("widowed", "own_ended"),
        ("widowed", "no_child_under_16"),
        ("worker_died", "worker_not_paid"),
        ("worker_died", "own_ended"),
        ("reached_18", "worker_died"),
        ("reached_18", "worker_not_paid"),
    ],
)
def test_a_reason_that_did_not_happen_is_refused(widowed_year, right, wrong):
    """A woman of 74 doesn't get a widow's benefit for turning 18."""
    before, after, changes = widowed_year
    other = changes.assign(reason=changes["reason"].replace(right, wrong))
    assert not other.equals(changes)
    with pytest.raises(ValueError, match="reason"):
        check_changes(before, after, 0.0, other)


# Smaller findings ---------------------------------------------------------


def test_a_cent_more_is_enough():
    """A full benefit of 1,000 beside an own 999.99, from 70 on.

    In floating point the difference is a little less than a cent.
    """
    for own, expected in (
        (999.99, (0.01, "started")),
        (999.991, (0.0, "own_is_larger")),
        (1000.0, (0.0, "own_is_larger")),
    ):
        assert 1000 - 999.99 < 0.01
        assert answer(2024, 1954, 1000.0, monthly_retirement=own) == expected
    both = {"monthly_retirement": 500.0, "monthly_survivors": 499.99}
    assert answer(2024, 1954, 1000.0, **both) == (500.0, "started")


def test_people_grow_older_than_120():
    """She is 119 in 2024, and nobody dies.

    Ages above 119 have its chance of death.
    """
    done = go(cells(opening({"age": 90}), 1, age=119, birth_year=1905))
    ages = [cell(done, 1, year, "age") for year in done.tables]
    assert ages == [119, 120, 121, 122]
    seen = published()["tables"].death_rate(2027, 121, "female")
    assert seen == published()["tables"].death_rate(2027, 119, "female")


def test_nobody_opens_the_run_older_than_120():
    old = cells(opening({"age": 90}), 1, age=121, birth_year=1903)
    with pytest.raises(ValueError, match="older than 120 at the start"):
        go(old)


# The three planted faults that no test caught -----------------------------


@pytest.mark.parametrize("born", [1966, 1970, 1975])
def test_a_disabled_carer_under_60_has_three_quarters(born):
    """1,530 x 75% less an own 102. With the cut alone it's 1,021.02."""
    child = {"care_child_person_id": 3, "care_record": "partner"}
    own = {"monthly_disability": 100.0}
    got = answer(2025, born, 1500.0, **own, **child)
    assert got == (1045.50, "started")


def test_a_late_spouses_record_is_followed_in_later_years():
    """A wrong record in the second year after the death is refused, too."""
    wife = {"age": 70, "code": 1, "spouse": 2}
    done = go(opening(wife, HUSBAND), deaths={2025: [2]})
    for year in (2026, 2027):
        before, after = done.tables[year - 1], done.tables[year]
        check_changes(before, after, 0.0, done.changes[year])
        assert after["partner_died_year"].tolist() == [2025]
        wrong = after.assign(partner_full_benefit=2001.0)
        with pytest.raises(ValueError, match="late spouse's full benefit"):
            check_changes(before, wrong, 0.0, done.changes[year])


@pytest.mark.parametrize("sex", ["female", "male"])
def test_a_table_for_one_sex_is_not_enough(sex):
    other = "male" if sex == "female" else "female"
    tables = YearlyTables.invented(
        death_probability={(2025, sex): np.full(120, 0.1)}
    )
    with pytest.raises(MissingFigureError, match=f"2025, {other}"):
        tables.require([2025], only=("death_rate",))
