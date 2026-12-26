"""Each line of the table of reasons, with a right case and wrong ones.

The right cases are years of real runs with invented people, without
increases. A wrong case is the same year with one thing changed: what
happened, or how the amount moved.
"""

from __future__ import annotations

from functools import cache

import numpy as np
import pandas as pd
import pytest
from from_2024_figures import recovery_rates
from test_from_2024_reviewed_cases import CHILD, HUSBAND, cells, go, opening

from populace_dynamics.from_2024 import columns
from populace_dynamics.from_2024.columns import check_changes

WIFE = {"age": 59, "code": 1, "spouse": 2}
CARER = WIFE | {"age": 40, "dependents": 500.0}
DISABLED_MAN = {"age": 50, "code": 1, "spouse": 1, "female": False}
DISABLED_MAN |= {"disability": 900.0}
NOBODY = {"age": 30}


def case(line, people, *, wrong, amount, unlike=None, year=2025, **run):
    """A line's kind, reason and place among the lines with both.

    The line is about person 1. ``wrong`` gives this year's cells, by person,
    with which the event hasn't happened. ``amount`` is a wrong amount.
    ``unlike`` has cells of person 1 to whom the line doesn't apply: this
    year's age, or last year's others. The lines about anybody have none.
    """
    return line, people, wrong, amount, unlike, year, run


CASES = [
    case(
        ("retirement", "converted", 0),
        [{"age": 66, "disability": 900.0}],
        wrong={1: {"di_conversion_year": pd.NA}},
        amount=901.0,
        unlike={"age": 64},
    ),
    case(
        ("disability", "converted", 0),
        [{"age": 66, "disability": 900.0}],
        wrong={1: {"di_conversion_year": pd.NA}},
        amount=1.0,
        unlike={"age": 64},
    ),
    case(
        ("disability", "recovered", 0),
        [{"age": 50, "disability": 900.0}],
        women=[50],
        wrong={1: {"di_recovery_year": pd.NA}},
        amount=450.0,
    ),
    case(
        ("survivors", "widowed", 0),
        [WIFE | {"survivors": 300.0}, HUSBAND],
        deaths={2025: [2]},
        wrong={1: {"survivor_started_year": 2024}},
        amount=299.0,
        unlike={"survivor_started_year": 2024},
    ),
    case(
        # 1,700 as a wife are more than the 1,430 of a widow.
        ("survivors", "kept", 0),
        [WIFE | {"dependents": 1700.0}, HUSBAND],
        deaths={2025: [2]},
        wrong={1: {"partner_died_year": 2024}},
        amount=1701.0,
        unlike={"age": 59},
    ),
    case(
        ("survivors", "own_ended", 0),
        [WIFE | {"disability": 500.0}, HUSBAND],
        deaths={2025: [2]},
        women=[60],
        year=2026,
        wrong={1: {"di_recovery_year": 2025}},
        amount=1000.0,
        unlike={"age": 59},
    ),
    case(
        ("survivors", "own_ended", 1),
        [WIFE | {"age": 56, "disability": 500.0}, HUSBAND],
        deaths={2025: [2]},
        women=[57],
        year=2026,
        wrong={1: {"di_recovery_year": 2025}},
        amount=1.0,
        unlike={"age": 60},
    ),
    case(
        ("survivors", "own_ended", 2),
        [{"age": 61, "code": 4, "disability": 500.0, "survivors": 300.0}],
        women=[61],
        wrong={1: {"di_recovery_year": pd.NA}},
        amount=801.0,
        unlike={"age": 59},
    ),
    case(
        ("survivors", "care_ended", 0),
        [WIFE, HUSBAND, CHILD | {"age": 14}],
        deaths={2025: [2]},
        year=2026,
        wrong={1: {"care_child_person_id": 3, "care_record": "partner"}},
        amount=1501.0,
        unlike={"survivor_started_year": pd.NA},
    ),
    case(
        ("survivors", "reached_18", 0),
        [{"age": 17, "survivors": 600.0}],
        wrong={1: {"reports_disability": True}},
        amount=900.0,
        unlike={"family_role": "adult_child"},
    ),
    case(
        ("survivors", "no_child_under_16", 0),
        [{"age": 40, "code": 4, "survivors": 600.0}, {"age": 15}],
        wrong={1: {"care_child_person_id": 2}},
        amount=300.0,
        unlike={"age": 60},
    ),
    case(
        ("dependents", "worker_died", 0),
        [WIFE | {"dependents": 500.0}, HUSBAND],
        deaths={2025: [2]},
        wrong={1: {"partner_died_year": 2024}},
        amount=250.0,
        unlike={"family_role": "adult_child"},
    ),
    case(
        # Her husband recovers, and so does somebody else at home. In the
        # wrong case he has a retirement benefit left.
        ("dependents", "worker_not_paid", 0),
        [CARER, DISABLED_MAN, {"age": 45, "disability": 900.0}, CHILD],
        women=[45],
        men=[50],
        wrong={2: {"monthly_retirement": 700.0}},
        amount=250.0,
        unlike={"family_role": "none"},
    ),
    case(
        ("dependents", "worker_not_paid", 1),
        [CHILD, {"age": 50, "disability": 900.0}, NOBODY],
        women=[50],
        wrong={3: {"monthly_retirement": 700.0}},
        amount=500.0,
        unlike={"family_role": "none"},
    ),
    case(
        ("dependents", "own_ended", 0),
        [{"age": 61, "code": 5, "disability": 500.0, "dependents": 300.0}],
        women=[61],
        wrong={1: {"di_recovery_year": pd.NA}},
        amount=801.0,
        unlike={"monthly_survivors": 10.0},
    ),
    case(
        ("dependents", "own_ended", 1),
        [{"age": 30, "disability": 500.0, "dependents": 300.0}, NOBODY],
        women=[30],
        wrong={2: {"monthly_retirement": 700.0}},
        amount=800.0,
        unlike={"family_role": "none"},
    ),
    case(
        ("dependents", "reached_18", 0),
        [{"age": 17, "dependents": 600.0}],
        wrong={1: {"reports_disability": True}},
        amount=900.0,
        unlike={"family_role": "adult_child"},
    ),
    case(
        ("dependents", "no_child_under_16", 0),
        [CARER, HUSBAND, {"age": 15}],
        wrong={1: {"care_child_person_id": 3}},
        amount=250.0,
        unlike={"age": 62},
    ),
]
NAMES = ["-".join(map(str, line)) for line, *_ in CASES]


