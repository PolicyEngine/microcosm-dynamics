"""The yearly run with its real steps, on invented people."""

from __future__ import annotations

from dataclasses import replace
from functools import partial
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest
from from_2024_figures import (
    InventedTables,
    listed_deaths,
    recovery_rates,
    todays_law,
)
from test_from_2024_start_invented import benefits, reader_rows

from populace_dynamics.engine.di_entitlement_rates import (
    load_di_entitlement_rates,
)
from populace_dynamics.from_2024.columns import AMOUNTS
from populace_dynamics.from_2024.deaths import death_step
from populace_dynamics.from_2024.families import (
    NUMBERS,
    near_full_age,
    worked_example,
)
from populace_dynamics.from_2024.in_payment import pay
from populace_dynamics.from_2024.runner import Projection, run
from populace_dynamics.from_2024.start_invented import (
    first_table,
    invented_start,
)
from populace_dynamics.from_2024.widowing import (
    mark_deaths,
    marriage_step,
    new_widow,
)
from populace_dynamics.from_2024.yearly_tables import YearlyTables
from populace_dynamics.open_population.errors import AccountingIdentityError

LAW = todays_law()
CONSTANT = """household_id birth_year sex weight earnings reports_disability
source_year two_benefits_possible support_clone_index""".split()
PERCENT = {2024: 2.0, 2025: 3.0, 2026: 5.0}
EVERY_TABLE = [
    (year, sex) for year in (2025, 2026, 2027) for sex in ("female", "male")
]


def project(first, *, deaths=None, **others) -> Projection:
    """A run with deaths from a list and nobody recovering, unless given."""
    usual = {
        "tables": InventedTables(PERCENT),
        "death_step": partial(listed_deaths, deaths=deaths or {}),
        "mark_deaths": mark_deaths,
        "marriage_step": marriage_step,
        "pay": pay,
        "new_widow": new_widow,
        "params": LAW,
        "di_rates": recovery_rates(),
        "seed": 0,
    }
    return run(first, **(usual | others))


def people(*names: str) -> pd.DataFrame:
    first = worked_example()
    numbers = [NUMBERS[name] for name in names]
    return first[first["person_id"].isin(numbers)].reset_index(drop=True)


def row(table: pd.DataFrame, name: str) -> pd.Series:
    return table.set_index("person_id").loc[NUMBERS[name]]


def test_the_year_of_a_death_shows_a_widow_with_his_number_and_record():
    hugo = NUMBERS["Hugo"]
    done = project(people("Hugo", "Hilda"), deaths={2026: [hugo]})
    assert row(done.tables[2025], "Hilda")["marital_status"] == "married"
    hilda = row(done.tables[2026], "Hilda")
    assert hugo not in set(done.tables[2026]["person_id"])
    assert hilda["marital_status"] == "widowed"
    assert pd.isna(hilda["spouse_person_id"])
    assert hilda["late_spouse_person_id"] == hugo
    assert hilda["partner_died_year"] == 2026
    assert hilda["survivor_outcome"] == "started"
    assert hilda["partner_birth_year"] == 1934
    assert hilda["partner_worker_type"] == "retired_worker"
    assert hilda["partner_claim_state"] == "paid"
    # 2,000 x 1.02 x 1.03, and x 1.05 a year later.
    assert hilda["partner_full_benefit"] == pytest.approx(2101.20)
    later = row(done.tables[2027], "Hilda")
    assert later["partner_full_benefit"] == pytest.approx(2206.26)
    # She is past full retirement age and has all of it, 402(e)(2)(A).
    assert hilda["monthly_survivors"] == pytest.approx(2101.20)
    assert later["monthly_survivors"] == pytest.approx(2206.26)
    assert [later["age"], later["year"], later["birth_year"]] == [
        69,
        2027,
        1958,
    ]


def test_a_recovery_reaches_the_wifes_row():
    done = project(
        people("Finn", "Frank", "Fay"), di_rates=recovery_rates(men=[50])
    )
    states = [
        row(done.tables[y], "Fay")["partner_claim_state"] for y in done.tables
    ]
    assert states == ["paid", "paid", "not_yet", "not_yet"]
    listed = done.changes[2026]
    # Finn, Frank and Fay: 400, 1,600 and 400, each x 1.02 x 1.03.
    assert listed["reason"].tolist() == [
        "worker_not_paid",
        "recovered",
        "worker_not_paid",
    ]
    assert listed["before"].tolist() == pytest.approx(
        [420.24, 1680.96, 420.24]
    )


def younger(first: pd.DataFrame, name: str, born: int, **cells):
    """These people, with another year of birth for one of them."""
    first = first.set_index("person_id")
    cells |= {"birth_year": born, "age": 2024 - born}
    for column, cell in cells.items():
        first.loc[NUMBERS[name], column] = cell
    return first.reset_index()


