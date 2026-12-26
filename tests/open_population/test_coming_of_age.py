"""When newcomers join disability awards, claims, pay and weddings.

Every person, rule, source and chance here is INVENTED. The shares of the
claiming months come from the committed table 6.B5.1.
"""

from __future__ import annotations

from collections import defaultdict
from types import MappingProxyType

import numpy as np
import pandas as pd
import pytest

from populace_dynamics.claiming_by_month import NO_MONTH_LEFT
from populace_dynamics.engine import di_entitlement as di
from populace_dynamics.engine.entrant_domains import (
    EntrantDomainError,
    outside_process,
)
from populace_dynamics.engine.entrant_schedule import (
    ENTRY_KIND_BIRTH,
    ENTRY_KIND_IMMIGRANT,
)
from populace_dynamics.joined.run_calendar import JoinedRunError
from populace_dynamics.joined.yearly_table import ROSTER, check_year
from populace_dynamics.open_population.coming_of_age import (
    ADMITTED_COLUMNS,
    CLOSED,
    OUTSIDE_COUNTS,
    PROCESSES,
    AdmissionRule,
    admit,
    outside_counts,
)
from populace_dynamics.open_population.conventions import (
    OUT_OF_DOMAIN_COLUMNS,
    ConventionSource,
    ConventionStatus,
)
from tests import test_claiming_by_month as by_month
from tests.test_di_entitlement_domains import step as award_step
from tests.test_m6_engine_di_entitlement import (
    invented_fra,
    invented_rates,
)

SOURCE = ConventionSource("invented for this test", ConventionStatus.INVENTED)
#: The other file's fixture: the shares of the claiming months.
shares = by_month.months
ALL_CLOSED = MappingProxyType(dict.fromkeys(PROCESSES, CLOSED))
FERTILITY = OUT_OF_DOMAIN_COLUMNS["fertility"]


def rule(age: int, years_here: int = 0) -> AdmissionRule:
    return AdmissionRule(age, years_here, SOURCE)


def rules(**named):
    """The named rules; the other processes stay closed."""
    return {**ALL_CLOSED, **named}


def refused(code, function, *arguments, **named):
    with pytest.raises(JoinedRunError) as caught:
        function(*arguments, **named)
    assert caught.value.code == code, str(caught.value)
    return caught.value.detail


# --- people ------------------------------------------------------------------


def born(number, year, **cells):
    """Somebody born in the run, as the births step writes her."""
    return {
        **resident(number, year),
        "entry_kind": ENTRY_KIND_BIRTH,
        "entry_year": year,
        "synthetic_entry": True,
        **dict.fromkeys(OUT_OF_DOMAIN_COLUMNS.values(), True),
        **cells,
    }


def arrival(number, year, age, **cells):
    """Somebody who arrives; her survey saw her seven years before."""
    return {
        **resident(number, year - age),
        "entry_kind": ENTRY_KIND_IMMIGRANT,
        "entry_year": year,
        "donor_peinusyr": year - 7,
        "synthetic_entry": True,
        **cells,
    }


def resident(number, birth_year, **cells):
    """Somebody who was here at the start."""
    return {
        "person_id": number,
        "birth_year": birth_year,
        "birth_month": 6,
        "birth_day": 15,
        "sex": "female",
        "weight": 1.0,
        "entry_kind": "incumbent",
        "entry_year": None,
        "donor_peinusyr": None,
        "synthetic_entry": False,
        **dict.fromkeys(ADMITTED_COLUMNS.values(), False),
        **dict.fromkeys(OUT_OF_DOMAIN_COLUMNS.values(), False),
        **cells,
    }


def roster(year, *people, before=None):
    """Those of ``people`` who are here in ``year``; the others stay out.

    ``before`` is the roster of the year before, after ``admit``. It keeps
    its cells, and grows older.
    """
    new = [
        person
        for person in people
        if (person["entry_year"] or 0) <= year
        and (before is None or person["entry_year"] == year)
    ]
    table = pd.DataFrame(new, columns=list(resident(0, 2000)))
    if before is not None:
        table = pd.concat([before, table]) if new else before.copy()
    table["year"] = year
    table["age"] = year - table["birth_year"]
    whole = dict.fromkeys(["entry_year", "donor_peinusyr"], "Int64")
    whole |= dict.fromkeys(ROSTER["admitted"], "bool")
    whole |= {"person_id": "int64", "weight": "float64", "age": "int64"}
    return table.astype(whole)


def walk(first, last, laws, *people):
    """The roster of each year after ``admit``, one built on the other."""
    table, years = None, {}
    for year in range(first, last + 1):
        table = admit(roster(year, *people, before=table), year, laws)
        years[year] = table
    return years


# --- the first year in which somebody is in ----------------------------------

