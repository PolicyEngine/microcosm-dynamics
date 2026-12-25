"""Tests of the yearly loop on invented people.

Tests named ``test_check_N`` hold the checks that the README lists. Each
passes on the program and fails on a planted fault: a function or a value that
the test replaces.
"""

import hashlib
import sys
from collections import Counter
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import NamedTuple

import numpy as np
import pandas as pd
import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))

from joined_run_invented import families, steps  # noqa: E402
from joined_run_invented import history as back  # noqa: E402
from joined_run_invented import opening as start_  # noqa: E402
from joined_run_invented import price as pricing  # noqa: E402
from joined_run_invented.book import (  # noqa: E402
    KEYS,
    Lives,
    family_numbers,
    month,
)

from populace_dynamics.engine.di_entitlement import (  # noqa: E402
    apply_di_aware_mortality,
    apply_di_entitlement,
    prepare_opening_di_state,
)
from populace_dynamics.engine.di_entitlement_rates import (  # noqa: E402
    SINGLE_YEAR_AGE_BANDS,
    DIEntitlementRates,
    DIEntitlementSpec,
)
from populace_dynamics.engine.loop import (  # noqa: E402
    PeriodContext,
    ProjectionEngine,
)
from populace_dynamics.engine.steps import (  # noqa: E402
    ClaimingSchedule,
    advance_age,
    apply_claiming,
    apply_earnings,
)
from populace_dynamics.frame_start.invented import (  # noqa: E402
    draw_invented_frame,
    write_invented_frame,
)
from populace_dynamics.frame_start.reader import read_frame  # noqa: E402
from populace_dynamics.open_population.errors import (  # noqa: E402
    AccountingIdentityError,
)
from populace_dynamics.open_population.live_fertility import (  # noqa: E402
    BirthDecadeRule,
    LiveRosterFertility,
)
from populace_dynamics.open_population.newborn import (  # noqa: E402
    append_newborn_packet,
)
from populace_dynamics.open_population.streams import (  # noqa: E402
    DirectRNGStreams,
)

README = SCRIPTS / "joined_run_invented" / "README.md"
#: The seed that most tests use, and one with few people for the quick ones.
SEED, SMALL = 10, 12
REAL = {
    "event_month": start_.event_month,
    "home": steps.StandInHome.__call__,
    "modules": steps.modules,
    "of_person": back._Months.of_person,
    "person_table": start_.person_table,
    "table_rows": start_.drawn_people,
}


class Run(NamedTuple):
    """Everything from the drawn table to the book."""

    tables: dict
    start: start_.Opening
    loop: steps.LoopRun
    book: Lives


def go(script, seed=SEED, households=start_.HOUSEHOLDS):
    tables, start = start_.drawn_opening(seed, script, households)
    loop = steps.run_loop(start, seed, script)
    book = back.history(start.book, loop.slices, loop.death_log, seed, script)
    return Run(tables, start, loop, book)


@pytest.fixture(scope="module")
def script():
    return start_.ten_families()


@pytest.fixture(scope="module")
def opened(script):
    return start_.drawn_opening(SEED, script)


@pytest.fixture(scope="module")
def start(opened):
    return opened[1]


@pytest.fixture(scope="module")
def loop(script, start):
    return steps.run_loop(start, SEED, script)


@pytest.fixture(scope="module")
def whole(script, opened, loop):
    tables, start = opened
    given = start.book, loop.slices, loop.death_log
    return Run(tables, start, loop, back.history(*given, SEED, script))


@pytest.fixture(scope="module")
def small(script):
    return go(script, households=SMALL)


def drawn_only(table, script):
    hand = set(script.people["person_id"])
    born_to_hand = table["person_id"].isin(())
    if "parent_person_id" in table:
        born_to_hand = table["parent_person_id"].isin(hand)
    return table[~table["person_id"].isin(hand) & ~born_to_hand.fillna(False)]


def alone(book, person):
    """Nobody's partner, former partner, parent or child."""
    people = book.people.set_index("person_id")
    parents = ["parent_person_id", "second_parent_person_id"]
    return (
        person not in set(book.marriages["person_id"])
        and not people[parents].eq(person).any().any()
        and people.loc[person, parents].isna().all()
    )


# The hash -------------------------------------------------------------------


def by_hash(seed, kind, *rest):
    """The first eight bytes of the sha256, worked out again."""
    text = "|".join(map(str, ("joined_run", seed, kind, *rest)))
    return int(hashlib.sha256(text.encode()).hexdigest()[:16], 16)


def test_a_month_comes_from_seed_kind_year_and_numbers():
    found = start_.event_month(7, "divorce", 2030, 100_009, 100_005)
    want = 1 + by_hash(7, "divorce", 2030, 100_005, 100_009) % 12
    assert found == month(2030, want)
    assert found == start_.event_month(
        7, "divorce", 2030, np.int64(100_005), np.int64(100_009)
    )
    months = Counter(
        start_.event_month(7, "death", 2030, person) % 12
        for person in range(100_000, 101_200)
    )
    assert set(months) == set(range(12)) and min(months.values()) > 60
    ages = {start_.one_of(62, 70, 7, "late claim", n) for n in range(200)}
    assert ages == set(range(62, 71))
    with pytest.raises(ValueError, match="nothing from 5 to 4"):
        start_.one_of(5, 4, 7, "late claim", 1)


# Check 1: the opening -------------------------------------------------------


def test_check_1_the_same_people_at_the_start(script, opened, monkeypatch):
    people = start_.same_people(*opened, script)
    assert people == len(opened[0]["person"]) > 150

    def checked(change):
        def table_with_a_fault(tables):
            return change(REAL["person_table"](tables))

        with monkeypatch.context() as fault:
            fault.setattr(start_, "person_table", table_with_a_fault)
            return start_.same_people(
                *start_.drawn_opening(SEED, script), script
            )

    def lose_a_household(table):
        return table[table["household_id"] != table["household_id"].iloc[0]]

    def flip_a_sex(table):
        table = table.copy()
        table.loc[5, "is_female"] = not table.loc[5, "is_female"]
        return table

    assert checked(lambda table: table) == people
    with pytest.raises(AssertionError, match="the book lacks"):
        checked(lose_a_household)
    with pytest.raises(AssertionError, match="other facts than the table"):
        checked(flip_a_sex)


def test_the_first_slice_has_what_the_loop_needs(script, start):
    first = start.first
    assert list(first) == [
        "person_id",
        "year",
        "sex",
        "weight",
        "birth_year",
        "age",
        "spouse_person_id",
        "marital_status",
        "parent_person_id",
        "second_parent_person_id",
        "parity",
        "di_entitled",
        "di_award_year",
        "claim_age",
        "claimed",
        "claim_year",
        "earnings",
        "household_id",
    ]
    rows = first.set_index("person_id")
    assert set(rows.index) >= {21, 41, 62, 84, 112}
    assert not {63, 81} & set(rows.index)
    assert rows.at[82, "parity"] == 2 and pd.isna(rows.at[91, "parity"])
    states = rows["marital_status"]
    assert states[[41, 61, 64, 82, 93]].tolist() == [
        "divorced",
        "married",
        "never_married",
        "widowed",
        "never_married",
    ]
    young = rows["birth_year"] > 1962
    assert drawn_only(first, script)["claim_age"].notna().sum() == len(
        drawn_only(first[~young.to_numpy()], script)
    )


