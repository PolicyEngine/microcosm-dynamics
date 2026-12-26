"""A monthly chance of claiming. Every person here is invented."""

import random
from calendar import isleap
from collections import Counter
from dataclasses import FrozenInstanceError, replace
from datetime import date, datetime, timedelta
from fractions import Fraction

import pytest

from populace_dynamics import monthly_claiming as m
from populace_dynamics.baselines.claim_tables import claim_pmf_2026_supplement
from populace_dynamics.track_b import insured_status as i

JULY = date(2026, 7, 1)
BORN = date(1964, 6, 3)
SHARES = dict.fromkeys(range(62, 71), 0) | {62: 36, 67: 24, 70: 40}
EVEN = dict.fromkeys(range(62, 70), m.EVEN_MONTHS)
FIRST = dict.fromkeys(range(62, 70), m.FIRST_MONTH_ONLY)
State, Reason = m.ClaimState, m.ClaimRefusal


def chances(shares=SHARES, weights=EVEN, first_age=745, **entry):
    return m.claim_chances(
        shares,
        weights,
        first_age=first_age,
        shares_source="invented shares",
        weights_source="invented months",
        **entry,
    )


def status(*, last_quarters=4, unknown=(), month=JULY, test=None):
    """Four quarters a year from 1986 to 1994, then ``last_quarters``."""
    observed = i.EarningsProvenance.OBSERVED
    person = i.Person(
        BORN,
        prior_disability_periods_provenance=observed,
        current_disability_period_established=False,
        current_disability_period_provenance=observed,
        sspa211_applies=False,
        sspa211_provenance=observed,
    )
    counts = dict.fromkeys(range(1986, 1995), 4) | {1995: last_quarters}
    years = {}
    for year in range(1964, month.year + 1):
        count = counts.get(year, 0)
        if year in unknown:
            years[year] = i.CoverageYear(i.EarningsProvenance.UNKNOWN)
        elif year < 1978:
            years[year] = i.CoverageYear(observed, qc_quarters=(False,) * 4)
        else:
            years[year] = i.CoverageYear(observed, qc_count=count)
    return i.insured_status(
        person, years, month, test=test or i.InsuredTest.FULLY
    )


INSURED = status()
THREE = status(last_quarters=3)


def outcome(person_id, compute=lambda: INSURED, weight=Fraction(1)):
    return i.evaluate_insured_status(str(person_id), weight, compute)


CHANCES = chances()


def person(person_id, **values):
    row = {
        "birth_date": BORN,
        "weight": Fraction(1),
        "alive_through_month": True,
        "already_claimed": False,
        "disability_beneficiary": False,
        "chances": CHANCES,
    } | values
    if "insured" not in row:
        row["insured"] = outcome(person_id, weight=row["weight"])
    return m.PersonMonth(person_id=person_id, **row)


def one(row, *, month=JULY, seed=1):
    return m.claim_month([row], month=month, seed=seed).rows[0]


@pytest.mark.parametrize(
    ("day", "first", "age"),
    [(1, 6, 745), (2, 6, 744), (3, 7, 745)],
)
def test_first_month_is_the_first_full_month_at_62(day, first, age):
    born, month = date(1964, 6, day), date(2026, first, 1)
    assert m.first_claim_month(born) == month
    assert m.age_in_months(born, month) == age


def test_first_month_against_a_daily_calendar():
    # Written without arf.py: step from the day of attaining 62.
    born, checked = date(1935, 1, 1), 0
    while born.year < 1971:
        year = born.year + 62
        if (born.month, born.day) == (2, 29) and not isleap(year):
            day = date(year, 3, 1)
        else:
            day = date(year, born.month, born.day)
        day -= timedelta(days=1)
        while day.day != 1:
            day += timedelta(days=1)
        assert m.first_claim_month(born) == day, born
        assert m.age_in_months(born, day) == (744 if born.day == 2 else 745)
        born += timedelta(days=1)
        checked += 1
    assert checked == 13149


def test_chances_divide_by_the_people_still_waiting():
    table = chances(first_age=744).chances
    assert table[744] == Fraction(3, 100)
    assert table[745] == Fraction(3, 97)
    assert table[804] == Fraction(1, 32)
    assert table[840] == 1
    assert list(table) == list(range(744, 841))
    assert table[756] == 0