FIRST_YEARS = {
    "born": (born(1, 2026), "disability", rule(18), 2044),
    "born, five years": (born(1, 2026), "disability", rule(18, 5), 2044),
    "came at 40, five years": (
        *(arrival(1, 2026, 40), "disability", rule(18, 5)),
        2031,
    ),
    "came at 3, five years": (
        *(arrival(1, 2030, 3), "disability", rule(18, 5)),
        2045,
    ),
    "born, claiming": (born(1, 2026), "claiming", rule(62), 2088),
    "came at 63": (arrival(1, 2030, 63), "claiming", rule(62), 2030),
    "came at 68, three years": (
        *(arrival(1, 2030, 68), "claiming", rule(62, 3)),
        2033,
    ),
    "born, weddings": (born(1, 2026), "marital", rule(18), 2044),
    "came at 40, weddings": (
        *(arrival(1, 2026, 40), "marital", rule(18)),
        None,
    ),
    "born, pay after two years": (
        *(born(1, 2050), "earnings", rule(25, 2)),
        2075,
    ),
    "came at 17, two years": (
        *(arrival(1, 2027, 17), "disability", rule(18, 2)),
        2029,
    ),
    "came at 62": (arrival(1, 2040, 62), "claiming", rule(62), 2040),
    "came at 61 in 2099": (arrival(1, 2099, 61), "claiming", rule(62), 2100),
    "born in 2100": (born(1, 2100), "disability", rule(0), 2100),
    "came at 30, four years": (
        *(arrival(1, 2035, 30), "disability", rule(18, 4)),
        2039,
    ),
    "came at 24, pay": (arrival(1, 2030, 24), "earnings", rule(25), 2031),
    "came at 61, both numbers in one year": (
        *(arrival(1, 2030, 61), "claiming", rule(62, 1)),
        2031,
    ),
    "came in the year of birth, weddings": (
        *(arrival(1, 2030, 0), "marital", rule(18)),
        None,
    ),
}


@pytest.mark.parametrize("who", FIRST_YEARS)
def test_the_first_year_in(who):
    person, process, law, first = FIRST_YEARS[who]
    column = ADMITTED_COLUMNS[process]
    years = walk(person["entry_year"], 2100, rules(**{process: law}), person)
    let_in = [year for year, table in years.items() if table[column].item()]
    assert let_in == list(range(first or 2101, 2101))
    marker = OUT_OF_DOMAIN_COLUMNS[process]
    for year, table in years.items():
        assert table[marker].item() == (person[marker] and year not in let_in)


def test_a_false_marker_lets_nobody_in():
    laws = rules(disability=rule(18, 5))
    years = walk(2026, 2031, laws, arrival(1, 2026, 40))
    for year, table in years.items():
        assert not table[OUT_OF_DOMAIN_COLUMNS["disability"]].item()
        outside = outside_process(table, "disability").item()
        assert outside == (year < 2031)
        assert table["admitted_disability"].item() == (year == 2031)


def test_a_child_is_in_only_while_both_numbers_hold():
    # Born in 2026 and here since then: the larger number decides.
    for age, years_here, first in ((3, 0, 2029), (0, 4, 2030), (0, 0, 2026)):
        laws = rules(claiming=rule(age, years_here))
        years = walk(2026, 2031, laws, born(1, 2026))
        let_in = [y for y, t in years.items() if t["admitted_claiming"].item()]
        assert let_in == list(range(first, 2032))


# --- what the steps do with it -----------------------------------------------


def awards(first, last, law, person):
    """The event of each year if everybody who is asked gets an award."""
    events, log = {}, {}
    years = walk(first, last, rules(disability=law), person)
    for year, table in years.items():
        table = di.prepare_opening_di_state(
            table.assign(di_entitled=False),
            rates=invented_rates(),
            fra_schedule=invented_fra,
        ).assign(di_event="none")
        out = award_step(table, year, incidence=1.0, log=log)
        events[year] = out["di_event"].item()
    return events, {year: len(rows) for year, rows in log.items()}


def test_awards_begin_the_year_after_somebody_turns_18():
    events, outside = awards(2042, 2045, rule(18), born(1, 2026))
    assert events == {2042: "none", 2043: "none", 2044: "none", 2045: "award"}
    assert outside == dict.fromkeys(range(2042, 2046), 0)


def test_awards_wait_for_an_arrival_who_is_logged_until_then():
    events, outside = awards(2026, 2031, rule(18, 5), arrival(1, 2026, 40))
    assert events == dict.fromkeys(range(2026, 2031), "none") | {2031: "award"}
    assert outside == dict.fromkeys(range(2026, 2031), 1) | {2031: 0}


def claims(year, laws, shares, person):
    """The claiming step on the roster that ``admit`` gives for ``year``."""
    unclaimed = {"claimed": False, "claim_year": pd.array([None], "Int64")}
    table = admit(roster(year, person), year, laws).assign(**unclaimed)
    log = {}
    out = by_month.step(table, year, shares, claim_log=log)
    counts = {
        name: log[year][name]["people"] for name in ("outside", NO_MONTH_LEFT)
    }
    return out, counts


