"""A claiming month under present law, from the committed SSA table."""

import hashlib
from dataclasses import FrozenInstanceError, replace
from datetime import date, datetime
from fractions import Fraction

import pytest

from populace_dynamics import claim_months as m
from populace_dynamics.claim_response import Law
from populace_dynamics.claim_table_tests import load_2026_table

QUIET = [
    (sex, year) for sex in ("male", "female") for year in range(2009, 2021)
]
EVEN = dict.fromkeys((62, 63, 64, 65, 67, 68, 69), m.EVEN_12) | {66: m.EVEN_11}
PLAIN = {"first_age": 745, "late_ages": m.EVEN_LATE_AGES}


@pytest.fixture(scope="module")
def table():
    return load_2026_table()


def quiet(
    table,
    sex="male",
    year=2020,
    *,
    first_age=745,
    weights=EVEN,
    late_ages=m.EVEN_LATE_AGES,
):
    return m.quiet_months(
        table.row(sex, year)["raw"],
        weights,
        first_age=first_age,
        late_ages=late_ages,
        source=f"6.B5.1, {sex}, {year}",
    )


def test_births_on_1_january_count_with_the_year_before():
    assert m.fra_birth_year(date(1960, 1, 1)) == 1959
    assert m.fra_birth_year(date(1960, 1, 2)) == 1960
    assert m.fra_birth_year(date(1959, 12, 31)) == 1959
    assert m.fra_birth_year(date(1960, 6, 1)) == 1960
    assert m.fra_birth_year(date(1960, 1, 31)) == 1960
    for wrong in ("1960-01-01", datetime(1960, 1, 1)):
        with pytest.raises(TypeError):
            m.fra_birth_year(wrong)


def test_men_in_2020(table):
    months = quiet(table)
    assert months.shares[745] == Fraction(235, 5016)
    assert months.shares[746] == Fraction(235, 10032)
    assert months.shares[792] == Fraction(195, 836)
    assert months.shares[793] == Fraction(25, 4598)
    assert months.shares[804] == Fraction(35, 15048)
    assert months.shares[840] == Fraction(61, 836)
    assert (months.fra, months.first_age) == (792, 745)
    assert months.labels == ("EVERYONE_CLAIMS_BY_70",)
    assert list(months.shares) == list(range(745, 841))
    assert sum(months.shares.values()) == 1


def test_the_pile_moves_to_the_own_full_retirement_age(table):
    at_67 = m.at_own_fra(quiet(table), 804)
    assert at_67.shares[792] == 0
    assert at_67.shares[804] == Fraction(3545, 15048)
    assert at_67.fra == 804
    assert at_67.labels == ("EVERYONE_CLAIMS_BY_70", "PILE_AT_67_ASSUMED")
    before = m.at_own_fra(quiet(table), 798)
    assert before.shares[798] == Fraction(2195, 9196)
    assert before.labels == ("EVERYONE_CLAIMS_BY_70",)
    # The rest of age 66 stays where it is.
    assert before.shares[793] == at_67.shares[793] == Fraction(25, 4598)
    same = m.at_own_fra(quiet(table), 792)
    assert same.shares == quiet(table).shares


def test_shares_in_the_form_of_monthly_chances(table):
    shares, weights = m.for_claim_chances(m.at_own_fra(quiet(table), 804))
    assert list(shares) == list(range(62, 71))
    assert list(weights) == list(range(62, 70))
    assert shares[67] == Fraction(655, 2508)
    assert weights[67] == (Fraction(709, 786),) + (Fraction(7, 786),) * 11
    assert weights[62][:2] == (0, Fraction(1, 6))
    assert shares[70] == Fraction(61, 836)
    assert sum(shares.values()) == 1
    assert all(len(w) == 12 and sum(w) == 1 for w in weights.values())


def test_an_age_without_a_share_still_has_weights(table):
    raw = table.row("male", 2020)["raw"] | {"age63": 0}
    months = m.quiet_months(raw, EVEN, source="invented", **PLAIN)
    shares, weights = m.for_claim_chances(months)
    assert shares[63] == 0 and sum(weights[63]) == 1


