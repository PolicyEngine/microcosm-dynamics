"""How a claiming month moves with the full retirement age.

The shares are SSA's committed table; every person is invented.
"""

from collections import Counter
from dataclasses import replace
from fractions import Fraction

import pytest

from populace_dynamics import claim_response as r
from populace_dynamics.claim_months import (
    EVEN_11,
    EVEN_12,
    EVEN_LATE_AGES,
    ClaimMonthError,
    ClaimMonths,
    at_own_fra,
    draw_month,
    draw_word,
    quiet_months,
)
from populace_dynamics.claim_table_tests import load_2026_table

NOW, REFORM = r.Law(804, 745), r.Law(816, 745)
RUNS = {"LOW": r.LOW, "PILE_ONLY": r.PILE_ONLY, "HIGH": r.HIGH}
WORDS = [0, 2**63, 2**64 - 1]


def months(sex="male", fra=804, first_age=745):
    weights = dict.fromkeys((62, 63, 64, 65, 67, 68, 69), EVEN_12)
    row = load_2026_table().row(sex, 2020)["raw"]
    quiet = quiet_months(
        row,
        weights | {66: EVEN_11},
        first_age=first_age,
        late_ages=EVEN_LATE_AGES,
        source=f"{sex}, 2020",
    )
    return at_own_fra(quiet, fra)


def move(
    month, *, now=NOW, reform=REFORM, run=r.HIGH, word=0, not_before=None
):
    """``not_before`` is the first month of ``now`` unless it's given."""
    if not_before is None:
        not_before = now.first_age
    return r.move_month(
        month,
        now=now,
        reform=reform,
        run=run,
        word=word,
        not_before=not_before,
    )


def mean_added(table, *, now=NOW, reform=REFORM, run=r.HIGH, not_before=None):
    if not_before is None:
        not_before = now.first_age
    return r.mean_months_added(
        table, now=now, reform=reform, run=run, not_before=not_before
    )


@pytest.mark.parametrize(
    ("run", "expected"),
    [
        ("LOW", [747, 780, 816, 764, 813]),
        ("PILE_ONLY", [747, 780, 816, 816, 813]),
        ("HIGH", [747, 792, 816, 816, 825]),
    ],
)
def test_five_people(run, expected):
    table = months()
    found, groups = [], []
    for person in (2, 3, 4, 5, 32):
        month = draw_month(table, draw_word(person, 1, "month"))
        word = draw_word(person, 1, "move")
        moved = move(month, run=RUNS[run], word=word)
        found.append(moved.month)
        groups.append(moved.group.name)
        assert moved.labels == ("COUPLES_CHOOSE_ALONE", "OUTSIDE_PAST")
    assert found == expected
    assert groups == ["AGE_62", "BEFORE", "AT_FRA", "AT_FRA", "AFTER"]


@pytest.mark.parametrize(
    ("sex", "run", "mean"),
    [
        ("male", "LOW", Fraction(3545, 10032)),
        ("male", "PILE_ONLY", Fraction(3545, 1254)),
        ("male", "HIGH", Fraction(2135, 418)),
        ("female", "LOW", Fraction(3125, 10092)),
        ("female", "PILE_ONLY", Fraction(6250, 2523)),
        ("female", "HIGH", Fraction(3964, 841)),
    ],
)
def test_mean_months_added(sex, run, mean):
    found = mean_added(months(sex), now=NOW, reform=REFORM, run=RUNS[run])
    assert found == mean


def test_two_thousand_people():
    table = months()
    groups, moved, one_word = Counter(), 0, 0
    added = {name: [] for name in RUNS}
    for person in range(1, 2001):
        first = draw_word(person, 1, "month")
        month, word = draw_month(table, first), draw_word(person, 1, "move")
        for name, run in RUNS.items():
            result = move(month, run=run, word=word)
            added[name].append(result.month - month)
        groups[result.group.name] += 1
        if result.group.name == "BEFORE":
            moved += result.month != month
            one_word += move(month, word=first).month != month
    assert groups == {
        "AGE_62": 545,
        "BEFORE": 663,
        "AT_FRA": 471,
        "AFTER": 45,
        "LATER": 276,
    }
    # One word for both uses would move 456, because it ties the month to
    # the answer.
    assert (moved, one_word) == (319, 456)
    for name, run in RUNS.items():
        mean = sum(added[name]) / 2000
        spread = sum((x - mean) ** 2 for x in added[name]) / 1999
        exact = mean_added(table, now=NOW, reform=REFORM, run=run)
        assert abs(mean - exact) < 4 * (spread / 2000) ** 0.5