def test_an_arrival_of_63_gets_a_plan_like_everybody_else(shares):
    laws = rules(claiming=rule(62))
    out, counts = claims(2030, laws, shares, arrival(1, 2030, 63))
    # Born on 15 June 1967, she is 751 months old in January 2030.
    assert 751 <= out["claim_age_months"].item() <= 840
    assert counts == {"outside": 0, NO_MONTH_LEFT: 0}
    settled, _ = claims(2030, laws, shares, resident(1, 1967))
    for column in ("claim_age_months", "claim_year", "claimed"):
        assert out[column].equals(settled[column])


def test_an_arrival_let_in_after_70_has_no_month_left(shares):
    laws = rules(claiming=rule(62, 3))
    out, counts = claims(2033, laws, shares, arrival(1, 2030, 68))
    assert counts == {"outside": 0, NO_MONTH_LEFT: 1}
    assert out["claim_plan"].item() == NO_MONTH_LEFT
    assert not out["claimed"].item()


@pytest.mark.parametrize(
    ("year", "person"),
    [(2030, arrival(1, 2030, 63)), (2033, arrival(1, 2030, 68))],
)
def test_nobody_claims_behind_a_closed_door(year, person, shares):
    out, counts = claims(year, ALL_CLOSED, shares, person)
    assert counts == {"outside": 1, NO_MONTH_LEFT: 0}
    assert out["claim_age_months"].isna().all()


def test_one_door_opens_no_other(shares):
    person = arrival(1, 2030, 63)
    out, counts = claims(2030, rules(claiming=rule(62)), shares, person)
    assert out["claim_age_months"].notna().all() and not counts["outside"]
    assert [
        process
        for process, column in ADMITTED_COLUMNS.items()
        if out[column].item()
    ] == ["claiming"]
    log = {}
    out = di.prepare_opening_di_state(
        out.assign(di_entitled=False),
        rates=invented_rates(),
        fra_schedule=invented_fra,
    ).assign(di_event="none")
    after = award_step(out, 2030, log=log)
    assert after["di_event"].item() == "none"
    assert log[2030]["people"].tolist() == [1]


@pytest.mark.parametrize("process", PROCESSES)
def test_each_door_opens_its_own_process(process):
    child = born(1, 2026, weight=2.0)
    out = admit(roster(2060, child), 2060, rules(**{process: rule(30)}))
    for other in PROCESSES:
        opened = other == process
        assert out[ADMITTED_COLUMNS[other]].item() == opened
        assert out[OUT_OF_DOMAIN_COLUMNS[other]].item() != opened
        if other != "marital":
            assert outside_process(out, other).item() != opened
    assert out[FERTILITY].item()


def test_two_doors_open_in_the_same_year():
    # 25 years old and 25 years here, both in 2051.
    laws = rules(disability=rule(0, 25), earnings=rule(25))
    years = walk(2049, 2052, laws, born(1, 2026))
    for year, table in years.items():
        for process in PROCESSES:
            opened = process in ("disability", "earnings") and year >= 2051
            assert table[ADMITTED_COLUMNS[process]].item() == opened
            assert table[OUT_OF_DOMAIN_COLUMNS[process]].item() != opened
        assert table[FERTILITY].item()


# --- counts ------------------------------------------------------------------

VILLAGE = (
    born(1, 2026, weight=1_000.0),
    arrival(2, 2026, 40, weight=400.0),
    arrival(3, 2030, 3, weight=250.0),
    resident(4, 1980, weight=5_000.0),
)


def test_the_counts_of_2031():
    table = admit(roster(2031, *VILLAGE), 2031, rules(disability=rule(18, 5)))
    counts = outside_counts(table, 2031)
    assert counts.dtypes.astype(str).to_dict() == dict(OUTSIDE_COUNTS)
    disability = counts[counts["process"] == "disability"]
    came, was_born = ENTRY_KIND_IMMIGRANT, ENTRY_KIND_BIRTH
    assert list(disability.itertuples(index=False, name=None)) == [
        (2031, "disability", came, "female", 4, False, 1, 250.0),
        (2031, "disability", came, "female", 45, True, 1, 400.0),
        (2031, "disability", was_born, "female", 5, False, 1, 1_000.0),
    ]
    total = disability.groupby("let_in")[["people", "weight"]].sum()
    assert total.loc[True].tolist() == [1, 400.0]
    assert total.loc[False].tolist() == [2, 1_250.0]
    assert counts.groupby("process")["weight"].sum().to_dict() == {
        "marital": 1_000.0,
        "disability": 1_650.0,
        "claiming": 1_650.0,
        "earnings": 1_650.0,
    }