@pytest.mark.parametrize(
    ("born", "survivors", "outcomes"),
    [
        (1970, [0, 291.72, 0, 0], ["started", "waiting", "waiting"]),
        # At 60 she starts again: 1,434.069 x 71.5%.
        (1967, [0, 291.72, 0, 1025.36], ["started", "waiting", "started"]),
    ],
)
def test_a_disabled_widow_under_60_recovers(born, survivors, outcomes):
    """Her husband dies in 2025: (1,326 - 918) x 71.5%, 402(e)(1)(B)(ii).

    She has a disability benefit and reports no disability. In 2026 she
    recovers.
    """
    done = project(
        younger(people("Dora", "Dirk"), "Dora", born),
        deaths={2025: [NUMBERS["Dirk"]]},
        di_rates=recovery_rates(women=[2025 - born]),
    )
    rows = [row(table, "Dora") for table in done.tables.values()]
    paid = [cells["monthly_survivors"] for cells in rows]
    assert paid == pytest.approx(survivors, abs=0.0051)
    assert [cells["survivor_outcome"] for cells in rows[1:]] == outcomes


def test_a_widow_of_60_with_a_child_in_care():
    """Fay has 75 percent of 1,632, 402(q)(5)(D), and not 71.5."""
    done = project(
        younger(people("Finn", "Frank", "Fay"), "Fay", 1965),
        deaths={2025: [NUMBERS["Frank"]]},
    )
    rows = [row(table, "Fay") for table in done.tables.values()]
    paid = [cells["monthly_survivors"] for cells in rows]
    # x 1.03, and x 1.05 a year later.
    assert paid == pytest.approx([0, 1224, 1260.72, 1323.756])


def test_the_published_tables_fit():
    tables = YearlyTables.published(
        SimpleNamespace(wage_base={}, pe_us_revision="none")
    )
    done = project(people("Jo"), tables=tables)
    # The increases of December 2024, 2025 and 2026 were 2.5, 2.8 and 3.6
    # percent: 900 x 1.025 x 1.028, and x 1.036 a year later.
    paid = [row(t, "Jo")["monthly_retirement"] for t in done.tables.values()]
    assert paid == pytest.approx([900, 922.50, 948.33, 982.47], abs=0.005)


def test_the_deaths_step_has_the_runs_own_figures():
    """It comes with its figures bound, and could have others."""
    chances = {(year, sex): np.zeros(120) for year, sex in EVERY_TABLE}
    figures = {
        "tables": YearlyTables.invented(
            increase=PERCENT, death_probability=chances
        ),
        "rates": load_di_entitlement_rates(),
    }
    given = {"tables": figures["tables"], "di_rates": figures["rates"]}
    project(people("Jo"), death_step=partial(death_step, **figures), **given)
    for name, bound in figures.items():
        other = partial(death_step, **(figures | {name: replace(bound)}))
        with pytest.raises(ValueError, match=f"other {name}"):
            project(people("Jo"), death_step=other, **given)


def test_disabled_people_convert_in_the_year_of_full_retirement_age():
    done = project(near_full_age())
    years = done.tables[2027].set_index("person_id")["di_conversion_year"]
    assert years.tolist() == [2025, 2026, 2027, pd.NA]
    paid = {
        year: (table["monthly_retirement"] > 0).tolist()
        for year, table in done.tables.items()
    }
    assert paid == {
        2024: [False, False, False, False],
        2025: [True, False, False, False],
        2026: [True, True, False, False],
        2027: [True, True, True, False],
    }
    # 1,000 x 1.02 x 1.03 x 1.05 for each of them.
    total = done.tables[2027][AMOUNTS].sum(axis=1)
    assert total.tolist() == pytest.approx([1103.13] * 4)


def test_whoever_converted_before_the_start_stays_retired():
    first = near_full_age().iloc[:1].assign(age=67, birth_year=1957)
    first = first.assign(
        monthly_retirement=1000.0,
        monthly_disability=0.0,
        worker_type="retired_worker",
        di_entitled=False,
        di_conversion_year=2024,
    ).astype({"di_conversion_year": "Int64"})
    done = project(first)
    last = done.tables[2027].iloc[0]
    assert last["di_conversion_year"] == 2024
    assert last["monthly_retirement"] == pytest.approx(1103.13)
    assert all(changes.empty for changes in done.changes.values())


@pytest.fixture(scope="module")
def crowd() -> pd.DataFrame:
    """Some 200 invented people, without homes of disabled workers.

    With them, one more person changes the chances of the others.
    """
    first = invented_start(80, 3, LAW)[0]
    homes = first.loc[first["monthly_disability"] > 0, "household_id"]
    kept = ~first["household_id"].isin(homes)
    return first[kept].reset_index(drop=True)


@pytest.fixture(scope="module")
def drawn() -> dict:
    """Deaths that are drawn, with one chance in ten or so for everybody."""
    tables = YearlyTables.invented(
        increase=PERCENT,
        death_probability=dict.fromkeys(EVERY_TABLE, np.full(120, 0.1)),
    )
    rates = load_di_entitlement_rates()
    step = partial(death_step, tables=tables, rates=rates)
    return {"tables": tables, "di_rates": rates, "death_step": step}


def same(one: Projection, other: Projection) -> bool:
    """The same people with the same cells in the years both have."""
    return all(
        one.tables[year].equals(other.tables[year])
        for year in one.tables.keys() & other.tables.keys()
    )