@pytest.mark.parametrize("seed", [9, SEED, 17, 39])
def test_the_opening_names_whom_it_leaves_without_a_past(script, seed):
    """Counted again from the raw table, by the age that it gives.

    Seed 9 has pay at 22 and somebody widowed at 29, and seed 39 has
    disability dollars at 25. Seed 17 has them at 26, with an award. Seed 10
    has none of these.
    """
    tables, start = start_.drawn_opening(seed, script)
    left, raw = start.left_out, pd.DataFrame(tables["person"])
    pay = raw["employment_income_before_lsr"]
    pay = pay + raw["self_employment_income_before_lsr"]
    alone_ = raw["A_SPOUSE"].eq(0) & raw["age"].ge(18)

    def people(rows):
        return sorted(raw.loc[rows, "person_id"].tolist())

    names = list(left)
    dollars = raw["social_security_disability"] > 0
    assert left[names[0]] == people(dollars & raw["age"].lt(26))
    assert left[names[1]] == people(pay.gt(0) & raw["age"].lt(22))
    divorced = alone_ & ~raw["A_MARITL"].isin([4, 7])
    young = people(divorced & raw["age"].lt(30))
    odd = set(left[names[2]]) - set(young)
    assert set(young) <= set(left[names[2]])
    assert len(odd) == len(people(divorced & raw["age"].ge(30))) % 2
    widowed = alone_ & raw["A_MARITL"].eq(4) & raw["age"].lt(30)
    assert left[names[3]] == people(widowed)
    book = start.book.people.set_index("person_id")
    awarded = book["award_month"].notna()
    assert awarded[people(dollars & raw["age"].ge(26))].all()
    assert not awarded[left[names[0]]].any()
    of_26 = people(dollars & raw["age"].eq(26))
    assert of_26 == ([100041, 100191, 100233] if seed == 17 else [])
    children = people(raw["age"].lt(18))
    unknown = book.loc[children, "parent_person_id"].isna()
    assert left[names[4]] == unknown.index[unknown].tolist()
    for name, dollars in zip(
        names[5:7], ("survivors", "dependents"), strict=True
    ):
        found = people(raw[f"social_security_{dollars}"] > 0)
        assert dollars in name and left[name] == found != []
    apart = people(alone_ & ~raw["A_MARITL"].isin([4, 5, 7]))
    assert left[names[7]] == apart != [] and len(names) == 8
    status = start.first.set_index("person_id")["marital_status"]
    assert set(status[apart]) == {"divorced"}


def test_the_table_is_the_readers(tmp_path):
    """The reader proper needs a file, and h5py to read it."""
    pytest.importorskip("h5py")
    path = tmp_path / "invented.h5"
    write_invented_frame(path, n_households=SMALL, seed=SEED)
    tables = draw_invented_frame(n_households=SMALL, seed=SEED)
    pd.testing.assert_frame_equal(
        start_.person_table(tables), read_frame(path, strict=True).persons
    )


# Check 2: the balance -------------------------------------------------------


def with_a_step(name, change):
    """The loop's steps, with one of them changed."""

    def changed(*given):
        real = REAL["modules"](*given)
        return replace(real, **{name: change(getattr(real, name))})

    return changed


def last_row_lost(step):
    def step_with_a_fault(*given):
        return step(*given).iloc[:-1]

    return step_with_a_fault


def test_check_2_nobody_comes_or_goes_unseen(script, start, loop, monkeypatch):
    steps.balances(loop)
    with pytest.raises(AccountingIdentityError, match="non-flow adapter"):
        steps.run_loop(
            start,
            SEED,
            script,
            steps=with_a_step("household_composition", last_row_lost),
        )
    lost = steps.run_loop(
        start, SEED, script, steps=with_a_step("mortality", last_row_lost)
    )
    with pytest.raises(AssertionError, match="2025: .* left"):
        steps.balances(lost)

    def anybody(women, context, able, due):
        able = set(women.tolist()) - set(script.people["person_id"])
        return steps_birth_draws(women, context, able=able, due=due)

    steps_birth_draws = steps.birth_draws
    monkeypatch.setattr(steps, "birth_draws", anybody)
    rates = steps.Rates(birth=0.9, other_birth=0.9)
    fatherless = steps.run_loop(start, SEED, script, rates, last=2026)
    with pytest.raises(AssertionError, match="a newborn of"):
        steps.balances(fatherless)


# Check 3: the book gives back the rosters -----------------------------------


def test_check_3_the_book_gives_back_every_december(
    script, whole, monkeypatch
):
    book, slices = whole.book, whole.loop.slices
    assert back.gives_back(book, slices) == sum(map(len, slices))
    drawn = drawn_only(slices[-1], script)["person_id"].tolist()

    lost = next(person for person in drawn if alone(book, person))
    rest = set(book.people["person_id"]) - {lost}
    with pytest.raises(AssertionError, match=rf"the book lacks \[{lost}\]"):
        back.gives_back(start_.only(book, rest), slices)

    log = whole.loop.death_log
    gone = [(y, int(p)) for y in range(2025, 2034) for p in log[y].person_id]
    year, dead = next((y, p) for y, p in gone if alone(book, p))

    def a_year_late(self, name, kind, when, person):
        late = 12 * (person == dead and kind == "death")
        return REAL["of_person"](self, name, kind, when, person) + late

    monkeypatch.setattr(back._Months, "of_person", a_year_late)
    other = back.history(whole.start.book, slices, log, SEED, script)
    message = rf"{year}: the book has \[{dead}\], who aren't there"
    with pytest.raises(AssertionError, match=message):
        back.gives_back(other, slices)

    careers = book.careers.copy()
    now = careers["year"].eq(2030) & careers["earnings"].gt(0)
    one, other = careers.index[now & careers["person_id"].isin(drawn)][:2]
    pay = careers["earnings"]
    careers.loc[[one, other], "earnings"] = pay[[other, one]].to_numpy()
    with pytest.raises(AssertionError, match="2030: .* has another pay"):
        back.gives_back(replace(book, careers=careers), slices)


def test_the_book_has_no_row_for_the_year_of_a_death(whole):
    """``gives_back`` compares the rows of pay and homes as well."""
    slices, book = whole.loop.slices, whole.book
    dead = book.people[book.people["death_month"] >= month(2025, 1)]
    row = dead.iloc[-1]
    year = row["death_month"] // 12
    more = pd.DataFrame(
        {"person_id": [row["person_id"]], "year": [year], "household_id": [7]}
    )
    homes = pd.concat([book.homes, more], ignore_index=True)
    with pytest.raises(AssertionError, match=f"{year}: the book has"):
        back.gives_back(replace(book, homes=homes), slices)


# Check 4: who lives with whom -----------------------------------------------


def test_check_4_partners_and_children_share_a_home(loop):
    steps.lives_together(loop)

    def with_the_last(change):
        *before, last = loop.slices
        last = last.copy()
        change(last)
        return replace(loop, slices=(*before, last))

    couple = max(steps.couples(loop.slices[-1]))

    def clear_one_side(last):
        row = last["person_id"] == couple[0]
        last.loc[row, "spouse_person_id"] = pd.NA
        last.loc[row, "marital_status"] = "divorced"

    def move_one_partner(last):
        last.loc[last["person_id"] == couple[1], "household_id"] = 7

    def move_a_child(last):
        young = last["age"].lt(18) & last["parent_person_id"].isin(
            last["person_id"]
        )
        last.loc[last.index[young][-1], "household_id"] = 7

    with pytest.raises(AssertionError, match="doesn't name"):
        steps.lives_together(with_the_last(clear_one_side))
    with pytest.raises(AssertionError, match="live apart"):
        steps.lives_together(with_the_last(move_one_partner))
    with pytest.raises(AssertionError, match="without a parent"):
        steps.lives_together(with_the_last(move_a_child))
    with pytest.raises(ValueError, match="a partner who doesn't name"):
        steps.couples(with_the_last(clear_one_side).slices[-1])


