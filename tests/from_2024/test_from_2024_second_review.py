"""The cases of the second outside review, each worked out by hand.

Everybody is invented, and the increases are zero, so an amount moves only
with an event. A widow(er)'s cut at 60 is 28.5 percent, and it shrinks evenly
over the 84 months to 67 for births from 1962 on, 42 U.S.C. 402(q)(9)(B). With
a child of the late partner in care it leaves at least 75 percent, (q)(5)(D).
"""

from __future__ import annotations

from dataclasses import replace
from itertools import product
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from from_2024_figures import recovery_rates
from test_from_2024_in_payment import cents, person
from test_from_2024_in_payment import run as pay_alone
from test_from_2024_reviewed_cases import (
    CHILD,
    HUSBAND,
    cell,
    cells,
    go,
    opening,
    paid,
)
from test_from_2024_widowing import PARAMS, answer, widow

from populace_dynamics.engine import di_entitlement
from populace_dynamics.from_2024 import care, in_payment, runner, widowing
from populace_dynamics.from_2024.columns import (
    check_changes,
    check_table,
    copy_partners,
)

WIFE = {"age": 59, "code": 1, "spouse": 2}
#: A child who is paid on somebody else's record, after a death.
ORPHAN = {"age": 7, "survivors": 480.0}
YEARS = (2024, 2025, 2026, 2027)


def why(done, number: int, year: int) -> dict:
    rows = done.changes[year]
    rows = rows[rows["person_id"] == number]
    return dict(zip(rows["kind"], rows["reason"], strict=True))


def fuller(first: pd.DataFrame) -> pd.DataFrame:
    """The husband, person 2, claimed at full age: all of his 2,000."""
    return cells(first, 2, monthly_retirement=2000.0, claim_factor=1.0)


# 1. Every child in care is looked at ---------------------------------------


@pytest.mark.parametrize(
    "children",
    [
        # The reviewer's case, the ages swapped, and the rows swapped.
        [CHILD | {"age": 11}, ORPHAN],
        [CHILD | {"age": 7}, ORPHAN | {"age": 11}],
        [ORPHAN, CHILD | {"age": 11}],
        # Three, and a younger one without a payment.
        [ORPHAN, CHILD | {"age": 11}, ORPHAN | {"age": 9}],
        [{"age": 3}, ORPHAN, CHILD | {"age": 12}],
        # Five with 500, and ten with 1,000: another reader's case.
        [{"age": 5, "survivors": 500.0}, CHILD],
    ],
)
def test_one_child_on_the_late_husbands_record_is_enough(children):
    """1,500 are 75 percent of 2,000. The cut of 60 alone leaves 1,430."""
    done = go(opening(WIFE, HUSBAND, *children), deaths={2025: [2]})
    assert paid(done, 1) == pytest.approx([0, 1500, 1500, 1500])
    his = 3 + [child.get("dependents", 0) > 0 for child in children].index(1)
    for year in YEARS:
        assert cell(done, 1, year, "care_child_person_id") == his
        assert cell(done, 1, year, "care_record") == "partner"


def test_children_on_other_records_are_not_enough():
    done = go(
        opening(WIFE, HUSBAND, ORPHAN, ORPHAN | {"age": 11}, {"age": 3}),
        deaths={2025: [2]},
    )
    assert paid(done, 1) == pytest.approx([0, 1430, 1430, 1430])


@pytest.mark.parametrize(
    ("others", "named"),
    [
        # Her own amount shows a child of his at home. That's hardly the one
        # who is paid after somebody else's death.
        ([ORPHAN, {"age": 11}], 4),
        ([{"age": 11}, ORPHAN], 3),
        # A child who is paid as a dependent comes first.
        ([{"age": 5}, ORPHAN, CHILD], 5),
        ([ORPHAN], 3),
    ],
)
def test_which_child_a_paid_carer_has_in_care(others, named):
    carer = WIFE | {"dependents": 500.0}
    first = opening(carer, HUSBAND, *others)
    assert first.loc[0, "care_child_person_id"] == named
    assert first.loc[0, "care_record"] == "partner"


@pytest.mark.parametrize("wives", [0.0, 500.0])
@pytest.mark.parametrize("leaves", ["dies", "is 16"])
@pytest.mark.parametrize("next_child", [ORPHAN, {"age": 7}])
def test_the_next_child_shows_a_record_of_its_own(wives, leaves, next_child):
    """His child is gone or grown in 2025 or 2026, before she is 60.

    The other one isn't known as his, whether she was paid as a wife or not.
    """
    child = CHILD | {"age": 14 if leaves == "is 16" else 10}
    first = opening(
        WIFE | {"age": 58, "dependents": wives}, HUSBAND, child, next_child
    )
    gone = {} if leaves == "is 16" else {2026: [3]}
    done = go(first, deaths={2025: [2]} | gone)
    assert paid(done, 1) == pytest.approx([wives, 0, 1430, 1430])
    assert cell(done, 1, 2025, "care_child_person_id") == 3
    assert cell(done, 1, 2025, "care_record") == "partner"
    assert cell(done, 1, 2026, "care_child_person_id") == 4
    assert cell(done, 1, 2026, "care_record") == "unknown"