def test_seeds_and_a_shorter_run(crowd, drawn):
    done = project(crowd, **drawn, seed=5)
    sizes = [len(table) for table in done.tables.values()]
    assert sizes[0] > sizes[1] > sizes[2] > sizes[3]
    assert same(done, project(crowd, **drawn, seed=5))
    assert not same(done, project(crowd, **drawn, seed=6))
    short = project(crowd, **drawn, seed=5, last=2026)
    assert list(short.tables) == [2024, 2025, 2026]
    assert list(short.changes) == [2025, 2026]
    assert same(short, done)


def test_one_more_person_and_another_order_change_nobody(crowd, drawn):
    done = project(crowd, **drawn)
    links = crowd[["spouse_person_id", "care_child_person_id"]]
    single = crowd[links.isna().all(axis=1) & (crowd["age"] > 20)]
    more = single.iloc[:1].assign(person_id=999_999, household_id=999_999)
    joined = pd.concat([more, crowd], ignore_index=True)
    wider = project(joined, **drawn)
    assert 999_999 in set(wider.tables[2024]["person_id"])
    for year, table in wider.tables.items():
        wider.tables[year] = table[table["person_id"] != 999_999]
    assert same(done, wider)
    turned = crowd.sample(frac=1, random_state=4)
    assert same(done, project(turned, **drawn))


@pytest.mark.filterwarnings("ignore:.*expected deaths:RuntimeWarning")
def test_the_invented_file_with_the_published_figures():
    """Everybody lives on or is logged as dead, and nobody else changes."""
    tables = YearlyTables.published(
        SimpleNamespace(wage_base={}, pe_us_revision="none")
    )
    rates, deaths = load_di_entitlement_rates(), {}
    done = project(
        invented_start(400, 11, LAW)[0],
        tables=tables,
        di_rates=rates,
        death_step=partial(
            death_step, tables=tables, rates=rates, death_log=deaths
        ),
        seed=2,
    )
    reasons = set()
    for year, rise in ((2025, 0.025), (2026, 0.028), (2027, 0.036)):
        last, now = (
            done.tables[y].set_index("person_id") for y in (year - 1, year)
        )
        dead = set(deaths[year]["person_id"])
        assert dead and dead == set(last.index) - set(now.index)
        assert set(now.index) < set(last.index)
        last = last.loc[now.index]
        pd.testing.assert_frame_equal(now[CONSTANT], last[CONSTANT])
        assert (now["age"] == last["age"] + 1).all()
        assert now.dtypes.equals(last.dtypes)
        changes = done.changes[year]
        reasons |= set(changes["reason"])
        for name in AMOUNTS:
            kind = changes["kind"] == name.removeprefix("monthly_")
            listed = now.index.isin(changes.loc[kind, "person_id"])
            raised = last[name] * (1 + rise)
            assert ((now[name] - raised).abs() < 1e-6).tolist() == (
                ~listed
            ).tolist()
    assert "widowed" in reasons


def from_file(*rows: dict, claim: str = "62") -> pd.DataFrame:
    """The first table from people as the file's reader gives them."""
    persons = reader_rows(*rows)
    return first_table(persons, benefits(persons, claim), LAW.fra_months)[0]


#: The increases of December 2024, 2025 and 2026.
ANNOUNCED = InventedTables({2024: 2.5, 2025: 2.8, 2026: 3.6})
#: Born in 1960, claimed at 62 on 2,000 and earned 40,000 in 2024: of 16,800
#: a year 7,960 is left.
WORKER = {"age": 64, "retirement": 7960 / 12, "pay": 40_250.0, "code": 1}


def paid(done: Projection, person: int, kind: str) -> list[float]:
    tables = (t.set_index("person_id") for t in done.tables.values())
    return [table.loc[person, f"monthly_{kind}"] for table in tables]


def test_the_earnings_tests_cut_stays_and_no_full_benefit_comes_of_it():
    first = from_file(
        WORKER | {"spouse": 2}, {"age": 69, "code": 1, "spouse": 1}
    )
    done = project(first, tables=ANNOUNCED)
    assert paid(done, 1, "retirement") == pytest.approx(
        [663.33, 679.92, 698.95, 724.12], abs=0.0051
    )
    # By law her widower has 82.5 percent of 2,050, or 1,691.25.
    widowed = project(first, tables=ANNOUNCED, deaths={2025: [1]})
    husband = widowed.tables[2025].set_index("person_id").loc[2]
    assert husband["monthly_survivors"] == 0
    assert husband["survivor_outcome"] == "no_full_benefit"
    counts = widowed.left_out.set_index(["line", "year"])["people"]
    assert counts["survivors, no_full_benefit", 2025] == 1


#: 900 a month on his father's record, beside a wife with 350 of her own.
SON = {"age": 55, "disability": 900.0, "why": (2, 6), "code": 1, "spouse": 2}
WIFE = {"age": 64, "retirement": 350.0, "code": 1, "spouse": 1}


def test_a_disabled_sons_wife_gets_nothing_from_his_fathers_record():
    done = project(from_file(SON, WIFE), tables=ANNOUNCED, deaths={2025: [1]})
    son = done.tables[2024].set_index("person_id").loc[1]
    assert [son["worker_type"], son["family_role"]] == ["none", "adult_child"]
    assert paid(done, 2, "survivors") == [0, 0, 0, 0]
    assert paid(done, 2, "retirement")[1] == pytest.approx(358.75)
    wife = done.tables[2025].set_index("person_id").loc[2]
    assert wife["survivor_outcome"] == "partner_not_paid"