@cache
def right(number: int):
    """The two tables and the changes of a case, by its place in the list."""
    _, people, *_, year, run = CASES[number]
    run = dict(run)
    rates = recovery_rates(run.pop("women", ()), run.pop("men", ()))
    done = go(opening(*people), di_rates=rates, last=year, **run)
    return done.tables[year - 1], done.tables[year], done.changes[year]


def refused(before, after, changes, kind: str) -> bool:
    """Whether the check stops at the reason of person 1's own amount."""
    with pytest.raises(ValueError, match="reason that the tables"):
        check_changes(before, after, 0.0, changes)
    wrong = columns._not_borne_out(
        changes, *(t.set_index("person_id") for t in (before, after)), 1.0
    )
    row = (changes["person_id"] == 1) & (changes["kind"] == kind)
    return row.sum() == 1 and bool(wrong[row.to_numpy()].all())


def the_line(number: int):
    kind, reason, place = CASES[number][0]
    lines = [x for x in columns.WHY if (x.kind, x.reason) == (kind, reason)]
    return lines[place]


def test_every_line_has_a_case():
    lines = [the_line(number) for number in range(len(CASES))]
    assert sorted(lines) == sorted(columns.WHY)
    assert len(set(lines)) == len(lines)
    for kind, reasons in columns.REASONS.items():
        assert set(reasons) == {x.reason for x in lines if x.kind == kind}


@pytest.mark.parametrize("number", range(len(CASES)), ids=NAMES)
def test_the_right_case_needs_its_line(number, monkeypatch):
    """It's taken with the line, and refused without it."""
    before, after, changes = right(number)
    kind, reason, _ = CASES[number][0]
    row = changes[(changes["person_id"] == 1) & (changes["kind"] == kind)]
    assert row["reason"].tolist() == [reason]
    check_changes(before, after, 0.0, changes)
    others = tuple(x for x in columns.WHY if x != the_line(number))
    monkeypatch.setattr(columns, "WHY", others)
    assert refused(before, after, changes, kind)