@pytest.mark.parametrize("died", [2025, 2026, 2027])
@pytest.mark.parametrize("wives", [0.0, 500.0])
def test_the_year_of_his_death_does_not_change_what_a_child_shows(died, wives):
    """His child is 16 in 2026, and an orphan of 7 follows."""
    child = CHILD | {"age": 14}
    first = opening(WIFE | {"dependents": wives}, HUSBAND, child, ORPHAN)
    done = go(first, deaths={died: [2]})
    assert cell(done, 1, 2026, "care_record") == "unknown"
    # 1,500 in 2025 alone, and the cut goes by her age in the year he died.
    survivors = paid(done, 1, "survivors")[1:]
    at = {2025: 1430.0, 2026: 1511.428571, 2027: 1592.857143}[died]
    before = [1500.0 if year == 2025 else at for year in range(died, 2026)]
    after = [at] * (2027 - max(died, 2026) + 1)
    assert survivors == pytest.approx([0] * (died - 2025) + before + after)


def test_a_grandfathers_death_shows_nothing_new():
    """While he lives, his record could pay both children.

    So they aren't known as the husband's, and stay that way when he and the
    older child have died.
    """
    grandfather = {"age": 74, "code": 4, "retirement": 900.0}
    first = opening(
        WIFE | {"age": 58}, HUSBAND, CHILD | {"age": 9}, CHILD, grandfather
    )
    done = go(first, deaths={2025: [2, 3, 5]})
    assert paid(done, 1) == pytest.approx([0, 0, 1430, 1430])
    assert cell(done, 1, 2027, "care_child_person_id") == 4
    assert cell(done, 1, 2027, "care_record") == "unknown"


def test_two_children_on_his_record_follow_each_other():
    first = opening(WIFE, HUSBAND, CHILD | {"age": 9}, CHILD)
    done = go(first, deaths={2025: [2], 2026: [3]})
    assert paid(done, 1) == pytest.approx([0, 1500, 1500, 1500])
    assert cell(done, 1, 2026, "care_child_person_id") == 4
    assert cell(done, 1, 2026, "care_record") == "partner"


# 2. Who is in care, and then the benefit -----------------------------------


@pytest.mark.parametrize(
    ("own", "child", "dies", "expected"),
    [
        # The reviewer's case. Beside 500 the cut of 60 is on 1,500 alone,
        # 1,572.50 in all, and then on all of it: 2,000 x 71.5%.
        (500.0, 14, None, [500, 1572.5, 1430, 1430]),
        (500.0, 10, 2026, [500, 1572.5, 1430, 1430]),
        # The child is 16, or dies, a year later.
        (500.0, 13, None, [500, 1572.5, 1500, 1430]),
        (500.0, 10, 2027, [500, 1572.5, 1500, 1430]),
        (500.0, 10, None, [500, 1572.5, 1500, 1500]),
        # Or a year earlier: 1,572.50 were never a mother's part.
        (500.0, 15, None, [500, 1572.5, 1430, 1430]),
        # Beside 10 the cut leaves 1,432.85, and the child had made it 1,500.
        (10.0, 14, None, [10, 1500, 1430, 1430]),
        (10.0, 13, None, [10, 1500, 1500, 1430]),
        (10.0, 10, 2026, [10, 1500, 1430, 1430]),
        # Beside 100 it leaves 1,458.50, so her survivors' part of 1,400 rises
        # to 1,430 although the care ends.
        (100.0, 14, None, [100, 1500, 1430, 1430]),
    ],
)
def test_a_recovery_and_the_end_of_care(own, child, dies, expected):
    """She is 60 in 2025, when he dies, and recovers at 61, in 2026."""
    first = opening(
        WIFE | {"disability": own}, HUSBAND, CHILD | {"age": child}
    )
    deaths = {2025: [2]} | ({dies: [3]} if dies else {})
    done = go(
        fuller(first), deaths=deaths, di_rates=recovery_rates(women=[60])
    )
    assert paid(done, 1) == pytest.approx(expected)
    assert cell(done, 1, 2027, "survivor_outcome") == "started"
    assert cell(done, 1, 2027, "survivor_started_year") == 2025


def test_the_reasons_when_a_recovery_and_the_end_of_care_meet():
    """The one that moved the amount is named: up with her own, else down."""
    for own, reason in ((10.0, "care_ended"), (100.0, "own_ended")):
        first = opening(
            WIFE | {"disability": own}, HUSBAND, CHILD | {"age": 14}
        )
        done = go(
            fuller(first),
            deaths={2025: [2]},
            di_rates=recovery_rates(women=[60]),
        )
        assert why(done, 1, 2026) == {
            "disability": "recovered",
            "survivors": reason,
        }