def test_the_first_month_takes_over_month_744():
    assert CHANCES.chances[745] == Fraction(3, 50)
    assert CHANCES.chances[746] == Fraction(3, 94)
    first = chances(weights=FIRST).chances
    assert first[745] == Fraction(9, 25)
    assert first[804] == Fraction(3, 8)


def test_the_table_ends_with_the_last_share():
    table = chances(SHARES | {70: 0}).chances
    assert max(table) == 815 and table[815] == 1


def test_result_says_what_it_rests_on():
    assert CHANCES.first_age == 745
    assert CHANCES.shares_source == "invented shares"
    assert CHANCES.weights_source == "invented months"
    assert CHANCES.labels == ("NO_RISK_DENOMINATOR", "EVERYONE_CLAIMS_BY_70")
    with pytest.raises(TypeError):
        CHANCES.chances[745] = Fraction(1)
    with pytest.raises(FrozenInstanceError):
        CHANCES.first_age = 744


def test_walking_through_the_chances_gives_the_shares_back():
    rng = random.Random(20261224)
    for _ in range(200):
        shares = {
            age: rng.choice([0, rng.randint(1, 50), rng.random()])
            for age in range(62, 71)
        }
        shares[rng.randint(62, 70)] = 1
        weights = {}
        for age in range(62, 70):
            parts = [rng.randint(0, 9) for _ in range(12)]
            parts[rng.randrange(12)] += 1
            weights[age] = [Fraction(p, sum(parts)) for p in parts]
        first_age = rng.choice([744, 745])
        table = chances(shares, weights, first_age).chances
        total = sum(map(Fraction, shares.values()))
        waiting, claimed = Fraction(1), {}
        for month in range(first_age, 841):
            chance = table.get(month, Fraction(0))
            claimed[month] = waiting * chance
            waiting -= claimed[month]
        assert waiting == 0
        expected = {840: Fraction(shares[70]) / total}
        for age in range(62, 70):
            for place in range(12):
                month = max(age * 12 + place, first_age)
                share = Fraction(shares[age]) / total * weights[age][place]
                expected[month] = expected.get(month, 0) + share
        assert claimed == expected


def test_a_published_row_fits():
    row = claim_pmf_2026_supplement()["male", 2020]
    assert chances(row).chances[840] == 1


def test_somebody_past_the_first_month_enters_at_their_age():
    late = chances(entry_age=804)
    assert (late.first_age, late.entry_age) == (745, 804)
    assert CHANCES.entry_age == 745
    # 36 of 100 lie in months that are past: 2 of the other 64 come now.
    assert list(late.chances) == list(range(804, 841))
    assert late.chances[804] == Fraction(1, 32)
    assert late.chances[805] == Fraction(1, 31)
    waiting = Fraction(1)
    for month in range(804, 816):
        waiting *= 1 - late.chances[month]
    assert waiting == Fraction(40, 64)
    # Born on 3 May 1959, somebody is 67 years and 1 month old in July 2026.
    born = date(1959, 5, 3)
    row = person(1, birth_date=born, chances=chances(entry_age=806))
    assert m.age_in_months(born, JULY) == 806
    assert one(row).chance == Fraction(1, 30)
    too_late = replace(row, chances=chances(entry_age=807))
    with pytest.raises(m.ClaimingInputError, match="enters"):
        one(too_late)


def test_nobody_past_the_last_share_has_a_chance():
    assert not chances(entry_age=841).chances
    assert not chances(SHARES | {70: 0}, entry_age=816).chances
    assert chances(entry_age=840).chances == {840: 1}
    born = date(1955, 6, 3)
    row = person(1, birth_date=born, chances=chances(entry_age=853))
    assert one(row).reason is Reason.NO_SHARE_LEFT


@pytest.mark.parametrize("entry_age", [744, 804.0, True])
def test_refused_entry_ages(entry_age):
    with pytest.raises(m.ClaimingInputError):
        chances(entry_age=entry_age)


ROW_2027 = dict.fromkeys(range(62, 71), 0) | {62: 5, 63: 5, 67: 30, 70: 60}
ROWS = {2026: (SHARES, EVEN), 2027: (ROW_2027, EVEN)}