def test_a_married_disabled_son_near_60_stops_the_run():
    with pytest.raises(ValueError, match="a married adult child.*: 1 row"):
        project(from_file(SON | {"age": 58}, WIFE), death_step=None)


def test_a_claim_at_full_retirement_age_gives_the_widow_all_of_it():
    """Born in 1957, claimed at 66 and 6 months: 2,000 x 1.025 x 0.715."""
    first = from_file(
        {"age": 67, "retirement": 2000.0, "code": 1, "spouse": 2},
        {"age": 59, "code": 1, "spouse": 1},
        claim="66_at_fra",
    )
    done = project(first, tables=ANNOUNCED, deaths={2025: [1]})
    assert paid(done, 2, "survivors")[1] == pytest.approx(1465.75)


def test_a_converted_benefit_beside_a_cut_one_passes_the_checks():
    """The test doesn't cut a disability benefit, converted in 2025 or not."""
    row = {"disability": 1000.0, "survivors": 100.0, "pay": 90_000.0}
    first = from_file(
        {"age": 66, "code": 4} | row, {"age": 67, "code": 4} | row
    )
    assert first["cut_by_earnings_test"].tolist() == [True, True]
    done = project(first, tables=ANNOUNCED)
    last = done.tables[2027]
    assert last["worker_type"].tolist() == ["retired_worker"] * 2
    assert last["full_benefit"].notna().all()


@pytest.mark.parametrize(
    ("percent", "left"),
    [(0.028, None), (0.0999, None), (0, 2000), (2.8, 2056)],
)
def test_an_increase_given_as_a_fraction_stops_it(percent, left):
    tables = InventedTables({**PERCENT, 2024: percent})
    jo = people("Jo").assign(
        monthly_retirement=2000.0, full_benefit=2000 / 0.9
    )
    if left is None:
        with pytest.raises(ValueError, match="December 2024.*fraction"):
            project(jo, tables=tables, death_step=None)
        return
    done = project(jo, tables=tables)
    jo = row(done.tables[2025], "Jo")
    assert jo["monthly_retirement"] == pytest.approx(left)


def test_the_starting_stocks_counts_are_printed_and_kept(capsys):
    first, dropped, limits = invented_start(80, 3, LAW)
    done = project(first, links_dropped=dropped, stock_limits=limits)
    printed = capsys.readouterr().out
    lines = printed.split("limits, for 2024:\n")[1].strip().splitlines()
    assert len(lines) == len(limits)
    kept = done.left_out.set_index("line")
    for line, (name, count) in zip(lines, limits.items(), strict=True):
        assert line.startswith(f"- {name}: ")
        assert kept.loc[name, "year"] == 2024
        if count.rows is None:
            assert line.endswith(": can't be counted")
            assert kept.loc[name, ["people", "weight"]].isna().all()
        else:
            assert f": {count.rows:,} people, " in line
            assert line.endswith(f"weight {count.weight:,.2f}")
            assert kept.loc[name, "people"] == count.rows
            assert kept.loc[name, "weight"] == count.weight
    assert any(count.rows is None for count in limits.values())
    assert any(count.rows for count in limits.values())
    # Without them the tables are the same.
    assert same(done, project(first))


def test_made_up_figures_are_named(capsys):
    chances = {(year, sex): np.zeros(120) for year, sex in EVERY_TABLE}
    tables = YearlyTables.invented(increase=PERCENT, death_probability=chances)
    done = project(people("Jo"), tables=tables)
    printed = capsys.readouterr().out
    assert "- increase, 2024, 2025, 2026: invented (invented)" in printed
    assert "- death_rate, 2025 female" in printed
    assert done.figures["standing"].tolist() == ["invented", "invented"]

    published = YearlyTables.published(
        SimpleNamespace(wage_base={}, pe_us_revision="none")
    )
    done = project(people("Jo"), tables=published)
    assert "2026: Social Security Administration" in capsys.readouterr().out
    standing = done.figures.set_index("series")["standing"]
    assert "announced" in set(standing["increase"])
    assert "invented" not in set(done.figures["standing"])

    done = project(people("Jo"))
    assert set(done.figures["source"]) == {"not given"}


@pytest.mark.parametrize("last", [2026, 2027])
def test_it_asks_for_these_figures_and_nothing_else(last):
    tables = InventedTables(PERCENT)
    project(people("Jo"), tables=tables, last=last)
    years = range(2025, last + 1)
    assert tables.asked == {(year - 1,) for year in years} | {
        (year, age, sex)
        for year in years
        for age in range(120)
        for sex in ("female", "male")
    }


def wrong_chance(wrong):
    def chance(year, age, sex):
        if (year, age, sex) == (2027, 119, "male"):
            if wrong is None:
                raise LookupError("no chance")
            return wrong
        return 0.0

    return chance