def test_the_three_quarters_end_with_the_care():
    """1,500, and 1,430 once the child is 16: the manual's example, too.

    RS 00615.340: "their rate goes back to the 71.5%". The cut stays that of
    60. At 61 it would leave 1,511.43.
    """
    first = opening(WIFE, HUSBAND, CHILD | {"age": 14})
    done = go(first, deaths={2025: [2]})
    assert paid(done, 1) == pytest.approx([0, 1500, 1430, 1430])
    assert why(done, 1, 2026) == {"survivors": "care_ended"}
    # From 61 on the cut leaves more than 75 percent, and nothing changes.
    first = opening(WIFE | {"age": 60}, HUSBAND, CHILD | {"age": 14})
    done = go(first, deaths={2025: [2]})
    assert paid(done, 1)[1:] == pytest.approx([1511.428571] * 3)
    assert why(done, 1, 2026) == {}


def test_an_own_benefit_that_is_larger_again():
    """Beside her own 1,450 the child had made it 1,500, and then she is 61.

    Her widow's benefit began at 60, so its cut stays: 1,430 are less than
    her own. The 1,592.86 of a start at 62 never come.
    """
    first = opening(
        WIFE | {"retirement": 1450.0}, HUSBAND, CHILD | {"age": 14}
    )
    done = go(first, deaths={2025: [2]})
    assert paid(done, 1) == pytest.approx([1450, 1500, 1450, 1450])
    for year in (2026, 2027):
        assert cell(done, 1, year, "survivor_outcome") == "own_is_larger"
        assert cell(done, 1, year, "survivor_started_year") == 2025
        assert cell(done, 1, year, "family_role") == "none"


def two_amounts(first, retirement: float, disability: float, number=1):
    """Somebody has a retirement and a disability amount in the file."""
    return cells(
        first,
        number,
        monthly_retirement=retirement,
        monthly_disability=disability,
        worker_type="two_worker_amounts",
        full_benefit=np.nan,
        claim_factor=np.nan,
    )


def test_a_recovery_pays_again_what_the_end_of_care_had_ended():
    """Her own 700 and 740 are less than 1,500, and more than 1,430.

    So nothing is paid beside them once the child is 16, in 2026. When she
    recovers in 2027, 740 end, and 1,430 less 700 are paid as a survivor's.
    """
    first = opening(
        WIFE | {"disability": 1440.0}, HUSBAND, CHILD | {"age": 14}
    )
    done = go(
        two_amounts(fuller(first), 700.0, 740.0),
        deaths={2025: [2]},
        di_rates=recovery_rates(women=[61]),
    )
    assert paid(done, 1) == pytest.approx([1440, 1500, 1440, 1430])
    assert paid(done, 1, "survivors") == pytest.approx([0, 60, 0, 730])
    roles = [cell(done, 1, year, "family_role") for year in YEARS]
    assert roles == ["none", "adult", "none", "adult"]
    assert cell(done, 1, 2027, "survivor_outcome") == "started"
    assert cell(done, 1, 2027, "survivor_started_year") == 2025


@pytest.mark.parametrize(
    ("age", "child", "died", "expected"),
    [
        # In one year he dies and the child is 16. She is 60, or 61.
        (59, 15, 2025, [300, 300, 300, 300]),
        (59, 14, 2026, [300, 300, 300, 300]),
        # The child is 16 a year after his death.
        (59, 14, 2025, [300, 300, 300, 300]),
        # Or a year before it: a wife of 60 needs a child, and has none.
        (59, 15, 2026, [300, 0, 0, 0]),
        # At 59 a widow needs one, too.
        (58, 15, 2025, [300, 0, 0, 0]),
        # At 62 not even a wife does.
        (61, 15, 2026, [300, 300, 300, 300]),
    ],
)
def test_his_death_and_the_end_of_care_in_one_year(age, child, died, expected):
    """She has 300 for the child. His full benefit isn't known.

    So a widow's benefit can't be worked out. From 60 on she needs no child in
    care for one, and keeps the 300 at least, whichever event came first.
    """
    first = opening(
        WIFE | {"age": age, "dependents": 300.0},
        HUSBAND,
        CHILD | {"age": child},
    )
    first = cells(
        first,
        2,
        worker_type="retirement_before_62",
        full_benefit=np.nan,
        claim_factor=np.nan,
    )
    done = go(first, deaths={died: [2]})
    assert paid(done, 1) == pytest.approx(expected)
    if expected[-1]:
        assert why(done, 1, died) == {
            "dependents": "worker_died",
            "survivors": "kept",
        }


def test_a_widow_of_59_loses_both_amounts_with_the_child():
    """She has 200 as a survivor, too. He dies and the child is 16 in 2025."""
    her = WIFE | {"age": 58, "dependents": 300.0, "survivors": 200.0}
    first = opening(her, HUSBAND, CHILD | {"age": 15})
    done = go(first, deaths={2025: [2]}, last=2025)
    assert paid(done, 1) == [500, 0]