@pytest.mark.parametrize("first_age", [744, 745])
def test_all_quiet_rows_come_back(table, first_age):
    assert len(QUIET) == 24
    columns = {
        "age62": range(744, 756),
        "age63": range(756, 768),
        "age64": range(768, 780),
        "age65_before_fra": range(780, 792),
        "age66_at_fra": range(792, 793),
        "age66_after_fra": range(793, 804),
        "age67_69": range(804, 840),
        "age70plus": range(840, 841),
    }
    for sex, year in QUIET:
        raw = table.row(sex, year)["raw"]
        months = quiet(table, sex, year, first_age=first_age)
        kept = {name: Fraction(str(raw[name])) for name in columns}
        for name, ages in columns.items():
            back = sum(months.shares.get(month, 0) for month in ages)
            assert back == kept[name] / sum(kept.values())


def test_first_month_takes_over_month_744(table):
    full, short = quiet(table, first_age=744), quiet(table)
    assert full.shares[744] == full.shares[745] == Fraction(235, 10032)
    assert 744 not in short.shares


def test_the_caller_splits_67_to_69(table):
    half, quarter = Fraction(1, 2), Fraction(1, 4)
    months = quiet(table, late_ages={67: half, 68: quarter, 69: quarter})
    # 7.0 of 83.6 percent, over the three ages and then over the months.
    assert months.shares[804] == Fraction(35, 10032)
    assert months.shares[815] == Fraction(35, 10032)
    assert months.shares[816] == months.shares[839] == Fraction(35, 20064)
    even = quiet(table)
    assert all(
        months.shares[month] == even.shares[month]
        for month in even.shares
        if not 804 <= month < 840
    )
    parts = {67: Fraction(1, 6), 68: Fraction(1, 3), 69: half}
    shares, _ = m.for_claim_chances(quiet(table, late_ages=parts))
    assert {age: shares[age] for age in parts} == {
        age: part * Fraction(35, 418) for age, part in parts.items()
    }
    none = {67: Fraction(0), 68: Fraction(0), 69: Fraction(1)}
    shares, _ = m.for_claim_chances(quiet(table, late_ages=none))
    assert (shares[67], shares[69]) == (0, Fraction(35, 418))


def test_the_split_of_67_to_69_has_no_default(table):
    with pytest.raises(TypeError, match="late_ages"):
        m.quiet_months(
            table.row("male", 2020)["raw"],
            EVEN,
            first_age=745,
            source="6.B5.1, male, 2020",
        )
    third = Fraction(1, 3)
    assert m.EVEN_LATE_AGES == {67: third, 68: third, 69: third}
    with pytest.raises(TypeError):
        m.EVEN_LATE_AGES[67] = Fraction(1)


@pytest.mark.parametrize(
    "late_ages",
    [
        {67: Fraction(1, 2), 68: Fraction(1, 2)},
        {66: Fraction(0)} | dict.fromkeys((67, 68, 69), Fraction(1, 3)),
        dict.fromkeys((67, 68, 69), Fraction(1, 4)),
        dict.fromkeys((67, 68, 69), 1 / 3),
        {67: Fraction(2), 68: Fraction(-1), 69: Fraction(0)},
        {67: 1, 68: 0, 69: 0},
        dict.fromkeys((67.0, 68, 69), Fraction(1, 3)),
        (Fraction(1, 3),) * 3,
        None,
    ],
)
def test_bad_splits_of_67_to_69(table, late_ages):
    _raises("BAD_WEIGHTS", quiet, table, late_ages=late_ages)