def from_rows(rows=ROWS, **values):
    given = {
        "birth_date": BORN,
        "run_start": date(2026, 1, 1),
        "last_row": 2027,
        "shares_source": "invented shares",
        "weights_source": "invented months",
    } | values
    return m.chances_from_rows(rows, **given)


def test_each_year_of_age_reads_the_row_of_the_year_it_begins_in():
    # 62 begins in June 2026, 63 in June 2027 and 67 in June 2031.
    table = from_rows()
    assert (table.first_age, table.entry_age) == (745, 745)
    assert (table.last_row, CHANCES.last_row) == (2027, None)
    assert table.chances[745] == Fraction(3, 50)
    # January to May 2027 still belong to the year that began in 2026.
    assert table.chances[755] == CHANCES.chances[755] == Fraction(3, 67)
    assert table.chances[756] == Fraction(5, 12) / 95
    assert table.chances[804] == Fraction(30, 12) / 90
    assert table.chances[840] == 1
    assert list(table.chances) == list(range(745, 841))


def test_the_last_row_stands_for_later_years():
    first = from_rows(last_row=2026)
    assert first.chances == CHANCES.chances
    assert first.last_row == 2026
    # Rows after last_row aren't read, and rows before the entry not needed.
    assert from_rows({2026: ROWS[2026]}, last_row=2026) == first
    started = from_rows(
        {2027: ROWS[2027]}, run_start=date(2027, 6, 1), last_row=2027
    )
    assert started.entry_age == 756
    assert started.chances == {
        month: chance
        for month, chance in from_rows().chances.items()
        if month >= 756
    }


def test_a_year_of_age_begins_the_day_before_the_birthday():
    # Born on 1 January, somebody attains 62 on 31 December 2026.
    new_year = from_rows(birth_date=date(1965, 1, 1))
    assert new_year.first_age == 745
    assert new_year.chances[745] == Fraction(3, 50)
    second = from_rows(birth_date=date(1965, 1, 2))
    assert second.first_age == 744
    assert second.chances[744] == Fraction(5, 12) / 100


def test_somebody_past_70_at_the_start_has_no_chance():
    old = from_rows(birth_date=date(1950, 6, 3))
    assert old.entry_age == 906 + 1 and not old.chances


ALL_AT_62 = dict.fromkeys(range(62, 71), 0) | {62: 1}


def test_somebody_who_enters_after_the_last_share_has_no_chance():
    rows, june = {2020: (ALL_AT_62, EVEN)}, date(2027, 6, 1)
    given = {"run_start": june, "last_row": 2020}
    late = from_rows(rows, **given)
    assert (late.first_age, late.entry_age, late.last_row) == (745, 756, 2020)
    assert not late.chances
    direct = chances(ALL_AT_62, entry_age=756)
    assert late.chances == direct.chances
    row = person(
        1, chances=late, insured=outcome(1, lambda: status(month=june))
    )
    found = m.claim_month([row], month=june, seed=1)
    assert found.rows[0].state is State.REFUSED
    assert found.rows[0].reason is Reason.NO_SHARE_LEFT
    assert found.rows[0].claims is None
    assert found.weight_by_state[State.REFUSED] == 1
    # A month earlier, the last share is still ahead.
    last = from_rows(rows, **given | {"run_start": date(2027, 5, 1)})
    assert last.chances == {755: 1}


def test_a_later_row_with_shares_contradicts_one_that_has_ended():
    # At 63 the row of 2027 says that nobody waits, and at 64 the row of
    # 2028 says that people do.
    later = ALL_AT_62 | {62: 0, 67: 1}
    rows = {2027: (ALL_AT_62, EVEN), 2028: (later, EVEN)}
    given = {"run_start": date(2027, 8, 1), "last_row": 2028}
    with pytest.raises(m.ClaimingInputError, match="2027.*758"):
        from_rows(rows, **given)
    rows[2028] = rows[2027]
    assert not from_rows(rows, **given).chances


def test_the_schedule_ends_at_a_certain_claim():
    rows = {2020: (ALL_AT_62, EVEN)}
    table = from_rows(rows, run_start=JULY, last_row=2020)
    assert list(table.chances) == list(range(745, 756))
    assert table.chances[755] == 1
    assert table.chances == chances(ALL_AT_62).chances