def begun_at_60(own: float, survivors: float) -> pd.DataFrame:
    """A widow of 66, with the benefit that began at 60, in 2018.

    Born in 1958, she has her own disability benefit until 2025.
    """
    first = opening(
        {"age": 66, "code": 4, "disability": own, "survivors": survivors},
        CHILD | {"age": 14, "dependents": 0.0, "survivors": 900.0},
    )
    return cells(
        first,
        1,
        partner_died_year=2018,
        late_spouse_person_id=99,
        survivor_outcome="started",
        survivor_started_year=2018,
        partner_worker_type="retired_worker",
        partner_claim_state="paid",
        partner_full_benefit=2000.0,
        partner_claim_factor=1.0,
        care_child_person_id=2,
        care_record="partner",
    )


@pytest.mark.parametrize(
    ("own", "survivors", "expected"),
    [
        # 1,500 with the child. Without: 2,000 - 28.5% x 1,900 = 1,458.50,
        # because the cut goes on sparing the part that the disability
        # benefit covered. A cut on all of it would give 1,430.
        (100.0, 1400.0, [1500, 1500, 1458.5, 1458.5]),
        # Never raised by the child: 2,000 - 28.5% x 1,500 = 1,572.50.
        (500.0, 1072.5, [1572.5] * 4),
        # Kept from what was paid before, so the child had no part in it.
        (100.0, 1600.0, [1700] * 4),
    ],
)
def test_the_end_of_care_after_a_conversion(own, survivors, expected):
    """Her benefit converts in 2025, and the child is 16 in 2026."""
    done = go(begun_at_60(own, survivors))
    assert cell(done, 1, 2025, "di_conversion_year") == 2025
    assert paid(done, 1) == pytest.approx(expected)


def by_hand(age, disability, retirement, recovers, care_ends, died):
    """A widow's survivors' amounts of 2025 to 2027, from the law alone.

    Each year goes by what holds at its end, and by the age at which the
    benefit began. No order of events comes into it.
    """
    began, amounts = None, []
    for year in YEARS[1:]:
        now = age + year - 2024
        benefit = disability if year < recovers else 0.0
        if year == recovers and now < 60 and disability:
            began = None
        start = began or now
        cut = 0.285 * (84 - 12 * (max(start, 60) - 60)) / 84
        left = 2000 - cut * (2000 - (0 if retirement else benefit))
        if year < care_ends:
            left = max(left, 1500)
        more = max(left - benefit - retirement, 0.0)
        if year >= died and more and (now >= 60 or benefit):
            began = start
        amounts.append(more if began else 0.0)
    return amounts


@pytest.mark.parametrize("ages", [(), (57, 60), (58, 61), (59, 62)])
def test_no_order_of_a_years_events_matters(ages):
    """420 homes: deaths, recoveries and the end of care in every order.

    Women who were of one of ``ages`` at the end of a year recover in the
    next. An own 1,450 is more than the 1,430 of 60, and less than 1,500. So
    are 740 and 700 together, of which a recovery leaves the 700.
    """
    rows, homes, deaths = [], [], {year: [] for year in YEARS[1:]}
    owns = [(0, 0), (10, 0), (100, 0), (500, 0), (0, 1450)]
    owns += [(400, 300), (740, 700)]
    ends = [(15, 2025), (14, 2026), (13, 2027)]
    ends += [(8, 2025), (8, 2026), (8, 2027)]
    for age, own, died, (child, gone) in product(
        range(57, 62), owns, (2025, 2026), ends
    ):
        n, home = len(rows) + 1, {"household_id": len(homes) + 1}
        hers = {"disability": float(sum(own))} if own[0] else {}
        hers = hers or {"retirement": float(own[1])}
        rows += [
            home | {"age": age, "code": 1, "spouse": n + 1} | hers,
            home | HUSBAND | {"spouse": n},
            home | CHILD | {"age": child},
        ]
        deaths[died].append(n + 1)
        if child == 8:
            deaths[gone].append(n + 2)
        years = [2025 + at - age for at in ages if at >= age]
        homes.append((n, (age, *own, min(years, default=2100), gone, died)))
    first = opening(*rows)
    his = first["monthly_retirement"] == HUSBAND["retirement"]
    first.loc[his, ["monthly_retirement", "claim_factor"]] = 2000.0, 1.0
    for number, (_, *own, _, _, _) in homes:
        if all(own):
            first = two_amounts(first, own[1], own[0], number)
    done = go(first, deaths=deaths, di_rates=recovery_rates(women=ages))
    got = pd.DataFrame(
        {
            year: done.tables[year].set_index("person_id")["monthly_survivors"]
            for year in YEARS[1:]
        }
    )
    numbers = [number for number, _ in homes]
    expected = [by_hand(*home) for _, home in homes]
    wrong = np.abs(got.loc[numbers].to_numpy() - np.array(expected)) > 1e-6
    assert [homes[n] for n in np.flatnonzero(wrong.any(axis=1))] == []