@pytest.mark.parametrize(
    ("percent", "chance", "error"),
    [
        ({2024: 2.0, 2025: 3.0}, 0.0, "2026"),
        ({**PERCENT, 2026: 20.1}, 0.0, "increase"),
        ({**PERCENT, 2024: -0.1}, 0.0, "increase"),
        ({**PERCENT, 2025: np.nan}, 0.0, "increase"),
        (PERCENT, None, "no chance"),
        (PERCENT, 1.01, "2027, 119, male"),
        (PERCENT, -0.01, "2027, 119, male"),
        (PERCENT, np.nan, "2027, 119, male"),
    ],
)
def test_wrong_figures_stop_it_before_the_first_year(percent, chance, error):
    tables = InventedTables(percent, wrong_chance(chance))
    with pytest.raises((LookupError, ValueError), match=error):
        project(people("Jo"), tables=tables, death_step=None)


def test_the_largest_increase_and_chance_are_allowed():
    tables = InventedTables({**PERCENT, 2026: 20.0}, lambda *_: 1.0)
    done = project(people("Jo"), tables=tables)
    # 900 x 1.02 x 1.03 x 1.2
    paid = row(done.tables[2027], "Jo")["monthly_retirement"]
    assert paid == pytest.approx(1134.648)


def test_a_wrong_first_table_stops_it_before_the_first_year():
    jo = people("Jo")
    for wrong, error in (
        (jo.assign(claim_state="not_yet"), "claim_state"),
        (jo.assign(year=2023, age=78), "year"),
        (near_full_age().assign(birth_year=1957, age=67), "FRA"),
    ):
        with pytest.raises(ValueError, match=error):
            project(wrong, death_step=None)


@pytest.fixture
def adult_child() -> pd.DataFrame:
    """Hugo's wife, 57, has 100 a month on a living parent's record."""
    couple = people("Hugo", "Hilda").set_index("person_id")
    for column, cell in {
        "birth_year": 1967,
        "age": 57,
        "family_role": "adult_child",
        "monthly_dependents": 100.0,
    }.items():
        couple.loc[NUMBERS["Hilda"], column] = cell
    return couple


@pytest.mark.parametrize("age", [57, 60, 68])
def test_a_married_adult_child_near_60_is_refused(adult_child, age):
    """As a widow she could have two amounts, and the law pays only one."""
    hilda = NUMBERS["Hilda"]
    adult_child.loc[hilda, ["age", "birth_year"]] = age, 2024 - age
    with pytest.raises(ValueError, match="a married adult child.*: 1 row"):
        project(adult_child.reset_index(), death_step=None)


@pytest.mark.parametrize(("age", "refused"), [(47, True), (46, False)])
def test_a_disabled_adult_child_near_50_is_refused(adult_child, age, refused):
    """With a disability benefit a survivor's benefit can start at 50."""
    own = {
        "monthly_disability": 900.0,
        "full_benefit": 900.0,
        "claim_factor": 1.0,
        "claim_state": "paid",
        "worker_type": "disabled_worker",
        "di_entitled": True,
    }
    first = younger(adult_child.reset_index(), "Hilda", 2024 - age, **own)
    if refused:
        with pytest.raises(ValueError, match="a married adult child.*: 1 row"):
            project(first, death_step=None)
    else:
        project(first)


@pytest.mark.parametrize(
    ("cells", "last"),
    [
        ({}, 2026),
        ({"age": 56, "birth_year": 1968}, 2027),
        ({"monthly_dependents": 0.0, "monthly_survivors": 100.0}, 2027),
        ({"family_role": "adult"}, 2027),
    ],
)
def test_who_cannot_have_two_amounts_is_let_in(adult_child, cells, last):
    """Too young to the end, no living parent's amount, or no child."""
    for column, cell in cells.items():
        adult_child.loc[NUMBERS["Hilda"], column] = cell
    project(adult_child.reset_index(), last=last)


def test_an_adult_child_who_isnt_married_is_let_in(adult_child):
    single = adult_child.assign(marital_status="divorced")
    single.loc[:, "spouse_person_id"] = pd.NA
    done = project(single.reset_index())
    # 100 x 1.02 x 1.03 x 1.05
    paid = row(done.tables[2027], "Hilda")["monthly_dependents"]
    assert paid == pytest.approx(110.313)


def test_each_step_gets_its_figures():
    seen = []

    def marries(*args, death_rate, partner_age_gap):
        year = args[1].year
        seen.append((death_rate(year, 79, "male"), partner_age_gap))
        return marriage_step(
            *args, death_rate=death_rate, partner_age_gap=partner_age_gap
        )

    def pays(*args, increase, new_widow, changes):
        assert new_widow(None) is LAW
        seen.append(increase(args[1].year - 1))
        with pytest.raises(KeyError):
            increase(2027)
        return pay(
            *args, increase=increase, new_widow=new_widow, changes=changes
        )

    tables = InventedTables(PERCENT, lambda year, age, sex: age / 1000)
    project(
        people("Jo"),
        tables=tables,
        marriage_step=marries,
        new_widow=lambda row, *, params: params,
        pay=pays,
        partner_age_gap=3,
    )
    assert seen == [(0.079, 3), 0.02, (0.079, 3), 0.03, (0.079, 3), 0.05]


def no_marks(before, survivors, year):
    return survivors


def marks_everybody(before, survivors, year):
    return survivors.assign(partner_died_year=year).astype(
        {"partner_died_year": "Int64"}
    )