@pytest.mark.parametrize(
    ("entry_age", "table"),
    [
        (841, {841: Fraction(1)}),
        (840, {840: Fraction(0), 841: Fraction(1)}),
        (840, {840: Fraction(1), 841: Fraction(1)}),
        (804, {804: Fraction(1), 805: Fraction(1)}),
        (804, {804: Fraction(1), 805: Fraction(1, 2), 806: Fraction(1)}),
        (745, {745: Fraction(1), 746: Fraction(0), 747: Fraction(1)}),
    ],
)
def test_no_schedule_past_70_or_past_a_certain_claim(entry_age, table):
    with pytest.raises(m.ClaimingInputError, match="840|chance of 1"):
        m.ClaimChances(745, table, "invented", "invented", entry_age=entry_age)


def test_the_last_month_of_a_schedule_can_be_840():
    last = m.ClaimChances(745, {840: Fraction(1)}, "a", "b", entry_age=840)
    assert last.chances == {840: 1}
    assert not m.ClaimChances(745, {}, "a", "b", entry_age=841).chances


@pytest.mark.parametrize(
    "table",
    [
        {745.0: Fraction(1)},
        {"745": Fraction(1)},
        {True: Fraction(1)},
        {None: Fraction(1)},
        {745: Fraction(0), 746.0: Fraction(1)},
        {745: Fraction(0), "746": Fraction(1)},
    ],
)
def test_months_of_a_schedule_are_ints(table):
    with pytest.raises(m.ClaimingInputError, match="must be an int"):
        m.ClaimChances(745, table, "a", "b")


@pytest.mark.parametrize("last_row", ["2020", 2020.0, True])
def test_the_last_row_is_an_int(last_row):
    given = {"last_row": last_row, "birth_date": BORN}
    with pytest.raises(m.ClaimingInputError, match="last_row.*int"):
        m.ClaimChances(745, {745: Fraction(1)}, "a", "b", **given)
    with pytest.raises(m.ClaimingInputError, match="last_row.*int"):
        from_rows(last_row=last_row)


@pytest.mark.parametrize("year", [2026.0, "2026", True, None])
def test_the_years_of_the_rows_are_ints(year):
    with pytest.raises(m.ClaimingInputError, match="must be an int"):
        from_rows({year: ROWS[2026], 2027: ROWS[2027]})
    # Also a year that nobody reads.
    with pytest.raises(m.ClaimingInputError, match="must be an int"):
        from_rows(ROWS | {"2030": ROWS[2027]})


def test_ages_are_ints_too():
    for values in (
        {"shares": {float(age): share for age, share in SHARES.items()}},
        {"weights": {float(age): even for age, even in EVEN.items()}},
    ):
        with pytest.raises(m.ClaimingInputError, match="ages"):
            chances(**values)


def test_the_order_of_a_schedule_does_not_matter():
    table = {745: Fraction(0), 746: Fraction(1)}
    turned = dict(reversed(table.items()))
    assert list(turned) == [746, 745]
    sorted_out = m.ClaimChances(745, turned, "a", "b")
    assert list(sorted_out.chances) == [745, 746]
    assert sorted_out == m.ClaimChances(745, table, "a", "b")
    # The month after the certain claim, or before a gap, is still refused.
    for wrong in (
        {746: Fraction(0), 745: Fraction(1)},
        {747: Fraction(1), 745: Fraction(0)},
    ):
        with pytest.raises(m.ClaimingInputError):
            m.ClaimChances(745, wrong, "a", "b")


FEBRUARY = date(2022, 2, 1)
NONE = dict.fromkeys(range(62, 71), 0)
TWO_ROWS = {
    2021: (NONE | {62: 12, 63: 6, 70: 6}, EVEN),
    2022: (NONE | {63: 3, 70: 1}, FIRST),
}


def two_days_apart():
    """The schedules for births on 1 and 3 January 1960, both from 745."""
    given = {"run_start": date(2021, 1, 1), "last_row": 2022}
    return [
        from_rows(TWO_ROWS, birth_date=date(1960, 1, day), **given)
        for day in (1, 3)
    ]