@pytest.mark.parametrize("year", [2025, 2026])
@pytest.mark.parametrize("own", [0.0, 300.0])
def test_a_carer_of_55_whose_disability_and_care_have_ended(year, own):
    """Her child is 16 in 2026. By then she isn't disabled any more.

    So neither the child nor a disability gives her the 800.
    """
    carer = person(
        1,
        1971,
        surv=800.0,
        dis=own,
        role="carer",
        child=2,
        reports_disability=True,
    )
    history = pay_alone([carer, person(2, 2010)], recovers={1: year})
    if year == 2025:
        assert history.paid(1, 2025) == cents(survivors=816.0 + own * 1.02)
    assert history.paid(1, 2026) == {}
    assert history.why(1, 2026)["survivors"] == "no_child_under_16"


def test_a_recovery_after_the_care_has_ended():
    """Her child is 16 in 2025. She is 54 and disabled, so the 800 go on.

    She recovers in 2026, and they still do. By law they would end:
    ``LEFT_OUT`` says so.
    """
    carer = person(1, 1971, surv=800.0, dis=300.0, role="carer", child=2)
    history = pay_alone([carer, person(2, 2009)], recovers={1: 2026})
    assert history.cell(1, 2025, "family_role") == "adult"
    assert history.paid(1, 2026) == cents(survivors=840.48)


def test_a_disability_benefit_shows_a_disability():
    """She reports none, and has 300 for one, so the 800 go on at 55."""
    carer = person(1, 1971, surv=800.0, dis=300.0, role="carer", child=2)
    history = pay_alone([carer, person(2, 2010)])
    amounts = cents(survivors=840.48, disability=315.18)
    assert history.paid(1, 2026) == amounts
    assert history.cell(1, 2026, "family_role") == "adult"


@pytest.mark.parametrize("recovers", [None, 2026, 2027])
def test_a_disabled_child_who_recovers_leaves_care(recovers):
    """She is 45. The child is 17 in 2026, and disabled until it recovers."""
    child = person(2, 2009, dis=50.0, reports_disability=True)
    history = pay_alone(
        [person(1, 1981, surv=800.0, role="carer", child=2), child],
        recovers={2: recovers} if recovers else {},
    )
    paid_in = [bool(history.paid(1, year)) for year in YEARS]
    assert paid_in == [year < (recovers or 2100) for year in YEARS]


# 3. A retirement and a disability amount at once ---------------------------

BOTH = {"monthly_retirement": 700.0, "monthly_disability": 300.0}


def test_a_retirement_benefit_puts_the_cut_on_the_whole():
    """63, 48 of 84 months early: 2,000 x (1 - 28.5% x 48/84) - 1,000.

    That's 674.29, and 687.77 with an increase of 2 percent. 402(q)(3)(E):
    whoever has a retirement benefit in the first month of the widow's benefit
    gets the cut of paragraph (1). (C) would spare 300 of it: 723.14.
    """
    assert answer(2025, 1962, 2000.0, **BOTH) == (687.77, "started")
    alone = {"monthly_disability": 1000.0}
    # (C) alone: 1,000 x (1 - 28.5% x 48/84) x 1.02.
    assert answer(2025, 1962, 2000.0, **alone) == (853.89, "started")


@pytest.mark.parametrize(
    ("recovers", "counted"), [((), [1, 1, 1, 1]), ((63,), [1, 1, 0, 0])]
)
def test_both_amounts_in_the_run(recovers, counted):
    """A recovery ends 300, and the widow's benefit of 63 pays them then.

    The run counts her for as long as she has both.
    """
    first = opening(WIFE | {"age": 62, "disability": 1000.0}, HUSBAND)
    both = {"worker_type": "two_worker_amounts", "full_benefit": np.nan}
    first = cells(fuller(first), 1, claim_factor=np.nan, **BOTH, **both)
    done = go(
        first, deaths={2025: [2]}, di_rates=recovery_rates(women=recovers)
    )
    assert paid(done, 1) == pytest.approx([1000] + [1674.29] * 3, abs=0.0051)
    counts = done.left_out.set_index(["line", "year"])["people"]
    assert counts["two worker amounts"].tolist() == counted


def test_both_amounts_are_counted_after_a_conversion():
    """Born in 1959, she's 67 in 2026: her 300 are added to the 700 then."""
    first = opening({"age": 65, "code": 4, "disability": 1000.0})
    done = go(two_amounts(first, 700.0, 300.0))
    assert paid(done, 1, "retirement") == [700, 700, 1000, 1000]
    counts = done.left_out.set_index(["line", "year"])["people"]
    assert counts["two worker amounts"].tolist() == [1, 1, 1, 1]


# 5. The late partner's claim status ----------------------------------------