@pytest.mark.parametrize("number", range(len(CASES)), ids=NAMES)
def test_the_event_did_not_happen(number):
    before, after, changes = right(number)
    after = after.copy()
    for who, wrong in CASES[number][2].items():
        cells(after, who, **wrong)
    assert refused(before, after, changes, CASES[number][0][0])


@pytest.mark.parametrize("number", range(len(CASES)), ids=NAMES)
def test_the_line_is_about_somebody_else(number):
    before, after, changes = right(number)
    before, after, unlike = before.copy(), after.copy(), CASES[number][4]
    if unlike is None:
        assert the_line(number).who == "anybody"
        return
    cells(after if "age" in unlike else before, 1, **unlike)
    assert refused(before, after, changes, CASES[number][0][0])


@pytest.mark.parametrize("number", range(len(CASES)), ids=NAMES)
def test_the_amount_moved_in_another_way(number):
    """The table and the list agree on the wrong amount."""
    before, after, changes = right(number)
    (kind, _, _), _, _, amount, *_ = CASES[number]
    after = cells(after.copy(), 1, **{f"monthly_{kind}": amount})
    row = (changes["person_id"] == 1) & (changes["kind"] == kind)
    changes = changes.assign(after=changes["after"].mask(row, amount))
    assert refused(before, after, changes, kind)


def edited(done, who: int, kind: str, amount: float, reason: str, year=2025):
    """A year with another amount for one person, listed with a reason."""
    before, after = done.tables[year - 1], done.tables[year].copy()
    was = before.set_index("person_id").at[who, f"monthly_{kind}"]
    cells(after, who, **{f"monthly_{kind}": amount})
    row = [who, year, kind, reason, was, amount]
    changes = done.changes[year]
    changes = changes[
        (changes["person_id"] != who) | (changes["kind"] != kind)
    ]
    rows = [*changes.to_numpy(dtype=object).tolist(), row]
    return before, after, pd.DataFrame(rows, columns=list(changes))


def test_somebody_elses_recovery_does_not_end_a_wifes_amount():
    """The reviewer's case: her husband still has his 2,000."""
    first = opening(
        WIFE | {"age": 70, "dependents": 500.0},
        HUSBAND,
        {"age": 50, "disability": 900.0},
    )
    done = go(first, di_rates=recovery_rates(women=[50]), last=2025)
    wrong = edited(done, 1, "dependents", 0.0, "worker_not_paid")
    with pytest.raises(ValueError, match="reason that the tables"):
        check_changes(*wrong[:2], 0.0, wrong[2])


@pytest.mark.parametrize("disabled", [True, False])
@pytest.mark.parametrize("amount", [900.0, 300.0, 0.0])
def test_an_18th_birthday_raises_nothing(disabled, amount):
    """The reviewer's case: 600 of a disabled child, raised to 900.

    A disabled child's 600 don't end either, and nobody else's are halved.
    """
    child = {"age": 17, "dependents": 600.0, "disabled": disabled}
    done = go(opening(child), last=2025)
    before, after, changes = edited(
        done, 1, "dependents", amount, "reached_18"
    )
    if amount == 0 and not disabled:
        check_changes(before, after, 0.0, changes)
        return
    with pytest.raises(ValueError, match="reason that the tables"):
        check_changes(before, after, 0.0, changes)


@pytest.mark.parametrize("has", ["dependents", "survivors"])
def test_an_ended_own_benefit_is_added_to_an_amount_alone(has):
    """She has 300 on another record and 500 of her own, which end.

    So she gets 800 there, and nothing on the record that never paid her.
    """
    her = {"age": 61, "code": 5, "disability": 500.0, has: 300.0}
    done = go(opening(her), di_rates=recovery_rates(women=[61]), last=2025)
    assert done.tables[2025].at[0, f"monthly_{has}"] == 800
    other = {"dependents": "survivors", "survivors": "dependents"}[has]
    for amount in (500.0, 200.0):
        wrong = edited(done, 1, other, amount, "own_ended")
        with pytest.raises(ValueError, match="reason that the tables"):
            check_changes(*wrong[:2], 0.0, wrong[2])