def test_women_and_men_and_each_age_are_counted_apart():
    people = [
        arrival(1, 2030, 40, sex="male", weight=2.0),
        arrival(2, 2030, 40, sex="female", weight=3.0),
        arrival(3, 2030, 41, sex="male", weight=5.0),
        arrival(4, 2030, 40, sex="male", weight=7.0),
        # Nobody asks for the sex or the weight of somebody of the start.
        resident(5, 1990, sex=None, weight=0.0),
    ]
    table = admit(roster(2030, *people), 2030, ALL_CLOSED)
    counts = outside_counts(table, 2030)
    claiming = counts[counts["process"] == "claiming"]
    columns = ["sex", "age", "people", "weight"]
    assert claiming[columns].to_numpy().tolist() == [
        ["female", 40, 1, 3.0],
        ["male", 40, 2, 9.0],
        ["male", 41, 1, 5.0],
    ]


def test_people_of_one_cell_are_added_and_the_empty_have_no_row():
    people = [
        arrival(n, 2030, 40, weight=w, sex=sex)
        for n, w, sex in ((5, 0.1, "male"), (6, 0.2, "male"), (7, 0.3, "male"))
    ]
    table = admit(roster(2030, *people), 2030, ALL_CLOSED)
    for rows in (table, table.iloc[::-1]):
        counts = outside_counts(rows, 2030)
        assert counts["process"].tolist() == [
            "disability",
            "claiming",
            "earnings",
        ]
        assert set(counts["people"]) == {3} and set(counts["weight"]) == {0.6}
    for people in ((), (resident(4, 1980),)):
        table = admit(roster(2030, *people), 2030, ALL_CLOSED)
        counts = outside_counts(table, 2030)
        assert counts.empty
        assert counts.dtypes.astype(str).to_dict() == dict(OUTSIDE_COUNTS)


# --- the table ---------------------------------------------------------------


def test_only_the_cells_of_newcomers_change():
    table = roster(2060, *VILLAGE)
    table.index = [7, 7, "x", 0]
    before = table.copy(deep=True)
    out = admit(table, 2060, rules(**dict.fromkeys(PROCESSES, rule(30))))
    pd.testing.assert_frame_equal(table, before)
    written = {
        column
        for process in PROCESSES
        for column in (
            ADMITTED_COLUMNS[process],
            OUT_OF_DOMAIN_COLUMNS[process],
        )
    }
    assert written | {FERTILITY} == set(ROSTER["admitted"])
    pd.testing.assert_frame_equal(
        out.drop(columns=list(written)), before.drop(columns=list(written))
    )
    pd.testing.assert_series_equal(out.iloc[3], before.iloc[3])
    assert out[list(ADMITTED_COLUMNS.values())].to_numpy().tolist() == [
        [True] * 4,
        [False, True, True, True],
        [False, True, True, True],
        [False] * 4,
    ]


def test_the_people_of_the_start_keep_their_markers():
    marked = {"out_of_domain_claiming": True, "out_of_domain_marital": True}
    people = (
        resident(1, 1980, **marked),
        resident(2, 1980, entry_kind="realized_opener"),
    )
    table = roster(2031, *people)
    out = admit(table, 2031, dict.fromkeys(PROCESSES, rule(30)))
    pd.testing.assert_frame_equal(out, table)
    assert outside_counts(out, 2031).empty


def test_columns_that_are_not_there_are_made():
    table = roster(2060, *VILLAGE)
    bare = table.drop(columns=list(ROSTER["admitted"]))
    out = admit(bare, 2060, ALL_CLOSED)
    assert list(out)[-9:] == list(ROSTER["admitted"])
    assert not out[list(ROSTER["admitted"])].to_numpy().any()
    for process in ("disability", "claiming", "earnings"):
        assert (
            outside_process(out, process).tolist()
            == outside_process(bare, process).tolist()
            == [True, True, True, False]
        )


def test_cells_without_an_answer_become_plain_booleans():
    """Whoever joins the roster by a concat has nothing in the columns."""
    old = roster(2059, *VILLAGE[1:]).drop(columns="year")
    child = roster(2059, VILLAGE[0]).drop(columns=["year"])
    child = child.drop(columns=list(ADMITTED_COLUMNS.values()))
    table = pd.concat([old, child], ignore_index=True)
    table = table.assign(year=2060, age=2060 - table["birth_year"])
    for kind in ("object", "boolean"):
        given = table.astype(dict.fromkeys(ADMITTED_COLUMNS.values(), kind))
        assert given["admitted_claiming"].isna().sum() == 1
        out = admit(given, 2060, rules(claiming=rule(30)))
        assert {str(out[c].dtype) for c in ROSTER["admitted"]} == {"bool"}
        assert out["admitted_claiming"].tolist() == [True, True, False, True]