def marks_and_loses(before, survivors, year):
    return mark_deaths(before, survivors, year).iloc[1:]


@pytest.mark.parametrize("marks", [no_marks, marks_everybody])
def test_a_partners_death_and_its_mark_go_together(marks):
    deaths = {2026: [NUMBERS["Hugo"]]}
    with pytest.raises(ValueError, match="mark"):
        project(people("Hugo", "Hilda"), deaths=deaths, mark_deaths=marks)


def test_the_marks_lose_nobody():
    with pytest.raises(ValueError, match="mark"):
        project(people("Jo", "Leo"), mark_deaths=marks_and_loses)


def spoiled(change, year=2027):
    """``pay``, with its table changed in one year."""

    def pays(frame, context, rng, **figures):
        out = pay(frame, context, rng, **figures)
        return change(out) if context.year == year else out

    return pays


@pytest.mark.parametrize(
    ("change", "error"),
    [
        (lambda t: t.iloc[1:], "IDs"),
        (lambda t: pd.concat([t, t.assign(person_id=99)]), "IDs"),
        (lambda t: t.assign(weight=2.0), "weights"),
    ],
)
def test_a_step_that_changes_the_people_stops_it(change, error):
    with pytest.raises(AccountingIdentityError, match=error):
        project(people("Jo", "Lena"), pay=spoiled(change))


@pytest.mark.parametrize("year", [2025, 2026, 2027])
def test_every_years_table_and_amounts_are_checked(year):
    wrong_code = spoiled(lambda t: t.assign(claim_state="x"), year)
    with pytest.raises(ValueError, match="claim_state"):
        project(people("Jo", "Lena"), pay=wrong_code)
    more = spoiled(lambda t: t.assign(monthly_survivors=500.0), year)
    with pytest.raises(ValueError, match="survivors: changed and not listed"):
        project(people("Jo", "Lena"), pay=more)


@pytest.mark.parametrize(
    "change",
    [
        lambda rows: rows.iloc[1:],
        lambda rows: rows.assign(year=2024),
        lambda rows: pd.concat([rows, rows.assign(person_id=99)]),
    ],
)
def test_a_marriage_result_for_other_people_or_years_stops_it(change):
    def marries(*args, **figures):
        result = marriage_step(*args, **figures)
        return type(result)(change(result.sim_years), result.births)

    with pytest.raises(ValueError, match="marriage"):
        project(people("Jo", "Lena"), marriage_step=marries)


def test_the_marriage_results_rows_can_come_in_any_order():
    def marries(*args, **figures):
        result = marriage_step(*args, **figures)
        return type(result)(result.sim_years[::-1], result.births)

    deaths = {2026: [NUMBERS["Hugo"]]}
    several = people("Hugo", "Hilda", "Jo", "Lena")
    assert same(
        project(several, deaths=deaths),
        project(several, deaths=deaths, marriage_step=marries),
    )


def test_a_recovery_after_a_fathers_death_ends_his_childs_amount():
    """As the printed list says. Nothing in the table names the father."""
    home = people("Finn", "Frank", "Dora").set_index("person_id")
    father, aunt = NUMBERS["Frank"], NUMBERS["Dora"]
    home["household_id"] = 4
    home.loc[:, "spouse_person_id"] = pd.NA
    home.loc[[father, aunt], "marital_status"] = "never_married"
    done = project(
        home.reset_index(),
        deaths={2025: [father]},
        di_rates=recovery_rates(women=[62]),
    )
    paid = [
        row(done.tables[y], "Finn")["monthly_dependents"] for y in done.tables
    ]
    assert paid == pytest.approx([400, 408, 0, 0])
    counts = done.left_out.set_index(["line", "year"])["people"]
    lost = counts["children whose home lost a paid worker"]
    assert lost.tolist() == [0, 1, 0, 0]


@pytest.mark.parametrize(
    ("mother", "later"), [(True, [105.06, 110.313]), (False, [0, 0])]
)
def test_an_adult_child_who_recovers_can_keep_the_amount(mother, later):
    """As the printed list says: it goes by who else at home is paid."""
    home = people("Dora", "Jo").set_index("person_id")
    child, other = NUMBERS["Dora"], NUMBERS["Jo"]
    home["household_id"] = [3, 3 if mother else 9]
    home.loc[:, "spouse_person_id"] = pd.NA
    home.loc[child, "marital_status"] = "never_married"
    home.loc[child, "family_role"] = "adult_child"
    home.loc[child, "monthly_dependents"] = 100.0
    assert home.loc[other, "monthly_retirement"] == 900
    done = project(home.reset_index(), di_rates=recovery_rates(women=[62]))
    rows = [row(table, "Dora") for table in done.tables.values()]
    own = [cells["monthly_disability"] for cells in rows]
    assert own == pytest.approx([900, 918, 0, 0])
    paid = [cells["monthly_dependents"] for cells in rows]
    assert paid == pytest.approx([100, 102, *later])


def test_a_death_on_a_separated_husbands_row_reaches_nobody():
    """As the printed list says: no link leads from Ines to Ivo."""
    done = project(people("Ines", "Ivo"), deaths={2025: [NUMBERS["Ivo"]]})
    rows = [row(table, "Ines") for table in done.tables.values()]
    assert {cells["marital_status"] for cells in rows} == {"married"}
    # 650 x 1.02 x 1.03 x 1.05
    paid = [cells["monthly_dependents"] for cells in rows]
    assert paid == pytest.approx([650, 663, 682.89, 717.0345])