@pytest.mark.parametrize("missing", [None, np.nan, pd.NA, pd.NaT, "", "Paid"])
def test_a_late_partner_needs_a_claim_status(missing):
    """Neither a missing word nor another one is an answer."""
    for of in (widow, lambda *a, **b: widow(*a, **b).to_dict()):
        with pytest.raises(ValueError, match="partner_claim_state"):
            widowing.new_widow(
                of(2025, 1950, 2000.0, partner_claim_state=missing),
                params=PARAMS,
            )


def test_nobody_knows_whether_he_was_paid():
    cells = {"partner_claim_state": "unknown", "monthly_survivors": 100.0}
    assert answer(2024, 1950, 2000.0, **cells) == (100.0, "partner_unknown")
    # Without a late partner there's no status to know.
    cells |= {"late_spouse_person_id": pd.NA, "partner_claim_state": None}
    assert answer(2024, 1950, 2000.0, **cells) == (100.0, "no_link")


def waiting(**cells_) -> pd.DataFrame:
    """A widow of 65 whose husband, person 9, died in 2024."""
    first = opening({"age": 65, "code": 4}, {"age": 30})
    usual = {
        "partner_died_year": 2024,
        "late_spouse_person_id": 9,
        "survivor_outcome": "waiting",
        "partner_worker_type": "retired_worker",
        "partner_claim_state": "paid",
        "partner_full_benefit": 2000.0,
        "partner_claim_factor": 1.0,
    }
    return cells(first, 1, **(usual | cells_))


@pytest.mark.parametrize("missing", [None, pd.NA])
def test_a_table_without_his_claim_status_is_refused(missing):
    first = waiting(partner_claim_state=missing)
    for check in (check_table, go):
        with pytest.raises(ValueError, match="without a partner_claim_state"):
            check(first)


def test_an_unknown_claim_status_in_the_run():
    """She gets no answer for good, and the run counts her."""
    first = waiting(partner_claim_state="unknown", partner_worker_type=None)
    done = go(first)
    assert paid(done, 1) == [0, 0, 0, 0]
    for year in YEARS[1:]:
        assert cell(done, 1, year, "survivor_outcome") == "partner_unknown"
    counts = done.left_out.set_index(["line", "year"])["people"]
    assert counts["survivors, partner_unknown"].tolist() == [0, 1, 1, 1]
    # His status known, she's paid from 66 on. Born in 1959, she's 6 of 78
    # months early: 2,000 x (1 - 28.5% x 6/78).
    assert paid(go(waiting()), 1)[1:] == pytest.approx([1956.153846] * 3)


def test_only_a_late_partners_status_can_be_unknown():
    first = copy_partners(opening(WIFE, HUSBAND))
    with pytest.raises(ValueError, match="another claim_state"):
        check_table(cells(first.copy(), 1, partner_claim_state="unknown"))
    with pytest.raises(ValueError, match="a code in claim_state"):
        check_table(cells(first.copy(), 1, claim_state="unknown"))


def test_a_child_in_care_needs_a_record():
    child = {"care_child_person_id": 3, "care_record": None}
    with pytest.raises(ValueError, match="care_record"):
        answer(2025, 1965, 1500.0, **child)


# 6. Contradictions ---------------------------------------------------------

RECORD = "an outcome that the late partner's record doesn't give"


@pytest.mark.parametrize(
    ("wrong", "rule"),
    [
        # The reviewer's: a benefit that has started and pays nothing.
        ({"survivor_outcome": "started"}, "started without a payment"),
        ({"survivor_outcome": "earlier_is_larger"}, "without a payment"),
        # An answer that his record can't have given.
        ({"survivor_outcome": "partner_not_paid"}, RECORD),
        ({"survivor_outcome": "partner_unknown"}, RECORD),
        ({"survivor_outcome": "no_full_benefit"}, RECORD),
        ({"survivor_outcome": "no_link"}, RECORD),
        # A full benefit of somebody who never had one.
        ({"partner_claim_state": "never"}, "who was never paid"),
        (
            {
                "survivor_outcome": "own_is_larger",
                "partner_full_benefit": None,
            },
            RECORD,
        ),
        # The reviewer's: first paid in 2027 on a row of 2024, and the like.
        ({"first_paid_year": 2027}, "a first_paid_year after"),
        ({"partner_first_paid_year": 2025}, "a partner_first_paid_year after"),
        ({"di_recovery_year": 2025}, "a di_recovery_year after"),
        ({"di_conversion_year": 2025}, "a di_conversion_year after"),
        ({"di_award_year": 2025}, "a di_award_year after"),
    ],
)
def test_three_more_contradictions_and_their_like_are_refused(wrong, rule):
    check_table(waiting())
    first = waiting(**wrong)
    if wrong.get("survivor_outcome") == "started":
        first = cells(first, 1, survivor_started_year=2024)
    with pytest.raises(ValueError, match=rule):
        check_table(first)


@pytest.fixture(scope="module")
def two_widowed_years():
    """Her husband, person 2, dies in 2025. She is 71 then."""
    wife = {"age": 70, "code": 1, "spouse": 2}
    done = go(opening(wife, HUSBAND, CHILD), deaths={2025: [2]}, last=2026)
    return done