def test_check_4_after_a_wedding_and_a_divorce(script, start):
    """The step itself, with a fault: nobody moves."""

    def nobody_moves(step):
        def stay(frame, context, marital, rng):
            events = marital.panel.iloc[:0]
            return step(frame, context, replace(marital, panel=events), rng)

        return stay

    run = steps.run_loop(
        start,
        SEED,
        script,
        steps=with_a_step("household_composition", nobody_moves),
    )
    with pytest.raises(AssertionError, match="live apart"):
        steps.lives_together(run)


# Check 5: the ten families --------------------------------------------------


def test_check_5_the_ten_families_come_back(script, whole, loop):
    back.same_families(whole.book, script)
    seed = SEED
    tables = {name: getattr(script, name) for name in KEYS}
    marriages = tables["marriages"]

    def without(former):
        kept = ~marriages["person_id"].isin(former)
        other = marriages[kept].reset_index(drop=True)
        return replace(script, marriages=other)

    forgetful = start_.opening(whole.tables, seed, without({21, 22}))
    run = steps.run_loop(forgetful, seed, script)
    book = back.history(
        forgetful.book, run.slices, run.death_log, seed, script
    )
    with pytest.raises(AssertionError, match="^marriages: "):
        back.same_families(book, script)

    later = marriages.copy()
    pair = later["person_id"].isin([61, 62]) & later["ended"].eq("divorce")
    assert pair.sum() == 2
    later.loc[pair, "end_month"] += 1
    shifted = replace(script, marriages=later)
    book = back.history(
        whole.start.book, loop.slices, loop.death_log, seed, shifted
    )
    with pytest.raises(AssertionError, match="^marriages: "):
        back.same_families(book, script)


def test_check_5_the_ten_families_keep_their_numbers(script, whole):
    """A family has its lowest number, whatever number the loop gave a child.

    No drawn person is in a hand-written family.
    """
    names = back.hand_written_part(whole.book, script)[1]
    assert list(names.values()) == [63] and min(names) > 100_000
    want, found = family_numbers(script), family_numbers(whole.book)
    hand = {p for p in found if p in names or p in want}
    assert {names.get(p, p): found[p] for p in hand} == want
    drawn = {found[p] for p in found.keys() - hand}
    assert len(drawn) > 50 and not drawn & set(want.values())


def paid_rows(book, names, law, last):
    """The rows of ``price``: who is paid what, and each month's outcome.

    ``names`` turns a newborn's number into the script's.
    """
    given = book, law(), families.increases(), pricing.START, last
    tables = []
    for table in pricing.price(*given)[:2]:
        people = [c for c in table if c in ("group", "worker_id", "person_id")]
        table = table.assign(**table[people].replace(names))
        tables.append(table.sort_values(list(table), ignore_index=True))
    return tables


@pytest.mark.parametrize("law", [families.todays_law, families.changed_law])
def test_check_5_the_ten_families_are_paid_the_same(script, whole, law):
    """The same rows as in the book that ``families.py`` wrote."""
    part, names = back.hand_written_part(whole.book, script)
    until, end = month(2025, 6), month(2034, 12)
    want = [
        table[table["group"].isin(script.people["person_id"])]
        for table in paid_rows(families.invented_lives(), {}, law, end)
    ]
    paid, outcomes = want
    assert len(paid) > 2000 and 63 in set(paid["person_id"])
    assert outcomes["reason"].ne("").any() and outcomes["reason"].eq("").any()
    for one, other in zip(paid_rows(part, names, law, end), want, strict=True):
        pd.testing.assert_frame_equal(one, other.reset_index(drop=True))

    careers = part.careers.copy()
    careers.loc[careers["person_id"].isin([101, 102]), "earnings"] *= 2
    other = paid_rows(replace(part, careers=careers), names, law, until)[0]
    paid = paid[paid["month"] <= until].reset_index(drop=True)
    assert len(other) == len(paid) and not other.equals(paid)


def test_the_ten_families_go_through_the_gate_alone(script):
    """Nobody is drawn, so the newborn gets the number after the highest."""
    run = go(script, households=0)
    back.same_families(run.book, script)
    steps.balances(run.loop)
    steps.lives_together(run.loop)
    assert len(run.book.people) == len(script.people)
    newborn = set(run.book.people["person_id"]) - set(
        script.people["person_id"]
    )
    assert newborn == {113}


# Check 6: order and months --------------------------------------------------


def shuffled(script, whole, order):
    """The digest after a shuffle of the table and of the first roster."""
    rng = np.random.default_rng(order)
    tables = {
        name: table[rng.permutation(len(table))]
        for name, table in whole.tables.items()
    }
    start = start_.opening(tables, SEED, script)
    first = start.first.sample(frac=1, random_state=order)
    start = replace(start, first=first.reset_index(drop=True))
    run = steps.run_loop(start, SEED, script)
    slices = [frame.sample(frac=1, random_state=order) for frame in run.slices]
    log = {
        year: frame.iloc[::-1]
        for year, frame in reversed(list(run.death_log.items()))
    }
    book = back.history(start.book, slices[::-1], log, SEED, script)
    return book.digest()