@pytest.mark.filterwarnings("ignore:.*expected deaths:RuntimeWarning")
def test_a_disabled_person_moves_the_chances_of_lower_numbers():
    """The others of the age and sex have what the table leaves over."""
    tables = YearlyTables.invented(
        increase=PERCENT,
        death_probability=dict.fromkeys(EVERY_TABLE, np.full(120, 0.3)),
    )
    rates = load_di_entitlement_rates()
    given = {
        "tables": tables,
        "di_rates": rates,
        "death_step": partial(death_step, tables=tables, rates=rates),
    }
    mary = near_full_age().iloc[:1]
    well = mary.assign(
        monthly_disability=0.0,
        full_benefit=np.nan,
        claim_factor=np.nan,
        claim_state="not_yet",
        worker_type="none",
        di_entitled=False,
    )
    several = pd.concat([well] * 200, ignore_index=True)
    several["person_id"] = several["household_id"] = range(1, 201)
    # She weighs as much as all of them, and her chance is another.
    last = mary.assign(person_id=201, household_id=201, weight=200.0)
    alone = project(several, **given).tables[2025]
    more = project(pd.concat([several, last]), **given).tables[2025]
    assert (more["person_id"] <= 200).sum() != len(alone)


@pytest.mark.parametrize(
    ("reports", "counted"), [(False, [0, 0, 1, 1]), (True, [0, 0, 0, 0])]
)
def test_a_disability_shows_that_a_widow_isnt_too_young(reports, counted):
    """Dora, 55 to 58, has a disability benefit and recovers in 2026.

    The file has 100 for her as a widow, so that goes on. From then on only
    her own report can show a disability.
    """
    widow = {"monthly_survivors": 100.0, "family_role": "adult"}
    widow["reports_disability"] = reports
    first = younger(people("Dora"), "Dora", 1969, **widow)
    first["marital_status"], first["spouse_person_id"] = "widowed", pd.NA
    first["spouse_person_id"] = first["spouse_person_id"].astype("Int64")
    done = project(first, di_rates=recovery_rates(women=[56]))
    counts = done.left_out.set_index(["line", "year"])["people"]
    too_young = counts["survivors' amounts of adults too young"]
    assert too_young.tolist() == counted