@pytest.mark.parametrize("year", [2025, 2026])
@pytest.mark.parametrize(
    ("wrong", "rule"),
    [
        # The reviewer's: another late husband with the same amount.
        ({"late_spouse_person_id": 99}, "late spouse"),
        ({"late_spouse_person_id": pd.NA}, "late spouse"),
        ({"partner_birth_year": 1955}, "partner_birth_year"),
        ({"partner_claim_factor": 1.0}, "partner_claim_factor"),
        ({"partner_claim_state": "never"}, "partner_claim_state"),
        ({"partner_died_year": 2024}, "partner's death"),
        ({"survivor_started_year": 2024}, "start"),
        ({"birth_year": 1955}, "birth_year"),
        ({"sex": "male"}, "sex"),
        ({"marital_status": "divorced"}, "marital status"),
        ({"household_id": 7}, "household_id"),
        ({"reports_disability": True}, "reports_disability"),
    ],
)
def test_another_person_from_one_year_to_the_next(
    two_widowed_years, year, wrong, rule
):
    done = two_widowed_years
    before, after = done.tables[year - 1], done.tables[year]
    check_changes(before, after, 0.0, done.changes[year])
    other = cells(after.copy(), 1, **wrong)
    with pytest.raises(ValueError, match=rule):
        check_changes(before, other, 0.0, done.changes[year])


def test_nobody_widowed_in_the_run_is_paid_as_a_dependent(two_widowed_years):
    """There's no worker any more on whose record it could be paid."""
    for year in (2025, 2026):
        after = two_widowed_years.tables[year].copy()
        check_table(after)
        with pytest.raises(ValueError, match="after the partner's death"):
            check_table(cells(after, 1, monthly_dependents=500.0))


LOST = "in another year than last year's table has"


def test_a_partners_death_keeps_its_year(two_widowed_years):
    """The row of 2026 says that nobody has died. It had no link."""
    done = two_widowed_years
    unlinked = {
        "late_spouse_person_id": pd.NA,
        "survivor_outcome": "no_link",
        "survivor_started_year": pd.NA,
    }
    before, after = (
        cells(done.tables[year].copy(), 1, **unlinked) for year in (2025, 2026)
    )
    check_changes(before, after, 0.0, done.changes[2026])
    after = cells(after, 1, partner_died_year=pd.NA, survivor_outcome=None)
    check_table(after)
    with pytest.raises(ValueError, match=f"a partner's death {LOST}"):
        check_changes(before, after, 0.0, done.changes[2026])


@pytest.mark.parametrize("outcome", ["own_is_larger", "earlier_is_larger"])
def test_the_start_of_a_benefit_keeps_its_year(two_widowed_years, outcome):
    """She'd be asked again in the next year, for a new and smaller cut."""
    before, after = (two_widowed_years.tables[y].copy() for y in (2025, 2026))
    lost = {"survivor_started_year": pd.NA, "survivor_outcome": outcome}
    cells(after, 1, **lost)
    check_table(after)
    with pytest.raises(ValueError, match=f"the start of a benefit {LOST}"):
        check_changes(before, after, 0.0, two_widowed_years.changes[2026])


@pytest.mark.parametrize(
    ("age", "recovers", "wrong"),
    [
        # At 58 and at 59 the start goes with the disability that gave it.
        (56, 57, {}),
        (57, 58, {}),
        (56, 57, {"di_recovery_year": 2025}),
        # Her own 500 are still paid, so nothing has ended.
        (56, 57, {"monthly_disability": 500.0}),
        # At 60 it stays.
        (58, 59, {"survivor_started_year": pd.NA}),
    ],
)
def test_only_a_recovery_under_60_ends_a_start(age, recovers, wrong):
    """He dies in 2025, and her own 500 give her a benefit at once."""
    first = opening(WIFE | {"age": age, "disability": 500.0}, HUSBAND)
    rates = recovery_rates(women=[recovers])
    done = go(first, deaths={2025: [2]}, di_rates=rates, last=2026)
    before, after = done.tables[2025], done.tables[2026].copy()
    assert cell(done, 1, 2025, "survivor_started_year") == 2025
    assert pd.isna(cell(done, 1, 2026, "survivor_started_year")) == (age < 58)
    check_changes(before, after, 0.0, done.changes[2026])
    if wrong:
        if age == 58:
            wrong = wrong | {"survivor_outcome": "own_is_larger"}
        cells(after, 1, **wrong)
        with pytest.raises(ValueError, match=f"start of a benefit {LOST}"):
            check_changes(before, after, 0.0, done.changes[2026])