@pytest.mark.parametrize("run", RUNS.values(), ids=RUNS)
@pytest.mark.parametrize("fra", [792, 798, 804])
def test_nobody_moves_under_an_unchanged_law(run, fra):
    law = r.Law(fra, 745)
    for month in range(745, 841):
        for word in WORDS:
            result = move(month, now=law, reform=law, run=run, word=word)
            assert result.month == month
            assert result.labels == (
                "COUPLES_CHOOSE_ALONE",
                "CLAIMS_HELD_FIXED",
            )
    shares = months(fra=fra)
    assert mean_added(shares, now=law, reform=law, run=run) == 0


def test_nobody_moves_in_the_run_of_that_name():
    assert r.NOBODY_MOVES == r.RunShares(0, 0, 0, False)
    for month in range(745, 841):
        for word in WORDS:
            assert move(month, run=r.NOBODY_MOVES, word=word).month == month
    mean = mean_added(months(), now=NOW, reform=REFORM, run=r.NOBODY_MOVES)
    assert mean == 0


@pytest.mark.parametrize("left_out", ["before", "at_fra", "after", None])
def test_a_run_names_every_share(left_out):
    with pytest.raises(TypeError):
        r.RunShares()
    with pytest.raises(TypeError):
        r.RunShares(at_fra=1)
    given = {"before": 0, "at_fra": 1, "after": 0, "spread_rest": False}
    del given[left_out or "spread_rest"]
    with pytest.raises(TypeError, match=left_out or "spread_rest"):
        r.RunShares(**given)


def test_groups_go_by_the_persons_own_full_retirement_age():
    names = {
        804: {
            755: "AGE_62",
            756: "BEFORE",
            800: "BEFORE",
            803: "BEFORE",
            804: "AT_FRA",
            805: "AFTER",
            815: "AFTER",
            816: "LATER",
        },
        792: {
            744: "AGE_62",
            755: "AGE_62",
            756: "BEFORE",
            791: "BEFORE",
            792: "AT_FRA",
            800: "AFTER",
            803: "AFTER",
            804: "LATER",
        },
    }
    for fra, expected in names.items():
        for month, name in expected.items():
            law = r.Law(fra, 744)
            result = move(month, now=law, reform=r.Law(816, 744))
            assert result.group is r.ClaimGroup[name]


def test_the_share_is_a_strict_limit():
    assert move(780, word=2**63 - 1).month == 792
    assert move(780, word=2**63).month == 780


def test_half_of_those_just_after_full_retirement_age_move():
    # Everybody claims at 805, and the full retirement age rises by 12.
    run = replace(r.NOBODY_MOVES, after=Fraction(1, 2))
    table = ClaimMonths({805: Fraction(1)}, 804, 745, "invented")
    assert mean_added(table, run=run) == 6
    assert move(805, run=run, word=0).month == 817
    assert move(805, run=run, word=2**63 - 1).month == 817
    assert move(805, run=run, word=2**63).month == 805


def test_nobody_goes_past_70():
    late = move(839, now=r.Law(830, 745), reform=r.Law(836, 745))
    assert late.month == 840