def in_february(table, **values):
    """Person 203, who was born on 3 January 1960 and is 745 months old."""
    row = {"birth_date": date(1960, 1, 3)} | values
    insured = outcome(203, lambda: status(month=FEBRUARY))
    row = person(203, chances=table, insured=insured, **row)
    return one(row, month=FEBRUARY, seed=2)


def test_a_schedule_from_calendar_years_is_for_one_birth_date():
    first, own = two_days_apart()
    assert first.first_age == own.first_age == 745
    assert first.birth_date == date(1960, 1, 1)
    # 62 begins in 2021 for the first person and in 2022 for the second.
    assert first.chances[745] == Fraction(1, 12)
    assert first.chances[755] == Fraction(1, 13)
    assert first.chances[756] == Fraction(3, 4)
    assert own.chances[745] == 0
    found = in_february(own)
    assert (found.chance, found.claims) == (0, False)
    draw = {"person_id": 203, "month": FEBRUARY, "seed": 2}
    assert m.draws_claim(first.chances[745], **draw)
    with pytest.raises(m.ClaimingInputError, match="person 203") as caught:
        in_february(first)
    assert "another birth date" in str(caught.value)
    assert "1960" not in str(caught.value)
    # The same day of another month or year is another birth date too.
    for born in (date(1960, 1, 4), date(1959, 12, 1), date(1961, 1, 1)):
        with pytest.raises(m.ClaimingInputError, match="another birth date"):
            in_february(first, birth_date=born)
    # The person need not be at risk to get the wrong schedule refused.
    with pytest.raises(m.ClaimingInputError, match="another birth date"):
        in_february(first, already_claimed=True)


def test_a_schedule_from_one_row_serves_everybody_with_its_first_month():
    shared = chances(TWO_ROWS[2021][0])
    assert shared.birth_date is None and shared.last_row is None
    assert in_february(shared).chance == Fraction(1, 12)
    born = date(1960, 1, 1)
    # Born two days earlier, somebody is a month older: 22 are still waiting.
    assert in_february(shared, birth_date=born).chance == Fraction(1, 22)


def test_the_birth_date_of_a_schedule():
    first, _ = two_days_apart()
    for change in (
        {"birth_date": None},
        {"last_row": None},
        {"birth_date": "1960-01-01"},
        {"birth_date": datetime(1960, 1, 1)},
        # Somebody born on the 2nd starts at 744.
        {"birth_date": date(1960, 1, 2)},
    ):
        with pytest.raises(m.ClaimingInputError):
            replace(first, **change)
    with pytest.raises(m.ClaimingInputError, match="together"):
        replace(CHANCES, last_row=2026)
    assert replace(CHANCES, last_row=2026, birth_date=BORN).last_row == 2026


def test_refused_rows():
    error = m.ClaimingInputError
    with pytest.raises(error, match="2027"):
        from_rows({2026: ROWS[2026]})
    with pytest.raises(error, match="2026"):
        from_rows({2027: ROWS[2027]})
    # The row of 2027 ends at 62, yet people are still waiting at 63.
    with pytest.raises(error, match="756"):
        from_rows({2026: ROWS[2026], 2027: (ALL_AT_62, EVEN)})
    for values in (
        {"last_row": 2027.0},
        {"run_start": date(2026, 1, 2)},
        {"birth_date": "1964-06-03"},
        {"rows": {2026: SHARES, 2027: SHARES}},
        {"rows": [ROWS[2026]]},
    ):
        with pytest.raises(error):
            from_rows(**values)


def test_chances_from_rows_against_a_walk_through_the_rows():
    rng = random.Random(728)
    for _ in range(60):
        rows = {
            year: (
                {age: rng.randint(1, 30) for age in range(62, 71)},
                {
                    age: tuple(
                        Fraction(n, 78) for n in rng.sample(range(1, 13), 12)
                    )
                    for age in range(62, 70)
                },
            )
            for year in range(2009, 2021)
        }
        born = date(1948, 1, 1) + timedelta(days=rng.randrange(3650))
        start = date(rng.randint(2010, 2016), rng.randint(1, 12), 1)
        last_row = rng.choice([2019, 2020])
        table = from_rows(
            rows, birth_date=born, run_start=start, last_row=last_row
        )
        turned = born - timedelta(days=1)
        first = 744 if born.day == 2 else 745
        now = (start.year - turned.year) * 12 + start.month - turned.month
        assert list(table.chances) == list(range(max(first, now), 841))
        for month, chance in table.chances.items():
            age = month // 12
            shares, weights = rows[min(turned.year + age, last_row)]
            own = (
                shares[70]
                if age == 70
                else shares[age] * weights[age][month % 12]
            )
            if month == first == 745:
                own += shares[62] * weights[62][0]
            later = sum(shares[a] for a in range(age + 1, 71))
            if age < 70:
                later += shares[age] * sum(weights[age][month % 12 + 1 :])
            assert chance == Fraction(own) / (own + later)


