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


def chances(shares=SHARES, weights=EVEN, first_age=745):
    return m.claim_chances(
        shares,
        weights,
        first_age=first_age,
        shares_source="invented shares",
        weights_source="invented months",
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
    for year in range(1964, 2027):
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


def test_past_the_last_chance():
    may, june = date(2034, 5, 1), date(2034, 6, 1)
    # Born on 3 June 1964: month 840 is June 2034.
    last = person(1, insured=outcome(1, lambda: status_at(june)))
    assert one(last, month=june).claims is True
    july = date(2034, 7, 1)
    gone = person(1, insured=outcome(1, lambda: status_at(july)))
    assert one(gone, month=july).reason is Reason.NO_SHARE_LEFT
    before = person(1, insured=outcome(1, lambda: status_at(may)))
    assert one(before, month=may).chance == 0


def status_at(month):
    observed = i.EarningsProvenance.OBSERVED
    worker = i.Person(
        BORN,
        prior_disability_periods_provenance=observed,
        current_disability_period_established=False,
        current_disability_period_provenance=observed,
        sspa211_applies=False,
        sspa211_provenance=observed,
    )
    years = {
        year: (
            i.CoverageYear(observed, qc_quarters=(False,) * 4)
            if year < 1978
            else i.CoverageYear(
                observed, qc_count=4 if 1986 <= year <= 1995 else 0
            )
        )
        for year in range(1964, month.year + 1)
    }
    return i.insured_status(worker, years, month, test=i.InsuredTest.FULLY)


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