def test_the_rest_of_the_pile_spreads_over_the_months_before():
    # Words from three quarters up spread over the 59 months 745 to 803.
    at = 3 * 2**62
    assert move(804, run=r.LOW, word=at - 1).month == 816
    assert move(804, run=r.LOW, word=at).month == 745
    assert move(804, run=r.LOW, word=2**64 - 1).month == 803
    drawn = [
        move(804, run=r.LOW, word=at + (2 * n + 1) * 2**62 // 118).month
        for n in range(59)
    ]
    assert drawn == list(range(745, 804))
    assert move(803, run=r.LOW, word=2**64 - 1).month == 803


def test_an_earlier_full_retirement_age():
    law = r.Law(792, 745)
    pile = move(804, reform=law)
    assert pile.month == 792 and "OUTSIDE_PAST" in pile.labels
    early = move(757, reform=r.Law(780, 750))
    assert early.month == 750
    assert "RAISED_TO_FIRST_AGE" in early.labels


def test_label_for_reforms_outside_the_past():
    now = r.Law(792, 745)
    for fra, outside in ((790, True), (794, False), (804, False), (805, True)):
        labels = move(792, now=now, reform=r.Law(fra, 745)).labels
        assert ("OUTSIDE_PAST" in labels) is outside


def test_a_later_first_age_raises_everybody_below_it():
    later = r.Law(804, 768)
    result = move(747, reform=later)
    assert (result.month, result.group.name) == (768, "AGE_62")
    assert result.labels == (
        "COUPLES_CHOOSE_ALONE",
        "CLAIMS_HELD_FIXED",
        "RAISED_TO_FIRST_AGE",
    )
    assert "RAISED_TO_FIRST_AGE" not in move(768, reform=later).labels
    table = months()
    expected = sum(
        share * max(768 - month, 0) for month, share in table.shares.items()
    )
    mean = mean_added(table, now=NOW, reform=later, run=r.HIGH)
    assert mean == expected


@pytest.mark.parametrize("run", RUNS.values(), ids=RUNS)
@pytest.mark.parametrize(
    "reform", [r.Law(816, 768), r.Law(792, 745), r.Law(838, 745)]
)
def test_mean_agrees_with_an_even_grid_of_words(run, reform):
    # 59 * 4 words hit every spread month and both sides of each share.
    table, cells = months(), 236
    total = Fraction(0)
    for month, share in table.shares.items():
        for cell in range(cells):
            word = (2 * cell + 1) * 2**64 // (2 * cells)
            result = move(month, reform=reform, run=run, word=word)
            total += share * Fraction(result.month - month, cells)
    mean = mean_added(table, now=NOW, reform=reform, run=run)
    assert mean == total


def test_births_on_the_2nd_spread_from_744():
    now, reform = r.Law(804, 744), r.Law(816, 744)
    given = {"now": now, "reform": reform, "run": r.LOW}
    at = 3 * 2**62
    drawn = [
        move(804, word=at + (2 * n + 1) * 2**62 // 120, **given).month
        for n in range(60)
    ]
    assert drawn == list(range(744, 804))
    # Only the pile moves: 12 months for three quarters, and for the rest
    # 30.5 back on average.
    table = months(first_age=744)
    mean = table.shares[804] * (9 - Fraction(61, 8))
    assert mean_added(table, **given) == mean


def test_nobody_claims_in_the_past():
    # The full retirement age falls from 804 to 792.
    earlier = {"reform": r.Law(792, 745), "run": r.PILE_ONLY}
    entered = move(804, not_before=804, **earlier)
    assert entered.month == 804
    assert entered.labels == (
        "COUPLES_CHOOSE_ALONE",
        "OUTSIDE_PAST",
        "RAISED_TO_ENTRY",
    )
    for not_before in (745, 791, 792):
        free = move(804, not_before=not_before, **earlier)
        assert free.month == 792
        assert "RAISED_TO_ENTRY" not in free.labels
    between = move(804, not_before=793, **earlier)
    assert between.month == 793 and "RAISED_TO_ENTRY" in between.labels


def test_the_spread_rest_of_the_pile_stays_ahead():
    low = {"run": r.LOW, "word": 3 * 2**62}
    assert move(804, **low).month == 745
    entered = move(804, not_before=780, **low)
    assert entered.month == 780 and "RAISED_TO_ENTRY" in entered.labels


def test_the_label_names_the_limit_that_sets_the_month():
    reform = r.Law(780, 760)
    # 770 falls by 24 to 746, before the reform's first month.
    for not_before, month, label in (
        (745, 760, "RAISED_TO_FIRST_AGE"),
        (760, 760, "RAISED_TO_FIRST_AGE"),
        (765, 765, "RAISED_TO_ENTRY"),
    ):
        moved = move(770, reform=reform, not_before=not_before)
        assert moved.month == month
        assert moved.labels == ("COUPLES_CHOOSE_ALONE", "OUTSIDE_PAST", label)


def test_whoever_has_claimed_already_is_not_moved():
    _raises("BAD_MONTH", move, 803, not_before=804)
    # Also under an unchanged law, where nobody moves.
    _raises("BAD_MONTH", move, 803, reform=NOW, not_before=804)
    assert move(804, not_before=804).month == 816


@pytest.mark.parametrize("not_before", [744, 841, 804.0, "804", True])
def test_bad_entry_months(not_before):
    _raises("BAD_MONTH", move, 840, not_before=not_before)
    _raises("BAD_MONTH", mean_added, months(), not_before=not_before)


def test_the_entry_month_has_no_default():
    given = {"now": NOW, "reform": REFORM, "run": r.HIGH}
    with pytest.raises(TypeError, match="not_before"):
        r.move_month(804, word=0, **given)
    with pytest.raises(TypeError, match="not_before"):
        r.mean_months_added(months(), **given)


def test_the_mean_takes_the_months_ahead_as_one():
    # Half at 750, a quarter each at 804 and 840. From 760 on, the last two
    # are half each, and the pile's half falls by 12, or by 4 from 800 on.
    quarter = Fraction(1, 4)
    table = ClaimMonths(
        {750: 2 * quarter, 804: quarter, 840: quarter}, 804, 745, "invented"
    )
    given = {"reform": r.Law(792, 745), "run": r.PILE_ONLY}
    assert mean_added(table, **given) == -3
    assert mean_added(table, not_before=760, **given) == -6
    assert mean_added(table, not_before=800, **given) == -2
    assert mean_added(table, not_before=804, **given) == 0
    short = ClaimMonths({750: Fraction(1)}, 804, 745, "invented")
    _raises("NO_MONTH_LEFT", mean_added, short, not_before=751, **given)


@pytest.mark.parametrize(
    ("run", "reform", "not_before"),
    [
        (r.PILE_ONLY, r.Law(792, 745), 804),
        (r.LOW, r.Law(816, 745), 780),
        (r.HIGH, r.Law(780, 768), 790),
        (r.LOW, r.Law(816, 768), 760),
    ],
)
def test_the_mean_from_an_entry_month_is_the_mean_over_all_words(
    run, reform, not_before
):
    # 59 * 4 words hit every spread month and both sides of each share.
    table, cells = months(), 236
    total, left = Fraction(0), Fraction(0)
    for month, share in table.shares.items():
        if month < not_before:
            continue
        left += share
        for cell in range(cells):
            word = (2 * cell + 1) * 2**64 // (2 * cells)
            moved = move(
                month,
                reform=reform,
                run=run,
                word=word,
                not_before=not_before,
            )
            assert moved.month >= not_before
            total += share * Fraction(moved.month - month, cells)
    found = mean_added(table, reform=reform, run=run, not_before=not_before)
    assert found == total / left


def _raises(code, call, *args, **kwargs):
    with pytest.raises(ClaimMonthError) as caught:
        call(*args, **kwargs)
    assert caught.value.code == code


@pytest.mark.parametrize(
    ("code", "law"),
    [
        ("FRA_AT_70", (840, 745)),
        ("FRA_AT_70", (852, 745)),
        ("FRA_TOO_EARLY", (756, 745)),
        ("FRA_TOO_EARLY", (0, 745)),
        ("BAD_FIRST_AGE", (804, 745.0)),
        ("BAD_FIRST_AGE", (804, 841)),
        ("BAD_FIRST_AGE", (804, 743)),
    ],
)
def test_bad_laws(code, law):
    _raises(code, r.Law, *law)


def test_other_law_refusals():
    _raises("BAD_MONTH", r.Law, 804.0, 745)
    _raises("BAD_FIRST_AGE", move, 780, now=r.Law(804, 746))
    # Nothing here says who would use an earlier first month.
    _raises("BAD_FIRST_AGE", move, 780, reform=r.Law(816, 744))


@pytest.mark.parametrize("month", [744, 841, 780.0, None])
def test_bad_months(month):
    _raises("BAD_MONTH", move, month)


@pytest.mark.parametrize("word", [-1, 2**64, 0.5])
def test_bad_words(word):
    _raises("BAD_WORD", move, 780, word=word)
    _raises("BAD_WORD", move, 747, word=word)


@pytest.mark.parametrize(
    "shares",
    [
        {"before": Fraction(-1, 2)},
        {"at_fra": Fraction(3, 2)},
        {"after": 0.5},
        {"before": True},
        {"spread_rest": 1},
    ],
)
def test_bad_runs(shares):
    _raises("BAD_RUN", replace, r.NOBODY_MOVES, **shares)


def test_a_run_must_be_one():
    _raises("BAD_RUN", move, 780, run="LOW")


def test_mean_needs_the_months_of_the_same_law():
    given = {"reform": REFORM, "run": r.HIGH}
    _raises(
        "NOT_PRESENT_LAW",
        mean_added,
        months(fra=792),
        now=NOW,
        **given,
    )
    _raises(
        "BAD_FIRST_AGE",
        mean_added,
        months(),
        now=r.Law(804, 744),
        **given,
    )