def months_differ(book, script):
    """In some year two of the drawn people die in different months."""
    people = drawn_only(book.people, script)
    dead = people["death_month"].dropna()
    dead = dead[dead >= month(2025, 1)]
    by_year = dead.groupby(dead // 12)
    assert by_year.size().max() > 1, "nobody died in the same year"
    assert by_year.nunique().max() > 1, "one month for all of a year's dead"


def test_check_6_the_order_of_rows_does_not_count(script, whole, monkeypatch):
    digest = whole.book.digest()
    months_differ(whole.book, script)
    assert shuffled(script, whole, 3) == digest

    def month_by_row(tables, seed):
        rows = [int(number) for number in tables["person"]["person_id"]]
        return [
            p._replace(born=month(p.birth_year, 1 + rows.index(p.number) % 12))
            for p in REAL["table_rows"](tables, seed)
        ]

    with monkeypatch.context() as fault:
        fault.setattr(start_, "drawn_people", month_by_row)
        one = go(script)
        assert shuffled(script, one, 3) != one.book.digest()

    def without_numbers(seed, kind, year, *numbers):
        return REAL["event_month"](seed, kind, year)

    monkeypatch.setattr(back, "event_month", without_numbers)
    loop = whole.loop
    book = back.history(
        whole.start.book, loop.slices, loop.death_log, SEED, script
    )
    with pytest.raises(AssertionError, match="one month for all"):
        months_differ(book, script)


# Check 7: every step does something -----------------------------------------


def no_claims(step):
    def nobody_claims(frame, context, rng):
        claimed = frame["claimed"].fillna(False).astype(bool)
        return frame.assign(claimed=claimed)

    return nobody_claims


def no_moves(step):
    return lambda frame, context, marital, rng: frame


def test_check_7_every_step_changes_a_drawn_person(script, loop):
    counts = steps.every_step_acts(loop, script)
    assert counts.index.tolist() == list(range(2025, 2035))
    everybody = steps.by_year(loop)
    assert everybody["people"].tolist() == [
        len(frame) for frame in loop.slices[1:]
    ]
    more = everybody.sum() - counts.sum()
    assert more[["births", "deaths", "weddings", "divorces"]].tolist() == [
        1,
        4,
        1,
        1,
    ]
    assert more["awards"] == 1


@pytest.mark.parametrize(
    ("idle", "rates", "change"),
    [
        ("deaths", {"death": 0.0}, None),
        ("weddings", {"pairing": 0.0}, None),
        ("divorces", {"divorce": 0.0}, None),
        ("births", {"birth": 0.0, "other_birth": 0.0}, None),
        ("awards", {"award": 0.0}, None),
        ("higher pay", {"pay_growth": 0.0}, None),
        ("claims", {}, ("claiming", no_claims)),
        ("moves", {}, ("household_composition", no_moves)),
    ],
)
def test_check_7_a_rate_of_zero(script, start, idle, rates, change):
    planted = with_a_step(*change) if change else steps.modules
    run = steps.run_loop(
        start, SEED, script, steps.Rates(**rates), steps=planted
    )
    with pytest.raises(AssertionError, match=f"any of: .*{idle}"):
        steps.every_step_acts(run, script)


# Check 14: the past, worked out again ---------------------------------------


def model_hash(name, seed, person):
    """The hash of the model's own draws of ages, as its docstring has it."""
    text = f"populace_dynamics.starting_stock.{name}.v1|{seed}|{person}"
    return int(hashlib.sha256(text.encode()).hexdigest()[:16], 16)


class Again:
    """The opening book from the raw table and the README's rules.

    This is other code than the program's. It shares the wage index only.
    """

    def __init__(self, tables, seed):
        self.seed, self.people, self.careers = seed, {}, {}
        self.marriages = {}
        weights = dict(
            tables["household"][["household_id", "household_weight"]]
        )
        self.table = {int(r["person_id"]): r for r in tables["person"]}
        self.ages = {n: self.age(n) for n in sorted(self.table)}
        homes = {}
        for number, row in self.table.items():
            homes.setdefault(int(row["person_household_id"]), {})[
                int(row["A_LINENO"])
            ] = number
        self.partner = {
            n: homes[int(r["person_household_id"])].get(int(r["A_SPOUSE"]))
            for n, r in self.table.items()
        }
        self.parents = {}
        for members in homes.values():
            self.find_parents(sorted(members.values()))
        for number in self.ages:
            row = self.table[number]
            self.living(number, weights[int(row["person_household_id"])])
            other = self.partner[number]
            if other and number < other:
                self.marry(number, other)
        self.pair_off_the_divorced()
        self.add_the_late()

    def pick(self, low, high, *key):
        return low + by_hash(self.seed, *key) % (high - low + 1)

    def when(self, kind, year, *numbers):
        month_ = by_hash(self.seed, kind, year, *sorted(numbers)) % 12
        return 12 * year + month_

    def age(self, number):
        age = int(self.table[number]["age"])
        low, ages = {80: (80, 5), 85: (85, 11)}.get(age, (age, 0))
        word = model_hash("single_year_age", self.seed, number)
        return low + (word * ages >> 64)

    def find_parents(self, members):
        grown = [n for n in members if self.ages[n] > 17]
        two = [n for n in grown if self.partner[n]]
        if two and int(self.table[two[0]]["A_SEX"]) == 1:
            if int(self.table[two[1]]["A_SEX"]) == 2:
                two.reverse()
        if not two:
            two = [max(grown, key=lambda n: (self.ages[n], -n))]
        for child in set(members) - set(grown):
            older = {self.ages[n] - self.ages[child] for n in two}
            fits = older <= set(range(16, 51))
            self.parents[child] = two if fits else []

    def claim(self, number):
        age, row = self.ages[number], self.table[number]
        if age < 62:
            return None
        if row["social_security_retirement"] > 0:
            chances = [30, 10, 10, 10, 10, 20, 3, 2, 5][: age - 61]
            draw = model_hash("claim_age", self.seed, number) / 2**64
            reached = np.cumsum(chances) / sum(chances)
            return 62 + int(np.searchsorted(reached, draw, side="right"))
        if age > 69:
            return 70
        return self.pick(age + 1, 70, "later claim", number)

    def pay(self, number, born, stop, last):
        level = 0.2 + 1.2 * (by_hash(self.seed, "pay", number) / 2**64)
        for year in range(born + 22, last + 1):
            index = 2800 * 1.04 ** (year - 1951)
            earned = round(level * index) if year < stop else 0
            self.careers[number, year] = earned

    def living(self, number, weight):
        row, born = self.table[number], 2024 - self.ages[number]
        plan, award, stop = self.claim(number), None, 9999
        if plan:
            stop = born + plan
        if row["social_security_disability"] > 0 and born <= 1998:
            stop = self.pick(born + 26, 2024, "award year", number)
            award = self.when("award", stop, number)
        self.pay(number, born, stop, 2024)
        if born <= 2002:
            self.careers[number, 2024] = max(
                0,
                row["employment_income_before_lsr"]
                + row["self_employment_income_before_lsr"],
            )
        self.people[number] = [
            self.when("birth", born, number),
            ["male", "female"][int(row["A_SEX"]) - 1],
            weight,
            *[*self.parents.get(number, []), None, None][:2],
            None,
            award,
            plan and 12 * plan,
        ]

    def marry(self, one, other, year=None, end=None, why=""):
        if year is None:
            both_19 = max(self.people_born(one), self.people_born(other)) + 19
            first = min(both_19, 2022)
            year = self.pick(first, 2022, "wedding year", one, other)
        if why == "divorce":
            end = self.pick(year + 1, 2023, "divorce year", one, other)
            end = self.when("divorce", end, one, other)
        start = self.when("marriage", year, one, other)
        self.marriages[one, start] = other, end, why
        self.marriages[other, start] = one, end, why

    def people_born(self, number):
        return 2024 - self.ages[number]

    def singles(self, *codes):
        return [
            n
            for n in self.ages
            if self.ages[n] > 29
            and not self.partner[n]
            and int(self.table[n]["A_MARITL"]) in codes
        ]

    def pair_off_the_divorced(self):
        line = self.singles(1, 2, 3, 5, 6)
        line.sort(key=lambda n: (self.people[n][0], n))
        for k in range(1, len(line), 2):
            one, other = sorted(line[k - 1 : k + 1])
            self.marry(one, other, why="divorce")

    def add_the_late(self):
        for late, widow in enumerate(self.singles(4), 201):
            hers = self.people_born(widow)
            low = max(1929, hers - 4)
            born = self.pick(low, hers + 4, "late birth year", widow)
            grown = max(born, hers) + 19
            low = max(2014, grown + 2)
            died = self.pick(low, 2023, "late death year", widow)
            year = self.pick(grown, died - 2, "wedding year", late, widow)
            end = self.when("death", died, late)
            self.marry(widow, late, year, end, "death")
            plan = self.pick(62, 70, "late claim", late)
            sex = {"male": "female", "female": "male"}[self.people[widow][1]]
            birth = self.when("birth", born, late)
            cells = birth, sex, 0.0, None, None, end, None, 12 * plan
            self.people[late] = list(cells)
            self.pay(late, born, born + plan, died - 1)
            for child, parents in self.parents.items():
                birth = self.people[child][0]
                if parents == [widow] and birth < end:
                    if birth // 12 - born >= 16:
                        self.people[child][4] = late


def same_past(book, tables, seed, script):
    """The drawn people's past in the book, against ``Again``."""
    again = Again(tables, seed)
    for name, cells in (
        ("people", again.people),
        ("marriages", again.marriages),
        ("careers", again.careers),
    ):
        keys = KEYS[name]
        table = getattr(book, name)
        table = table[~table["person_id"].isin(script.people["person_id"])]
        rest = [cell for cell in table if cell not in keys]
        found = {}
        for row in table[[*keys, *rest]].itertuples(index=False, name=None):
            key = row[0] if len(keys) == 1 else row[:2]
            found[key] = [None if pd.isna(c) else c for c in row[len(keys) :]]
        want = {
            key: list(row) if isinstance(row, (list, tuple)) else [row]
            for key, row in cells.items()
        }
        every = sorted(found.keys() | want.keys())
        odd = [key for key in every if found.get(key) != want.get(key)]
        shown = [(k, want.get(k), found.get(k)) for k in odd[:3]]
        assert not odd, f"{name}: {len(odd)} differ, as {shown}"
    return len(again.people)


@pytest.mark.parametrize("seed", [1, 2, 3, SEED])
def test_check_14_the_past_worked_out_again(script, seed):
    tables, start = start_.drawn_opening(seed, script)
    people = same_past(start.book, tables, seed, script)
    assert people > 150 and 201 in set(start.book.people["person_id"])


def test_check_14_catches_another_past(script, opened, monkeypatch):
    tables = opened[0]
    pay = start_.made_up_pay
    late = start_._Past.late_spouses
    with monkeypatch.context() as fault:
        fault.setattr(start_, "made_up_pay", lambda *given: 3 * pay(*given))
        start = start_.opening(tables, SEED, script)
        with pytest.raises(AssertionError, match="^careers: "):
            same_past(start.book, tables, SEED, script)

    def for_somebody_else(self, widowed, *more):
        return late(self, widowed[::-1], *more)

    monkeypatch.setattr(start_._Past, "late_spouses", for_somebody_else)
    start = start_.opening(tables, SEED, script)
    with pytest.raises(AssertionError, match="^people: "):
        same_past(start.book, tables, SEED, script)


# The steps ------------------------------------------------------------------


def by_sex_and_age(chance):
    return np.broadcast_to(chance, (2, len(SINGLE_YEAR_AGE_BANDS)))


def readme_numbers():
    """The README's table, typed here once more, as the model takes it."""
    ages = np.arange(len(SINGLE_YEAR_AGE_BANDS))
    awards = np.where((ages >= 25) & (ages <= 60), 0.015, 0.0)
    rates = DIEntitlementRates(
        spec=DIEntitlementSpec(non_di_mortality="population_total"),
        incidence=by_sex_and_age(awards),
        recovery_attained=by_sex_and_age(0.0),
        death_attained=by_sex_and_age(0.75),
        population_reference_death=by_sex_and_age(0.25),
        recovery_select=None,
        death_select=None,
        recovery_level_factor=1.0,
        death_level_factor=1.0,
    )
    plans = (30, 10, 10, 10, 10, 20, 3, 2, 5)
    plans = dict(zip(range(62, 71), plans, strict=True))
    schedule = ClaimingSchedule({(s, 2024): plans for s in ("female", "male")})
    births = {
        (age, children, decade): (
            0.1 if 20 <= age <= 40 and children < 3 else 0.001
        )
        for age in range(15, 50)
        for children in range(4)
        for decade in range(1970, 2020, 10)
    }
    return rates, schedule, births


def test_the_steps_are_the_models_functions(script):
    """They get the README's numbers. All others are the stand-ins."""
    made = steps.modules(SEED, steps.Script(script), steps.Rates(), [], {})
    rates, schedule, births = readme_numbers()
    live = made.fertility.keywords["live"]
    assert made.initialize.func is prepare_opening_di_state
    assert made.initialize.keywords["fra_schedule"](1963) == 12 * 70
    assert made.mortality.func is apply_di_aware_mortality
    assert made.aging is advance_age
    assert type(made.marital_core) is steps.StandInMarriage
    assert made.fertility.func is steps.link_then_births
    assert type(live) is LiveRosterFertility
    table = live.components.fertility
    assert {key: table[key] for key in births} == births
    assert live.materialize.func is append_newborn_packet
    assert live.materialize.keywords["sex_ratio"].share_male == 0.5
    assert made.disability.func is steps.awards
    assert steps.apply_di_entitlement is apply_di_entitlement
    assert made.earnings.func is apply_earnings
    assert type(made.earnings.keywords["model"]) is steps.StandInPay
    assert made.claiming.func is apply_claiming
    assert made.claiming.keywords["schedule"] == schedule
    assert type(made.household_composition) is steps.StandInHome
    for step in (made.initialize, made.mortality):
        given = step.keywords["rates"]
        assert given.spec == rates.spec
        assert (given.incidence == rates.incidence).all()
        times = given.death_attained / given.population_reference_death
        assert times == pytest.approx(3)


def each_december_follows(slices, script, seed):
    """The model's functions make each December from the one before.

    They are called here once more, for the drawn people, with the numbers of
    the README's table. Returns how many births, awards and claims there were.
    """
    rates, schedule, births = readme_numbers()
    births = LiveRosterFertility(
        SimpleNamespace(fertility=births),
        BirthDecadeRule("refuse", steps.SOURCE),
        append_newborn_packet,
    )
    order = dict(context_of(slices[0], 2024, seed).person_ordinals)
    seen = Counter()
    for before, now in zip(slices, slices[1:], strict=False):
        year = int(now["year"].iloc[0])
        context = context_of(before, year, seed)
        context = replace(context, person_ordinals=dict(order))
        here = drawn_only(now, script).set_index("person_id")
        left = apply_di_aware_mortality(
            drawn_only(before, script),
            context,
            None,
            population_model=lambda f, _: 0.0002 * 1.08 ** f["age"].to_numpy(),
            rates=rates,
            population_age_bands=SINGLE_YEAR_AGE_BANDS,
        )
        left = advance_age(left, context, None)
        new = here.index.difference(before["person_id"])
        stay = here.index.difference(new).tolist()
        assert left["person_id"].tolist() == stay, f"{year}: the deaths"
        # The model's own mark for a woman who is left out of the births.
        single = here.loc[stay, "spouse_person_id"].isna().to_numpy(bool)
        marked = left.assign(out_of_domain_fertility=single)
        mothers = births.generate_events(marked, context)[1]
        found = sorted(here.loc[new, "parent_person_id"])
        assert found == mothers["parent_person_id"].tolist(), f"{year}: births"
        left = apply_di_entitlement(
            left, context, None, rates=rates, fra_schedule=lambda _: 840
        )
        left = apply_claiming(left, context, None, schedule=schedule)
        cells = ["person_id", "age", "di_award_year", "di_conversion_year"]
        cells += ["claim_age", "claimed", "claim_year"]
        one, other = (
            rows[cells].astype("Int64").set_index("person_id")
            for rows in (left, here.loc[stay].reset_index())
        )
        odd = one.fillna(-1).ne(other.fillna(-1)).any()
        assert not odd.any(), f"{year}: {', '.join(odd.index[odd])}"
        seen["births"] += len(new)
        seen["awards"] += int(one["di_award_year"].eq(year).sum())
        seen["claims"] += int(one["claim_year"].eq(year).sum())
        for person in sorted(set(now["person_id"]) - order.keys()):
            order[person] = len(order)
    return seen


def test_each_december_follows_from_the_one_before(script, loop):
    seen = each_december_follows(loop.slices, script, SEED)
    assert min(seen.values()) >= 4 and len(seen) == 3, seen


@pytest.mark.parametrize(
    ("rates", "message"),
    [
        ({"death": 0.002}, "the deaths"),
        ({"birth": 0.4}, "births"),
        ({"award": 0.1}, "di_award_year"),
    ],
)
def test_another_rate_makes_another_december(script, start, rates, message):
    run = steps.run_loop(start, SEED, script, steps.Rates(**rates), last=2027)
    with pytest.raises(AssertionError, match=message):
        each_december_follows(run.slices, script, SEED)


def test_the_change_at_70_stays_out_of_the_book(script, monkeypatch):
    """The loop turns a disability benefit into a retirement benefit.

    Few drawn people get there by 2034, so one is made 61 and disabled, and
    nobody drawn dies. The book is the same when the change comes at 67.
    """
    tables = draw_invented_frame(n_households=SMALL, seed=SEED)
    rows = tables["person"]
    row = np.flatnonzero((rows["A_SPOUSE"] == 0) & (rows["age"] >= 18))[0]
    rows["age"][row], rows["social_security_disability"][row] = 61, 9_000
    start, digests = start_.opening(tables, SEED, script), set()
    for age in (70, 67):
        monkeypatch.setattr(steps, "FULL_AGE_MONTHS", 12 * age)
        run = steps.run_loop(start, SEED, script, steps.Rates(death=0.0))
        last = run.slices[-1].set_index("person_id")
        person = last.loc[int(rows["person_id"][row])]
        assert person["di_conversion_year"] == 1963 + age
        assert person["claimed"] and not person["di_entitled"]
        given = start.book, run.slices, run.death_log, SEED, script
        digests.add(back.history(*given).digest())
    assert len(digests) == 1


def test_a_family_less_changes_the_luck_of_others(script, small):
    """The loop's random numbers go by a person's place among all numbers."""
    rest = set(script.people["person_id"]) - {111, 112}
    fewer = go(start_.only(script, rest), households=SMALL)
    one, other = (
        drawn_only(run.book.people, script).set_index("person_id")
        for run in (small, fewer)
    )
    there = drawn_only(small.start.first, script)["person_id"]
    one, other = one.loc[there], other.loc[there]
    past = ["birth_month", "sex", "weight"]
    luck = ["death_month", "award_month", "claim_age_months"]
    assert one[past].equals(other[past])
    assert not one[luck].equals(other[luck])


def test_the_gate_and_the_bare_loop_agree(script, small):
    """``run_gate`` adds its account and two columns, and changes nothing."""
    log = {}
    pairs = small.start.book.marriages[["person_id", "spouse_person_id"]]
    former = [tuple(pair) for pair in pairs.itertuples(index=False)]
    given = SEED, steps.Script(script), steps.Rates(), former, log
    bare = ProjectionEngine(steps.modules(*given)).project(
        small.start.first, end_year=2034, draw_index=SEED
    )
    for one, other in zip(small.loop.slices, bare.slices, strict=True):
        assert set(one) - set(other) <= {"entry_kind", "entry_year"}
        pd.testing.assert_frame_equal(one[list(other)], other)


def test_who_can_marry(script, start):
    """With a chance of 1, everybody who can marry finds somebody.

    For each year this finds again who could marry, from the rosters. The new
    couples are among them, and no two of the others could have married.
    """
    rates = steps.Rates(pairing=1.0, divorce=0.3)
    run = steps.run_loop(start, SEED, script, rates)
    hand = set(script.people["person_id"])
    book = start.book.marriages
    pairs = zip(book["person_id"], book["spouse_person_id"], strict=True)
    former = {frozenset(pair) for pair in pairs}
    both = ["parent_person_id", "second_parent_person_id"]
    seen = 0
    for before, now in zip(run.slices, run.slices[1:], strict=False):
        year = now["year"].iloc[0]
        rows = before[before["person_id"].isin(now["person_id"])]
        rows = rows.set_index("person_id")
        old, new = steps.couples(before), steps.couples(now)
        young = rows[year - rows["birth_year"] < 18]
        parents = {int(p) for c in both for p in young[c].dropna()}
        busy = {p for pair in old for p in pair} | parents | hand
        free = {
            p
            for p, row in rows.iterrows()
            if p not in busy
            and 19 <= year - row["birth_year"] <= 59
            and pd.isna(row["di_award_year"])
        }

        def near(one, other, rows=rows, former=former):
            kin = [
                {p, *rows.loc[p, both].dropna().astype(int)}
                for p in (one, other)
            ]
            family = kin[0] & kin[1]
            return bool(family) or frozenset((one, other)) in former

        wed = {pair for pair in new - old if not hand & set(pair)}
        assert all(set(pair) <= free for pair in wed)
        assert not any(near(*pair) for pair in wed)
        left = sorted(free - {p for pair in wed for p in pair})
        assert all(near(a, b) for a in left for b in left if a < b)
        former |= {frozenset(pair) for pair in wed}
        seen += len(wed)
    assert seen > 20


def test_the_line_of_those_who_marry(script):
    """The oldest takes the next one who is no relative."""
    people = {
        1003: (1990, None),
        1004: (1980, 1001),
        1005: (1980, 1001),
        1006: (1985, None),
        1007: (1991, 1006),
        1008: (2010, 1003),
        1009: (1964, None),
    }
    rows = pd.DataFrame(
        {
            "person_id": list(people),
            "birth_year": [born for born, _ in people.values()],
            "parent_person_id": pd.array(
                [parent for _, parent in people.values()], dtype="Int64"
            ),
            "second_parent_person_id": pd.array([None] * 7, dtype="Int64"),
            "di_award_year": pd.array([None] * 7, dtype="Int64"),
        }
    )
    marriage = steps.StandInMarriage(
        1, steps.Script(script), steps.Rates(pairing=1.0), [(1006, 1005)]
    )
    everybody = list(people)
    # 1003 has a child, 1008 is a child and 1009 is 60. 1004 and 1005 are
    # siblings, 1005 and 1006 were married, and 1007 is the child of 1006.
    assert marriage.weddings(rows, everybody, 2024) == [
        (1004, 1006),
        (1005, 1007),
    ]


def test_only_a_woman_with_a_partner_has_a_child(script, loop):
    hand, children = set(script.people["person_id"]), 0
    for before, now in zip(loop.slices, loop.slices[1:], strict=False):
        rows = now.set_index("person_id")
        for child in now[~now["person_id"].isin(before["person_id"])].index:
            row = now.loc[child]
            mother = rows.loc[row["parent_person_id"]]
            assert mother["sex"] == "female"
            assert mother["spouse_person_id"] == row["second_parent_person_id"]
            children += row["parent_person_id"] not in hand
    assert children > 0


def test_who_moves(script, start):
    """Each move of a drawn person has one of three causes."""
    rates = steps.Rates(pairing=0.5, divorce=0.2)
    run = steps.run_loop(start, SEED, script, rates)
    used, seen = set(), Counter()
    for before, now in zip(run.slices, run.slices[1:], strict=False):
        used |= set(before["household_id"])
        rows = now.set_index("person_id")
        was, home = before.set_index("person_id")["household_id"], {}
        for person, number in rows["household_id"].items():
            home[person] = number
        old, new = steps.couples(before), steps.couples(now)
        joins = {other: one for one, other in new - old}
        leaves = {b for a, b in old - new if a in home and b in home}
        drawn = set(drawn_only(now, script)["person_id"])
        moved = {p for p in drawn & set(was.index) if home[p] != was[p]}
        # Two people of one home can marry, and then nobody moves.
        assert drawn & leaves <= moved
        assert all(home[one] == home[other] for one, other in joins.items())
        for person in moved:
            if rows.at[person, "age"] < 18:
                pair = (
                    rows.at[person, "parent_person_id"],
                    rows.at[person, "second_parent_person_id"],
                )
                alive = [parent for parent in pair if parent in home]
                assert home[person] == home[alive[0]]
                seen["child"] += 1
            elif person in joins:
                assert home[person] == home[joins[person]]
                seen["wedding"] += 1
            else:
                mates = [p for p in home if home[p] == home[person]]
                grown = [p for p in mates if rows.at[p, "age"] >= 18]
                assert person in leaves and grown == [person]
                assert home[person] not in used
                seen["divorce"] += 1
    assert min(seen.values()) >= 3 and len(seen) == 3, seen


def context_of(frame, year, seed=SEED):
    people = sorted(int(person) for person in frame["person_id"])
    return PeriodContext(
        period_index=year - 2024,
        year=year,
        draw_index=seed,
        metadata={},
        rng_registry=DirectRNGStreams(seed, 10),
        person_ordinals={person: n for n, person in enumerate(people)},
    )


def test_a_womans_draw_is_the_models_own(script, start):
    first = start.first
    women = drawn_only(first, script).query("sex == 'female'")
    ids = women["person_id"].to_numpy(dtype=np.int64)
    context, able = context_of(first, 2025), set(ids[::2].tolist())
    found = steps.birth_draws(ids, context, able=able, due={62})
    own = steps.fertility(steps.Rates())._uniforms(ids, context)
    assert found[::2] == own[::2].tolist()
    assert set(found[1::2]) == {steps.NEVER}
    hers = steps.birth_draws(np.array([62, 82]), context, able=able, due={62})
    assert hers == [steps.ALWAYS, steps.NEVER]


def test_awards_in_three_groups_are_the_models_own(script, start):
    """The split leaves every drawn person's award as one call gives it."""
    rates = steps.Rates(award=0.3)
    tables = steps.disability_rates(rates, steps.award_chances(rates))
    full = {"rates": tables, "fra_schedule": lambda year: 840}
    frame = prepare_opening_di_state(start.first, **full)
    frame = frame.assign(age=frame["age"] + 1, year=2025)
    context, hand = context_of(frame, 2025), steps.Script(script)
    split = steps.awards(frame, context, None, script=hand, rates=rates)
    one = apply_di_entitlement(frame, context, None, **full)
    drawn = ~frame["person_id"].isin(script.people["person_id"])
    pd.testing.assert_frame_equal(split[drawn], one[drawn])
    assert (split.loc[drawn, "di_event"] == "award").sum() > 10
    assert split.loc[~drawn, "di_event"].ne("award").all()


def test_death_chances(script, start):
    rates, hand = steps.Rates(), steps.Script(script)
    first = start.first
    given = {"script": hand, "rates": rates}
    chance = steps.death_chance(first, context_of(first, 2025), **given)
    chance = pd.Series(chance, index=first["person_id"])
    assert chance[[41, 51]].tolist() == [1, 1]
    assert chance[[42, 61, 111]].tolist() == [0, 0, 0]
    row = drawn_only(first, script).iloc[0]
    want = 0.0002 * 1.08 ** row["age"]
    assert chance[row["person_id"]] == pytest.approx(want)
    tables = steps.disability_rates(rates, steps.award_chances(rates))
    base = tables.population_reference_death
    assert tables.death_attained / base == pytest.approx(3)
    ages = np.flatnonzero(tables.incidence[0])
    assert (ages.min(), ages.max()) == (25, 60)


def test_pay_by_year(script, whole):
    """The rule again, from the book's own dates.

    Who was 61 at the start gets a claim plan after the first year's pay, so
    a claim at 62 leaves the pay of 2025.
    """
    book, late, seen = whole.book, 0, Counter()
    people = drawn_only(book.people, script).set_index("person_id")
    pay = book.careers.set_index(["person_id", "year"])["earnings"]
    for person, year in pay.index[pay.index.get_level_values(1) > 2024]:
        if person not in people.index:
            continue
        row, earned = people.loc[person], pay[person, year]
        born, award = row["birth_month"] // 12, row["award_month"]
        plan = row["claim_age_months"]
        stops = not pd.isna(award) and year >= award // 12
        if pd.isna(award) or award // 12 > year:
            stops = not pd.isna(plan) and year >= born + plan // 12
        if stops and earned:
            assert (born, plan, year) == (1962, 744, 2025)
            late += 1
        elif stops:
            seen["stopped"] += 1
        elif year == born + 22:
            assert earned == start_.made_up_pay(SEED, person, year)
            seen["first"] += 1
        else:
            assert earned == round(pay[person, year - 1] * 1.04)
            seen["goes on"] += earned > 0
    assert min(seen.values()) > 5 and len(seen) == 3
    assert late <= 3


# From the loop to the book --------------------------------------------------


def test_the_book_takes_no_law(script, small, monkeypatch):
    def a_law():
        raise AssertionError("a law was read")

    monkeypatch.setattr(families, "todays_law", a_law)
    monkeypatch.setattr(families, "changed_law", a_law)
    assert go(script, households=SMALL).book.digest() == small.book.digest()


@pytest.fixture(scope="module")
def deadly(script, start):
    """The loop with 30 times the deaths."""
    run = steps.run_loop(start, SEED, script, steps.Rates(death=0.006))
    given = start.book, run.slices, run.death_log, SEED, script
    return run, back.history(*given)


def test_a_claim_in_the_last_year_of_a_life(script, deadly):
    """The book has it if the birthday comes first; the loop never has."""
    run, book = deadly
    back.gives_back(book, run.slices)
    people = drawn_only(book.people, script)
    claim = people["birth_month"] + people["claim_age_months"]
    death = people["death_month"]
    same = (claim // 12 == death // 12) & people["award_month"].isna()
    same &= death >= month(2025, 1)
    rows = people[(same & (claim < death)).fillna(False)]
    assert len(rows)
    for row in rows.itertuples():
        last = run.slices[row.death_month // 12 - 2025]
        there = last.set_index("person_id").loc[row.person_id]
        assert not there["claimed"]


def test_two_partners_who_die_in_one_year(deadly):
    """The first of the two deaths ends the marriage."""
    _, book = deadly
    died = book.people.set_index("person_id")["death_month"]
    ended = book.marriages[book.marriages["end_month"] >= month(2025, 1)]
    ended = ended[ended["ended"] == "death"]
    one = ended["person_id"].map(died)
    other = ended["spouse_person_id"].map(died)
    both = (one // 12 == other // 12) & (one != other)
    assert both.fillna(False).sum() >= 2
    first = pd.concat([one, other], axis=1).min(axis=1)
    assert ended["end_month"].eq(first).all()


def test_every_drawn_month_comes_from_the_hash(script, whole, deadly):
    """Its key is the kind of event, the year and the numbers."""
    seen = Counter()
    for book in (whole.book, deadly[1]):
        people = drawn_only(book.people, script)
        cells = ["person_id", "parent_person_id", "birth_month"]
        for person, mother, born in people[cells].itertuples(index=False):
            if born >= month(2025, 1):
                want = by_hash(SEED, "newborn", born // 12, mother) % 12
                assert born % 12 == want, person
                seen["newborn"] += 1
        for kind in ("death", "award"):
            dates = people.set_index("person_id")[f"{kind}_month"].dropna()
            for person, when in dates[dates >= month(2025, 1)].items():
                want = by_hash(SEED, kind, when // 12, person) % 12
                assert when % 12 == want, (kind, person)
                seen[kind] += 1
        marriages = drawn_only(book.marriages, script)
        for row in marriages.itertuples():
            pair = row.person_id, row.spouse_person_id
            dates = {"marriage": row.start_month}
            if row.ended == "divorce":
                dates["divorce"] = row.end_month
            for kind, when in dates.items():
                key = kind, when // 12, *sorted(pair)
                assert when % 12 == by_hash(SEED, *key) % 12, (kind, pair)
                seen[kind] += when >= month(2025, 1)
    assert min(seen.values()) >= 5 and len(seen) == 5, seen


def test_plans_and_claims_come_from_the_rosters(whole, script):
    """Also a plan for later than 2034, which no roster check sees."""
    last = whole.loop.slices[-1].set_index("person_id")
    plans = whole.book.people.set_index("person_id")["claim_age_months"]
    there = last["claim_age"].dropna()
    assert (plans.reindex(there.index) == 12 * there).all()
    later = there[there + last["birth_year"].reindex(there.index) > 2034]
    assert len(later) > 20
    for frame in whole.loop.slices:
        rows = frame[frame["claimed"] & frame["di_award_year"].isna()]
        year = rows["birth_year"] + rows["claim_age"]
        assert len(rows) and (rows["claim_year"] == year).all()


def test_the_counts_by_year_are_the_books(whole):
    book, found = whole.book, steps.by_year(whole.loop)
    people, m = book.people, book.marriages
    m = m[m["person_id"] < m["spouse_person_id"]]
    end = people["death_month"].fillna(month(2035, 1)) // 12
    claim = people["birth_month"] + people["claim_age_months"]
    claim = claim[people["award_month"].isna() & (claim // 12 < end)]
    for what, months in {
        "births": people["birth_month"],
        "deaths": people["death_month"],
        "weddings": m["start_month"],
        "divorces": m["end_month"][m["ended"] == "divorce"],
        "awards": people["award_month"],
        "claims": claim,
    }.items():
        years = (months.dropna() // 12).value_counts()
        want = [int(years.get(year, 0)) for year in found.index]
        assert found[what].tolist() == want, what


@pytest.mark.parametrize(
    ("fault", "message"),
    [
        ("a year", "a year is missing"),
        ("a death", "left without a death"),
        ("a ghost", "or died and stay"),
        ("a link", "a partner who doesn't name"),
        ("a couple", "other couples"),
        ("a person", "is alive, but not in the loop"),
        ("a wedding", r"the script has no marriage of \(61, 64\) in 2031"),
        ("a date", "the script has no death of 41 in 2025"),
    ],
)
def test_what_cannot_be_worked_out_stops(script, small, fault, message):
    opening, slices = small.start.book, list(small.loop.slices)
    log = dict(small.loop.death_log)
    if fault == "a year":
        del slices[3]
    elif fault == "a death":
        log[2025] = log[2025].iloc[:0]
    elif fault == "a ghost":
        log[2025] = pd.concat([log[2025], slices[1][["person_id"]][-1:]])
    elif fault == "a link":
        last = slices[-1].copy()
        row = last["person_id"] == steps.couples(last).pop()[0]
        last.loc[row, "spouse_person_id"] = pd.NA
        slices[-1] = last
    elif fault == "a couple":
        kept = ~opening.marriages["person_id"].isin([71, 72])
        opening = replace(
            opening, marriages=opening.marriages[kept].reset_index(drop=True)
        )
    elif fault == "a person":
        person = drawn_only(slices[0], script)["person_id"].iloc[0]
        slices = [frame[frame["person_id"] != person] for frame in slices]
    elif fault == "a wedding":
        rows = script.marriages["start_month"] < month(2031, 1)
        kept = script.marriages[rows].reset_index(drop=True)
        script = replace(script, marriages=kept)
    else:
        people = script.people.copy()
        people.loc[people["person_id"] == 41, "death_month"] = pd.NA
        script = replace(script, people=people)
    with pytest.raises(ValueError, match=message):
        back.history(opening, slices, log, SEED, script)


@pytest.mark.parametrize("seed", [1, 2, 3, 4])
def test_other_seeds(script, seed):
    run = go(script, seed)
    assert run.loop.result.projection.draw_index == seed
    start_.same_people(run.tables, run.start, script)
    steps.balances(run.loop)
    steps.lives_together(run.loop)
    back.gives_back(run.book, run.loop.slices)
    back.same_families(run.book, script)
    each_december_follows(run.loop.slices, script, seed)


def test_the_readme_names_every_stand_in_and_every_rate():
    """Each rate of the program is the one that the README's words give."""
    text = README.read_text().split("## The yearly loop")[1]
    for name in ("StandInMarriage", "StandInPay", "StandInHome"):
        assert f"`{name}`" in text, name
    rates = {
        "death": (0.0002, "0.0002 at birth"),
        "death_growth": (1.08, "8 percent more with every year of age"),
        "disabled_die_times": (3.0, "three times that for the disabled"),
        "divorce": (0.04, "a divorce for 4 percent of couples"),
        "pairing": (0.08, "8 percent of single people look for a partner"),
        "birth": (0.1, "10 percent at 20 to 40 with fewer than three"),
        "other_birth": (0.001, "otherwise 0.1 percent from 15 to 49"),
        "boys": (0.5, "half are boys"),
        "award": (0.015, "1.5 percent for those who are 25 to 60"),
        "pay_growth": (0.04, "then 4 percent a year more"),
    }
    values = {name: value for name, (value, _) in rates.items()}
    assert vars(steps.Rates()) == values
    for _, words in rates.values():
        assert words in text, words
    chances = ", ".join(str(n) for n in start_.CLAIM_AGES.values())
    assert chances.replace(", 5", " and 5") in text


def test_the_readme_says_what_would_surprise_a_reader(script, opened, whole):
    """Each of these sentences, with a case where seed 10 has one."""
    text = README.read_text().split("## The yearly loop")[1]
    people = drawn_only(whole.book.people, script).set_index("person_id")
    born, sex = people["birth_month"], people["sex"]
    m = drawn_only(whole.book.marriages, script)
    of_one_sex = m["person_id"].map(sex) == m["spouse_person_id"].map(sex)
    age = m["start_month"] - m["person_id"].map(born)
    late = people[people.index < 1001]
    claim = late["birth_month"] + late["claim_age_months"]
    status = whole.start.first.set_index("person_id")["marital_status"]
    raw = pd.DataFrame(opened[0]["person"]).set_index("person_id")
    apart = raw.index[raw["A_MARITL"].isin([3, 6]) & raw["age"].ge(18)]
    children = [
        start_.event_month(36, "newborn", year, 100_073)
        for year in (2031, 2032)
    ]
    for words, case in {
        "Sex plays no part": of_one_sex[m["start_month"] >= month(2025, 1)],
        "15 at a wedding in 2022": m["start_month"][age < 192] // 12 == 2022,
        "some had claimed before they died": claim < late["death_month"],
        "whom the table calls separated": status[apart] == "divorced",
        "less than nine months apart": np.array([np.diff(children)[0] < 9]),
    }.items():
        assert words in text, words
        assert case.any(), words
    assert (status[apart] == "divorced").all()
    for words in (
        "before its parents' wedding in the same year",
        "less than 16 years older than the child",
        "one plan for life",
        "Of her children only those count of whom she's the first parent",
        "do what the model has no step for yet",
        "Survivors' and dependents' benefits",
        "one family more or less changes the luck of others",
        "so that the birth is certain or impossible",
        "not before the year in which the younger one turned 19",
        "a month doesn't come from the year alone",
    ):
        assert words in text, words