def test_only_the_married_can_be_widowed():
    """She was divorced, so nobody's death ends the 500 that she has."""
    first = opening({"age": 65, "code": 4, "dependents": 500.0})
    done = go(first, last=2025)
    after = done.tables[2025]
    check_changes(first, after, 0.0, done.changes[2025])
    row = [1, 2025, "dependents", "worker_died", 500.0, 0.0]
    listed = pd.DataFrame([row], columns=list(done.changes[2025]))
    widowed = cells(
        after.copy(),
        1,
        marital_status="widowed",
        partner_died_year=2025,
        survivor_outcome="no_link",
        monthly_dependents=0.0,
        family_role="none",
    )
    check_table(widowed)
    with pytest.raises(ValueError, match="marital status"):
        check_changes(first, widowed, 0.0, listed)


def test_another_living_husband_from_one_year_to_the_next():
    """Nobody marries in the run, so a link stays or ends with a death."""
    first = copy_partners(
        opening(WIFE, HUSBAND, WIFE | {"spouse": 4}, HUSBAND | {"spouse": 3})
    )
    done = go(first, last=2025)
    after = done.tables[2025]
    check_changes(first, after, 0.0, done.changes[2025])
    swapped = after.assign(
        spouse_person_id=pd.array([4, 3, 2, 1], dtype="Int64")
    )
    check_table(swapped)
    with pytest.raises(ValueError, match="another spouse"):
        check_changes(first, swapped, 0.0, done.changes[2025])


# 7. The recovery of a later year -------------------------------------------


def test_a_recovery_in_2026_is_one_among_the_survivors_too(monkeypatch):
    """He is 51, with chances of .4 of dying and .3 of recovering in 2026.

    Among those who live on that's .3 / (1 - .4) = .5. His draw is .45472, so
    he recovers. With .3, as published, he wouldn't.
    """
    drawn = []
    uniforms = di_entitlement._person_uniforms

    def seen(*args, **others):
        found = uniforms(*args, **others)
        drawn.extend(found[~np.isnan(found)])
        return found

    monkeypatch.setattr(di_entitlement, "_person_uniforms", seen)
    rates = recovery_rates()
    recovery, death = (np.zeros((2, 121)) for _ in range(2))
    recovery[1, 51], death[1, 51] = 0.3, 0.4
    him = {"age": 50, "female": False, "disability": 1000.0}
    done = go(
        opening(him),
        seed=2,
        di_rates=replace(
            rates,
            spec=replace(rates.spec, death_mode="explicit"),
            recovery_attained=recovery,
            death_attained=death,
        ),
    )
    assert drawn[1] == pytest.approx(0.45472, abs=5e-6)
    assert paid(done, 1) == [1000, 1000, 0, 0]


# An own retirement benefit that was claimed late or early ------------------


@pytest.mark.parametrize("female", [True, False])
@pytest.mark.parametrize(
    ("age", "factor", "beside", "then"),
    [
        (74, 1.08, 28.0, 1028.0),
        # The file has too much here, and nothing in the run lowers it.
        (74, 1.08, 100.0, 1028.0),
        (64, 0.7, 100.0, 1370.0),
    ],
)
def test_what_comes_on_top_of_an_own_benefit(
    female, age, factor, beside, then
):
    """The basic amounts are 900 and, for the partner, 2,000.

    Nobody claims a wife's or husband's benefit in the run, so what the file
    has goes on. By law it's half of 2,000 less the larger of the basic 900
    and the own benefit: 1,000 - 972 = 28 with credits for a late claim, and
    1,000 - 900 = 100, before a cut of its own, beside an own 630.

    After the partner's death the own benefit comes off as it's paid, with its
    credits or its cut, 402(k)(3)(A): 2,000 - 972 and 2,000 - 630. At 67 a
    widow(er) born in 1960 has no cut.
    """
    own = 900.0 * factor
    one = WIFE | {"age": age, "retirement": own, "dependents": beside}
    first = opening(one | {"female": female}, HUSBAND | {"female": not female})
    first = cells(fuller(first), 1, full_benefit=900.0, claim_factor=factor)
    done = go(first, deaths={2027: [2]})
    assert paid(done, 1, "retirement") == pytest.approx([own] * 4)
    assert paid(done, 1, "dependents") == pytest.approx([beside] * 3 + [0])
    assert paid(done, 1, "survivors") == pytest.approx([0] * 3 + [then])


# 8. and 9. What is printed and what the comments cite ----------------------


def test_the_printed_line_on_months_with_a_child_in_care():
    printed = " ".join(runner.LEFT_OUT.split())
    assert "the months in which the minimum really raised the payment" in (
        printed
    )
    assert "without months with a child in care" not in printed


def test_the_comments_name_the_captured_law():
    """The words that the comments cite are in the files that they name."""
    root = Path(__file__).parents[1] / "data/track_b"
    law = "arf_recompute_sources/lii_usc_402q_415f_excerpts.txt"
    words = (root / law).read_text()
    for part in ("(E) Notwithstanding", "(D) No widow 's", "(iii) in the"):
        assert part in words
    for module in (care, in_payment, widowing):
        assert law in module.__doc__
        assert "couldn't be read" not in module.__doc__
        assert "have not been read" not in module.__doc__
