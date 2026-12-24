"""The yearly run, with stand-ins for payments, deaths' marks and marriage."""

from __future__ import annotations

from functools import partial
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest
from stand_ins import (
    InventedTables,
    listed_deaths,
    recovery_rates,
    stand_in_mark_deaths,
    stand_in_marriage_step,
    stand_in_new_widow,
    stand_in_pay,
    todays_law,
)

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
from populace_dynamics.from_2024.runner import Projection, run
from populace_dynamics.from_2024.start_invented import invented_start
from populace_dynamics.from_2024.yearly_tables import YearlyTables
from populace_dynamics.open_population.errors import AccountingIdentityError

LAW = todays_law()
PERCENT = {2024: 2.0, 2025: 3.0, 2026: 5.0}


def project(first, *, deaths=None, **others) -> Projection:
    """A run with stand-ins, a list of deaths and nobody recovering."""
    usual = {
        "tables": InventedTables(PERCENT),
        "death_step": partial(listed_deaths, deaths=deaths or {}),
        "mark_deaths": stand_in_mark_deaths,
        "marriage_step": stand_in_marriage_step,
        "pay": stand_in_pay,
        "new_widow": stand_in_new_widow,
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
    assert hilda["survivor_outcome"] == "waiting"
    assert hilda["partner_birth_year"] == 1934
    assert hilda["partner_worker_type"] == "retired_worker"
    assert hilda["partner_claim_state"] == "paid"
    # 2,000 x 1.02 x 1.03, and x 1.05 a year later.
    assert hilda["partner_full_benefit"] == pytest.approx(2101.20)
    later = row(done.tables[2027], "Hilda")
    assert later["partner_full_benefit"] == pytest.approx(2206.26)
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
    assert listed["reason"].tolist() == ["recovered"]
    # 1,600 x 1.02 x 1.03
    assert listed["before"].tolist() == pytest.approx([1680.96])


def test_the_published_tables_fit():
    tables = YearlyTables.published(
        SimpleNamespace(wage_base={}, pe_us_revision="none")
    )
    done = project(people("Jo"), tables=tables, last=2026)
    # The increases of December 2024 and 2025 were 2.5 and 2.8 percent:
    # 900 x 1.025 x 1.028.
    paid = row(done.tables[2026], "Jo")["monthly_retirement"]
    assert paid == pytest.approx(948.33)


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
    """Some 200 invented people, without carers and without the disabled."""
    first = invented_start(80, 3, LAW)[0]
    odd = (first["monthly_disability"] > 0) | (first["family_role"] == "carer")
    homes = first.loc[odd, "household_id"]
    kept = ~first["household_id"].isin(homes)
    return first[kept].reset_index(drop=True)


@pytest.fixture(scope="module")
def drawn_deaths() -> partial:
    """The real deaths step, with one chance in ten or so for everybody."""
    chances = {
        (year, sex): np.full(120, 0.1)
        for year in (2025, 2026, 2027)
        for sex in ("female", "male")
    }
    return partial(
        death_step,
        tables=YearlyTables.invented(death_probability=chances),
        rates=load_di_entitlement_rates(),
    )


def same(one: Projection, other: Projection) -> bool:
    """The same people with the same cells in the years both have."""
    return all(
        one.tables[year].equals(other.tables[year])
        for year in one.tables.keys() & other.tables.keys()
    )


def test_seeds_and_a_shorter_run(crowd, drawn_deaths):
    done = project(crowd, death_step=drawn_deaths, seed=5)
    sizes = [len(table) for table in done.tables.values()]
    assert sizes[0] > sizes[1] > sizes[2] > sizes[3]
    assert same(done, project(crowd, death_step=drawn_deaths, seed=5))
    assert not same(done, project(crowd, death_step=drawn_deaths, seed=6))
    short = project(crowd, death_step=drawn_deaths, seed=5, last=2026)
    assert list(short.tables) == [2024, 2025, 2026]
    assert list(short.changes) == [2025, 2026]
    assert same(short, done)


def test_one_more_person_and_another_order_change_nobody(crowd, drawn_deaths):
    done = project(crowd, death_step=drawn_deaths)
    single = crowd[crowd["spouse_person_id"].isna() & (crowd["age"] > 20)]
    more = single.iloc[:1].assign(person_id=999_999, household_id=999_999)
    joined = pd.concat([more, crowd], ignore_index=True)
    wider = project(joined, death_step=drawn_deaths)
    assert 999_999 in set(wider.tables[2024]["person_id"])
    for year, table in wider.tables.items():
        wider.tables[year] = table[table["person_id"] != 999_999]
    assert same(done, wider)
    turned = crowd.sample(frac=1, random_state=4)
    assert same(done, project(turned, death_step=drawn_deaths))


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


def test_each_step_gets_its_figures():
    seen = []

    def marriage_step(frame, context, rng, *, death_rate, partner_age_gap):
        seen.append((death_rate(context.year, 79, "male"), partner_age_gap))
        return stand_in_marriage_step(
            frame, context, rng, death_rate=None, partner_age_gap=None
        )

    def new_widow(row, *, params):
        return params

    def pay(frame, context, rng, *, increase, new_widow, changes):
        assert new_widow(None) is LAW
        seen.append(increase(context.year - 1))
        with pytest.raises(KeyError):
            increase(2027)
        return stand_in_pay(
            frame,
            context,
            rng,
            increase=increase,
            new_widow=new_widow,
            changes=changes,
        )

    tables = InventedTables(PERCENT, lambda year, age, sex: age / 1000)
    project(
        people("Jo"),
        tables=tables,
        marriage_step=marriage_step,
        new_widow=new_widow,
        pay=pay,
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
    return stand_in_mark_deaths(before, survivors, year).iloc[1:]


@pytest.mark.parametrize("marks", [no_marks, marks_everybody])
def test_a_partners_death_and_its_mark_go_together(marks):
    deaths = {2026: [NUMBERS["Hugo"]]}
    with pytest.raises(ValueError, match="mark"):
        project(people("Hugo", "Hilda"), deaths=deaths, mark_deaths=marks)


def test_the_marks_lose_nobody():
    with pytest.raises(ValueError, match="mark"):
        project(people("Jo", "Leo"), mark_deaths=marks_and_loses)


def spoiled(change, year=2027):
    """The stand-in for ``pay``, whose table is changed in one year."""

    def pay(frame, context, rng, **figures):
        out = stand_in_pay(frame, context, rng, **figures)
        return change(out) if context.year == year else out

    return pay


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
    def marriage_step(*args, **figures):
        result = stand_in_marriage_step(*args, **figures)
        return type(result)(change(result.sim_years), result.births)

    with pytest.raises(ValueError, match="marriage"):
        project(people("Jo", "Lena"), marriage_step=marriage_step)


def test_what_the_run_leaves_out_is_counted_and_printed(capsys):
    numbers = NUMBERS | {"Mary": 101, "Mike": 102, "Nora": 103, "Neil": 104}
    usual = "Finn Frank Fay Gail Gwen Gus Gabe Hugo Hilda Jo Lena Leo".split()
    others = near_full_age().assign(person_id=range(101, 105))
    others["household_id"] = others["person_id"]
    first = pd.concat([people(*usual).assign(weight=10.0), others])
    first = first.set_index("person_id")

    def put(name, **cells):
        for column, cell in cells.items():
            first.loc[numbers[name], column] = cell

    # Jo's amounts, 900 and 400, are from 2022. So is Hilda, who is unpaid.
    put("Jo", source_year=2022)
    put("Hilda", source_year=2022)
    # Three adults under 60: Lena, no longer disabled, has 800 as a survivor
    # and 30 as a dependent. Frank, disabled and 49, has 60 as a survivor. Fay
    # has 400, only as a dependent. Gail's family has 900 each, as survivors,
    # but she is a carer and the others are children.
    put("Lena", age=59, birth_year=1965, reports_disability=False)
    put("Lena", monthly_dependents=30.0)
    put("Frank", monthly_survivors=60.0, family_role="adult")
    put("Frank", reports_disability=True)
    put("Fay", family_role="adult", care_child_person_id=pd.NA)
    # Leo, 16, has 50 on his own record.
    put("Leo", age=16, birth_year=2008, di_entitled=True)
    put("Leo", monthly_disability=50.0, worker_type="disabled_worker")
    put("Leo", full_benefit=50.0, claim_factor=1.0, claim_state="paid")
    # Mary, divorced and at Hugo's, has 100 on a living former husband's
    # record. Mike has two worker amounts, and 10 as a survivor.
    put("Mary", household_id=6, monthly_dependents=100.0, family_role="adult")
    put("Mike", monthly_retirement=200.0, worker_type="two_worker_amounts")
    put("Mike", full_benefit=np.nan, claim_factor=np.nan)
    put("Mike", monthly_survivors=10.0, family_role="adult")
    # Nora and Neil never married. Both are dependents, with 5 and 20. Neil
    # lives with Finn and has 70 as a survivor, too.
    put("Nora", marital_status="never_married", family_role="adult_child")
    put("Nora", monthly_dependents=5.0)
    put("Neil", marital_status="never_married", family_role="adult_child")
    put("Neil", household_id=4, monthly_dependents=20.0)
    put("Neil", monthly_survivors=70.0)

    class Marriage:
        """A step can be an object, too."""

        __call__ = staticmethod(stand_in_marriage_step)

    done = project(
        first.reset_index(),
        marriage_step=Marriage(),
        tables=InventedTables(dict.fromkeys(PERCENT, 0.0)),
        # Finn loses his mother, who isn't paid on her own record, and then
        # his father, who is.
        deaths={
            2025: [NUMBERS["Hugo"], NUMBERS["Fay"]],
            2026: [NUMBERS["Frank"]],
        },
        links_dropped=2,
    )
    got = done.left_out.fillna(-1).set_index(["line", "year"])
    expected = {
        ("amounts from a source year before 2024", 2024): (1, 10, 13000),
        ("amounts from a source year before 2024", 2026): (1, 10, 13000),
        ("survivors, waiting", 2024): (0, 0, 0),
        ("survivors, waiting", 2025): (2, 20, 600),
        ("survivors, waiting", 2026): (1, 10, 0),
        ("survivors, partner_not_paid", 2026): (0, 0, 0),
        ("survivors, no_full_benefit", 2026): (0, 0, 0),
        ("survivors, no_link", 2026): (0, 0, 0),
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
        ("two worker amounts", 2026): (1, 1, 1200),
        ("links dropped at the start", 2024): (4, -1, -1),
    }
    for key, (number, weight, dollars) in expected.items():
        assert got.loc[key].tolist() == [number, weight, dollars], key
    printed = capsys.readouterr().out
    assert set(done.left_out["line"]) == {line for line, _ in expected}
    for line in done.left_out["line"]:
        assert line in printed
    assert "stand_ins.stand_in_pay" in printed
    assert "stand_ins.listed_deaths" in printed
    assert "Marriage" in printed
    for words in (
        "Nobody claims a worker's, a spouse's or a child's benefit",
        "July",
        "family maximum",
        "Pub. L. 118-273",
        "pupils",
        "A recovery at home ends",
    ):
        assert words in printed