def test_a_widow_of_60_needs_no_child_in_care():
    """Her husband dies and the child is 16. She keeps the 300 of a wife."""
    first = opening(WIFE | {"dependents": 300.0}, HUSBAND, CHILD | {"age": 15})
    done = go(first, deaths={2025: [2]}, last=2025)
    right_ = edited(done, 1, "dependents", 0.0, "worker_died")
    check_changes(*right_[:2], 0.0, right_[2])
    wrong = edited(done, 1, "dependents", 0.0, "no_child_under_16")
    with pytest.raises(ValueError, match="reason that the tables"):
        check_changes(*wrong[:2], 0.0, wrong[2])


UNPAID_MAN = {"age": 50, "code": 1, "spouse": 1, "female": False}


@pytest.mark.parametrize(
    ("people", "event", "wrong", "deaths", "year"),
    [
        # Her husband has a year of recovery, but he had no benefit to lose.
        (
            [CARER, UNPAID_MAN, CHILD],
            {2: {"di_recovery_year": 2025}},
            ("dependents", 0.0, "worker_not_paid"),
            {},
            2025,
        ),
        # So has a man at home, whose benefit had paid the child, it says.
        (
            [CHILD, {"age": 50}],
            {2: {"di_recovery_year": 2025}},
            ("dependents", 0.0, "worker_not_paid"),
            {},
            2025,
        ),
        # So has a grown child.
        (
            [{"age": 30, "disabled": True, "dependents": 300.0}],
            {1: {"di_recovery_year": 2025}},
            ("dependents", 0.0, "own_ended"),
            {},
            2025,
        ),
        # The child is 11, and still at home.
        (
            [CARER, HUSBAND, CHILD | {"age": 10}],
            {1: {"care_child_person_id": pd.NA, "care_record": None}},
            ("dependents", 0.0, "no_child_under_16"),
            {},
            2025,
        ),
        # The child of 16 has left care, and one of 9 is at home.
        (
            [CARER, HUSBAND, CHILD | {"age": 15}, {"age": 8}],
            {1: {"care_child_person_id": pd.NA, "care_record": None}},
            ("dependents", 0.0, "no_child_under_16"),
            {},
            2025,
        ),
        # The same child is in her care, but no longer her late husband's.
        (
            [WIFE, HUSBAND, CHILD | {"age": 10}],
            {1: {"care_record": "unknown"}},
            ("survivors", 1430.0, "care_ended"),
            {2025: [2]},
            2026,
        ),
        # At 41 and without a disability nobody gets a widow's benefit, and
        # at 51 nobody without a disability benefit.
        *(
            (
                [WIFE | {"age": age}, HUSBAND],
                {
                    1: {
                        "survivor_started_year": 2025,
                        "survivor_outcome": "started",
                    }
                },
                ("survivors", 1430.0, "widowed"),
                {2025: [2]},
                2025,
            )
            for age in (40, 50)
        ),
    ],
)
def test_an_event_that_the_household_contradicts(
    people, event, wrong, deaths, year
):
    done = go(opening(*people), deaths=deaths, last=year)
    check_changes(
        done.tables[year - 1], done.tables[year], 0.0, done.changes[year]
    )
    before, after, changes = edited(done, 1, *wrong, year=year)
    for who, others in event.items():
        cells(after, who, **others)
    with pytest.raises(ValueError, match="reason that the tables"):
        check_changes(before, after, 0.0, changes)


def test_a_benefit_that_is_still_paid_has_not_ended():
    """She has a year of recovery, and her own 500 all the same.

    With them the widow's benefit pays 1,072.50 beside them, not 1,430.
    """
    first = opening(WIFE | {"disability": 500.0}, HUSBAND)
    done = go(first, deaths={2025: [2]}, last=2026)
    before, after, changes = edited(
        done, 1, "survivors", 1430.0, "own_ended", 2026
    )
    cells(after, 1, di_recovery_year=2026)
    with pytest.raises(ValueError, match="reason that the tables"):
        check_changes(before, after, 0.0, changes)


def test_a_benefit_that_is_still_paid_is_not_added_to_the_amount_kept():
    """The 1,700 that she had as a wife go on, beside 500 of her own."""
    wife = WIFE | {"dependents": 1700.0, "disability": 500.0}
    done = go(opening(wife, HUSBAND), deaths={2025: [2]}, last=2025)
    before, after, changes = edited(done, 1, "survivors", 1700.0, "kept")
    check_changes(before, after, 0.0, changes)
    before, after, changes = edited(done, 1, "survivors", 2200.0, "kept")
    cells(after, 1, di_recovery_year=2025)
    with pytest.raises(ValueError, match="reason that the tables"):
        check_changes(before, after, 0.0, changes)


