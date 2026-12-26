"""Cases worked out apart from the modules. Every person is invented."""

import itertools
import random
import re
from datetime import date, timedelta
from fractions import Fraction as F

import numpy as np
import pytest

from populace_dynamics import claim_months as cm
from populace_dynamics import claim_response as cr
from populace_dynamics import claim_table_tests as ct
from populace_dynamics import monthly_claiming as mc

EVEN = dict.fromkeys((62, 63, 64, 65, 67, 68, 69), cm.EVEN_12) | {
    66: cm.EVEN_11
}


def allowed(call):
    try:
        call()
    except cm.ClaimMonthError:
        return False
    return True


def test_both_take_757_to_839():
    for fra in range(730, 860):
        inside = 757 <= fra <= 839
        assert allowed(lambda f=fra: cr.Law(f, 745)) is inside
        shares = {800: F(1)}
        assert (
            allowed(lambda f=fra, s=shares: cm.ClaimMonths(s, f, 745, "x"))
            is inside
        )


def test_rows_of_two_calls_share_nothing():
    def parts(value, found):
        if isinstance(value, dict | list):
            found.add(id(value))
            for one in value.values() if isinstance(value, dict) else value:
                parts(one, found)
        return found

    first, second = ct.load_2026_table(), ct.load_2026_table()
    assert first == second
    for name in vars(first):
        a, b = parts(vars(first)[name], set()), parts(vars(second)[name], set())
        assert not a & b, name
    before = ct.table_tests(second)
    for sex in first._data:
        for row in first._data[sex].values():
            row["raw"].clear()
            row["number_thousands"] = 0
    assert ct.table_tests(ct.load_2026_table()) == before


def own_move(month, now, new, first_now, first_new, start, run, word):
    p = F(word, 2**64)
    if month < 756 or month >= now + 12:
        share = F(0)
    elif month < now:
        share = F(run[0])
    else:
        share = F(run[1] if month == now else run[2])
    if now == new:
        share = F(0)
    out = month
    if p < share:
        out = min(840, month + new - now)
    elif month == now and run[3] and now != new:
        out = first_now + int((p - share) / (1 - share) * (now - first_now))
    return max(out, first_new, start)


def test_moves_with_shares_of_every_kind():
    rng = random.Random(5)
    parts = [0, 1, F(1, 2), F(1, 3), F(3, 4), F(1, 7)]
    for _ in range(4000):
        first = rng.choice([744, 745])
        now, new = rng.randint(757, 839), rng.randint(757, 839)
        new = rng.choice([new, now, min(now + 12, 839)])
        later = rng.choice([first, first + 24])
        start = rng.randint(first, 840)
        month = rng.choice([rng.randint(start, 840), max(start, now)])
        run = [rng.choice(parts) for _ in range(3)] + [rng.random() < 0.5]
        word = rng.choice([0, 2**63, 2**63 - 1, rng.randrange(2**64)])
        found = cr.move_month(
            month,
            now=cr.Law(now, first),
            reform=cr.Law(new, later),
            run=cr.RunShares(*run),
            word=word,
            not_before=start,
        )
        assert found.month == own_move(
            month, now, new, first, later, start, run, word
        )


@pytest.mark.parametrize("after", [F(1, 2), F(1, 3), F(3, 4), 0, 1])
def test_the_mean_of_a_part_after(after):
    table = cm.ClaimMonths({805: F(1)}, 804, 745, "x")
    mean = cr.mean_months_added(
        table,
        now=cr.Law(804, 745),
        reform=cr.Law(816, 745),
        run=cr.RunShares(0, 0, after, False),
        not_before=745,
    )
    assert mean == 12 * after


def test_only_plain_ints_name_months_and_years():
    good = {745: F(0), 746: F(1)}
    assert mc.ClaimChances(745, good, "a", "b")
    for key in (np.int64(746), 746.0, "746", True, None, F(746)):
        with pytest.raises(mc.ClaimingInputError):
            mc.ClaimChances(745, {745: F(0), key: F(1)}, "a", "b")