def test_uneven_weights_are_used_in_their_order(table):
    weights = {
        age: tuple(Fraction(n, 78) for n in range(12, 0, -1)) for age in EVEN
    } | {66: tuple(Fraction(n, 66) for n in range(11, 0, -1))}
    shares = quiet(table, first_age=744, weights=weights).shares
    # Of 83.6 percent: 23.5 at 62, 5.0 after the pile, 7/3 at 67.
    assert shares[744] == Fraction(235, 836) * Fraction(12, 78)
    assert shares[755] == Fraction(235, 836) * Fraction(1, 78)
    assert shares[793] == Fraction(50, 836) * Fraction(11, 66)
    assert shares[803] == Fraction(50, 836) * Fraction(1, 66)
    assert shares[804] == Fraction(70, 3 * 836) * Fraction(12, 78)


def test_draw_word_is_the_hash():
    assert m.draw_word(1, 1, "month") == 17714009037578705057
    assert m.draw_word(1, 1, "move") == 2523640005802135376
    text = b"populace_dynamics.claim_response.v1|5|32|move"
    first = hashlib.sha256(text).digest()[:8]
    assert m.draw_word(32, 5, "move") == int.from_bytes(first, "big")


def test_draw_month_takes_the_first_total_above_the_word(table):
    months = quiet(table)
    assert m.draw_month(months, 0) == 745
    assert m.draw_month(months, 2**64 - 1) == 840
    half = m.ClaimMonths(
        shares={745: Fraction(1, 2), 746: Fraction(0), 747: Fraction(1, 2)},
        fra=792,
        first_age=745,
        source="invented",
    )
    assert m.draw_month(half, 2**63 - 1) == 745
    assert m.draw_month(half, 2**63) == 747


def test_the_order_of_the_mapping_does_not_matter():
    half = Fraction(1, 2)
    turned = m.ClaimMonths({747: half, 745: half}, 792, 745, "invented")
    assert list(turned.shares) == [745, 747]
    assert m.draw_month(turned, 0) == 745
    assert m.draw_month(turned, 2**63) == 747


def test_a_month_that_is_not_named_has_no_share():
    pile = m.ClaimMonths({792: Fraction(1)}, 792, 745, "invented")
    moved = m.at_own_fra(pile, 804)
    assert moved.shares[804] == 1 and sum(moved.shares.values()) == 1
    assert m.draw_month(moved, 0) == m.draw_month(moved, 2**64 - 1) == 804
    assert m.at_own_fra(pile, 792).shares == {792: 1}
    # Without a pile there's nothing to move.
    early = m.ClaimMonths({750: Fraction(1)}, 792, 745, "invented")
    moved = m.at_own_fra(early, 804)
    assert moved.fra == 804
    assert {n: x for n, x in moved.shares.items() if x} == {750: 1}