def test_what_the_run_leaves_out_is_counted_and_printed(capsys):
    numbers = NUMBERS | {"Mary": 101, "Mike": 102, "Nora": 103, "Neil": 104}
    usual = """Finn Frank Fay Gail Gwen Gus Gabe Hugo Hilda Ines Ivo Jo Edna
    Edgar Lena Leo Wilma Walt""".split()
    others = near_full_age().assign(person_id=range(101, 105))
    others["household_id"] = others["person_id"]
    first = pd.concat([people(*usual).assign(weight=10.0), others])
    first = first.set_index("person_id")

    def put(name, **cells):
        for column, cell in cells.items():
            first.loc[numbers[name], column] = cell

    # Jo's amounts, 900 and 400, are from 2022. So is Gabe's of 900, which
    # ends when he is 18, in 2025.
    put("Jo", source_year=2022)
    put("Gabe", source_year=2022)
    # Three adults under 60: Lena, no longer disabled, has 800 as a survivor
    # and 30 as a dependent. Frank, disabled and 49, has 60 as a survivor. Fay
    # has 400, only as a dependent. Gail's family has 900 each, as survivors,
    # but she is a carer and the others are children.
    put("Lena", age=59, birth_year=1965, reports_disability=False)
    put("Lena", monthly_dependents=30.0)
    put("Frank", monthly_survivors=60.0, family_role="adult")
    put("Frank", reports_disability=True)
    put("Fay", family_role="adult", care_child_person_id=pd.NA)
    put("Fay", care_record=None)
    # Leo, 16, has 50 on his own record.
    put("Leo", age=16, birth_year=2008, di_entitled=True)
    put("Leo", monthly_disability=50.0, worker_type="disabled_worker")
    put("Leo", full_benefit=50.0, claim_factor=1.0, claim_state="paid")
    # Mary, divorced and at Hugo's, has 100 on a living former husband's
    # record. Mike has two worker amounts, and 10 as a survivor. So had
    # Edgar, and 1,300 is left.
    put("Mary", household_id=6, monthly_dependents=100.0, family_role="adult")
    put("Mike", monthly_retirement=200.0, worker_type="two_worker_amounts")
    put("Mike", full_benefit=np.nan, claim_factor=np.nan)
    put("Mike", monthly_survivors=10.0, family_role="adult")
    put("Edgar", worker_type="two_worker_amounts")
    put("Edgar", full_benefit=np.nan, claim_factor=np.nan)
    # Nora and Neil never married. Both are dependents, with 5 and 20. Neil
    # lives with Finn and has 70 as a survivor, too.
    put("Nora", marital_status="never_married", family_role="adult_child")
    put("Nora", monthly_dependents=5.0)
    put("Neil", marital_status="never_married", family_role="adult_child")
    put("Neil", household_id=4, monthly_dependents=20.0)
    put("Neil", monthly_survivors=70.0)

    class Marriage:
        """A step can be an object, too."""

        __call__ = staticmethod(marriage_step)

    done = project(
        first.reset_index(),
        marriage_step=Marriage(),
        # Ines, 650 as a dependent, loses the husband who isn't linked.
        tables=InventedTables(
            dict.fromkeys(PERCENT, 0.0),
            lambda *cell: float(cell == (2026, 79, "male")),
        ),
        # Finn loses his mother, who isn't paid on her own record, and then
        # his father, who is. Wilma is 59 when Walt dies, and Edgar's full
        # benefit isn't known.
        deaths={
            2025: [NUMBERS[n] for n in ("Hugo", "Fay", "Walt", "Edgar")],
            2026: [NUMBERS["Frank"]],
        },
        links_dropped=2,
    )
    got = done.left_out.fillna(-1).set_index(["line", "year"])
    expected = {
        ("amounts from a source year before 2024", 2024): (2, 20, 22000),
        ("amounts from a source year before 2024", 2026): (1, 10, 13000),
        ("survivors, waiting", 2024): (0, 0, 0),
        ("survivors, waiting", 2025): (1, 10, 0),
        ("survivors, waiting", 2026): (0, 0, 0),
        ("survivors, partner_not_paid", 2025): (1, 10, 600),
        ("survivors, partner_not_paid", 2026): (0, 0, 0),
        ("survivors, no_full_benefit", 2024): (0, 0, 0),
        ("survivors, no_full_benefit", 2027): (1, 10, 0),
        ("survivors, no_link", 2025): (0, 0, 0),
        ("survivors, no_link", 2026): (1, 10, 6500),
        ("survivors with a child in care, record unknown", 2026): (0, 0, 0),
        ("paid as a survivor and as a dependent at once", 2024): (2, 11, 8390),
        ("divorced, on a living former spouse's record", 2026): (1, 1, 100),
        ("children whose home lost a paid worker", 2025): (0, 0, 0),
        ("children whose home lost a paid worker", 2026): (2, 11, 4020),
        ("children whose home lost a paid worker", 2027): (2, 11, 4020),
        ("own amounts under 18", 2025): (1, 10, 500),
        ("own amounts under 18", 2026): (0, 0, 0),
        ("survivors' amounts of adult children", 2026): (1, 1, 70),
        ("survivors' amounts of adults too young", 2024): (2, 20, 8600),
        ("survivors' amounts of adults too young", 2025): (0, 0, 0),
        ("dependents' amounts of adults under 62", 2024): (2, 20, 4300),
        ("dependents' amounts of adults under 62", 2026): (1, 10, 300),
        ("dependents' amounts of adults under 62", 2027): (0, 0, 0),
        ("two worker amounts", 2024): (2, 11, 14200),
        ("two worker amounts", 2026): (1, 1, 1200),
        ("links dropped at the start", 2024): (4, -1, -1),
    }
    for key, (number, weight, dollars) in expected.items():
        assert got.loc[key].tolist() == [number, weight, dollars], key
    # The list is printed in lines, so a line's end can be inside a phrase.
    printed = " ".join(capsys.readouterr().out.split())
    assert set(done.left_out["line"]) == {line for line, _ in expected}
    for line in done.left_out["line"]:
        assert line in printed
    for step in ("in_payment.pay", "widowing.mark_deaths", "Marriage"):
        assert step in printed
    assert "widowing.new_widow" in printed
    assert "from_2024_figures.listed_deaths" in printed
    for words in (
        "Nobody claims a worker's, a spouse's or a child's benefit",
        "for each year in which somebody goes on earning",
        "July",
        "The family maximum isn't worked out",
        "sum at a death",
        "partway through the source year",
        "Pub. L. 118-273",
        "loses the dependent's amount at the worker's death",
        "in the first year, from 60 on, in which it pays more",
        "pupils",
        "18 doesn't end then",
        "unless a recovery at home ends it",
        "A recovery at home ends",
        "nothing shows that a parent died",
        "several times as much where the family maximum",
        "can keep a dependent's amount too long",
        "a disabled widow or widower under 60",
        "ends if it started in the run",
        "from 50 on without a disability benefit of their own",
        "With a disability benefit of their own that is from 50 on",
        "gets at least three quarters of the full benefit",
        "The file doesn't name parents: the child is taken for the late",
        "When the care ends, the three quarters stay",
        "the cut for age is worked out again at 62",
        "by age, sex and disability benefits alone",
        "not an older disabled one",
        "keeps the whole amount",
        "added whole",
        "Only a survivor's benefit that started in the run",
        "When a disability benefit becomes a retirement benefit",
        "1,928.75 in all",
        "would give 1,857.50",
        "no cut at all, 2,000",
        "a full benefit goes down to a multiple of 10 cents",
        "a payment goes down to a whole dollar",
        "the waiting period of disabled widows and widowers",
        "benefit for November, which is paid in December, isn't in that",
        "Those of recovery are at the level of 2008",
        "only the larger of two amounts",
        "a recovery on it ends nothing",
        "Nor does a death on it",
        "paid beside a spouse who isn't",
    ):
        assert words in printed