def test_only_a_dependents_amount_is_kept_after_a_death():
    """She has 300 as a survivor and none as a wife, and 500 of her own.

    The year of his death ends her 500, too. They go to the 300 for that
    reason, and no wife's amount was there to be kept.
    """
    wife = WIFE | {"disability": 500.0, "survivors": 300.0}
    unpaid = {"age": 60, "code": 1, "spouse": 1, "female": False}
    rates = recovery_rates(women=[59])
    done = go(
        opening(wife, unpaid), deaths={2025: [2]}, di_rates=rates, last=2025
    )
    right_ = edited(done, 1, "survivors", 800.0, "own_ended")
    check_changes(*right_[:2], 0.0, right_[2])
    wrong = edited(done, 1, "survivors", 500.0, "kept")
    with pytest.raises(ValueError, match="reason that the tables"):
        check_changes(*wrong[:2], 0.0, wrong[2])


def test_a_benefit_that_is_still_paid_has_not_converted():
    """Her retirement benefit has the 900 in it, and they go on beside it."""
    first = opening({"age": 66, "disability": 1600.0})
    both = {"monthly_retirement": 700.0, "monthly_disability": 900.0}
    both |= {"worker_type": "two_worker_amounts"}
    none = {"full_benefit": np.nan, "claim_factor": np.nan}
    first = cells(first, 1, **both, **none)
    done = go(first, last=2025)
    after, changes = done.tables[2025].copy(), done.changes[2025]
    check_changes(first, after, 0.0, changes)
    assert after.at[0, "monthly_retirement"] == 1600
    cells(after, 1, monthly_disability=900.0, di_entitled=True)
    changes = changes[changes["kind"] == "retirement"]
    with pytest.raises(ValueError, match="reason that the tables"):
        check_changes(first, after, 0.0, changes)


def test_each_word_of_the_table_has_a_meaning():
    """A word that nothing explains stops the check instead of passing."""
    before, after, changes = right(0)
    names = set(columns.WHY[0]._fields) - {"kind", "reason"}
    for name in names:
        lines = tuple(x._replace(**{name: "other"}) for x in columns.WHY)
        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(columns, "WHY", lines)
            with pytest.raises(KeyError, match="other"):
                check_changes(before, after, 0.0, changes)


def busy_homes(seed: int, homes: int = 300):
    """People of whom most have several amounts, and most homes an event."""
    rng = np.random.default_rng(seed)
    rows, deaths = [], {2025: [], 2026: [], 2027: []}

    def money(chance, high=1800):
        return float(rng.integers(5, high)) * (rng.random() < chance)

    hers, his = [46, 51, 55, 58, 59, 59, 64], [55, 61, 64, 67, 70, 70]
    for home in range(1, homes + 1):
        n, at = len(rows) + 1, {"household_id": home}
        linked = rng.random() < 0.8
        for spouse, female in ((n + 1, True), (n, False)):
            age = int(rng.choice(hers if female else his))
            own = "disability" if age < 66 else "retirement"
            rows.append(
                at
                | {"age": age, "female": female, own: money(0.7)}
                | {"survivors": money(0.2), "dependents": money(0.4)}
                | {"disabled": bool(rng.random() < 0.5)}
                | ({"code": 1, "spouse": spouse} if linked else {"code": 4})
            )
        for _ in range(3):
            rows.append(
                at
                | {"age": int(rng.integers(5, 20))}
                | {"dependents": money(0.5), "survivors": money(0.3)}
                | {"disabled": bool(rng.random() < 0.3)}
            )
        for number in range(n, n + 5):
            if rng.random() < 0.3:
                deaths[int(rng.integers(2025, 2028))].append(number)
    return opening(*rows), deaths


def test_the_run_bears_out_its_own_reasons():
    """The run stops at a reason that doesn't fit. All reasons come up."""
    first, deaths = busy_homes(5)
    rates = recovery_rates(women=range(46, 63, 2), men=range(47, 64, 2))
    done = go(first, deaths=deaths, di_rates=rates)
    found = pd.concat(done.changes.values())
    pairs = set(zip(found["kind"], found["reason"], strict=True))
    assert pairs == {(line.kind, line.reason) for line in columns.WHY}