def test_six_people_in_july_2026():
    refused = outcome(13, lambda: status(last_quarters=3, unknown=(2000,)))
    late = date(1959, 9, 15)
    people = [
        person(7),
        person(11),
        person(12, insured=outcome(12, lambda: THREE)),
        person(13, insured=refused),
        person(14, disability_beneficiary=True),
        person(15, birth_date=late, already_claimed=True),
    ]
    result = m.claim_month(people, month=JULY, seed=1)
    rows = {row.person_id: row for row in result.rows}
    assert list(rows) == [7, 11, 12, 13, 14, 15]
    chance = Fraction(3, 50)
    assert rows[7] == m.ClaimRow(7, State.AT_RISK, chance, False, None, None)
    assert rows[11] == m.ClaimRow(11, State.AT_RISK, chance, True, None, None)
    assert rows[12].state is State.NOT_INSURED
    assert rows[13].state is State.REFUSED
    assert rows[13].claims is None
    assert rows[13].reason is Reason.INSURED_STATUS_REFUSED
    assert rows[13].detail == "unknown_earnings_years_decide_status"
    assert rows[14].state is State.DISABILITY_BENEFICIARY
    assert rows[15].state is State.ALREADY_CLAIMED
    for number in (12, 14, 15):
        assert rows[number].claims is False
        assert rows[number].chance is None
    assert result.people_by_state[State.AT_RISK] == 2
    assert result.weight_by_state[State.REFUSED] == 1
    assert result.labels == CHANCES.labels


def test_the_draw_reads_eight_bytes_of_the_hash():
    # 1003884930252176259 / 2**64 and 10830251534183421897 / 2**64.
    for number, word in (
        (11, 1003884930252176259),
        (7, 10830251534183421897),
    ):
        at = Fraction(word, 2**64)
        above = Fraction(word + 1, 2**64)
        draw = {"person_id": number, "month": JULY, "seed": 1}
        assert not m.draws_claim(at, **draw)
        assert m.draws_claim(above, **draw)
        assert m.draws_claim(Fraction(1), **draw)
        assert not m.draws_claim(Fraction(0), **draw)


def test_seed_and_month_of_the_caller_reach_the_draw():
    # Person 11 and a chance of 3/50 in July 2026.
    assert one(person(11), seed=1).chance == Fraction(3, 50)
    assert one(person(11), seed=1).claims is True
    assert one(person(11), seed=2).claims is False
    # Born a month later, somebody has the same chance in August.
    august = date(2026, 8, 1)
    row = person(
        11,
        birth_date=date(1964, 7, 3),
        insured=outcome(11, lambda: status(month=august)),
    )
    found = one(row, month=august, seed=1)
    assert found.chance == Fraction(3, 50)
    assert found.claims is False