@pytest.mark.parametrize(
    "types",
    [
        {
            "year": "Int64",
            "birth_year": "Int64",
            "age": "Int8",
            "entry_year": "object",
            "weight": "Float64",
        },
        {"entry_kind": "category", "sex": "category", "age": "uint8"},
        {"entry_kind": "string", "sex": "string", "birth_year": "int16"},
        dict.fromkeys(ROSTER["admitted"], "boolean"),
        dict.fromkeys(ROSTER["admitted"], "object"),
    ],
)
def test_the_type_of_a_column_changes_no_answer(types):
    laws = rules(disability=rule(18, 5), marital=rule(3), claiming=rule(45))
    table = roster(2031, *VILLAGE)
    plain, other = (admit(t, 2031, laws) for t in (table, table.astype(types)))
    group = list(ROSTER["admitted"])
    pd.testing.assert_frame_equal(other[group], plain[group])
    pd.testing.assert_frame_equal(
        outside_counts(other, 2031), outside_counts(plain, 2031)
    )


def test_an_arrival_who_is_let_in_loses_a_true_marker():
    marked = dict.fromkeys(OUT_OF_DOMAIN_COLUMNS.values(), True)
    table = roster(2031, arrival(2, 2026, 40, **marked))
    out = admit(table, 2031, dict.fromkeys(PROCESSES, rule(30)))
    left = [c for c in OUT_OF_DOMAIN_COLUMNS.values() if out[c].item()]
    assert left == ["out_of_domain_marital", "out_of_domain_fertility"]
    for process in ("disability", "claiming", "earnings"):
        assert not outside_process(out, process).item()


def test_a_call_remembers_nothing_of_the_one_before():
    """The same ids in another world get the answers of that world."""
    laws = rules(claiming=rule(62))
    old = admit(roster(2030, arrival(1, 2030, 63)), 2030, laws)
    young = admit(roster(2030, arrival(1, 2030, 61)), 2030, laws)
    assert old["admitted_claiming"].item()
    assert not young["admitted_claiming"].item()
    # What the caller does with the result reaches no other table.
    given = roster(2030, arrival(1, 2030, 63))
    out = admit(given, 2030, laws)
    out.loc[:, "admitted_claiming"] = False
    out.loc[:, "weight"] = 9.0
    assert given["weight"].item() == 1.0
    assert admit(given, 2030, laws)["admitted_claiming"].item()


def test_the_oldest_are_counted_at_their_own_age():
    people = [arrival(n, 2030, 60 + n, weight=1.0) for n in (39, 40, 55)]
    table = admit(roster(2030, *people), 2030, ALL_CLOSED)
    counts = outside_counts(table, 2030)
    claiming = counts[counts["process"] == "claiming"]
    assert claiming["age"].tolist() == [99, 100, 115]


def test_a_marker_without_a_word_becomes_false():
    table = village(out_of_domain_claiming=None, out_of_domain_fertility=None)
    out = admit(table, 2031, ALL_CLOSED)
    for column in ("out_of_domain_claiming", FERTILITY):
        assert out[column].tolist() == [True, False, False, False]
    assert outside_process(out, "claiming").tolist() == [True] * 3 + [False]


def test_a_child_after_the_call_stops_the_awards_without_an_answer():
    """Whoever adds a child later in the year has to write false for her."""
    people = (arrival(1, 2026, 40), born(2, 2030))
    table = admit(roster(2030, *people), 2030, ALL_CLOSED)
    table = di.prepare_opening_di_state(
        table.assign(di_entitled=False),
        rates=invented_rates(),
        fra_schedule=invented_fra,
    ).assign(di_event="none")
    log = {}
    award_step(table, 2030, log=log)
    assert log[2030]["people"].sum() == 1
    unsaid = table.assign(
        admitted_disability=pd.array([False, None], "boolean")
    )
    with pytest.raises(EntrantDomainError) as caught:
        award_step(unsaid, 2030, log={})
    assert caught.value.code == "ADMISSION_MISSING"


def test_the_yearly_check_takes_the_group():
    core = [*ROSTER["core"], *ROSTER["admitted"]]
    table = roster(2031, *VILLAGE).assign(
        birth_date_drawn=False,
        household_id=1,
        source_person_id=None,
        source_year=pd.array([None] * 4, "Int64"),
        support_clone_index=pd.array([None] * 4, "Int64"),
    )
    table = table.astype({"birth_month": "int64", "birth_day": "int64"})
    out = admit(table, 2031, rules(disability=rule(18, 5)))
    check_year(out[core], 2031, groups=("core", "admitted"))
    assert tuple(OUT_OF_DOMAIN_COLUMNS.values()) == tuple(
        column for column in ROSTER["admitted"] if "out_of" in column
    )


# --- refusals ----------------------------------------------------------------


def village(**cells):
    """The roster of 2031 with these cells in its second row."""
    table = roster(2031, *VILLAGE)
    for column, cell in cells.items():
        table[column] = table[column].astype(object)
        table.iloc[1, table.columns.get_loc(column)] = cell
    return table