def test_every_order_of_a_schedule():
    table = {800: F(1, 5), 801: F(0), 802: F(2, 3), 803: F(1)}
    right = mc.ClaimChances(745, table, "a", "b", entry_age=800)
    for order in itertools.permutations(table):
        turned = {month: table[month] for month in order}
        found = mc.ClaimChances(745, turned, "a", "b", entry_age=800)
        assert found == right and list(found.chances) == list(table)
        for left_out in (801, 802, 803):
            less = {k: v for k, v in turned.items() if k != left_out}
            with pytest.raises(mc.ClaimingInputError):
                mc.ClaimChances(745, less, "a", "b", entry_age=800)


ROW = (dict.fromkeys(range(62, 71), 3), dict.fromkeys(range(62, 70), mc.EVEN_MONTHS))


def test_only_the_same_day_shares_a_calendar_schedule():
    month, start = date(2027, 5, 1), date(2024, 1, 1)
    base = date(1960, 1, 1)
    days = [base + timedelta(days=n) for n in (0, 1, 2, 30, 31, 32, 365, 366)]
    rows = dict.fromkeys(range(2010, 2030), ROW)
    alone = {
        first: mc.claim_chances(
            *ROW, first_age=first, shares_source="a", weights_source="b"
        )
        for first in (744, 745)
    }
    same = 0
    for a, b in itertools.product(days, days):
        table = mc.chances_from_rows(
            rows,
            birth_date=a,
            run_start=start,
            last_row=2029,
            shares_source="a",
            weights_source="b",
        )
        row = mc.PersonMonth(9, b, F(2), True, False, False, None, table)
        if a == b:
            same += 1
            mc.claim_month([row], month=month, seed=1)
        else:
            with pytest.raises(mc.ClaimingInputError, match="person 9") as e:
                mc.claim_month([row], month=month, seed=1)
            assert not re.search(r"19\d\d", str(e.value))
        first = 744 if b.day == 2 else 745
        for age, one in alone.items():
            row = mc.PersonMonth(9, b, F(2), True, False, False, None, one)
            if age == first:
                mc.claim_month([row], month=month, seed=1)
            else:
                with pytest.raises(mc.ClaimingInputError):
                    mc.claim_month([row], month=month, seed=1)
    assert same == len(days)


def test_the_two_drafts_together():
    """Every quiet row, first month, retirement age and month of entry."""
    table, done = ct.load_2026_table(), 0
    for sex, year, first, fra in itertools.product(
        ("male", "female"),
        range(2009, 2021),
        (744, 745),
        range(792, 805, 2),
    ):
        quiet = cm.quiet_months(
            table.row(sex, year)["raw"],
            EVEN,
            first_age=first,
            late_ages=cm.EVEN_LATE_AGES,
            source="x",
        )
        own = cm.at_own_fra(quiet, fra)
        row = cm.for_claim_chances(own)
        for entry in (first, 792, 804, 840):
            found = mc.claim_chances(
                *row,
                first_age=first,
                entry_age=entry,
                shares_source="a",
                weights_source="b",
            )
            ahead = {k: v for k, v in own.shares.items() if k >= entry}
            left, waiting = sum(ahead.values()), F(1)
            for month in range(entry, 841):
                chance = found.chances.get(month, F(0))
                assert waiting * chance == ahead[month] / left
                waiting -= waiting * chance
            assert waiting == 0
            done += 1
    assert done == 1344


def test_the_rows_of_728_by_calendar_year():
    """One cohort whose years of age begin in 2009 to 2017."""
    table, born = ct.load_2026_table(), date(1947, 3, 20)
    own, rows = {}, {}
    for year in range(2009, 2021):
        own[year] = cm.at_own_fra(
            cm.quiet_months(
                table.row("male", year)["raw"],
                EVEN,
                first_age=745,
                late_ages=cm.EVEN_LATE_AGES,
                source="x",
            ),
            792,
        )
        rows[year] = cm.for_claim_chances(own[year])
    found = mc.chances_from_rows(
        rows,
        birth_date=born,
        run_start=date(2009, 4, 1),
        last_row=2020,
        shares_source="a",
        weights_source="b",
    )
    for month, chance in found.chances.items():
        shares = own[1947 + month // 12].shares
        assert chance == shares[month] / sum(
            v for k, v in shares.items() if k >= month
        )