def test_months_that_are_past_count_nothing(table):
    months = m.at_own_fra(quiet(table), 804)
    # Months 792 to 803 hold 5.0 and 804 to 840 hold 32.6 of the 37.6 that
    # are left; 804 holds 3545/6768 of it, right after 25/188.
    before, pile = Fraction(25, 188), Fraction(3545, 6768)
    first = -(-before.numerator * 2**64 // before.denominator)
    end = before + pile
    last = -(-end.numerator * 2**64 // end.denominator)
    for word, month in (
        (0, 793),
        (first - 1, 803),
        (first, 804),
        (last - 1, 804),
        (last, 805),
        (2**64 - 1, 840),
    ):
        assert m.draw_month(months, word, not_before=792) == month


def test_a_limit_at_or_before_the_first_month_changes_nothing(table):
    months = m.at_own_fra(quiet(table), 804)
    for person in range(1, 301):
        word = m.draw_word(person, 1, "month")
        free = m.draw_month(months, word)
        assert m.draw_month(months, word, not_before=None) == free
        assert m.draw_month(months, word, not_before=745) == free
        assert m.draw_month(months, word, not_before=0) == free
        for limit in (746, 780, 804, 805, 840):
            assert m.draw_month(months, word, not_before=limit) >= limit


def test_no_month_is_left(table):
    months = quiet(table)
    assert m.draw_month(months, 0, not_before=840) == 840
    _raises("NO_MONTH_LEFT", m.draw_month, months, 0, not_before=841)
    early = m.ClaimMonths({750: Fraction(1)}, 792, 745, "invented")
    assert m.draw_month(early, 2**64 - 1, not_before=750) == 750
    _raises("NO_MONTH_LEFT", m.draw_month, early, 0, not_before=751)


@pytest.mark.parametrize("limit", [792.0, "792", True])
def test_a_limit_must_be_a_month(table, limit):
    _raises("BAD_MONTH", m.draw_month, quiet(table), 0, not_before=limit)


def test_a_claim_at_the_own_full_retirement_age(table):
    at_66, at_67 = quiet(table), m.at_own_fra(quiet(table), 804)
    assert m.at_fra(792, at_66) and not m.at_fra(792, at_67)
    assert m.at_fra(804, at_67) and not m.at_fra(804, at_66)
    assert [n for n in range(745, 841) if m.at_fra(n, at_67)] == [804]
    for month in (744, 841, 804.0, None):
        _raises("BAD_MONTH", m.at_fra, month, at_67)


def test_two_thousand_people_follow_the_shares(table):
    months = m.at_own_fra(quiet(table), 804)
    drawn = [
        m.draw_month(months, m.draw_word(n, 1, "month"))
        for n in range(1, 2001)
    ]
    assert [drawn[n - 1] for n in (2, 3, 4, 5, 32)] == [
        747,
        780,
        804,
        804,
        813,
    ]
    limits = [(0, 755), (756, 803), (804, 804), (805, 815), (816, 840)]
    counts = [sum(a <= month <= b for month in drawn) for a, b in limits]
    assert counts == [545, 663, 471, 45, 276]


@pytest.mark.parametrize(
    ("code", "fra"),
    [
        ("FRA_AT_70", 840),
        ("FRA_AT_70", 841),
        ("FRA_TOO_EARLY", 756),
        ("FRA_TOO_EARLY", 744),
        ("BAD_MONTH", "792"),
        ("BAD_MONTH", 792.0),
        ("BAD_MONTH", True),
        ("BAD_MONTH", None),
    ],
)
def test_shares_and_laws_refuse_the_same_full_retirement_ages(code, fra):
    whole = {840: Fraction(1)}
    _raises(code, m.ClaimMonths, whole, fra, 745, "invented")
    _raises(code, Law, fra, 745)
    # A copy with another FRA goes through the same check.
    good = m.ClaimMonths(whole, 792, 745, "invented")
    _raises(code, replace, good, fra=fra)


@pytest.mark.parametrize("fra", [757, 839])
def test_the_last_full_retirement_ages_that_are_allowed(fra):
    months = m.ClaimMonths({fra: Fraction(1)}, fra, 745, "invented")
    assert m.at_fra(fra, months)
    assert Law(fra, 745).fra == fra


@pytest.mark.parametrize("source", ["", " ", None])
def test_shares_name_their_source(table, source):
    _raises("NO_SOURCE", m.ClaimMonths, {792: Fraction(1)}, 792, 745, source)
    raw = table.row("male", 2020)["raw"]
    _raises("NO_SOURCE", m.quiet_months, raw, EVEN, source=source, **PLAIN)


def _raises(code, call, *args, **kwargs):
    with pytest.raises(m.ClaimMonthError) as caught:
        call(*args, **kwargs)
    assert caught.value.code == code
    assert isinstance(caught.value, ValueError)


@pytest.mark.parametrize("sex", ["male", "female"])
@pytest.mark.parametrize("year", [1998, 2002, 2003, 2008, 2021, 2025])
def test_rows_that_are_not_quiet(table, sex, year):
    _raises("ROW_NOT_QUIET", quiet, table, sex, year)


@pytest.mark.parametrize(
    "change",
    [
        {"age65_at_fra": 1.0},
        {"age65_after_fra": 1.0},
        {"age66_before_fra": 1.0},
        {"age66_at_fra": None},
    ],
)
def test_each_column_can_make_a_row_unquiet(table, change):
    raw = table.row("male", 2020)["raw"] | change
    _raises("ROW_NOT_QUIET", m.quiet_months, raw, EVEN, source="x", **PLAIN)


@pytest.mark.parametrize(
    "change",
    [
        {"age62": None},
        {"age62": -1.0},
        {"age62": float("nan")},
        {"age62": float("inf")},
        {"age62": "23.5"},
        {"age62": True},
        {"age66_at_fra": -19.5},
    ],
)
def test_bad_shares(table, change):
    raw = table.row("male", 2020)["raw"] | change
    _raises("BAD_SHARE", m.quiet_months, raw, EVEN, source="x", **PLAIN)


def test_bad_rows(table):
    raw = table.row("male", 2020)["raw"]
    short = {key: raw[key] for key in raw if key != "age70plus"}
    nothing = {
        key: None if value is None else 0.0 for key, value in raw.items()
    }
    for row in (short, nothing):
        _raises("BAD_SHARE", m.quiet_months, row, EVEN, source="x", **PLAIN)
    with pytest.raises(ValueError, match="source"):
        m.quiet_months(raw, EVEN, source=" ", **PLAIN)


@pytest.mark.parametrize(
    "weights",
    [
        {age: EVEN[age] for age in range(62, 69)},
        EVEN | {70: m.EVEN_12},
        EVEN | {66: m.EVEN_12},
        EVEN | {62: m.EVEN_11},
        EVEN | {62: (Fraction(1, 12),) * 11 + (Fraction(1, 6),)},
        EVEN | {62: (1 / 12,) * 12},
        EVEN | {62: (Fraction(2), Fraction(-1)) + (Fraction(0),) * 10},
        {float(age): weights for age, weights in EVEN.items()},
        None,
    ],
)
def test_bad_weights(table, weights):
    _raises("BAD_WEIGHTS", quiet, table, weights=weights)


@pytest.mark.parametrize("first_age", [743, 746, 745.0, None])
def test_bad_first_age(table, first_age):
    _raises("BAD_FIRST_AGE", quiet, table, first_age=first_age)


@pytest.mark.parametrize("fra", [780, 790, 793, 803, 806, 816, 804.0, None])
def test_only_present_law_moves_the_pile(table, fra):
    _raises("NOT_PRESENT_LAW", m.at_own_fra, quiet(table), fra)


def test_the_pile_moves_only_once(table):
    moved = m.at_own_fra(quiet(table), 804)
    _raises("NOT_PRESENT_LAW", m.at_own_fra, moved, 804)


@pytest.mark.parametrize("word", [-1, 2**64, 0.5, True])
def test_bad_words(table, word):
    _raises("BAD_WORD", m.draw_month, quiet(table), word)


@pytest.mark.parametrize(
    "key", [(1, 1, "claim"), ("1", 1, "move"), (1, 1.0, "move")]
)
def test_bad_word_keys(key):
    _raises("BAD_WORD", m.draw_word, *key)


def test_months_are_checked_and_frozen(table):
    months = quiet(table)
    with pytest.raises(FrozenInstanceError):
        months.fra = 804
    with pytest.raises(TypeError):
        months.shares[745] = Fraction(1)
    good = {"fra": 792, "first_age": 745, "source": "x"}
    half = Fraction(1, 2)
    for shares in ({745: half}, {745: 1.0}, {745: -half, 746: 3 * half}):
        _raises("BAD_SHARE", m.ClaimMonths, shares=shares, **good)
    for shares in ({744: Fraction(1)}, {841: Fraction(1)}):
        _raises("BAD_MONTH", m.ClaimMonths, shares=shares, **good)
    whole = {"shares": {800: Fraction(1)}, "source": "x"}
    _raises("BAD_FIRST_AGE", m.ClaimMonths, fra=792, first_age=746, **whole)
    labelled = m.ClaimMonths(
        {792: Fraction(1), 804: Fraction(0)},
        792,
        745,
        "x",
        labels=("INVENTED",),
    )
    assert m.at_own_fra(labelled, 804).labels == (
        "INVENTED",
        "PILE_AT_67_ASSUMED",
    )