def test_a_run_that_changes_its_rules_is_refused():
    before = walk(2044, 2044, rules(disability=rule(18)), born(1, 2026))[2044]
    assert before["admitted_disability"].item()
    table = roster(2045, before=before)
    stricter = rules(disability=rule(20))
    detail = refused("LET_IN_AND_OUT_AGAIN", admit, table, 2045, stricter)
    assert detail.startswith("1 person(s)") and detail.endswith("disability")
    refused("LET_IN_AND_OUT_AGAIN", admit, table, 2045, ALL_CLOSED)
    refused("LET_IN_AND_OUT_AGAIN", admit, before, 2044, stricter)
    # The same rule says yes again.
    again = admit(table, 2045, rules(disability=rule(18)))
    assert again["admitted_disability"].item()


@pytest.mark.parametrize(
    ("person", "column"),
    [
        (resident(1, 1980), "admitted_claiming"),
        (resident(1, 1980), "admitted_marital"),
        (arrival(1, 2026, 40), "admitted_marital"),
    ],
)
def test_a_true_that_no_rule_can_give_is_refused(person, column):
    table = roster(2060, person | {column: True})
    laws = dict.fromkeys(PROCESSES, rule(30))
    refused("LET_IN_AND_OUT_AGAIN", admit, table, 2060, laws)


@pytest.mark.parametrize(
    ("code", "laws"),
    [
        ("RULE_MISSING", {}),
        ("RULE_MISSING", None),
        ("RULE_MISSING", rules(claiming=None)),
        ("RULE_MISSING", rules(claiming="closed")),
        ("RULE_MISSING", rules(claiming=(62, 0, SOURCE))),
        ("RULE_MISSING", {p: CLOSED for p in PROCESSES if p != "marital"}),
        ("UNKNOWN_PROCESS", rules(fertility=CLOSED)),
        ("UNKNOWN_PROCESS", rules(pay=CLOSED)),
        ("UNKNOWN_PROCESS", {**ALL_CLOSED, 7: CLOSED}),
        ("BAD_RULE", rules(earnings=rule(24))),
    ],
)
def test_each_process_needs_its_own_word(code, laws):
    detail = refused(code, admit, roster(2031, *VILLAGE), 2031, laws)
    assert ("births step" in detail) == (
        isinstance(laws, dict) and "fertility" in laws
    )


def test_pay_is_open_from_the_first_age_of_the_law_on():
    table = admit(roster(2051, born(1, 2026)), 2051, rules(earnings=rule(25)))
    assert table["admitted_earnings"].item()


def test_a_rule_left_out_is_not_filled_in_by_a_default():
    refused(
        "RULE_MISSING",
        admit,
        roster(2031, *VILLAGE),
        2031,
        defaultdict(lambda: CLOSED, marital=CLOSED),
    )


@pytest.mark.parametrize(
    "bad", [-1, 18.0, 18.5, True, "18", None, np.nan, np.timedelta64(18, "D")]
)
def test_a_rule_takes_whole_numbers_of_0_or_more(bad):
    refused("BAD_RULE", AdmissionRule, bad, 0, SOURCE)
    refused("BAD_RULE", AdmissionRule, 18, bad, SOURCE)


@pytest.mark.parametrize("bad", [None, "a report", " ", CLOSED])
def test_a_rule_needs_a_source(bad):
    refused("BAD_RULE", AdmissionRule, 18, 0, bad)


def test_a_narrow_number_counts_like_any_other():
    narrow = AdmissionRule(np.int8(100), np.uint8(0), SOURCE)
    assert narrow == rule(100)
    assert type(narrow.age) is type(narrow.years_here) is int
    years = walk(2026, 2100, rules(claiming=narrow), arrival(1, 2026, 40))
    let_in = [y for y, t in years.items() if t["admitted_claiming"].item()]
    assert let_in == list(range(2086, 2101))