def test_two_thousand_people_claim_at_the_shares():
    ages = Counter()
    for number in range(1, 2001):
        for age, chance in CHANCES.chances.items():
            index = 2026 * 12 + 6 + age - 745
            month = date(index // 12, index % 12 + 1, 1)
            if m.draws_claim(chance, person_id=number, month=month, seed=1):
                ages[age // 12] += 1
                break
    assert ages == {62: 685, 67: 517, 70: 798}
    for age, expected in ((62, 720), (67, 480), (70, 800)):
        error = (expected * (1 - expected / 2000)) ** 0.5
        assert abs(ages[age] - expected) < 4 * error


def test_states_in_their_order():
    # Everything unknown, then one fact at a time from the top.
    row = person(
        1,
        birth_date=date(1964, 7, 3),
        alive_through_month=False,
        already_claimed=None,
        disability_beneficiary=None,
        insured=None,
        chances=None,
    )
    assert one(row).state is State.DIED
    row = replace(row, alive_through_month=True)
    assert one(row).state is State.TOO_YOUNG
    row = replace(row, birth_date=BORN)
    assert one(row).reason is Reason.CLAIM_HISTORY_UNKNOWN
    assert (
        one(replace(row, already_claimed=True)).state is State.ALREADY_CLAIMED
    )
    row = replace(row, already_claimed=False)
    assert one(row).reason is Reason.DISABILITY_UNKNOWN
    disabled = one(replace(row, disability_beneficiary=True))
    assert disabled.state is State.DISABILITY_BENEFICIARY
    row = replace(row, disability_beneficiary=False)
    assert one(row).reason is Reason.INSURED_STATUS_MISSING
    uninsured = one(replace(row, insured=outcome(1, lambda: THREE)))
    assert uninsured.state is State.NOT_INSURED
    row = replace(row, insured=outcome(1))
    result = one(row)
    assert result.reason is Reason.CHANCES_MISSING
    assert result.state is State.REFUSED and result.claims is None
    assert one(replace(row, chances=CHANCES)).state is State.AT_RISK


@pytest.mark.parametrize(
    ("unknown", "reason"),
    [
        ("already_claimed", Reason.CLAIM_HISTORY_UNKNOWN),
        ("disability_beneficiary", Reason.DISABILITY_UNKNOWN),
        ("insured", Reason.INSURED_STATUS_MISSING),
        ("chances", Reason.CHANCES_MISSING),
    ],
)
def test_one_unknown_refuses_somebody_otherwise_at_risk(unknown, reason):
    known = person(1)
    assert one(known).state is State.AT_RISK
    row = one(replace(known, **{unknown: None}))
    assert row == m.ClaimRow(1, State.REFUSED, None, None, reason, None)


def test_past_the_last_chance():
    may, june = date(2034, 5, 1), date(2034, 6, 1)
    # Born on 3 June 1964: month 840 is June 2034.
    last = person(1, insured=outcome(1, lambda: status(month=june)))
    assert one(last, month=june).claims is True
    july = date(2034, 7, 1)
    gone = person(1, insured=outcome(1, lambda: status(month=july)))
    assert one(gone, month=july).reason is Reason.NO_SHARE_LEFT
    before = person(1, insured=outcome(1, lambda: status(month=may)))
    assert one(before, month=may).chance == 0


def test_nobody_else_changes_with_the_company():
    rng = random.Random(7)
    people = []
    for number in range(1, 101):
        weight = Fraction(rng.randint(1, 30), rng.randint(1, 7))
        values = {
            "weight": weight,
            "alive_through_month": rng.random() < 0.9,
            "already_claimed": rng.choice([False, False, False, True, None]),
            "disability_beneficiary": rng.choice([False, False, True, None]),
            "chances": rng.choice([CHANCES, CHANCES, None]),
        }
        if rng.random() < 0.1:
            values["insured"] = None
        people.append(person(number, **values))
    whole = m.claim_month(people, month=JULY, seed=9)
    assert [row.person_id for row in whole.rows] == list(range(1, 101))
    assert sum(whole.people_by_state.values()) == 100
    weight = sum(one.weight for one in people)
    assert sum(whole.weight_by_state.values()) == weight
    assert set(whole.people_by_state) == set(State)
    rows = {row.person_id: row for row in whole.rows}
    some = rng.sample(people, 60)
    part = m.claim_month(some, month=JULY, seed=9)
    assert [row.person_id for row in part.rows] == [p.person_id for p in some]
    assert all(row == rows[row.person_id] for row in part.rows)


def test_each_state_gets_its_own_weight():
    dead = person(1, weight=Fraction(2), alive_through_month=False)
    refused = person(2, weight=Fraction(5), chances=None)
    for people in ([dead, refused], [refused, dead]):
        found = m.claim_month(people, month=JULY, seed=1)
        expected = dict.fromkeys(State, 0)
        assert found.weight_by_state == expected | {
            State.DIED: 2,
            State.REFUSED: 5,
        }
        assert found.people_by_state == expected | {
            State.DIED: 1,
            State.REFUSED: 1,
        }


def test_nobody_at_all():
    result = m.claim_month([], month=JULY, seed=1)
    assert result.rows == ()
    assert set(result.people_by_state.values()) == {0}


TWELFTH = Fraction(1, 12)


@pytest.mark.parametrize(
    "values",
    [
        {"shares": {62: 1}},
        {"shares": SHARES | {71: 0}},
        {"shares": SHARES | {62: -1}},
        {"shares": SHARES | {62: float("nan")}},
        {"shares": SHARES | {62: float("inf")}},
        {"shares": SHARES | {62: "36"}},
        {"shares": SHARES | {62: True}},
        {"shares": dict.fromkeys(range(62, 71), 0)},
        {"shares": [36, 24, 40]},
        {"weights": {62: m.EVEN_MONTHS}},
        {"weights": EVEN | {70: m.EVEN_MONTHS}},
        {"weights": EVEN | {62: (TWELFTH,) * 11}},
        {"weights": EVEN | {62: (TWELFTH,) * 11 + (Fraction(1, 6),)}},
        {"weights": EVEN | {62: (1 / 12,) * 12}},
        {
            "weights": EVEN
            | {62: (Fraction(-1), Fraction(2)) + (Fraction(0),) * 10}
        },
        {"first_age": 743},
        {"first_age": 746},
        {"first_age": 745.0},
    ],
)
def test_refused_tables(values):
    with pytest.raises(m.ClaimingInputError):
        chances(**values)


def test_sources_must_be_named():
    for name in ("shares_source", "weights_source"):
        sources = {"shares_source": "a", "weights_source": "b"} | {name: " "}
        with pytest.raises(m.ClaimingInputError):
            m.claim_chances(SHARES, EVEN, first_age=745, **sources)


@pytest.mark.parametrize(
    "change",
    [
        lambda: person("1", insured=None),
        lambda: person(True, insured=None),
        lambda: person(1, birth_date=datetime(1964, 6, 3)),
        lambda: person(1, weight=1.0, insured=None),
        lambda: person(1, weight=Fraction(-1), insured=None),
        lambda: person(1, alive_through_month=None),
        lambda: person(1, already_claimed=0),
        lambda: person(1, disability_beneficiary="no"),
        lambda: person(1, insured=True),
        lambda: person(1, insured=INSURED),
        lambda: person(1, chances=CHANCES.chances),
        lambda: person(1, chances=chances(first_age=744)),
        lambda: person(1, birth_date=date(1964, 6, 2)),
        lambda: person(1, insured=outcome(2)),
        lambda: person(1, insured=outcome(1, weight=Fraction(2))),
        lambda: person(
            1, insured=outcome(1, lambda: status(month=date(2026, 8, 1)))
        ),
        lambda: person(
            1,
            insured=outcome(1, lambda: status(test=i.InsuredTest.CURRENTLY)),
        ),
    ],
)
def test_input_that_stops_the_call(change):
    with pytest.raises(m.ClaimingInputError):
        one(change())


def test_a_refusal_must_be_the_persons_too():
    refused = outcome(2, lambda: status(last_quarters=3, unknown=(2000,)))
    with pytest.raises(m.ClaimingInputError):
        one(person(1, insured=refused))


def test_other_input_that_stops_the_call():
    error = m.ClaimingInputError
    with pytest.raises(error, match="repeated"):
        m.claim_month([person(1), person(1)], month=JULY, seed=1)
    for month in (date(2026, 7, 2), datetime(2026, 7, 1), "2026-07"):
        with pytest.raises(error):
            m.claim_month([], month=month, seed=1)
        with pytest.raises(error):
            m.age_in_months(BORN, month)
        with pytest.raises(error):
            m.draws_claim(Fraction(1), person_id=1, month=month, seed=1)
    with pytest.raises(error):
        m.claim_month([], month=JULY, seed=1.0)
    with pytest.raises(error):
        m.claim_month([1], month=JULY, seed=1)
    with pytest.raises(error):
        m.first_claim_month("1964-06-03")
    for chance in (0.5, 1, Fraction(-1, 2), Fraction(3, 2)):
        with pytest.raises(error):
            m.draws_claim(chance, person_id=1, month=JULY, seed=1)
    with pytest.raises(error):
        m.draws_claim(Fraction(1), person_id="1", month=JULY, seed=1)
    assert issubclass(error, ValueError)