@pytest.mark.parametrize(
    ("code", "cells"),
    [
        ("WRONG_YEAR", {"year": 2030}),
        ("NOT_A_YEAR", {"year": None}),
        ("NOT_A_YEAR", {"birth_year": 1986.0}),
        ("NOT_A_YEAR", {"birth_year": True}),
        ("NOT_A_YEAR", {"birth_year": None}),
        ("WRONG_AGE", {"age": 44}),
        ("WRONG_AGE", {"age": 46}),
        ("WRONG_AGE", {"age": None}),
        ("WRONG_AGE", {"age": 45.0}),
        ("WRONG_AGE", {"birth_year": 2032, "age": -1}),
        ("ENTRY_YEAR_MISSING", {"entry_year": pd.NA}),
        ("NOT_A_YEAR", {"entry_year": "2026"}),
        ("WRONG_ENTRY_YEAR", {"entry_year": 2032}),
        ("WRONG_ENTRY_YEAR", {"entry_year": 1985}),
        ("WRONG_ENTRY_YEAR", {"entry_kind": ENTRY_KIND_BIRTH}),
        ("BAD_WORD", {"entry_kind": "visitor"}),
        ("BAD_WORD", {"entry_kind": None}),
        ("REPEATED_PERSON", {"person_id": 1}),
        ("NOT_A_PERSON", {"person_id": -2}),
        ("NOT_A_PERSON", {"person_id": 2.0}),
        ("NOT_A_PERSON", {"person_id": "2"}),
        ("NOT_A_PERSON", {"person_id": True}),
        ("NOT_A_PERSON", {"person_id": None}),
        ("NOT_A_FLAG", {"admitted_claiming": "no"}),
        ("NOT_A_FLAG", {"admitted_claiming": 0}),
        ("NOT_A_FLAG", {"out_of_domain_fertility": 1}),
    ],
)
def test_a_roster_that_cannot_be_right_is_refused(code, cells):
    table = village(**cells)
    for rows in (table, table.iloc[::-1]):
        detail = refused(code, admit, rows, 2031, ALL_CLOSED)
    assert "2026" not in detail and "1986" not in detail


@pytest.mark.parametrize("row", [1, 3])
def test_a_row_without_an_entry_kind_is_not_taken_for_the_start(row):
    """The joined roster has no ``synthetic_entry`` that would tell."""
    table = roster(2031, *VILLAGE).drop(columns="synthetic_entry")
    table.loc[row, "entry_kind"] = None
    detail = refused("BAD_WORD", admit, table, 2031, ALL_CLOSED)
    assert detail == "1 row(s) have no entry_kind"
    refused("BAD_WORD", outside_counts, table, 2031)


def test_people_of_the_start_need_no_entry_year():
    table = roster(2031, resident(4, 1980)).drop(columns="entry_year")
    laws = dict.fromkeys(PROCESSES, rule(30))
    out = admit(table, 2031, laws)
    assert not out[list(ROSTER["admitted"])].to_numpy().any()
    newcomers = roster(2031, *VILLAGE).drop(columns="entry_year")
    detail = refused("ENTRY_YEAR_MISSING", admit, newcomers, 2031, laws)
    assert detail.startswith("3 newcomer(s)")


def test_a_table_needs_its_columns_once():
    table = roster(2031, *VILLAGE)
    for column in ("person_id", "year", "birth_year", "age", "entry_kind"):
        few = table.drop(columns=column)
        assert column in refused("WRONG_COLUMNS", admit, few, 2031, ALL_CLOSED)
    twice = pd.concat([table, table[["birth_year"]]], axis=1)
    refused("WRONG_COLUMNS", admit, twice, 2031, ALL_CLOSED)
    refused("NOT_A_TABLE", admit, table.to_dict(), 2031, ALL_CLOSED)
    for bad in (2031.0, True, None, "2031"):
        refused("NOT_A_WHOLE_NUMBER", admit, table, bad, ALL_CLOSED)
        refused("NOT_A_WHOLE_NUMBER", outside_counts, table, bad)


@pytest.mark.parametrize(
    ("code", "cells"),
    [
        ("WRONG_YEAR", {"year": 2030}),
        ("BAD_WORD", {"sex": None}),
        ("BAD_WORD", {"sex": "f"}),
        ("BAD_WEIGHT", {"weight": 0.0}),
        ("BAD_WEIGHT", {"weight": np.nan}),
        ("BAD_WEIGHT", {"weight": np.inf}),
        ("BAD_WEIGHT", {"weight": True}),
        ("ADMISSION_MISSING", {"admitted_earnings": None}),
        (
            "ADMISSION_CONTRADICTED",
            {"admitted_earnings": True, "out_of_domain_earnings": True},
        ),
    ],
)
def test_nobody_is_counted_on_a_guess(code, cells):
    outside_counts(village(), 2031)
    refused(code, outside_counts, village(**cells), 2031)
    if code.startswith("ADMISSION"):
        with pytest.raises(EntrantDomainError) as caught:
            outside_process(village(**cells), "earnings")
        assert caught.value.code == code


@pytest.mark.parametrize("process", PROCESSES)
def test_each_answer_about_a_child_is_checked(process):
    child = born(1, 2026)
    column = ADMITTED_COLUMNS[process]
    unsaid = roster(2031, child).drop(columns=column)
    detail = refused("ADMISSION_MISSING", outside_counts, unsaid, 2031)
    assert column in detail
    both = roster(2031, child | {column: True})
    detail = refused("ADMISSION_CONTRADICTED", outside_counts, both, 2031)
    assert OUT_OF_DOMAIN_COLUMNS[process] in detail


def test_a_child_without_an_answer_is_not_counted_as_outside():
    table = roster(2031, *VILLAGE)
    refused(
        "ADMISSION_MISSING",
        outside_counts,
        table.drop(columns="admitted_marital"),
        2031,
    )
    # An arrival isn't asked about weddings, so a gap there says nothing.
    outside_counts(village(admitted_marital=None), 2031)


# --- drawn rosters -----------------------------------------------------------


def drawn(rng):
    """One to six INVENTED people and rules for them."""
    people = []
    for number in rng.permutation(1_000)[: rng.integers(1, 7)].tolist():
        year = int(rng.integers(2025, 2101))
        cells = {
            "sex": str(rng.choice(["female", "male"])),
            "weight": float(rng.integers(1, 1_000)) / 10,
        }
        people.append(
            [
                resident(number, int(rng.integers(1930, 2025)), **cells),
                born(number, year, **cells),
                arrival(number, year, int(rng.integers(0, 91)), **cells),
            ][rng.integers(3)]
        )
    laws = {
        process: rule(
            int(rng.integers(25 if process == "earnings" else 0, 75)),
            int(rng.integers(0, 15)),
        )
        for process in rng.permutation(PROCESSES).tolist()
        if rng.random() < 0.75
    }
    return people, {**laws, **{p: CLOSED for p in PROCESSES if p not in laws}}


def first_year_in(person, process, law):
    """The later of two sums; 2101 for whoever never comes in."""
    asked = {ENTRY_KIND_BIRTH}
    if process != "marital":
        asked |= {ENTRY_KIND_IMMIGRANT}
    if law is CLOSED or person["entry_kind"] not in asked:
        return 2101
    return max(
        person["birth_year"] + law.age, person["entry_year"] + law.years_here
    )


def yearly(everybody, rng):
    """For each year the rows of those who are here, in a drawn order."""
    came = everybody["entry_year"].fillna(0).to_numpy(dtype="int64")
    last = everybody["birth_year"].to_numpy() + 110
    for year in range(2025, 2101):
        rows = np.flatnonzero((came <= year) & (year <= last))
        table = everybody.iloc[rng.permutation(rows)]
        yield (
            year,
            table.assign(year=year, age=year - table["birth_year"]),
        )


@pytest.mark.parametrize("part", range(12))
def test_drawn_rosters_agree_with_the_first_year_of_each(part):
    """25 of 300 rosters, each year from 2025 to 2100, in any order."""
    group = list(ROSTER["admitted"])
    for number in range(25 * part, 25 * part + 25):
        rng = np.random.default_rng([20261225, number])
        people, laws = drawn(rng)
        first = {
            process: np.array(
                [
                    first_year_in(person, process, laws[process])
                    for person in people
                ]
            )
            for process in PROCESSES
        }
        everybody = roster(2100, *people)
        state = everybody[group].to_numpy()
        for year, table in yearly(everybody, rng):
            rows = table.index.to_numpy()
            table[group] = state[rows]
            out = admit(table, year, laws)
            for process, column in ADMITTED_COLUMNS.items():
                expected = first[process][rows] <= year
                assert (out[column].to_numpy() == expected).all()
            state[rows] = out[group].to_numpy()
            if year % 15 == 0:
                pd.testing.assert_frame_equal(admit(out, year, laws), out)
                _counts_agree(out, year)


def _counts_agree(out, year):
    """In and out are all newcomers, and the steps see the same outside."""
    counts = outside_counts(out, year)
    came = out["entry_kind"].ne("incumbent")
    weight = out["weight"]
    for process in PROCESSES:
        asked = came
        if process == "marital":
            asked = out["entry_kind"].eq(ENTRY_KIND_BIRTH)
            outside = asked & ~out["admitted_marital"]
        else:
            outside = pd.Series(outside_process(out, process), out.index)
        rows = counts[counts["process"] == process]
        for told, people in (
            (rows, asked),
            (rows[~rows["let_in"]], outside),
        ):
            assert told["people"].sum() == people.sum()
            assert told["weight"].sum() == pytest.approx(weight[people].sum())


@pytest.mark.parametrize("part", range(6))
def test_four_closed_doors_change_nothing(part):
    """The people of 50 of 300 rosters, each year from 2025 to 2100."""
    answers = list(ADMITTED_COLUMNS.values())
    people = []
    for number in range(50 * part, 50 * part + 50):
        rng = np.random.default_rng([20261226, number])
        people += [
            person | {"person_id": 1_000 * number + person["person_id"]}
            for person in drawn(rng)[0]
        ]
    everybody = roster(2100, *people).drop(columns=answers)
    for year, bare in yearly(everybody, rng):
        out = admit(bare, year, ALL_CLOSED)
        assert not out[answers].to_numpy().any()
        for process in ("disability", "claiming", "earnings"):
            assert (
                outside_process(out, process) == outside_process(bare, process)
            ).all()
        pd.testing.assert_frame_equal(out[list(bare)], bare)
